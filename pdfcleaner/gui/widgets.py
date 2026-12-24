"""Reusable widgets: drop area, file queue and the before/after comparison."""
from __future__ import annotations

import html
from pathlib import Path
from typing import Optional

from PySide6.QtCore import (
    QEvent, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer,
    QVariantAnimation, Signal,
)
from PySide6.QtGui import (
    QBrush, QColor, QCursor, QFont, QFontMetrics, QIcon, QLinearGradient,
    QPainter, QPainterPath, QPen, QPixmap,
)
from PySide6.QtWidgets import (
    QAbstractButton, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMenu,
    QPushButton, QSizePolicy, QToolTip, QVBoxLayout, QWidget,
)

from . import theme

# --------------------------------------------------------------------------
# Painted icons (drawn locally so the app stays fully offline)
# --------------------------------------------------------------------------

def _new_pixmap(size: int) -> tuple[QPixmap, QPainter]:
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    return pix, painter


def rounded_pixmap(pix: QPixmap, radius: int) -> QPixmap:
    """Round the corners of a pixmap (used for the app logo)."""
    out = QPixmap(pix.size())
    out.fill(Qt.GlobalColor.transparent)
    painter = QPainter(out)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QBrush(pix))
    rect = QRect(0, 0, pix.width(), pix.height())
    painter.drawRoundedRect(rect, radius, radius)
    painter.end()
    return out


def folder_icon(size: int = 14, color: str = "#d5d8dd") -> QPixmap:
    pix, p = _new_pixmap(size)
    pen = QPen(QColor(color), max(1.3, size / 9))
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    m = size * 0.14
    tab_w = size * 0.34
    path = QPainterPath()
    path.moveTo(m, m + size * 0.24)
    path.lineTo(m + tab_w, m + size * 0.24)
    path.lineTo(m + tab_w + size * 0.1, m + size * 0.36)
    path.lineTo(m + size - m, m + size * 0.36)
    path.lineTo(m + size - m, m + size - m)
    path.lineTo(m, m + size - m)
    path.closeSubpath()
    p.drawPath(path)
    p.end()
    return pix


def trash_icon(size: int = 14, color: str = "#d5d8dd") -> QPixmap:
    """SF-style trash can: lid, handle and a tapered body."""
    pix, p = _new_pixmap(size)
    pen = QPen(QColor(color), max(1.2, size / 11))
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    top = size * 0.24
    p.drawLine(QPointF(size * 0.14, top), QPointF(size * 0.86, top))
    p.drawLine(QPointF(size * 0.40, top - size * 0.09),
               QPointF(size * 0.60, top - size * 0.09))
    body = QPainterPath()
    body.moveTo(size * 0.22, top + size * 0.08)
    body.lineTo(size * 0.30, size * 0.88)
    body.lineTo(size * 0.70, size * 0.88)
    body.lineTo(size * 0.78, top + size * 0.08)
    p.drawPath(body)
    for x in (0.40, 0.50, 0.60):
        p.drawLine(QPointF(size * x, top + size * 0.22),
                   QPointF(size * x, size * 0.72))
    p.end()
    return pix


def human_size(num: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if num < 1024 or unit == "GB":
            return f"{num:.0f} {unit}" if unit == "B" else f"{num:.1f} {unit}"
        num /= 1024
    return f"{num:.1f} GB"


def _color(spec: str) -> QColor:
    """Build a QColor from a hex or ``rgba(r,g,b,a)`` token (Qt's QColor
    cannot parse the rgba() form used by the design tokens)."""
    if spec.startswith("rgba("):
        parts = spec[5:-1].replace(" ", "").split(",")
        color = QColor(int(float(parts[0])), int(float(parts[1])), int(float(parts[2])))
        if len(parts) > 3:
            color.setAlphaF(float(parts[3]))
        return color
    return QColor(spec)


def _font(px: int, weight: int = 400) -> QFont:
    font = QFont(theme.load_fonts())
    font.setPixelSize(px)
    font.setWeight(QFont.Weight(weight))
    return font


def _mono_font(px: int, weight: int = 400) -> QFont:
    return theme.mono_font(px, QFont.Weight(weight))


# --------------------------------------------------------------------------
# 3D pushable button (button-82 style)
# --------------------------------------------------------------------------

class PushableButton(QAbstractButton):
    """Three-layer 3D pushable button (button-82) in the brand accent."""

    RADIUS = 12
    LIFT = 4.0
    HOVER_LIFT = 6.0
    PRESS_LIFT = 2.0

    def __init__(self, text: str, parent=None):
        super().__init__(parent)
        self.setText(text)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self._lift = self.LIFT
        self._hover = False
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(theme.MOTION["duration"])
        self._anim.setEasingCurve(theme.MOTION["easing"])
        self._anim.valueChanged.connect(self._set_lift)

    def _set_lift(self, value) -> None:
        self._lift = float(value)
        self.update()

    def _animate_to(self, target: float) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._lift)
        self._anim.setEndValue(target)
        self._anim.start()

    def enterEvent(self, event) -> None:  # noqa: N802 - Qt naming
        self._hover = True
        self._animate_to(self.HOVER_LIFT)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover = False
        self._animate_to(self.LIFT)
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.isEnabled():
            self._animate_to(self.PRESS_LIFT)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._animate_to(self.HOVER_LIFT if self._hover else self.LIFT)
        super().mouseReleaseEvent(event)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt naming
        metrics = QFontMetrics(_font(14, 600))
        return QSize(metrics.horizontalAdvance(self.text()) + 64,
                     metrics.height() + 30)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        enabled = self.isEnabled()
        lift = self._lift if enabled else self.LIFT
        face = QRectF(0, 10, self.width(), self.height() - 16)
        front = face.translated(0, -lift)
        shadow = face.translated(0, 2 + (lift - self.LIFT) * 0.5)

        # shadow layer (hsl(0 0% 0% / 0.25))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_color("rgba(0,0,0,0.25)"))
        painter.drawRoundedRect(shadow, self.RADIUS, self.RADIUS)

        # edge layer (dark pink gradient)
        if enabled:
            gradient = QLinearGradient(face.left(), 0, face.right(), 0)
            gradient.setColorAt(0.0, QColor("#52001B"))
            gradient.setColorAt(0.08, QColor("#A30036"))
            gradient.setColorAt(0.92, QColor("#A30036"))
            gradient.setColorAt(1.0, QColor("#52001B"))
            painter.setBrush(gradient)
        else:
            painter.setBrush(_color("#111111"))
        painter.drawRoundedRect(face, self.RADIUS, self.RADIUS)

        # front layer (hsl(345 100% 47%), brightness(110%) on hover)
        if not enabled:
            painter.setBrush(_color("#1F1F1F"))
        elif self.isDown():
            painter.setBrush(QColor("#D90037"))
        elif self._hover:
            painter.setBrush(QColor("#FF1A4F"))
        else:
            painter.setBrush(QColor("#F0003C"))
        painter.drawRoundedRect(front, self.RADIUS, self.RADIUS)

        painter.setFont(_font(14, 600))
        painter.setPen(_color("#FFFFFF") if enabled else _color("#71717A"))
        painter.drawText(front, Qt.AlignmentFlag.AlignCenter, self.text())

        if self.hasFocus():
            painter.setPen(QPen(_color("#F0003C"), 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(front.adjusted(-3, -3, 3, 3),
                                    self.RADIUS + 3, self.RADIUS + 3)
        painter.end()


# --------------------------------------------------------------------------
# 3D push button (button-30 style)
# --------------------------------------------------------------------------

class Push3DButton(QPushButton):
    """3D push button: mono label, inset base band, lift on hover.

    Mirrors the CSS ``button-30`` look (Qt has no box-shadow, so the face,
    base band and drop shadow are painted by hand). Two colour variants:
    the white ``light`` one and the accent ``red`` one.
    """

    RADIUS = 6

    VARIANTS = {
        "light": {
            "face": "#FCFCFD", "band": "#D6D6E7", "press": "#E4E4EF",
            "text": "#36395A", "focus": "#D6D6E7",
        },
        "red": {
            "face": "#F0003C", "band": "#A30036", "press": "#FF1A4F",
            "text": "#FFFFFF", "focus": "#FF6B93",
        },
        "green": {
            "face": "#16A34A", "band": "#0B5D29", "press": "#22C55E",
            "text": "#FFFFFF", "focus": "#86EFAC",
        },
    }

    def __init__(self, text: str, parent=None, variant: str = "light"):
        super().__init__(text, parent)
        self._colors = self.VARIANTS.get(variant, self.VARIANTS["light"])
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(44)
        self.setMinimumWidth(140)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def set_variant(self, variant: str) -> None:
        self._colors = self.VARIANTS.get(variant, self.VARIANTS["light"])
        self.update()

    def enterEvent(self, event) -> None:  # noqa: N802 - Qt naming
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().leaveEvent(event)

    def focusInEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().focusInEvent(event)

    def focusOutEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().focusOutEvent(event)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        enabled = self.isEnabled()
        hover = enabled and self.underMouse()
        down = enabled and self.isDown()
        lift = 2 if down else (-1 if hover else 0)
        body = QRect(1, 2, self.width() - 3, self.height() - 6).translated(0, lift)
        face = QPainterPath()
        face.addRoundedRect(QRectF(body), self.RADIUS, self.RADIUS)
        painter.setPen(Qt.PenStyle.NoPen)

        if not enabled:
            painter.setBrush(_color("rgba(255,255,255,0.10)"))
            painter.drawPath(face)
            painter.setFont(_mono_font(13, 500))
            painter.setPen(_color("rgba(255,255,255,0.35)"))
            painter.drawText(body, Qt.AlignmentFlag.AlignCenter, self.text())
            painter.end()
            return

        # drop shadow
        painter.setBrush(QColor(0, 0, 0, 90 if not down else 50))
        painter.drawRoundedRect(body.translated(0, 2 if not down else 1),
                                self.RADIUS, self.RADIUS)

        # face
        painter.setBrush(QColor(self._colors["face"]))
        painter.drawPath(face)

        # inset base band (and a top shade while pressed)
        painter.save()
        painter.setClipPath(face)
        painter.fillRect(QRect(body.x(), body.bottom() - 3, body.width(), 3),
                         QColor(self._colors["band"]))
        if down:
            painter.fillRect(QRect(body.x(), body.y(), body.width(), 2),
                             QColor(self._colors["press"]))
        painter.restore()

        # focus ring
        if self.hasFocus():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(self._colors["focus"]), 1.5))
            painter.drawPath(face)

        painter.setFont(_mono_font(13, 500))
        painter.setPen(QColor(self._colors["text"]))
        painter.drawText(body, Qt.AlignmentFlag.AlignCenter, self.text())
        painter.end()


