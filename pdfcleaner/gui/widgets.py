"""Reusable widgets: drop area, file queue and the before/after comparison."""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from PySide6.QtCore import (
    QEvent, QMimeData, QObject, QPoint, QPointF, QRect, QRectF, QRunnable,
    QSize, Qt, QTimer, QThreadPool, QVariantAnimation, Signal,
)
from PySide6.QtGui import (
    QBrush, QColor, QDrag, QFont, QFontMetrics, QIcon,
    QLinearGradient, QPainter, QPainterPath, QPen, QPixmap,
)
from PySide6.QtWidgets import (
    QAbstractButton, QFrame, QGraphicsOpacityEffect, QGridLayout,
    QHBoxLayout, QLabel, QLineEdit, QMenu, QPushButton, QScrollBar,
    QSizePolicy, QVBoxLayout, QWidget,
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


def _place_popup_inside_frame(anchor_widget: QWidget, menu: QWidget,
                              pos: QPoint) -> None:
    """Show ``menu`` fully inside the app frame (windowed or maximized)."""
    menu.adjustSize()
    win = anchor_widget.window()
    frame = win.frameGeometry()
    screen = win.screen()
    avail = screen.availableGeometry() if screen is not None else frame
    left = max(frame.left(), avail.left()) + 8
    right = min(frame.right(), avail.right()) - 8
    top = max(frame.top(), avail.top()) + 8
    bottom = min(frame.bottom(), avail.bottom()) - 8
    if right < left or bottom < top:
        left, right = avail.left() + 8, avail.right() - 8
        top, bottom = avail.top() + 8, avail.bottom() - 8
    anchor = anchor_widget.mapToGlobal(pos)
    x = max(left, min(anchor.x(), right - menu.width() + 1))
    y = anchor.y() + 4
    if y + menu.height() > bottom:
        y = anchor.y() - menu.height() - 4
    y = max(top, min(y, bottom - menu.height() + 1))
    menu.move(QPoint(x, y))
    menu.show()


class _RowMenu(QWidget):
    """Row overflow popup: Remove (red), Rename, Open in folder, Open download folder, Select."""

    removeRequested = Signal()
    renameRequested = Signal()
    infoRequested = Signal()
    openFolderRequested = Signal()
    openPdfRequested = Signal()
    openDownloadRequested = Signal()
    takeToWatermarkRequested = Signal()
    selectRequested = Signal()

    WIDTH = 220

    def __init__(self, parent=None, download_enabled: bool = False,
                 selected: bool = False, take_to_watermark: bool = False):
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
        items = [
            ("Remove", p["red"], self.removeRequested, True),
            ("Rename", p["primary"], self.renameRequested, True),
            ("Info", p["primary"], self.infoRequested, True),
            ("Open in folder", p["primary"], self.openFolderRequested, True),
            ("Open PDF", p["primary"], self.openPdfRequested, True),
            ("Open download folder", p["primary"],
             self.openDownloadRequested, download_enabled),
        ]
        if take_to_watermark:
            items.append(("Take to watermark remover", p["primary"],
                          self.takeToWatermarkRequested, True))
        items.append(("Deselect" if selected else "Select", p["primary"],
                      self.selectRequested, True))
        for text, color, signal, enabled in items:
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


class _CardMenu(QWidget):
    """Merge card 3-dot dropdown: Select / Preview / Info."""

    selectRequested = Signal()
    previewRequested = Signal()
    infoRequested = Signal()

    WIDTH = 150

    def __init__(self, parent=None, selected: bool = False):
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
        items = [
            ("Deselect" if selected else "Select", p["primary"],
             self.selectRequested),
            ("Preview", p["primary"], self.previewRequested),
            ("Info", p["primary"], self.infoRequested),
        ]
        for text, color, signal in items:
            item = _RowMenuItem(text, color)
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


class _HeaderMoreMenu(QWidget):
    """Header 3-dot dropdown: Select all / Delete selected / Merge selected."""

    selectAllRequested = Signal()
    deleteSelectedRequested = Signal()
    mergeSelectedRequested = Signal()

    WIDTH = 180

    def __init__(self, selected_count: int = 0, row_count: int = 0, parent=None):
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
        all_selected = row_count > 0 and selected_count >= row_count
        select_text = "Unselect all" if all_selected else "Select all"
        # merging needs more than one PDF; deleting works with one or more
        for text, color, signal, enabled in (
            (select_text, p["primary"], self.selectAllRequested,
             row_count > 0),
            ("Delete selected", p["red"], self.deleteSelectedRequested,
             selected_count >= 1),
            ("Merge selected", p["primary"], self.mergeSelectedRequested,
             selected_count > 1),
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
        if item.get("location"):
            rows.append(("Location", str(item["location"])))
        if item.get("message"):
            rows.append(("Message", str(item["message"])))
        self._renaming = False
        renameable = item.get("renameable", True) is not False
        for row, (key, value) in enumerate(rows):
            label = QLabel(key)
            label.setObjectName("infoKey")
            self._grid.addWidget(label, row, 0, Qt.AlignmentFlag.AlignTop)
            text = QLabel(value)
            text.setObjectName("infoValue")
            text.setWordWrap(True)
            text.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextSelectableByMouse)
            if key == "Name" and renameable:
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
    takeToWatermarkRequested = Signal(int)
    deleteSelectedRequested = Signal()
    mergeSelectedRequested = Signal()
    HEADER_H = 36
    ROW_H = 40
    FILE_RATIO = 0.43
    PAGES_RATIO = 0.19
    ACTION_W = 52
    SNO_W = 36
    MIN_ROWS = 4

    def __init__(self, parent=None, header_more: bool = True):
        super().__init__(parent)
        self._items: list[dict] = []
        self._selected: set[int] = set()
        self._anchor = 0
        self._hover = -1
        self._hover_more = False
        self._header_more = header_more
        self._selection_mode = False
        self._active_row = -1
        self._active_alpha = 0.0
        self._active_anim = None
        # The column header stays pinned while only the rows scroll.
        self._vbar = QScrollBar(Qt.Orientation.Vertical, self)
        self._vbar.setObjectName("tableRowsScroll")
        self._vbar.valueChanged.connect(lambda _: self.update())
        self._vbar.setVisible(False)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumHeight(self.HEADER_H + self.ROW_H)

    # ------------------------------------------------------------ scrolling
    def _update_scrollbar(self) -> None:
        """Show a scrollbar only when the rows exceed the available height."""
        view_h = max(self.height() - self.HEADER_H, 0)
        content_h = len(self._items) * self.ROW_H
        maximum = max(0, content_h - view_h)
        self._vbar.blockSignals(True)
        self._vbar.setRange(0, maximum)
        self._vbar.setSingleStep(self.ROW_H)
        self._vbar.setPageStep(max(view_h, self.ROW_H))
        self._vbar.setValue(min(self._vbar.value(), maximum))
        self._vbar.blockSignals(False)
        self._vbar.setVisible(maximum > 0)
        self._vbar.setGeometry(self.width() - 10, self.HEADER_H, 10, view_h)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt naming
        super().resizeEvent(event)
        self._update_scrollbar()

    def wheelEvent(self, event) -> None:  # noqa: N802 - Qt naming
        if self._vbar.maximum() > 0:
            delta = event.angleDelta().y()
            step = int(round(delta / 120 * self.ROW_H))
            if step == 0 and delta:
                step = 1 if delta > 0 else -1
            self._vbar.setValue(self._vbar.value() - step)
            event.accept()
            return
        super().wheelEvent(event)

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
        self._update_scrollbar()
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
        if self._active_row >= len(self._items):
            self._active_row = -1
        self.updateGeometry()
        self._update_scrollbar()
        self.update()
        self.selectionChanged.emit()

    def clear(self) -> None:
        self._items.clear()
        self._selected.clear()
        self._anchor = 0
        self._selection_mode = False
        if self._active_anim is not None:
            self._active_anim.stop()
        self._active_row = -1
        self._active_alpha = 0.0
        self.updateGeometry()
        self._update_scrollbar()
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

    def set_active_row(self, index: int) -> None:
        """Illuminate the filename of the PDF currently visible in the preview."""
        if not 0 <= index < len(self._items):
            index = -1
        if index == self._active_row:
            return
        self._active_row = index
        if self._active_anim is not None:
            self._active_anim.stop()
        if index < 0:
            self._active_alpha = 0.0
            self.update()
            return

        self._active_alpha = 0.0
        anim = QVariantAnimation(self)
        anim.setDuration(180)
        anim.setEasingCurve(theme.MOTION["easing"])
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)

        def _tick(value) -> None:
            self._active_alpha = float(value)
            self.update()

        def _done() -> None:
            self._active_alpha = 1.0
            self.update()

        anim.valueChanged.connect(_tick)
        anim.finished.connect(_done)
        self._active_anim = anim
        anim.start()

    def active_row(self) -> int:
        return self._active_row

    # ------------------------------------------------------------ geometry
    def sizeHint(self) -> QSize:  # noqa: N802 - Qt naming
        rows = max(self.MIN_ROWS, len(self._items))
        return QSize(260, self.HEADER_H + rows * self.ROW_H)

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(200, self.HEADER_H + self.ROW_H)

    # ------------------------------------------------------------ painting
    def _columns(self) -> tuple[int, int]:
        """x of the Pages and Status columns (percentage widths)."""
        width = self.width()
        body = max(width - self.SNO_W, 1)
        pages_x = self.SNO_W + int(body * self.FILE_RATIO)
        status_x = self.SNO_W + int(body * (self.FILE_RATIO + self.PAGES_RATIO))
        return pages_x, status_x

    def _row_at(self, y: int) -> int:
        if y < self.HEADER_H:
            return -1
        rel = y - self.HEADER_H + self._vbar.value()
        row = rel // self.ROW_H
        return int(row) if row < len(self._items) else -1

    # ------------------------------------------------------- action column
    def _header_more_rect(self) -> QRect:
        return QRect(self.width() - self.ACTION_W + 14,
                     (self.HEADER_H - 24) // 2, 24, 24)

    def _dots_rect(self, top: int) -> QRect:
        return QRect(self.width() - self.ACTION_W + 14,
                     top + (self.ROW_H - 24) // 2, 24, 24)

    def _all_selected(self) -> bool:
        return bool(self._items) and len(self._selected) == len(self._items)

    def _paint_header_actions(self, painter: QPainter) -> None:
        if not self._header_more:
            return
        p = theme.current_palette()
        # horizontal 3-dot "more" dropdown in the header
        hit = self._header_more_rect()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(p["primary"] if self._hover_more
                                else p["secondary"]))
        cx = hit.center().x()
        cy = hit.center().y()
        for dx in (-5, 0, 5):
            painter.drawEllipse(QPoint(cx + dx, cy), 1.4, 1.4)

    def _popup_inside_frame(self, menu: QWidget, pos: QPoint) -> None:
        """Show ``menu`` fully inside the app frame (windowed or maximized)."""
        _place_popup_inside_frame(self, menu, pos)

    def _show_header_more_menu(self, pos: QPoint) -> None:
        menu = _HeaderMoreMenu(len(self._selected), len(self._items), self)
        menu.selectAllRequested.connect(self._toggle_select_all)
        menu.deleteSelectedRequested.connect(self.deleteSelectedRequested)
        menu.mergeSelectedRequested.connect(self.mergeSelectedRequested)
        self._popup_inside_frame(menu, pos)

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
        take_to_wm = bool(item.get("take_to_watermark"))
        menu = _RowMenu(self, download_enabled=download_ready,
                        selected=self._selection_mode and row in self._selected,
                        take_to_watermark=take_to_wm)
        menu.removeRequested.connect(lambda: self.removeRequested.emit([row]))
        menu.renameRequested.connect(lambda: self.renameRequested.emit(row))
        menu.infoRequested.connect(lambda: self.infoRequested.emit(row))
        menu.openFolderRequested.connect(
            lambda: self.openFolderRequested.emit(row))
        menu.openPdfRequested.connect(
            lambda: self.openPdfRequested.emit(row))
        menu.openDownloadRequested.connect(
            lambda: self.openDownloadRequested.emit(row))
        if take_to_wm:
            menu.takeToWatermarkRequested.connect(
                lambda: self.takeToWatermarkRequested.emit(row))
        menu.selectRequested.connect(lambda: self._select_more(row))
        self._popup_inside_frame(menu, pos)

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
        painter.drawText(QRect(0, 0, self.SNO_W - 6, self.HEADER_H),
                         align, "S.No")
        file_x = self.SNO_W + 18
        file_rect = QRect(file_x, 0,
                          max(pages_x - 12 - file_x, 10), self.HEADER_H)
        if self._selection_mode and self._selected:
            # show selected count next to "File" (not S.No)
            file_font = _font(12, 500)
            painter.setFont(file_font)
            painter.drawText(file_rect, align, "File")
            file_w = QFontMetrics(file_font).horizontalAdvance("File")
            count_text = f"({len(self._selected)})"
            count_font = _mono_font(10)
            painter.setFont(count_font)
            painter.setPen(QColor(p["green"]))
            painter.drawText(
                QRect(file_x + file_w + 4, 0,
                      max(pages_x - 12 - (file_x + file_w + 4), 20),
                      self.HEADER_H), align, count_text)
            painter.setFont(_font(12, 500))
            painter.setPen(QColor(p["secondary"]))
        else:
            painter.drawText(file_rect, align, "File")
        painter.drawText(QRect(pages_x + 8, 0, pages_w - 16, self.HEADER_H),
                         align, "Pages")
        painter.drawText(QRect(status_x + 8, 0, status_w - 16, self.HEADER_H),
                         align, "Status")
        self._paint_header_actions(painter)
        painter.setPen(QPen(QColor(p["separator"]), 1))
        painter.drawLine(0, self.HEADER_H - 1, width, self.HEADER_H - 1)

        # only the rows scroll; the column header stays pinned above them
        painter.save()
        rows_h = max(0, self.height() - self.HEADER_H)
        rows_w = width - (10 if self._vbar.isVisible() else 0)
        painter.setClipRect(QRect(0, self.HEADER_H, rows_w, rows_h))
        painter.translate(0, -self._vbar.value())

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

            if self._selection_mode and index in self._selected:
                # dim green borderless circle around the serial number
                # (replaces the tick icon; only while multi-selecting)
                d = 22
                badge = QRect(6, top + (self.ROW_H - d) // 2, d, d)
                bg = QColor(p["green"])
                bg.setAlphaF(0.20 if dark else 0.16)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(bg)
                painter.drawEllipse(badge)
                painter.setFont(_mono_font(11))
                painter.setPen(QColor(p["green"]))
                painter.drawText(badge, Qt.AlignmentFlag.AlignCenter,
                                 str(index + 1))
            else:
                painter.setFont(_mono_font(11))
                painter.setPen(QColor(p["tertiary"]))
                painter.drawText(
                    QRect(6, top, self.SNO_W - 10, self.ROW_H),
                    Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                    str(index + 1))

            gutter = self.SNO_W + 18
            name_rect = QRect(gutter, top,
                              max(pages_x - 12 - gutter, 10), self.ROW_H)
            active = index == self._active_row and self._active_alpha > 0
            name_font = _font(13, 600 if active else 500)
            metrics = QFontMetrics(name_font)
            shown = _elide(metrics, item["name"], name_rect.width())
            if active:
                # soft accent glow around the active filename only
                accent = QColor(p["key"])
                glow = QColor(accent)
                glow.setAlphaF(0.18 * self._active_alpha)
                pill_w = min(metrics.horizontalAdvance(shown) + 20,
                             name_rect.width())
                pill_h = 26
                pill = QRect(name_rect.x() - 8,
                             top + (self.ROW_H - pill_h) // 2, pill_w, pill_h)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(glow)
                painter.drawRoundedRect(pill, pill_h / 2, pill_h / 2)
                bar = QColor(accent)
                bar.setAlphaF(0.75 * self._active_alpha)
                painter.setBrush(bar)
                painter.drawRoundedRect(
                    QRect(pill.left(), pill.top() + 5, 2, pill_h - 10), 1, 1)
                painter.setPen(QColor(accent).lighter(120)
                               if theme.is_dark() else accent)
            else:
                painter.setPen(QColor(p["primary"]))
            painter.setFont(name_font)
            painter.drawText(
                name_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                shown)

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
        painter.restore()
        painter.end()

    # ------------------------------------------------------------ input
    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        pos = event.position().toPoint()
        row = self._row_at(pos.y())
        if row != self._hover:
            self._hover = row
            self.update()
        hover_more = (self._header_more
                      and self._header_more_rect().contains(pos))
        if hover_more != self._hover_more:
            self._hover_more = hover_more
            self.update()

    def leaveEvent(self, event) -> None:  # noqa: N802
        if self._hover != -1:
            self._hover = -1
            self.update()
        if self._hover_more:
            self._hover_more = False
            self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton:
            return
        pos = event.position().toPoint()
        if self._header_more and self._header_more_rect().contains(pos):
            self._show_header_more_menu(pos)
            return
        row = self._row_at(pos.y())
        if row < 0:
            return
        top = self.HEADER_H + row * self.ROW_H - self._vbar.value()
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
            self._selection_mode = True
        elif ctrl:
            if row in self._selected:
                self._selected.discard(row)
            else:
                self._selected.add(row)
            self._anchor = row
            self._selection_mode = bool(self._selected)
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
    """Continuous before/after page scroll with zoom and multi-PDF sections.

    Every page is stacked vertically like a scrolling viewer.  Multiple PDFs
    are laid out sequentially in table order with a filename above each
    document and a horizontal divider between them.  A scroll observer keeps
    the active document in sync with the sidebar highlight.  The wheel
    scrolls, Ctrl+wheel (or a trackpad pinch) zooms, and the divider can be
    dragged to reveal the cleaned document on the right of it.
    """

    activeDocChanged = Signal(int)
    TITLE_H = 32
    TITLE_GAP = 10
    DIVIDER_TOP_GAP = 16
    DIVIDER_BOTTOM_GAP = 22

    def __init__(self, parent=None):
        super().__init__(parent)
        self._before: list[QPixmap] = []
        self._after: list[QPixmap] = []
        self._documents: list[dict] = []
        self._layout_docs: list[dict] = []
        self._rects: list[tuple[QRect, int]] = []
        self._captions: dict[int, tuple[int, int]] = {}
        self._content_h = 0
        self._active_index = -1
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
    def set_documents(self, documents: list[dict],
                      preserve_scroll: bool = False) -> None:
        """Display PDFs sequentially with a title above each document."""
        self._documents = list(documents)
        self._before = []
        self._after = []
        for doc in self._documents:
            b = [p for p in (doc.get("before") or [])
                 if p is not None and not p.isNull()]
            a = [p for p in (doc.get("after") or [])
                 if p is not None and not p.isNull()]
            doc["before"] = b
            doc["after"] = a
            self._before.extend(b)
            self._after.extend(a)
        if not preserve_scroll:
            self._scroll = 0.0
        self._pan_x = 0.0
        self._rebuild_layout()
        self._update_overlays()
        self._update_active_doc()
        self.update()

    def set_pages(self, before: Optional[list], after: Optional[list]) -> None:
        self.set_documents([{"title": "", "before": before, "after": after}])

    def set_placeholder(self, text: str) -> None:
        self._placeholder = text
        self.set_documents([])

    def active_document_index(self) -> int:
        return self._active_index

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
        self._rebuild_layout()
        self._update_overlays()
        self._update_active_doc()
        self.update()

    def zoom(self) -> float:
        return self._zoom

    # ------------------------------------------------------------ layout
    def _view_width(self) -> int:
        return max(self.width() - 2 * self._pad - self._bar_w - 8, 40)

    def _rebuild_layout(self) -> None:
        """Lay out every document's title, pages and divider (cached)."""
        avail = self._view_width()
        total_w = self.width() - self._bar_w - 4
        rects: list[tuple[QRect, int]] = []
        captions: dict[int, tuple[int, int]] = {}
        layout_docs: list[dict] = []
        y = 0
        docs = self._documents
        for doc_i, doc in enumerate(docs):
            pages = doc.get("before") or []
            title_top = y
            if pages:
                first = pages[0]
                scale = avail / max(first.width(), 1) * self._zoom
                width = max(1, int(first.width() * scale))
                base = (total_w - width) // 2
                first_x = (max(total_w - width, min(0, base + self._pan_x))
                           if width > total_w else base)
            else:
                first_x = self._pad
            title_rect = QRect(first_x, title_top,
                              max(min(total_w - first_x, 320), 120), self.TITLE_H)
            y += self.TITLE_H + self.TITLE_GAP
            doc_first = len(rects)
            for page_i, pix in enumerate(pages):
                scale = avail / max(pix.width(), 1) * self._zoom
                width = max(1, int(pix.width() * scale))
                height = max(1, int(pix.height() * scale))
                base = (total_w - width) // 2
                x = (max(total_w - width, min(0, base + self._pan_x))
                     if width > total_w else base)
                rect = QRect(x, y, width, height)
                global_index = len(rects)
                rects.append((rect, global_index))
                captions[global_index] = (page_i + 1, len(pages))
                y += height + self._gap
            last_rect = rects[-1][0] if len(rects) > doc_first else QRect(
                first_x, title_rect.bottom(), 0, 0)
            doc_bottom = last_rect.bottom()
            divider_y = None
            if doc_i < len(docs) - 1:
                divider_y = doc_bottom + self.DIVIDER_TOP_GAP
                y = divider_y + self.DIVIDER_BOTTOM_GAP
            else:
                y = doc_bottom
            layout_docs.append({
                "title": str(doc.get("title") or ""),
                "title_rect": title_rect,
                "top": title_top,
                "bottom": doc_bottom,
                "divider_y": divider_y,
                "rects": rects[doc_first:],
                "ready": bool(doc.get("ready", True)),
                "error": str(doc.get("error") or ""),
            })
        self._layout_docs = layout_docs
        self._rects = rects
        self._captions = captions
        self._content_h = max(0, y)
        self._scroll = min(self._scroll, self._max_scroll())

    def _page_rects(self) -> list:
        """Scaled rect of every page, in content coordinates."""
        return self._rects

    def _content_height(self) -> int:
        return self._content_h

    # ------------------------------------------------------- scroll observer
    def _active_doc(self) -> int:
        """Document with the largest visible intersection (IntersectionObserver)."""
        if not self._layout_docs:
            return -1
        view_top = self._scroll - self._pad
        view_bottom = view_top + self.height()
        best_i, best_overlap = 0, -1
        for i, doc in enumerate(self._layout_docs):
            overlap = min(doc["bottom"], view_bottom) - max(doc["top"], view_top)
            if overlap > best_overlap:
                best_i, best_overlap = i, overlap
        return best_i

    def _update_active_doc(self) -> None:
        index = self._active_doc()
        if index != self._active_index:
            self._active_index = index
            self.activeDocChanged.emit(index)

    def _set_scroll(self, value: float) -> None:
        self._scroll = min(max(value, 0.0), self._max_scroll())
        self._update_active_doc()
        self.update()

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
        self._rebuild_layout()
        self._update_active_doc()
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

        # Document titles sit outside the page, left-aligned with its edge;
        # a subtle horizontal divider separates consecutive documents.
        p = theme.current_palette()
        for doc in self._layout_docs:
            tr = doc["title_rect"]
            if doc["title"] and tr.bottom() >= top and tr.top() <= bottom:
                painter.setFont(_font(14, 600))
                painter.setPen(QColor(p["primary"]))
                painter.drawText(
                    tr, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                    _elide(QFontMetrics(painter.font()), doc["title"], tr.width()))
            if not doc["ready"] and not doc["rects"] and tr.bottom() <= bottom:
                painter.setFont(_font(12, 500))
                painter.setPen(QColor(p["red"] if doc["error"] else p["tertiary"]))
                painter.drawText(
                    QRect(tr.left(), tr.bottom() + 2, tr.width(), 40),
                    Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
                    doc["error"] or "Loading…")
            dy = doc["divider_y"]
            if dy is not None and top <= dy <= bottom:
                line = QColor(p["border"])
                line.setAlphaF(0.95)
                painter.setPen(QPen(line, 1))
                painter.drawLine(self._pad, dy,
                                 self.width() - self._pad - self._bar_w - 4, dy)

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
            page_no, page_total = self._captions.get(index, (index + 1, total))
            painter.drawText(
                caption,
                Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop,
                f"Page {page_no} of {page_total}")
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
        self._set_scroll(self._scroll - delta)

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
        self._set_scroll(
            offset / (track.height() - thumb.height()) * self._max_scroll())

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
            self._rebuild_layout()
            self._set_scroll(self._scroll - delta.y())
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
            self._set_scroll(self._scroll + delta)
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

    activeDocChanged = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.compare = CompareSlider()
        self.compare.activeDocChanged.connect(self.activeDocChanged)
        outer.addWidget(self.compare, 1)
        self.clear("Select a PDF to preview it.")

    def set_mode(self, mode: str) -> None:
        self.compare.set_mode(mode)

    def clear(self, message: str = "No preview") -> None:
        self.compare.set_placeholder(message)

    def set_images(self, before: Optional[list], after: Optional[list]) -> None:
        self.compare.set_pages(before, after)

    def set_documents(self, documents: list[dict],
                      preserve_scroll: bool = False) -> None:
        self.compare.set_documents(documents, preserve_scroll)


# --------------------------------------------------------------------------
# Merge UI: dashed drop zone and a reorderable card grid
# --------------------------------------------------------------------------

def render_thumb_png(path, target_w: int = 252,
                     target_h: int = 352) -> Optional[bytes]:
    """Render the first page of ``path`` to PNG bytes.

    Worker-thread safe: only pymupdf is touched here; the bytes become a
    QPixmap later on the GUI thread.
    """
    try:
        import pymupdf
    except ImportError:
        return None
    try:
        doc = pymupdf.open(str(path))
        try:
            if doc.page_count == 0:
                return None
            page = doc[0]
            rect = page.rect
            if rect.width <= 0 or rect.height <= 0:
                return None
            zoom = min(target_w / rect.width, target_h / rect.height)
            pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom),
                                  alpha=False)
            return pix.tobytes("png")
        finally:
            doc.close()
    except Exception:
        return None


def first_page_thumb(path, width: int = 96, height: int = 96) -> Optional[QPixmap]:
    """Render the first page of ``path`` as a small preview thumbnail."""
    data = render_thumb_png(path, target_w=width * 2, target_h=height * 2)
    if not data:
        return None
    pm = QPixmap()
    if not pm.loadFromData(data):
        return None
    return pm.scaled(
        width, height,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation)


class MergeDropZone(QWidget):
    """Big dashed rounded drop zone for adding PDFs to the merge.

    Paints a dashed border inset by 5% of the widget on every side. While
    files are dragged over it, the border turns the accent colour and a
    subtle accent glow fades in (matching the website's drop zone).
    """

    pathsDropped = Signal(list)
    clicked = Signal()

    RADIUS = 14

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("mergeDropZone")
        self.setAcceptDrops(True)
        self._glow = 0.0
        self._press_pos: Optional[QPoint] = None
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(theme.MOTION["duration"])
        self._anim.setEasingCurve(theme.MOTION["easing"])
        self._anim.valueChanged.connect(self._set_glow)

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt naming
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = event.position().toPoint()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt naming
        pos = event.position().toPoint()
        if (event.button() == Qt.MouseButton.LeftButton
                and self._press_pos is not None
                and (pos - self._press_pos).manhattanLength() < 6
                and self.rect().contains(pos)):
            self.clicked.emit()
        self._press_pos = None
        super().mouseReleaseEvent(event)

    def _set_glow(self, value) -> None:
        self._glow = float(value)
        self.update()

    def _animate(self, target: float) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._glow)
        self._anim.setEndValue(target)
        self._anim.start()

    def dragEnterEvent(self, event) -> None:  # noqa: N802 - Qt naming
        if event.mimeData() is not None and event.mimeData().hasUrls():
            event.acceptProposedAction()
            self._animate(1.0)
        else:
            event.ignore()

    def dragLeaveEvent(self, event) -> None:  # noqa: N802 - Qt naming
        self._animate(0.0)
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:  # noqa: N802 - Qt naming
        self._animate(0.0)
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

        glow = self._glow
        if glow > 0.01:
            # soft accent halo + 6% tinted background like the website
            painter.setPen(Qt.PenStyle.NoPen)
            for grow, alpha in ((6.0, 0.03), (3.0, 0.05), (0.0, 0.06)):
                halo = QColor(235, 91, 0)
                halo.setAlphaF(alpha * glow)
                painter.setBrush(halo)
                painter.drawRoundedRect(
                    frame.adjusted(-grow, -grow, grow, grow),
                    self.RADIUS, self.RADIUS)

        base = QColor(theme.current_palette()["secondary"])
        base.setAlphaF(0.45)
        accent = QColor(235, 91, 0)
        color = QColor(
            int(base.red() + (accent.red() - base.red()) * glow),
            int(base.green() + (accent.green() - base.green()) * glow),
            int(base.blue() + (accent.blue() - base.blue()) * glow))
        color.setAlphaF(0.45 + 0.50 * glow)
        pen = QPen(color, 1.2 + 0.6 * glow)
        pen.setStyle(Qt.PenStyle.CustomDashLine)
        pen.setDashPattern([4.0, 3.0])
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(frame.adjusted(0.5, 0.5, -0.5, -0.5),
                                self.RADIUS, self.RADIUS)
        painter.end()


