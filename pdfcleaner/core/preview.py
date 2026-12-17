"""Render PDF pages to images for the before/after preview."""
from __future__ import annotations

from pathlib import Path

import pymupdf


def render_page(path: str | Path, page_index: int = 0, dpi: int = 110, max_width: int = 900):
    """Render one page to a PIL image, scaled down to ``max_width`` pixels."""
    doc = pymupdf.open(str(path))
    try:
        if page_index >= doc.page_count:
            page_index = 0
        page = doc[page_index]
        zoom = dpi / 72.0
        pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
        image = pix.pil_image()
    finally:
        doc.close()
    if image.width > max_width:
        ratio = max_width / image.width
        image = image.resize((max_width, max(1, int(image.height * ratio))))
    return image


def render_pages(path: str | Path, dpi: int = 110, max_width: int = 900,
                 limit: int = 150) -> list:
    """Render every page of a document in one open (for the scrolling preview)."""
    doc = pymupdf.open(str(path))
    images = []
    try:
        zoom = dpi / 72.0
        matrix = pymupdf.Matrix(zoom, zoom)
        for index in range(min(doc.page_count, limit)):
            pix = doc[index].get_pixmap(matrix=matrix, alpha=False)
            image = pix.pil_image()
            if image.width > max_width:
                ratio = max_width / image.width
                image = image.resize(
                    (max_width, max(1, int(image.height * ratio))))
            images.append(image)
    finally:
        doc.close()
    return images


def page_count(path: str | Path) -> int:
    doc = pymupdf.open(str(path))
    try:
        return doc.page_count
    finally:
        doc.close()
