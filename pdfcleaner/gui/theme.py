"""Vercel Geist design system for the Qt app.

Tokens follow Vercel's Geist design language (https://vercel.com/geist):
Geist Sans for prose and Geist Mono for technical values, a monochrome
neutral palette on a black canvas, restrained 6/8 px radii, 1 px borders,
and one brand accent used sparingly for interaction.
Qt cannot render web effects, so the language is applied with flat surfaces
and hairlines.
"""
from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QEasingCurve, QSize
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QPalette

# --------------------------------------------------------------------------
# Tokens
# --------------------------------------------------------------------------

TYPE = {
    "header": 34,
    "large-title": 26,
    "title-1": 22,
    "title-2": 17,
    "title-3": 15,
    "body": 13,
    "callout": 12,
    "subhead": 11,
    "caption": 10,
}

# Motion: Geist keeps transitions short and functional.
MOTION = {
    "duration": 200,
    "duration_fast": 120,
    "easing": QEasingCurve.Type.OutCubic,
    "spring": QEasingCurve.Type.OutBack,
}

# Spacing scale (4 px base).
SPACE = {"1": 4, "2": 8, "3": 12, "4": 16, "6": 24, "8": 32}

_LIGHT = {
    "page": "#FFFFFF",
    "panel": "#FAFAFA",
    "sidebar": "#F4F4F5",
    "elevated": "#FFFFFF",
    "primary": "#111111",
    "secondary": "#52525B",
    "tertiary": "#71717A",
    "quaternary": "#E4E4E7",     # default border
    "quinary": "#F4F4F5",        # component background
    "hover": "#F4F4F5",
    "active": "#E4E4E7",
    "border": "#E4E4E7",
    "separator": "#EFEFF1",
    "borderSubtle": "rgba(0,0,0,0.08)",
    "key": "#EB5B00",
    "keyHover": "#FF6A10",
    "keyPressed": "#C94D00",
    "keyTint": "rgba(235,91,0,0.08)",
    "focus": "#EB5B00",
    "green": "#107D32",
    "red": "#D32F2F",
    "amber": "#A35200",
    "blue": "#0060DC",
    "tooltipBg": "#111111",
    "tooltipFg": "#FAFAFA",
    "disabledBg": "#F4F4F5",
    "disabledFg": "#A1A1AA",
}

_DARK = {
    "page": "#000000",
    "panel": "#161618",
    "sidebar": "#1F1F1F",
    "elevated": "#212124",
    "primary": "#FFFFFF",
    "secondary": "#818181",
    "tertiary": "#5E5E61",
    "quaternary": "#2C2C2F",    # default border
    "quinary": "#161618",       # component background
    "hover": "#2C2C2F",
    "active": "#353538",
    "border": "#2C2C2F",
    "separator": "#212124",
    "borderSubtle": "rgba(255,255,255,0.08)",
    "key": "#EB5B00",           # Markgo accent (from the logo)
    "keyHover": "#FF6A10",
    "keyPressed": "#C94D00",
    "keyTint": "rgba(235,91,0,0.12)",
    "focus": "#EB5B00",
    "green": "#3EE97F",
    "red": "#FF6363",
    "amber": "#FFB224",
    "blue": "#52AEFF",
    "tooltipBg": "#212124",
    "tooltipFg": "#FFFFFF",
    "disabledBg": "#161618",
    "disabledFg": "#5E5E61",
}


def palette(dark: bool = False) -> dict:
    return dict(_DARK if dark else _LIGHT)


_CURRENT_DARK = True


def set_dark(dark: bool) -> None:
    """Remember the active scheme so custom-painted widgets can follow it."""
    global _CURRENT_DARK
    _CURRENT_DARK = bool(dark)


def is_dark() -> bool:
    return _CURRENT_DARK


def current_palette() -> dict:
    return palette(_CURRENT_DARK)


# --------------------------------------------------------------------------
# Fonts
# --------------------------------------------------------------------------

_FONT_FAMILY: str | None = None
_MONO_FAMILY: str | None = None


