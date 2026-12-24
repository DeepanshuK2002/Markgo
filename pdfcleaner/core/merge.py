"""Merge PDFs: combine several PDFs into one, preserving the given order."""
from __future__ import annotations

from pathlib import Path
from typing import Iterable


def merge_pdf(paths: Iterable[Path | str], output_path: Path | str) -> int:
    """Merge ``paths`` (in order) into ``output_path``.

    Every page of every source PDF is copied, in the order the sources
    are given. The source files are never modified. Returns the total
    page count of the merged document.
    """
    import pymupdf

    paths = [Path(p) for p in paths]
    if not paths:
        raise ValueError("merge_pdf needs at least one PDF")
    for path in paths:
        if not path.exists():
            raise FileNotFoundError(str(path))

    doc = pymupdf.open()
    total = 0
    try:
        for path in paths:
            src = pymupdf.open(str(path))
            try:
                total += src.page_count
                if src.page_count:
                    doc.insert_pdf(src)
            finally:
                src.close()
        if not total:
            raise ValueError("no pages found in the given PDFs")
        doc.save(str(output_path))
    finally:
        doc.close()
    return total
