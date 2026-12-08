"""Controlled tool-execution framework.

The agent never "pretends" to act: every action is a registered ``Tool`` with a typed
Pydantic input and output model. ``ToolExecutor`` is the only way to run a tool and it
enforces, for every call:

* the tool exists in the registry (planner output cannot invent actions),
* arguments validate against the tool's input schema,
* the document scope is intersected with the run's authorised scope (owner isolation
  is injected by code and is never an argument the model can set),
* bounded retries with exponential backoff for transient failures,
* structured start/finish/retry/failure events for the live timeline, and
* structured logging (tool name, timing, outcome – never document content).
"""

from __future__ import annotations

import logging
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, ClassVar, Generic, TypeVar

from pydantic import BaseModel, ValidationError

from app.llm.base import LLMError, LLMTransientError

if TYPE_CHECKING:
    from app.agents.events import EventRecorder
    from app.agents.evidence import EvidencePool
    from app.agents.reasoning import DocInfo, ReasoningEngine
    from app.services.container import Container

logger = logging.getLogger(__name__)

InputT = TypeVar("InputT", bound=BaseModel)
OutputT = TypeVar("OutputT", bound=BaseModel)


class ToolError(Exception):
    """A non-retryable tool failure with a user-safe message."""


class TransientToolError(ToolError):
    """A retryable tool failure (e.g. temporary backend unavailability)."""


@dataclass
class ToolContext:
    owner_id: str
    container: Container
    engine: ReasoningEngine
    pool: EvidencePool
    documents: dict[str, DocInfo]  # authorised documents in scope (id -> info)
    collection_id: str | None = None
    restrict_to_documents: bool = False  # True when the user selected specific documents
    top_k: int = 8
    rerank: bool = True
    compress: bool = True
    current_subtask: str | None = None
    tool_calls: int = 0
    state: dict[str, Any] = field(default_factory=dict)

    def resolve_documents(self, requested: list[str] | None) -> list[str] | None:
        """Intersect requested document ids with the authorised scope.

        Returns ``None`` for "entire scope without restriction" (all of the user's indexed
        documents, optionally within the collection).
        """
        if requested:
            allowed = [d for d in requested if d in self.documents]
            if not allowed:
                raise ToolError("None of the requested documents are available in this research scope")
            return allowed
        if self.restrict_to_documents:
            return list(self.documents)
        return None


@dataclass
class ToolResult(Generic[OutputT]):
    tool: str
    success: bool
    output: OutputT | None
    error: str | None
    duration_ms: int
    attempts: int


class Tool(ABC, Generic[InputT, OutputT]):
    name: ClassVar[str]
    description: ClassVar[str]
    input_model: ClassVar[type[BaseModel]]
    output_model: ClassVar[type[BaseModel]]
    phase: ClassVar[str] = "retrieval"

    @abstractmethod
    def run(self, args: InputT, ctx: ToolContext) -> OutputT: ...

    def summarize(self, output: OutputT) -> dict[str, Any]:
        """Compact, JSON-safe summary of the output for the execution timeline."""
        return {}

    def spec(self) -> dict[str, Any]:
        return {"name": self.name, "description": self.description,
                "input_schema": self.input_model.model_json_schema(),
                "output_schema": self.output_model.model_json_schema()}


class ToolRegistry:
    def __init__(self, tools: list[Tool[Any, Any]]) -> None:
        self._tools = {t.name: t for t in tools}

    def get(self, name: str) -> Tool[Any, Any] | None:
        return self._tools.get(name)

    def names(self) -> list[str]:
        return list(self._tools)

    def override(self, name: str, tool: Tool[Any, Any]) -> None:
        """Route calls for ``name`` to another registered tool (e.g. a user's preferred search mode)."""
        if name not in self._tools:
            raise KeyError(name)
        self._tools[name] = tool

    def specs(self) -> list[dict[str, Any]]:
        return [t.spec() for t in self._tools.values()]


class ToolExecutor:
    def __init__(self, registry: ToolRegistry, recorder: EventRecorder | None, max_retries: int = 2,
                 backoff_seconds: float = 0.5) -> None:
        self.registry = registry
        self.recorder = recorder
        self.max_retries = max_retries
        self.backoff_seconds = backoff_seconds

    def execute(self, name: str, raw_args: dict[str, Any], ctx: ToolContext, *, title: str | None = None,
                phase: str | None = None) -> ToolResult[Any]:
        tool = self.registry.get(name)
        if tool is None:
            logger.warning("tool_rejected_unknown", extra={"tool": name})
            return ToolResult(name, False, None, f"Unknown tool '{name}'", 0, 0)
        try:
            args = tool.input_model.model_validate(raw_args)
        except ValidationError as exc:
            problems = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()[:5])
            if self.recorder:
                self.recorder.info(phase or tool.phase, f"Rejected invalid arguments for {name}",
                                   tool=name, status="failed", detail={"error": problems})
            return ToolResult(name, False, None, f"Invalid arguments: {problems}", 0, 0)

        ctx.tool_calls += 1
        step_title = title or f"Running {name}"
        start = time.perf_counter()
        handle = self.recorder.start(phase or tool.phase, step_title, tool=name,
                                     detail={"input": _safe_input(args)}) if self.recorder else None
        attempts = 0
        last_error = "unknown error"
        while attempts <= self.max_retries:
            attempts += 1
            try:
                output = tool.run(args, ctx)
                duration = int((time.perf_counter() - start) * 1000)
                summary = tool.summarize(output)
                if handle:
                    handle.complete(detail={"input": _safe_input(args), "output": summary, "attempts": attempts})
                logger.info("tool_executed", extra={"tool": name, "ms": duration, "attempts": attempts,
                                                    "success": True})
                return ToolResult(name, True, output, None, duration, attempts)
            except (TransientToolError, LLMTransientError) as exc:
                last_error = getattr(exc, "user_message", None) or str(exc) or type(exc).__name__
                if attempts > self.max_retries:
                    break
                delay = self.backoff_seconds * (2 ** (attempts - 1))
                if self.recorder:
                    self.recorder.info(phase or tool.phase, f"Retrying {name} after transient error "
                                       f"(attempt {attempts + 1}/{self.max_retries + 1})", tool=name,
                                       status="retrying", detail={"error": last_error, "backoff_s": delay})
                logger.warning("tool_retry",
                               extra={"tool": name, "attempt": attempts, "error_type": type(exc).__name__})
                time.sleep(delay)
            except LLMError as exc:
                last_error = exc.user_message
                break
            except ToolError as exc:
                last_error = str(exc)
                break
            except Exception as exc:
                logger.exception("tool_crashed", extra={"tool": name})
                last_error = f"Internal error in {name} ({type(exc).__name__})"
                break
        duration = int((time.perf_counter() - start) * 1000)
        if handle:
            handle.fail(last_error, detail={"input": _safe_input(args), "attempts": attempts})
        logger.info("tool_executed", extra={"tool": name, "ms": duration, "attempts": attempts, "success": False})
        return ToolResult(name, False, None, last_error, duration, attempts)


def _safe_input(args: BaseModel) -> dict[str, Any]:
    data = args.model_dump(mode="json")
    for key, value in list(data.items()):
        if isinstance(value, str) and len(value) > 300:
            data[key] = value[:300] + "…"
        elif isinstance(value, dict | list) and len(str(value)) > 600:
            data[key] = f"<{type(value).__name__} omitted>"
    return data
