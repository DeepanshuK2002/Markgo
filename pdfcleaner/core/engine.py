"""The cleaning engine: analyse, remove, save, verify."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Callable, Optional

import pikepdf

from . import stream as S
from .analysis import build_document_plans
from .models import CleanOptions, CleanResult


class EncryptedPDFError(RuntimeError):
    """Raised when a PDF needs a password before it can be processed."""


def _resolved(path: str | Path) -> Path:
    return Path(path).expanduser().resolve()


def _text_tokens(path: Path) -> list[list[str]]:
    import pymupdf

    doc = pymupdf.open(str(path))
    try:
        return [doc[i].get_text().split() for i in range(doc.page_count)]
    finally:
        doc.close()


def stamp_page_numbers(path: str | Path, position: str = "bottom-center",
                       fmt: str = "ratio") -> None:
    """Write page numbers on every page of ``path`` (in place).

    ``position`` is ``<top|bottom>-<left|center|right>``; ``fmt`` is
    ``simple`` (``5``) or ``ratio`` (``5/22``).
    """
    import pymupdf

    path = _resolved(path)
    tmp = path.with_name(path.stem + ".pageno.pdf")
    doc = pymupdf.open(str(path))
    try:
        total = doc.page_count
        for index, page in enumerate(doc):
            text = (str(index + 1) if fmt == "simple"
                    else f"{index + 1}/{total}")
            rect = page.rect
            fontsize = max(8.0, min(11.0, rect.height * 0.014))
            width = pymupdf.get_text_length(
                text, fontname="helv", fontsize=fontsize)
            margin = 18
            if position.endswith("left"):
                x = margin
            elif position.endswith("right"):
                x = rect.width - margin - width
            else:
                x = (rect.width - width) / 2
            y = (margin + fontsize if position.startswith("top")
                 else rect.height - margin)
            page.insert_text((x, y), text, fontname="helv",
                             fontsize=fontsize, color=(0.45, 0.45, 0.45))
        doc.save(str(tmp), garbage=3, deflate=True)
    finally:
        doc.close()
    os.replace(tmp, path)


def _is_subsequence(small: list[str], big: list[str]) -> bool:
    it = iter(big)
    return all(token in it for token in small)


def verify_output(src: Path, out: Path) -> tuple[bool, list[str]]:
    """Structural check: same pages/sizes and no text was added or reordered."""
    warnings: list[str] = []
    try:
        with pikepdf.open(str(src)) as a, pikepdf.open(str(out)) as b:
            if len(a.pages) != len(b.pages):
                return False, [f"page count changed: {len(a.pages)} -> {len(b.pages)}"]
            for i, (pa, pb) in enumerate(zip(a.pages, b.pages)):
                if [float(v) for v in pa.MediaBox] != [float(v) for v in pb.MediaBox]:
                    warnings.append(f"page {i + 1}: page size changed")
    except Exception as exc:
        return False, [f"output cannot be reopened: {exc}"]

    try:
        before = _text_tokens(src)
        after = _text_tokens(out)
    except Exception as exc:
        return False, [f"text verification failed: {exc}"]

    for i, (old, new) in enumerate(zip(before, after)):
        if not _is_subsequence(new, old):
            warnings.append(f"page {i + 1}: output text is not a subset of the original")
    return not warnings, warnings


def clean_pdf(
    src: str | Path,
    dst: str | Path,
    options: Optional[CleanOptions] = None,
    password: Optional[str] = None,
    progress: Optional[Callable[[int, int], None]] = None,
    verify: bool = True,
) -> CleanResult:
    """Remove watermark objects from ``src`` and write the result to ``dst``.

    ``src`` is opened read-only and never modified; ``dst`` must be a different
    file.  Each removal is one of the supported methods described in
    :mod:`analysis`.
    """
    src, dst = _resolved(src), _resolved(dst)
    options = options or CleanOptions()
    result = CleanResult(source=src, output=None)

    if src == dst:
        result.error = "Refusing to overwrite the original file - choose another output path"
        return result
    if not src.exists():
        result.error = f"File not found: {src}"
        return result
    dst.parent.mkdir(parents=True, exist_ok=True)

    try:
        pdf = pikepdf.open(str(src), password=password or "")
    except pikepdf.PasswordError as exc:
        raise EncryptedPDFError("This PDF is password protected") from exc
    except Exception as exc:
        result.error = f"Cannot open PDF: {exc}"
        return result

    try:
        result.pages = len(pdf.pages)
        try:
            plans = build_document_plans(pdf, src, password)
        except RuntimeError as exc:
            if "password" in str(exc).lower():
                raise EncryptedPDFError("This PDF is password protected") from exc
            raise
        except Exception as exc:
            result.error = f"Analysis failed: {exc}"
            return result

        removed: dict[str, int] = {}
        for page_index, page in enumerate(pdf.pages):
            plan = plans.pages[page_index]
            instructions = list(pikepdf.parse_content_stream(page))
            spans, indices = [], []
            for item in plan.removals:
                if not options.enabled(item.kind):
                    continue
                if item.span is not None:
                    spans.append(item.span)
                elif item.index is not None:
                    indices.append(item.index)
                removed[item.kind] = removed.get(item.kind, 0) + 1

            annots = page.get("/Annots")
            if annots is not None:
                for idx, kind, _detail in sorted(plan.annots, key=lambda x: -x[0]):
                    if not options.enabled(kind):
                        continue
                    del annots[idx]
                    removed[kind] = removed.get(kind, 0) + 1
                if len(annots) == 0:
                    del page["/Annots"]

            if spans or indices:
                kept = S.apply_removals(instructions, spans, indices)
                page.Contents = pdf.make_stream(pikepdf.unparse_content_stream(kept))
                page.remove_unreferenced_resources()

            if progress:
                progress(page_index + 1, result.pages)

        if not options.keep_metadata:
            with pdf.open_metadata() as meta:
                meta.clear()
            for key in list(pdf.docinfo.keys()):
                del pdf.docinfo[key]

        pdf.save(str(dst))
        result.removed = removed
        result.output = dst
    except Exception as exc:
        result.error = f"Processing failed: {exc}"
        return result
    finally:
        pdf.close()

    if verify and result.ok:
        ok, warnings = verify_output(src, dst)
        result.verified = ok
        result.warnings = warnings
    if options.page_numbers and result.ok:
        try:
            stamp_page_numbers(dst, options.page_number_position,
                               options.page_number_format)
        except Exception as exc:
            result.warnings.append(f"Page numbers skipped: {exc}")
    return result
