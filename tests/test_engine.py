"""Engine tests: run with ``pytest`` from the project folder."""
from __future__ import annotations

import glob
import os
from pathlib import Path

import pikepdf
import pymupdf
import pytest

from pdfcleaner.core import (
    CleanOptions,
    EncryptedPDFError,
    analyze_pdf,
    clean_pdf,
    verify_output,
)

SAMPLES = Path(os.environ.get("PDF_CLEANER_SAMPLES", r"C:\Users\profd\pdfwm"))
WATERMARKED = next(iter(glob.glob(os.path.expanduser("~/OneDrive/Desktop/03_Prelims*"))), None)


def _text(path: Path) -> list[list[str]]:
    doc = pymupdf.open(str(path))
    try:
        return [doc[i].get_text().split() for i in range(doc.page_count)]
    finally:
        doc.close()


def _image_draw_count(path: Path) -> int:
    """Count image Do operators in the page content streams."""
    total = 0
    with pikepdf.open(str(path)) as pdf:
        for page in pdf.pages:
            data = page.Contents.read_bytes() if not isinstance(page.Contents, pikepdf.Array) \
                else b"".join(s.read_bytes() for s in page.Contents)
            total += data.count(b" Do")
    return total


def _has_watermark_tag(path: Path) -> bool:
    with pikepdf.open(str(path)) as pdf:
        for page in pdf.pages:
            streams = page.Contents if isinstance(page.Contents, pikepdf.Array) else [page.Contents]
            for s in streams:
                if b"/Subtype /Watermark" in s.read_bytes():
                    return True
    return False


@pytest.fixture(scope="module")
def cleaned_sample(tmp_path_factory):
    if not WATERMARKED:
        pytest.skip("sample watermarked PDF not available")
    out = tmp_path_factory.mktemp("clean") / "cleaned.pdf"
    result = clean_pdf(WATERMARKED, out)
    assert result.ok, result.error
    return Path(WATERMARKED), out, result


def test_analysis_reports_watermarks():
    if not WATERMARKED:
        pytest.skip("sample PDF not available")
    analysis = analyze_pdf(WATERMARKED)
    assert analysis.ok
    assert analysis.pages == 21
    kinds = {f.kind for f in analysis.findings}
    assert "artifact" in kinds
    assert "overlay_image" in kinds


def test_cleaning_removes_watermark_layers(cleaned_sample):
    src, out, result = cleaned_sample
    assert not _has_watermark_tag(out)
    assert result.removed.get("artifact", 0) == 21 * 3  # three tagged layers per page
    assert result.removed.get("overlay_image", 0) == 21


def test_cleaning_preserves_content_and_metadata(cleaned_sample):
    src, out, _ = cleaned_sample
    before, after = _text(src), _text(out)
    assert len(before) == len(after)
    for old, new in zip(before, after):
        it = iter(old)
        assert all(tok in it for tok in new), "output text must be a subset of the original"
    # only the two real figure images remain (page 7 and the Sikh timeline);
    # the 63 tagged logo draws and the 21 footer banners are gone
    assert _image_draw_count(out) == 2
    with pikepdf.open(str(src)) as a, pikepdf.open(str(out)) as b:
        assert len(a.pages) == len(b.pages)
        assert str(a.docinfo.get("/Producer", "")) == str(b.docinfo.get("/Producer", ""))
        assert str(a.docinfo.get("/CreationDate", "")) == str(b.docinfo.get("/CreationDate", ""))


def test_verification_passes(cleaned_sample):
    src, out, _ = cleaned_sample
    ok, warnings = verify_output(src, out)
    assert ok, warnings


def test_refuses_to_overwrite_original(tmp_path):
    if not WATERMARKED:
        pytest.skip("sample PDF not available")
    src = Path(WATERMARKED)
    result = clean_pdf(src, src)
    assert not result.ok
    assert "overwrite" in (result.error or "").lower()


def test_disabled_categories_are_kept(cleaned_sample, tmp_path):
    src, _, _ = cleaned_sample
    out = tmp_path / "kept.pdf"
    options = CleanOptions(artifact=False, overlay_image=False,
                           header=False, footer=False)
    result = clean_pdf(src, out, options)
    assert result.ok
    assert result.removed == {}
    assert _has_watermark_tag(out)


def test_encrypted_pdf_is_detected(tmp_path):
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Secret")
    encrypted = tmp_path / "encrypted.pdf"
    doc.save(str(encrypted), encryption=pymupdf.PDF_ENCRYPT_AES_256,
             user_pw="secret", owner_pw="owner")
    doc.close()

    analysis = analyze_pdf(encrypted)
    assert analysis.encrypted and not analysis.ok

    with pytest.raises(EncryptedPDFError):
        clean_pdf(encrypted, tmp_path / "out.pdf")


