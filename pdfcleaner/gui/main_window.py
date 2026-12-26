"""Main window of the offline PDF cleaner (wireframe home page)."""
from __future__ import annotations

import io
import os
import sys
import tempfile
from pathlib import Path
from typing import Optional

from PySide6.QtCore import (
    Qt, QEvent, QThread, QTimer, QSize, QUrl, QVariantAnimation, QRect, QRectF,
    QPoint, QSettings, QStandardPaths, Signal,
)
from PySide6.QtGui import (
    QAction, QActionGroup, QColor, QDesktopServices, QFontMetrics, QIcon,
    QKeySequence, QPainter, QPainterPath, QPen, QPixmap, QCursor,
)
from PySide6.QtWidgets import (
    QApplication, QDialog, QFileDialog, QFrame, QGraphicsOpacityEffect,
    QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox,
    QProgressBar, QPushButton, QScrollArea, QSpinBox, QSplitter, QSplitterHandle,
    QToolButton, QToolTip, QVBoxLayout, QWidget, QWidgetAction,
)

from .. import __version__
from ..core.analysis import analyze_pdf
from ..core.batch import BatchProcessor, BatchReport, Job
from ..core.engine import clean_pdf
from ..core.merge import merge_pdf
from ..core.models import CleanOptions, DocumentAnalysis
from ..core.ocr import ocr_available
from ..core.preview import page_count, render_pages
from . import theme
from .widgets import (
    FileList, PreviewPanel, Push3DButton, _InfoPopup, _Scrim, _paint_scrim,
    MergeDropZone, MergeGrid, MergeOutputRow, human_size,
)


def _png_bytes(image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


_REMOVAL_CHOICES = (
    ("artifact", "Watermark layers", True),
    ("overlay_image", "Banner images", True),
    ("logo", "Logos", True),
    ("annotation", "Watermark annotations", True),
    ("stamp", "Full-page stamps", True),
    ("ocg", "Optional-content layers", True),
    ("text", "Repeated text", True),
    ("header", "Page headers", False),
    ("footer", "Page footers", True),
    ("hyperlink", "Hyperlinks", False),
    ("link_text", "Connected link text", False),
)


def _system_prefers_dark() -> bool:
    """Best-effort read of the OS colour scheme (Windows registry first)."""
    if sys.platform == "win32":
        try:
            import winreg

            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize")
            try:
                value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
                return value == 0
            finally:
                key.Close()
        except Exception:
            return True
    return True


def _render_preview_bundle(path: Path, options: CleanOptions) -> tuple:
    """Analyse one PDF and render its before/after page PNG bytes."""
    analysis = analyze_pdf(path)
    before = [_png_bytes(image)
              for image in render_pages(path, dpi=144, max_width=1200)]
    after = None
    if analysis.ok:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "preview.pdf"
            result = clean_pdf(path, out, options, verify=False)
            if result.ok:
                after = [_png_bytes(image)
                         for image in render_pages(out, dpi=144, max_width=1200)]
    return analysis, before, after


class PreviewWorker(QThread):
    """Analyse one file and render its pages for the before/after preview."""

    ready = Signal(int, str, object, object, object)

    def __init__(self, token: int, path: Path, options: CleanOptions,
                 parent=None):
        super().__init__(parent)
        self.token = token
        self.path = path
        self.options = options

    def run(self) -> None:  # noqa: D401 - Qt entry point
        try:
            analysis, before, after = _render_preview_bundle(self.path, self.options)
            self.ready.emit(self.token, "", analysis, before, after)
        except Exception as exc:  # pragma: no cover - defensive
            self.ready.emit(self.token, str(exc), None, None, None)


class MultiPreviewWorker(QThread):
    """Render selected PDFs in table order, emitting each as soon as ready."""

    docReady = Signal(int, int, str, object, object, object)

    def __init__(self, token: int, paths: list[Path], options: CleanOptions,
                 skip_indices: set[int], parent=None):
        super().__init__(parent)
        self.token = token
        self.paths = list(paths)
        self.options = options
        self.skip_indices = set(skip_indices)

    def run(self) -> None:  # noqa: D401 - Qt entry point
        for index, path in enumerate(self.paths):
            if index in self.skip_indices:
                continue
            try:
                analysis, before, after = _render_preview_bundle(path, self.options)
                self.docReady.emit(self.token, index, "", analysis, before, after)
            except Exception as exc:  # pragma: no cover - defensive
                self.docReady.emit(self.token, index, str(exc), None, None, None)


class UpdateWorker(QThread):
    """Fetches the latest GitHub release without blocking the UI."""

    ready = Signal(str, str, str)   # tag, name, html url
    failed = Signal()

    def run(self) -> None:  # noqa: D401 - Qt entry point
        import json
        import urllib.request

        try:
            request = urllib.request.Request(
                "https://api.github.com/repos/DeepanshuK2002/Markgo/releases/latest",
                headers={"User-Agent": "Markgo",
                         "Accept": "application/vnd.github+json"})
            with urllib.request.urlopen(request, timeout=8) as response:
                data = json.load(response)
            tag = str(data.get("tag_name", ""))
            self.ready.emit(tag, str(data.get("name") or tag),
                            str(data.get("html_url", "")))
        except Exception:
            self.failed.emit()


def _version_tuple(text: str) -> tuple[int, ...]:
    import re

    return tuple(int(part) for part in re.findall(r"\d+", text)) or (0,)


class BatchWorker(QThread):
    """Runs the batch processor and forwards progress to the GUI."""

    jobChanged = Signal(int, str, str)
    progress = Signal(int, int, int)
    finishedReport = Signal(object)

    def __init__(self, jobs: list[Job], out_dir: Path, options: CleanOptions,
                 add_ocr: bool, parent=None):
        super().__init__(parent)
        self.jobs = jobs
        self.out_dir = out_dir
        self.options = options
        self.add_ocr = add_ocr

    def run(self) -> None:  # noqa: D401 - Qt entry point
        index = {id(job): i for i, job in enumerate(self.jobs)}
        processor = BatchProcessor(self.out_dir, self.options, self.add_ocr)

        def on_job(job: Job) -> None:
            self.jobChanged.emit(index[id(job)], job.status, job.message)

        def on_progress(job: Job, page: int, total: int) -> None:
            self.progress.emit(index[id(job)], page, total)

        report = processor.run(self.jobs, on_job=on_job, on_progress=on_progress)
        self.finishedReport.emit(report)


class _TitleBar(QWidget):
    """Title bar of the frameless window: drag to move, double-click to zoom."""

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt naming
        if event.button() == Qt.MouseButton.LeftButton:
            handle = self.window().windowHandle()
            if handle is not None and hasattr(handle, "startSystemMove"):
                handle.startSystemMove()
                return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        window = self.window()
        if hasattr(window, "_toggle_maximized"):
            window._toggle_maximized()
        super().mouseDoubleClickEvent(event)


class _DropHeader(QFrame):
    """Drop-target frame with a hand-painted dashed outline.

    Qt's stylesheet renderer can drop the top edge of a dashed rounded
    border, so the outline is drawn here instead of in QSS.
    """

    RADIUS = 8

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = QColor(theme.current_palette()["secondary"])
        color.setAlphaF(0.45)
        pen = QPen(color, 1)
        pen.setStyle(Qt.PenStyle.CustomDashLine)
        pen.setDashPattern([3.0, 3.0])
        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(
            QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5),
            self.RADIUS, self.RADIUS)
        painter.end()


class _MenuTickRow(QWidget):
    """Menu row with the label on the left and the tick on the right margin."""

    activated = Signal()
    HEIGHT = 28

    def __init__(self, text: str, parent=None, show_tick: bool = True):
        super().__init__(parent)
        self._text = text
        self._checked = False
        self._hover = False
        self._show_tick = show_tick
        self._accent = False
        self.setFixedHeight(self.HEIGHT)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def set_checked(self, checked: bool) -> None:
        self._checked = bool(checked)
        self.update()

    def set_text(self, text: str, accent: bool = False) -> None:
        self._text = text
        self._accent = accent
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt naming
        return QSize(190, self.HEIGHT)

    def enterEvent(self, event) -> None:  # noqa: N802 - Qt naming
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            menu = self.window()
            self.activated.emit()
            if isinstance(menu, QMenu):
                menu.close()
        super().mouseReleaseEvent(event)

    def paintEvent(self, event) -> None:  # noqa: N802
        p = theme.current_palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._hover:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(p["hover"]))
            painter.drawRoundedRect(self.rect(), 4, 4)
        painter.setFont(theme.base_font(True))
        painter.setPen(QColor(p["green"] if self._accent else p["primary"]))
        painter.drawText(
            self.rect().adjusted(10, 0, -10, 0),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self._text)
        if self._show_tick and self._checked:
            pen = QPen(QColor(p["primary"]), 2)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            x = self.width() - 12 - 16
            y = (self.height() - 16) // 2
            tick = QPainterPath()
            tick.moveTo(x + 3, y + 8.5)
            tick.lineTo(x + 6.5, y + 12)
            tick.lineTo(x + 13, y + 4.5)
            painter.drawPath(tick)
        painter.end()


class _MarqueeText(QWidget):
    """Single-line menu text that scrolls when it does not fit."""

    HEIGHT = 24
    GAP = 36
    SPEED = 1.0

    def __init__(self, parent=None):
        super().__init__(parent)
        self._text = ""
        self._offset = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(25)
        self._timer.timeout.connect(self._advance)
        self.setFixedHeight(self.HEIGHT)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def set_text(self, text: str) -> None:
        self._text = text or ""
        self._offset = 0.0
        self.update()

    def start_marquee(self) -> None:
        if self._text_width() > self._available():
            self._timer.start()

    def stop_marquee(self) -> None:
        if not self._timer.isActive():
            return
        self._timer.stop()
        self._offset = 0.0
        self.update()

    def enterEvent(self, event) -> None:  # noqa: N802 - Qt naming
        self.start_marquee()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.stop_marquee()
        super().leaveEvent(event)

    def _font(self):
        return theme.mono_font(10)

    def _text_width(self) -> int:
        return QFontMetrics(self._font()).horizontalAdvance(self._text)

    def _available(self) -> int:
        return 192 - 20

    def _advance(self) -> None:
        self._offset += self.SPEED
        span = self._text_width() + self.GAP
        if span > 0 and self._offset >= span:
            self._offset -= span  # seamless wrap: the second copy takes over
        self.update()

    def hideEvent(self, event) -> None:  # noqa: N802
        self._timer.stop()
        super().hideEvent(event)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt naming
        return QSize(170, self.HEIGHT)

    def paintEvent(self, event) -> None:  # noqa: N802
        p = theme.current_palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        painter.setFont(self._font())
        painter.setPen(QColor(p["secondary"]))
        rect = self.rect().adjusted(10, 0, -10, 0)
        painter.setClipRect(rect)
        flags = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
        if self._timer.isActive():
            # two copies spaced by GAP make the scroll loop seamlessly
            width = self._text_width()
            painter.drawText(rect.translated(-int(self._offset), 0), flags,
                             self._text)
            painter.drawText(
                rect.translated(int(width + self.GAP - self._offset), 0),
                flags, self._text)
        else:
            elided = QFontMetrics(self._font()).elidedText(
                self._text, Qt.TextElideMode.ElideRight, rect.width())
            painter.drawText(rect, flags, elided)
        painter.end()


class _PopupCard(QDialog):
    """Frameless rounded card with a title row and a close cross."""

    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.NoDropShadowWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setModal(True)
        self._body = QVBoxLayout(self)
        self._body.setContentsMargins(18, 12, 18, 16)
        self._body.setSpacing(10)

        head = QHBoxLayout()
        heading = QLabel(title)
        heading.setObjectName("popupTitle")
        head.addWidget(heading)
        head.addStretch(1)
        close = QPushButton()
        close.setObjectName("popupClose")
        close.setIcon(QIcon(str(theme.asset_path("assets", "icons", "close.svg"))))
        close.setIconSize(QSize(13, 13))
        close.setFixedSize(24, 24)
        close.setCursor(Qt.CursorShape.PointingHandCursor)
        close.clicked.connect(self.reject)
        head.addWidget(close)
        self._body.addLayout(head)

    def body(self) -> QVBoxLayout:
        return self._body

    def paintEvent(self, event) -> None:  # noqa: N802
        p = theme.current_palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(p["border"]), 1))
        painter.setBrush(QColor(p["elevated"]))
        painter.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), 10, 10)
        painter.end()


class _RenameDialog(_PopupCard):
    """Compact rename prompt in the info popup's style."""

    def __init__(self, name: str, parent=None):
        super().__init__("Rename", parent)
        self.setFixedWidth(380)
        self.edit = QLineEdit(name)
        self.body().addWidget(self.edit)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        ok = QPushButton("OK")
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        buttons.addWidget(cancel)
        buttons.addWidget(ok)
        self.body().addLayout(buttons)
        self.edit.selectAll()

    def value(self) -> str:
        return self.edit.text()


