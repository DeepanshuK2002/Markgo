"""Low level helpers to inspect and rewrite PDF content streams.

Everything works on the instruction list returned by
:func:`pikepdf.parse_content_stream`, so a page whose content is split over
several streams is treated as one logical stream.
"""
from __future__ import annotations

import re
from typing import Iterable, Iterator, Optional

import pikepdf

IDENTITY = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def mat_mul(m: tuple, n: tuple) -> tuple:
    """Multiply two PDF matrices (``m`` applied after ``n``)."""
    a1, b1, c1, d1, e1, f1 = m
    a2, b2, c2, d2, e2, f2 = n
    return (
        a1 * a2 + b1 * c2,
        a1 * b2 + b1 * d2,
        c1 * a2 + d1 * c2,
        c1 * b2 + d1 * d2,
        e1 * a2 + f1 * c2 + e2,
        e1 * b2 + f1 * d2 + f2,
    )


def pdf_string(value) -> str:
    """Decode a PDF string operand to text (PDFDocEncoding approximated)."""
    try:
        return bytes(value).decode("latin-1", "replace")
    except Exception:
        return str(value)


def _string_text(value) -> Optional[str]:
    """Text of a string operand, or None when the operand is a number."""
    if isinstance(value, (int, float)):
        return None
    try:
        return bytes(value).decode("latin-1", "replace")
    except Exception:
        return None


def norm_text(text: str) -> str:
    """Collapse whitespace so strings drawn glyph by glyph still match."""
    return re.sub(r"\s+", " ", text).strip()


def instruction_text(ins) -> str:
    """Text shown by a text showing operator ('' when it shows nothing)."""
    op = str(ins.operator)
    if op == "Tj":
        return pdf_string(ins.operands[0]) if ins.operands else ""
    if op in ("'", '"'):
        return pdf_string(ins.operands[-1]) if ins.operands else ""
    if op == "TJ":
        parts = []
        for item in ins.operands[0] if ins.operands else []:
            text = _string_text(item)
            if text is not None:
                parts.append(text)
        return "".join(parts)
    return ""


def is_show_text(ins) -> bool:
    return str(ins.operator) in ("Tj", "TJ", "'", '"')


def is_watermark_bdc(operands) -> bool:
    if not operands or str(operands[0]) != "/Artifact":
        return False
    if len(operands) < 2:
        return False
    props = operands[1]
    try:
        return str(props.get("/Subtype")) == "/Watermark"
    except Exception:
        return False


def marked_content_ranges(instructions: list) -> Iterator[tuple[int, int]]:
    """Yield ``(start, end)`` ranges of /Artifact watermark blocks."""
    stack: list[tuple[bool, int]] = []
    for i, ins in enumerate(instructions):
        op = str(ins.operator)
        if op == "BDC":
            stack.append((is_watermark_bdc(ins.operands), i))
        elif op == "BMC":
            stack.append((False, i))
        elif op == "EMC" and stack:
            is_wm, start = stack.pop()
            if is_wm:
                yield start, i + 1


def ocg_ranges(instructions: list, ocg_names: dict[str, str], matches) -> Iterator[tuple[int, int, str]]:
    """Yield ranges of marked-content blocks belonging to matching OCGs.

    ``ocg_names`` maps a resource name (``/OC0``) to the OCG display name.
    ``matches`` is a predicate on the display name.
    """
    stack: list[tuple[Optional[str], int]] = []
    for i, ins in enumerate(instructions):
        op = str(ins.operator)
        if op in ("BDC", "BMC"):
            name = None
            if op == "BDC" and len(ins.operands) >= 2:
                tag, props = ins.operands[0], ins.operands[1]
                if str(tag) == "/OC":
                    if isinstance(props, pikepdf.Name):
                        name = ocg_names.get(str(props))
                    else:
                        try:
                            name = str(props.get("/Name", ""))
                        except Exception:
                            name = None
            stack.append((name, i))
        elif op == "EMC" and stack:
            name, start = stack.pop()
            if name is not None and matches(name):
                yield start, i + 1, name


def text_block_ranges(instructions: list) -> Iterator[tuple[int, int]]:
    """Yield ``(start, end)`` for every ``BT ... ET`` block."""
    start = None
    for i, ins in enumerate(instructions):
        op = str(ins.operator)
        if op == "BT":
            start = i
        elif op == "ET" and start is not None:
            yield start, i + 1
            start = None


def block_style(instructions: list, start: int, end: int) -> dict:
    """Collect text state used inside a BT..ET block."""
    size = 0.0
    rotated = False
    color = (0.0, 0.0, 0.0)
    shown: list[str] = []
    for ins in instructions[start:end]:
        op = str(ins.operator)
        if op == "Tf" and len(ins.operands) >= 2:
            try:
                size = max(size, float(ins.operands[1]))
            except Exception:
                pass
        elif op == "Tm" and len(ins.operands) == 6:
            a, b, c, d = (float(v) for v in ins.operands[:4])
            if abs(b) > 0.01 or abs(c) > 0.01:
                rotated = True
        elif op == "rg" and len(ins.operands) == 3:
            color = tuple(float(v) for v in ins.operands)
        elif op == "g" and len(ins.operands) == 1:
            v = float(ins.operands[0])
            color = (v, v, v)
        elif op == "k" and len(ins.operands) == 4:
            c, m, y, k = (float(v) for v in ins.operands)
            color = ((1 - c) * (1 - k), (1 - m) * (1 - k), (1 - y) * (1 - k))
        elif is_show_text(ins):
            shown.append(instruction_text(ins))
    return {
        "size": size,
        "rotated": rotated,
        "color": color,
        "text": norm_text("".join(shown)),
        "light": all(ch >= 0.6 for ch in color),
    }


def merge_ranges(ranges: Iterable[tuple[int, int]]) -> list[tuple[int, int]]:
    """Sort and merge overlapping instruction ranges."""
    out: list[list[int]] = []
    for start, end in sorted(ranges):
        if out and start <= out[-1][1]:
            out[-1][1] = max(out[-1][1], end)
        else:
            out.append([start, end])
    return [(a, b) for a, b in out]


def apply_removals(instructions: list, ranges: Iterable[tuple[int, int]], indices: Iterable[int]) -> list:
    """Return the instruction list without the given ranges / indices."""
    drop = set(indices)
    for start, end in merge_ranges(ranges):
        drop.update(range(start, end))
    return [ins for i, ins in enumerate(instructions) if i not in drop]


def page_size(page) -> tuple[float, float]:
    box = page.MediaBox
    return float(box[2]) - float(box[0]), float(box[3]) - float(box[1])


def image_xobjects(page) -> dict:
    """Map resource name -> image XObject for a page."""
    out = {}
    res = page.Resources
    if "/XObject" not in res:
        return out
    for name, obj in res.XObject.items():
        try:
            if obj.get("/Subtype") == "/Image":
                out[str(name)] = obj
        except Exception:
            pass
    return out
