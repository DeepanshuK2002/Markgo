"""Merge tests: combine several PDFs into one, in order."""
from __future__ import annotations

import pymupdf
import pytest

from pdfcleaner.core.merge import merge_pdf


def _make_pdf(path, text: str) -> None:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    doc.save(str(path))
    doc.close()


def test_merge_combines_pages_in_order(tmp_path):
    a = tmp_path / "a.pdf"
    b = tmp_path / "b.pdf"
    _make_pdf(a, "A body")
    _make_pdf(b, "B body")
    out = tmp_path / "merged.pdf"

    total = merge_pdf([a, b], out)

    assert total == 2
    doc = pymupdf.open(str(out))
    try:
        assert doc.page_count == 2
        text0 = doc[0].get_text()
        text1 = doc[1].get_text()
        assert "A body" in text0
        assert "B body" not in text0
        assert "B body" in text1
        assert "A body" not in text1
    finally:
        doc.close()


def test_merge_empty_input_raises(tmp_path):
    with pytest.raises(ValueError):
        merge_pdf([], tmp_path / "out.pdf")


def test_merge_missing_file_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        merge_pdf([tmp_path / "missing.pdf"], tmp_path / "out.pdf")
