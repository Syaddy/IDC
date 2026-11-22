@echo off
cd /d "%~dp0"
set PADDLEOCR_DET_MODEL_DIR=%~dp0ch_PP-OCRv3_det_infer
set PADDLEOCR_REC_MODEL_DIR=%~dp0ch_PP-OCRv3_rec_infer
set PADDLEOCR_CLS_MODEL_DIR=%~dp0ch_ppocr_mobile_v2.0_cls_infer
"%~dp0.venv-paddle2\Scripts\python.exe" app.py --ocr-engine paddle
