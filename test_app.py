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

    def test_parse_args_supports_capture_source(self):
        with unittest.mock.patch.object(sys, "argv", ["app.py", "--source", "2"]):
            args = app.parse_args()
        self.assertEqual(args.source, "2")

    def test_main_reports_capture_setup_error_to_stderr(self):
        fake_args = unittest.mock.Mock(source="0", no_gui=True, seconds=0.0, width=1920, height=1080)
        stderr = io.StringIO()

        with unittest.mock.patch.object(app, "parse_args", return_value=fake_args), \
             unittest.mock.patch.object(app, "cv2", object()), \
             unittest.mock.patch.object(app, "open_capture", side_effect=RuntimeError("camera not found")), \
             redirect_stderr(stderr):
            result = app.main()

        self.assertEqual(result, 1)
        self.assertIn("Capture setup failed: camera not found", stderr.getvalue())

    def test_main_does_not_fail_before_user_selects_gui_source(self):
        fake_args = unittest.mock.Mock(source="0", no_gui=False, seconds=0.0, width=1920, height=1080)

        with unittest.mock.patch.object(app, "parse_args", return_value=fake_args), \
             unittest.mock.patch.object(app, "cv2", object()), \
             unittest.mock.patch.object(app, "open_capture", side_effect=AssertionError("should not be called in GUI mode before selection")), \
             unittest.mock.patch.object(app, "run_gui_capture", return_value=0) as mock_run_gui:
            result = app.main()

        self.assertEqual(result, 0)
        mock_run_gui.assert_called_once()


if __name__ == "__main__":
    unittest.main()
