import json
import os
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
from PyQt5 import QtCore, QtWidgets

from Inking_Detection_1 import MainWindow
from inkdot_distance_handler import EndLotCommand, InspectionCommand, StartWaferCommand
import utils


def test_calculate_blur_percentage_handles_invalid_or_oversized_frames():
    variance, pct = utils.calculate_blur_percentage(np.zeros((2, 2, 2), dtype=np.uint8))
    assert variance == 0.0
    assert pct == 0.0

    variance, pct = utils.calculate_blur_percentage(np.zeros((500, 500, 3), dtype=np.uint8))
    assert variance >= 0.0
    assert 0.0 <= pct <= 100.0


def test_wafer_result_list_update_is_invokable_from_qmeta():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    win = MainWindow()
    win.wafer_results_list = QtWidgets.QListWidget()
    win._wafer_result_summary = {"W1": {"pass": 2, "fail": 1, "trigger": "START_WAFER"}}

    ok = QtCore.QMetaObject.invokeMethod(
        win,
        "_update_wafer_result_list",
        QtCore.Qt.DirectConnection,
    )

    assert ok is None
    assert win.wafer_results_list.count() == 2
    texts = [win.wafer_results_list.item(i).text() for i in range(win.wafer_results_list.count())]
    assert texts[0] == "WFR | Good Die Count"
    assert texts[1] == "✅ W1 | 0"


def test_wafer_result_list_uses_total_t_locations_for_pdpw():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    win = MainWindow()
    win.wafer_results_list = QtWidgets.QListWidget()
    wafer_dir = Path(__file__).resolve().parent / "tmp_wafer_pdpw"
    wafer_dir.mkdir(exist_ok=True)
    die_count_path = wafer_dir / "die_count.txt"
    t_report_path = wafer_dir / "wafer_t_locations.txt"
    t_report_path.write_text("# Total T locations: 10\n", encoding="utf-8")
    die_count_path.write_text("PASS=2\nFAIL=1\nTOTAL=10\n", encoding="utf-8")
    win._wafer_result_summary = {"W1": {"pass": 2, "fail": 1, "total": 10, "path": str(die_count_path), "trigger": "START_WAFER"}}

    win._update_wafer_result_list()

    texts = [win.wafer_results_list.item(i).text() for i in range(win.wafer_results_list.count())]
    assert texts[0] == "WFR | Good Die Count"
    assert "W1 | 8" in texts[1]


def test_reset_reference_and_overlay_state_clears_refs_and_display_boxes():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    win = MainWindow()
    win._saved_ref_box1 = (1, 2, 3, 4)
    win._saved_ref_box2 = (5, 6, 7, 8)
    win._saved_ref_box3 = (9, 10, 11, 12)
    win._displayed_boxes_for_cmap = {(1, 2), (3, 4)}
    win._displayed_box_states_for_cmap = {(1, 2): "pass"}
    win._accumulated_insp_marks = {(1, 2): "T"}
    win._current_insp_location = "A1"
    win._inspection_pos = "A1"

    win._reset_reference_and_overlay_state()

    assert win._saved_ref_box1 is None
    assert win._saved_ref_box2 is None
    assert win._saved_ref_box3 is None
    assert win._displayed_boxes_for_cmap == set()
    assert win._displayed_box_states_for_cmap == {}
    assert win._accumulated_insp_marks == {}
    assert win._current_insp_location is None
    assert win._inspection_pos == ""


def test_die_count_mode_shows_reset_button_with_generate_cmap():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    win = MainWindow()
    win._current_inspection_mode = "Die Count"
    win.idc_confirm_btn.setVisible(False)
    win.ref_reset_btn.setVisible(False)

    win._set_idc_confirm_button_ready(True)

    assert win.idc_confirm_btn.isHidden() is False
    assert win.ref_reset_btn.isHidden() is False


def test_alignment_box_button_is_shown_and_border_only_mask_excludes_interior():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    win = MainWindow()
    win._current_inspection_mode = "Die Count"
    win._saved_ref_box1 = (0, 0, 10, 10)
    win._saved_ref_box2 = (10, 0, 20, 10)
    win._saved_ref_box3 = (0, 10, 10, 20)

    win._set_idc_confirm_button_ready(True)

    assert win.alignment_box_btn.isVisible() is True
    assert win.alignment_box_btn.isEnabled() is True

    mask = win._build_alignment_mask((0, 0, 10, 10), image_shape=(20, 20))
    assert mask[0, 5] is True
    assert mask[5, 5] is False
    assert mask[9, 9] is True

    win._alignment_box = (0, 0, 10, 10)
    win._reset_reference_and_overlay_state()
    assert win._alignment_box is None


def test_wafer_result_panel_is_popup_dialog_not_video_widget():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    win = MainWindow()

    parent = win.wafer_results_list.parent()
    assert isinstance(parent, QtWidgets.QDialog)
    assert bool(parent.windowFlags() & QtCore.Qt.WindowStaysOnTopHint)
    assert bool(parent.windowFlags() & QtCore.Qt.FramelessWindowHint)


def test_wafer_result_list_shows_green_tick_when_reports_are_complete():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    win = MainWindow()
    win.wafer_results_list = QtWidgets.QListWidget()
    win._wafer_result_summary = {
        "W1": {"pass": 2, "fail": 1, "trigger": "START_WAFER"},
        "W2": {"pass": 0, "fail": 0, "trigger": "END_LOT"},
    }
    win._wafer_generation_status = {}

    win._update_wafer_result_list()

    texts = [win.wafer_results_list.item(i).text() for i in range(win.wafer_results_list.count())]
    assert any("✅ W1 | 0" in text for text in texts)
    assert any("W2 | RERUN WAFER" in text for text in texts)


def test_wafer_result_list_shows_generation_progress_in_same_prefix_slot():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    win = MainWindow()
    win.wafer_results_list = QtWidgets.QListWidget()
    win._wafer_result_summary = {
        "W1": {"pass": 2, "fail": 1, "trigger": "START_WAFER"},
    }
    win._wafer_generation_status = {"W1": "1/2 - Generating wafer_t_locations.txt"}

    win._update_wafer_result_list()

    texts = [win.wafer_results_list.item(i).text() for i in range(win.wafer_results_list.count())]
    assert any("⏳ W1 | 0 (1/2 - Generating wafer_t_locations.txt)" in text for text in texts)


def test_die_count_result_popup_hides_scrollbar_when_content_fits():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    win = MainWindow()
    win._wafer_result_summary = {
        "W1": {"pass": 2, "fail": 1, "trigger": "START_WAFER"},
        "W2": {"pass": 1, "fail": 0, "trigger": "START_WAFER"},
    }

    win._update_wafer_result_list()

    assert win.wafer_results_list.verticalScrollBarPolicy() == QtCore.Qt.ScrollBarAlwaysOff
    assert win.wafer_results_list.verticalScrollBar().value() == 0