class _LimitDialog(_PopupCard):
    """Import-limit prompt in the app's popup style."""

    def __init__(self, value: int, parent=None):
        super().__init__("Import limit", parent)
        self.setFixedWidth(420)
        row = QHBoxLayout()
        row.addWidget(QLabel("Maximum PDFs per import:"))
        self.spin = QSpinBox()
        self.spin.setRange(1, 500)
        self.spin.setValue(value)
        row.addWidget(self.spin, 1)
        self.body().addLayout(row)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        ok = QPushButton("OK")
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        buttons.addWidget(cancel)
        buttons.addWidget(ok)
        self.body().addLayout(buttons)

    def value(self) -> int:
        return self.spin.value()


class _ResetDialog(_PopupCard):
    """Confirmation for restoring every setting to its default."""

    def __init__(self, parent=None):
        super().__init__("Reset settings", parent)
        self.setFixedWidth(430)
        text = QLabel("This will reset every setting to its default value.\n"
                      "Your queued files are not touched. Continue?")
        text.setObjectName("hint")
        text.setWordWrap(True)
        self.body().addWidget(text)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        reset = QPushButton("Reset")
        reset.setObjectName("dangerButton")
        reset.clicked.connect(self.accept)
        buttons.addWidget(cancel)
        buttons.addWidget(reset)
        self.body().addLayout(buttons)


class _MergePreviewDialog(_PopupCard):
    """Crisp, zoomable in-app PDF preview (merge mode).

    Fills 98% of the window width (1% side margins) and 96% of its height
    (2% top/bottom margins). At 100% the whole page fits the viewport; pages
    are supersampled for a sharp look, and zoom controls enlarge them.
    """

    SIDE_MARGIN = 0.01
    VERT_MARGIN = 0.02
    ZOOM_STEPS = (0.5, 0.75, 1.0, 1.25, 1.5, 2.0, 2.5, 3.0, 4.0)

    def __init__(self, path: Path, parent=None):
        super().__init__(f"Preview: {path.name}", parent)
        self._path = Path(path)
        self._zoom = 1.0
        self._supersample = 2.0
        w, h, x, y = self._geometry_for(parent)
        self.setFixedSize(w, h)
        self.move(x, y)

        body = self.body()
        zoom_row = QHBoxLayout()
        zoom_row.setSpacing(6)
        caption = QLabel("Zoom")
        caption.setObjectName("hint")
        zoom_row.addWidget(caption)
        out_btn = QPushButton("−")
        out_btn.setObjectName("popupZoomBtn")
        out_btn.setFixedSize(24, 24)
        out_btn.clicked.connect(self.zoom_out)
        self.zoom_label = QLabel("100%")
        self.zoom_label.setObjectName("popupZoomLabel")
        self.zoom_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.zoom_label.setFixedWidth(46)
        in_btn = QPushButton("+")
        in_btn.setObjectName("popupZoomBtn")
        in_btn.setFixedSize(24, 24)
        in_btn.clicked.connect(self.zoom_in)
        fit_btn = QPushButton("Fit")
        fit_btn.setObjectName("popupZoomBtn")
        fit_btn.setFixedSize(34, 24)
        fit_btn.clicked.connect(self.zoom_fit)
        for widget in (out_btn, self.zoom_label, in_btn, fit_btn):
            zoom_row.addWidget(widget)
        zoom_row.addStretch(1)
        body.insertLayout(1, zoom_row)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        host = QWidget()
        col = QVBoxLayout(host)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(12)
        scroll.setWidget(host)
        body.addWidget(scroll, 1)
        self._scroll = scroll
        self._col = col
        self._render()

    def _set_zoom(self, zoom: float) -> None:
        if abs(zoom - self._zoom) < 1e-6:
            return
        self._zoom = zoom
        self._render()

    def zoom_in(self) -> None:
        nxt = [z for z in self.ZOOM_STEPS if z > self._zoom + 1e-6]
        if nxt:
            self._set_zoom(nxt[0])

    def zoom_out(self) -> None:
        prev = [z for z in self.ZOOM_STEPS if z < self._zoom - 1e-6]
        if prev:
            self._set_zoom(prev[-1])

    def zoom_fit(self) -> None:
        self._set_zoom(1.0)

    def _render(self) -> None:
        while self._col.count():
            item = self._col.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        pos = self._scroll.verticalScrollBar().value()
        # space for the title row, zoom row and dialog margins
        avail_w = max(200, self.width() - 60)
        avail_h = max(160, self.height() - 112)
        try:
            import pymupdf
            doc = pymupdf.open(str(self._path))
            try:
                for i in range(doc.page_count):
                    page = doc.load_page(i)
                    fit = min(avail_w / max(page.rect.width, 1),
                              avail_h / max(page.rect.height, 1))
                    scale = fit * self._zoom
                    # supersample so text and lines stay sharp on screen
                    ss = self._supersample
                    pix_scale = scale * ss
                    max_dim = 3600
                    biggest = max(page.rect.width, page.rect.height)
                    if biggest * pix_scale > max_dim:
                        pix_scale = max_dim / biggest
                        ss = pix_scale / max(scale, 1e-6)
                    pix = page.get_pixmap(
                        matrix=pymupdf.Matrix(pix_scale, pix_scale), alpha=False)
                    raw = QPixmap()
                    raw.loadFromData(pix.tobytes("png"), "PNG")
                    # QLabel.setPixmap drops devicePixelRatio, so downsample
                    # the supersampled render explicitly for a sharp page
                    logical_w = max(1, round(page.rect.width * scale))
                    logical_h = max(1, round(page.rect.height * scale))
                    pm = raw.scaled(
                        QSize(logical_w, logical_h),
                        Qt.AspectRatioMode.IgnoreAspectRatio,
                        Qt.TransformationMode.SmoothTransformation)
                    lbl = QLabel()
                    lbl.setAlignment(Qt.AlignmentFlag.AlignHCenter)
                    lbl.setPixmap(pm)
                    self._col.addWidget(lbl)
            finally:
                doc.close()
        except Exception as exc:
            err = QLabel(f"Could not open PDF: {exc}")
            err.setWordWrap(True)
            err.setObjectName("hint")
            self._col.addWidget(err)
        self._col.addStretch(1)
        self.zoom_label.setText(f"{int(self._zoom * 100)}%")
        self._scroll.verticalScrollBar().setValue(pos)

    @classmethod
    def _geometry_for(cls, parent) -> tuple[int, int, int, int]:
        """1% margin on both sides, 2% above and below the app window."""
        if parent is not None:
            g = parent.geometry()
            sm, vm = cls.SIDE_MARGIN, cls.VERT_MARGIN
            w = max(360, int(g.width() * (1 - 2 * sm)))
            h = max(260, int(g.height() * (1 - 2 * vm)))
            x = g.x() + int(g.width() * sm)
            y = g.y() + int(g.height() * vm)
            return w, h, x, y
        return 960, 700, 0, 0

    def showEvent(self, event) -> None:  # noqa: N802 - Qt naming
        super().showEvent(event)
        _, _, x, y = self._geometry_for(self.parentWidget())
        self.move(x, y)


