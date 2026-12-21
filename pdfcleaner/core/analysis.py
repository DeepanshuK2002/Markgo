"""Structural analysis of a PDF: what can be removed and how.

The analyzer does not modify anything.  It produces, per page, a
:class:`PagePlan` describing every watermark object found together with the
processing method that would remove it.  The cleaning engine executes the very
same plans, so what the GUI shows is exactly what gets removed.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

import pikepdf

from . import stream as S
from .imageutil import is_banner_like
from .models import DocumentAnalysis, Finding

# Names of optional content groups that suggest a watermark layer.
OCG_KEYWORDS = ("watermark", "stamp", "logo", "draft", "confidential",
                "sample", "overlay", "seal", "mark")

# Text that signals an ownership notice: never removed.
OWNERSHIP_PATTERN = re.compile(r"©|copyright|all rights reserved|owned by|licensed to", re.IGNORECASE)

# Fraction of the page height (from each edge) that counts as the header /
# footer band.  Running heads and feet live in these margins.
EDGE_BAND = 0.14


@dataclass
class PlannedRemoval:
    kind: str
    detail: str
    span: Optional[tuple[int, int]] = None   # instruction range [start, end)
    index: Optional[int] = None              # single instruction


@dataclass
class PagePlan:
    page_index: int
    removals: list[PlannedRemoval] = field(default_factory=list)
    annots: list[tuple[int, str, str]] = field(default_factory=list)  # (index, kind, detail)
    report_only: list[Finding] = field(default_factory=list)

    def by_kind(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for item in self.removals:
            counts[item.kind] = counts.get(item.kind, 0) + 1
        for _idx, kind, _detail in self.annots:
            counts[kind] = counts.get(kind, 0) + 1
        return counts


@dataclass
class DocumentPlans:
    pages: list[PagePlan]
    repeated_texts: dict[str, int]
    ownership_texts: dict[str, int]


def is_ownership_text(text: str) -> bool:
    return bool(OWNERSHIP_PATTERN.search(text))


def _fitz_document(path: Path, password: Optional[str]):
    import pymupdf

    doc = pymupdf.open(str(path))
    if doc.needs_pass:
        if password:
            doc.authenticate(password)
        else:
            doc.close()
            raise RuntimeError("password required")
    return doc


def repeated_text_candidates(doc, min_ratio: float = 0.6) -> tuple[dict[str, int], dict[str, int]]:
    """Find strings repeated over most pages, split into watermark vs ownership.

    Only spans that look like a watermark (rotated, very large or very light)
    are considered, so ordinary body text repeated in headers is ignored.
    """
    counts: dict[str, set[int]] = {}
    for pno in range(doc.page_count):
        try:
            page = doc[pno]
            data = page.get_text("dict")
        except Exception:
            continue
        for block in data.get("blocks", []):
            for line in block.get("lines", []):
                direction = line.get("dir", (1, 0))
                rotated = abs(direction[0] - 1) > 0.01 or abs(direction[1]) > 0.01
                for span in line.get("spans", []):
                    text = S.norm_text(span.get("text", ""))
                    if len(text) < 2:
                        continue
                    size = float(span.get("size", 0))
                    color = int(span.get("color", 0))
                    r, g, b = (color >> 16) & 255, (color >> 8) & 255, color & 255
                    light = min(r, g, b) >= 150
                    if not (rotated or size >= 24 or light):
                        continue
                    counts.setdefault(text, set()).add(pno)

    threshold = max(2, math.ceil(min_ratio * max(doc.page_count, 1)))
    watermark: dict[str, int] = {}
    ownership: dict[str, int] = {}
    for text, pages in counts.items():
        if len(pages) < threshold:
            continue
        if is_ownership_text(text):
            ownership[text] = len(pages)
        elif not text.isdigit():
            watermark[text] = len(pages)
    return watermark, ownership


def _band_key(text: str) -> str:
    """Collapse digit runs so 'Page 3 of 21' and 'Page 4 of 21' share a key."""
    return re.sub(r"\d+", "#", text).strip()


def _band_key_ok(key: str) -> bool:
    """A header/footer key must be real words, not a stray glyph.

    Documents draw text glyph by glyph, so the top band yields fragments like
    ``'-'`` or ``'2027'``; matching those would eat body text elsewhere.
    """
    return len(key) >= 3 and bool(re.search(r"[A-Za-z]", key))


def _text_origins(instructions: list) -> dict[int, tuple[float, float]]:
    """Baseline origin (PDF coords, y grows up) of each ``BT..ET`` block.

    Tracks the CTM stack and the text matrices so a block's first shown glyph
    can be placed on the page - that is what tells a running header from body
    text.
    """
    origins: dict[int, tuple[float, float]] = {}
    ctm = S.IDENTITY
    stack: list[tuple] = []
    tm = S.IDENTITY
    tlm = S.IDENTITY
    leading = 0.0
    block_start: Optional[int] = None
    pending = False

    def record() -> None:
        tx, ty = tm[4], tm[5]
        origins[block_start] = (ctm[0] * tx + ctm[2] * ty + ctm[4],
                                ctm[1] * tx + ctm[3] * ty + ctm[5])

    for i, ins in enumerate(instructions):
        op = str(ins.operator)
        if op == "q":
            stack.append(ctm)
        elif op == "Q":
            if stack:
                ctm = stack.pop()
        elif op == "cm" and len(ins.operands) == 6:
            ctm = S.mat_mul(tuple(float(v) for v in ins.operands), ctm)
        elif op == "BT":
            tm = tlm = S.IDENTITY
            block_start = i
            pending = True
        elif op == "ET":
            block_start = None
            pending = False
        elif block_start is None:
            continue
        elif op == "Tm" and len(ins.operands) == 6:
            tm = tlm = tuple(float(v) for v in ins.operands)
        elif op in ("Td", "TD") and len(ins.operands) >= 2:
            tx, ty = float(ins.operands[0]), float(ins.operands[1])
            if op == "TD":
                leading = -ty
            tlm = S.mat_mul((1, 0, 0, 1, tx, ty), tlm)
            tm = tlm
        elif op == "T*":
            tlm = S.mat_mul((1, 0, 0, 1, 0, -leading), tlm)
            tm = tlm
        elif op == "TL" and ins.operands:
            try:
                leading = float(ins.operands[0])
            except Exception:
                pass
        elif op == '"' and len(ins.operands) >= 3:
            try:
                leading = float(ins.operands[0])
            except Exception:
                pass
            tlm = S.mat_mul((1, 0, 0, 1, 0, -leading), tlm)
            tm = tlm
            if pending:
                record()
                pending = False
        elif op == "'":
            tlm = S.mat_mul((1, 0, 0, 1, 0, -leading), tlm)
            tm = tlm
            if pending:
                record()
                pending = False
        elif S.is_show_text(ins) and pending:
            record()
            pending = False
    return origins


def _band_lines(instructions: list, origins: dict[int, tuple[float, float]],
                height: float) -> list[dict]:
    """Group edge-band ``BT..ET`` blocks into visual lines.

    Producers draw running heads glyph by glyph, so one line arrives as many
    little blocks (``'Modern History'``, ``'-03'``).  Blocks whose baselines
    sit within a couple of points of each other are one line; returns
    ``[{"kind", "y", "spans": [(start, end)], "text"}, ...]``.
    """
    items: list[tuple[str, float, float, int, int, str]] = []
    for start, end in S.text_block_ranges(instructions):
        origin = origins.get(start)
        if origin is None:
            continue
        x, y = origin
        if y >= (1 - EDGE_BAND) * height:
            kind = "header"
        elif y <= EDGE_BAND * height:
            kind = "footer"
        else:
            continue
        style = S.block_style(instructions, start, end)
        text = style["text"]
        if not text or style["rotated"] or style["size"] >= 24 or len(text) > 300:
            continue  # rotated / large text belongs to the watermark detector
        items.append((kind, y, x, start, end, text))

    lines: list[dict] = []
    for kind, y, x, start, end, text in sorted(items, key=lambda t: (t[0], t[1], t[2])):
        target = None
        for line in reversed(lines):
            if line["kind"] != kind:
                continue
            if abs(line["y"] - y) <= 4.0:
                target = line
                break
        if target is None:
            target = {"kind": kind, "y": y, "parts": []}
            lines.append(target)
        target["parts"].append((x, start, end, text))

    for line in lines:
        line["parts"].sort(key=lambda p: p[0])
        line["x0"] = line["parts"][0][0]
        line["x1"] = line["parts"][-1][0] + 40
        line["spans"] = [(s, e) for _x, s, e, _t in line["parts"]]
        line["text"] = S.norm_text(" ".join(t for _x, _s, _e, t in line["parts"]))
        del line["parts"]
    return lines


def _extend(box, x: float, y: float):
    if box is None:
        return [x, y, x, y]
    box[0] = min(box[0], x)
    box[1] = min(box[1], y)
    box[2] = max(box[2], x)
    box[3] = max(box[3], y)
    return box


def _rule_ranges(instructions: list, kind: str, y: float, x0: float, x1: float,
                 height: float) -> list[tuple[int, int]]:
    """Instruction ranges of thin rules drawn along a header/footer line.

    Underlines and separator rules are not text, so removing the text block
    leaves the line behind.  Paths painted as a thin horizontal stroke inside
    the same band, close to the line's baseline and overlapping its width are
    returned as removable spans.
    """
    ctm = S.IDENTITY
    stack = [S.IDENTITY]
    start = None
    box = None
    ranges: list[tuple[int, int]] = []
    for i, ins in enumerate(instructions):
        op = str(ins.operator)
        if op == "q":
            stack.append(ctm)
        elif op == "Q":
            if len(stack) > 1:
                ctm = stack.pop()
        elif op == "cm" and len(ins.operands) == 6:
            try:
                ctm = S.mat_mul(tuple(float(v) for v in ins.operands), ctm)
            except Exception:
                pass
        elif op in ("m", "l") and len(ins.operands) >= 2:
            try:
                x, yy = float(ins.operands[0]), float(ins.operands[1])
            except Exception:
                continue
            if start is None:
                start = i
            box = _extend(box, ctm[0] * x + ctm[2] * yy + ctm[4],
                          ctm[1] * x + ctm[3] * yy + ctm[5])
        elif op == "re" and len(ins.operands) >= 4:
            try:
                x, yy, w, h = (float(v) for v in ins.operands[:4])
            except Exception:
                continue
            if start is None:
                start = i
            for px, py in ((x, yy), (x + w, yy), (x, yy + h), (x + w, yy + h)):
                box = _extend(box, ctm[0] * px + ctm[2] * py + ctm[4],
                              ctm[1] * px + ctm[3] * py + ctm[5])
        elif op in ("S", "s", "f", "F", "f*", "B", "B*", "b", "b*"):
            if box is not None and start is not None:
                bx0, by0, bx1, by1 = box
                in_band = ((by1 <= EDGE_BAND * height + 6) if kind == "footer"
                           else (by0 >= (1 - EDGE_BAND) * height - 6))
                near = abs((by0 + by1) / 2 - y) <= 16
                overlap = bx1 >= x0 - 6 and bx0 <= x1 + 6
                thin = (by1 - by0) <= 4
                if in_band and near and overlap and thin and (bx1 - bx0) > 8:
                    ranges.append((start, i + 1))
            start = None
            box = None
        elif op == "n":
            start = None
            box = None
    return ranges


def band_text_candidates(pdf: pikepdf.Pdf,
                         min_ratio: float = 0.5) -> tuple[set[str], set[str]]:
    """Strings repeated in the header / footer band across most pages.

    Returns ``(header_keys, footer_keys)`` with digit runs collapsed to ``#``
    so page numbering counts as one repeated footer.  Needs at least two
    pages: a single page gives no evidence that edge text is a running head
    rather than body copy.
    """
    page_count = len(pdf.pages)
    threshold = max(2, math.ceil(min_ratio * page_count))
    if page_count < 2:
        return set(), set()

    headers: dict[str, int] = {}
    footers: dict[str, int] = {}
    for page in pdf.pages:
        try:
            _width, height = S.page_size(page)
            instructions = list(pikepdf.parse_content_stream(page))
        except Exception:
            continue
        if height <= 0:
            continue
        origins = _text_origins(instructions)
        seen: set[str] = set()
        for line in _band_lines(instructions, origins, height):
            key = _band_key(line["text"])
            if not key or key in seen or not _band_key_ok(key):
                continue
            seen.add(key)
            table = headers if line["kind"] == "header" else footers
            table[key] = table.get(key, 0) + 1

    header_keys = {k for k, n in headers.items() if n >= threshold}
    footer_keys = {k for k, n in footers.items() if n >= threshold}
    return header_keys, footer_keys


def connected_link_texts(doc) -> dict[int, set[str]]:
    """Text drawn inside small hyperlink areas, per page.

    Large link areas (tables of contents, whole paragraphs) are ignored so the
    connected-text option only targets short link labels such as branding or
    advertising strips.
    """
    import pymupdf

    result: dict[int, set[str]] = {}
    for pno in range(doc.page_count):
        try:
            page = doc[pno]
            links = [link for link in page.get_links() if link.get("from") is not None]
            if not links:
                continue
            page_area = abs(page.rect.width * page.rect.height) or 1.0
            spans = []
            for block in page.get_text("dict").get("blocks", []):
                for line in block.get("lines", []):
                    for span in line.get("spans", []):
                        text = S.norm_text(span.get("text", ""))
                        if text:
                            spans.append((pymupdf.Rect(span["bbox"]), text))
            found: set[str] = set()
            for link in links:
                rect = pymupdf.Rect(link["from"])
                if rect.is_empty or rect.width * rect.height > 0.15 * page_area:
                    continue
                inside = [text for span_rect, text in spans if span_rect.intersects(rect)]
                joined = S.norm_text(" ".join(inside))
                if 2 <= len(joined) <= 300:
                    found.add(joined)
            if found:
                result[pno] = found
        except Exception:
            continue
    return result


def _ocg_names(page) -> dict[str, str]:
    names: dict[str, str] = {}
    try:
        props = page.Resources.get("/Properties")
    except Exception:
        return names
    if not props:
        return names
    for resname, obj in props.items():
        try:
            names[str(resname)] = str(obj.get("/Name", ""))
        except Exception:
            names[str(resname)] = ""
    return names


def _ocg_matches(name: str) -> bool:
    low = name.lower()
    return any(word in low for word in OCG_KEYWORDS)


def _same_watermark_text(block_text: str, repeated: set[str]) -> Optional[str]:
    if not block_text:
        return None
    if block_text in repeated:
        return block_text
    # glyph-by-glyph drawing: the block may hold only part of the string
    for candidate in repeated:
        if block_text and block_text in candidate:
            return candidate
    return None


def build_page_plan(page, page_index: int, repeated_texts: dict[str, int],
                    link_texts: Optional[set[str]] = None,
                    header_keys: Optional[set[str]] = None,
                    footer_keys: Optional[set[str]] = None) -> PagePlan:
    """Detect removable objects on one page."""
    plan = PagePlan(page_index)
    width, height = S.page_size(page)
    instructions = list(pikepdf.parse_content_stream(page))
    images = S.image_xobjects(page)
    repeated = set(repeated_texts)
    link_texts = link_texts or set()
    header_keys = header_keys or set()
    footer_keys = footer_keys or set()
    origins = _text_origins(instructions) if (header_keys or footer_keys) else {}

    # 0. running header / footer lines repeated across the document ---------
    band_spans: set[int] = set()
    if origins:
        for line in _band_lines(instructions, origins, height):
            key = _band_key(line["text"])
            table = header_keys if line["kind"] == "header" else footer_keys
            if key not in table:
                continue
            if is_ownership_text(line["text"]):
                plan.report_only.append(Finding(
                    "copyright", 1,
                    f"ownership notice {line['text'][:70]!r} in the page "
                    f"{line['kind']} - preserved",
                    [page_index + 1],
                ))
                continue
            detail = f"{line['kind']} line {line['text'][:70]!r}"
            for span in line["spans"]:
                plan.removals.append(PlannedRemoval(line["kind"], detail, span))
                band_spans.update(range(span[0], span[1]))
            for span in _rule_ranges(instructions, line["kind"], line["y"],
                                     line["x0"], line["x1"], height):
                if span[0] in band_spans:
                    continue
                plan.removals.append(PlannedRemoval(
                    line["kind"], f"rule along the {line['kind']} line", span))
                band_spans.update(range(span[0], span[1]))

    # 1. tagged watermark layers -------------------------------------------
    for start, end in S.marked_content_ranges(instructions):
        plan.removals.append(
            PlannedRemoval("artifact", "tagged /Artifact /Subtype /Watermark block", (start, end))
        )

    # 2. optional-content watermark layers ---------------------------------
    for start, end, name in S.ocg_ranges(instructions, _ocg_names(page), _ocg_matches):
        plan.removals.append(
            PlannedRemoval("ocg", f"optional-content layer named {name!r}", (start, end))
        )

    # 3. decorative margin images and full page background images ----------
    ctm = S.IDENTITY
    stack = [S.IDENTITY]
    mc: list[str] = []
    for i, ins in enumerate(instructions):
        op = str(ins.operator)
        if op == "q":
            stack.append(ctm)
        elif op == "Q":
            if stack:
                ctm = stack.pop()
        elif op == "cm" and len(ins.operands) == 6:
            ctm = S.mat_mul(tuple(float(v) for v in ins.operands), ctm)
        elif op in ("BDC", "BMC"):
            mc.append(str(ins.operands[0]) if ins.operands else "")
        elif op == "EMC":
            if mc:
                mc.pop()
        elif op == "Do" and ins.operands:
            name = str(ins.operands[0])
            obj = images.get(name)
            if obj is None:
                continue
            x0, y0 = ctm[4], ctm[5]
            x1, y1 = x0 + ctm[0], y0 + ctm[3]
            iw, ih = abs(x1 - x0), abs(y1 - y0)
            bottom, top = min(y0, y1), max(y0, y1)
            in_real_mc = any(tag not in ("/Artifact", "") for tag in mc)
            covers_page = iw >= 0.9 * width and ih >= 0.9 * height
            if covers_page and page_index > 0:
                plan.report_only.append(Finding(
                    "background", 1,
                    "image covering the whole page - review manually (not removed)",
                    [page_index + 1],
                ))
                continue
            in_margin = bottom <= 70 or top >= height - 70
            wide_strip = iw >= 0.5 * width and ih <= 45 and iw >= 8 * max(ih, 1.0)
            if not in_real_mc and in_margin and wide_strip and is_banner_like(obj):
                plan.removals.append(PlannedRemoval(
                    "overlay_image",
                    f"banner image {name} drawn at the page edge ({iw:.0f}x{ih:.0f} pt)",
                    index=i,
                ))
                continue
            # a small image pinned to the page edge is a running logo
            logo_like = (iw <= 0.5 * width and ih <= 0.2 * height
                         and (top >= height - 110 or bottom <= 110))
            if logo_like and not covers_page:
                plan.removals.append(PlannedRemoval(
                    "logo",
                    f"logo image {name} at the page edge ({iw:.0f}x{ih:.0f} pt)",
                    index=i,
                ))

    # 4. repeated rotated / large / light text ------------------------------
    for start, end in S.text_block_ranges(instructions):
        if band_spans and all(i in band_spans for i in range(start, end)):
            continue  # already removed as a header / footer line
        style = S.block_style(instructions, start, end)
        match = _same_watermark_text(style["text"], repeated)
        if match and (style["rotated"] or style["size"] >= 24 or style["light"]):
            plan.removals.append(PlannedRemoval(
                "text", f"text block drawing {match!r}", (start, end)
            ))
            continue
        block_text = style["text"]

        if len(block_text) >= 4 and block_text not in repeated:
            if any(block_text in link for link in link_texts):
                plan.removals.append(PlannedRemoval(
                    "link_text", f"text block {block_text[:70]!r} drawn inside a link area",
                    (start, end),
                ))

    # 5. annotations -------------------------------------------------------
    annots = page.get("/Annots")
    if annots:
        page_area = width * height
        for idx, annot in enumerate(annots):
            try:
                subtype = str(annot.get("/Subtype", ""))
                rect = annot.get("/Rect")
                area = 0.0
                if rect is not None:
                    area = abs(float(rect[2]) - float(rect[0])) * abs(float(rect[3]) - float(rect[1]))
                if subtype == "/Watermark":
                    plan.annots.append((idx, "annotation", "watermark annotation"))
                elif subtype == "/Stamp" and page_area and area / page_area >= 0.25:
                    plan.annots.append((idx, "stamp", "stamp annotation covering the page"))
                elif subtype == "/Link":
                    uri = ""
                    try:
                        action = annot.get("/A")
                        if action is not None:
                            uri = str(action.get("/URI", ""))
                    except Exception:
                        uri = ""
                    detail = "hyperlink annotation" + (f" to {uri}" if uri else "")
                    plan.annots.append((idx, "hyperlink", detail))
            except Exception:
                continue

    return plan


def build_document_plans(pdf: pikepdf.Pdf, path: Path, password: Optional[str] = None) -> DocumentPlans:
    doc = _fitz_document(path, password)
    try:
        repeated, ownership = repeated_text_candidates(doc)
        linked = connected_link_texts(doc)
    finally:
        doc.close()
    header_keys, footer_keys = band_text_candidates(pdf)
    pages = [build_page_plan(page, i, repeated, linked.get(i),
                             header_keys, footer_keys)
             for i, page in enumerate(pdf.pages)]
    return DocumentPlans(pages=pages, repeated_texts=repeated, ownership_texts=ownership)


def aggregate_findings(plans: DocumentPlans) -> list[Finding]:
    """Roll per-page plans up into document level findings."""
    collected: dict[str, Finding] = {}

    def add(kind: str, detail: str, page_index: int, count: int = 1) -> None:
        finding = collected.get(kind)
        if finding is None:
            collected[kind] = Finding(kind, count, detail, [page_index + 1])
        else:
            finding.count += count
            if page_index + 1 not in finding.pages:
                finding.pages.append(page_index + 1)

    for plan in plans.pages:
        for item in plan.removals:
            add(item.kind, item.detail, plan.page_index)
        for _idx, kind, detail in plan.annots:
            add(kind, detail, plan.page_index)
        for item in plan.report_only:
            add(item.kind, item.detail, plan.page_index)

    for text, pages in plans.ownership_texts.items():
        add("copyright", f"{text!r} on {pages} pages", 0, pages)

    order = ["artifact", "overlay_image", "annotation", "stamp", "ocg", "text",
             "header", "footer", "background", "copyright"]
    return sorted(collected.values(), key=lambda f: order.index(f.kind) if f.kind in order else 99)


def analyze_pdf(path: str | Path, password: Optional[str] = None,
                progress: Optional[Callable[[int, int], None]] = None) -> DocumentAnalysis:
    """Inspect a PDF and report every watermark-like object found."""
    path = Path(path)
    result = DocumentAnalysis(path=path, size_bytes=path.stat().st_size if path.exists() else 0)
    try:
        pdf = pikepdf.open(str(path), password=password or "")
    except pikepdf.PasswordError:
        result.encrypted = True
        return result
    except Exception as exc:  # unreadable file
        result.error = f"Cannot open PDF: {exc}"
        return result

    try:
        result.pages = len(pdf.pages)
        try:
            result.producer = str(pdf.docinfo.get("/Producer", "")) if pdf.docinfo else ""
            result.creator = str(pdf.docinfo.get("/Creator", "")) if pdf.docinfo else ""
        except Exception:
            pass
        if password:
            # fitz needs the password too; pass it through
            plans = build_document_plans(pdf, path, password)
        else:
            plans = build_document_plans(pdf, path)
        result.findings = aggregate_findings(plans)
    except Exception as exc:
        result.error = f"Analysis failed: {exc}"
    finally:
        pdf.close()
    return result
