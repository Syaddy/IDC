# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller spec for Inking Detection - ONEDIR (Single Folder) Distribution
Features:
  - No CMD window on launch (console=False)
  - Includes my_model.pt model
  - Python 3.10 + PyTorch 2.7.1 CUDA 11.8
  - All dependencies bundled
"""

block_cipher = None

a = Analysis(
    ['Inking_Detection_1.py'],
    pathex=[],
    binaries=[],
    datas=[
        ('config.json', '.'),
        ('yolov8n.pt', '.'),
        ('include-my_model.pt', '.'),  # Include model file in root of bundle
    ],
    hiddenimports=[
        'PyQt5.QtCore',
        'PyQt5.QtGui',
        'PyQt5.QtWidgets',
        'PyQt5.QtPrintSupport',
        'cv2',
        'numpy',
        'torch',
        'torch.utils',
        'torch.utils.cpp_extension',
        'torchvision',
        'ultralytics',
        'ultralytics.yolo',
        'ultralytics.yolo.v8',
        'ultralytics.yolo.v8.detect',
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
        'GPUtil',
        'pynvml',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludedimports=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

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
    console=False,  # NO CMD WINDOW
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='Inking_Detection_1',
)
