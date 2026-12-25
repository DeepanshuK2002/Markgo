# -*- mode: python ; coding: utf-8 -*-
"""Windows installer build: pyinstaller markgo_setup.spec

Embeds the fast-start onedir payload (built with markgo_onedir.spec) inside a
single self-contained ``MarkgoSetup.exe`` with a PySide6 setup wizard.
"""
a = Analysis(
    ["tools/installer_gui.py"],
    pathex=[],
    binaries=[],
    datas=[("installer_payload", "payload")],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "onnxruntime", "pymupdf", "pikepdf", "cv2"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="MarkgoSetup",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon="assets/icons/app.ico",
)
