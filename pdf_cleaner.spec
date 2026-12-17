# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller build definition: pyinstaller pdf_cleaner.spec"""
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
    exclude_binaries=True,
    name="PDFCleaner",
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
    name="PDFCleaner",
)
