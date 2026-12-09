"""Guards that keep untrusted input out of memory and out of the logs."""

from __future__ import annotations

from pathlib import Path

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError

from app.core.errors import DocumentProcessingError
from app.database.session import build_engine
from app.rag import parsing
from tests.conftest import make_docx


def test_docx_xml_budget_is_enforced_before_parsing(monkeypatch: pytest.MonkeyPatch) -> None:
    data = make_docx(["A paragraph of ordinary text."] * 50)
    assert parsing.extract_bytes(data, "ok.docx").pages
    monkeypatch.setattr(parsing, "MAX_DOCX_XML_BYTES", 4096)
    with pytest.raises(DocumentProcessingError, match="unreasonable size"):
        parsing.extract_bytes(data, "bomb.docx")


def test_sql_errors_do_not_carry_bound_values(tmp_path: Path) -> None:
    engine = build_engine(f"sqlite:///{tmp_path / 'p.db'}")
    table = sa.Table("t", sa.MetaData(), sa.Column("k", sa.String, primary_key=True))
    table.create(engine)
    with engine.begin() as conn:
        conn.execute(table.insert().values(k="CONFIDENTIAL merger terms"))
    with pytest.raises(IntegrityError) as caught, engine.begin() as conn:
        conn.execute(table.insert().values(k="CONFIDENTIAL merger terms"))
    assert "CONFIDENTIAL" not in str(caught.value)
    engine.dispose()
