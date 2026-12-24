# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller spec file for Inking Detection System
- One-dir distribution
- Model (my_model.pt) included
- No console window
- Windows GUI application
"""

block_cipher = None

a = Analysis(
    ['Inking_Detection_1.py'],
    pathex=[],
    binaries=[],
    datas=[
        ('models/my_model.pt', 'models'),
        ('config.json', '.'),
    ],
    hiddenimports=[
        'torch',
        'torchvision',
        'ultralytics',
        'cv2',
        'numpy',
        'PyQt5',
        'PyQt5.QtCore',
        'PyQt5.QtGui',
        'PyQt5.QtWidgets',
        'matplotlib',
        'matplotlib.pyplot',
        'matplotlib.backends.backend_qt5agg',
        'psutil',
        'pywin32',
        'pywinauto',
        'keyboard',
        'PIL',
        'PIL.Image',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'pandas',
        'scipy',
        'sklearn',
        'tensorflow',
    ],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='Inking_Detection',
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
    name='Inking Detection 01',
)