def asset_path(*parts: str) -> Path:
    """Locate a bundled asset both in the source tree and in the frozen app."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
    return base.joinpath(*parts)


def app_icon() -> QIcon:
    """Application icon from PNG frames.

    The frozen app does not always ship Qt's ICO image plugin, so the
    multi-size PNG frames are used instead (PNG is built into Qt).
    """
    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        path = asset_path("assets", "icons", f"app-{size}.png")
        if path.exists():
            icon.addFile(str(path), QSize(size, size))
    if icon.isNull():
        fallback = asset_path("assets", "icons", "app.png")
        if fallback.exists():
            icon.addFile(str(fallback))
    return icon


def _register_font(name: str) -> str | None:
    font_file = asset_path("assets", "fonts", name)
    if not font_file.exists():
        return None
    font_id = QFontDatabase.addApplicationFont(str(font_file))
    families = QFontDatabase.applicationFontFamilies(font_id) if font_id >= 0 else []
    return families[0] if families else None


def load_fonts() -> str:
    """Register Geist Sans (DM Sans fallback) and return the family name."""
    global _FONT_FAMILY
    if _FONT_FAMILY:
        return _FONT_FAMILY
    _FONT_FAMILY = (_register_font("Geist-Variable.ttf")
                    or _register_font("DMSans-Variable.ttf")
                    or "Segoe UI")
    return _FONT_FAMILY


def mono_family() -> str:
    """Register Geist Mono (Consolas fallback) and return the family name."""
    global _MONO_FAMILY
    load_fonts()
    if _MONO_FAMILY is None:
        _MONO_FAMILY = _register_font("GeistMono-Variable.ttf") or "Consolas"
    return _MONO_FAMILY


def base_font(dark: bool = False) -> QFont:
    font = QFont(load_fonts())
    font.setPixelSize(TYPE["body"])
    return font


def title_font(size: int, weight: QFont.Weight = QFont.Weight.Bold) -> QFont:
    font = QFont(load_fonts())
    font.setPixelSize(size)
    font.setWeight(weight)
    return font


def mono_font(size: int = TYPE["callout"],
              weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    font = QFont(mono_family())
    font.setPixelSize(size)
    font.setWeight(weight)
    return font


# --------------------------------------------------------------------------
# Stylesheet
# --------------------------------------------------------------------------

def stylesheet(dark: bool = False) -> str:
    p = palette(dark)
    family = load_fonts()
    mono = mono_family()
    check_icon = asset_path(
        "assets", "icons", "check.svg" if dark else "check_dark.svg").as_posix()
    return f"""
    QWidget {{
        color: {p['primary']};
        font-family: "{family}";
        font-size: {TYPE['body']}px;
    }}
    QMainWindow {{ background: transparent; }}
    QDialog, #pageRoot {{ background: {p['page']}; }}
    QWidget#pageRoot[maxed="false"] {{
        border: 1px solid {p['border']};
        border-radius: 10px;
    }}
    QWidget#pageRoot[maxed="true"] {{
        border: 1px solid {p['border']};
        border-radius: 0px;
    }}
    QScrollArea, QScrollArea > QWidget > QWidget {{
        background: transparent;
        border: none;
    }}

    /* ---- title bar ------------------------------------------------------ */
    QWidget#titleBar {{ background: transparent; }}
    QLabel#appName {{
        font-size: 13px;
        font-weight: 600;
    }}
    QLabel#docName {{
        color: {p['secondary']};
        font-size: {TYPE['callout']}px;
    }}
    QLabel#docName[status="true"] {{
        color: {p['primary']};
        font-weight: 500;
    }}
    QFrame#vsep {{
        background: {p['border']};
        border: none;
        min-width: 1px; max-width: 1px;
    }}
    QFrame#sep {{
        background: {p['separator']};
        border: none;
        max-height: 1px;
        min-height: 1px;
    }}
    QToolButton#chromeBtn {{
        background: transparent;
        border: 1px solid transparent;
        border-radius: 8px;
        padding: 0;
    }}
    QToolButton#chromeBtn:hover {{ background: transparent; }}
    QToolButton#chromeBtn:focus {{ border: 1px solid transparent; }}
    QToolButton#chromeBtn:pressed {{ border: 1px solid {p['focus']}; }}
    QToolButton#chromeBtn::menu-indicator {{ width: 0; height: 0; }}

    /* ---- sidebar -------------------------------------------------------- */
    QWidget#sidePanel {{
        background: {p['sidebar']};
        border-bottom-right-radius: 9px;
    }}
    QWidget#sidePanel[maxed="true"] {{
        background: {p['sidebar']};
        border-bottom-right-radius: 0px;
    }}
    QLabel#dropTitle {{
        font-size: 16px;
        font-weight: 500;
    }}
    QFrame#dropHeader {{
        background: transparent;
        border: none;
    }}
    QLabel#sideWarning {{
        color: {p['amber']};
        font-size: 13px;
        font-weight: 500;
    }}
    QLabel#aboutTitle {{
        font-size: 20px;
        font-weight: 600;
    }}
    QLabel#popupTitle {{
        font-size: {TYPE['body']}px;
        font-weight: 600;
    }}
    QPushButton#popupClose {{
        background: transparent;
        border: none;
        padding: 0;
    }}
    QPushButton#popupClose:hover {{
        background: {p['hover']};
        border-radius: 5px;
    }}
    QPushButton#popupZoomBtn {{
        background: {p['quinary']};
        border: 1px solid {p['border']};
        border-radius: 5px;
        color: {p['primary']};
        font-size: 12px;
        font-weight: 600;
        padding: 0;
    }}
    QPushButton#popupZoomBtn:hover {{
        background: {p['hover']};
        border-color: {p['focus']};
    }}
    QLabel#popupZoomLabel {{
        color: {p['primary']};
        font-size: {TYPE['callout']}px;
        font-weight: 600;
    }}
    QPushButton#dangerButton {{
        background: {p['red']};
        color: {p['page']};
        border: 1px solid {p['red']};
    }}
    QPushButton#dangerButton:hover {{
        border-color: {p['primary']};
    }}
    QLabel#infoKey {{
        color: {p['tertiary']};
        font-size: {TYPE['callout']}px;
    }}
    QLabel#infoValue {{
        color: {p['primary']};
        font-size: {TYPE['callout']}px;
    }}
    QPushButton#infoDots {{
        background: transparent;
        border: none;
        color: {p['secondary']};
        font-size: 14px;
        padding: 0;
    }}
    QPushButton#infoDots:hover {{ color: {p['primary']}; }}
    QLineEdit#infoEditor {{
        background: {p['quinary']};
        border: 1px solid {p['focus']};
        border-radius: 5px;
        padding: 3px 6px;
        font-size: {TYPE['callout']}px;
    }}
    QLabel#mergeOutputLabel {{
        color: {p['secondary']};
        font-size: {TYPE['callout']}px;
        font-weight: 500;
    }}
    QLineEdit#mergeNameEdit {{
        background: {p['quinary']};
        border: 1px solid {p['border']};
        border-radius: 8px;
        padding: 7px 10px;
        font-size: {TYPE['body']}px;
    }}
    QLineEdit#mergeNameEdit:focus {{
        border: 1px solid {p['key']};
        background: {p['secondary_bg'] if 'secondary_bg' in p else p['quinary']};
    }}
    QFrame#mergePdfCard {{
        background: {p['quinary']};
        border: 1px solid {p['border']};
        border-radius: 10px;
    }}
    QFrame#mergePdfCard:hover {{
        background: {p['hover']};
        border: 1px solid {p['quaternary']};
    }}
    QFrame#mergePdfCard[dropTarget="true"] {{
        background: {p['keyTint']};
        border: 1px dashed {p['key']};
    }}
    QFrame#mergePdfCard[selected="true"] {{
        background: {p['keyTint']};
        border: 1px solid {p['key']};
    }}
    QLabel#mergeCardName {{
        color: {p['primary']};
        font-size: {TYPE['callout']}px;
        font-weight: 500;
        background: transparent;
        border: none;
    }}
    QLabel#mergeCardMeta {{
        color: {p['tertiary']};
        font-size: {TYPE['subhead']}px;
        background: transparent;
        border: none;
    }}
    QPushButton#mergeCardClose {{
        background: transparent;
        border: none;
        border-radius: 9px;
        color: {p['tertiary']};
        font-size: 13px;
        font-weight: 600;
        padding: 0;
    }}
    QPushButton#mergeCardClose:hover {{
        background: {p['active']};
        color: {p['red']};
    }}
    QPushButton#mergeCardDots {{
        background: rgba(255, 255, 255, 0.92);
        border: none;
        border-radius: 5px;
        padding: 0;
    }}
    QPushButton#mergeCardDots:hover {{
        background: #FFFFFF;
        border: none;
    }}
    QLabel#mergeCardPos {{
        color: {p['key']};
        font-size: {TYPE['subhead']}px;
        font-weight: 600;
        background: transparent;
        border: none;
    }}
    QLabel#hint {{
        color: {p['tertiary']};
        font-size: {TYPE['callout']}px;
    }}
    QPushButton#addPdfs3d {{
        background: transparent;
        border: none;
        padding: 0;
    }}

    QFrame#bottomBar {{ border-top: 1px solid {p['separator']}; }}

    /* ---- buttons --------------------------------------------------------- */
    QPushButton {{
        background: {p['quinary']};
        color: {p['primary']};
        border: 1px solid {p['border']};
        border-radius: 6px;
        padding: 7px 12px;
        font-weight: 500;
        font-size: {TYPE['body']}px;
    }}
    QPushButton:hover {{
        background: {p['hover']};
        border-color: {p['tertiary']};
    }}
    QPushButton:pressed {{ background: {p['active']}; }}
    QPushButton:focus {{ border: 1px solid {p['focus']}; }}
    QPushButton:disabled {{
        background: {p['disabledBg']};
        color: {p['disabledFg']};
        border-color: {p['separator']};
    }}
    QToolButton {{
        background: transparent;
        color: {p['primary']};
        border: 1px solid transparent;
        border-radius: 6px;
        padding: 5px;
    }}
    QToolButton:hover {{ background: {p['hover']}; }}
    QToolButton:focus {{ border: 1px solid {p['focus']}; }}

    QToolButton#dividerBtn {{
        background: transparent;
        border: none;
        border-radius: 6px;
        padding: 0;
    }}
    QToolButton#dividerBtn:hover {{ background: transparent; }}
    QToolButton#dividerBtn:focus {{ border: 1px solid {p['focus']}; }}

    QToolButton#shiftBtn {{
        background: transparent;
        border: 1px solid transparent;
        border-radius: 8px;
        padding: 5px;
    }}
    QToolButton#shiftBtn:hover {{
        background: {p['hover']};
        border: 1px solid {p['border']};
        border-radius: 14px;
        padding: 2px;
    }}
    QToolButton#shiftBtn:focus {{ border: 1px solid {p['focus']}; }}
    QToolButton#shiftBtn:disabled {{ background: transparent; }}

    QMenu {{
        background: {p['elevated']};
        border: 1px solid {p['border']};
        border-radius: 10px;
        padding: 4px;
    }}
    QMenu::item {{
        padding: 6px 18px 6px 10px;
        border-radius: 4px;
        color: {p['primary']};
        font-size: {TYPE['body']}px;
    }}
    QMenu::item:selected {{ background: {p['hover']}; }}
    QMenu::item:disabled {{ color: {p['tertiary']}; }}
    QMenu::indicator {{
        width: 14px;
        height: 14px;
        margin-left: 6px;
    }}
    QMenu::indicator:checked {{
        image: url("{check_icon}");
    }}
    /* main settings menu: no indicator column, text sits at the left */
    QMenu#settingsMenu::indicator {{
        width: 0px;
        margin: 0px;
    }}
    QMenu::separator {{
        height: 1px;
        background: {p['active']};
        margin: 4px 8px;
    }}

    QToolTip {{
        background-color: {p['page']};
        color: {p['primary']};
        border: 1px solid {p['border']};
        border-radius: 6px;
        padding: 8px 10px;
        font-size: {TYPE['callout']}px;
    }}

    /* ---- overlays -------------------------------------------------------- */
    QLabel#zoomBadge {{
        background: {p['elevated']};
        border: 1px solid {p['border']};
        color: {p['secondary']};
        border-radius: 4px;
        font-family: "{mono}";
        font-size: {TYPE['caption']}px;
        font-weight: 500;
    }}

    /* ---- progress -------------------------------------------------------- */
    QProgressBar {{
        background: {p['separator']};
        border: none;
        border-radius: 0;
        min-height: 2px;
        max-height: 2px;
        text-align: center;
        color: transparent;
    }}
    QProgressBar::chunk {{ background: {p['primary']}; }}

    /* ---- misc ------------------------------------------------------------ */
    QSplitter::handle {{ background: transparent; }}
    QToolTip {{
        background: {p['tooltipBg']};
        color: {p['tooltipFg']};
        border: 1px solid {p['border']};
        padding: 6px 8px;
        font-family: "{family}";
        font-size: {TYPE['callout']}px;
    }}
    QScrollBar:vertical {{
        background: transparent; width: 10px; margin: 2px;
    }}
    QScrollBar::handle:vertical {{
        background: {p['quaternary']};
        border-radius: 5px; min-height: 24px;
    }}
    QScrollBar::handle:vertical:hover {{ background: {p['tertiary']}; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
    QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
    QScrollBar:horizontal {{
        background: transparent; height: 10px; margin: 2px;
    }}
    QScrollBar::handle:horizontal {{
        background: {p['quaternary']};
        border-radius: 5px; min-width: 24px;
    }}
    QScrollBar::handle:horizontal:hover {{ background: {p['tertiary']}; }}
    """


def qt_palette(dark: bool = False) -> QPalette:
    """Native palette so non-styled widgets (menus, check marks) follow the theme."""
    p = palette(dark)
    pal = QPalette()
    pal.setColor(QPalette.ColorRole.Window, QColor(p["page"]))
    pal.setColor(QPalette.ColorRole.WindowText, QColor(p["primary"]))
    pal.setColor(QPalette.ColorRole.Base, QColor(p["panel"]))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor(p["quinary"]))
    pal.setColor(QPalette.ColorRole.Text, QColor(p["primary"]))
    pal.setColor(QPalette.ColorRole.Button, QColor(p["page"]))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor(p["primary"]))
    pal.setColor(QPalette.ColorRole.Highlight, QColor(p["key"]))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#FFFFFF"))
    pal.setColor(QPalette.ColorRole.ToolTipBase, QColor(p["tooltipBg"]))
    pal.setColor(QPalette.ColorRole.ToolTipText, QColor(p["tooltipFg"]))
    pal.setColor(QPalette.ColorRole.PlaceholderText, QColor(p["tertiary"]))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor(p["disabledFg"]))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, QColor(p["disabledFg"]))
    return pal