class _AboutDialog(_PopupCard):
    """About popup: app info, repository and creator profile links."""

    def __init__(self, parent=None):
        super().__init__("About", parent)
        self.setFixedWidth(340)
        layout = self.body()

        logo = QLabel()
        logo_pix = QIcon(str(theme.asset_path(
            "assets", "icons", "app.png"))).pixmap(44, 44)
        if not logo_pix.isNull():
            logo.setPixmap(logo_pix)
        layout.addWidget(logo, 0, Qt.AlignmentFlag.AlignHCenter)

        title = QLabel("Markgo")
        title.setObjectName("aboutTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)

        version = QLabel(f"Version {__version__}")
        version.setObjectName("hint")
        version.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(version)

        description = QLabel(
            "Offline watermark cleaner for PDFs you own.\n"
            "Structural removal, before/after preview and batch processing.")
        description.setObjectName("hint")
        description.setWordWrap(True)
        description.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(description)

        for text, url in (
            ("GitHub repository", "https://github.com/DeepanshuK2002/Markgo"),
            ("Creator: @DeepanshuK2002", "https://github.com/DeepanshuK2002"),
        ):
            button = QPushButton(text)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.clicked.connect(
                lambda _checked=False, u=url: QDesktopServices.openUrl(QUrl(u)))
            layout.addWidget(button)

        website = QLabel(
            f'<a style="color:{theme.current_palette()["key"]};" '
            'href="https://deepanshuk2002.github.io/Markgo/">Website</a>')
        website.setAlignment(Qt.AlignmentFlag.AlignCenter)
        website.setOpenExternalLinks(True)
        website.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        website.setStyleSheet(f"font-size: {theme.TYPE['callout']}px;")
        layout.addWidget(website)


class _SidebarHandle(QSplitterHandle):
    """Hairline divider between preview and sidebar."""

    def __init__(self, orientation, parent):
        super().__init__(orientation, parent)
        self.setCursor(Qt.CursorShape.SplitHCursor)
        self._opacity = 1.0

    def set_line_opacity(self, value) -> None:
        self._opacity = max(0.0, min(1.0, float(value)))
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = QColor(theme.current_palette()["border"])
        color.setAlphaF(self._opacity)
        painter.setPen(QPen(color, 1))
        x = self.width() // 2
        painter.drawLine(x, 0, x, self.height())
        painter.end()


class _Splitter(QSplitter):
    def createHandle(self) -> QSplitterHandle:  # noqa: N802 - Qt naming
        return _SidebarHandle(self.orientation(), self)


def _tinted(pix: QPixmap, color: str) -> QPixmap:
    """Recolour a monochrome pixmap by replacing its opaque pixels."""
    out = QPixmap(pix.size())
    out.setDevicePixelRatio(pix.devicePixelRatio())
    out.fill(Qt.GlobalColor.transparent)
    painter = QPainter(out)
    painter.drawPixmap(0, 0, pix)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
    painter.fillRect(out.rect(), QColor(color))
    painter.end()
    return out


class _ChromeButton(QToolButton):
    """Window-control button with a fixed hit area.

    Two hover styles: a container glow (Settings) or a recoloured glyph
    (window controls). The icon never moves, scales or fades.
    """

    SIZE = 28
    ICON = 17

    def __init__(self, icon_name: str, parent=None, glow_color: str = "#A1A1AA",
                 hover_icon_color: str | None = None):
        super().__init__(parent)
        self.setObjectName("chromeBtn")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(self.SIZE, self.SIZE)
        self.setIconSize(QSize(self.ICON, self.ICON))
        self._glow_color = QColor(glow_color)
        self._hover_icon_color = hover_icon_color
        self._glow = 0.0
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(theme.MOTION["duration"])
        self._anim.setEasingCurve(theme.MOTION["easing"])
        self._anim.valueChanged.connect(self._set_glow)
        self._icon_name = icon_name
        self._normal_icon = QIcon()
        self.set_icon_name(icon_name)

    def set_icon_name(self, icon_name: str) -> None:
        self._icon_name = icon_name
        # The bundled SVGs already carry the #A1A1AA stroke, so Qt's SVG
        # engine rasterises them at the exact requested size and DPR
        # instead of tinting a pre-rendered pixmap (which blurs strokes).
        self._normal_icon = QIcon(
            str(theme.asset_path("assets", "icons", icon_name)))
        self.setIcon(self._normal_icon)

    def _hover_icon(self) -> QIcon:
        color = self._hover_icon_color
        if color == "text":
            color = theme.current_palette()["primary"]
        dpr = self.devicePixelRatioF()
        size = int(round(self.ICON * dpr))
        source = QIcon(str(theme.asset_path("assets", "icons", self._icon_name)))
        pix = source.pixmap(size, size)
        pix.setDevicePixelRatio(dpr)
        icon = QIcon()
        icon.addPixmap(_tinted(pix, color))
        return icon

    def _set_glow(self, value) -> None:
        self._glow = float(value)
        self.update()

    def _animate(self, target: float) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._glow)
        self._anim.setEndValue(target)
        self._anim.start()

    def enterEvent(self, event) -> None:  # noqa: N802 - Qt naming
        if self._hover_icon_color:
            self.setIcon(self._hover_icon())
        else:
            self._animate(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        if self._hover_icon_color:
            self.setIcon(self._normal_icon)
        else:
            self._animate(0.0)
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:  # noqa: N802
        if self._hover_icon_color is None and self._glow > 0.01:
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            base = QRectF(self.rect()).adjusted(3, 3, -3, -3)
            # Concentric translucent rounded rects approximate a soft halo
            # without blur, fully inside the widget (no clipping).
            for grow, alpha in ((2.0, 0.05), (1.0, 0.08), (0.0, 0.13)):
                rect = base.adjusted(-grow, -grow, grow, grow)
                color = QColor(self._glow_color)
                color.setAlphaF(alpha * self._glow)
                painter.setBrush(color)
                painter.drawRoundedRect(rect, 8, 8)
            painter.end()
        super().paintEvent(event)


class _GlowButton(QToolButton):
    """Icon button that grows a soft accent glow on hover."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._glow = 0.0
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(theme.MOTION["duration"])
        self._anim.setEasingCurve(theme.MOTION["easing"])
        self._anim.valueChanged.connect(self._set_glow)

    def _set_glow(self, value) -> None:
        self._glow = float(value)
        self.update()

    def _animate(self, target: float) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._glow)
        self._anim.setEndValue(target)
        self._anim.start()

    def enterEvent(self, event) -> None:  # noqa: N802 - Qt naming
        self._animate(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._animate(0.0)
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:  # noqa: N802
        if self._glow > 0.01:
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            base = QRectF(self.rect()).adjusted(3, 3, -3, -3)
            # Concentric translucent rounded rects = a clearly visible
            # container glow that stays fully inside the widget.
            for grow, alpha in ((2.0, 0.10), (1.0, 0.16), (0.0, 0.24)):
                rect = base.adjusted(-grow, -grow, grow, grow)
                color = QColor(235, 91, 0)
                color.setAlphaF(alpha * self._glow)
                painter.setBrush(color)
                painter.drawRoundedRect(rect, 7, 7)
            ring = QPen(QColor(235, 91, 0, int(150 * self._glow)), 1)
            painter.setPen(ring)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(base.adjusted(-2, -2, 2, 2), 8, 8)
            painter.end()
        super().paintEvent(event)


class MainWindow(QMainWindow):
    EDGE = 6  # resize border of the frameless window
    MAX_IMPORT = 10  # PDFs accepted per import (dialog, drop or picker)

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Markgo")
        self.setWindowIcon(theme.app_icon())
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.resize(1280, 760)
        self.setMinimumSize(980, 640)
        self.setAcceptDrops(True)

        self._settings = QSettings("PDFCleaner", "PDF Cleaner")
        self._remember = self._settings.value("ui/remember", True, type=bool)
        limit = self._settings.value("ui/import_limit", self.MAX_IMPORT, type=int)
        self.max_import = limit if 1 <= limit <= 500 else self.MAX_IMPORT
        self._dark = True  # resolved from the theme mode in _apply_theme
        self._theme_mode = self._settings.value("ui/theme", "auto", type=str)
        self._maxed = False
        self._restore_geo = None
        self._doc_title = ""
        self._status_text = ""
        self._sidebar_sizes: list[int] = []
        self._download_mode = False
        self._page_number_position = self._settings.value(
            "ui/page_numbers_position", "bottom-center", type=str)
        self._warning_anim = None

        self._paths: list[Path] = []
        self._analyses: dict[Path, DocumentAnalysis] = {}
        self._merge_mode = False
        self._merge_dir: Optional[Path] = None
        self._merge_paths: list[Path] = []
        # shift-handoff state: the last merged PDF and the cleaned outputs
        self._merged_output: Optional[Path] = None
        self._merged_signature: tuple = ()
        self._cleaned_outputs: list[Path] = []
        # merge-only sort state: cycles name -> time -> default
        self._merge_sort_mode = 0
        self._merge_default_order: list[int] = []
        saved_output = self._settings.value("output/dir", "", type=str)
        self._output_dir: Optional[Path] = (
            Path(saved_output) if saved_output else self._default_output_dir())
        self._user_picked_output = bool(saved_output)
        self._preview_token = 0
        self._preview_worker: Optional[QThread] = None
        self._preview_docs: list[dict] = []
        self._preview_paths_list: list[Path] = []
        self._preview_selected_rows: list[int] = []
        self._preview_token_keys: dict[int, object] = {}
        self._preview_cache: dict[tuple, tuple] = {}
        self._batch_worker: Optional[BatchWorker] = None
        self._update_worker: Optional[UpdateWorker] = None
        self._latest_update: Optional[tuple[str, str, str]] = None
        self._update_check_user = False
        self._jobs: list[Job] = []

        self._build_ui()
        self._apply_theme()
        self._restore_ui_state()
        QTimer.singleShot(1500, lambda: self._check_updates(user=False))

        hints = QApplication.instance().styleHints()
        if hints is not None and hasattr(hints, "colorSchemeChanged"):
            hints.colorSchemeChanged.connect(self._system_scheme_changed)

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        central = QWidget()
        central.setObjectName("pageRoot")
        central.setProperty("maxed", False)
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # ---- main content: preview left, controls right -------------------
        content = QWidget()
        content_layout = QHBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)

        self._splitter = _Splitter(Qt.Orientation.Horizontal)
        self._splitter.setHandleWidth(8)
        self._splitter.setChildrenCollapsible(False)

        self.preview = PreviewPanel()
        self.preview.activeDocChanged.connect(self._preview_active_doc_changed)
        self._splitter.addWidget(self.preview)

        side = QWidget()
        side.setObjectName("sidePanel")
        side.setProperty("maxed", False)
        self._side_panel = side
        side.setMinimumWidth(340)
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(24, 20, 24, 20)
        side_layout.setSpacing(16)

        # merge-mode widgets: the dashed add row sits above the output
        # name; the merge left pane widgets live below
        self.merge_drop_zone = MergeDropZone()
        self.merge_drop_zone.pathsDropped.connect(self._merge_paths_dropped)
        self.merge_grid = MergeGrid()
        self.merge_grid.orderChanged.connect(self._merge_order_changed)
        # card size/row changes must recheck the grid's scroll extent
        self.merge_grid.layoutChanged.connect(self._sync_merge_scroll)
        self.merge_grid.previewRequested.connect(self._preview_merge_card)
        self.merge_grid.infoRequested.connect(self._show_merge_card_info)
        self.merge_grid.selectionChanged.connect(self._update_merge_trash_button)
        self.merge_out_row = MergeOutputRow()
        self.merge_out_row.folderRequested.connect(self._merge_choose_output_folder)
        self._merge_dir = self._default_merge_dir()
        self.merge_out_row.hide()

        drop_header = _DropHeader()
        self.drop_header = drop_header
        drop_header.setObjectName("dropHeader")
        drop_head = QHBoxLayout(drop_header)
        drop_head.setContentsMargins(14, 10, 12, 10)
        drop_head.setSpacing(12)
        drop_text = QVBoxLayout()
        drop_text.setSpacing(2)
        drop_title = QLabel("Drop PDF here")
        drop_title.setObjectName("dropTitle")
        drop_sub = QLabel("Offline · Local First")
        drop_sub.setObjectName("hint")
        drop_text.addWidget(drop_title)
        drop_text.addWidget(drop_sub)
        drop_head.addLayout(drop_text, 1)
        self.add_btn = Push3DButton("Add PDFs")
        self.add_btn.setObjectName("addPdfs3d")
        self.add_btn.clicked.connect(self._choose_files)
        drop_head.addWidget(self.add_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        side_layout.addWidget(drop_header)
        # merge view: the dashed Add PDFs row sits above the output name
        side_layout.addWidget(self.merge_out_row)

        self.file_list = FileList()
        self.file_list.selectionChanged.connect(self._selection_changed)
        self.file_list.removeRequested.connect(self._remove_rows)
        self.file_list.renameRequested.connect(self._rename_row)
        self.file_list.renameToRequested.connect(self._apply_rename)
        self.file_list.infoRequested.connect(self._show_info_popup)
        self.file_list.openFolderRequested.connect(self._open_in_folder)
        self.file_list.openPdfRequested.connect(self._open_pdf)
        self.file_list.openDownloadRequested.connect(self._open_download_folder)
        self.file_list.deleteSelectedRequested.connect(self._remove_selected)
        self.file_list.mergeSelectedRequested.connect(self._merge_selected_files)
        # the table lives in a scroll area so a long queue scrolls instead
        # of getting stuck past the bottom of the sidebar
        self.table_scroll = QScrollArea()
        self.table_scroll.setObjectName("tableScroll")
        self.table_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.table_scroll.setWidgetResizable(True)
        self.table_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.table_scroll.setWidget(self.file_list)
        self.table_scroll.setVisible(False)
        side_layout.addWidget(self.table_scroll, 1)

        # merge-mode result: shows only the merged output file (separate
        # from the watermark queue so merge never touches watermark state)
        self.merge_result_paths: list[Path] = []
        self.merge_result_list = FileList(header_more=False)
        self.merge_result_list.infoRequested.connect(self._show_merge_result_info)
        self.merge_result_list.openFolderRequested.connect(self._open_merge_result_folder)
        self.merge_result_list.openPdfRequested.connect(self._open_merge_result_pdf)
        self.merge_result_list.openDownloadRequested.connect(self._open_merge_result_folder)
        self.merge_result_list.takeToWatermarkRequested.connect(self._take_merge_result_to_watermark)
        self.merge_result_list.removeRequested.connect(self._remove_merge_result_rows)
        self.merge_result_scroll = QScrollArea()
        self.merge_result_scroll.setObjectName("mergeResultScroll")
        self.merge_result_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.merge_result_scroll.setWidgetResizable(True)
        self.merge_result_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.merge_result_scroll.setWidget(self.merge_result_list)
        self.merge_result_scroll.setVisible(False)
        side_layout.addWidget(self.merge_result_scroll, 1)

        self.warning_label = QLabel("")
        self.warning_label.setObjectName("sideWarning")
        self.warning_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.warning_label.setWordWrap(True)
        # status messages live in the top bar in place of the file name,
        # so this sidebar label stays available only as status storage
        self.warning_label.setVisible(False)

        self._warning_timer = QTimer(self)
        self._warning_timer.setSingleShot(True)
        self._warning_timer.timeout.connect(self._hide_warning)

        bottom_bar = QFrame()
        bottom_bar.setObjectName("bottomBar")
        bottom_bar.setFrameShape(QFrame.Shape.NoFrame)
        bottom_layout = QVBoxLayout(bottom_bar)
        bottom_layout.setContentsMargins(0, 14, 0, 0)
        bottom_layout.setSpacing(10)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setVisible(False)
        bottom_layout.addWidget(self.progress)

        self.clean_btn = Push3DButton("Clean PDFs", variant="red")
        self.clean_btn.setFixedHeight(50)
        self.clean_btn.clicked.connect(self._clean_clicked)
        bottom_layout.addWidget(self.clean_btn)

        side_layout.addWidget(bottom_bar)
        self._splitter.addWidget(side)

        self._splitter.setStretchFactor(0, 7)
        self._splitter.setStretchFactor(1, 3)
        self._splitter.setSizes([860, 440])
        content_layout.addWidget(self._splitter, 1)

        # merge left pane: dashed border (5% inset), centred hint + button,
        # then the reorderable rows. No table-like structure.
        self.merge_left = QWidget()
        self.merge_left.setObjectName("mergeLeft")
        left_layout = QVBoxLayout(self.merge_left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(0)

        self.merge_drop_zone.setObjectName("mergeDropZone")
        self.merge_drop_zone.installEventFilter(self)
        inner = QVBoxLayout(self.merge_drop_zone)
        # margins track the painted 5% dashed border (kept in sync in
        # eventFilter so cards never cross or drift from the border)
        inner.setContentsMargins(40, 36, 40, 36)
        inner.setSpacing(12)

        # empty state: dimmed drop text + big centred button, centred
        # vertically and horizontally inside the dashed border; clicking
        # anywhere in the empty section opens the file picker
        self.merge_empty = QWidget()
        self.merge_empty.setObjectName("mergeEmpty")
        empty_layout = QVBoxLayout(self.merge_empty)
        empty_layout.setContentsMargins(0, 0, 0, 0)
        empty_layout.setSpacing(12)
        empty_layout.addStretch(1)

        self.merge_drop_hint = QLabel("Drop your file here to merge")
        self.merge_drop_hint.setObjectName("mergeDropHint")
        self.merge_drop_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.merge_drop_hint.setWordWrap(True)
        self.merge_drop_hint.setStyleSheet(
            "color: color-mix(in srgb, var(--systemTertiary) 60%, transparent);")
        empty_layout.addWidget(self.merge_drop_hint)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.merge_add_btn = Push3DButton("Add PDFs")
        self.merge_add_btn.setFixedWidth(150)
        self.merge_add_btn.clicked.connect(self._choose_merge_files)
        btn_row.addWidget(self.merge_add_btn)
        btn_row.addStretch(1)
        empty_layout.addLayout(btn_row)

        empty_layout.addStretch(1)
        inner.addWidget(self.merge_empty, 1)

        # clicking anywhere in the empty drop section opens the picker
        self.merge_drop_zone.clicked.connect(self._on_merge_zone_clicked)

        # cards start at the top-left, fill the width row by row and
        # scroll vertically only when they outgrow the dashed border
        self.merge_scroll = QScrollArea()
        self.merge_scroll.setObjectName("mergeScroll")
        self.merge_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.merge_scroll.setWidgetResizable(True)
        self.merge_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.merge_scroll.setWidget(self.merge_grid)
        self.merge_scroll.hide()
        inner.addWidget(self.merge_scroll, 1)

        left_layout.addWidget(self.merge_drop_zone, 1)

        # ---- settings menu (gear) ---------------------------------------
        self._build_settings_menu()

        # ---- title bar: logo, name, document title, settings, chrome -----
        header = self._build_title_bar()
        layout.addWidget(header)

        line = QFrame()
        line.setObjectName("sep")
        line.setFixedHeight(1)
        layout.addWidget(line)

        layout.addWidget(content, 1)

        # divider toggle: an overlay button so it stays visible when the
        # sidebar is collapsed (the splitter handle itself is hidden then)
        self.divider_btn = _GlowButton(content)
        self.divider_btn.setObjectName("dividerBtn")
        self.divider_btn.setFixedSize(30, 30)
        self.divider_btn.setIcon(self._icon("panel-right.svg"))
        self.divider_btn.setIconSize(QSize(18, 18))
        self.divider_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.divider_btn.clicked.connect(self._on_divider_clicked)
        self.divider_btn.raise_()

        # shift handoff: sits below the divider/eye icon and moves the
        # finished file to the other page (merge -> watermark remover,
        # cleaned PDFs -> merge). Grey until the handoff is possible.
        self.shift_btn = _GlowButton(content)
        self.shift_btn.setObjectName("shiftBtn")
        self.shift_btn.setFixedSize(30, 30)
        self.shift_btn.setIcon(self._icon("shift.svg"))
        self.shift_btn.setIconSize(QSize(18, 18))
        self.shift_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.shift_btn.clicked.connect(self._on_shift_clicked)
        self.shift_btn.setEnabled(False)
        self.shift_btn.raise_()

        # merge-only sort icon (below shift): name -> time -> default
        self.sort_btn = _GlowButton(content)
        self.sort_btn.setObjectName("shiftBtn")
        self.sort_btn.setFixedSize(30, 30)
        self.sort_btn.setIcon(self._icon("sort.svg"))
        self.sort_btn.setIconSize(QSize(18, 18))
        self.sort_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.sort_btn.clicked.connect(self._cycle_merge_sort)
        self.sort_btn.hide()
        self.sort_btn.raise_()

        # plus icon: append more PDFs (both pages), shown once a file exists
        # shares the sidebar collapse button's soft-glow hover (no border box)
        self.add_circle_btn = _GlowButton(content)
        self.add_circle_btn.setObjectName("dividerBtn")
        self.add_circle_btn.setFixedSize(30, 30)
        self.add_circle_btn.setIcon(self._icon("plus.svg"))
        self.add_circle_btn.setIconSize(QSize(22, 22))
        self.add_circle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_circle_btn.clicked.connect(self._choose_files)
        self.add_circle_btn.hide()
        self.add_circle_btn.raise_()

        # trash icon: only while multi-selecting merge cards, below the + icon
        self.merge_trash_btn = _GlowButton(content)
        self.merge_trash_btn.setObjectName("dividerBtn")
        self.merge_trash_btn.setFixedSize(30, 30)
        self.merge_trash_btn.setIcon(self._icon("trash-danger.svg"))
        self.merge_trash_btn.setIconSize(QSize(18, 18))
        self.merge_trash_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.merge_trash_btn.clicked.connect(self._on_merge_trash_clicked)
        self.merge_trash_btn.hide()
        self.merge_trash_btn.raise_()
        self._splitter.installEventFilter(self)
        self._splitter.splitterMoved.connect(lambda *_: self._position_divider_button())

        add_action = QAction(self)
        add_action.setShortcut(QKeySequence.StandardKey.Open)
        add_action.triggered.connect(self._choose_files)
        self.addAction(add_action)

        self._update_output_actions()
        QTimer.singleShot(0, self._position_divider_button)

    def _build_title_bar(self) -> QWidget:
        header = _TitleBar()
        header.setObjectName("titleBar")
        header.setFixedHeight(34)
        bar = QHBoxLayout(header)
        bar.setContentsMargins(16, 0, 10, 0)
        bar.setSpacing(6)

        logo = QLabel()
        logo_pix = self._icon("logo.svg").pixmap(20, 20)
        if not logo_pix.isNull():
            logo.setPixmap(logo_pix)
        logo.setFixedSize(20, 20)
        bar.addWidget(logo)

        app_name = QLabel("Markgo")
        app_name.setObjectName("appName")
        bar.addWidget(app_name)

        # separator after the app name: only while a preview file is open
        self._title_sep = QFrame()
        self._title_sep.setObjectName("vsep")
        self._title_sep.setFixedSize(1, 14)
        self._title_sep.setVisible(False)
        bar.addSpacing(4)
        bar.addWidget(self._title_sep)
        bar.addSpacing(4)

        self.doc_label = QLabel("")
        self.doc_label.setObjectName("docName")
        bar.addWidget(self.doc_label, 1)

        self.merge_btn = _ChromeButton("merge.svg", glow_color="#F59E0B")
        self.merge_btn.clicked.connect(self._toggle_merge_mode)
        bar.addWidget(self.merge_btn)

        gear = _ChromeButton("settings.svg", glow_color="#F59E0B")
        self.gear = gear
        gear.clicked.connect(self._show_settings_menu)
        bar.addWidget(gear)

        settings_sep = QFrame()
        settings_sep.setObjectName("vsep")
        settings_sep.setFixedSize(1, 14)
        bar.addWidget(settings_sep)
        bar.addSpacing(6)

        self._min_btn = _ChromeButton("minimize.svg", hover_icon_color="text")
        self._min_btn.clicked.connect(self.showMinimized)
        bar.addWidget(self._min_btn)

        self._max_btn = _ChromeButton("maximize.svg", hover_icon_color="text")
        self._max_btn.clicked.connect(self._toggle_maximized)
        bar.addWidget(self._max_btn)

        self._close_btn = _ChromeButton("close.svg", hover_icon_color="#FF6363")
        self._close_btn.clicked.connect(self.close)
        bar.addWidget(self._close_btn)
        return header

    def _icon(self, name: str) -> QIcon:
        """Load a bundled SVG icon from the assets folder."""
        return QIcon(str(theme.asset_path("assets", "icons", name)))

    def _build_settings_menu(self) -> None:
        self.settings_menu = QMenu(self)
        self.settings_menu.setObjectName("settingsMenu")
        self.settings_menu.setAttribute(
            Qt.WidgetAttribute.WA_TranslucentBackground)
        self.settings_menu.setWindowFlags(
            self.settings_menu.windowFlags()
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.NoDropShadowWindowHint)
        self.settings_menu.installEventFilter(self)

        self.output_row = _MarqueeText()
        output_row_action = QWidgetAction(self.settings_menu)
        output_row_action.setDefaultWidget(self.output_row)
        self.settings_menu.addAction(output_row_action)
        self.output_action = self.settings_menu.addAction("Choose output folder…")
        self.output_action.triggered.connect(self._choose_output)
        self.open_output_action = self.settings_menu.addAction("Open output folder")
        self.open_output_action.triggered.connect(self._open_output_folder)
        self.open_output_action.setEnabled(False)
        self.settings_menu.addSeparator()

        self.option_actions: dict[str, QAction] = {}
        remove_menu = self.settings_menu.addMenu("Remove artifacts")
        for kind, text, default in _REMOVAL_CHOICES:
            action = remove_menu.addAction(text)
            action.setCheckable(True)
            action.setChecked(self._settings.value(
                f"ui/remove/{kind}", default, type=bool))
            action.toggled.connect(self._options_changed)
            self.option_actions[kind] = action

        self.remove_selected_action = self.settings_menu.addAction(
            "Remove selected files")
        self.remove_selected_action.triggered.connect(self._remove_selected)
        self.settings_menu.addSeparator()

        self.ocr_action = self.settings_menu.addAction("Add OCR text layer")
        self.ocr_action.setCheckable(True)
        self.ocr_action.setChecked(
            self._settings.value("ui/ocr", False, type=bool))
        self.ocr_action.toggled.connect(self._save_ui_state)
        self.ocr_action.setEnabled(ocr_available())
        if not ocr_available():
            self.ocr_action.setToolTip(
                "OCRmyPDF is not installed - OCR is optional and stays off")
        self.settings_menu.addSeparator()

        limit_menu = self.settings_menu.addMenu("Import limit")
        limit_group = QActionGroup(self)
        limit_group.setExclusive(True)
        self.limit_actions: dict[int, QAction] = {}
        for value in (5, 10, 20, 50):
            label = f"{value} (Recommended)" if value == 10 else str(value)
            action = limit_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(value == self.max_import)
            action.triggered.connect(
                lambda _checked=False, v=value: self._set_import_limit(v))
            limit_group.addAction(action)
            self.limit_actions[value] = action
        self.custom_limit_action = limit_menu.addAction("Custom…")
        self.custom_limit_action.setCheckable(True)
        self.custom_limit_action.triggered.connect(self._custom_import_limit)
        limit_group.addAction(self.custom_limit_action)
        self._sync_limit_actions()

        page_menu = self.settings_menu.addMenu("Page numbers")
        self.page_number_action = page_menu.addAction("Add page numbers")
        self.page_number_action.setCheckable(True)
        self.page_number_action.setChecked(
            self._settings.value("ui/page_numbers", False, type=bool))
        self.page_number_action.toggled.connect(self._page_numbers_changed)

        format_group = QActionGroup(self)
        format_group.setExclusive(True)
        saved_format = self._settings.value(
            "ui/page_numbers_format", "ratio", type=str)
        self.page_format_actions: dict[str, QAction] = {}
        for key, label in (("simple", "Simple (5)"),
                           ("ratio", "Page of total (5/22)")):
            action = page_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(key == saved_format)
            action.triggered.connect(self._page_numbers_changed)
            format_group.addAction(action)
            self.page_format_actions[key] = action

        page_menu.addSeparator()
        position_group = QActionGroup(self)
        position_group.setExclusive(True)
        self.position_actions: dict[str, QAction] = {}
        for key, label in (
            ("bottom-center", "Bottom center"),
            ("bottom-right", "Bottom right"),
            ("bottom-left", "Bottom left"),
            ("top-center", "Top center"),
            ("top-right", "Top right"),
            ("top-left", "Top left"),
        ):
            action = page_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(key == self._page_number_position)
            action.triggered.connect(
                lambda _checked=False, k=key: self._set_page_number_position(k))
            position_group.addAction(action)
            self.position_actions[key] = action
        self.settings_menu.addSeparator()

        self.mode_actions: dict[str, QAction] = {}
        mode_menu = self.settings_menu.addMenu("Preview mode")
        mode_group = QActionGroup(self)
        mode_group.setExclusive(True)
        saved_mode = self._settings.value("ui/preview_mode", "compare", type=str)
        for key, label in (("compare", "Compare"), ("before", "Before"),
                           ("after", "After")):
            action = mode_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(key == saved_mode)
            action.triggered.connect(
                lambda _checked=False, k=key: self._set_preview_mode(k))
            mode_group.addAction(action)
            self.mode_actions[key] = action
        self.settings_menu.addSeparator()

        for text, factor in (("Zoom in", 1.15), ("Zoom out", 1 / 1.15),
                             ("Fit page", 0.0)):
            action = self.settings_menu.addAction(text)
            action.triggered.connect(
                lambda _checked=False, f=factor: self._zoom_preview(f))

        self.settings_menu.addSeparator()
        appearance_menu = self.settings_menu.addMenu("Appearance")
        appearance_group = QActionGroup(self)
        appearance_group.setExclusive(True)
        self.theme_actions: dict[str, QAction] = {}
        for key, label in (("auto", "System (auto)"), ("dark", "Dark"),
                           ("light", "Light")):
            action = appearance_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(key == self._theme_mode)
            action.triggered.connect(
                lambda _checked=False, k=key: self._set_theme_mode(k))
            appearance_group.addAction(action)
            self.theme_actions[key] = action

        self.settings_menu.addSeparator()
        self.update_row = _MenuTickRow("Check for updates", self, show_tick=False)
        self.update_row.activated.connect(self._check_updates)
        update_row_action = QWidgetAction(self.settings_menu)
        update_row_action.setDefaultWidget(self.update_row)
        self.settings_menu.addAction(update_row_action)
        self.about_action = self.settings_menu.addAction("About Markgo")
        self.about_action.triggered.connect(self._show_about)

        # every popup (submenus included) gets the same rounded, frameless look
        for submenu in self.settings_menu.findChildren(QMenu):
            submenu.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
            submenu.setWindowFlags(
                submenu.windowFlags()
                | Qt.WindowType.FramelessWindowHint
                | Qt.WindowType.NoDropShadowWindowHint)

        self.remember_row = _MenuTickRow("Remember my changes", self)
        self.remember_row.set_checked(self._remember)
        self.remember_row.activated.connect(self._toggle_remember)
        remember_row_action = QWidgetAction(self.settings_menu)
        remember_row_action.setDefaultWidget(self.remember_row)
        self.settings_menu.addAction(remember_row_action)

        self.sidebar_action = QAction("Show sidebar", self)
        self.sidebar_action.setCheckable(True)
        self.sidebar_action.setChecked(True)
        self.sidebar_action.toggled.connect(self._set_sidebar_visible)
        # Custom row so the tick sits on the right margin instead of the
        # native left indicator column.
        self.sidebar_row = _MenuTickRow("Show sidebar", self)
        self.sidebar_row.set_checked(True)
        self.sidebar_row.activated.connect(self._toggle_sidebar)
        self.sidebar_action.toggled.connect(self.sidebar_row.set_checked)
        sidebar_row_action = QWidgetAction(self.settings_menu)
        sidebar_row_action.setDefaultWidget(self.sidebar_row)
        self.settings_menu.addAction(sidebar_row_action)

        self.settings_menu.addSeparator()
        self.reset_action = self.settings_menu.addAction("Reset to defaults")
        self.reset_action.triggered.connect(self._reset_settings)

    # --------------------------------------------------------------- theme
    def _apply_theme(self) -> None:
        self._dark = self._resolve_dark()
        theme.set_dark(self._dark)
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(theme.stylesheet(self._dark))
            app.setPalette(theme.qt_palette(self._dark))
            app.setFont(theme.base_font(self._dark))
        self.update()

    def _resolve_dark(self) -> bool:
        if self._theme_mode == "dark":
            return True
        if self._theme_mode == "light":
            return False
        hints = QApplication.instance().styleHints()
        scheme = hints.colorScheme() if hasattr(hints, "colorScheme") else None
        if scheme is not None:
            if scheme == getattr(Qt.ColorScheme, "Light", None):
                return False
            if scheme == getattr(Qt.ColorScheme, "Dark", None):
                return True
        return _system_prefers_dark()

    def _set_theme_mode(self, mode: str) -> None:
        if mode not in ("auto", "dark", "light"):
            return
        self._theme_mode = mode
        self._apply_theme()
        self._save_ui_state()

    def _system_scheme_changed(self, *_args) -> None:
        if self._theme_mode == "auto":
            self._apply_theme()

    def _restore_ui_state(self) -> None:
        mode = self._settings.value("ui/preview_mode", "compare", type=str)
        self.preview.set_mode(mode)
        action = self.mode_actions.get(mode)
        if action is not None:
            action.setChecked(True)
        self.preview.compare.set_zoom(
            self._settings.value("ui/zoom", 0.5, type=float))
        if not self._settings.value("ui/sidebar", True, type=bool):
            self._set_sidebar_visible(False)

    def _toggle_remember(self) -> None:
        self._remember = not self._remember
        self.remember_row.set_checked(self._remember)
        if self._remember:
            self._save_ui_state()
        else:
            self._settings.remove("ui")
            self._settings.setValue("ui/remember", False)
            self._settings.sync()

    def _save_ui_state(self) -> None:
        if not hasattr(self, "option_actions"):
            return
        if not self._remember:
            return
        s = self._settings
        s.setValue("ui/theme", self._theme_mode)
        for kind, action in self.option_actions.items():
            s.setValue(f"ui/remove/{kind}", action.isChecked())
        s.setValue("ui/ocr", self.ocr_action.isChecked())
        s.setValue("ui/page_numbers", self.page_number_action.isChecked())
        s.setValue("ui/page_numbers_format", self._page_format())
        s.setValue("ui/page_numbers_position", self._page_number_position)
        s.setValue("ui/preview_mode", self.preview.compare.mode())
        s.setValue("ui/sidebar", self.sidebar_action.isChecked())
        s.setValue("ui/zoom", self.preview.compare.zoom())
        s.sync()

    def _set_preview_mode(self, mode: str) -> None:
        self.preview.set_mode(mode)
        self._save_ui_state()

    # ------------------------------------------------------------- helpers
    def _options(self) -> CleanOptions:
        options = CleanOptions()
        for kind, action in self.option_actions.items():
            setattr(options, kind, action.isChecked())
        options.page_numbers = self.page_number_action.isChecked()
        options.page_number_position = self._page_number_position
        options.page_number_format = self._page_format()
        return options

    def _set_import_limit(self, value: int) -> None:
        self.max_import = value
        self._settings.setValue("ui/import_limit", value)
        self._sync_limit_actions()

    def _sync_limit_actions(self) -> None:
        action = self.limit_actions.get(self.max_import)
        if action is not None:
            action.setChecked(True)
            self.custom_limit_action.setText("Custom…")
        else:
            self.custom_limit_action.setText(f"Custom ({self.max_import})")
            self.custom_limit_action.setChecked(True)

    def _custom_import_limit(self) -> None:
        scrim = _Scrim(self)
        _paint_scrim(scrim, self)
        try:
            dialog = _LimitDialog(self.max_import, self)
            if dialog.exec() != QDialog.DialogCode.Accepted:
                self._sync_limit_actions()
                return
            self._set_import_limit(dialog.value())
        finally:
            scrim.hide()
            scrim.deleteLater()

    def _reset_settings(self) -> None:
        scrim = _Scrim(self)
        _paint_scrim(scrim, self)
        try:
            if _ResetDialog(self).exec() != QDialog.DialogCode.Accepted:
                return
        finally:
            scrim.hide()
            scrim.deleteLater()
        for kind, _text, default in _REMOVAL_CHOICES:
            action = self.option_actions[kind]
            action.blockSignals(True)
            action.setChecked(default)
            action.blockSignals(False)
        self.ocr_action.setChecked(False)
        self.page_number_action.setChecked(False)
        self.page_format_actions["ratio"].setChecked(True)
        self._page_number_position = "bottom-center"
        self.position_actions["bottom-center"].setChecked(True)
        self._output_dir = self._default_output_dir()
        self._user_picked_output = False
        self._update_output_actions()
        self._set_import_limit(10)
        self._set_preview_mode("compare")
        self.mode_actions["compare"].setChecked(True)
        self.preview.compare.set_zoom(0.5)
        self._set_sidebar_visible(True)
        self._remember = True
        self.remember_row.set_checked(True)
        self._set_theme_mode("auto")
        self.theme_actions["auto"].setChecked(True)
        self._settings.remove("ui")
        self._settings.remove("output")
        self._settings.sync()
        self._show_warning("Settings restored to defaults.")

    def _page_format(self) -> str:
        return ("simple" if self.page_format_actions["simple"].isChecked()
                else "ratio")

    def _page_numbers_changed(self) -> None:
        self._options_changed()

    def _set_page_number_position(self, position: str) -> None:
        self._page_number_position = position
        self._options_changed()

    def _set_doc_title(self, text: str) -> None:
        self._doc_title = text or ""
        self._update_doc_label()

    def _update_doc_label(self) -> None:
        sep = getattr(self, "_title_sep", None)
        text = self._status_text or self._doc_title
        if sep is not None:
            sep.setVisible(bool(text))
        status = bool(self._status_text)
        if bool(self.doc_label.property("status")) != status:
            self.doc_label.setProperty("status", status)
            self.doc_label.style().unpolish(self.doc_label)
            self.doc_label.style().polish(self.doc_label)
        if not text:
            self.doc_label.setText("")
            return
        width = max(self.doc_label.width() - 8, 40)
        metrics = QFontMetrics(self.doc_label.font())
        self.doc_label.setText(
            metrics.elidedText(text, Qt.TextElideMode.ElideMiddle, width))

    def _show_settings_menu(self) -> None:
        """Open the settings menu clamped to the available screen area."""
        menu = self.settings_menu
        menu.adjustSize()
        pos = self.gear.mapToGlobal(QPoint(0, self.gear.height()))
        screen = self.screen() or QApplication.primaryScreen()
        available = screen.availableGeometry()
        margin = 12 if self.isMaximized() else 0
        x = max(available.left(),
                min(pos.x(), available.right() + 1 - menu.width() - margin))
        y = max(available.top(),
                min(pos.y(), available.bottom() + 1 - menu.height() - margin))
        menu.popup(QPoint(x, y))

    def _update_output_actions(self) -> None:
        if self._output_dir:
            self.output_row.set_text(f"Saving to: {self._output_dir}")
            self.open_output_action.setEnabled(self._output_dir.exists())
        else:
            self.output_row.set_text("No output folder chosen")
            self.open_output_action.setEnabled(False)

    def _toggle_sidebar(self) -> None:
        self.sidebar_action.setChecked(not self.sidebar_action.isChecked())

    def _set_sidebar_visible(self, visible: bool) -> None:
        sidebar = self._splitter.widget(1)
        handle = self._splitter.handle(1)
        if visible:
            sidebar.setVisible(True)
            if self._sidebar_sizes:
                self._splitter.setSizes(self._sidebar_sizes)
            self._fade_widget(sidebar, 0.0, 1.0, show=True, handle=handle)
            self._position_divider_button()
        else:
            self._sidebar_sizes = self._splitter.sizes()
            anim = self._fade_widget(sidebar, 1.0, 0.0, show=False, handle=handle)
            if anim is not None:
                anim.finished.connect(self._sidebar_hidden)
            else:
                self._sidebar_hidden()
        self.sidebar_action.blockSignals(True)
        self.sidebar_action.setChecked(visible)
        self.sidebar_action.blockSignals(False)
        row = getattr(self, "sidebar_row", None)
        if row is not None:
            row.set_checked(visible)
        self._update_divider_button()
        self._save_ui_state()
        QTimer.singleShot(0, self._position_divider_button)

    def _sidebar_hidden(self) -> None:
        self._splitter.widget(1).setVisible(False)
        self._position_divider_button()

    def _sidebar_shown(self) -> bool:
        return self.sidebar_action.isChecked()

    def _update_divider_button(self) -> None:
        # sidebar toggle icon (same in both modes; merge preview lives on cards)
        shown = self.sidebar_action.isChecked()
        icon = "panel-right.svg" if shown else "panel-right-closed.svg"
        self.divider_btn.setIcon(self._icon(icon))
        self._update_shift_button()
        self._update_sort_button()
        self._update_add_circle_button()
        QTimer.singleShot(0, self._position_divider_button)

    def _update_shift_button(self) -> None:
        """Grey out the shift icon until a handoff is actually possible."""
        if self._merge_mode:
            ready = (self._merged_output is not None
                     and self._merged_output.exists())
        else:
            ready = len([p for p in self._cleaned_outputs
                         if p.exists()]) >= 2
        self.shift_btn.setEnabled(ready)
        self.shift_btn.setIcon(
            self._icon("shift-active.svg" if ready else "shift.svg"))

    def _update_sort_button(self) -> None:
        btn = getattr(self, "sort_btn", None)
        if btn is None:
            return
        show = bool(getattr(self, "_merge_mode", False))
        btn.setVisible(show)
        if show:
            name = "sort-active.svg" if self._merge_sort_mode else "sort.svg"
            btn.setIcon(self._icon(name))
        btn.raise_()

    def _update_add_circle_button(self) -> None:
        """Plus-circle only appears once at least one PDF is queued."""
        btn = getattr(self, "add_circle_btn", None)
        if btn is None:
            return
        if getattr(self, "_merge_mode", False):
            show = self.merge_grid.count() > 0
        else:
            show = self.file_list.count() > 0
        btn.setVisible(show)
        btn.raise_()
        self._update_merge_trash_button()

    def _update_merge_trash_button(self) -> None:
        """Trash appears below + only while merge cards are multi-selected."""
        btn = getattr(self, "merge_trash_btn", None)
        grid = getattr(self, "merge_grid", None)
        if btn is None or grid is None:
            return
        show = bool(getattr(self, "_merge_mode", False)) and \
            grid.is_selection_mode() and bool(grid.selected_ids())
        btn.setVisible(show)
        btn.raise_()
        self._position_divider_button()

    def _on_merge_trash_clicked(self) -> None:
        removed = self.merge_grid.remove_selected()
        if removed:
            self._show_warning(
                f"Removed {len(removed)} PDF{'s' if len(removed) != 1 else ''} "
                "from merge.")

    def _cycle_merge_sort(self) -> None:
        """Merge-only sort cycle: name -> time -> default (repeat)."""
        if not self._merge_mode:
            return
        if self._merge_sort_mode == 0:
            self._merge_default_order = list(self.merge_grid.order())
            self.merge_grid.sort_by_name()
        elif self._merge_sort_mode == 1:
            self.merge_grid.sort_by_time()
        else:
            self.merge_grid.reorder(self._merge_default_order)
        self._merge_sort_mode = (self._merge_sort_mode + 1) % 3
        self._update_sort_button()
        label = {0: "Sorted by name", 1: "Sorted by time",
                 2: "Restored default order"}[self._merge_sort_mode]
        self._show_warning(label)

    def _on_shift_clicked(self) -> None:
        """Hand the finished file(s) over to the other page."""
        if self._merge_mode:
            target = self._merged_output
            if target is None or not target.exists():
                self._show_warning("Merge the PDFs first.")
                return
            self._exit_merge_mode()
            self.add_paths([target])
            self._show_warning(f"{target.name} added to the watermark remover.")
        else:
            outs = [p for p in self._cleaned_outputs if p.exists()]
            if len(outs) < 2:
                self._show_warning("Clean at least two PDFs first.")
                return
            self._add_merge_paths(outs)
            self._enter_merge_mode()
            self._show_warning(f"{len(outs)} cleaned PDF(s) added to merge.")

    def _on_divider_clicked(self) -> None:
        # in both modes this is the sidebar toggle; merge previews live on cards
        self._toggle_sidebar()

    def _show_merge_card_info(self, item_id: int) -> None:
        """Info popup for a merge card, including its current file location."""
        item = self.merge_grid.item(item_id)
        if item is None:
            return
        popup = _InfoPopup({
            "name": item.get("name", ""),
            "pages": item.get("pages", "-"),
            "size": item.get("size", "-"),
            "status": "Queued for merge",
            "location": str(item.get("path") or ""),
            "renameable": False,
        }, self)
        scrim = _Scrim(self)
        _paint_scrim(scrim, self)
        popup.destroyed.connect(lambda: (scrim.hide(), scrim.deleteLater()))
        popup.adjustSize()
        popup.popup(self.mapToGlobal(QPoint(
            max(0, (self.width() - popup.width()) // 2),
            max(0, (self.height() - popup.height()) // 2))))

    def _preview_merge_card(self, item_id: int) -> None:
        """Open a scrollable full-PDF popup without leaving merge mode."""
        item = self.merge_grid.item(item_id)
        if item is None:
            return
        path = Path(item["path"])
        if not path.exists():
            self._show_warning("That PDF is no longer available.")
            return
        scrim = _Scrim(self)
        _paint_scrim(scrim, self)
        popup = _MergePreviewDialog(path, self)
        popup.destroyed.connect(lambda: (scrim.hide(), scrim.deleteLater()))
        popup.exec()

    def _position_divider_button(self) -> None:
        """Watermark: left margin of left pane. Merge: right margin of left pane."""
        btn = getattr(self, "divider_btn", None)
        splitter = getattr(self, "_splitter", None)
        if btn is None or splitter is None:
            return
        geo = splitter.geometry()
        sizes = splitter.sizes()
        left = sizes[0] if (self.sidebar_action.isChecked() and len(sizes) == 2) \
            else splitter.width()
        # during a pane swap Qt can report a transient near-zero size; reuse
        # the last sane left-pane width so merge icons never jump to x=0
        if left < btn.width() + 50:
            left = getattr(self, "_last_left_pane", splitter.width())
        else:
            self._last_left_pane = left
        margin = int(left * 0.01)
        if getattr(self, "_merge_mode", False):
            px = geo.x() + max(0, left - btn.width() - margin)
        else:
            px = geo.x() + margin
        btn.move(px, geo.y() + 14)
        btn.raise_()
        y = geo.y() + 14 + 30 + 8
        shift = getattr(self, "shift_btn", None)
        if shift is not None:
            shift.move(px, y)
            shift.raise_()
            y += 30 + 8
        sort_btn = getattr(self, "sort_btn", None)
        if sort_btn is not None and sort_btn.isVisible():
            sort_btn.move(px, y)
            sort_btn.raise_()
            y += 30 + 8
        add_btn = getattr(self, "add_circle_btn", None)
        if add_btn is not None:
            add_btn.move(px, y)
            add_btn.raise_()
            y += 30 + 8
        trash_btn = getattr(self, "merge_trash_btn", None)
        if trash_btn is not None and trash_btn.isVisible():
            trash_btn.move(px, y)
            trash_btn.raise_()

    def _zoom_preview(self, factor: float) -> None:
        compare = self.preview.compare
        compare.set_zoom(1.0 if factor == 0.0 else compare.zoom() * factor)
        self._save_ui_state()

    def _fade_widget(self, widget: QWidget, start: float, end: float,
                     show: bool, handle=None) -> Optional[QVariantAnimation]:
        """Cross-fade ``widget`` opacity (panel easing, 0.3s).

        When ``handle`` is given, the divider hairline fades in lockstep so
        the sidebar and its line disappear together.
        """
        old = widget.graphicsEffect()
        if isinstance(old, QGraphicsOpacityEffect) and abs(old.opacity() - end) < 1e-6:
            return None
        if getattr(self, "_fade_anim", None) is not None:
            self._fade_anim.stop()
            self._fade_anim = None
        effect = old if isinstance(old, QGraphicsOpacityEffect) \
            else QGraphicsOpacityEffect(widget)
        widget.setGraphicsEffect(effect)
        anim = QVariantAnimation(widget)
        anim.setStartValue(start)
        anim.setEndValue(end)
        anim.setDuration(theme.MOTION["duration"])
        anim.setEasingCurve(theme.MOTION["easing"])
        anim.valueChanged.connect(effect.setOpacity)
        if handle is not None:
            anim.valueChanged.connect(handle.set_line_opacity)
        if not show:
            anim.finished.connect(lambda: widget.setGraphicsEffect(None))
        self._fade_anim = anim
        anim.start()
        return anim

    def _choose_files(self) -> None:
        names, _ = QFileDialog.getOpenFileNames(self, "Add PDFs", "", "PDF files (*.pdf)")
        if not names:
            return
        paths = [Path(n) for n in names]
        if self._merge_mode:
            self._add_merge_paths(paths)
        else:
            self.add_paths(paths)

    def _choose_merge_files(self) -> None:
        names, _ = QFileDialog.getOpenFileNames(self, "Add PDFs", "", "PDF files (*.pdf)")
        if names:
            self._add_merge_paths([Path(n) for n in names])

    @staticmethod
    def _default_output_dir() -> Path:
        docs = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.DocumentsLocation)
        return Path(docs or Path.home()) / "Markgo pdf"

    def _choose_output(self) -> None:
        start = str(self._output_dir or (self._paths[0].parent if self._paths else Path.home()))
        folder = QFileDialog.getExistingDirectory(self, "Choose output folder", start)
        if folder:
            self._output_dir = Path(folder)
            self._user_picked_output = True
            self._settings.setValue("output/dir", str(self._output_dir))
            self._update_output_actions()

    def _open_output_folder(self) -> None:
        if self._output_dir and self._output_dir.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._output_dir)))

    def _selected_rows(self) -> list[int]:
        return self.file_list.selected_indices()

    def _selected_path(self) -> Optional[Path]:
        rows = self._selected_rows()
        if not rows or rows[0] >= len(self._paths):
            return None
        return self._paths[rows[0]]

    def _update_table_visibility(self) -> None:
        """The queue table only exists on screen once there is a file."""
        if self.file_list.count() > 0:
            # file_list fills the full sidebar height and scrolls only its
            # rows beneath the pinned header; no outer scrollbar needed
            self.table_scroll.setWidgetResizable(True)
        self.table_scroll.setVisible(self.file_list.count() > 0)
        self._update_add_circle_button()

    def add_paths(self, paths: list[Path]) -> None:
        # Merge mode has its own independent queue/state.
        if self._merge_mode:
            self._add_merge_paths(paths)
            return
        added = 0
        limited = False
        for path in list(paths):
            if added >= self.max_import:
                limited = True
                break
            path = Path(path).expanduser().resolve()
            if path.suffix.lower() != ".pdf" or not path.exists():
                continue
            if path in self._paths:
                continue
            try:
                pages = page_count(path)
            except Exception:
                pages = None
            self.file_list.add(name=path.name, pages=str(pages or "-"),
                               size=human_size(path.stat().st_size))
            self._paths.append(path)
            added += 1
        if limited:
            QToolTip.showText(
                self.add_btn.mapToGlobal(self.add_btn.rect().center()),
                f"You can add up to {self.max_import} PDFs at a time.",
                self.add_btn)
        if added:
            self._hide_warning()
            self._reset_clean_button()
            self._update_table_visibility()
            if self.file_list.current_index() < 0:
                self.file_list.select(0)

    def _add_merge_paths(self, paths: list[Path]) -> None:
        """Add PDFs to the merge queue only (no watermark state touched)."""
        added = 0
        limited = False
        for path in list(paths):
            if added >= self.max_import:
                limited = True
                break
            path = Path(path).expanduser().resolve()
            if path.suffix.lower() != ".pdf" or not path.exists():
                continue
            if path in self._merge_paths:
                continue
            try:
                pages = page_count(path)
            except Exception:
                pages = None
            size = human_size(path.stat().st_size) if path.exists() else "-"
            self.merge_grid.add(path, str(pages or "-"), size)
            self._merge_paths.append(path)
            added += 1
        if limited:
            QToolTip.showText(
                self.merge_drop_zone.mapToGlobal(
                    self.merge_drop_zone.rect().center()),
                f"You can add up to {self.max_import} PDFs at a time.",
                self.merge_drop_zone)
        if added:
            self._sync_merge_output_name()
            self._sync_merge_scroll()

    def _sync_merge_scroll(self) -> None:
        has_rows = self.merge_grid.count() > 0
        # with files only the cards remain, starting at the top-left and
        # scrolling inside the dashed border; without them the centred
        # empty state (hint + big button) fills the zone
        self.merge_scroll.setVisible(has_rows)
        self.merge_empty.setVisible(not has_rows)
        # recompute the scroll extent for the current card sizes/rows
        # (idempotent; keeps the grid from being clamped to the viewport)
        self.merge_scroll.setWidgetResizable(True)
        self._update_add_circle_button()

    def _sync_drop_margins(self) -> None:
        """Keep the zone's content inside the painted 5% dashed border."""
        layout = self.merge_drop_zone.layout()
        if layout is None:
            return
        rect = self.merge_drop_zone.rect()
        mx = max(12, int(rect.width() * 0.05))
        my = max(12, int(rect.height() * 0.05))
        margins = layout.contentsMargins()
        if (margins.left(), margins.top(),
                margins.right(), margins.bottom()) != (mx, my, mx, my):
            layout.setContentsMargins(mx, my, mx, my)

    def _on_merge_zone_clicked(self) -> None:
        # the file picker opens only while the merge queue is empty
        if self.merge_grid.count() == 0:
            self._choose_merge_files()

    def _remove_selected(self) -> None:
        self._remove_rows(self._selected_rows())

    def _merge_selected_files(self) -> None:
        """Send only the selected watermark-table PDFs to the merge page."""
        selected = sorted(self.file_list.selected_indices())
        paths = [self._paths[i] for i in selected
                 if 0 <= i < len(self._paths)]
        if len(paths) < 2:
            self._show_warning("Select at least two PDFs to merge.")
            return
        self._add_merge_paths(paths)
        self._enter_merge_mode()
        self._show_warning(f"{len(paths)} selected PDF(s) added to merge.")

    def _remove_rows(self, rows: list[int]) -> None:
        rows = [r for r in sorted(set(rows)) if 0 <= r < len(self._paths)]
        if not rows:
            return
        for row in reversed(rows):
            path = self._paths.pop(row)
            self._analyses.pop(path, None)
        self.file_list.remove_rows(rows)
        self._reset_clean_button()
        self._update_table_visibility()
        if not self._paths:
            self._preview_token += 1
            self._preview_docs = []
            self._preview_paths_list = []
            self.file_list.set_active_row(-1)
            self.preview.clear("Add a PDF to preview it.")
            self._set_doc_title("")
        elif self.file_list.current_index() < 0:
            self.file_list.select(0)

    def _open_in_folder(self, row: int) -> None:
        if 0 <= row < len(self._paths):
            QDesktopServices.openUrl(
                QUrl.fromLocalFile(str(self._paths[row].parent)))

    def _open_pdf(self, row: int) -> None:
        if not 0 <= row < len(self._paths):
            return
        output = str(self.file_list.details(row).get("output") or "")
        target = (Path(output) if output and Path(output).exists()
                  else self._paths[row])
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))

    def _rename_row(self, row: int) -> None:
        if not 0 <= row < len(self._paths):
            return
        path = self._paths[row]
        scrim = _Scrim(self)
        _paint_scrim(scrim, self)
        try:
            dialog = _RenameDialog(path.stem, self)
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            name = dialog.value()
        finally:
            scrim.hide()
            scrim.deleteLater()
        if name.strip():
            self._apply_rename(row, name)

    def _apply_rename(self, row: int, name: str) -> None:
        if not 0 <= row < len(self._paths):
            return
        path = self._paths[row]
        name = name.strip()
        if not name:
            return
        if not name.lower().endswith(".pdf"):
            name += ".pdf"
        target = path.with_name(name)
        if target == path:
            return
        try:
            path.rename(target)
        except OSError as exc:
            self._show_warning(f"Could not rename: {exc}")
            return
        self._analyses.pop(path, None)
        self._paths[row] = target
        self.file_list.set_details(row, name=target.name)
        if row in self._selected_rows():
            self._refresh_preview()

    def _show_info_popup(self, row: int) -> None:
        details = self.file_list.details(row)
        if not details:
            return
        popup = _InfoPopup(details, self)
        popup.renameTo.connect(lambda name: self._apply_rename(row, name))
        scrim = _Scrim(self)
        _paint_scrim(scrim, self)
        popup.destroyed.connect(lambda: (scrim.hide(), scrim.deleteLater()))
        popup.adjustSize()
        popup.popup(self.mapToGlobal(QPoint(
            max(0, (self.width() - popup.width()) // 2),
            max(0, (self.height() - popup.height()) // 2))))

    def _open_download_folder(self, row: int) -> None:
        details = self.file_list.details(row)
        output = str(details.get("output") or "")
        if output and Path(output).exists():
            QDesktopServices.openUrl(
                QUrl.fromLocalFile(str(Path(output).parent)))
        else:
            self._show_warning(
                "The cleaned file is not in the output folder yet.")

    def _options_changed(self) -> None:
        self._save_ui_state()
        self._refresh_preview()

    # ------------------------------------------------------------ warnings
    def _show_warning(self, text: str) -> None:
        """Show a transient status in the top bar in place of the file name."""
        label = self.warning_label
        label.setText(text)
        label.setVisible(False)
        self._status_text = text
        self._update_doc_label()
        self._warning_timer.start(2500)

    def _hide_warning(self) -> None:
        self._warning_timer.stop()
        label = getattr(self, "warning_label", None)
        if label is not None:
            label.setText("")
            label.setVisible(False)
        self._status_text = ""
        self._update_doc_label()

    # ------------------------------------------------------- updates/about
    def _check_updates(self, user: bool = True) -> None:
        if self._latest_update is not None:
            if user:
                self._show_update_popup()
            return
        if self._update_worker is not None:
            self._update_check_user = self._update_check_user or user
            return
        self._update_check_user = user
        worker = UpdateWorker(self)
        worker.ready.connect(self._update_ready)
        worker.failed.connect(self._update_failed)
        worker.finished.connect(worker.deleteLater)
        worker.finished.connect(self._update_done)
        self._update_worker = worker
        worker.start()

    def _update_done(self) -> None:
        self._update_worker = None

    def _update_ready(self, tag: str, name: str, url: str) -> None:
        if _version_tuple(tag) > _version_tuple(__version__):
            self._latest_update = (tag, name, url)
            self.update_row.set_text(f"Update available: {tag}", accent=True)
            if self._update_check_user:
                self._show_update_popup()
        else:
            self._latest_update = None
            self.update_row.set_text("Check for updates")
            if self._update_check_user:
                self._show_warning("Markgo is up to date.")

    def _show_update_popup(self) -> None:
        if not self._latest_update:
            return
        tag, name, url = self._latest_update
        box = QMessageBox(self)
        box.setWindowTitle("Update available")
        box.setText(f"{name or tag} is available.")
        box.setInformativeText(
            f"You are running Markgo {__version__}.\n"
            "Download the new version from the release page.")
        update_btn = box.addButton(
            "Update", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Later", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is update_btn and url:
            QDesktopServices.openUrl(QUrl(url))

    def _update_failed(self) -> None:
        if self._update_check_user:
            self._show_warning("Could not check for updates.")

    def _show_about(self) -> None:
        scrim = _Scrim(self)
        _paint_scrim(scrim, self)
        try:
            _AboutDialog(self).exec()
        finally:
            scrim.hide()
            scrim.deleteLater()

    # ------------------------------------------------------------- preview
    def _selection_changed(self) -> None:
        self._refresh_preview()

    @staticmethod
    def _preview_cache_key(path: Path, options: CleanOptions) -> tuple:
        try:
            stamp = path.stat().st_mtime_ns
        except OSError:
            stamp = 0
        return (str(path), stamp, tuple(sorted(vars(options).items())))

    def _cache_preview(self, key: tuple, bundle: tuple) -> None:
        self._preview_cache.pop(key, None)
        self._preview_cache[key] = bundle
        while len(self._preview_cache) > 24:
            self._preview_cache.pop(next(iter(self._preview_cache)))

    @staticmethod
    def _doc_entry(title: str, before=None, after=None,
                   ready: bool = True, error: str = "") -> dict:
        return {"title": title, "before": before, "after": after,
                "ready": ready, "error": error}

    def _refresh_preview(self) -> None:
        rows = [i for i in self._selected_rows() if 0 <= i < len(self._paths)]
        paths = [self._paths[i] for i in rows]
        self._preview_token += 1
        if not paths:
            self._preview_docs = []
            self._preview_paths_list = []
            self._preview_selected_rows = []
            self.file_list.set_active_row(-1)
            self.preview.clear("Select a PDF to preview it.")
            self._set_doc_title("")
            return
        self._preview_selected_rows = rows
        if len(paths) == 1:
            self._preview_path(paths[0], rows[0])
        else:
            self._preview_paths(paths, rows)

    def _preview_path(self, path: Path, row: Optional[int] = None) -> None:
        self._set_doc_title(path.name)
        self._preview_token += 1
        token = self._preview_token
        if row is None:
            row = next((i for i, p in enumerate(self._paths) if p == path), -1)
        self.file_list.set_active_row(row)
        options = self._options()
        key = self._preview_cache_key(path, options)
        self._preview_token_keys[token] = key
        cached = self._preview_cache.get(key)
        if cached is not None:
            analysis, before, after = cached
            self._preview_ready(token, "", analysis, before, after)
            return
        self.preview.clear("Analysing…")
        worker = PreviewWorker(token, path, options, self)
        worker.ready.connect(self._preview_ready)
        worker.finished.connect(worker.deleteLater)
        self._preview_worker = worker
        worker.start()

    def _preview_paths(self, paths: list[Path], rows: list[int]) -> None:
        """Continuous multi-PDF preview in exact table order."""
        self._preview_token += 1
        token = self._preview_token
        options = self._options()
        keys = [self._preview_cache_key(p, options) for p in paths]
        self._preview_token_keys[token] = keys
        self._preview_selected_rows = list(rows)
        self._preview_paths_list = list(paths)
        self._preview_docs = []
        skip = set()
        for i, (path, key) in enumerate(zip(paths, keys)):
            cached = self._preview_cache.get(key)
            if cached is not None:
                analysis, before, after = cached
                self._preview_docs.append(
                    self._doc_entry(path.name, self._pixmaps(before),
                                    self._pixmaps(after)))
                skip.add(i)
            else:
                self._preview_docs.append(
                    self._doc_entry(path.name, ready=False))
        self._set_doc_title(paths[0].name)
        self.file_list.set_active_row(rows[0])
        self.preview.set_documents(self._preview_docs)
        if len(skip) < len(paths):
            worker = MultiPreviewWorker(token, paths, options, skip, self)
            worker.docReady.connect(self._multi_preview_ready)
            worker.finished.connect(worker.deleteLater)
            self._preview_worker = worker
            worker.start()

    def _preview_active_doc_changed(self, index: int) -> None:
        """Keep the sidebar glow in sync with the PDF visible in the preview."""
        rows = getattr(self, "_preview_selected_rows", [])
        if 0 <= index < len(rows) and 0 <= rows[index] < len(self._paths):
            self.file_list.set_active_row(rows[index])
            self._set_doc_title(self._paths[rows[index]].name)

    def _preview_ready(self, token: int, error: str, analysis, before: list, after: list) -> None:
        if token != self._preview_token:
            return
        if error or analysis is None:
            self.preview.clear(f"Preview failed: {error}")
            return
        self._cache_preview(
            self._preview_token_keys.pop(token,
                                         self._preview_cache_key(
                                             Path(analysis.path), self._options())),
            (analysis, before, after))
        self._analyses[analysis.path] = analysis
        row = next((i for i, p in enumerate(self._paths) if p == Path(analysis.path)), None)
        if row is not None:
            self.file_list.set_details(
                row,
                name=analysis.path.name,
                pages=str(analysis.pages or "-"),
                size=human_size(analysis.size_bytes),
                watermarks=analysis.summary(),
            )
        before_pix = self._pixmaps(before)
        after_pix = self._pixmaps(after)
        self.preview.set_images(before_pix or None, after_pix or None)

    def _multi_preview_ready(self, token: int, index: int, error: str,
                             analysis, before: list, after: list) -> None:
        if token != self._preview_token or not 0 <= index < len(self._preview_paths_list):
            return
        path = self._preview_paths_list[index]
        if error or analysis is None:
            self._preview_docs[index] = self._doc_entry(
                path.name, ready=True, error=error or "Preview failed")
        else:
            keys = self._preview_token_keys.get(token)
            if keys and index < len(keys):
                self._cache_preview(keys[index], (analysis, before, after))
            self._analyses[analysis.path] = analysis
            row = next((i for i, p in enumerate(self._paths) if p == path), None)
            if row is not None:
                self.file_list.set_details(
                    row,
                    name=path.name,
                    pages=str(analysis.pages or "-"),
                    size=human_size(analysis.size_bytes),
                    watermarks=analysis.summary(),
                )
            self._preview_docs[index] = self._doc_entry(
                path.name, self._pixmaps(before), self._pixmaps(after))
        self.preview.set_documents(self._preview_docs, preserve_scroll=True)

    @staticmethod
    def _pixmaps(images: list | None) -> list:
        result = []
        for data in images or []:
            pix = QPixmap()
            if data and pix.loadFromData(data, "PNG"):
                result.append(pix)
        return result

    # --------------------------------------------------------------- merge
    def _default_merge_dir(self) -> Path:
        docs = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.DocumentsLocation)
        return Path(docs or Path.home()) / "Markgo pdf" / "Merged pdf"

    def _toggle_merge_mode(self) -> None:
        if self._merge_mode:
            self._exit_merge_mode()
        else:
            self._enter_merge_mode()

    def _enter_merge_mode(self) -> None:
        if self._merge_mode:
            return
        self._merge_mode = True
        self.merge_btn.set_icon_name("eraser.svg")
        # swap the left pane: the merge drop zone + card grid replace the
        # preview surface; re-apply the sizes so the right sidebar keeps
        # exactly the width it has on the watermark page
        sizes = self._splitter.sizes()
        self._splitter.replaceWidget(0, self.merge_left)
        if len(sizes) >= 2:
            self._splitter.setSizes(sizes[:2])
        self.merge_left.show()
        self.preview.hide()
        # the right sidebar: dashed add row above the output name
        self.drop_header.show()
        self.table_scroll.hide()
        self._hide_warning()
        self.merge_out_row.show()
        # the bottom action becomes "Merge PDFs"
        self.clean_btn.setText("Merge PDFs")
        self._update_divider_button()
        self.merge_result_scroll.setVisible(self.merge_result_list.count() > 0)
        self._refresh_merge_grid()

    def _exit_merge_mode(self) -> None:
        if not self._merge_mode:
            return
        self._merge_mode = False
        self.merge_btn.set_icon_name("merge.svg")
        # same width preservation as on the way in
        sizes = self._splitter.sizes()
        self._splitter.replaceWidget(0, self.preview)
        if len(sizes) >= 2:
            self._splitter.setSizes(sizes[:2])
        self.preview.show()
        self.merge_left.hide()
        self.drop_header.show()
        self.merge_out_row.hide()
        self.merge_result_scroll.setVisible(False)
        self._hide_warning()
        self._update_table_visibility()
        self._reset_clean_button()
        self._update_divider_button()
        # restore watermark preview for the current watermark selection
        self._refresh_preview()

    def _refresh_merge_grid(self) -> None:
        """Rebuild the merge card grid from the merge-only queue."""
        self.merge_grid.clear()
        for path in self._merge_paths:
            try:
                pages = page_count(path)
            except Exception:
                pages = None
            size = human_size(path.stat().st_size) if path.exists() else "-"
            self.merge_grid.add(path, str(pages or "-"), size)
        self._sync_merge_output_name()
        self._sync_merge_scroll()
        # rebuilt content starts at the top-left
        self.merge_scroll.verticalScrollBar().setValue(0)

    def _merge_order_changed(self, order: list[int]) -> None:
        paths = [self.merge_grid.path_at(i) for i in order]
        paths = [p for p in paths if p is not None]
        # merge order is independent; never touch the watermark queue
        self._merge_paths = paths
        self._sync_merge_output_name()
        self._sync_merge_scroll()

    def _merge_paths_dropped(self, paths: list[Path]) -> None:
        self._add_merge_paths(paths)

    def _merge_choose_output_folder(self) -> None:
        start = str(self._merge_dir or Path.home())
        folder = QFileDialog.getExistingDirectory(
            self, "Choose output folder", start)
        if folder:
            self._merge_dir = Path(folder)

    def _sync_merge_output_name(self) -> None:
        # Default to the first merge PDF's name; never read watermark state.
        if not self.merge_out_row.name_edit.text().strip() and self._merge_paths:
            self.merge_out_row.name_edit.setText(self._merge_paths[0].name)

    def _merged_output_path(self) -> Path:
        name = self.merge_out_row.name_edit.text().strip()
        if not name and self._merge_paths:
            name = self._merge_paths[0].name
        if not name:
            name = "merged"
        if not name.lower().endswith(".pdf"):
            name += ".pdf"
        base = self._merge_dir or self._default_merge_dir()
        return Path(base) / f"Merged {name}"

    def _sync_merge_result(self, path: Path) -> None:
        """Show only the merged output file in the merge sidebar table."""
        self.merge_result_paths = [path]
        self.merge_result_list.clear()
        try:
            pages = str(page_count(path))
        except Exception:
            pages = "-"
        size = human_size(path.stat().st_size) if path.exists() else "-"
        self.merge_result_list.add(path.name, pages, size)
        self.merge_result_list.set_details(
            0, status="Done", output=str(path), take_to_watermark=True)
        self.merge_result_scroll.setWidgetResizable(True)
        self.merge_result_scroll.setVisible(self._merge_mode)

    @staticmethod
    def _merge_signature(paths: list[Path], exclude: Optional[Path] = None) -> tuple:
        """Fingerprint of the exact sources that produced a merged file.

        ``exclude`` skips the output itself when it was also added as a
        source: its mtime changes on every merge, which would otherwise
        make the same queue look new forever.
        """
        skip = str(exclude.resolve()) if exclude is not None else None
        sig = []
        for path in paths:
            resolved = str(path.resolve())
            if skip is not None and resolved == skip:
                sig.append((resolved, 0, 0))
                continue
            try:
                st = path.stat()
                sig.append((resolved, st.st_size, st.st_mtime_ns))
            except OSError:
                sig.append((resolved, -1, -1))
        return tuple(sig)

    def _merge_clicked(self) -> None:
        paths = list(self._merge_paths)
        if len(paths) < 2:
            self._show_warning("Add at least two PDFs to merge.")
            return
        target = self._merged_output_path()
        sig = self._merge_signature(paths, exclude=target)
        # Only a true duplicate (same output, same sources in the same
        # order) is skipped. Adding a PDF, reordering, or reusing a name
        # that already exists produces a fresh merged file.
        if (target.exists() and self._merged_output == target
                and self._merged_signature == sig):
            self._sync_merge_result(target)
            self._update_shift_button()
            self._show_warning("Already present")
            return
        self._show_warning("Downloading...")
        QApplication.processEvents()
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp_name = tempfile.mkstemp(suffix=".pdf", dir=str(target.parent))
            os.close(fd)
            tmp = Path(tmp_name)
            try:
                merge_pdf(paths, tmp)
                os.replace(tmp, target)
            finally:
                if tmp.exists():
                    tmp.unlink()
        except Exception as exc:
            self._show_warning(f"Merge failed: {exc}")
            return
        self._merged_output = target
        self._merged_signature = sig
        self._sync_merge_result(target)
        self._update_shift_button()
        self._show_warning("Downloaded")

    # ---------------------------------------------- merge result row menu
    def _show_merge_result_info(self, row: int) -> None:
        details = self.merge_result_list.details(row)
        if not details:
            return
        popup = _InfoPopup(details, self)
        scrim = _Scrim(self)
        _paint_scrim(scrim, self)
        popup.destroyed.connect(lambda: (scrim.hide(), scrim.deleteLater()))
        popup.adjustSize()
        popup.popup(self.mapToGlobal(QPoint(
            max(0, (self.width() - popup.width()) // 2),
            max(0, (self.height() - popup.height()) // 2))))

    def _open_merge_result_folder(self, row: int) -> None:
        if 0 <= row < len(self.merge_result_paths):
            QDesktopServices.openUrl(QUrl.fromLocalFile(
                str(self.merge_result_paths[row].parent)))

    def _open_merge_result_pdf(self, row: int) -> None:
        if 0 <= row < len(self.merge_result_paths):
            QDesktopServices.openUrl(QUrl.fromLocalFile(
                str(self.merge_result_paths[row])))

    def _remove_merge_result_rows(self, rows: list[int]) -> None:
        self.merge_result_list.clear()
        self.merge_result_paths = []
        self.merge_result_scroll.setVisible(False)
        self._merged_output = None
        self._merged_signature = ()
        self._update_shift_button()

    def _take_merge_result_to_watermark(self, row: int) -> None:
        if not 0 <= row < len(self.merge_result_paths):
            return
        path = self.merge_result_paths[row]
        target = path if path.exists() else self._merged_output
        if target is None or not target.exists():
            self._show_warning("The merged file is no longer available.")
            return
        self._exit_merge_mode()
        self.add_paths([target])
        self._show_warning(f"{target.name} added to the watermark remover.")

    # --------------------------------------------------------------- batch
    def _clean_clicked(self) -> None:
        if self._merge_mode:
            self._merge_clicked()
        elif self._download_mode:
            self._open_output_folder()
        else:
            self._start_batch()

    def _reset_clean_button(self) -> None:
        self._download_mode = False
        if self._merge_mode:
            self.clean_btn.setText("Merge PDFs")
        else:
            self.clean_btn.setText("Clean PDFs")
        self.clean_btn.set_variant("red")

    def _start_batch(self) -> None:
        if self._batch_worker is not None:
            return
        if not self._paths:
            self._show_warning("Add at least one PDF first.")
            return
        if not self._output_dir:
            self._show_warning("Choose an output folder first.")
            return
        self._jobs = [Job(src=path) for path in self._paths]
        self._reset_clean_button()
        self.file_list.set_all(status="Queued", message="", output="")
        self.progress.setValue(0)
        self.progress.setVisible(True)
        self._set_running(True)

        worker = BatchWorker(self._jobs, self._output_dir, self._options(),
                             self.ocr_action.isChecked(), self)
        worker.jobChanged.connect(self._job_changed)
        worker.progress.connect(self._job_progress)
        worker.finishedReport.connect(self._batch_finished)
        worker.finished.connect(worker.deleteLater)
        self._batch_worker = worker
        worker.start()

    def _set_running(self, running: bool) -> None:
        for widget in (self.clean_btn, self.file_list, self.add_btn):
            widget.setEnabled(not running)
        self.ocr_action.setEnabled(not running and ocr_available())
        self.remove_selected_action.setEnabled(not running)

    def _job_changed(self, row: int, status: str, message: str) -> None:
        if row >= self.file_list.count():
            return
        job = self._jobs[row] if row < len(self._jobs) else None
        fields: dict = {"status": status, "message": message}
        if job and job.analysis and job.analysis.ok:
            fields["pages"] = str(job.analysis.pages)
            fields["watermarks"] = job.analysis.summary()
        self.file_list.set_details(row, **fields)

    def _job_progress(self, row: int, page: int, total: int) -> None:
        done = row + (page / total if total else 0)
        self.progress.setValue(int(100 * done / max(len(self._jobs), 1)))

    def _batch_finished(self, report: BatchReport) -> None:
        self._batch_worker = None
        self._set_running(False)
        self.progress.setVisible(False)
        try:
            report.write()
        except Exception:
            pass
        self._update_output_actions()
        for job in report.jobs:
            if job.status == "Done" and job.analysis:
                self._analyses[job.src] = job.analysis
        done_rows = [i for i, job in enumerate(report.jobs) if job.status == "Done"]
        for index, job in enumerate(report.jobs):
            if job.status == "Done" and job.output:
                self.file_list.set_details(index, output=str(job.output))
        # cleaned outputs feed the "shift to merge" handoff icon
        self._cleaned_outputs = [
            Path(job.output) for job in report.jobs
            if job.status == "Done" and job.output]
        self._update_shift_button()
        if done_rows:
            self._download_mode = True
            self.clean_btn.setText("Download PDFs")
            self.clean_btn.set_variant("green")
            self.file_list.select_many(done_rows)

    # ------------------------------------------------------ frameless chrome
    def _set_frame_rounded(self, maxed: bool) -> None:
        """Round the main frame only while windowed; square it when maximized."""
        for widget in (self.centralWidget(),
                       getattr(self, "_side_panel", None)):
            if widget is None:
                continue
            if bool(widget.property("maxed")) == bool(maxed):
                continue
            widget.setProperty("maxed", bool(maxed))
            style = widget.style()
            if style is not None:
                style.unpolish(widget)
                style.polish(widget)

    def changeEvent(self, event) -> None:  # noqa: N802 - Qt naming
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            self._set_frame_rounded(self._maxed or self.isMaximized())

    def _toggle_maximized(self) -> None:
        if self._maxed:
            if self._restore_geo is not None:
                self.setGeometry(self._restore_geo)
            self._maxed = False
        else:
            self._restore_geo = self.geometry()
            screen = self.screen() or QApplication.primaryScreen()
            self.setGeometry(screen.availableGeometry())
            self._maxed = True
        self._set_frame_rounded(self._maxed)
        self._max_btn.set_icon_name(
            "maximize.svg" if not self._maxed else "restore.svg")

    def nativeEvent(self, eventType, message):  # noqa: N802 - Qt naming
        """Windows hit-testing so the frameless window still resizes natively."""
        if sys.platform == "win32" and eventType == b"windows_generic_MSG":
            from ctypes import wintypes

            try:
                msg = wintypes.MSG.from_address(int(message))
            except Exception:
                msg = None
            if msg is not None and msg.message == 0x0084:  # WM_NCHITTEST
                if self.isMaximized() or self._maxed:
                    # No resize borders while maximized - the screen edges stay
                    # available to the shell (auto-hidden taskbar reveal).
                    return True, 1  # HTCLIENT
                pos = self.mapFromGlobal(QCursor.pos())
                x, y = pos.x(), pos.y()
                w, h = self.width(), self.height()
                b = self.EDGE
                left, right = x < b, x >= w - b
                top, bottom = y < b, y >= h - b
                hit = None
                if top and left:
                    hit = 13  # HTTOPLEFT
                elif top and right:
                    hit = 14  # HTTOPRIGHT
                elif bottom and left:
                    hit = 16  # HTBOTTOMLEFT
                elif bottom and right:
                    hit = 17  # HTBOTTOMRIGHT
                elif left:
                    hit = 10  # HTLEFT
                elif right:
                    hit = 11  # HTRIGHT
                elif top:
                    hit = 12  # HTTOP
                elif bottom:
                    hit = 15  # HTBOTTOM
                if hit is not None:
                    return True, hit
                return True, 1  # HTCLIENT
        return super().nativeEvent(eventType, message)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 - Qt naming
        # getattr guards: filters can fire while _build_ui is still
        # constructing the widgets these attributes refer to
        if obj is getattr(self, "_splitter", None) \
                and event.type() == QEvent.Type.Resize:
            self._position_divider_button()
        if obj is getattr(self, "merge_drop_zone", None) \
                and event.type() == QEvent.Type.Resize:
            self._sync_drop_margins()
        if obj is getattr(self, "settings_menu", None) \
                and hasattr(self, "output_row"):
            kind = event.type()
            if kind == QEvent.Type.MouseMove:
                inside = self.output_row.geometry().contains(
                    event.position().toPoint())
                if inside:
                    self.output_row.start_marquee()
                else:
                    self.output_row.stop_marquee()
            elif kind in (QEvent.Type.Leave, QEvent.Type.Hide):
                self.output_row.stop_marquee()
        return super().eventFilter(obj, event)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt naming
        super().resizeEvent(event)
        self._update_doc_label()
        self._position_divider_button()

    # ------------------------------------------------------ drag and drop
    def dragEnterEvent(self, event) -> None:  # noqa: N802 - Qt naming
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802
        paths = [Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()]
        self.add_paths(paths)
        event.acceptProposedAction()

    def closeEvent(self, event) -> None:  # noqa: N802
        self._save_ui_state()
        for worker in (self._preview_worker, self._batch_worker):
            if worker is not None and worker.isRunning():
                worker.wait(2000)
        super().closeEvent(event)
