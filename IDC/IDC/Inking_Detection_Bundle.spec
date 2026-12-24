# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller spec file for Inking Detection with bundled YOLO model
Includes models/my_model.pt for inference
"""
from PyInstaller.utils.hooks import collect_data_files
import os

block_cipher = None

a = Analysis(
    ['Inking_Detection_1.py'],
    pathex=['C:\\Syad\\Inking Detection 1\\Inking Detection 1'],
    binaries=[],
    datas=[
        # Include models directory with YOLO model
        ('models', 'models'),
        # Include config
        ('config.json', '.'),
    ],
    hiddenimports=[
        'torch',
        'torchvision',
        'torchaudio',
        'ultralytics',
        'cv2',
        'numpy',
        'PyQt5',
        'keyboard',
        'pyautogui',
        'pynput',
        'psutil',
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
    console=False,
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