# merge card geometry (design tokens for the grid; the card grows to
# fill the available row width while keeping this aspect)
CARD_W = 148                    # minimum card width
THUMB_W, THUMB_H = 126, 176     # first-page preview at the minimum size
CARD_R = 10                     # card corner radius
CARD_PAD = 10                   # inner padding around the thumbnail
# fixed block below the thumb: pad + spacing + name + spacing + meta +
# spacing + order number + pad
CARD_TEXT_H = 10 + 9 + 16 + 3 + 14 + 10
CARD_H = THUMB_H + CARD_TEXT_H  # card height at the minimum width
CARD_MIME = "application/x-markgo-merge-card"


class ElidedLabel(QLabel):
    """Single-line label that elides its text with an ellipsis."""

    def __init__(self, text: str = "", parent=None):
        super().__init__(parent)
        self._full = ""
        self.setText(text)

    def setText(self, text: str) -> None:  # noqa: N802 - Qt naming
        self._full = str(text)
        super().setText(self._elided())

    def text(self) -> str:  # noqa: N802 - Qt naming
        return self._full

    def _elided(self) -> str:
        return QFontMetrics(self.font()).elidedText(
            self._full, Qt.TextElideMode.ElideMiddle,
            max(self.width() - 2, 24))

    def _reelide(self) -> None:
        super().setText(self._elided())

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt naming
        super().resizeEvent(event)
        self._reelide()

    def changeEvent(self, event) -> None:  # noqa: N802 - Qt naming
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self._reelide()


