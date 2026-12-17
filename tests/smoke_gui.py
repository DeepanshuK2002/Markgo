"""Offscreen interaction smoke test for the redesigned GUI."""
import glob
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QPointF, QSettings, Qt  # noqa: E402
from PySide6.QtGui import QWheelEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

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

    sample = next(iter(glob.glob(os.path.expanduser("~/OneDrive/Desktop/03_Prelims*"))))
    window.add_paths([Path(sample)])
    deadline = time.time() + 120
    while (window._preview_worker is not None and window._preview_worker.isRunning()
           and time.time() < deadline):
        app.processEvents()
        time.sleep(0.05)
    app.processEvents()

    assert window.file_list.isVisible(), "table appears once a file is queued"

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
    assert len(chrome) == 4, "settings, minimize, maximize, close"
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

    print("interactions OK")
    sys.stdout.flush()
    # Bypass PySide6's interpreter-shutdown teardown (crashes without app.exec).
    os._exit(0)


if __name__ == "__main__":
    raise SystemExit(main())
