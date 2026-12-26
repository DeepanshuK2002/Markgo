"""Offscreen interaction smoke test for the redesigned GUI."""
import glob
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QPointF, QSettings, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtGui import QWheelEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QScrollArea  # noqa: E402

from pdfcleaner.gui.main_window import MainWindow, _ChromeButton  # noqa: E402
from pdfcleaner.gui.theme import load_fonts  # noqa: E402


def main() -> int:
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    load_fonts()
    QSettings("PDFCleaner", "PDF Cleaner").remove("ui")  # start from defaults
    window = MainWindow()
    window.resize(1240, 820)
    window.show()
    app.processEvents()

    candidates = (glob.glob(os.path.expanduser("~/OneDrive/Desktop/03_Prelims*"))
                  + glob.glob(os.path.expanduser("~/OneDrive/Desktop/*.pdf"))
                  + glob.glob(os.path.expanduser("~/pdfwm/*.pdf")))
    sample = next(p for p in candidates if Path(p).is_file())
    window.add_paths([Path(sample)])
    deadline = time.time() + 120
    while (window._preview_worker is not None and window._preview_worker.isRunning()
           and time.time() < deadline):
        app.processEvents()
        time.sleep(0.05)
    app.processEvents()

    assert window.file_list.isVisible(), "table appears once a file is queued"
    assert window.file_list.height() == window.table_scroll.viewport().height(), \
        "table fills the full available sidebar height"
    assert window.table_scroll.verticalScrollBar().maximum() == 0, \
        "no outer scrollbar when rows fit"
    assert not window.file_list._vbar.isVisible(), "no row scrollbar when rows fit"

    window.preview.set_mode("before")
    app.processEvents()
    # continuous scroll instead of page stepping
    wheel = QWheelEvent(QPointF(120, 200), QPointF(120, 200), QPoint(0, 0),
                        QPoint(0, -240), Qt.MouseButton.NoButton,
                        Qt.KeyboardModifier.NoModifier,
                        Qt.ScrollPhase.NoScrollPhase, False)
    QApplication.sendEvent(window.preview.compare, wheel)
    app.processEvents()
    assert window.preview.compare._scroll > 0, "wheel scrolls the page stack"
    window.preview.set_mode("after")
    app.processEvents()
    window.preview.set_mode("compare")
    app.processEvents()

    window._set_sidebar_visible(False)
    deadline = time.time() + 2.0
    while window._splitter.widget(1).isVisible() and time.time() < deadline:
        app.processEvents()
        time.sleep(0.02)
    assert not window._splitter.widget(1).isVisible()
    assert window._splitter.handle(1)._opacity < 0.05, "divider fades with the sidebar"
    # the divider toggle must remain so the sidebar can be reopened
    assert window.divider_btn.isVisible()
    assert window.divider_btn.x() >= 0
    assert not window.divider_btn.toolTip(), "no hover tooltip on sidebar icons"
    assert not window.shift_btn.toolTip(), "no hover tooltip on shift icon"
    window._set_sidebar_visible(True)
    deadline = time.time() + 2.0
    while window._splitter.handle(1)._opacity < 0.95 and time.time() < deadline:
        app.processEvents()
        time.sleep(0.02)
    app.processEvents()
    assert window._splitter.handle(1)._opacity > 0.95

    window._zoom_preview(1.15)
    assert abs(window.preview.compare.zoom() - 0.5 * 1.15) < 1e-6

    window.ocr_action.setChecked(True)
    assert window.ocr_action.isChecked()

    assert window.doc_label.text(), "title bar should show the selected file"

    # window controls: hover glows the container, never recolours the glyph
    chrome = window.findChildren(_ChromeButton)
    assert len(chrome) == 5, "merge, settings, minimize, maximize, close"
    for btn in chrome:
        assert btn.size().toTuple() == (_ChromeButton.SIZE, _ChromeButton.SIZE)
        key = btn.icon().cacheKey()
        btn._animate(1.0)
        deadline = time.time() + 1.0
        while btn._glow < 0.9 and time.time() < deadline:
            app.processEvents()
            time.sleep(0.02)
        assert btn._glow > 0.9, "hover glow animates on the container"
        assert btn.icon().cacheKey() == key, "hover must not touch the SVG icon"
        btn._animate(0.0)

    window.file_list.select(0)
    app.processEvents()
    window._remove_selected()
    app.processEvents()
    assert len(window._paths) == 0
    assert not window.file_list.isVisible(), "table hides when the queue is empty"

    # ---- merge view (fully separate from watermark) -------------------
    # add a watermark file first so we can prove merge doesn't touch it
    window.add_paths([Path(sample)])
    app.processEvents()
    wm_count = len(window._paths)
    wm_name = window.file_list.details(0).get("name")
    assert wm_count == 1

    right_wm = window._splitter.sizes()[1]
    window._toggle_merge_mode()
    app.processEvents()
    assert window._merge_mode
    # merge starts independent (no watermark queue leaked in)
    assert window.merge_grid.count() == 0, "merge queue starts separate"
    assert window.merge_out_row.name_edit.text() == "", "merge name starts empty"
    assert window.drop_header.isVisible(), "dashed add row shown in merge view"
    assert window.merge_out_row.isVisible(), "output row shown in merge view"
    assert window.clean_btn.text() == "Merge PDFs"
    assert not window.merge_grid.isVisible(), "card grid hidden while empty"
    assert not window.file_list.isVisible(), "watermark table hidden in merge view"
    assert window.merge_add_btn.isVisible(), "big centred button while queue empty"
    # same right-sidebar width as the watermark page
    assert window._splitter.sizes()[1] == right_wm, "sidebar width identical"
    # dashed add row sits above the output name in the right sidebar
    side_layout = window._splitter.widget(1).layout()
    hdr_i = side_layout.indexOf(window.drop_header)
    out_i = side_layout.indexOf(window.merge_out_row)
    assert 0 <= hdr_i < out_i, "dashed add row above the output name"

    # fewer than two PDFs -> simple message
    window.add_paths([Path(sample)])
    app.processEvents()
    window._merge_clicked()
    app.processEvents()
    assert window.warning_label.text() == "Add at least two PDFs to merge."

    # add files while in merge mode -> only merge queue changes
    other = Path(tempfile.gettempdir()) / "txtwm.pdf"
    if not other.exists():
        import pymupdf
        doc = pymupdf.open()
        doc.new_page().insert_text((72, 72), "Second sample PDF")
        doc.save(other)
        doc.close()
    window.add_paths([Path(sample), other])
    app.processEvents()
    assert window.merge_grid.count() == 2
    assert len(window._paths) == wm_count, "watermark queue untouched by merge adds"
    assert window.file_list.details(0).get("name") == wm_name
    assert window.merge_out_row.name_edit.text() == Path(sample).name, \
        "merge output name defaults to first merge PDF"
    assert not window.merge_add_btn.isVisible(), "big button hides once files exist"
    assert not window.merge_drop_hint.isVisible(), "hint text hides once files exist"
    assert window.merge_scroll.isVisible(), "card grid shown once files exist"
    assert len(window.merge_grid._cards) == 2, "one preview card per PDF"

    # reorder affects merge only
    order = window.merge_grid.order()
    window.merge_grid._reorder_to(order[0], window.merge_grid.count())
    app.processEvents()
    assert window.merge_grid.order()[-1] == order[0], "rows reorder"
    assert window._paths[0] == Path(sample), "watermark order untouched"

    # merging writes the prefixed file into the merged folder
    target = window._merged_output_path()
    if target.exists():
        target.unlink()
    window._merge_clicked()
    app.processEvents()
    assert target.exists(), "merged PDF written"
    assert target.name.startswith("Merged "), "saved filename gets the prefix"
    assert target.parent.name == "Merged pdf", "separate merged folder"
    assert window.warning_label.text() == "Downloaded", "simple download message"
    assert window.doc_label.text() == "Downloaded", \
        "status replaces the file name in the top bar"
    assert window.merge_result_list.count() == 1, "only the merged file in result table"
    assert window.merge_result_list.details(0)["name"] == target.name
    assert window.merge_result_list.details(0)["take_to_watermark"]
    assert window.merge_result_scroll.isVisible()

    # no duplicate downloads: clicking again just reports "Already present"
    window._merge_clicked()
    app.processEvents()
    assert window.warning_label.text() == "Already present", "no duplicate output"
    assert window.merge_result_list.count() == 1

    # card 3-dot menu: Select / Preview / Info
    from pdfcleaner.gui.widgets import _CardMenu, _InfoPopup
    first_id = window.merge_grid.order()[0]
    first_card = window.merge_grid._cards[first_id]
    assert not hasattr(first_card, "eye_btn"), "eye icon removed from card"
    assert first_card.dots_btn.isVisible(), "primary 3 vertical dots on card"
    assert not window.merge_trash_btn.isVisible(), "trash hidden before selecting"
    first_card.dots_btn.click()
    app.processEvents()
    card_menu = next(m for m in window.findChildren(_CardMenu) if m.isVisible())
    assert [c._text for c in card_menu.findChildren(
        type(card_menu.layout().itemAt(0).widget()))] == \
        ["Select", "Preview", "Info"], "3 card options"
    # Select -> multi-select mode; trash appears below the + icon
    card_menu.layout().itemAt(0).widget().mouseReleaseEvent(
        QMouseEvent(QMouseEvent.Type.MouseButtonRelease, QPoint(5, 5),
                    Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                    Qt.KeyboardModifier.NoModifier))
    app.processEvents()
    assert window.merge_grid.is_selection_mode(), "card Select enters selection mode"
    assert window.merge_trash_btn.isVisible(), "trash appears below + icon"
    assert window.merge_trash_btn.x() == window.add_circle_btn.x()
    assert window.merge_trash_btn.y() == window.add_circle_btn.y() + 38
    # Info popup includes the current PDF location
    first_card.dots_btn.click()
    app.processEvents()
    card_menu = next(m for m in window.findChildren(_CardMenu) if m.isVisible())
    card_menu.layout().itemAt(2).widget().mouseReleaseEvent(
        QMouseEvent(QMouseEvent.Type.MouseButtonRelease, QPoint(5, 5),
                    Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                    Qt.KeyboardModifier.NoModifier))
    app.processEvents()
    info_popup = next((p for p in window.findChildren(_InfoPopup)
                       if p.isVisible()), None)
    assert info_popup is not None, "card Info popup opens"
    info_texts = [l.text() for l in info_popup.findChildren(QLabel)]
    assert "Location" in info_texts and any(
        str(window.merge_grid.path_at(first_id)) in t for t in info_texts), \
        "info popup shows current location"
    info_popup.close()
    app.processEvents()
    window.merge_grid.clear_selection()
    app.processEvents()
    assert not window.merge_trash_btn.isVisible(), "trash hides after deselect"

    # card 3-dot Preview: scrollable full-PDF popup stays in merge mode
    first_id = window.merge_grid.order()[0]
    # build the preview dialog directly to avoid a blocking modal loop
    from pdfcleaner.gui.main_window import _MergePreviewDialog
    dlg = _MergePreviewDialog(window.merge_grid.path_at(first_id), window)
    dlg.show()
    app.processEvents()
    scroll = dlg.findChild(QScrollArea)
    assert scroll is not None, "preview popup scrolls"
    labels = [l for l in dlg.findChildren(QLabel) if l.pixmap()]
    assert labels, "pages rendered in popup"
    win_geo = window.geometry()
    assert abs(dlg.x() - win_geo.x() - int(win_geo.width() * 0.01)) <= 2, \
        "preview popup has 1% side margin"
    assert abs(dlg.y() - win_geo.y() - int(win_geo.height() * 0.02)) <= 2, \
        "preview popup has 2% top margin"
    assert abs(win_geo.y() + win_geo.height() - dlg.y() - dlg.height()
               - int(win_geo.height() * 0.02)) <= 2, "2% bottom margin"
    assert dlg.x() >= win_geo.x() and dlg.y() >= win_geo.y()
    assert dlg.x() + dlg.width() <= win_geo.x() + win_geo.width()
    assert dlg.y() + dlg.height() <= win_geo.y() + win_geo.height()
    assert all(l.pixmap().height() <= scroll.viewport().height()
               and l.pixmap().width() <= scroll.viewport().width()
               for l in labels), "whole page fits in preview viewport"
    assert dlg.zoom_label.text() == "100%"
    dlg.zoom_in()
    app.processEvents()
    assert dlg.zoom_label.text() == "125%", "zoom in available"
    dlg.zoom_fit()
    app.processEvents()
    assert dlg.zoom_label.text() == "100%", "fit restores whole page"
    dlg.close()
    assert window._merge_mode, "card preview does not leave merge view"

    # merge-only sort cycle: name -> time -> default
    ordered = window.merge_grid.paths()
    window._cycle_merge_sort()
    app.processEvents()
    assert window._merge_sort_mode == 1
    assert window.merge_grid.paths() == sorted(
        ordered, key=lambda p: p.name.lower()), "sorted by name"
    window._cycle_merge_sort()
    app.processEvents()
    assert window._merge_sort_mode == 2
    window._cycle_merge_sort()
    app.processEvents()
    assert window._merge_sort_mode == 0
    assert window.merge_grid.paths() == ordered, "third click restores default"
    assert window.sort_btn.isVisible(), "sort icon shown in merge mode"
    assert not window.sort_btn.toolTip(), "no hover info on sort icon"
    assert not window.add_circle_btn.toolTip(), "no hover info on + icon"
    assert not window.merge_trash_btn.toolTip(), "no hover info on trash icon"
    assert not first_card.dots_btn.toolTip(), "no hover info on card dots"
    assert (window.divider_btn.x() + window.divider_btn.width()
            >= window._splitter.widget(0).width() - 20), \
        "merge icons stay at the right margin"

    # watermark queue still intact after merge
    assert len(window._paths) == wm_count
    assert window.file_list.details(0).get("name") == wm_name

    window._exit_merge_mode()
    app.processEvents()
    assert not window._merge_mode
    assert not window.sort_btn.isVisible(), "sort icon is merge-only"
    assert not window.merge_result_scroll.isVisible()
    assert window.drop_header.isVisible()
    assert window.clean_btn.text() == "Clean PDFs"
    assert window._splitter.sizes()[1] == right_wm, "sidebar width restored"
    # watermark icons on the left margin; merge icons on the right margin;
    # they never jump across repeated mode switches
    for _ in range(3):
        window._toggle_merge_mode()
        app.processEvents()
        assert (window.divider_btn.x() + window.divider_btn.width()
                >= window._splitter.widget(0).width() - 20), "right margin in merge"
        window._toggle_merge_mode()
        app.processEvents()
        assert window.divider_btn.x() <= 20, "left margin in watermark"

    # plus add-more button: visible only after at least one file
    assert window.add_circle_btn.isVisible(), "plus shown with files"
    assert not window.add_circle_btn.icon().isNull(), "plus icon loaded"
    assert window.add_circle_btn.iconSize().width() > \
        window.divider_btn.iconSize().width(), "plus icon slightly enlarged"
    assert window.add_circle_btn.y() > window.shift_btn.y(), "below sidebar icons"
    assert (window.add_circle_btn.objectName()
            == window.divider_btn.objectName()), "same hover as sidebar collapse"
    # sort is merge-only: no vertical gap reserved for it on the watermark page
    assert (window.add_circle_btn.y() - (window.shift_btn.y() + window.shift_btn.height())
            == 8), "no sort-space gap on the watermark page"
    assert (window.divider_btn.x() <= 20
            and window.shift_btn.x() == window.divider_btn.x()
            and window.add_circle_btn.x() == window.divider_btn.x()), \
        "watermark icons pinned to the left margin"
    window._remove_rows(list(range(window.file_list.count())))
    app.processEvents()
    assert not window.add_circle_btn.isVisible(), "plus hidden when empty"

    # header vertical 3-dot menu: Delete selected / Merge selected
    window.add_paths([Path(sample), other])
    app.processEvents()
    assert hasattr(window.file_list, "_header_more_rect"), "header 3-dot button"
    assert not hasattr(window.file_list, "_header_delete_rect"), "no header delete icon"
    from pdfcleaner.gui.widgets import _HeaderMoreMenu, _RowMenu, _RowMenuItem
    assert not hasattr(window.file_list, "_header_check_rect"), \
        "no select-all checkbox in header"
    menu = _HeaderMoreMenu(1, 2, window.file_list)
    items = [i for i in menu.findChildren(_RowMenuItem)]
    assert [i._text for i in items] == [
        "Select all", "Delete selected", "Merge selected"]
    assert items[0]._enabled and items[1]._enabled and not items[2]._enabled, \
        "Merge selected needs more than one PDF"
    menu.close()
    menu = _HeaderMoreMenu(2, 2, window.file_list)
    items = [i for i in menu.findChildren(_RowMenuItem)]
    assert all(i._enabled for i in items)
    menu.close()
    # Select all in the dropdown selects every row (same as the old checkbox)
    window.file_list._toggle_select_all()
    app.processEvents()
    assert sorted(window.file_list.selected_indices()) == [0, 1]
    # both dropdowns stay inside the window frame
    frame = window.frameGeometry()
    for rect in (window.file_list._header_more_rect(),
                 window.file_list._dots_rect(window.file_list.HEADER_H)):
        ev = QMouseEvent(QMouseEvent.Type.MouseButtonPress, rect.center(),
                         Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.NoModifier)
        window.file_list.mousePressEvent(ev)
        app.processEvents()
        pop = next(m for m in QApplication.topLevelWidgets()
                   if isinstance(m, (_HeaderMoreMenu, _RowMenu))
                   and m.isVisible())
        g = pop.geometry()
        assert (g.left() >= frame.left() and g.right() <= frame.right()
                and g.top() >= frame.top() and g.bottom() <= frame.bottom()), \
            "dropdown stays inside the software frame"
        pop.close()
    for item_id in list(window.merge_grid.order()):
        window.merge_grid.remove(item_id)
    app.processEvents()
    window.file_list.select(0)
    ev = QMouseEvent(QMouseEvent.Type.MouseButtonPress,
                     QPoint(10, window.file_list.HEADER_H
                            + window.file_list.ROW_H + 10),
                     Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.ControlModifier)
    window.file_list.mousePressEvent(ev)
    app.processEvents()
    assert sorted(window.file_list.selected_indices()) == [0, 1]
    window._merge_selected_files()
    app.processEvents()
    assert window._merge_mode, "Merge selected navigates to merge page"
    assert set(window.merge_grid.paths()) == {
        Path(sample).resolve(), other.resolve()}, \
        "only the two selected PDFs sent to merge"
    window._exit_merge_mode()
    app.processEvents()

    # frame roundness: square while maximized, rounded while windowed
    root = window.centralWidget()
    window._set_frame_rounded(True)
    assert bool(root.property("maxed")), "maximized -> square frame"
    window._set_frame_rounded(False)
    assert not bool(root.property("maxed")), "windowed -> rounded frame"

    # top-bar transient status: replaces the file name for 2.5 s, then restores
    window._set_doc_title("quarterly.pdf")
    app.processEvents()
    assert window.doc_label.text() == "quarterly.pdf"
    window._show_warning("Downloaded")
    app.processEvents()
    assert window.doc_label.text() == "Downloaded", "status shown in top bar"
    assert window._warning_timer.interval() == 2500, "status lasts ~2.5 seconds"
    window._hide_warning()
    app.processEvents()
    assert window.doc_label.text() == "quarterly.pdf", "file name reappears"

    # sticky header: only rows scroll, and only when they exceed the space
    import pymupdf
    old_limit = window.max_import
    window.max_import = 40
    extras = []
    for i in range(16):
        extra = Path(tempfile.gettempdir()) / f"markgo_scroll_{i}.pdf"
        if not extra.exists():
            doc = pymupdf.open()
            doc.new_page().insert_text((72, 72), f"Scroll sample {i}")
            doc.save(extra)
            doc.close()
        extras.append(extra)
    window.add_paths(extras)
    app.processEvents()
    assert window.file_list.height() == window.table_scroll.viewport().height(), \
        "table keeps filling the sidebar with many rows"
    assert window.table_scroll.verticalScrollBar().maximum() == 0, \
        "outer table scroll area never scrolls"
    assert window.file_list._vbar.isVisible(), "row scrollbar appears when needed"
    window.file_list._vbar.setValue(2 * window.file_list.ROW_H)
    app.processEvents()
    assert window.file_list._row_at(10) == -1, "header never scrolls away"
    assert window.file_list._row_at(window.file_list.HEADER_H + 5) == 2, \
        "row hit-testing follows the scroll offset"
    ev = QMouseEvent(QMouseEvent.Type.MouseButtonPress,
                     QPoint(10, window.file_list.HEADER_H + 5),
                     Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier)
    window.file_list.mousePressEvent(ev)
    app.processEvents()
    assert window.file_list.current_index() == 2, "click hits the scrolled row"
    window.max_import = old_limit

    # ---- continuous multi-PDF preview + sidebar sync -------------------
    window._remove_rows(list(range(window.file_list.count())))
    app.processEvents()
    multi_dir = Path(tempfile.gettempdir()) / "markgo_smoke_multi"
    multi_dir.mkdir(exist_ok=True)
    multi_paths = []
    for name, count in (("z_Multi_One.pdf", 2), ("a_Multi_Two.pdf", 1),
                        ("m_Multi_Three.pdf", 2)):
        p = multi_dir / name
        if not p.exists():
            doc = pymupdf.open()
            for i in range(count):
                doc.new_page().insert_text((72, 72), f"{name} {i + 1}")
            doc.save(p)
            doc.close()
        multi_paths.append(p)
    window.add_paths(multi_paths)
    app.processEvents()
    assert [window.file_list.details(i)["name"]
            for i in range(3)] == [p.name for p in multi_paths], \
        "table keeps exact add order"
    window.file_list._toggle_select_all()
    app.processEvents()
    deadline = time.time() + 60
    while (window._preview_worker is not None
           and window._preview_worker.isRunning() and time.time() < deadline):
        app.processEvents()
        time.sleep(0.02)
    app.processEvents()
    cmp = window.preview.compare
    assert [d["title"] for d in cmp._documents] == [p.name for p in multi_paths], \
        "all selected PDFs appear sequentially in table order"
    assert [len(d["before"]) for d in cmp._documents] == [2, 1, 2], \
        "every page of every PDF is rendered in order"
    layout = cmp._layout_docs
    for i, doc in enumerate(layout):
        assert doc["title_rect"].bottom() <= doc["rects"][0][0].top()
        assert doc["title_rect"].left() == doc["rects"][0][0].left()
        if i < 2:
            assert doc["divider_y"] is not None
            assert doc["bottom"] < doc["divider_y"] < layout[i + 1]["top"]
    assert cmp.active_document_index() == 0
    assert window.file_list.active_row() == 0
    assert window.doc_label.text() == multi_paths[0].name
    cmp._set_scroll(layout[1]["top"] + 10)
    app.processEvents()
    assert window.file_list.active_row() == 1, \
        "sidebar glow follows the PDF visible in the preview"
    assert window.doc_label.text() == multi_paths[1].name
    cmp._set_scroll(layout[2]["top"] + 10)
    app.processEvents()
    assert window.file_list.active_row() == 2
    cmp._set_scroll(0)
    app.processEvents()
    assert window.file_list.active_row() == 0
    # header menu: Select all becomes Unselect all once every row is selected
    from pdfcleaner.gui.widgets import _HeaderMoreMenu, _RowMenuItem
    menu = _HeaderMoreMenu(3, 3, window.file_list)
    assert [i._text for i in menu.findChildren(_RowMenuItem)][0] == "Unselect all"
    menu.close()
    window.file_list._toggle_select_all()
    app.processEvents()
    assert not window.file_list.selected_indices()
    assert window.file_list.active_row() == -1

    print("interactions OK")
    sys.stdout.flush()
    # Bypass PySide6's interpreter-shutdown teardown (crashes without app.exec).
    os._exit(0)


if __name__ == "__main__":
    raise SystemExit(main())