class _Spinner(QFrame):
    """Rotating arc shown while a thumbnail is being rendered."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(30, 30)
        self._angle = 0
        self._timer = QTimer(self)
        self._timer.setInterval(40)
        self._timer.timeout.connect(self._tick)

    def start(self) -> None:
        self.show()
        if not self._timer.isActive():
            self._timer.start()

    def stop(self) -> None:
        self._timer.stop()
        self.hide()

    def _tick(self) -> None:
        self._angle = (self._angle + 14) % 360
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt naming
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        p = theme.current_palette()
        rect = QRectF(self.rect()).adjusted(3.0, 3.0, -3.0, -3.0)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(p["border"]), 2.4,
                            Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawEllipse(rect)
        painter.setPen(QPen(QColor(p["key"]), 2.4,
                            Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawArc(rect, -self._angle * 16, 100 * 16)
        painter.end()


class _ThumbPane(QFrame):
    """Dark sheet showing a PDF's first page, or a loading indicator."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(THUMB_W, THUMB_H)
        self._pm: Optional[QPixmap] = None
        self._failed = False
        self.spinner = _Spinner(self)
        self.spinner.move((self.width() - self.spinner.width()) // 2,
                          (self.height() - self.spinner.height()) // 2)
        self.spinner.start()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt naming
        super().resizeEvent(event)
        self.spinner.move((self.width() - self.spinner.width()) // 2,
                          (self.height() - self.spinner.height()) // 2)

    def set_thumb(self, pm: QPixmap) -> None:
        self._pm = pm
        self._failed = False
        self.spinner.stop()
        self.update()

    def mark_failed(self) -> None:
        self._pm = None
        self._failed = True
        self.spinner.stop()
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt naming
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        p = theme.current_palette()
        w, h = self.width(), self.height()
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setPen(QPen(QColor(p["border"]), 1))
        painter.setBrush(QColor(p["elevated"]))
        painter.drawRoundedRect(rect, 8, 8)
        pm = self._pm
        if pm is not None and not pm.isNull():
            max_w, max_h = w - 12, h - 12
            if pm.width() > max_w or pm.height() > max_h:
                pm = pm.scaled(max_w, max_h,
                               Qt.AspectRatioMode.KeepAspectRatio,
                               Qt.TransformationMode.SmoothTransformation)
            painter.drawPixmap(QPointF((w - pm.width()) / 2,
                                       (h - pm.height()) / 2), pm)
        elif self._failed:
            # dim document outline so a broken file still reads as a PDF
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(p["tertiary"]), 1.4))
            painter.drawRoundedRect(
                QRectF(w / 2 - 22, h / 2 - 28, 44, 56), 4, 4)
            painter.setFont(_font(11, 600))
            painter.setPen(QColor(p["tertiary"]))
            painter.drawText(QRectF(0, h / 2 + 34, w, 16),
                             Qt.AlignmentFlag.AlignCenter, "PDF")
        painter.end()


