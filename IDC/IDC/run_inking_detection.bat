@echo off
REM Inking Detection Launcher with GPU Support (PyTorch cu124)
cd /d "%~dp0"
echo.
echo ========================================
echo Inking Detection System (GPU Enabled)
echo ========================================
echo PyTorch: 2.6.0+cu124
echo CUDA: 12.4
echo.
.\.venv10\Scripts\python.exe Inking_Detection_1.py
if errorlevel 1 (
    echo.
    echo ERROR: Application failed to start.
    pause
)
