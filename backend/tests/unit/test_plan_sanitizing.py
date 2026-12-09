"""sanitize_plan always yields unique sub-question ids, whatever ids the planner produced."""

from __future__ import annotations

import pytest

from app.agents.reasoning import sanitize_plan
from app.agents.schemas import PlannedSubtask, ResearchPlan


def _plan(ids: list[str]) -> ResearchPlan:
    subtasks = [PlannedSubtask(id=sid, question=f"Sub-question {n}", search_query=f"query {n}",
                               tool="document_search", rationale="", document_ids=[])
                for n, sid in enumerate(ids)]
    return ResearchPlan(intent="", question_type="factual", subtasks=subtasks, needs_comparison=False,
                        comparison_aspects=[], needs_summary=False)


@pytest.mark.parametrize("ids, expected", [
    (["S2", "S2"], ["S2", "S3"]),  # the old fallback gave "S2" twice
    (["", "S1"], ["S1", "S2"]),
    (["A", "A", "A"], ["A", "S2", "S3"]),
    (["S1", "S2", "S1"], ["S1", "S2", "S3"]),
    ([" S1 ", "S1"], ["S1", "S2"]),
])
def test_subtask_ids_are_unique(ids: list[str], expected: list[str]) -> None:
    plan = sanitize_plan(_plan(ids), "question", set(), max_subtasks=6)
    assert [st.id for st in plan.subtasks] == expected
