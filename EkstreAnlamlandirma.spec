# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path
import ssl


runtime_distrust_bundle = Path(ssl.__file__).with_name('codex-rejected-cas.pem')
runtime_data = [(str(runtime_distrust_bundle), '.')] if runtime_distrust_bundle.is_file() else []

a = Analysis(
    ['app.py'],
    pathex=[],
    binaries=[],
    datas=runtime_data,
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['PySide6.QtOpenGL', 'PySide6.QtNetwork', 'numpy', 'pandas', 'lxml', 'PIL'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='EkstreAnlamlandirma',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='EkstreAnlamlandirma',
)
