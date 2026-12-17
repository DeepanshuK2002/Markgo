"""Optional OCR step, powered by OCRmyPDF when it is installed."""
from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path


class OcrUnavailable(RuntimeError):
    """OCRmyPDF (or one of its dependencies) is not installed."""


def ocr_available() -> bool:
    return shutil.which("ocrmypdf") is not None


def add_ocr_layer(path: str | Path, language: str = "eng") -> None:
    """Add a searchable OCR text layer in place, keeping existing text.

    OCRmyPDF is invoked with ``--skip-text`` so pages that already contain
    text are left untouched; only image-only pages are OCRed.
    """
    if not ocr_available():
        raise OcrUnavailable("OCRmyPDF is not installed or not on PATH")
    path = Path(path)
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "ocr.pdf"
        cmd = ["ocrmypdf", "--skip-text", "--output-type", "pdf", "-l", language,
               str(path), str(out)]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(f"OCR failed: {proc.stderr.strip()[-400:]}")
        shutil.move(str(out), str(path))
