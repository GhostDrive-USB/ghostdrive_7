# -*- mode: python ; coding: utf-8 -*-
# GhostDriveAgents daemon build (smaller than GhostDrive).
#
# Entry point is packaging/agents_launcher.py, which loads core/ from disk
# beside the application. core/ is never bundled. Hidden imports come from
# scanning core/Everything_else/agents/ and every core module it reaches.
import os
import sys

sys.path.insert(0, os.path.join(SPECPATH, 'packaging'))
import spec_helpers as H

should_strip = sys.platform.startswith('linux')

ghost_ico = os.path.join(SPECPATH, 'packaging', 'ghost.ico')
ghost_icns = os.path.join(SPECPATH, 'packaging', 'ghost.icns')

# The daemon does not use speech, plots, audio or the embedded browser.
HEAVY_GUI_ONLY = [
    'torch', 'whisper', 'scipy', 'pyqtgraph', 'sounddevice', 'numba', 'llvmlite',
    'tiktoken', 'PySide6.QtWebEngineCore', 'PySide6.QtWebEngineWidgets',
]

llama_binaries, llama_datas = H.llama_cpp_files()

scanned = H.scan_core_imports(SPECPATH, entry_dirs=[os.path.join('core', 'Everything_else', 'agents')])
leaked = [m for m in scanned if any(m == h or m.startswith(h + '.') for h in HEAVY_GUI_ONLY)]
if leaked:
    # An agent module imports something we exclude: fail loudly instead of
    # shipping a daemon that crashes when that code path runs.
    raise SystemExit(f'[spec] agent code imports excluded modules: {leaked}. '
                     f'Remove them from HEAVY_GUI_ONLY or from the agent code.')

hiddenimports = sorted(set(scanned + H.filter_importable(H.llama_cpp_hiddenimports())))

a = Analysis(
    [os.path.join('packaging', 'agents_launcher.py')],
    pathex=[SPECPATH],
    binaries=llama_binaries,
    datas=llama_datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['core', 'llama_cpp.server', 'matplotlib', 'tkinter', 'pytest'] + HEAVY_GUI_ONLY,
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='GhostDriveAgents',
    debug=False,
    bootloader_ignore_signals=False,
    strip=should_strip,
    upx=False,
    console=os.environ.get('GHOSTDRIVE_DEBUG') == '1',
    icon=ghost_ico if (not H.IS_MAC and os.path.exists(ghost_ico)) else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=should_strip,
    upx=False,
    name='GhostDriveAgents',
)

if H.IS_MAC:
    app = BUNDLE(
        coll,
        name='GhostDriveAgents.app',
        icon=ghost_icns if os.path.exists(ghost_icns) else None,
        bundle_identifier='com.ghostdrive.agents',
        info_plist=H.MAC_INFO_PLIST,
    )
