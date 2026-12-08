"""Shared fixtures.

Every test gets an isolated stack: a temporary SQLite database (schema created by the
real Alembic migration), an in-memory Qdrant, the hashing embedder and the inline job
runner. No network access or API keys are needed.
"""

from __future__ import annotations

import io
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from qdrant_client import QdrantClient

from app.core.config import Settings
from app.main import create_app
from app.services.container import Container, build_container, set_container
from app.services.task_queue import InlineDispatcher

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        app_env="test",
        secret_key="test-secret-key-that-is-long-enough-for-hs256-0123456789",
        data_dir=tmp_path,
        database_url=f"sqlite:///{(tmp_path / 'test.db').as_posix()}",
        log_json=False,
        log_level="WARNING",
        llm_provider="demo",
        embedding_provider="hash",
        embedding_dimension=512,
        reranker="heuristic",
        task_backend="inline",
        inline_workers=2,
        rate_limit_enabled=False,
        chunk_size=120,
        chunk_overlap=20,
        auto_migrate=True,
    )


@pytest.fixture
def container(settings: Settings) -> Iterator[Container]:
    c = build_container(settings, qdrant_client=QdrantClient(":memory:"))
    yield c
    set_container(None)
    if c.dispatcher is not None:
        c.dispatcher.shutdown()


@pytest.fixture
def app(settings: Settings, container: Container):  # type: ignore[no-untyped-def]
    return create_app(settings, container)


@pytest.fixture
def client(app) -> Iterator[TestClient]:  # type: ignore[no-untyped-def]
    with TestClient(app) as c:
        yield c


def register(client: TestClient, email: str = "alice@example.com", password: str = "correct-horse-42") -> dict:
    response = client.post("/api/v1/auth/register", json={"email": email, "password": password,
                                                          "full_name": "Test User"})
    assert response.status_code == 201, response.text
    return response.json()


def auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def user(client: TestClient) -> dict:
    data = register(client)
    return {"token": data["access_token"], "id": data["user"]["id"], "headers": auth_headers(data["access_token"])}


def wait_for_jobs(container: Container, timeout: float = 60.0) -> None:
    dispatcher = container.dispatcher
    assert isinstance(dispatcher, InlineDispatcher)
    deadline = time.time() + timeout
    while time.time() < deadline:
        pending = [f for f in dispatcher.futures if not f.done()]
        if not pending:
            for f in dispatcher.futures:
                f.result()
            return
        time.sleep(0.05)
    raise TimeoutError("background jobs did not finish")


def upload(client: TestClient, headers: dict, filename: str, content: bytes,
           collection_id: str | None = None) -> dict:
    data = {"collection_id": collection_id} if collection_id else {}
    response = client.post("/api/v1/documents", headers=headers, data=data,
                           files={"file": (filename, io.BytesIO(content), "application/octet-stream")})
    assert response.status_code == 202, response.text
    return response.json()


ENERGY_DOC = """Helios Grid Annual Report 2025

Executive Summary
Helios Grid deployed 1,240 MWh of grid-scale battery storage in 2025, a 38 percent increase over 2024.
Revenue reached 412 million dollars, driven by long-duration storage contracts in Texas and California.

Battery Chemistry
The company standardised on lithium iron phosphate (LFP) cells because of their thermal stability and
cycle life of more than 6,000 full cycles. Sodium-ion pilots began in Q3 but remain below 2 percent of capacity.

Risks and Limitations
Interconnection queues delayed four projects by an average of 14 months. Supply-chain concentration for
LFP cells remains the largest operational risk identified by the board.
"""

POLICY_DOC = """State Energy Storage Policy Review

Market Overview
Independent analysts estimate that Helios Grid deployed 1,100 MWh of battery storage in 2025.
The review notes that lithium iron phosphate dominates new grid installations because of safety.

Recommendations
Regulators should shorten interconnection studies, which currently take 18 months on average.
Storage operators should diversify cell suppliers to reduce supply-chain concentration risk.
"""


def make_pdf(pages: list[str]) -> bytes:
    from fpdf import FPDF

    pdf = FPDF()
    pdf.set_font("Helvetica", size=11)
    for text in pages:
        pdf.add_page()
        pdf.multi_cell(0, 6, text)
    return bytes(pdf.output())


def make_docx(paragraphs: list[str], page_break_after: int | None = None) -> bytes:
    import docx
    from docx.enum.text import WD_BREAK

    document = docx.Document()
    for i, text in enumerate(paragraphs):
        para = document.add_paragraph(text)
        if page_break_after is not None and i == page_break_after:
            para.add_run().add_break(WD_BREAK.PAGE)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()
