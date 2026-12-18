# -*- mode: python ; coding: utf-8 -*-
# GhostDrive GUI build.
#
# core/ is NOT bundled. It ships as a folder beside the application
# (see README / packaging). main.py loads core/ from disk with importlib,
# so PyInstaller never analyzes it. Only third-party packages that core
# imports at runtime are listed below as hidden imports.
import os
import platform
import llama_cpp
import whisper
from PyInstaller.utils.hooks import collect_dynamic_libs

is_mac = platform.system() == 'Darwin'
is_windows = platform.system() == 'Windows'

# Do not strip relocation tables on Windows or it breaks python312.dll memory mapping
should_strip = not is_windows

# Release builds are windowed. Set GHOSTDRIVE_DEBUG=1 for a console build.
debug_build = os.environ.get('GHOSTDRIVE_DEBUG') == '1'

# Build-only icons live in packaging/ (not bundled as data).
ghost_ico = os.path.join('packaging', 'ghost.ico')
ghost_icns = os.path.join('packaging', 'ghost.icns')

bundled_datas = []

# Native runtime for llama.cpp and Whisper assets (third-party, not core).
llama_cpp_dir = os.path.dirname(llama_cpp.__file__)
bundled_datas.append((llama_cpp_dir, 'llama_cpp'))

whisper_dir = os.path.dirname(whisper.__file__)
bundled_datas.append((whisper_dir, 'whisper'))

bundled_binaries = collect_dynamic_libs('llama_cpp')

a = Analysis(
    ['main.py'],
    pathex=['.'],
    binaries=bundled_binaries,
    datas=bundled_datas,
    hiddenimports=[
        # Third-party packages imported by core/ at runtime (core is analyzed from disk).
        'llama_cpp',
        'llama_cpp.llama_cpp',
        'whisper',
        'torch',
        'numpy',
        'scipy',
        'sounddevice',
        'pyqtgraph',
        'cryptography',
        'cryptography.fernet',
        'psutil',
        'requests',
        'bs4',
        'pypdf',
        'docx',
        'yaml',
        'sqlite3',
        'tqdm',
        'PySide6.QtCore',
        'PySide6.QtGui',
        'PySide6.QtWidgets',
        'PySide6.QtWebEngineCore',
        'PySide6.QtWebEngineWidgets',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # Never collect core/ or the agent launcher's core copy into this bundle.
    excludes=['core', 'matplotlib', 'tkinter.test', 'unit_test', 'torch.tests', 'numpy.tests'],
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
    icon=ghost_ico if (not is_mac and os.path.exists(ghost_ico)) else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=should_strip,
    upx=False,
    name='GhostDrive',
)

if is_mac:
    app = BUNDLE(
        coll,
        name='GhostDrive.app',
        icon=ghost_icns if os.path.exists(ghost_icns) else None,
        bundle_identifier='com.ghostdrive.app',
        info_plist={
            'NSHighResolutionCapable': 'True',
            'LSBackgroundOnly': 'False',
            'LSMinimumSystemVersion': os.environ.get('MACOSX_DEPLOYMENT_TARGET', '11.0'),
        },
    )