# --------------------------------------------------------------------------
# File queue
# --------------------------------------------------------------------------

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


class _Scrim(QLabel):
    """Darkened, softly blurred snapshot shown behind a modal popup."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.hide()


def _paint_scrim(scrim: _Scrim, window: QWidget) -> None:
    source = window.grab().toImage()
    if source.isNull():
        return
    small = source.scaled(
        max(1, source.width() // 10), max(1, source.height() // 10),
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.SmoothTransformation)
    blurred = small.scaled(
        source.width(), source.height(),
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.SmoothTransformation)
    painter = QPainter(blurred)
    painter.fillRect(blurred.rect(), QColor(0, 0, 0, 80))
    painter.end()
    scrim.setPixmap(QPixmap.fromImage(blurred))
    scrim.resize(window.size())
    scrim.show()
    scrim.raise_()


class _RowMenuItem(QWidget):
    """One clickable line of the row overflow menu."""

    triggered = Signal()

    def __init__(self, text: str, color: str, parent=None):
        super().__init__(parent)
        self._text = text
        self._color = color
        self._hover = False
        self._enabled = True
        self.setFixedHeight(28)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        self.setCursor(Qt.CursorShape.PointingHandCursor if enabled
                       else Qt.CursorShape.ArrowCursor)
        self.update()

    def enterEvent(self, event) -> None:  # noqa: N802 - Qt naming
        self._hover = self._enabled
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self._enabled:
            self.triggered.emit()
        super().mouseReleaseEvent(event)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._hover:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.current_palette()["hover"]))
            painter.drawRoundedRect(self.rect(), 4, 4)
        painter.setFont(_font(13))
        color = QColor(self._color)
        if not self._enabled:
            color.setAlphaF(0.35)
        painter.setPen(color)
        painter.drawText(
            self.rect().adjusted(10, 0, -10, 0),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self._text)
        painter.end()


class _RowMenu(QWidget):
    """Row overflow popup: Remove (red), Rename, Open in folder, Open download folder, Select."""

    removeRequested = Signal()
    renameRequested = Signal()
    infoRequested = Signal()
    openFolderRequested = Signal()
    openPdfRequested = Signal()
    openDownloadRequested = Signal()
    selectRequested = Signal()

    WIDTH = 180

    def __init__(self, parent=None, download_enabled: bool = False,
                 selected: bool = False):
        super().__init__(
            parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.NoDropShadowWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setFixedWidth(self.WIDTH)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(0)
        p = theme.current_palette()
        for text, color, signal, enabled in (
            ("Remove", p["red"], self.removeRequested, True),
            ("Rename", p["primary"], self.renameRequested, True),
            ("Info", p["primary"], self.infoRequested, True),
            ("Open in folder", p["primary"], self.openFolderRequested, True),
            ("Open PDF", p["primary"], self.openPdfRequested, True),
            ("Open download folder", p["primary"],
             self.openDownloadRequested, download_enabled),
            ("Deselect" if selected else "Select", p["primary"],
             self.selectRequested, True),
        ):
            item = _RowMenuItem(text, color)
            item.set_enabled(enabled)
            item.triggered.connect(signal)
            item.triggered.connect(self.close)
            layout.addWidget(item)

    def paintEvent(self, event) -> None:  # noqa: N802
        p = theme.current_palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(p["border"]), 1))
        painter.setBrush(QColor(p["elevated"]))
        painter.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), 8, 8)
        painter.end()

    def popup(self, pos: QPoint) -> None:
        self.adjustSize()
        self.move(pos)
        self.show()


class _InfoPopup(QWidget):
    """File information as a two-column table; the name renames inline."""

    renameTo = Signal(str)

    WIDTH = 440

    def __init__(self, item: dict, parent=None):
        super().__init__(
            parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.NoDropShadowWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setFixedWidth(self.WIDTH)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 8, 8, 12)

        head = QHBoxLayout()
        head.setContentsMargins(4, 2, 2, 0)
        title = QLabel("Info")
        title.setObjectName("popupTitle")
        head.addWidget(title)
        head.addStretch(1)
        close = QPushButton()
        close.setObjectName("popupClose")
        close.setIcon(QIcon(str(theme.asset_path("assets", "icons", "close.svg"))))
        close.setIconSize(QSize(13, 13))
        close.setFixedSize(24, 24)
        close.setCursor(Qt.CursorShape.PointingHandCursor)
        close.clicked.connect(self.close)
        head.addWidget(close)
        outer.addLayout(head)

        self._grid = QGridLayout()
        self._grid.setContentsMargins(4, 6, 6, 2)
        self._grid.setHorizontalSpacing(10)
        self._grid.setVerticalSpacing(9)
        self._grid.setColumnStretch(1, 1)
        outer.addLayout(self._grid)

        rows = [
            ("Name", str(item.get("name", ""))),
            ("Pages", str(item.get("pages", "-"))),
            ("Size", str(item.get("size", "-"))),
            ("Watermarks", str(item.get("watermarks", "-"))),
            ("Status", str(item.get("status", "Queued"))),
        ]
        if item.get("message"):
            rows.append(("Message", str(item["message"])))
        self._renaming = False
        for row, (key, value) in enumerate(rows):
            label = QLabel(key)
            label.setObjectName("infoKey")
            self._grid.addWidget(label, row, 0, Qt.AlignmentFlag.AlignTop)
            text = QLabel(value)
            text.setObjectName("infoValue")
            text.setWordWrap(True)
            if key == "Name":
                self._name_row = row
                self._value = text
                self._dots = QPushButton()
                self._dots.setObjectName("infoDots")
                self._dots.setIcon(self._dots_icon())
                self._dots.setIconSize(QSize(12, 12))
                self._dots.setFixedSize(20, 20)
                self._dots.setCursor(Qt.CursorShape.PointingHandCursor)
                self._dots.clicked.connect(self._show_rename_menu)
                self._grid.addWidget(
                    self._dots, row, 2, Qt.AlignmentFlag.AlignTop)
                self._grid.addWidget(text, row, 1)
            else:
                self._grid.addWidget(text, row, 1, 1, 2)

    @staticmethod
    def _dots_icon() -> QIcon:
        pix = QPixmap(12, 12)
        pix.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pix)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme.current_palette()["secondary"]))
        for dy in (2, 6, 10):
            painter.drawEllipse(QPoint(6, dy), 1.2, 1.2)
        painter.end()
        return QIcon(pix)

    def _show_rename_menu(self) -> None:
        menu = QMenu(self)
        action = menu.addAction("Rename")
        chosen = menu.exec(
            self._dots.mapToGlobal(QPoint(0, self._dots.height() + 2)))
        if chosen is action:
            self._start_rename()

    def _start_rename(self) -> None:
        if self._renaming:
            return
        self._renaming = True
        self._editor = QLineEdit(self._value.text())
        self._editor.setObjectName("infoEditor")
        self._grid.addWidget(self._editor, self._name_row, 1)
        self._value.hide()
        self._dots.hide()
        self._editor.setFocus()
        self._editor.selectAll()
        self._editor.returnPressed.connect(self._finish_rename)
        self._editor.editingFinished.connect(self._finish_rename)

    def _finish_rename(self) -> None:
        if not self._renaming:
            return
        self._renaming = False
        name = self._editor.text().strip()
        if name:
            self.renameTo.emit(name)
        self.close()

    def paintEvent(self, event) -> None:  # noqa: N802
        p = theme.current_palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(p["border"]), 1))
        painter.setBrush(QColor(p["elevated"]))
        painter.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), 10, 10)
        painter.end()

    def popup(self, pos: QPoint) -> None:
        self.adjustSize()
        self.move(pos)
        self.show()


class FileList(QWidget):
    """Table of queued PDFs: File / Pages / Status columns over striped rows.

    Follows the Geist table pattern: a hairline header, alternating striped
    rows with a hover state, and interactive selection. No footer.
    """

    selectionChanged = Signal()
    removeRequested = Signal(list)
    renameRequested = Signal(int)
    renameToRequested = Signal(int, str)
    infoRequested = Signal(int)
    openFolderRequested = Signal(int)
    openPdfRequested = Signal(int)
    openDownloadRequested = Signal(int)
    deleteSelectedRequested = Signal()
    HEADER_H = 36
    ROW_H = 40
    FILE_RATIO = 0.43
    PAGES_RATIO = 0.19
    ACTION_W = 52
    SNO_W = 36
    MIN_ROWS = 4

    def __init__(self, parent=None):
        super().__init__(parent)
        self._items: list[dict] = []
        self._selected: set[int] = set()
        self._anchor = 0
        self._hover = -1
        self._hover_delete = False
        self._selection_mode = False
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setMouseTracking(True)
        self._tip_timer = QTimer(self)
        self._tip_timer.setSingleShot(True)
        self._tip_timer.setInterval(2500)
        self._tip_timer.timeout.connect(self._show_tip)
        self._pending_tip = ""
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self.setMinimumHeight(self.HEADER_H + self.MIN_ROWS * self.ROW_H)

    # ------------------------------------------------------------ api
    def count(self) -> int:
        return len(self._items)

    def __len__(self) -> int:
        return len(self._items)

    def add(self, name: str, pages: str = "-", size: str = "-") -> int:
        self._items.append({
            "name": name, "pages": pages, "size": size,
            "watermarks": "-", "status": "Queued",
        })
        self.updateGeometry()
        self.update()
        return len(self._items) - 1

    def details(self, index: int) -> dict:
        if 0 <= index < len(self._items):
            return dict(self._items[index])
        return {}

    def set_details(self, index: int, **fields) -> None:
        if 0 <= index < len(self._items):
            self._items[index].update(fields)
            self.update()

    def set_all(self, **fields) -> None:
        for item in self._items:
            item.update(fields)
        self.update()

    def remove_rows(self, indices: list[int]) -> None:
        for index in sorted(set(indices), reverse=True):
            if 0 <= index < len(self._items):
                self._items.pop(index)
        self._selected = {i for i in self._selected if i < len(self._items)}
        self._anchor = min(self._anchor, max(0, len(self._items) - 1))
        if not self._items:
            self._selection_mode = False
        self.updateGeometry()
        self.update()
        self.selectionChanged.emit()

    def clear(self) -> None:
        self._items.clear()
        self._selected.clear()
        self._anchor = 0
        self._selection_mode = False
        self.updateGeometry()
        self.update()
        self.selectionChanged.emit()

    def selected_indices(self) -> list[int]:
        return sorted(self._selected)

    def current_index(self) -> int:
        return max(self._selected) if self._selected else -1

    def select(self, index: int) -> None:
        if not 0 <= index < len(self._items):
            return
        self._selected = {index}
        self._anchor = index
        self.update()
        self.selectionChanged.emit()

    def select_many(self, indices: list[int]) -> None:
        valid = {i for i in indices if 0 <= i < len(self._items)}
        if not valid:
            return
        self._selected = valid
        self._anchor = max(valid)
        self.update()
        self.selectionChanged.emit()

    # ------------------------------------------------------------ geometry
    def sizeHint(self) -> QSize:  # noqa: N802 - Qt naming
        rows = max(self.MIN_ROWS, len(self._items))
        return QSize(260, self.HEADER_H + rows * self.ROW_H)

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(200, self.HEADER_H + self.MIN_ROWS * self.ROW_H)

    # ------------------------------------------------------------ painting
    def _columns(self) -> tuple[int, int]:
        """x of the Pages and Status columns (percentage widths)."""
        width = self.width()
        body = max(width - self.SNO_W, 1)
        pages_x = self.SNO_W + int(body * self.FILE_RATIO)
        status_x = self.SNO_W + int(body * (self.FILE_RATIO + self.PAGES_RATIO))
        return pages_x, status_x

    def _row_at(self, y: int) -> int:
        rel = y - self.HEADER_H
        if rel < 0:
            return -1
        row = rel // self.ROW_H
        return int(row) if row < len(self._items) else -1

    # ------------------------------------------------------- action column
    def _header_check_rect(self) -> QRect:
        return QRect(self.width() - self.ACTION_W + 2,
                     (self.HEADER_H - 24) // 2, 24, 24)

    def _header_delete_rect(self) -> QRect:
        return QRect(self.width() - self.ACTION_W + 26,
                     (self.HEADER_H - 24) // 2, 24, 24)

    def _dots_rect(self, top: int) -> QRect:
        return QRect(self.width() - self.ACTION_W + 14,
                     top + (self.ROW_H - 24) // 2, 24, 24)

    def _all_selected(self) -> bool:
        return bool(self._items) and len(self._selected) == len(self._items)

    @staticmethod
    def _draw_checkbox(painter: QPainter, hit: QRect, checked: bool) -> None:
        p = theme.current_palette()
        box = QRect(hit.x() + 5, hit.y() + 5, 14, 14)
        painter.setPen(QPen(QColor(p["key"] if checked else p["tertiary"]), 1))
        painter.setBrush(QColor(p["key"]) if checked else Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(box, 3, 3)
        if not checked:
            return
        pen = QPen(QColor("#FFFFFF"), 1.6)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        tick = QPainterPath()
        tick.moveTo(box.x() + 3.5, box.y() + 7.2)
        tick.lineTo(box.x() + 6.0, box.y() + 9.7)
        tick.lineTo(box.x() + 10.5, box.y() + 4.6)
        painter.drawPath(tick)

    def _paint_header_actions(self, painter: QPainter) -> None:
        if not self._selection_mode:
            return
        self._draw_checkbox(painter, self._header_check_rect(),
                            self._all_selected())
        p = theme.current_palette()
        color = p["red"] if self._hover_delete else p["secondary"]
        pix = _tinted(
            QIcon(str(theme.asset_path("assets", "icons", "trash.svg"))
                  ).pixmap(14, 14), color)
        hit = self._header_delete_rect()
        painter.drawPixmap(hit.center().x() - pix.width() // 2,
                           hit.center().y() - pix.height() // 2 + 3, pix)

    def _paint_row_actions(self, painter: QPainter, index: int, top: int) -> None:
        p = theme.current_palette()
        dots = self._dots_rect(top)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(p["primary"] if index == self._hover
                                else p["secondary"]))
        cy = dots.center().y()
        for dx in (-5, 0, 5):
            painter.drawEllipse(QPoint(dots.center().x() + dx, cy), 1.4, 1.4)

    def _toggle_select_all(self) -> None:
        if not self._items:
            return
        if self._all_selected():
            self._selected.clear()
            self._selection_mode = False
        else:
            self._selected = set(range(len(self._items)))
            self._anchor = len(self._items) - 1
        self.update()
        self.selectionChanged.emit()

    def _select_more(self, row: int) -> None:
        if not 0 <= row < len(self._items):
            return
        if not self._selection_mode:
            self._selection_mode = True
            self._selected = {row}
        elif row in self._selected:
            self._selected.discard(row)
        else:
            self._selected.add(row)
        self._anchor = row
        if not self._selected:
            self._selection_mode = False
        self.update()
        self.selectionChanged.emit()

    def _show_row_menu(self, row: int, pos: QPoint) -> None:
        item = self._items[row] if 0 <= row < len(self._items) else {}
        output = str(item.get("output") or "")
        download_ready = bool(output) and Path(output).exists()
        menu = _RowMenu(self, download_enabled=download_ready,
                        selected=self._selection_mode and row in self._selected)
        menu.removeRequested.connect(lambda: self.removeRequested.emit([row]))
        menu.renameRequested.connect(lambda: self.renameRequested.emit(row))
        menu.infoRequested.connect(lambda: self.infoRequested.emit(row))
        menu.openFolderRequested.connect(
            lambda: self.openFolderRequested.emit(row))
        menu.openPdfRequested.connect(
            lambda: self.openPdfRequested.emit(row))
        menu.openDownloadRequested.connect(
            lambda: self.openDownloadRequested.emit(row))
        menu.selectRequested.connect(lambda: self._select_more(row))
        x = max(0, min(pos.x(), self.width() - _RowMenu.WIDTH))
        menu.popup(self.mapToGlobal(QPoint(x, pos.y() + 4)))

    @staticmethod
    def _status_colors(status: str) -> tuple[QColor, QColor]:
        p = theme.current_palette()
        low = status.lower()
        if low.startswith("done"):
            fg = QColor(p["green"])
        elif "fail" in low or "error" in low:
            fg = QColor(p["red"])
        elif "skip" in low or "password" in low:
            fg = QColor(p["amber"])
        elif "analys" in low or "process" in low or "clean" in low:
            fg = QColor(p["blue"])
        else:
            fg = QColor(p["secondary"])
        bg = QColor(fg)
        bg.setAlphaF(0.14)
        return bg, fg

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt naming
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        width = self.width()
        pages_x, status_x = self._columns()
        status_w = max(width - self.ACTION_W - status_x, 0)
        pages_w = max(status_x - pages_x, 0)

        # column header
        p = theme.current_palette()
        dark = theme.is_dark()
        painter.setFont(_font(12, 500))
        painter.setPen(QColor(p["secondary"]))
        align = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
        painter.drawText(QRect(0, 0, self.SNO_W - 6, self.HEADER_H), align, "S.No")
        painter.drawText(QRect(self.SNO_W + 18, 0,
                               max(pages_x - 12 - self.SNO_W - 18, 10),
                               self.HEADER_H), align, "File")
        painter.drawText(QRect(pages_x + 8, 0, pages_w - 16, self.HEADER_H),
                         align, "Pages")
        painter.drawText(QRect(status_x + 8, 0, status_w - 16, self.HEADER_H),
                         align, "Status")
        self._paint_header_actions(painter)
        painter.setPen(QPen(QColor(p["separator"]), 1))
        painter.drawLine(0, self.HEADER_H - 1, width, self.HEADER_H - 1)

        # striped, interactive rows
        for index, item in enumerate(self._items):
            top = self.HEADER_H + index * self.ROW_H
            row = QRect(0, top, width, self.ROW_H)
            if index in self._selected:
                painter.fillRect(row, _color("rgba(235,91,0,0.12)"))
            elif index == self._hover:
                painter.fillRect(
                    row, QColor(255, 255, 255, 22) if dark else QColor(0, 0, 0, 10))
            elif index % 2 == 1:
                painter.fillRect(
                    row, QColor(255, 255, 255, 8) if dark else QColor(0, 0, 0, 5))

            painter.setFont(_mono_font(11))
            painter.setPen(QColor(p["tertiary"]))
            painter.drawText(
                QRect(6, top, self.SNO_W - 10, self.ROW_H),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                str(index + 1))

            gutter = self.SNO_W + 18
            if self._selection_mode and index in self._selected:
                pen = QPen(QColor(p["primary"]), 1.6)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                cy = top + self.ROW_H // 2
                tick = QPainterPath()
                tick.moveTo(self.SNO_W + 4, cy + 1)
                tick.lineTo(self.SNO_W + 7.5, cy + 4.5)
                tick.lineTo(self.SNO_W + 13, cy - 4)
                painter.drawPath(tick)

            name_rect = QRect(gutter, top,
                              max(pages_x - 12 - gutter, 10), self.ROW_H)
            painter.setFont(_font(13, 500))
            painter.setPen(QColor(p["primary"]))
            painter.drawText(
                name_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                _elide(QFontMetrics(painter.font()), item["name"], name_rect.width()))

            pages_rect = QRect(pages_x + 8, top, pages_w - 16, self.ROW_H)
            painter.setFont(_mono_font(12))
            painter.setPen(QColor(p["tertiary"]))
            painter.drawText(
                pages_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                str(item.get("pages", "-")))

            pill_text = item.get("status", "Queued")
            pill_bg, pill_fg = self._status_colors(pill_text)
            pill_font = _font(11, 500)
            metrics = QFontMetrics(pill_font)
            pill_w = min(metrics.horizontalAdvance(pill_text) + 16,
                         max(status_w - 16, 10))
            pill_h = 20
            pill_rect = QRect(status_x + 8, top + (self.ROW_H - pill_h) // 2,
                              pill_w, pill_h)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(pill_bg)
            painter.drawRoundedRect(pill_rect, pill_h / 2, pill_h / 2)
            painter.setFont(pill_font)
            painter.setPen(pill_fg)
            painter.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter,
                             _elide(metrics, pill_text, pill_w - 8))
            self._paint_row_actions(painter, index, top)
        painter.end()

    def _tooltip_at(self, y: int) -> str:
        row = self._row_at(y)
        if row < 0:
            return ""
        item = self._items[row]
        p = theme.current_palette()
        name = html.escape(str(item["name"]))
        meta = html.escape(f"{item['pages']} pages · {item['size']}")
        status = str(item.get("status", "Queued"))
        status_color = self._status_colors(status)[1].name()
        lines = [
            f'<div style="font-size:13px; font-weight:600;">{name}</div>',
            f'<div style="color:{p["secondary"]};">{meta}</div>',
        ]
        findings = [part.strip()
                    for part in str(item.get("watermarks", "")).split(",")
                    if part.strip() and part.strip() != "-"]
        if findings:
            lines.append(
                f'<div style="color:{p["secondary"]};">'
                + "<br>".join(html.escape(f) for f in findings) + "</div>")
        if item.get("message"):
            lines.append(
                f'<div style="color:{p["tertiary"]};">'
                f'{html.escape(str(item["message"]))}</div>')
        lines.append(
            f'<div style="color:{status_color};">{html.escape(status)}</div>')
        return "".join(lines)

    # ------------------------------------------------------------ input
    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        pos = event.position().toPoint()
        text = self._tooltip_at(pos.y())
        if text != self._pending_tip:
            self._pending_tip = text
            self._tip_timer.stop()
            QToolTip.hideText()
            if text:
                self._tip_timer.start()  # only after 2.5 s of hovering
        row = self._row_at(pos.y())
        if row != self._hover:
            self._hover = row
            self.update()
        hover_delete = (self._selection_mode
                        and self._header_delete_rect().contains(pos))
        if hover_delete != self._hover_delete:
            self._hover_delete = hover_delete
            self.update()

    def _show_tip(self) -> None:
        if self._pending_tip:
            QToolTip.showText(QCursor.pos(), self._pending_tip, self)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._tip_timer.stop()
        self._pending_tip = ""
        QToolTip.hideText()
        if self._hover != -1:
            self._hover = -1
            self.update()
        if self._hover_delete:
            self._hover_delete = False
            self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton:
            return
        pos = event.position().toPoint()
        if self._selection_mode and self._header_check_rect().contains(pos):
            self._toggle_select_all()
            return
        if self._selection_mode and self._header_delete_rect().contains(pos):
            self.deleteSelectedRequested.emit()
            return
        row = self._row_at(pos.y())
        if row < 0:
            return
        top = self.HEADER_H + row * self.ROW_H
        if self._dots_rect(top).contains(pos):
            self._show_row_menu(row, pos)
            return
        modifiers = event.modifiers()
        ctrl = bool(modifiers & Qt.KeyboardModifier.ControlModifier)
        shift = bool(modifiers & Qt.KeyboardModifier.ShiftModifier)
        if self._selection_mode:
            # selection mode: clicks accumulate instead of replacing
            if shift:
                start, end = sorted((self._anchor, row))
                self._selected |= set(range(start, end + 1))
                self._anchor = row
                self.update()
                self.selectionChanged.emit()
            else:
                self._select_more(row)
            return
        if shift:
            start, end = sorted((self._anchor, row))
            self._selected = set(range(start, end + 1))
        elif ctrl:
            if row in self._selected:
                self._selected.discard(row)
            else:
                self._selected.add(row)
            self._anchor = row
        else:
            self._selected = {row}
            self._anchor = row
        self.update()
        self.selectionChanged.emit()


    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape and self._selection_mode:
            self._selected.clear()
            self._selection_mode = False
            self.update()
            self.selectionChanged.emit()
            return
        super().keyPressEvent(event)


def _elide(metrics, text: str, width: int) -> str:
    if metrics.horizontalAdvance(text) <= width:
        return text
    while text and metrics.horizontalAdvance(text + "…") > width:
        text = text[:-1]
    return text + "…"


# --------------------------------------------------------------------------
# Before / after comparison
# --------------------------------------------------------------------------

class CompareSlider(QWidget):
    """Continuous before/after page scroll with zoom.

    Every page is stacked vertically like a scrolling viewer.  The wheel
    scrolls, Ctrl+wheel (or a trackpad pinch) zooms, and the divider can be
    dragged to reveal the cleaned document on the right of it.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._before: list[QPixmap] = []
        self._after: list[QPixmap] = []
        self._pos = 0.5
        self._dragging = False
        self._bar_dragging = False
        self._bar_grab = 0
        self._placeholder = "No preview"
        self._mode = "compare"
        self._zoom = 0.5
        self._scroll = 0.0
        self._pan_x = 0.0
        self._panning = False
        self._pan_origin = QPointF()
        self._pad = 16
        self._gap = 30
        self._bar_w = 8
        self.setMinimumSize(280, 220)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.SplitHCursor)

        self._zoom_badge = QLabel("100%", self)
        self._zoom_badge.setObjectName("zoomBadge")
        self._zoom_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._zoom_badge.setFixedHeight(24)
        self._zoom_badge.setFixedWidth(54)

    # ------------------------------------------------------------ public
    def set_pages(self, before: Optional[list], after: Optional[list]) -> None:
        self._before = [p for p in (before or []) if p is not None and not p.isNull()]
        self._after = [p for p in (after or []) if p is not None and not p.isNull()]
        self._scroll = 0.0
        self._pan_x = 0.0
        self._update_overlays()
        self.update()

    def set_placeholder(self, text: str) -> None:
        self._placeholder = text
        self._before = []
        self._after = []
        self._scroll = 0.0
        self._update_overlays()
        self.update()

    def set_mode(self, mode: str) -> None:
        if mode in ("compare", "before", "after"):
            self._mode = mode
            self._update_cursor()
            self.update()

    def _update_cursor(self) -> None:
        self.setCursor(Qt.CursorShape.SplitHCursor
                       if self._mode == "compare"
                       else Qt.CursorShape.OpenHandCursor)

    def mode(self) -> str:
        return self._mode

    def set_zoom(self, factor: float) -> None:
        self._zoom = min(4.0, max(0.4, factor))
        self._scroll = min(self._scroll, self._max_scroll())
        self._update_overlays()
        self.update()

    def zoom(self) -> float:
        return self._zoom

    # ------------------------------------------------------------ layout
    def _view_width(self) -> int:
        return max(self.width() - 2 * self._pad - self._bar_w - 8, 40)

    def _page_rects(self) -> list:
        """Scaled rect of every page, in content coordinates."""
        rects = []
        if not self._before:
            return rects
        avail = self._view_width()
        total_w = self.width() - self._bar_w - 4
        y = 0
        for index, pix in enumerate(self._before):
            if pix.isNull():
                continue
            scale = avail / max(pix.width(), 1) * self._zoom
            width = max(1, int(pix.width() * scale))
            height = max(1, int(pix.height() * scale))
            base = (total_w - width) // 2
            if width > total_w:
                x = max(total_w - width, min(0, base + self._pan_x))
            else:
                x = base
            rects.append((QRect(x, y, width, height), index))
            y += height + self._gap
        return rects

    def _content_height(self) -> int:
        rects = self._page_rects()
        if not rects:
            return 0
        last = rects[-1][0]
        return last.y() + last.height()

    def _max_scroll(self) -> float:
        return float(max(0, self._content_height() + 2 * self._pad - self.height()))

    def _split_bounds(self) -> tuple[int, int]:
        """Horizontal range of the page - the divider never leaves it."""
        rects = self._page_rects()
        if rects:
            page = rects[0][0]
            return (max(self._pad, page.left()),
                    min(self.width() - self._pad, page.right() + 1))
        return self._pad, self.width() - self._pad

    def _split(self) -> int:
        left, right = self._split_bounds()
        return int(left + (right - left) * self._pos)

    # ------------------------------------------------------------ overlays
    def _update_overlays(self) -> None:
        has_pages = bool(self._before)
        self._zoom_badge.setVisible(has_pages and abs(self._zoom - 1.0) > 0.01)
        self._zoom_badge.setText(f"{round(self._zoom * 100)}%")

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt naming
        super().resizeEvent(event)
        self._scroll = min(self._scroll, self._max_scroll())
        margin = 12
        self._zoom_badge.move(margin,
                              self.height() - self._zoom_badge.height() - margin)

    # ------------------------------------------------------------ painting
    def paintEvent(self, event) -> None:  # noqa: N802 - Qt naming
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        # the viewer surface fills the whole section, edge to edge
        painter.fillRect(self.rect(), QColor(theme.current_palette()["panel"]))
        if not self._before:
            painter.setPen(_color("#71717A"))
            painter.setFont(_font(13))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self._placeholder)
            painter.end()
            return

        rects = self._page_rects()
        viewport = QRect(self._pad, self._pad,
                         self.width() - 2 * self._pad,
                         self.height() - 2 * self._pad)
        show_before = self._mode in ("compare", "before") or not self._after
        show_after = self._mode in ("compare", "after") and bool(self._after)
        split = self._split()

        painter.save()
        painter.setClipRect(viewport)
        painter.translate(0, self._pad - int(self._scroll))
        top = int(self._scroll) - self._pad
        bottom = top + self.height()
        for rect, index in rects:
            if rect.bottom() < top or rect.top() > bottom:
                continue
            y0 = max(rect.y(), top)
            y1 = min(rect.bottom(), bottom)
            if y1 <= y0:
                continue
            # Draw one pixel past the page edges and clip back to the page.
            # The smooth-scaled edge pixels then never blend with the dark
            # background, which used to leave a black hairline around the
            # before side of the split.
            draw_rect = rect.adjusted(-1, -1, 1, 1)
            if show_before:
                painter.save()
                clip = QRect(viewport.x(), y0, viewport.width(), y1 - y0)
                if show_after:
                    clip.setRight(split)
                self._clip_to_page(painter, rect, clip)
                painter.drawPixmap(draw_rect, self._before[index])
                painter.restore()
            if not show_after or index >= len(self._after):
                continue
            if show_before:
                if split >= rect.right():
                    continue
                clip = QRect(split, y0, rect.right() - split + 1, y1 - y0)
            else:
                clip = QRect(rect.x(), y0, rect.width(), y1 - y0)
            painter.save()
            self._clip_to_page(painter, rect, clip)
            painter.drawPixmap(draw_rect, self._after[index])
            painter.restore()

        # Before/After labels sit inside each page, like on the website
        painter.setFont(_font(10, 600))
        metrics = painter.fontMetrics()
        for rect, index in rects:
            if rect.y() + rect.height() < top or rect.y() > bottom:
                continue
            # a subtle edge stroke instead of a drop shadow
            edge = (QColor(255, 255, 255, 30) if theme.is_dark()
                    else QColor(0, 0, 0, 45))
            painter.setPen(QPen(edge, 1))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(
                QRectF(rect).adjusted(0.5, 0.5, -0.5, -0.5), 4, 4)
            for text, at_left, visible in (("Before", True, show_before),
                                           ("After", False, show_after)):
                if not visible:
                    continue
                pill_w = metrics.horizontalAdvance(text) + 14
                pill_h = metrics.height() + 6
                x = rect.x() + 8 if at_left else rect.right() - pill_w - 7
                pill = QRect(x, rect.y() + 8, pill_w, pill_h)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(255, 255, 255, 210))
                painter.drawRoundedRect(pill, pill_h / 2, pill_h / 2)
                painter.setPen(QColor("#1d1d1f"))
                painter.drawText(pill, Qt.AlignmentFlag.AlignCenter, text)

        # page captions live below each page, never on the document itself
        painter.setFont(_font(11, 500))
        painter.setPen(QColor(theme.current_palette()["tertiary"]))
        total = len(self._before)
        for rect, index in rects:
            if rect.y() + rect.height() + self._gap < top or rect.y() > bottom:
                continue
            caption = QRect(rect.x(), rect.y() + rect.height() + 2,
                            rect.width(), self._gap - 6)
            painter.drawText(
                caption,
                Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop,
                f"Page {index + 1} of {total}")
        painter.restore()

        if show_before and show_after:
            self._draw_divider(painter, viewport, split)
        self._draw_scrollbar(painter)
        painter.end()

    @staticmethod
    def _clip_to_page(painter: QPainter, page_rect: QRect, clip_rect: QRect) -> None:
        """Clip to ``clip_rect`` and round the page corners."""
        painter.setClipRect(clip_rect)
        path = QPainterPath()
        path.addRoundedRect(QRectF(page_rect), 4, 4)
        painter.setClipPath(path, Qt.ClipOperation.IntersectClip)

    def _draw_divider(self, painter: QPainter, viewport: QRect, split: int) -> None:
        line = QColor(theme.current_palette()["key"])
        line.setAlphaF(0.8)
        painter.setPen(QPen(line, 1))
        offset = self._pad - int(self._scroll)
        for rect, _index in self._page_rects():
            top = max(rect.top() + offset, viewport.top())
            bottom = min(rect.bottom() + offset, viewport.bottom())
            if bottom > top:
                painter.drawLine(split, top, split, bottom)

        handle = QRect(split - 16, viewport.center().y() - 24, 32, 48)
        painter.setPen(QPen(_color("rgba(255,255,255,0.20)"), 1))
        painter.setBrush(_color("rgba(17,17,17,0.95)"))
        painter.drawRoundedRect(handle, 6, 6)

        cx, cy = handle.center().x(), handle.center().y()
        chevrons = QPainterPath()
        chevrons.moveTo(cx - 6, cy - 5)
        chevrons.lineTo(cx - 10, cy)
        chevrons.lineTo(cx - 6, cy + 5)
        chevrons.moveTo(cx + 6, cy - 5)
        chevrons.lineTo(cx + 10, cy)
        chevrons.lineTo(cx + 6, cy + 5)
        pen = QPen(_color("#FAFAFA"), 1.4)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(chevrons)

    # ------------------------------------------------------------ scrollbar
    def _scrollbar_track(self) -> QRect:
        return QRect(self.width() - self._bar_w, self._pad, self._bar_w,
                     self.height() - 2 * self._pad)

    def _scrollbar_thumb(self) -> QRect:
        track = self._scrollbar_track()
        maximum = self._max_scroll()
        if maximum <= 0 or track.height() <= 0:
            return QRect()
        view = self.height() - 2 * self._pad
        total = view + maximum
        height = max(30, int(track.height() * view / total))
        y = track.y() + int((track.height() - height) * (self._scroll / maximum))
        return QRect(track.x(), y, track.width(), height)

    def _draw_scrollbar(self, painter: QPainter) -> None:
        thumb = self._scrollbar_thumb()
        if thumb.isEmpty():
            return
        base = QColor(theme.current_palette()["secondary"])
        track = QColor(base)
        track.setAlphaF(0.12)
        grip = QColor(base)
        grip.setAlphaF(0.45 if self._bar_dragging else 0.25)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(track)
        painter.drawRoundedRect(self._scrollbar_track(), 2, 2)
        painter.setBrush(grip)
        painter.drawRoundedRect(thumb.adjusted(2, 0, -2, 0), 2, 2)

    # ------------------------------------------------------------ input
    def wheelEvent(self, event) -> None:  # noqa: N802 - Qt naming
        if not self._before:
            return
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            factor = 1.1 if event.angleDelta().y() > 0 else 1 / 1.1
            self.set_zoom(self._zoom * factor)
            return
        delta = event.pixelDelta().y()
        if not delta:
            delta = event.angleDelta().y()
        self._scroll = min(max(self._scroll - delta, 0.0), self._max_scroll())
        self.update()

    def event(self, ev) -> bool:  # noqa: N802 - Qt naming
        if (ev.type() == QEvent.Type.NativeGesture
                and ev.gestureType() == Qt.NativeGestureType.ZoomNativeGesture):
            if self._before:
                self.set_zoom(self._zoom * (1.0 + ev.value()))
            return True
        return super().event(ev)

    def _set_from_x(self, x: int) -> None:
        left, right = self._split_bounds()
        if right <= left:
            return
        self._pos = min(1.0, max(0.0, (x - left) / (right - left)))
        self.update()

    def _scroll_from_bar(self, y: int) -> None:
        track = self._scrollbar_track()
        thumb = self._scrollbar_thumb()
        if thumb.isEmpty() or track.height() <= thumb.height():
            return
        offset = min(max(y - self._bar_grab - track.y(), 0),
                     track.height() - thumb.height())
        self._scroll = offset / (track.height() - thumb.height()) * self._max_scroll()
        self.update()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton:
            return
        x, y = int(event.position().x()), int(event.position().y())
        thumb = self._scrollbar_thumb()
        if not thumb.isEmpty() and x >= thumb.x() - 4:
            self._bar_dragging = True
            if thumb.contains(x, y):
                self._bar_grab = y - thumb.y()
            else:
                self._bar_grab = thumb.height() // 2
                self._scroll_from_bar(y)
            self.update()
            return
        if self._mode != "compare" or not self._after:
            self._panning = True
            self._pan_origin = event.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            return
        self._dragging = True
        self._set_from_x(x)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._panning:
            delta = event.position() - self._pan_origin
            self._pan_origin = event.position()
            self._pan_x += delta.x()
            self._scroll = min(max(self._scroll - delta.y(), 0.0),
                               self._max_scroll())
            self.update()
            return
        x, y = int(event.position().x()), int(event.position().y())
        if self._dragging:
            self._set_from_x(x)
        elif self._bar_dragging:
            self._scroll_from_bar(y)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = False
            self._bar_dragging = False
            if self._panning:
                self._panning = False
                self._update_cursor()
            self.update()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        key = event.key()
        page = self.height() - 2 * self._pad
        if key in (Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_PageUp,
                   Qt.Key.Key_PageDown, Qt.Key.Key_Home, Qt.Key.Key_End):
            if key == Qt.Key.Key_Up:
                delta = -60
            elif key == Qt.Key.Key_Down:
                delta = 60
            elif key == Qt.Key.Key_PageUp:
                delta = -page
            elif key == Qt.Key.Key_PageDown:
                delta = page
            elif key == Qt.Key.Key_Home:
                delta = -self._max_scroll()
            else:
                delta = self._max_scroll()
            self._scroll = min(max(self._scroll + delta, 0.0), self._max_scroll())
            self.update()
        elif key in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            step = -0.03 if key == Qt.Key.Key_Left else 0.03
            self._pos = min(1.0, max(0.0, self._pos + step))
            self.update()
        else:
            super().keyPressEvent(event)


