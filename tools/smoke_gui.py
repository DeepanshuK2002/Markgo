"""Headless smoke test of the GUI pipeline (run with QT_QPA_PLATFORM=offscreen)."""
import glob
import os
import sys
import tempfile
import time
from pathlib import Path

from PySide6.QtWidgets import QApplication

from pdfcleaner.gui.main_window import MainWindow
from pdfcleaner.gui.theme import QSS

app = QApplication(sys.argv)
app.setStyleSheet(QSS)
window = MainWindow()
window.show()

sample = next(iter(glob.glob(os.path.expanduser("~/OneDrive/Desktop/03_Prelims*"))), None)
if not sample:
    print("sample not available")
    sys.exit(1)
window.add_paths([Path(sample)])
app.processEvents()

# wait for the preview worker
deadline = time.time() + 120
while window._preview_worker is not None and window._preview_worker.isRunning() and time.time() < deadline:
    app.processEvents()
    time.sleep(0.05)
app.processEvents()
print("preview rows:", window.table.rowCount())
print("watermarks cell:", window.table.item(0, 3).text())
print("details chars:", len(window.preview.details.toPlainText()))

# run a batch into a temp folder
out = Path(tempfile.mkdtemp()) / "cleaned"
window._output_dir = out
window._user_picked_output = True
window.output_edit.setText(str(out))
window._start_batch()
deadline = time.time() + 180
while window._batch_worker is not None and time.time() < deadline:
    app.processEvents()
    time.sleep(0.05)
app.processEvents()
print("batch finished:", window._batch_worker is None)
print("status:", window.status_label.text())
print("outputs:", [p.name for p in out.glob("*.pdf")] if out.exists() else [])
print("report:", [p.name for p in out.glob("processing_report*")] if out.exists() else [])
