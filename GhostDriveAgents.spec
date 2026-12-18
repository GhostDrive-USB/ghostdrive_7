# -*- mode: python ; coding: utf-8 -*-
# GhostDriveAgents daemon build.
#
# Entry point is packaging/agents_launcher.py, which loads core/ from disk
# beside the application. core/ is never bundled.
import os
import platform
import llama_cpp
from PyInstaller.utils.hooks import collect_dynamic_libs

is_mac = platform.system() == 'Darwin'
is_windows = platform.system() == 'Windows'

should_strip = not is_windows

ghost_ico = os.path.join('packaging', 'ghost.ico')
ghost_icns = os.path.join('packaging', 'ghost.icns')

llama_cpp_dir = os.path.dirname(llama_cpp.__file__)
bundled_datas = [(llama_cpp_dir, 'llama_cpp')]

bundled_binaries = collect_dynamic_libs('llama_cpp')

a = Analysis(
    ['packaging/agents_launcher.py'],
    pathex=['.'],
    binaries=bundled_binaries,
    datas=bundled_datas,
    hiddenimports=[
        # Third-party packages imported by core/ agent code at runtime.
        'llama_cpp',
        'llama_cpp.llama_cpp',
        'cryptography',
        'cryptography.fernet',
        'psutil',
        'requests',
        'bs4',          # web_search, web_reader, market_* tools
        'pypdf',        # document_reader_tool (imported inside a function)
        'docx',         # document_reader_tool (imported inside a function)
        'yaml',
        'sqlite3',
        'json',
        'PySide6.QtCore',
        'PySide6.QtGui',
        'PySide6.QtWidgets',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['core', 'matplotlib', 'tkinter.test', 'unit_test', 'pyqtgraph', 'torch.tests', 'numpy.tests'],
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
    console=False,
    icon=ghost_ico if (not is_mac and os.path.exists(ghost_ico)) else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=should_strip,
    upx=False,
    name='GhostDriveAgents',
)

if is_mac:
    app = BUNDLE(
        coll,
        name='GhostDriveAgents.app',
        icon=ghost_icns if os.path.exists(ghost_icns) else None,
        bundle_identifier='com.ghostdrive.agents',
        info_plist={
            'NSHighResolutionCapable': 'True',
            'LSBackgroundOnly': 'False',
            'LSMinimumSystemVersion': os.environ.get('MACOSX_DEPLOYMENT_TARGET', '11.0'),
        },
    )