class PdfCard(QFrame):
    """Dark card for one queued PDF: 3-dot menu, name, meta, remove, drag."""

    removeRequested = Signal(int)
    droppedOn = Signal(int, int)
    previewRequested = Signal(int)
    selectRequested = Signal(int)
    infoRequested = Signal(int)
    clicked = Signal(int)

    def __init__(self, item_id: int, name: str, pages: str, size: str,
                 parent=None):
        super().__init__(parent)
        self._id = item_id
        self.setObjectName("mergePdfCard")
        self.setFixedSize(CARD_W, CARD_H)
        self.setAcceptDrops(True)
        self._press: Optional[QPoint] = None
        self._dragging = False
        self._highlight = False
        self._selected = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(CARD_PAD, CARD_PAD, CARD_PAD, CARD_PAD)
        layout.setSpacing(0)

        self.thumb = _ThumbPane()
        self.close_btn = QPushButton("×", self.thumb)
        self.close_btn.setObjectName("mergeCardClose")
        self.close_btn.setFixedSize(18, 18)
        self.close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_btn.move(THUMB_W - 24, 4)
        self.close_btn.clicked.connect(
            lambda checked=False, i=item_id: self.removeRequested.emit(i))
        # primary-coloured vertical 3 dots: Select / Preview / Info
        self.dots_btn = QPushButton(self.thumb)
        self.dots_btn.setObjectName("mergeCardDots")
        self.dots_btn.setIcon(QIcon(str(theme.asset_path(
            "assets", "icons", "dots-vertical-primary.svg"))))
        self.dots_btn.setIconSize(QSize(16, 16))
        self.dots_btn.setFixedSize(22, 22)
        self.dots_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.dots_btn.move(6, 4)
        self.dots_btn.clicked.connect(self._show_card_menu)
        layout.addWidget(self.thumb, 0, Qt.AlignmentFlag.AlignCenter)
        layout.addSpacing(9)

        self.name_label = ElidedLabel(name)
        self.name_label.setObjectName("mergeCardName")
        self.name_label.setFixedHeight(16)
        layout.addWidget(self.name_label)
        layout.addSpacing(3)

        # size + pages on the left, merge-order number on the right margin
        meta_row = QHBoxLayout()
        meta_row.setContentsMargins(0, 0, 0, 0)
        meta_row.setSpacing(4)
        meta = QLabel(f"{size}  ·  {pages} pages")
        meta.setObjectName("mergeCardMeta")
        meta.setFixedHeight(14)
        meta_row.addWidget(meta, 1)
        self.pos_label = QLabel("1")
        self.pos_label.setObjectName("mergeCardPos")
        self.pos_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.pos_label.setFixedHeight(14)
        meta_row.addWidget(self.pos_label, 0)
        layout.addLayout(meta_row)

    # ------------------------------------------------------------- sizing
    def set_card_size(self, w: int, h: int) -> None:
        """Grow/shrink the card so a row fills the available width."""
        if self.width() == w and self.height() == h:
            return
        self.setFixedSize(w, h)
        thumb_w = max(40, w - 2 * CARD_PAD)
        thumb_h = max(40, h - CARD_TEXT_H)
        self.thumb.setFixedSize(thumb_w, thumb_h)
        self.close_btn.move(max(0, thumb_w - 24), 4)

    def set_position(self, n: int) -> None:
        """Show this card's place in the merge order."""
        self.pos_label.setText(str(n))

    def set_selected(self, on: bool) -> None:
        """Highlight a card while it is part of a multi-selection."""
        on = bool(on)
        if on == self._selected:
            return
        self._selected = on
        self.setProperty("selected", on)
        style = self.style()
        if style is not None:
            style.unpolish(self)
            style.polish(self)
        self.update()

    def _show_card_menu(self) -> None:
        menu = _CardMenu(self, selected=self._selected)
        menu.selectRequested.connect(
            lambda: self.selectRequested.emit(self._id))
        menu.previewRequested.connect(
            lambda: self.previewRequested.emit(self._id))
        menu.infoRequested.connect(
            lambda: self.infoRequested.emit(self._id))
        _place_popup_inside_frame(
            self, menu,
            QPoint(self.dots_btn.x(),
                   self.dots_btn.y() + self.dots_btn.height() + 2))

    # ---------------------------------------------------------- preview
    def set_thumb(self, pm: QPixmap) -> None:
        self.thumb.set_thumb(pm)

    def mark_failed(self) -> None:
        self.thumb.mark_failed()

    # -------------------------------------------------------------- drag
    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt naming
        if event.button() == Qt.MouseButton.LeftButton:
            self._press = event.position().toPoint()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt naming
        if (self._press is not None and not self._dragging
                and event.buttons() & Qt.MouseButton.LeftButton):
            pos = event.position().toPoint()
            if (pos - self._press).manhattanLength() >= 6:
                self._start_drag(pos)
                return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt naming
        press = self._press
        self._press = None
        super().mouseReleaseEvent(event)
        if (event.button() == Qt.MouseButton.LeftButton
                and press is not None and not self._dragging
                and self.rect().contains(event.position().toPoint())):
            self.clicked.emit(self._id)

    def _start_drag(self, pos: QPoint) -> None:
        self._dragging = True
        self._press = None
        mime = QMimeData()
        mime.setData(CARD_MIME, str(self._id).encode("utf-8"))
        drag = QDrag(self)
        drag.setMimeData(mime)
        pm = self.grab()
        drag.setPixmap(pm)
        drag.setHotSpot(QPoint(min(max(pos.x(), 0), max(pm.width() - 1, 0)),
                               min(max(pos.y(), 0), max(pm.height() - 1, 0))))
        effect = QGraphicsOpacityEffect(self)
        effect.setOpacity(0.55)
        self.setGraphicsEffect(effect)
        try:
            drag.exec(Qt.DropAction.MoveAction)
        finally:
            self.setGraphicsEffect(None)
            self._dragging = False

    @staticmethod
    def _source_id(md) -> Optional[int]:
        try:
            return int(bytes(md.data(CARD_MIME)).decode("utf-8"))
        except Exception:
            return None

    def _accept_card_drag(self, event) -> None:
        md = event.mimeData()
        if md is not None and md.hasFormat(CARD_MIME):
            event.acceptProposedAction()
            if self._source_id(md) != self._id:
                self.set_drop_highlight(True)
            return
        # external file drags keep bubbling up to the drop zone
        event.ignore()

    def dragEnterEvent(self, event) -> None:  # noqa: N802 - Qt naming
        self._accept_card_drag(event)

    def dragMoveEvent(self, event) -> None:  # noqa: N802 - Qt naming
        self._accept_card_drag(event)

    def dragLeaveEvent(self, event) -> None:  # noqa: N802 - Qt naming
        self.set_drop_highlight(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:  # noqa: N802 - Qt naming
        md = event.mimeData()
        if md is not None and md.hasFormat(CARD_MIME):
            src = self._source_id(md)
            self.set_drop_highlight(False)
            if src is not None and src != self._id:
                self.droppedOn.emit(src, self._id)
                event.acceptProposedAction()
                return
        event.ignore()

    def set_drop_highlight(self, on: bool) -> None:
        if on == self._highlight:
            return
        self._highlight = on
        self.setProperty("dropTarget", on)
        style = self.style()
        if style is not None:
            style.unpolish(self)
            style.polish(self)


class _ThumbSignals(QObject):
    """Worker-thread bridge for rendered thumbnails."""

    ready = Signal(str, bytes)  # path key, png bytes (empty = failed)


class _ThumbJob(QRunnable):
    """Render one first page off the GUI thread."""

    def __init__(self, path_key: str, signals: "_ThumbSignals"):
        super().__init__()
        self._key = path_key
        self._sig = signals

    def run(self) -> None:
        self._sig.ready.emit(self._key, render_thumb_png(self._key) or b"")


class MergeGrid(QWidget):
    """Responsive grid of PDF cards with asynchronously rendered previews.

    Cards are widgets in a flow layout: new files append to the
    collection, cards can be dragged to reorder, each card can be
    removed, and thumbnails are cached so reordering or re-entering the
    merge view never regenerates them.
    """

    orderChanged = Signal(list)
    layoutChanged = Signal()   # card sizes/rows changed -> recheck scroll
    previewRequested = Signal(int)
    infoRequested = Signal(int)
    selectionChanged = Signal()

    PAD = 12
    GAP = 12

    def __init__(self, parent=None):
        super().__init__(parent)
        self._items: dict[int, dict] = {}
        self._cards: dict[int, PdfCard] = {}
        self._order: list[int] = []
        self._next_id = 1
        self._cols = 0
        self._layout = QGridLayout(self)
        self._layout.setContentsMargins(self.PAD, self.PAD, self.PAD, self.PAD)
        self._layout.setSpacing(self.GAP)
        self._layout.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self._thumb_cache: dict[str, QPixmap] = {}
        self._thumb_pending: set[str] = set()
        self._thumb_sig = _ThumbSignals()
        self._thumb_sig.ready.connect(self._on_thumb_ready)
        self._box = (0, 0, 0)  # last (cols, card_w, card_h) applied
        self._selection_mode = False
        self._selected: set[int] = set()
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    # --------------------------------------------------------------- api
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
        }
        card = PdfCard(item_id, path.name, str(pages), str(size))
        card.removeRequested.connect(self._remove_item)
        card.droppedOn.connect(self._move_before)
        card.previewRequested.connect(self.previewRequested.emit)
        card.selectRequested.connect(self._on_card_select)
        card.infoRequested.connect(self.infoRequested.emit)
        card.clicked.connect(self._on_card_clicked)
        self._cards[item_id] = card
        self._order.append(item_id)
        cached = self._thumb_cache.get(str(path))
        if cached is not None:
            card.set_thumb(cached)
        else:
            self._enqueue_thumb(path)
        self._relayout()
        return item_id

    def remove(self, item_id) -> bool:
        return self._remove_item(item_id)

    def clear(self) -> None:
        for item_id in list(self._order):
            self._drop_card(item_id)
        self._items.clear()
        self._order.clear()
        self.clear_selection()
        self._relayout()

    def count(self) -> int:
        return len(self._order)

    def order(self) -> list[int]:
        return list(self._order)

    def path_at(self, item_id) -> Optional[Path]:
        item = self._items.get(item_id)
        return item["path"] if item else None

    def paths(self) -> list[Path]:
        return [self._items[i]["path"] for i in self._order if i in self._items]

    # ------------------------------------------------------------- cards
    def _drop_card(self, item_id: int) -> None:
        card = self._cards.pop(item_id, None)
        if card is not None:
            self._layout.removeWidget(card)
            card.deleteLater()
        self._items.pop(item_id, None)
        if item_id in self._order:
            self._order.remove(item_id)
        if item_id in self._selected:
            self._selected.discard(item_id)
            if not self._selected:
                self._selection_mode = False
            self.selectionChanged.emit()

    def item(self, item_id: int) -> Optional[dict]:
        data = self._items.get(item_id)
        return dict(data) if data else None

    # --------------------------------------------------------- selection
    def is_selection_mode(self) -> bool:
        return self._selection_mode

    def selected_ids(self) -> list[int]:
        return [i for i in self._order if i in self._selected]

    def _on_card_select(self, item_id: int) -> None:
        if self._selection_mode and item_id in self._selected:
            self._selected.discard(item_id)
            self._selection_mode = bool(self._selected)
        else:
            self._selection_mode = True
            self._selected.add(item_id)
        self._sync_selection()

    def _on_card_clicked(self, item_id: int) -> None:
        if self._selection_mode:
            self._on_card_select(item_id)

    def clear_selection(self) -> None:
        if not self._selection_mode and not self._selected:
            return
        self._selection_mode = False
        self._selected.clear()
        self._sync_selection()

    def remove_selected(self) -> list[int]:
        """Remove every selected card and leave selection mode."""
        ids = self.selected_ids()
        for item_id in ids:
            self._remove_item(item_id)
        self.clear_selection()
        return ids

    def _sync_selection(self) -> None:
        for item_id, card in self._cards.items():
            card.set_selected(item_id in self._selected)
        self.selectionChanged.emit()

    # ----------------------------------------------------------- ordering
    def sort_by_name(self) -> None:
        """Sort cards alphabetically by file name (case-insensitive)."""
        self._order.sort(
            key=lambda i: (self._items.get(i, {}).get("name", "").lower()))
        self._relayout()
        self.orderChanged.emit(list(self._order))

    def sort_by_time(self) -> None:
        """Sort by file mtime (oldest first)."""
        def key(i):
            p = self._items.get(i, {}).get("path")
            try:
                return Path(p).stat().st_mtime if p else 0
            except OSError:
                return 0
        self._order.sort(key=key)
        self._relayout()
        self.orderChanged.emit(list(self._order))

    def reorder(self, new_order: list[int]) -> None:
        """Apply an explicit order (used for 'default' restore)."""
        keep = [i for i in new_order if i in self._items]
        for i in self._order:
            if i not in keep:
                keep.append(i)
        self._order = keep
        self._relayout()
        self.orderChanged.emit(list(self._order))

    def _remove_item(self, item_id: int) -> bool:
        if item_id not in self._items:
            return False
        self._drop_card(item_id)
        self._relayout()
        self.orderChanged.emit(list(self._order))
        return True

    # ----------------------------------------------------------- reorder
    def _reorder_to(self, drag_id: int, target: int) -> None:
        if drag_id not in self._order:
            return
        order = self._order
        order.remove(drag_id)
        order.insert(max(0, min(target, len(order))), drag_id)
        self._relayout()
        self.orderChanged.emit(list(order))

    def _move_before(self, src_id: int, dst_id: int) -> None:
        if (src_id == dst_id or src_id not in self._order
                or dst_id not in self._order):
            return
        order = self._order
        order.remove(src_id)
        order.insert(order.index(dst_id), src_id)
        self._relayout()
        self.orderChanged.emit(list(order))

    # ------------------------------------------------------------- layout
    def _card_box(self) -> tuple[int, int, int]:
        """(columns, card width, card height) for the current width.

        Cards fill the row: the column count comes from the minimum card
        width, then each card grows to use the whole row so there is no
        dead space next to the dashed border.
        """
        width = self.width()
        if width <= 1:
            width = 600
        avail = max(CARD_W, width - 2 * self.PAD)
        cols = max(1, (avail + self.GAP) // (CARD_W + self.GAP))
        card_w = (avail - (cols - 1) * self.GAP) // cols
        thumb_w = max(40, card_w - 2 * CARD_PAD)
        thumb_h = int(round(thumb_w * THUMB_H / THUMB_W))
        return cols, card_w, thumb_h + CARD_TEXT_H

    def _relayout(self) -> None:
        cols, card_w, card_h = self._card_box()
        self._cols = cols
        self._box = (cols, card_w, card_h)
        for i, item_id in enumerate(self._order):
            card = self._cards.get(item_id)
            if card is None:
                continue
            card.set_card_size(card_w, card_h)
            card.set_position(i + 1)
            card.set_selected(item_id in self._selected)
            self._layout.removeWidget(card)
            self._layout.addWidget(card, i // cols, i % cols,
                                   Qt.AlignmentFlag.AlignLeft
                                   | Qt.AlignmentFlag.AlignTop)
        # explicit minimum height: a QScrollArea derives its scroll
        # extent from qSmartMinSize(), and the layout's cached minimum
        # is stale right after reflowing, so tall grids get clipped
        # without this floor
        rows = (len(self._order) + cols - 1) // cols if self._order else 0
        content_h = rows * card_h + max(0, rows - 1) * self.GAP
        self.setMinimumSize(QSize(0, content_h + 2 * self.PAD))
        # the layout minimum changed: the hosting scroll area must
        # re-evaluate its scroll extent or tall grids get clipped
        self.layoutChanged.emit()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt naming
        super().resizeEvent(event)
        if self._card_box() != self._box:
            self._relayout()

    # --------------------------------------------------------- thumbnails
    def _enqueue_thumb(self, path) -> None:
        key = str(path)
        if key in self._thumb_cache or key in self._thumb_pending:
            return
        self._thumb_pending.add(key)
        QThreadPool.globalInstance().start(_ThumbJob(key, self._thumb_sig))

    def _on_thumb_ready(self, key: str, data: bytes) -> None:
        self._thumb_pending.discard(key)
        pm: Optional[QPixmap] = None
        if data:
            pm = QPixmap()
            if not pm.loadFromData(data):
                pm = None
        for item_id in self._order:
            item = self._items.get(item_id)
            if item is None or str(item["path"]) != key:
                continue
            card = self._cards.get(item_id)
            if card is None:
                continue
            if pm is None:
                card.mark_failed()
            else:
                card.set_thumb(pm)
        if pm is not None:
            self._thumb_cache[key] = pm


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

    SIZE = 24
    ICON = 18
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
        # QIcon.pixmap(w, h) already applies the display DPR; passing
        # device pixels doubled the logical size and clipped the glyph at
        # the right/bottom edges on scaled displays.
        pix = self._icon.pixmap(self.ICON, self.ICON)
        if self._hover:
            pix = _tinted(pix, "#FF7A1F")
        x = (self.width() - self.ICON) // 2
        y = (self.height() - self.ICON) // 2
        painter.drawPixmap(x, y, pix)
        painter.end()
