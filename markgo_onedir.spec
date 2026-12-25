# -*- mode: python ; coding: utf-8 -*-
"""Fast-start onedir build used as the payload of the Markgo installer.

Build: pyinstaller markgo_onedir.spec --distpath installer_payload --workpath build_onedir
The installed app runs straight from its folder (no per-launch extraction),
so it opens noticeably faster than the single-file portable executable.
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
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="Markgo",
)