def test_end_lot_writes_json_summary_for_lot(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    lot_folder = tmp_path / "LOT1"
    wafer_folder = lot_folder / "1"
    wafer_folder.mkdir(parents=True)
    (wafer_folder / "die_count.txt").write_text("PASS=2\nFAIL=1\n", encoding="utf-8")
    (wafer_folder / "wafer_t_locations.txt").write_text("# Total T locations: 10\nX0Y0\nX1Y1\n", encoding="utf-8")

    win = MainWindow()
    win._wafer_result_summary = {
        "1": {"pass": 2, "fail": 1, "trigger": "END_LOT"},
    }
    win._wafer_lot_name = "LOT1"
    win._wafer_device_name = "DEV1"
    win._wafer_control_map_name = "FET_TEST"

    handler = EndLotCommand(main_window=win)
    json_path = handler._write_lot_summary_json(str(wafer_folder))

    assert json_path is not None
    assert Path(json_path).name == "lot_summary.json"
    data = json.loads(Path(json_path).read_text(encoding="utf-8"))
    assert data["UserId"] == "INK000"
    assert data["Pwd"] == "ink1290$"
    assert data["LotId"] == "LOT1"
    assert data["EqpId"] == "DEV1"
    assert data["WaferIDs"] == ["LOT1.1"]
    assert data["GoodDieCount"] == ["8"]
    assert data["comment"] == "Total Inked DIe"


def test_end_lot_does_not_resend_same_lot_summary_api_on_duplicate_end_lot(tmp_path, monkeypatch):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    lot_folder = tmp_path / "LOT1"
    wafer_folder = lot_folder / "1"
    wafer_folder.mkdir(parents=True)
    (wafer_folder / "die_count.txt").write_text("PASS=2\nFAIL=1\n", encoding="utf-8")
    (wafer_folder / "wafer_t_locations.txt").write_text("X0Y0\nX1Y1\n", encoding="utf-8")

    win = MainWindow()
    win._wafer_result_summary = {
        "1": {"pass": 2, "fail": 1, "trigger": "END_LOT"},
    }
    win._wafer_lot_name = "LOT1"
    win._wafer_device_name = "DEV1"
    win._wafer_control_map_name = "FET_TEST"

    handler = EndLotCommand(main_window=win)
    calls = {"count": 0}

    def fake_send(json_path, payload=None):
        calls["count"] += 1
        return True, "API OK"

    monkeypatch.setattr(handler, "_send_lot_summary_json_to_api", fake_send)

    first_path = handler._write_lot_summary_json(str(wafer_folder), lot_name="LOT1")
    second_path = handler._write_lot_summary_json(str(wafer_folder), lot_name="LOT1")

    assert first_path is not None
    assert second_path is not None
    assert calls["count"] == 1


def test_lot_summary_json_gooddiecount_is_loaded_as_pdpw_for_rerun_display(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    lot_folder = tmp_path / "LOT1"
    lot_folder.mkdir(parents=True, exist_ok=True)
    json_path = lot_folder / "lot_summary.json"
    json_path.write_text(
        '{\n    "UserId": "INK000",\n    "Pwd": "ink1290$",\n    "LotId": "LOT1",\n    "EqpId": "DEV1",\n    "WaferIDs": ["LOT1.1"],\n    "GoodDieCount": ["12"],\n    "comment": "Total Inked DIe"\n}\n',
        encoding="utf-8",
    )

    import Inking_Detection_1 as appmodule
    appmodule.RESOLVED = {"tink_dir": str(tmp_path), "logs_dir": str(tmp_path)}

    win = MainWindow()
    win._wafer_lot_name = "LOT1"
    win._wafer_device_name = "DEV1"
    win._wafer_control_map_name = "FET_TEST"

    loaded = win._load_lot_summary_json_into_results(lot_name="LOT1", device_name="DEV1", control_map_name="FET_TEST")

    assert loaded is True
    assert win._wafer_result_summary["1"]["pdpw"] == 12

    win._update_wafer_result_list()
    texts = [win.wafer_results_list.item(i).text() for i in range(win.wafer_results_list.count())]
    assert any("1 | 12" in text for text in texts)


def test_wafer_result_list_marks_pass_zero_as_rerun_even_if_good_die_count_has_value():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    win = MainWindow()
    win.wafer_results_list = QtWidgets.QListWidget()
    win._wafer_result_summary = {
        "W1": {"pass": 0, "fail": 1, "total": 12, "pdpw": 12, "trigger": "START_WAFER"},
    }
    win._wafer_generation_status = {}

    win._update_wafer_result_list()

    texts = [win.wafer_results_list.item(i).text() for i in range(win.wafer_results_list.count())]
    assert any("W1 | RERUN WAFER" in text for text in texts)
    assert not any("W1 | 12" in text for text in texts)


def test_end_lot_process_command_rewrites_stale_json_with_current_pdpw_before_api(tmp_path, monkeypatch):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    lot_folder = tmp_path / "LOT1"
    wafer_folder = lot_folder / "1"
    wafer_folder.mkdir(parents=True)
    (wafer_folder / "die_count.txt").write_text("PASS=2\nFAIL=1\n", encoding="utf-8")
    (wafer_folder / "wafer_t_locations.txt").write_text("# Total T locations: 10\nX0Y0\nX1Y1\nX2Y2\nX3Y3\nX4Y4\nX5Y5\nX6Y6\nX7Y7\nX8Y8\nX9Y9\n", encoding="utf-8")
    stale_json = lot_folder / "lot_summary.json"
    stale_json.write_text(
        '{\n    "UserId": "INK000",\n    "Pwd": "ink1290$",\n    "LotId": "LOT1",\n    "EqpId": "DEV1",\n    "WaferIDs": ["LOT1.1"],\n    "GoodDieCount": ["2"],\n    "comment": "Total Inked DIe"\n}\n',
        encoding="utf-8",
    )

    win = MainWindow()
    win._wafer_result_summary = {
        "1": {"pass": 2, "fail": 1, "total": 10, "path": str(wafer_folder), "trigger": "END_LOT"},
    }
    win._wafer_lot_name = "LOT1"
    win._wafer_device_name = "DEV1"
    win._wafer_control_map_name = "FET_TEST"
    win.session_info = {"wafer_folder": str(wafer_folder)}

    handler = EndLotCommand(main_window=win)
    sent_payloads = []

    def fake_send(json_path, payload=None):
        sent_payloads.append(json.loads(Path(json_path).read_text(encoding="utf-8")))
        return True, "API OK"

    monkeypatch.setattr(handler, "_send_lot_summary_json_to_api", fake_send)

    raw_cmd = "CMD=MACH_CMD MID=PROBER-01 TID=202605060659476961 CMD_TYPE=INSTRUCTION LOT_NAME=LOT1 INST_NAME=END_LOT"
    ok, code, response, status = handler.process_command(raw_cmd)

    assert ok is True
    assert code == 0
    assert sent_payloads
    assert sent_payloads[0]["GoodDieCount"] == ["8"]
    assert json.loads(stale_json.read_text(encoding="utf-8"))["GoodDieCount"] == ["8"]


def test_wafer_result_list_marks_zero_pass_as_rerun_wafer():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    win = MainWindow()
    win.wafer_results_list = QtWidgets.QListWidget()
    win._wafer_result_summary = {
        "W1": {"pass": 0, "fail": 1, "total": 10, "path": "", "trigger": "START_WAFER"},
    }

    win._update_wafer_result_list()

    texts = [win.wafer_results_list.item(i).text() for i in range(win.wafer_results_list.count())]
    assert texts[0] == "WFR | Good Die Count"
    assert any("W1 | RERUN WAFER" in text for text in texts)


def test_end_lot_does_not_send_api_when_good_die_count_is_zero(tmp_path, monkeypatch):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    lot_folder = tmp_path / "LOT1"
    wafer_folder = lot_folder / "1"
    wafer_folder.mkdir(parents=True)
    (wafer_folder / "die_count.txt").write_text("PASS=0\nFAIL=1\nTOTAL=1\n", encoding="utf-8")
    (wafer_folder / "wafer_t_locations.txt").write_text("# Total T locations: 10\n", encoding="utf-8")

    win = MainWindow()
    win._wafer_result_summary = {
        "1": {"pass": 0, "fail": 1, "total": 10, "path": str(wafer_folder), "trigger": "END_LOT"},
    }
    win._wafer_lot_name = "LOT1"
    win._wafer_device_name = "DEV1"
    win._wafer_control_map_name = "FET_TEST"
    win.session_info = {"wafer_folder": str(wafer_folder)}

    handler = EndLotCommand(main_window=win)
    send_calls = []

    def fake_send(json_path, payload=None):
        send_calls.append((json_path, payload))
        return True, "API OK"

    monkeypatch.setattr(handler, "_send_lot_summary_json_to_api", fake_send)
    monkeypatch.setattr(handler, "_clear_session", lambda: True)

    json_path = handler._write_lot_summary_json(str(wafer_folder), lot_name="LOT1")

    assert json_path is not None
    assert send_calls == []
    assert win._last_lot_json_status["status"] == "FAIL"


def test_end_lot_process_command_sends_existing_json_without_report_generation(tmp_path, monkeypatch):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    lot_folder = tmp_path / "LOT1"
    wafer_folder = lot_folder / "1"
    wafer_folder.mkdir(parents=True)
    json_path = lot_folder / "lot_summary.json"
    json_path.write_text(
        '{\n    "UserId": "INK000",\n    "Pwd": "ink1290$",\n    "LotId": "LOT1",\n    "EqpId": "DEV1",\n    "WaferIDs": ["LOT1.1"],\n    "GoodDieCount": ["2"],\n    "comment": "Total Inked DIe"\n}\n',
        encoding="utf-8",
    )

    win = MainWindow()
    win.session_info = {"wafer_folder": str(wafer_folder)}
    win._wafer_result_summary = {"1": {"pass": 2, "fail": 1, "trigger": "END_LOT"}}
    win._wafer_lot_name = "LOT1"
    win._wafer_device_name = "DEV1"
    win._wafer_control_map_name = "FET_TEST"
    win._last_lot_json_status = None

    handler = EndLotCommand(main_window=win)
    sent = {"calls": []}

    def fake_send(path, payload=None):
        sent["calls"].append((path, payload))
        return True, "API OK"

    monkeypatch.setattr(handler, "_send_lot_summary_json_to_api", fake_send)
    monkeypatch.setattr(handler, "_clear_session", lambda: True)
    monkeypatch.setattr(
        handler,
        "_write_lot_summary_json",
        lambda wafer_folder=None, lot_name=None, send_to_api=True, **kwargs: str(json_path),
    )

    cmd = "CMD=MACH_CMD MID=PROBER-01 TID=202605060659476961 CMD_TYPE=INSTRUCTION LOT_NAME=LOT1 INST_NAME=END_LOT"
    is_valid, error_code, response, status = handler.process_command(cmd)

    assert is_valid is True
    assert error_code == 0
    assert sent["calls"]
    assert sent["calls"][0][0] == str(json_path)
    assert status == "SUCCESS"


def test_end_lot_api_url_can_be_overridden_by_config():
    handler = EndLotCommand(config={"network": {"lot_summary_api_url": "https://example.test/api/override"}})

    assert handler._get_lot_summary_api_url() == "https://example.test/api/override"


def test_end_lot_filters_split_wafer_entries_before_json_api_post():
    handler = EndLotCommand(main_window=SimpleNamespace())

    filtered = handler._filter_split_wafer_entries(
        ["LOT1.1", "LOT1.2", "LOT1.3"],
        ["0", "300", "400"],
        "3",
    )

    assert filtered == (["LOT1.1", "LOT1.2"], ["0", "300"])

    filtered_multi = handler._filter_split_wafer_entries(
        ["LOT1.1", "LOT1.2", "LOT1.3"],
        ["0", "300", "400"],
        "1, LOT1.3",
    )

    assert filtered_multi == (["LOT1.2"], ["300"])


def test_end_lot_cleanup_clears_prev_wafer_tracking():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    win = MainWindow()
    win._wafer_id = "W6"
    win._prev_wafer_id = "W6"
    win._start_wafer_count_by_lot = {"LOT1": 1}
    win._seen_wafer_ids_by_lot = {"LOT1": {"W6"}}
    win._reink_mode_active = True
    win._pending_start_wafer_snapshot = True

    result = EndLotCommand(main_window=win)._clear_session()

    assert result is True
    assert win._wafer_id is None
    assert win._prev_wafer_id is None
    assert win._start_wafer_count_by_lot == {}
    assert win._seen_wafer_ids_by_lot == {}
    assert win._reink_mode_active is False
    assert win._pending_start_wafer_snapshot is False


def test_export_t_locations_from_cmaptmp_path(tmp_path):
    cmap_path = tmp_path / "cmap.xml"
    cmap_path.write_text(
        "<root><data><row>0A0</row><row>00</row></data></root>",
        encoding="utf-8",
    )

    wafer_folder = tmp_path / "wafer"
    wafer_folder.mkdir()

    handler = EndLotCommand(main_window=SimpleNamespace(_wafer_control_map_name="FET_TEST"))
    report_path = handler._export_t_locations_for_context(str(wafer_folder), str(cmap_path))

    assert report_path is not None
    assert os.path.exists(report_path)

    with open(report_path, "r", encoding="utf-8") as fh:
        content = fh.read()

    assert "X0Y0" in content
    assert "X2Y0" in content
    assert "X0Y1" in content
    assert "X1Y1" in content


def test_export_t_locations_copies_to_control_map_folder(tmp_path):
    cmap_path = tmp_path / "cmap.xml"
    cmap_path.write_text(
        "<root><data><row>0A0</row><row>00</row></data></root>",
        encoding="utf-8",
    )

    wafer_folder = tmp_path / "wafer"
    wafer_folder.mkdir()
    control_map_folder = tmp_path / "control_map"
    control_map_folder.mkdir()

    handler = EndLotCommand(main_window=SimpleNamespace(_wafer_control_map_name="FET_TEST"))
    report_path = handler._generate_wafer_t_locations_report(
        wafer_folder=str(wafer_folder),
        cmap_path=str(cmap_path),
        control_map_folder=str(control_map_folder),
    )

    assert report_path is not None
    assert os.path.exists(report_path)
    assert (control_map_folder / "wafer_t_locations.txt").exists()

    content = (control_map_folder / "wafer_t_locations.txt").read_text(encoding="utf-8")
    assert "X0Y0" in content
    assert "X2Y0" in content


def test_export_t_locations_keeps_existing_control_map_report(tmp_path):
    cmap_path = tmp_path / "cmap.xml"
    cmap_path.write_text(
        "<root><data><row>0A0</row><row>00</row></data></root>",
        encoding="utf-8",
    )

    wafer_folder = tmp_path / "wafer"
    wafer_folder.mkdir()
    control_map_folder = tmp_path / "control_map"
    control_map_folder.mkdir()
    shared_report = control_map_folder / "wafer_t_locations.txt"
    shared_report.write_text("KEEP_EXISTING_CONTROL_MAP_REPORT\n", encoding="utf-8")

    handler = EndLotCommand(main_window=SimpleNamespace(_wafer_control_map_name="FET_TEST"))
    report_path = handler._generate_wafer_t_locations_report(
        wafer_folder=str(wafer_folder),
        cmap_path=str(cmap_path),
        control_map_folder=str(control_map_folder),
    )

    assert report_path == str(shared_report)
    content = shared_report.read_text(encoding="utf-8")
    assert content == "KEEP_EXISTING_CONTROL_MAP_REPORT\n"


def test_resolve_original_cmap_prefers_wafer_folder_copy(tmp_path):
    wafer_folder = tmp_path / "wafer"
    wafer_folder.mkdir()

    wafer_cmap = wafer_folder / "cmap.xml"
    wafer_cmap.write_text("<root><data><row>0</row></data></root>", encoding="utf-8")

    base_cmap = tmp_path / "setup_cmap.xml"
    base_cmap.write_text("<root><data><row>00</row></data></root>", encoding="utf-8")

    handler = EndLotCommand(main_window=SimpleNamespace(
        _wafer_control_map_name="FET_TEST",
        _idc_cmap_source_path=str(base_cmap),
        _idc_cmap_generated_path=str(base_cmap),
    ))

    resolved = handler._resolve_original_cmap_path(str(wafer_folder))
    assert resolved == str(wafer_cmap)


def test_die_count_report_uses_total_t_locations_from_cmap(tmp_path):
    wafer_folder = tmp_path / "wafer"
    wafer_folder.mkdir()
    cmap_path = tmp_path / "cmap.xml"
    cmap_path.write_text("<root><data><row>000</row><row>0A0</row></data></root>", encoding="utf-8")
    (wafer_folder / "X0Y0.png").write_bytes(b"dummy")

    handler = EndLotCommand(main_window=SimpleNamespace(_wafer_control_map_name="FET_TEST"))
    report_path = handler._export_t_locations_for_context(str(wafer_folder), str(cmap_path))
    die_report = handler._write_die_count_report(str(wafer_folder), str(report_path))

    assert die_report is not None
    content = Path(die_report).read_text(encoding='utf-8')
    assert "TOTAL=5" in content


def test_idc_die_count_status_label_removes_visible_die_count_text():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    win = MainWindow()
    win._current_inspection_mode = "Die Count"
    win.idc_die_count_status_lbl = QtWidgets.QLabel("WXH: -")
    win.idc_die_count_lbl = QtWidgets.QLabel("WXH: -")

    cmap_path = Path(__file__).resolve().parent / "tmp_test_cmap_t_count.xml"
    cmap_path.write_text(
        "<root><data><row>0..0</row><row>..0.</row><row>0.0.</row></data></root>",
        encoding="utf-8",
    )
    try:
        t_count = win._count_t_locations_in_cmap(str(cmap_path))
        assert t_count == 5

        win._update_idc_die_count_label(cols=3, rows=3, t_count=t_count)
        assert win.idc_die_count_status_lbl.text() == "WXH: 3 × 3"
        assert win.idc_die_count_lbl.text() == "WXH: 3 × 3"
        assert "Dies:" not in win.idc_die_count_status_lbl.text()
        assert "Die Count:" not in win.idc_die_count_lbl.text()
    finally:
        if cmap_path.exists():
            cmap_path.unlink()


def test_box_location_uses_top_left_origin():
    handler = EndLotCommand(main_window=SimpleNamespace(_wafer_control_map_name="FET_TEST"))

    x_centers = [18.0, 82.0]
    y_centers = [24.0, 94.0]

    assert handler._box_location_for_grid(18, 24, x_centers, y_centers, 0, 0) == "X0Y0"
    assert handler._box_location_for_grid(82, 94, x_centers, y_centers, 0, 0) == "X1Y1"
    assert handler._box_location_for_grid(20, 26, x_centers, y_centers, 10, 20) == "X10Y20"


def test_raw_pass_locations_include_every_green_box_in_image():
    wafer_folder = Path("/tmp") if False else None
    handler = EndLotCommand(main_window=SimpleNamespace(_wafer_control_map_name="FET_TEST"))

    image_dir = Path(__file__).resolve().parent
    image_path = image_dir / "raw_grid_test.png"
    img = np.zeros((120, 120, 3), dtype=np.uint8)
    for col in range(3):
        for row in range(2):
            x0 = 10 + col * 30
            y0 = 10 + row * 30
            cv2.rectangle(img, (x0, y0), (x0 + 22, y0 + 22), (0, 255, 0), -1)
    cv2.imwrite(str(image_path), img)

    try:
        green_count, red_count, green_locs, red_locs = handler._extract_colored_boxes_with_location(str(image_path), None, return_locations=True)
        assert green_count == 6
        assert red_count == 0
        assert set(green_locs) == {"X0Y0", "X1Y0", "X2Y0", "X0Y1", "X1Y1", "X2Y1"}
        assert red_locs == []
    finally:
        if image_path.exists():
            image_path.unlink()


def test_write_live_location_count_file_supports_frame_snapshot(tmp_path):
    handler = EndLotCommand(main_window=SimpleNamespace(_wafer_control_map_name="FET_TEST"))
    handler._current_insp_location = "X0Y0"
    handler._last_displayed_box_states = {(0, 0): "pass"}
    handler._resolve_current_wafer_folder = lambda: str(tmp_path)

    image_dir = tmp_path / "images"
    image_dir.mkdir()
    image_path = image_dir / "X0Y0.png"

    img = np.zeros((40, 40, 3), dtype=np.uint8)
    cv2.rectangle(img, (5, 5), (25, 25), (0, 255, 0), -1)

    handler._write_live_location_count_file(str(image_path), frame=img)

    sidecars = list(image_dir.glob("*.location_count.file"))
    assert sidecars
    content = sidecars[0].read_text(encoding="utf-8")
    assert "RAW_PASS_LOCATIONS=X0Y0" in content

    report_path = image_dir / "location_.txt"
    assert not report_path.exists()


def test_raw_pass_locations_detect_thin_box_outlines():
    handler = EndLotCommand(main_window=SimpleNamespace(_wafer_control_map_name="FET_TEST"))

    image_path = Path(__file__).resolve().parent / "raw_grid_outline_test.png"
    img = np.zeros((120, 120, 3), dtype=np.uint8)
    for col in range(3):
        for row in range(2):
            x0 = 10 + col * 30
            y0 = 10 + row * 30
            cv2.rectangle(img, (x0, y0), (x0 + 18, y0 + 18), (0, 255, 0), 1)
    cv2.imwrite(str(image_path), img)

    try:
        green_count, red_count, green_locs, red_locs = handler._extract_colored_boxes_with_location(str(image_path), None, return_locations=True)
        assert green_count == 6
        assert red_count == 0
        assert set(green_locs) == {"X0Y0", "X1Y0", "X2Y0", "X0Y1", "X1Y1", "X2Y1"}
        assert red_locs == []
    finally:
        if image_path.exists():
            image_path.unlink()


def test_ignored_boxes_are_excluded_from_raw_pass_and_raw_fail(tmp_path):
    wafer_folder = tmp_path / "wafer"
    wafer_folder.mkdir()
    image_path = wafer_folder / "X0Y0.png"
    image_path.write_bytes(b"")

    handler = EndLotCommand(main_window=SimpleNamespace(_wafer_control_map_name="FET_TEST"))
    handler._current_insp_location = "X0Y0"
    handler._last_grid_cells = [
        (0, 0, 20, 20),
        (20, 0, 40, 20),
        (0, 20, 20, 40),
    ]
    handler._last_displayed_box_states = {
        (0, 0): "pass",
        (1, 0): "ignore",
        (0, 1): "fail",
    }
    handler._resolve_current_wafer_folder = lambda: str(wafer_folder)

    handler._write_live_location_count_file(str(image_path))

    with open(wafer_folder / "X0Y0.location_count.file", "r", encoding="utf-8") as fh:
        content = fh.read()

    assert "RAW_PASS=1" in content
    assert "RAW_FAIL=1" in content
    assert "RAW_PASS_LOCATIONS=X0Y0" in content
    assert "RAW_FAIL_LOCATIONS=X0Y1" in content
    assert "X1Y0" not in content


def test_live_location_count_waits_for_all_box_results(tmp_path):
    wafer_folder = tmp_path / "wafer"
    wafer_folder.mkdir()
    image_path = wafer_folder / "X0Y0.png"
    image_path.write_bytes(b"")

    handler = EndLotCommand(main_window=SimpleNamespace(_wafer_control_map_name="FET_TEST"))
    handler._current_insp_location = "X0Y0"
    handler._last_grid_cells = [
        (0, 0, 20, 20),
        (20, 0, 40, 20),
        (0, 20, 20, 40),
    ]
    handler._last_displayed_box_states = {
        (0, 0): "pass",
        (1, 0): "ignore",
    }
    handler._resolve_current_wafer_folder = lambda: str(wafer_folder)

    handler._write_live_location_count_file(str(image_path))

    sidecar = wafer_folder / "X0Y0.location_count.file"
    assert not sidecar.exists()


def test_display_state_is_authoritative_over_stale_roi_color(tmp_path):
    wafer_folder = tmp_path / "wafer"
    wafer_folder.mkdir()
    image_path = wafer_folder / "X0Y0.png"
    img = np.zeros((120, 120, 3), dtype=np.uint8)
    cv2.rectangle(img, (10, 10), (30, 30), (0, 255, 0), -1)
    cv2.imwrite(str(image_path), img)

    handler = EndLotCommand(main_window=SimpleNamespace(_wafer_control_map_name="FET_TEST"))
    handler._current_insp_location = "X0Y0"
    handler._last_grid_cells = [
        (10, 10, 30, 30),
    ]
    handler._last_displayed_box_states = {
        (0, 0): "fail",
    }
    handler._resolve_current_wafer_folder = lambda: str(wafer_folder)

    handler._write_live_location_count_file(str(image_path))

    with open(wafer_folder / "X0Y0.location_count.file", "r", encoding="utf-8") as fh:
        content = fh.read()

    assert "RAW_PASS=0" in content
    assert "RAW_FAIL=1" in content
    assert "RAW_FAIL_LOCATIONS=X0Y0" in content
    assert "RAW_PASS_LOCATIONS=NONE" in content


def test_raw_location_uses_image_filename_as_top_left_origin(tmp_path):
    wafer_folder = tmp_path / "wafer"
    wafer_folder.mkdir()
    image_path = wafer_folder / "X20Y0.png"
    img = np.zeros((120, 120, 3), dtype=np.uint8)
    cv2.rectangle(img, (10, 10), (30, 30), (0, 255, 0), -1)
    cv2.rectangle(img, (50, 50), (70, 70), (0, 0, 255), -1)
    cv2.imwrite(str(image_path), img)

    handler = EndLotCommand(main_window=SimpleNamespace(_wafer_control_map_name="FET_TEST"))
    handler._last_grid_cells = [
        (10, 10, 30, 30),
        (50, 50, 70, 70),
    ]
    handler._last_displayed_box_states = {
        (0, 0): "pass",
        (1, 1): "fail",
    }
    handler._resolve_current_wafer_folder = lambda: str(wafer_folder)

    handler._write_live_location_count_file(str(image_path))

    with open(wafer_folder / "X20Y0.location_count.file", "r", encoding="utf-8") as fh:
        content = fh.read()

    assert "RAW_PASS_LOCATIONS=X20Y0" in content
    assert "RAW_FAIL_LOCATIONS=X21Y1" in content
    assert "X0Y0" not in content
    assert "X1Y1" not in content


def test_raw_location_contract_matches_visible_grid_example():
    handler = EndLotCommand(main_window=SimpleNamespace(_wafer_control_map_name="FET_TEST"))

    box_states = {
        (1, 2): "pass",
        (1, 4): "pass",
        (2, 4): "pass",
        (3, 4): "pass",
        (4, 4): "pass",
        (0, 2): "fail",
        (2, 2): "fail",
        (2, 3): "fail",
        (3, 3): "fail",
    }

    handler._last_displayed_box_states = box_states
    handler._last_grid_cells = [
        (10, 10, 30, 30), (40, 10, 60, 30), (70, 10, 90, 30), (100, 10, 120, 30), (130, 10, 150, 30),
        (10, 40, 30, 60), (40, 40, 60, 60), (70, 40, 90, 60), (100, 40, 120, 60), (130, 40, 150, 60),
        (10, 70, 30, 90), (40, 70, 60, 90), (70, 70, 90, 90), (100, 70, 120, 90), (130, 70, 150, 90),
        (10, 100, 30, 120), (40, 100, 60, 120), (70, 100, 90, 120), (100, 100, 120, 120), (130, 100, 150, 120),
        (10, 130, 30, 150), (40, 130, 60, 150), (70, 130, 90, 150), (100, 130, 120, 150), (130, 130, 150, 150),
    ]

    handler._current_insp_location = "X20Y0"
    handler._resolve_current_wafer_folder = lambda: None
    image_path = Path(__file__).resolve().parent / "tmp_visible_example.png"
    img = np.zeros((200, 200, 3), dtype=np.uint8)
    cv2.imwrite(str(image_path), img)
    try:
        handler._write_live_location_count_file(str(image_path))
        with open(image_path.with_suffix('.location_count.file'), 'r', encoding='utf-8') as fh:
            content = fh.read()
        assert "RAW_PASS_LOCATIONS=X21Y2,X21Y4,X22Y4,X23Y4,X24Y4" in content
        assert "RAW_FAIL_LOCATIONS=X20Y2,X22Y2,X22Y3,X23Y3" in content
    finally:
        if image_path.exists():
            image_path.unlink()
        sidecar = image_path.with_suffix('.location_count.file')
        if sidecar.exists():
            sidecar.unlink()


def test_export_wafer_box_color_report_filters_by_t_locations(tmp_path):
    wafer_folder = tmp_path / "wafer"
    wafer_folder.mkdir()

    image_path = wafer_folder / "X2Y1.png"
    img = np.zeros((120, 120, 3), dtype=np.uint8)
    cv2.rectangle(img, (10, 10), (40, 40), (0, 255, 0), -1)
    cv2.rectangle(img, (50, 10), (80, 40), (0, 0, 255), -1)
    cv2.imwrite(str(image_path), img)

    with open(wafer_folder / "wafer_t_locations.txt", "w", encoding="utf-8") as fh:
        fh.write("X2Y1\n")
        fh.write("X3Y1\n")

    handler = EndLotCommand(main_window=SimpleNamespace(_wafer_control_map_name="FET_TEST"))
    report_path = handler._export_wafer_box_color_report(str(wafer_folder), None, str(wafer_folder / "wafer_t_locations.txt"))

    assert report_path is not None
    with open(report_path, "r", encoding="utf-8") as fh:
        content = fh.read()

    assert "X2Y1" in content
    assert "TOTAL_GREEN_BOXES=1" in content
    assert "TOTAL_RED_BOXES=1" in content
    assert "X3Y1" not in content


def test_processed_grid_is_the_only_allowed_location_set_after_grayscale(tmp_path):
    wafer_folder = tmp_path / "wafer"
    wafer_folder.mkdir()
    image_path = wafer_folder / "X20Y0.png"

    img = np.zeros((260, 260, 3), dtype=np.uint8)
    cv2.rectangle(img, (10, 10), (40, 40), (0, 255, 0), -1)
    cv2.rectangle(img, (200, 10), (230, 40), (0, 255, 0), -1)
    cv2.imwrite(str(image_path), img)

    handler = EndLotCommand(main_window=SimpleNamespace(_wafer_control_map_name="FET_TEST"))
    handler._current_insp_location = "X20Y0"
    handler._last_displayed_box_states = {(0, 0): "pass"}

    green_count, red_count, green_locs, red_locs = handler._extract_colored_boxes_with_location(str(image_path), None, return_locations=True)

    assert green_count == 1
    assert red_count == 0
    assert green_locs == ["X20Y0"]
    assert red_locs == []


def test_current_grid_result_summary_uses_processed_boxes_only():
    handler = InspectionCommand(main_window=SimpleNamespace(_wafer_control_map_name="FET_TEST"))
    handler._current_insp_location = "X20Y0"
    handler._last_displayed_box_states = {
        (0, 0): "pass",
        (1, 0): "pass",
        (2, 0): "fail",
        (0, 1): "ignore",
        (1, 1): "pass",
    }
    handler._last_grid_cells = [
        (10, 10, 30, 30), (40, 10, 60, 30), (70, 10, 90, 30),
        (10, 40, 30, 60), (40, 40, 60, 60),
    ]

    summary = handler._current_grid_result_summary()

    assert "X20Y0=PASS" in summary
    assert "X21Y0=PASS" in summary
    assert "X22Y0=FAIL" in summary
    assert "X20Y1=IGNORE" in summary
    assert "X25Y0=PASS" not in "\n".join(summary)


def test_request_insp_result_review_does_not_skip_dialog_when_qapp_unavailable(monkeypatch):
    calls = []

    class DummyMainWindow:
        _current_inspection_mode = "Die Count"

        def show_insp_result_review_dialog(self, inst_name, pos, result, summary):
            calls.append((inst_name, pos, result, summary))
            return False

    handler = InspectionCommand(main_window=DummyMainWindow())
    monkeypatch.setattr(QtCore.QCoreApplication, "instance", staticmethod(lambda: None))

    approved = handler._request_insp_result_review("INSP_TEST", "X20Y0", "P", "X20Y0=PASS")

    assert approved is False
    assert calls == [("INSP_TEST", "X20Y0", "P", "X20Y0=PASS")]


def test_start_wafer_blocks_until_reports_exist(tmp_path):
    wafer_folder = tmp_path / "wafer"
    wafer_folder.mkdir()
    main_window = SimpleNamespace(_resolve_current_wafer_folder=lambda: str(wafer_folder))

    handler = StartWaferCommand(main_window=main_window)
    is_valid, error_code, response, msg = handler.process_command(
        "CMD=MACH_CMD MID=PROBER-01 TID=202605060659476961 CMD_TYPE=INSTRUCTION WAFER_ID=2 INST_NAME=START_WAFER"
    )

    assert is_valid is False
    assert error_code == 1
    assert response == ""
    assert "reports not generated" in msg.lower()


def test_start_wafer_reports_write_t_and_die_count_files(tmp_path):
    wafer_folder = tmp_path / "wafer"
    wafer_folder.mkdir()

    cmap_path = tmp_path / "cmap.xml"
    cmap_path.write_text("<root><data><row>0</row><row>0</row></data></root>", encoding="utf-8")

    image_path = wafer_folder / "X0Y0.png"
    img = np.zeros((120, 120, 3), dtype=np.uint8)
    cv2.rectangle(img, (10, 10), (40, 40), (0, 255, 0), -1)
    cv2.rectangle(img, (50, 10), (80, 40), (0, 0, 255), -1)
    cv2.imwrite(str(image_path), img)

    main_window = SimpleNamespace(
        _wafer_control_map_name="FET_TEST",
        _idc_cmap_source_path=str(cmap_path),
        _resolve_current_wafer_folder=lambda: str(wafer_folder),
    )

    from inkdot_distance_handler import StartWaferCommand

    handler = StartWaferCommand(main_window=main_window)
    is_valid, error_code, response, msg = handler.process_command(
        "CMD=MACH_CMD MID=PROBER-01 TID=202605060659476961 CMD_TYPE=INSTRUCTION WAFER_ID=1 INST_NAME=START_WAFER"
    )

    assert is_valid is True
    assert error_code == 0
    assert "CMD=CMD_ACK" in response
    assert not (wafer_folder / "wafer_t_locations.txt").exists()
    assert (wafer_folder / "die_count.txt").exists()

    shared_control_map_report = Path(r"\\myse02nfcifs\ISMF_InkDot\IDC\Control Map") / "FET_TEST" / "wafer_t_locations.txt"
    assert shared_control_map_report.exists()

    with open(wafer_folder / "die_count.txt", "r", encoding="utf-8") as fh:
        die_count_content = fh.read()

    assert "PASS=1" in die_count_content
    assert "FAIL=0" in die_count_content
    assert "FILE" in die_count_content
    assert "X0Y0.png" in die_count_content
    assert "PASS_LOCATIONS=X0Y0" in die_count_content
    assert "FAIL_LOCATIONS=NONE" in die_count_content
    assert "X0Y0" in die_count_content
    assert "image" in die_count_content.lower()


def test_end_lot_cleanup_is_marshaled_to_gui_thread(tmp_path, monkeypatch):
    wafer_folder = tmp_path / "wafer"
    wafer_folder.mkdir()

    cmap_path = tmp_path / "cmap.xml"
    cmap_path.write_text("<root><data><row>0</row><row>0</row></data></root>", encoding="utf-8")

    image_path = wafer_folder / "X0Y0.png"
    img = np.zeros((120, 120, 3), dtype=np.uint8)
    cv2.rectangle(img, (10, 10), (40, 40), (0, 255, 0), -1)
    cv2.imwrite(str(image_path), img)

    invoked = []

    class FakeWindow:
        _wafer_control_map_name = "FET_TEST"
        _idc_cmap_source_path = str(cmap_path)
        _saved_ref_box1 = None
        _saved_ref_box2 = None
        _saved_ref_box3 = None
        _pending_ref_dialog = None
        snapshot_thumbnails = []
        ref1_lbl = SimpleNamespace(setText=lambda *args, **kwargs: None)
        info_control_map_lbl = SimpleNamespace(setText=lambda *args, **kwargs: None)
        info_device_lbl = SimpleNamespace(setText=lambda *args, **kwargs: None)
        info_lot_lbl = SimpleNamespace(setText=lambda *args, **kwargs: None)
        info_wafer_lbl = SimpleNamespace(setText=lambda *args, **kwargs: None)
        device_label = SimpleNamespace(setText=lambda *args, **kwargs: None)
        lot_label = SimpleNamespace(setText=lambda *args, **kwargs: None)
        wafer_label = SimpleNamespace(setText=lambda *args, **kwargs: None)
        detector = None

        def __init__(self):
            self._wafer_id = "W1"
            self._prev_wafer_id = "W1"
            self.session_info = {"wafer_folder": str(wafer_folder)}
            self._resolve_current_wafer_folder = lambda: str(wafer_folder)
            self._clear_reference1 = lambda: None
            self._wafer_result_summary = {}
            self._wafer_result_history = []

        def thread(self):
            return object()

    fake_window = FakeWindow()
    handler = EndLotCommand(main_window=fake_window)

    def fake_invoke_method(widget, slot, conn, *args, **kwargs):
        invoked.append((slot, conn))
        return True

    monkeypatch.setattr(QtCore.QMetaObject, "invokeMethod", fake_invoke_method)

    direct_cleanup = []
    orig_clear_session = handler._clear_session
    def guarded_clear_session():
        direct_cleanup.append("direct")
        return orig_clear_session()
    handler._clear_session = guarded_clear_session

    is_valid, error_code, response, msg = handler.process_command(
        "CMD=MACH_CMD MID=PROBER-01 TID=202605060659476961 CMD_TYPE=INSTRUCTION LOT_NAME=LOT1.1A INST_NAME=END_LOT"
    )

    assert is_valid is True
    assert error_code == 0
    assert direct_cleanup == []
    assert any(slot == '_clear_session' or slot == 'hide_end_lot_loading' for slot, _ in invoked)


def test_previous_wafer_reports_generate_on_later_start_wafer(tmp_path):
    import Inking_Detection_1 as app_module

    old_tink_dir = app_module.RESOLVED.get('tink_dir')
    app_module.RESOLVED['tink_dir'] = str(tmp_path)
    try:
        control_root = tmp_path / 'TEST'
        device_root = control_root / 'DEV1'
        lot_root = device_root / 'LOT1'
        wafer_1_dir = lot_root / 'wafer_1'
        wafer_2_dir = lot_root / 'wafer_2'
        wafer_1_dir.mkdir(parents=True)
        wafer_2_dir.mkdir(parents=True)

        cmap_path = tmp_path / 'cmap.xml'
        cmap_path.write_text('<root><data><row>0</row></data></root>', encoding='utf-8')

        for wafer_dir in (wafer_1_dir, wafer_2_dir):
            (wafer_dir / 'cmap.xml').write_text('<root><data><row>0</row></data></root>', encoding='utf-8')
            img = np.zeros((120, 120, 3), dtype=np.uint8)
            cv2.rectangle(img, (10, 10), (40, 40), (0, 255, 0), -1)
            cv2.imwrite(str(wafer_dir / 'X0Y0.png'), img)

        class DummyWindow(QtCore.QObject):
            _wafer_control_map_name = 'FET_TEST'
            _wafer_device_name = 'DEV1'
            _wafer_lot_name = 'LOT1'
            _wafer_id = 'wafer_2'
            _wafer_result_summary = {}
            _wafer_result_history = []

            def __init__(self):
                super().__init__()
                self._wafer_results_list = None
                self.session_info = {'wafer_folder': str(wafer_2_dir)}
                self._idc_cmap_source_path = str(cmap_path)

            @QtCore.pyqtSlot(str, int)
            def show_end_lot_loading(self, message='Generating END_LOT reports...', progress=0):
                pass

            @QtCore.pyqtSlot(str, int)
            def update_end_lot_loading(self, message='Generating END_LOT reports...', progress=0):
                pass

            @QtCore.pyqtSlot()
            def hide_end_lot_loading(self):
                pass

            @QtCore.pyqtSlot()
            def _update_wafer_result_list(self):
                return None

            def _resolve_current_wafer_folder(self):
                return str(wafer_2_dir)

            def _parse_die_count_summary(self, die_count_path):
                if not die_count_path or not os.path.exists(die_count_path):
                    return {'pass': 0, 'fail': 0, 'path': die_count_path}
                pass_total = 0
                fail_total = 0
                with open(die_count_path, 'r', encoding='utf-8') as fh:
                    for line in fh:
                        line = line.strip()
                        if line.startswith('PASS='):
                            try:
                                pass_total = int(line.split('=', 1)[1])
                            except ValueError:
                                pass_total = 0
                        elif line.startswith('FAIL='):
                            try:
                                fail_total = int(line.split('=', 1)[1])
                            except ValueError:
                                fail_total = 0
                return {'pass': int(pass_total), 'fail': int(fail_total), 'path': die_count_path}

        dummy = DummyWindow()
        result = app_module.MainWindow._flush_previous_wafer_reports(dummy, 'wafer_1', 'START_WAFER')

        assert result is not None
        assert (wafer_1_dir / 'wafer_t_locations.txt').exists()
        assert (wafer_1_dir / 'die_count.txt').exists()
        assert 'PASS=' in (wafer_1_dir / 'die_count.txt').read_text(encoding='utf-8')

    finally:
        if old_tink_dir is None:
            app_module.RESOLVED.pop('tink_dir', None)
        else:
            app_module.RESOLVED['tink_dir'] = old_tink_dir


def test_end_lot_flush_updates_summary_for_current_wafer(tmp_path):
    import Inking_Detection_1 as app_module

    old_tink_dir = app_module.RESOLVED.get('tink_dir')
    app_module.RESOLVED['tink_dir'] = str(tmp_path)
    try:
        lot_root = tmp_path / 'TEST' / 'DEV1' / 'LOT1'
        wafer_dir = lot_root / 'wafer_6'
        wafer_dir.mkdir(parents=True)

        (wafer_dir / 'cmap.xml').write_text('<root><data><row>0</row></data></root>', encoding='utf-8')
        img = np.zeros((120, 120, 3), dtype=np.uint8)
        cv2.rectangle(img, (10, 10), (40, 40), (0, 255, 0), -1)
        cv2.imwrite(str(wafer_dir / 'X0Y0.png'), img)

        class DummyWindow(QtCore.QObject):
            _wafer_control_map_name = 'FET_TEST'
            _wafer_device_name = 'DEV1'
            _wafer_lot_name = 'LOT1'
            _wafer_id = 'wafer_6'
            _wafer_result_summary = {}
            _wafer_result_history = []

            def __init__(self):
                super().__init__()
                self.session_info = {'wafer_folder': str(wafer_dir)}
                self._idc_cmap_source_path = str(wafer_dir / 'cmap.xml')

            @QtCore.pyqtSlot(str, int)
            def show_end_lot_loading(self, message='Generating END_LOT reports...', progress=0):
                pass

            @QtCore.pyqtSlot(str, int)
            def update_end_lot_loading(self, message='Generating END_LOT reports...', progress=0):
                pass

            @QtCore.pyqtSlot()
            def hide_end_lot_loading(self):
                pass

            @QtCore.pyqtSlot()
            def _update_wafer_result_list(self):
                return None

            def _parse_die_count_summary(self, die_count_path):
                if not die_count_path or not os.path.exists(die_count_path):
                    return {'pass': 0, 'fail': 0, 'path': die_count_path}
                pass_total = 0
                fail_total = 0
                with open(die_count_path, 'r', encoding='utf-8') as fh:
                    for line in fh:
                        line = line.strip()
                        if line.startswith('PASS='):
                            try:
                                pass_total = int(line.split('=', 1)[1])
                            except ValueError:
                                pass_total = 0
                        elif line.startswith('FAIL='):
                            try:
                                fail_total = int(line.split('=', 1)[1])
                            except ValueError:
                                fail_total = 0
                return {'pass': int(pass_total), 'fail': int(fail_total), 'path': die_count_path}

        dummy = DummyWindow()
        result = app_module.MainWindow._flush_previous_wafer_reports(dummy, 'wafer_6', 'END_LOT')

        assert result is not None
        assert dummy._wafer_result_summary['wafer_6']['trigger'] == 'END_LOT'
        assert 'wafer_6' in dummy._wafer_result_history
    finally:
        if old_tink_dir is None:
            app_module.RESOLVED.pop('tink_dir', None)
        else:
            app_module.RESOLVED['tink_dir'] = old_tink_dir


def test_end_lot_loading_auto_hides_after_final_ready_state(monkeypatch):
    import Inking_Detection_1 as app_module

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    calls = []
    real_single_shot = QtCore.QTimer.singleShot

    def fake_single_shot(ms, func=None, *args):
        calls.append((ms, func, args))
        return None

    monkeypatch.setattr(QtCore.QTimer, 'singleShot', staticmethod(fake_single_shot))

    win = app_module.MainWindow()
    win.update_end_lot_loading('Finished', 100)

    hide_calls = [
        (ms, fn)
        for ms, fn, _args in calls
        if callable(fn) and getattr(fn, '__name__', None) == 'hide_end_lot_loading'
    ]

    assert hide_calls, 'final ready state should schedule auto-hide'
    assert all(0 < ms <= 1000 for ms, _fn in hide_calls)
    assert win._end_lot_loading_dialog is None or win._end_lot_loading_dialog.message() in ('', 'Generating END_LOT reports...')

    monkeypatch.setattr(QtCore.QTimer, 'singleShot', staticmethod(real_single_shot))
