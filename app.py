"""Entry point: ``python app.py`` or the packaged PDFCleaner.exe."""
from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from pdfcleaner.gui.main_window import MainWindow
from pdfcleaner.gui.theme import app_icon, load_fonts


def _set_windows_app_id() -> None:
    """Give Windows an explicit AppUserModelID so the taskbar uses our icon."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "Markgo.Desktop.PDFCleaner")
    except Exception:
        pass


def main() -> int:
    _set_windows_app_id()
    app = QApplication(sys.argv)
    app.setApplicationName("PDF Cleaner")
    app.setOrganizationName("PDFCleaner")
    app.setStyle("Fusion")
    load_fonts()
    app.setWindowIcon(app_icon())
    window = MainWindow()
    window.showMaximized()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
