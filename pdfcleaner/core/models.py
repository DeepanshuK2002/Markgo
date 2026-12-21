"""Data models shared by the PDF cleaning engine and the GUI."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

# Kinds of removable objects understood by the engine.
KIND_LABELS = {
    "artifact": "Tagged watermark layer",
    "overlay_image": "Decorative margin image",
    "logo": "Header / footer logo",
    "annotation": "Watermark annotation",
    "stamp": "Stamp annotation",
    "ocg": "Optional-content watermark layer",
    "text": "Repeated rotated / large text",
    "header": "Page header",
    "footer": "Page footer",
    "hyperlink": "Hyperlink annotation",
    "link_text": "Text connected to a hyperlink",
    "background": "Full-page background image",
    "copyright": "Copyright / ownership notice",
}

# Kinds the engine can remove automatically.
REMOVABLE_KINDS = {"artifact", "overlay_image", "logo", "annotation", "stamp", "ocg", "text",
                   "header", "footer", "hyperlink", "link_text"}

# Kinds that are only reported (never removed).
REPORT_ONLY_KINDS = {"background", "copyright"}

# Human readable name of the processing method used for each kind.
METHOD_LABELS = {
    "artifact": "Strip tagged watermark layer from the content stream",
    "overlay_image": "Drop decorative image draw from the content stream",
    "logo": "Drop the logo image draw from the content stream",
    "annotation": "Delete watermark annotation",
    "stamp": "Delete stamp annotation covering the page",
    "ocg": "Strip optional-content group from the content stream",
    "text": "Remove the text block that draws the repeated string",
    "header": "Remove the repeated text block in the page header band",
    "footer": "Remove the repeated text block in the page footer band",
    "hyperlink": "Delete the link annotation",
    "link_text": "Remove the text drawn inside a link area",
    "background": "Not removed - manual review recommended",
    "copyright": "Not removed - ownership notice is preserved",
}


@dataclass
class Finding:
    """One detected object or class of objects."""

    kind: str
    count: int
    detail: str
    pages: list[int] = field(default_factory=list)

    @property
    def label(self) -> str:
        return KIND_LABELS.get(self.kind, self.kind)

    @property
    def method(self) -> str:
        return METHOD_LABELS.get(self.kind, "")

    @property
    def removable(self) -> bool:
        return self.kind in REMOVABLE_KINDS


@dataclass
class DocumentAnalysis:
    path: Path
    pages: int = 0
    size_bytes: int = 0
    encrypted: bool = False
    error: Optional[str] = None
    producer: str = ""
    creator: str = ""
    findings: list[Finding] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.error is None and not self.encrypted

    @property
    def removable_kinds(self) -> set[str]:
        return {f.kind for f in self.findings if f.removable}

    def summary(self) -> str:
        if self.encrypted:
            return "Encrypted - password required"
        if self.error:
            return self.error
        if not self.findings:
            return "No watermark objects detected"
        return ", ".join(f"{f.label} ({f.count})" for f in self.findings)


@dataclass
class CleanOptions:
    """Which watermark categories may be removed."""

    artifact: bool = True
    overlay_image: bool = True
    logo: bool = True
    annotation: bool = True
    stamp: bool = True
    ocg: bool = True
    text: bool = True
    header: bool = False
    footer: bool = True
    hyperlink: bool = False
    link_text: bool = False
    keep_metadata: bool = True
    page_numbers: bool = False
    page_number_position: str = "bottom-center"
    page_number_format: str = "ratio"

    def enabled(self, kind: str) -> bool:
        return bool(getattr(self, kind, False))


@dataclass
class CleanResult:
    source: Path
    output: Optional[Path]
    pages: int = 0
    removed: dict[str, int] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    verified: bool = False
    error: Optional[str] = None

    @property
    def ok(self) -> bool:
        return self.error is None and self.output is not None

    @property
    def removed_total(self) -> int:
        return sum(self.removed.values())

    def removed_summary(self) -> str:
        if not self.removed:
            return "nothing removed"
        return ", ".join(f"{KIND_LABELS.get(k, k)} x{v}" for k, v in sorted(self.removed.items()))