def test_annotation_watermark_is_removed(tmp_path):
    src = tmp_path / "annot.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Real content")
    doc.save(str(src))
    doc.close()

    with pikepdf.open(str(src), allow_overwriting_input=True) as pdf:
        annot = pdf.make_indirect(pikepdf.Dictionary(
            Type=pikepdf.Name("/Annot"),
            Subtype=pikepdf.Name("/Watermark"),
            Rect=pikepdf.Array([100, 100, 400, 300]),
            Contents=pikepdf.String("CONFIDENTIAL"),
        ))
        pdf.pages[0].Annots = pdf.make_indirect(pikepdf.Array([annot]))
        pdf.save()

    analysis = analyze_pdf(src)
    assert any(f.kind == "annotation" for f in analysis.findings), analysis.findings

    out = tmp_path / "annot_clean.pdf"
    result = clean_pdf(src, out)
    assert result.ok
    assert result.removed.get("annotation", 0) == 1
    with pikepdf.open(str(out)) as pdf:
        annots = pdf.pages[0].get("/Annots")
        assert not annots


def test_ocg_watermark_is_removed(tmp_path):
    src = tmp_path / "ocg.pdf"
    doc = pymupdf.open()
    doc.new_page(width=595, height=842)
    doc.save(str(src))
    doc.close()

    content = b"q 1 0 0 1 80 400 cm /OC /MC0 BDC BT /F1 48 Tf 0.8 g (DRAFT) Tj ET EMC Q\n" \
              b"BT /F1 12 Tf 0 g 72 700 Td (Body text) Tj ET\n"
    with pikepdf.open(str(src), allow_overwriting_input=True) as pdf:
        page = pdf.pages[0]
        page.Contents = pdf.make_stream(content)
        font = pdf.make_indirect(pikepdf.Dictionary(
            Type=pikepdf.Name("/Font"), Subtype=pikepdf.Name("/Type1"),
            BaseFont=pikepdf.Name("/Helvetica")))
        ocg = pdf.make_indirect(pikepdf.Dictionary(
            Type=pikepdf.Name("/OCG"), Name=pikepdf.String("Watermark")))
        page.Resources = pikepdf.Dictionary(
            Font=pikepdf.Dictionary(F1=font),
            Properties=pikepdf.Dictionary(MC0=ocg),
        )
        pdf.save()

    analysis = analyze_pdf(src)
    assert any(f.kind == "ocg" for f in analysis.findings), analysis.findings

    out = tmp_path / "ocg_clean.pdf"
    result = clean_pdf(src, out)
    assert result.ok
    assert result.removed.get("ocg", 0) == 1
    with pikepdf.open(str(out)) as pdf:
        assert b"DRAFT" not in pdf.pages[0].Contents.read_bytes()
        assert b"Body text" in pdf.pages[0].Contents.read_bytes()


def test_repeated_text_watermark_is_removed(tmp_path):
    src = tmp_path / "textwm.pdf"
    doc = pymupdf.open()
    for i in range(4):
        page = doc.new_page()
        page.insert_text((72, 160), f"Chapter {i + 1}")
        page.insert_text((300, 500), "DRAFT COPY", fontsize=48,
                         color=(0.85, 0.85, 0.85), rotate=90)
    doc.save(str(src))
    doc.close()

    analysis = analyze_pdf(src)
    assert any(f.kind == "text" for f in analysis.findings), analysis.findings

    out = tmp_path / "textwm_clean.pdf"
    result = clean_pdf(src, out)
    assert result.ok
    assert result.removed.get("text", 0) >= 4
    after = _text(out)
    assert all("DRAFT" not in " ".join(page) for page in after)
    assert any("Chapter" in " ".join(page) for page in after)


def test_hyperlinks_and_connected_text_are_optional(tmp_path):
    src = tmp_path / "link.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Body paragraph")
    rect = pymupdf.Rect(72, 100, 220, 120)
    page.insert_text((76, 114), "CLICK HERE")
    page.insert_link({"kind": pymupdf.LINK_URI, "from": rect, "uri": "https://example.com"})
    doc.save(str(src))
    doc.close()

    analysis = analyze_pdf(src)
    kinds = {f.kind for f in analysis.findings}
    assert "hyperlink" in kinds, analysis.findings
    assert "link_text" in kinds, analysis.findings

    # By default links are preserved.
    out_keep = tmp_path / "keep_links.pdf"
    kept = clean_pdf(src, out_keep)
    assert kept.ok
    assert "hyperlink" not in kept.removed
    with pikepdf.open(str(out_keep)) as pdf:
        assert pdf.pages[0].get("/Annots")

    out = tmp_path / "link_clean.pdf"
    options = CleanOptions(hyperlink=True, link_text=True)
    result = clean_pdf(src, out, options)
    assert result.ok
    assert result.removed.get("hyperlink", 0) == 1
    assert result.removed.get("link_text", 0) == 1
    with pikepdf.open(str(out)) as pdf:
        assert not pdf.pages[0].get("/Annots")
    text = " ".join(_text(out)[0])
    assert "CLICK HERE" not in text
    assert "Body paragraph" in text