# --------------------------------------------------------------------------
# Preview panel
# --------------------------------------------------------------------------

class PreviewPanel(QWidget):
    """Continuous page preview with a before/after comparison slider."""

    def __init__(self, parent=None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.compare = CompareSlider()
        outer.addWidget(self.compare, 1)
        self.clear("Select a PDF to preview it.")

    def set_mode(self, mode: str) -> None:
        self.compare.set_mode(mode)

    def clear(self, message: str = "No preview") -> None:
        self.compare.set_placeholder(message)

    def set_images(self, before: Optional[list], after: Optional[list]) -> None:
        self.compare.set_pages(before, after)


# --------------------------------------------------------------------------
# Merge UI: dashed drop zone and a reorderable row list
# --------------------------------------------------------------------------

def first_page_thumb(path, width: int = 44, height: int = 44) -> Optional[QPixmap]:
    """Render the first page of ``path`` as a small thumbnail."""
    try:
        import pymupdf
    except ImportError:
        return None
    try:
        doc = pymupdf.open(str(path))
        try:
            if doc.page_count == 0:
                return None
            pix = doc[0].get_pixmap(dpi=36)
            pm = QPixmap()
            if not pm.loadFromData(pix.tobytes("png")):
                return None
        finally:
            doc.close()
        return pm.scaled(
            width, height,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation)
    except Exception:
        return None


class MergeDropZone(QWidget):
    """Big dashed rounded drop zone for adding PDFs to the merge.

    Paints a dashed border inset by 5% of the widget on every side, so the
    whole merge pane reads as a drop target without a filled background.
    """

    pathsDropped = Signal(list)

    RADIUS = 14

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("mergeDropZone")
        self.setAcceptDrops(True)

    def dragEnterEvent(self, event) -> None:  # noqa: N802 - Qt naming
        if event.mimeData() is not None and event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event) -> None:  # noqa: N802 - Qt naming
        urls = [url for url in event.mimeData().urls() if url.isLocalFile()]
        paths = [Path(url.toLocalFile()) for url in urls]
        if paths:
            self.pathsDropped.emit(paths)
        event.acceptProposedAction()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt naming
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self.rect()
        # 5% margin to all sides
        inset_x = max(12, int(r.width() * 0.05))
        inset_y = max(12, int(r.height() * 0.05))
        frame = QRectF(r).adjusted(inset_x, inset_y, -inset_x, -inset_y)

        color = QColor(theme.current_palette()["secondary"])
        color.setAlphaF(0.45)
        pen = QPen(color, 1.2)
        pen.setStyle(Qt.PenStyle.CustomDashLine)
        pen.setDashPattern([4.0, 3.0])
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(frame.adjusted(0.5, 0.5, -0.5, -0.5),
                                self.RADIUS, self.RADIUS)
        painter.end()


