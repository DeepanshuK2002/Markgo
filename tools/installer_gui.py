"""Markgo Windows installer (PySide6, offline).

Two modes:
  * ``installer_gui.py``            - guided installer UI
  * ``installer_gui.py --uninstall`` - remove the installed files/shortcuts

When frozen with ``markgo_setup.spec`` the onedir app payload from
``markgo_onedir.spec`` is embedded in ``payload/`` inside the onefile exe.
Installation simply copies that folder into ``%LOCALAPPDATA%\\Markgo`` so
every launch starts directly from disk without single-file extraction.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from PySide6.QtCore import QObject, QSize, Qt, QThread, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QDialog, QFileDialog, QFrame, QHBoxLayout,
    QLabel, QProgressBar, QPushButton, QVBoxLayout, QWidget,
)

APP = "Markgo"
VERSION = "0.07"
ACCENT = "#EB5B00"
RED = "#D32F2F"
REG_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\Markgo"


def default_install_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / APP


def payload_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent)) / "payload"
    return Path(__file__).resolve().parents[1] / "installer_payload"


def _icon() -> QIcon:
    root = payload_root()
    for cand in (root / "Markgo.exe", root / "assets" / "icons" / "app.ico"):
        if cand.exists():
            return QIcon(str(cand))
    return QIcon()


def _shortcut(path: Path, target: Path, icon: Path) -> None:
    """Create a Windows .lnk via the built-in WScript.Shell COM object."""
    ps = (
        "$s=(New-Object -ComObject WScript.Shell).CreateShortcut('%s');"
        "$s.TargetPath='%s';$s.WorkingDirectory='%s';"
        "$s.IconLocation='%s,0';$s.Description='Markgo - offline PDF watermark remover';"
        "$s.Save()" % (str(path).replace("'", "''"),
                       str(target).replace("'", "''"),
                       str(target.parent).replace("'", "''"),
                       str(icon).replace("'", "''"))
    )
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive",
                    "-Command", ps], capture_output=True, text=True)


def _start_menu_path() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(base) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / APP


def create_shortcuts(install_dir: Path, desktop: bool) -> None:
    exe = install_dir / "Markgo.exe"
    if not exe.exists():
        return
    start = _start_menu_path()
    start.mkdir(parents=True, exist_ok=True)
    _shortcut(start / "Markgo.lnk", exe, exe)
    if desktop:
        desk = Path(os.environ.get("USERPROFILE") or Path.home()) / "Desktop"
        if desk.exists():
            _shortcut(desk / "Markgo.lnk", exe, exe)


def register_uninstall(install_dir: Path) -> None:
    try:
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, REG_KEY) as key:
            winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, APP)
            winreg.SetValueEx(key, "DisplayVersion", 0, winreg.REG_SZ, VERSION)
            winreg.SetValueEx(key, "Publisher", 0, winreg.REG_SZ, "Markgo")
            winreg.SetValueEx(key, "InstallLocation", 0, winreg.REG_SZ,
                              str(install_dir))
            winreg.SetValueEx(key, "UninstallString", 0, winreg.REG_SZ,
                              '"%s" --uninstall' % sys.executable)
            winreg.SetValueEx(key, "NoModify", 0, winreg.REG_DWORD, 1)
            winreg.SetValueEx(key, "NoRepair", 0, winreg.REG_DWORD, 1)
            icon = install_dir / "Markgo.exe"
            if icon.exists():
                winreg.SetValueEx(key, "DisplayIcon", 0, winreg.REG_SZ,
                                  str(icon))
    except Exception:
        pass


def unregister_uninstall() -> None:
    try:
        import winreg
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, REG_KEY)
    except Exception:
        pass


def uninstall(install_dir: Path) -> None:
    for link in (_start_menu_path() / "Markgo.lnk",
                 Path(os.environ.get("USERPROFILE") or Path.home())
                 / "Desktop" / "Markgo.lnk"):
        try:
            link.unlink()
        except OSError:
            pass
    try:
        shutil.rmtree(install_dir)
    except OSError:
        pass
    unregister_uninstall()


class _CopyWorker(QObject):
    progress = Signal(int)
    failed = Signal(str)
    done = Signal()

    def __init__(self, src: Path, dst: Path, desktop: bool):
        super().__init__()
        self._src, self._dst, self._desktop = src, dst, desktop

    def run(self) -> None:
        try:
            if not (self._src / "Markgo.exe").exists():
                raise FileNotFoundError(
                    "Installer payload is missing (Markgo.exe not found).")
            files = [p for p in self._src.rglob("*") if p.is_file()]
            total = sum(p.stat().st_size for p in files) or 1
            done_bytes = 0
            self._dst.mkdir(parents=True, exist_ok=True)
            for src in files:
                rel = src.relative_to(self._src)
                dst = self._dst / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                # skip unchanged files on reinstall for a faster upgrade
                if (dst.exists() and dst.stat().st_size == src.stat().st_size
                        and dst.stat().st_mtime >= src.stat().st_mtime):
                    done_bytes += src.stat().st_size
                    self.progress.emit(int(done_bytes * 100 / total))
                    continue
                shutil.copy2(src, dst)
                done_bytes += src.stat().st_size
                self.progress.emit(int(done_bytes * 100 / total))
            create_shortcuts(self._dst, self._desktop)
            register_uninstall(self._dst)
            self.done.emit()
        except Exception as exc:
            self.failed.emit(str(exc))


class _InstallerDialog(QDialog):
    def __init__(self, payload: Path, install_dir: Path):
        super().__init__()
        self._payload = payload
        self._install_dir = install_dir
        self._thread: QThread | None = None
        self.setWindowTitle("Markgo Setup")
        self.setWindowFlags(Qt.WindowType.Dialog
                            | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedSize(520, 470)
        self.setStyleSheet("""
            QDialog { background: transparent; }
            QFrame#card {
                background: #161618; border: 1px solid #303034;
                border-radius: 16px;
            }
            QLabel { color: #F4F4F5; font-family: 'Segoe UI'; }
            QLabel#title { font-size: 26px; font-weight: 700; }
            QLabel#sub { color: #A1A1AA; font-size: 12px; }
            QLabel#section { color: #A1A1AA; font-size: 11px; font-weight: 600; }
            QLabel#path {
                background: #212124; border: 1px solid #303034;
                border-radius: 8px; padding: 9px 11px; font-size: 12px;
            }
            QPushButton {
                background: #2A2A2E; color: #F4F4F5; border: 1px solid #3A3A40;
                border-radius: 8px; padding: 9px 14px; font-size: 13px;
                font-weight: 600;
            }
            QPushButton:hover { border-color: #EB5B00; }
            QPushButton#primary {
                background: #D32F2F; color: #FFFFFF; border: none;
                font-size: 14px; padding: 11px 18px;
            }
            QPushButton#primary:hover { background: #EB5B00; }
            QPushButton#accent {
                background: #EB5B00; color: #FFFFFF; border: none;
                font-size: 14px; padding: 11px 18px;
            }
            QPushButton#accent:hover { background: #FF6A10; }
            QCheckBox { color: #D4D4D8; font-size: 12px; spacing: 8px; }
            QCheckBox::indicator {
                width: 16px; height: 16px; border-radius: 4px;
                border: 1px solid #52525B; background: #212124;
            }
            QCheckBox::indicator:checked {
                background: #EB5B00; border-color: #EB5B00;
            }
            QProgressBar {
                background: #212124; border: none; border-radius: 5px;
                height: 8px; text-align: center; color: transparent;
            }
            QProgressBar::chunk { background: #EB5B00; border-radius: 5px; }
        """)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        card = QFrame()
        card.setObjectName("card")
        outer.addWidget(card)
        self._layout = QVBoxLayout(card)
        self._layout.setContentsMargins(30, 26, 30, 26)
        self._layout.setSpacing(12)
        self._build_welcome()

    def _header(self) -> None:
        row = QHBoxLayout()
        logo = QLabel()
        ico = _icon()
        if not ico.isNull():
            logo.setPixmap(ico.pixmap(QSize(44, 44)))
        row.addWidget(logo)
        row.addSpacing(12)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        title = QLabel("Markgo")
        title.setObjectName("title")
        texts.addWidget(title)
        sub = QLabel(f"Version {VERSION}  ·  Offline PDF tools for Windows")
        sub.setObjectName("sub")
        texts.addWidget(sub)
        row.addLayout(texts, 1)
        self._layout.addLayout(row)

    def _clear(self) -> None:
        while self._layout.count():
            item = self._layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
            lay = item.layout()
            if lay is not None:
                while lay.count():
                    sub = lay.takeAt(0)
                    sw = sub.widget()
                    if sw is not None:
                        sw.deleteLater()
                lay.deleteLater()

    def _build_welcome(self) -> None:
        self._clear()
        self._header()
        intro = QLabel(
            "Remove watermarks and merge PDFs completely offline.\n"
            "Your files never leave this computer.")
        intro.setObjectName("sub")
        intro.setWordWrap(True)
        self._layout.addSpacing(4)
        self._layout.addWidget(intro)

        self._layout.addWidget(QLabel("INSTALL LOCATION"))
        loc_row = QHBoxLayout()
        loc_row.setSpacing(8)
        self.path_label = QLabel(str(self._install_dir))
        self.path_label.setObjectName("path")
        self.path_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse)
        loc_row.addWidget(self.path_label, 1)
        browse = QPushButton("Browse")
        browse.clicked.connect(self._browse)
        loc_row.addWidget(browse)
        self._layout.addLayout(loc_row)

        self.desktop_check = QCheckBox("Create a desktop shortcut")
        self.desktop_check.setChecked(True)
        self._layout.addWidget(self.desktop_check)

        self._layout.addStretch(1)
        bar = QHBoxLayout()
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.close)
        bar.addWidget(cancel)
        bar.addStretch(1)
        install = QPushButton("Install Markgo")
        install.setObjectName("primary")
        install.clicked.connect(self._start_install)
        bar.addWidget(install)
        self._layout.addLayout(bar)

    def _browse(self) -> None:
        chosen = QFileDialog.getExistingDirectory(
            self, "Choose install folder", str(self._install_dir))
        if chosen:
            self._install_dir = Path(chosen) / APP
            self.path_label.setText(str(self._install_dir))

    def _start_install(self) -> None:
        self._clear()
        self._header()
        self.status = QLabel("Installing Markgo…")
        self.status.setObjectName("sub")
        self._layout.addSpacing(20)
        self._layout.addWidget(self.status)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self._layout.addWidget(self.progress)
        self.detail = QLabel("Copying application files")
        self.detail.setObjectName("sub")
        self._layout.addWidget(self.detail)
        self._layout.addStretch(1)

        self._thread = QThread()
        self._worker = _CopyWorker(self._payload, self._install_dir,
                                   self.desktop_check.isChecked())
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.progress.connect(self.progress.setValue)
        self._worker.failed.connect(self._install_failed)
        self._worker.done.connect(self._install_done)
        self._worker.done.connect(self._thread.quit)
        self._worker.failed.connect(self._thread.quit)
        self._thread.start()

    def _install_failed(self, message: str) -> None:
        self._clear()
        self._header()
        err = QLabel(f"Installation failed:\n{message}")
        err.setObjectName("sub")
        err.setWordWrap(True)
        self._layout.addWidget(err)
        self._layout.addStretch(1)
        back = QPushButton("Back")
        back.clicked.connect(self._build_welcome)
        self._layout.addWidget(back)

    def _install_done(self) -> None:
        self._clear()
        self._header()
        done = QLabel("Markgo is ready.")
        done.setStyleSheet("font-size: 18px; font-weight: 700;")
        self._layout.addSpacing(10)
        self._layout.addWidget(done)
        loc = QLabel(str(self._install_dir / "Markgo.exe"))
        loc.setObjectName("path")
        loc.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._layout.addWidget(loc)
        self._layout.addStretch(1)
        bar = QHBoxLayout()
        launch = QPushButton("Launch Markgo")
        launch.setObjectName("accent")
        launch.clicked.connect(self._launch)
        bar.addWidget(launch)
        bar.addStretch(1)
        finish = QPushButton("Finish")
        finish.clicked.connect(self.close)
        bar.addWidget(finish)
        self._layout.addLayout(bar)

    def _launch(self) -> None:
        exe = self._install_dir / "Markgo.exe"
        if exe.exists():
            subprocess.Popen([str(exe)], cwd=str(self._install_dir))
        self.close()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--uninstall", action="store_true")
    parser.add_argument("--install-dir", default=str(default_install_dir()))
    parser.add_argument("--payload", default=None)
    args = parser.parse_args()
    install_dir = Path(args.install_dir)
    if args.uninstall:
        uninstall(install_dir)
        return 0
    src = Path(args.payload) if args.payload else payload_root()
    app = QApplication(sys.argv)
    app.setApplicationName(APP)
    dialog = _InstallerDialog(src, install_dir)
    dialog.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
