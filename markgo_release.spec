# -*- mode: python ; coding: utf-8 -*-
"""Single-file release build: pyinstaller markgo_release.spec

Produces ``Markgo.exe`` - one portable executable that runs on Windows
without Python or any other dependency installed.
"""
from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs

hiddenimports = ["pikepdf", "cv2", "fitz", "pymupdf", "PySide6.QtSvg"]

datas = collect_data_files("pymupdf") + [("assets", "assets")]
binaries = collect_dynamic_libs("pikepdf") + collect_dynamic_libs("cv2")

a = Analysis(
    ["app.py"],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "onnxruntime"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="Markgo",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon="assets/icons/app.ico",
)