class MergeRowList(QWidget):
    """List of the PDFs queued for merging; rows are draggable to reorder."""

    orderChanged = Signal(list)

    HEADER_H = 30
    ROW_H = 48
    NO_W = 28
    FILE_X = 36
    PAGES_X = 0
    THUMB_W = 48

    def __init__(self, parent=None):
        super().__init__(parent)
        self._items: dict[int, dict] = {}
        self._order: list[int] = []
        self._next_id = 1
        self._drag_id: Optional[int] = None
        self._dragging = False
        self._drag_y = 0
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMouseTracking(True)

    # ------------------------------------------------------------ api
    def add(self, path, pages: str = "-", size: str = "-") -> int:
        path = Path(path)
        item_id = self._next_id
        self._next_id += 1
        self._items[item_id] = {
            "id": item_id,
            "path": path,
            "name": path.name,
            "pages": str(pages),
            "size": str(size),
            "thumb": first_page_thumb(path),
        }
        self._order.append(item_id)
        self.update()
        return item_id

    def remove(self, item_id) -> bool:
        if item_id in self._items:
            del self._items[item_id]
            if item_id in self._order:
                self._order.remove(item_id)
            self.update()
            return True
        return False

    def order(self) -> list[int]:
        return list(self._order)

    def count(self) -> int:
        return len(self._order)

    def path_at(self, item_id) -> Optional[Path]:
        item = self._items.get(item_id)
        return item["path"] if item else None

    def clear(self) -> None:
        self._items.clear()
        self._order.clear()
        self.update()

    def paths(self) -> list[Path]:
        return [self._items[i]["path"] for i in self._order if i in self._items]

    # ------------------------------------------------------------ geometry
    def _row_at(self, y: int) -> Optional[int]:
        rel = y - self.HEADER_H
        if rel < 0:
            return None
        idx = rel // self.ROW_H
        if idx >= len(self._order):
            return None
        return self._order[idx]

    def _target_index(self, y: int) -> int:
        target = 0
        for idx in range(len(self._order)):
            top = self.HEADER_H + idx * self.ROW_H
            if top + self.ROW_H // 2 < y:
                target += 1
        return target

    # ------------------------------------------------------------ drag
    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt naming
        if event.button() != Qt.MouseButton.LeftButton:
            return
        pos = event.position().toPoint()
        row = self._row_at(pos.y())
        if row is None:
            return
        self._drag_id = row
        self._drag_y = pos.y()
        self._dragging = False
        self.update()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt naming
        pos = event.position().toPoint()
        if self._drag_id is None:
            return
        if not self._dragging and abs(pos.y() - self._drag_y) > 6:
            self._dragging = True
        if self._dragging:
            target = self._target_index(pos.y())
            self._reorder_to(self._drag_id, target)
            self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt naming
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_id = None
            self._dragging = False
            self.update()

    def _reorder_to(self, drag_id: int, target: int) -> None:
        order = self._order
        if drag_id in order:
            order.remove(drag_id)
            order.insert(max(0, min(target, len(order))), drag_id)
            self.orderChanged.emit(list(order))

    # ------------------------------------------------------------ painting
    def _columns(self) -> tuple[int, int, int]:
        width = max(self.width(), 200)
        no_w = self.NO_W
        file_x = self.FILE_X
        pages_x = max(width - self.THUMB_W - 56, file_x + 10)
        return no_w, file_x, pages_x

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt naming
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        width = max(self.width(), 200)
        no_w, file_x, pages_x = self._columns()
        pages_w = max(pages_x - file_x - 16, 20)
        thumb_x = max(width - self.THUMB_W, pages_x + 16)

        # column header
        p = theme.current_palette()
        painter.setFont(_font(12, 500))
        painter.setPen(QColor(p["secondary"]))
        painter.drawText(QRect(0, 0, no_w, self.HEADER_H),
                         Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                         "S.No")
        painter.drawText(QRect(file_x, 0, pages_x - file_x, self.HEADER_H),
                         Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                         "File")
        painter.drawText(QRect(pages_x + 8, 0, max(width - thumb_x - 8, 10), self.HEADER_H),
                         Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                         "Pages")

        for index, item_id in enumerate(self._order):
            top = self.HEADER_H + index * self.ROW_H
            row = QRect(0, top, max(width, 1), self.ROW_H)
            if index % 2 == 1:
                painter.fillRect(row, QColor(255, 255, 255, 8) if theme.is_dark()
                                 else QColor(0, 0, 0, 5))
            item = self._items.get(item_id, {})
            painter.setFont(_font(13, 500))
            painter.setPen(QColor(p["primary"]))
            number = str(index + 1)
            painter.drawText(
                QRect(6, top, no_w - 6, self.ROW_H),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                number)
            name_rect = QRect(file_x, top, max(pages_x - file_x, 10), self.ROW_H)
            painter.drawText(
                name_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                _elide(QFontMetrics(painter.font()), str(item.get("name", "")),
                       max(name_rect.width() - 8, 1)))
            pages_text = str(item.get("pages", "-"))
            painter.setFont(_mono_font(12))
            painter.setPen(QColor(p["tertiary"]))
            painter.drawText(
                QRect(pages_x + 8, top, max(width - thumb_x - 16, 10), self.ROW_H),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                pages_text)
            thumb = item.get("thumb")
            if thumb is not None and not thumb.isNull():
                pm = thumb
                pm = pm.scaled(self.THUMB_W, self.THUMB_W,
                               Qt.AspectRatioMode.KeepAspectRatio,
                               Qt.TransformationMode.SmoothTransformation)
                x = thumb_x + (self.THUMB_W - pm.width()) // 2
                y = top + (self.ROW_H - pm.height()) // 2
                painter.drawPixmap(QRect(x, y, pm.width(), pm.height()), pm)