def test_header_and_footer_are_removed_as_separate_kinds(tmp_path):
    src = tmp_path / "bands.pdf"
    doc = pymupdf.open()
    for i in range(5):
        page = doc.new_page()
        # running head near the top edge, running foot near the bottom edge
        page.insert_text((72, 30), "Quarterly Report - ACME Corp",
                         fontsize=9, color=(0.4, 0.4, 0.4))
        page.insert_text((72, 810), f"Page {i + 1} of 5",
                         fontsize=9, color=(0.4, 0.4, 0.4))
        # body copy in the middle must survive
        page.insert_text((72, 400), f"Body paragraph {i + 1} with real content.")
    doc.save(str(src))
    doc.close()

    analysis = analyze_pdf(src)
    kinds = {f.kind for f in analysis.findings}
    assert "header" in kinds and "footer" in kinds, analysis.findings

    out = tmp_path / "bands_clean.pdf"
    result = clean_pdf(src, out, CleanOptions(header=True, footer=True))
    assert result.ok
    assert result.removed.get("header", 0) == 5
    assert result.removed.get("footer", 0) == 5

    pages = _text(out)
    for page in pages:
        joined = " ".join(page)
        assert "Quarterly Report" not in joined
        assert "Page" not in joined or "of 5" not in joined
        assert "Body paragraph" in joined

    # each option can also be switched off on its own
    out2 = tmp_path / "bands_footer_only.pdf"
    result2 = clean_pdf(src, out2, CleanOptions(header=False))
    assert result2.ok
    assert result2.removed.get("header", 0) == 0
    assert result2.removed.get("footer", 0) == 5
    joined0 = " ".join(_text(out2)[0])
    assert "Quarterly Report" in joined0
    assert "Body paragraph" in joined0


def test_ownership_notice_is_never_removed(tmp_path):
    src = tmp_path / "owner.pdf"
    doc = pymupdf.open()
    for i in range(4):
        page = doc.new_page()
        page.insert_text((72, 72), f"Page {i + 1} content")
        page.insert_text((200, 500), "\u00a9 Example Publisher - All rights reserved",
                         fontsize=30, color=(0.8, 0.8, 0.8), rotate=90)
    doc.save(str(src))
    doc.close()

    analysis = analyze_pdf(src)
    assert any(f.kind == "copyright" for f in analysis.findings), analysis.findings
    assert not any(f.kind == "text" for f in analysis.findings)

    out = tmp_path / "owner_clean.pdf"
    clean_pdf(src, out)
    assert "Example Publisher" in " ".join(_text(out)[0])


def test_page_numbers_are_stamped(cleaned_sample, tmp_path):
    src, _, _ = cleaned_sample
    out = tmp_path / "numbered.pdf"
    options = CleanOptions(page_numbers=True, page_number_format="ratio")
    result = clean_pdf(src, out, options)
    assert result.ok, result.error
    doc = pymupdf.open(str(out))
    try:
        total = doc.page_count
        assert f"1/{total}" in doc[0].get_text()
        assert f"{total}/{total}" in doc[total - 1].get_text()
    finally:
        doc.close()


def test_footer_text_and_rule_are_removed(tmp_path):
    src = tmp_path / "footer_rule.pdf"
    doc = pymupdf.open()
    for i in range(4):
        page = doc.new_page(width=595, height=842)
        page.insert_text((72, 700), f"Body text page {i + 1}", fontsize=12)
        page.insert_text((72, 815), "Forum Learning Centre - admissions@forumias.com",
                         fontsize=8)
        page.draw_line((72, 818), (400, 818), color=(0, 0, 0), width=0.6)
    doc.save(str(src))
    doc.close()

    analysis = analyze_pdf(src)
    assert any(f.kind == "footer" for f in analysis.findings), analysis.findings

    out = tmp_path / "footer_clean.pdf"
    result = clean_pdf(src, out)
    assert result.ok
    doc = pymupdf.open(str(out))
    try:
        for page in doc:
            assert "Forum Learning Centre" not in page.get_text()
            assert not page.get_drawings(), "the footer rule must go too"
    finally:
        doc.close()


def test_logo_image_is_optional(tmp_path):
    import io

    from PIL import Image

    src = tmp_path / "logo.pdf"
    doc = pymupdf.open()
    buffer = io.BytesIO()
    Image.new("RGB", (60, 30), (200, 0, 0)).save(buffer, "PNG")
    png = buffer.getvalue()
    for i in range(3):
        page = doc.new_page(width=595, height=842)
        page.insert_text((72, 400), f"Body {i + 1}")
        page.insert_image(pymupdf.Rect(40, 20, 140, 70), stream=png)
    doc.save(str(src))
    doc.close()

    analysis = analyze_pdf(src)
    assert any(f.kind == "logo" for f in analysis.findings), analysis.findings

    default_out = tmp_path / "logo_default.pdf"
    result = clean_pdf(src, default_out)
    assert result.ok
    assert result.removed.get("logo", 0) == 3, "logos are on by default"

    out = tmp_path / "logo_clean.pdf"
    result = clean_pdf(src, out, CleanOptions(logo=False))
    assert result.ok
    assert result.removed.get("logo", 0) == 0
