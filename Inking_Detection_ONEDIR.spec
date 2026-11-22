# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller spec for Inking Detection - ONEDIR (Folder) Distribution
Python 3.10.10 + PyTorch 2.7.1 CUDA 11.8 + RTX 5060 Support
"""

a = Analysis(
    ['Inking_Detection_1.py'],
    pathex=[],
    binaries=[],
    datas=[
        ('config.json', '.'),
        ('yolov8n.pt', '.'),
        ('models/my_model.pt', 'models'),
    ],
    hiddenimports=[
        'PyQt5.QtCore',
        'PyQt5.QtGui',
        'PyQt5.QtWidgets',
        'cv2',
        'numpy',
        'torch',
        'torchvision',
        'ultralytics',
        'ultralytics.yolo',
        'ultralytics.yolo.v8',
        'psutil',
        'pywin32',
        'win32api',
        'win32con',
        'pywintypes',
        'keyboard',
        'pyautogui',
        'PIL',
        'yaml',
        'requests',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludedimports=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=None,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=None)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='Inking_Detection_1',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='Inking_Detection',
)