class MergeOutputRow(QWidget):
    """Output name field plus a folder button for the merged PDF.

    Layout: "Output name" label with the folder icon in line on the right
    (bare icon, no background or border, accent glow on hover), and the
    rounded name field below the label.
    """

    nameChanged = Signal(str)
    folderRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("mergeOutputRow")
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(6)

        # label row: "Output name" on the left, folder icon in line on the right
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(8)
        label = QLabel("Output name")
        label.setObjectName("mergeOutputLabel")
        head.addWidget(label)
        head.addStretch(1)
        self.folder_btn = _GlowIconLabel(
            str(theme.asset_path("assets", "icons", "folder.svg")))
        self.folder_btn.setToolTip("Choose output folder")
        self.folder_btn.folderClicked.connect(self.folderRequested.emit)
        head.addWidget(self.folder_btn)
        col.addLayout(head)

        # the name field below the label
        self.name_edit = QLineEdit()
        self.name_edit.setObjectName("mergeNameEdit")
        self.name_edit.setPlaceholderText("Merged PDF name")
        self.name_edit.textChanged.connect(self.nameChanged.emit)
        col.addWidget(self.name_edit)


class _GlowIconLabel(QWidget):
    """Bare icon button: no background or border, a soft accent glow on hover.

    Painted by hand so nothing but the glyph itself is drawn - the glow
    stays inside the widget and never shifts the icon.
    """

    folderClicked = Signal()

    SIZE = 20
    ICON = 14
    GROW_STEPS = ((3.0, 0.06), (1.5, 0.10), (0.0, 0.16))

    def __init__(self, icon_path: str, parent=None):
        super().__init__(parent)
        self._icon = QIcon(icon_path)
        self._glow = 0.0
        self._hover = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(self.SIZE, self.SIZE)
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
        self._hover = True
        self._animate(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover = False
        self._animate(0.0)
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if (event.button() == Qt.MouseButton.LeftButton
                and self.rect().contains(event.position().toPoint())):
            self.folderClicked.emit()
        super().mouseReleaseEvent(event)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        # soft concentric glow behind the icon, nothing else
        if self._glow > 0.01:
            painter.setPen(Qt.PenStyle.NoPen)
            base = QRectF(self.rect()).adjusted(3, 3, -3, -3)
            for grow, alpha in self.GROW_STEPS:
                rect = base.adjusted(-grow, -grow, grow, grow)
                color = QColor(235, 91, 0)  # brand accent #EB5B00
                color.setAlphaF(alpha * self._glow)
                painter.setBrush(color)
                painter.drawRoundedRect(rect, 7, 7)
        size = int(self.ICON * self.devicePixelRatioF())
        pix = self._icon.pixmap(size, size)
        pix.setDevicePixelRatio(self.devicePixelRatioF())
        if self._hover:
            pix = _tinted(pix, "#FF7A1F")
        painter.drawPixmap((self.width() - self.ICON) // 2,
                           (self.height() - self.ICON) // 2, pix)
        painter.end()
