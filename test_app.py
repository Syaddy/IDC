import io
import os
import sys
import tempfile
import time
import types
import unittest
import unittest.mock
from contextlib import redirect_stderr

import numpy as np

import app


class AppHelpersTest(unittest.TestCase):
    def test_collect_detected_line_deduplicates_consecutive_matches(self):
        collected = ["Alpha"]
        result = app.collect_detected_line(collected, "Alpha")
        self.assertEqual(result, ["Alpha"])

    def test_collect_detected_line_records_new_match(self):
        collected = ["Alpha"]
        result = app.collect_detected_line(collected, "Beta")
        self.assertEqual(result, ["Alpha", "Beta"])

    def test_time_limit_has_no_limit_when_seconds_is_zero(self):
        self.assertFalse(app.has_time_limit(0.0))
        self.assertFalse(app.has_time_limit(0))

    def test_should_send_live_roi_waits_for_interval(self):
        self.assertTrue(app.should_send_live_roi(None))
        self.assertFalse(app.should_send_live_roi(time.monotonic(), min_interval_seconds=1.5))
        self.assertTrue(app.should_send_live_roi(time.monotonic() - 2.0, min_interval_seconds=1.5))

    def test_save_text_writes_lines(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "result.txt")
            app.save_text(path, ["Line 1", "Line 2"])
            with open(path, "r", encoding="utf-8") as file:
                self.assertEqual(file.read(), "Line 1\nLine 2\n")

    def test_open_capture_supports_static_image_files(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            image_path = os.path.join(tmpdir, "sample.png")
            image = np.zeros((20, 30, 3), dtype=np.uint8)
            image[:, :, 0] = 255
            cv2 = app.cv2
            cv2.imwrite(image_path, image)

            source = app.open_capture(image_path)

        self.assertIsInstance(source, np.ndarray)
        self.assertEqual(source.shape[:2], (20, 30))

    def test_discover_camera_devices_lists_open_devices(self):
        with unittest.mock.patch.object(app.cv2, "VideoCapture") as mock_video_capture:
            mock_cap = unittest.mock.Mock()
            mock_cap.isOpened.return_value = True
            mock_video_capture.return_value = mock_cap

            devices = app.discover_camera_devices(max_devices=3)

        self.assertEqual(devices, [0, 1, 2])

    def test_is_blank_frame_detects_signal_free_black_image(self):
        black_frame = (255 * 0.02 * np.ones((10, 10, 3), dtype=np.uint8)).astype(np.uint8)
        self.assertTrue(app.is_blank_frame(black_frame))

        bright_frame = np.full((10, 10, 3), 200, dtype=np.uint8)
        self.assertFalse(app.is_blank_frame(bright_frame))

    def test_is_blank_frame_keeps_real_dark_text_screen(self):
        frame = np.zeros((40, 80, 3), dtype=np.uint8)
        frame[8:22, 10:30] = (255, 255, 0)
        frame[8:22, 35:55] = (255, 255, 0)
        self.assertFalse(app.is_blank_frame(frame))

    def test_crop_frame_to_roi_returns_selected_region(self):
        frame = np.zeros((100, 120, 3), dtype=np.uint8)
        roi = (10, 20, 40, 60)
        crop = app.crop_frame_to_roi(frame, roi)
        self.assertEqual(crop.shape, (40, 30, 3))
        self.assertEqual(crop[0, 0].tolist(), [0, 0, 0])

    def test_extract_text_uses_azure_read_result(self):
        fake_response = unittest.mock.Mock()
        fake_response.json.return_value = {
            "readResult": {
                "blocks": [
                    {
                        "lines": [
                            {
                                "text": "Hello Azure",
                                "words": [{"text": "Hello Azure", "confidence": 0.92}],
                            }
                        ]
                    }
                ]
            }
        }
        fake_response.raise_for_status.return_value = None

        with unittest.mock.patch.object(app, "requests") as mock_requests:
            mock_requests.post.return_value = fake_response
            text, conf = app.extract_text(
                np.zeros((20, 20, 3), dtype=np.uint8),
                endpoint="https://example.cognitiveservices.azure.com",
                api_key="test-key",
            )

        self.assertEqual(text, "Hello Azure")
        self.assertAlmostEqual(conf, 0.92)

    def test_parse_args_supports_azure_settings(self):
        with unittest.mock.patch.object(sys, "argv", ["app.py", "--azure-endpoint", "https://demo", "--azure-key", "demo-key"]):
            args = app.parse_args()
        self.assertEqual(args.azure_endpoint, "https://demo")
        self.assertEqual(args.azure_key, "demo-key")

    def test_parse_args_supports_ocr_engine_choice(self):
        with unittest.mock.patch.object(sys, "argv", ["app.py", "--ocr-engine", "paddle"]):
            args = app.parse_args()
        self.assertEqual(args.ocr_engine, "paddle")

    def test_paddle_model_failure_is_cached_to_avoid_repeated_import_spam(self):
        app._PADDLE_MODEL = None
        app._PADDLE_IMPORT_FAILURE = None

        with unittest.mock.patch.dict(sys.modules, {"paddleocr": None}):
            with self.assertRaises(Exception):
                app.build_paddle_ocr_model()
            with self.assertRaises(Exception):
                app.build_paddle_ocr_model()

        self.assertIsNotNone(app._PADDLE_IMPORT_FAILURE)

    def test_get_azure_vision_config_falls_back_to_default_values(self):
        with unittest.mock.patch.dict(os.environ, {}, clear=True):
            endpoint, key = app.get_azure_vision_config()
        self.assertEqual(endpoint, app.DEFAULT_AZURE_ENDPOINT)
        self.assertEqual(key, app.DEFAULT_AZURE_KEY)

    def test_ensure_paddle_runtime_rejects_local_source_directory(self):
        with unittest.mock.patch.object(app.importlib.util, "find_spec", return_value=types.SimpleNamespace(origin="C:/workspace/paddle/__init__.py")):
            with self.assertRaises(RuntimeError):
                app._ensure_paddle_runtime_is_valid()

    def test_get_ui_ocr_engine_name_maps_dropdown_values_to_runtime_engine(self):
        self.assertEqual(app.get_ui_ocr_engine_name("Azure OCR"), "azure")
        self.assertEqual(app.get_ui_ocr_engine_name("Paddle OCR"), "paddle")
        self.assertEqual(app.get_ui_ocr_engine_name("azure"), "azure")

    def test_get_ocr_ready_status_uses_paddleocr_supported_signature(self):
        def fake_paddle_ocr(**kwargs):
            if "show_log" in kwargs:
                raise ValueError("Unknown argument: show_log")
            return object()

        fake_module = types.SimpleNamespace(PaddleOCR=fake_paddle_ocr)

        with unittest.mock.patch.dict(sys.modules, {"paddleocr": fake_module}):
            status, detail = app.get_ocr_ready_status("paddle")

        self.assertEqual(status, "Ready")
        self.assertIn("Paddle OCR initialized", detail)

    def test_get_ocr_ready_status_describes_company_network_block_for_paddle_download(self):
        def fake_paddle_ocr(**kwargs):
            raise ValueError("No available model hosting platforms detected. Please check your network connection.")

        fake_module = types.SimpleNamespace(PaddleOCR=fake_paddle_ocr)

        with unittest.mock.patch.dict(sys.modules, {"paddleocr": fake_module}):
            status, detail = app.get_ocr_ready_status("paddle")

        self.assertEqual(status, "Not ready")
        self.assertIn("company network", detail.lower())
        self.assertIn("HTTP_PROXY", detail)

    def test_parse_args_defaults_to_azure_ocr(self):
        with unittest.mock.patch.object(sys, "argv", ["app.py"]):
            args = app.parse_args()
        self.assertEqual(args.ocr_engine, "azure")

    def test_pyinstaller_spec_includes_requests_hidden_import(self):
        spec_path = os.path.join(os.path.dirname(__file__), "ProberOffsetOCR.spec")
        with open(spec_path, "r", encoding="utf-8") as spec_file:
            spec_text = spec_file.read()

        self.assertIn("hiddenimports", spec_text)
        self.assertIn("'requests'", spec_text)
        self.assertIn("COLLECT(", spec_text)
        self.assertIn("console=True", spec_text)

    def test_main_reports_capture_setup_error_to_stderr(self):
        fake_args = unittest.mock.Mock(source="0", no_gui=True, seconds=0.0, width=1920, height=1080, azure_endpoint="https://demo", azure_key="demo-key")
        stderr = io.StringIO()

        with unittest.mock.patch.object(app, "parse_args", return_value=fake_args), \
             unittest.mock.patch.object(app, "cv2", object()), \
             unittest.mock.patch.object(app, "requests", object()), \
             unittest.mock.patch.object(app, "open_capture", side_effect=RuntimeError("camera not found")), \
             redirect_stderr(stderr):
            result = app.main()

        self.assertEqual(result, 1)
        self.assertIn("Capture setup failed: camera not found", stderr.getvalue())

    def test_main_does_not_fail_before_user_selects_gui_source(self):
        fake_args = unittest.mock.Mock(source="0", no_gui=False, seconds=0.0, width=1920, height=1080, azure_endpoint="https://demo", azure_key="demo-key")

        with unittest.mock.patch.object(app, "parse_args", return_value=fake_args), \
             unittest.mock.patch.object(app, "cv2", object()), \
             unittest.mock.patch.object(app, "requests", object()), \
             unittest.mock.patch.object(app, "open_capture", side_effect=AssertionError("should not be called in GUI mode before selection")), \
             unittest.mock.patch.object(app, "run_gui_capture", return_value=0) as mock_run_gui:
            result = app.main()

        self.assertEqual(result, 0)
        mock_run_gui.assert_called_once()


if __name__ == "__main__":
    unittest.main()
