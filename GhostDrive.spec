# -*- mode: python ; coding: utf-8 -*-
# GhostDrive GUI build (the full application).
#
# core/ is NOT bundled. It ships as a folder beside the application and
# main.py loads it from disk with importlib. Hidden imports are generated
# by scanning core/ (packaging/spec_helpers.py), so a new import in core/
# is picked up automatically on the next build.
import os
import sys

sys.path.insert(0, os.path.join(SPECPATH, 'packaging'))
import spec_helpers as H
from PyInstaller.utils.hooks import collect_data_files

# Strip only on Linux. On Windows it breaks python3*.dll relocations; on
# macOS it invalidates code signatures of Qt/torch dylibs.
should_strip = sys.platform.startswith('linux')

# Release builds are windowed. Set GHOSTDRIVE_DEBUG=1 for a console build.
debug_build = os.environ.get('GHOSTDRIVE_DEBUG') == '1'

ghost_ico = os.path.join(SPECPATH, 'packaging', 'ghost.ico')
ghost_icns = os.path.join(SPECPATH, 'packaging', 'ghost.icns')

llama_binaries, llama_datas = H.llama_cpp_files()

datas = list(llama_datas)
datas += collect_data_files('whisper')   # mel_filters.npz, *.tiktoken

hiddenimports = sorted(set(
    H.scan_core_imports(SPECPATH)            # everything core/ imports
    + H.filter_importable(H.llama_cpp_hiddenimports())
    + H.filter_importable([
        'PySide6.QtWebEngineCore',
        'PySide6.QtWebEngineWidgets',
        'tiktoken_ext',
        'tiktoken_ext.openai_public',
    ])
))

a = Analysis(
    ['main.py'],
    pathex=[SPECPATH],
    binaries=llama_binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # Never collect core/ into the bundle (CI guards this too).
    excludes=['core', 'llama_cpp.server', 'matplotlib', 'tkinter', 'torch.tests', 'numpy.tests', 'pytest'],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='GhostDrive',
    debug=False,
    bootloader_ignore_signals=False,
    strip=should_strip,
    upx=False,
    console=debug_build,
    icon=ghost_ico if (not H.IS_MAC and os.path.exists(ghost_ico)) else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=should_strip,
    upx=False,
    name='GhostDrive',
)

if H.IS_MAC:
    app = BUNDLE(
        coll,
        name='GhostDrive.app',
        icon=ghost_icns if os.path.exists(ghost_icns) else None,
        bundle_identifier='com.ghostdrive.app',
        info_plist=H.MAC_INFO_PLIST,
    )
