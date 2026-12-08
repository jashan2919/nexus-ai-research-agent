"""The fixed set of tools available to the research agent."""

from __future__ import annotations

from app.tools.base import ToolRegistry
from app.tools.comparison import DocumentComparisonTool
from app.tools.report_generation import ReportGenerationTool
from app.tools.search_tools import DocumentSearchTool, KeywordSearchTool, SemanticSearchTool
from app.tools.source_verification import SourceVerificationTool
from app.tools.summarization import SummarizationTool


def build_registry() -> ToolRegistry:
    return ToolRegistry([
        DocumentSearchTool(),
        SemanticSearchTool(),
        KeywordSearchTool(),
        DocumentComparisonTool(),
        SummarizationTool(),
        ReportGenerationTool(),
        SourceVerificationTool(),
    ])
