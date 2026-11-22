# -*- mode: python ; coding: utf-8 -*-
# Simple onedir build with all modules/files included

import sys
from PyInstaller.utils.hooks import get_module_file_attribute
from pathlib import Path

a = Analysis(
    ['Inking_Detection_1.py'],
    pathex=[],
    binaries=[],
    datas=[
        ('config.json', '.'),
    ],
    hiddenimports=[
        # PyQt5
        'PyQt5.sip',
        
        # Torch & CUDA
        'torch',
        'torch._C',
        'torch.utils',
        'torch._dynload',
        'torch.cuda',
        'torch.nn',
        'torch.nn.functional',
        'torch.optim',
        'torch.utils.data',
        
        # Ultralytics YOLO
        'ultralytics',
        'ultralytics.models',
        'ultralytics.nn',
        'ultralytics.cfg',
        'ultralytics.utils',
        'ultralytics.utils.metrics',
        'ultralytics.utils.plotting',
        'ultralytics.data',
        
        # OpenCV
        'cv2',
        
        # Windows integration
        'pywin32',
        'pywinauto',
        'win32com',
        'win32gui',
        'win32api',
        
        # System utilities
        'psutil',
        'keyboard',
        'pynput',
        
        # Data processing
        'numpy',
        'PIL',
        
        # Config & serialization
        'yaml',
        
        # Local modules
        'camera',
        'detection',
        'utils',
        'checkfront',
        'ContinueHotKey',
        'gpu_monitor',
        'idi_server',
        'inkdot_distance_handler',
        'test_command_simulator',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludedimports=[],
    noarchive=False,
    optimize=0,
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
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='Inking_Detection_1',
)
