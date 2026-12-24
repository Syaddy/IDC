import json
import os
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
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


def test_reference_box_remains_visible_without_detector_or_grid(monkeypatch):
    import Inking_Detection_1 as appmodule

    monkeypatch.setattr(appmodule.utils, "calculate_blur_percentage", lambda _frame: (0.0, 100.0))
    drawn_refs = []
    frame = np.zeros((24, 32, 3), dtype=np.uint8)
    window = SimpleNamespace(
        camera=SimpleNamespace(get_frame=lambda: frame),
        view_cx=16.0,
        view_cy=12.0,
        frame_id=0,
        frame_count=0,
        last_fps_time=float("inf"),
        fps_lbl=SimpleNamespace(setText=lambda _text: None),
        blur_lbl=SimpleNamespace(setText=lambda _text: None),
        detector=None,
        _saved_ref_box1=(2, 2, 10, 10),
        _saved_ref_box2=None,
        _saved_ref_box3=None,
        _current_inspection_mode="Die Count",
        grid_check=SimpleNamespace(isChecked=lambda: False),
        _hide_prev_grid=True,
        _proj_pairs_cache=[],
        _die_count_greyscale_results={1: {"pass": 1}},
        _ref_box_turn_red=False,
        ref_lbl=SimpleNamespace(setText=lambda _text: None),
        _draw_handles_if_needed=lambda _frame: None,
        _draw_ref1_box=lambda _frame, box, **_kwargs: drawn_refs.append(box),
        _draw_ref_box=lambda *_args, **_kwargs: None,
        _draw_hint=lambda _frame: None,
        _try_autoload_model=lambda: None,
        _show_frame=lambda _frame: None,
    )

    MainWindow._on_update_frame(window)

    assert drawn_refs == [(2, 2, 10, 10)]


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


def test_pdpw_toolbar_label_uses_total_from_t_locations_report(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    report_path = tmp_path / "wafer_t_locations.txt"
    report_path.write_text("# Total T locations: 1000\n", encoding="utf-8")
    window = SimpleNamespace(
        _last_generated_t_locations_report=str(report_path),
        pdpw_lbl=QtWidgets.QLabel("PDPW: -"),
    )

    MainWindow._show_pdpw_from_t_locations_report(window)

    assert window.pdpw_lbl.text() == "PDPW:1000"
    assert not window.pdpw_lbl.isHidden()


def test_idc_reuses_existing_active_die_location_report(tmp_path, monkeypatch):
    report_path = tmp_path / "wafer_t_locations.txt"
    original_contents = "# Total T locations: 321\nX1Y2\n"
    report_path.write_text(original_contents, encoding="utf-8")
    handler = EndLotCommand()
    monkeypatch.setattr(handler, "_resolve_control_map_report_folder", lambda: str(tmp_path))
    monkeypatch.setattr(
        handler,
        "_extract_t_locations_from_cmap",
        lambda _path: pytest.fail("must not regenerate when the report already exists"),
    )

    result = MainWindow._get_or_create_idc_t_locations_report(
        SimpleNamespace(), handler, "missing-cmap.xml", "generated-cmap.xml"
    )

    assert result == str(report_path)
    assert report_path.read_text(encoding="utf-8") == original_contents


def test_idc_generates_active_die_location_report_when_missing(tmp_path, monkeypatch):
    cmap_path = tmp_path / "cmap.xml"
    cmap_path.write_text("<root><data><row>0T.</row><row>T</row></data></root>", encoding="utf-8")
    handler = EndLotCommand()
    monkeypatch.setattr(handler, "_resolve_control_map_report_folder", lambda: str(tmp_path))

    result = MainWindow._get_or_create_idc_t_locations_report(
        SimpleNamespace(), handler, str(cmap_path), "generated-cmap.xml"
    )

    assert result == str(tmp_path / "wafer_t_locations.txt")
    assert "# Total T locations: 3" in (tmp_path / "wafer_t_locations.txt").read_text(encoding="utf-8")


def test_idc_output_dir_uses_safe_fallback_when_expected_path_is_a_file(tmp_path):
    conflicting_path = tmp_path / "FET_TEST_IDC"
    conflicting_path.write_text("keep this file", encoding="utf-8")

    output_dir = Path(MainWindow._ensure_idc_cmap_output_dir(str(tmp_path), "FET_TEST"))

    assert output_dir == tmp_path / "FET_TEST_IDC_Generated"
    assert output_dir.is_dir()
    assert conflicting_path.read_text(encoding="utf-8") == "keep this file"


def test_wafer_result_list_accepts_new_die_count_format_without_fail_field(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    wafer_dir = tmp_path / "wafer"
    wafer_dir.mkdir()
    (wafer_dir / "die_count.txt").write_text(
        "# Die count summary\n"
        "TOTAL=4733\n"
        "PASS=46\n"
        "GOOD DIE COUNT=4687\n",
        encoding="utf-8",
    )

    win = MainWindow()
    win.wafer_results_list = QtWidgets.QListWidget()
    win._wafer_result_summary = {
        "1": {"pass": 46, "total": 4733, "path": str(wafer_dir), "trigger": "END_LOT"}
    }

    win._update_wafer_result_list()

    texts = [win.wafer_results_list.item(i).text() for i in range(win.wafer_results_list.count())]
    assert texts[0] == "WFR | Good Die Count"
    assert texts[1] == "✅ 1 | 4687"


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


def test_die_count_reference_validation_uses_selected_box_count():
    win = MainWindow.__new__(MainWindow)
    win._current_inspection_mode = "Die Count"
    win._saved_ref_box1 = (1, 2, 3, 4)
    win._saved_ref_box2 = None
    win._saved_ref_box3 = None

    win._selected_ref_count = 1
    assert win._get_required_ref_count() == 1
    assert win.count_drawn_refs() == 1
    assert win._required_refs_drawn() is True

    win._selected_ref_count = 2
    assert win._get_required_ref_count() == 2
    assert win._required_refs_drawn() is False

    win._saved_ref_box2 = (5, 6, 7, 8)
    assert win.count_drawn_refs() == 2
    assert win._required_refs_drawn() is True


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


def test_end_lot_writes_wafer_ids_using_parent_stem_for_split_lot_id(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    lot_folder = tmp_path / "LOT1.1A"
    first_wafer = lot_folder / "1"
    final_wafer = lot_folder / "2"
    first_wafer.mkdir(parents=True)
    final_wafer.mkdir()
    for wafer_folder in (first_wafer, final_wafer):
        (wafer_folder / "die_count.txt").write_text("PASS=2\nFAIL=1\nTOTAL=3\n", encoding="utf-8")
        (wafer_folder / "wafer_t_locations.txt").write_text(
            "# Total T locations: 10\nX0Y0\nX1Y1\n", encoding="utf-8"
        )
    (lot_folder / "lot_summary.json").write_text(json.dumps({
        "LotId": "LOT1.1A",
        "WaferIDs": ["LOT1.1A.1", "LOT1.1A.2"],
        "GoodDieCount": ["99", "88"],
    }), encoding="utf-8")

    win = MainWindow()
    win._wafer_result_summary = {}
    win._wafer_lot_name = "LOT1.1A"
    win._wafer_device_name = "DEV1"
    win._wafer_control_map_name = "FET_TEST"

    handler = EndLotCommand(main_window=win)
    json_path = handler._write_lot_summary_json(str(final_wafer), send_to_api=False)

    assert json_path is not None
    data = json.loads(Path(json_path).read_text(encoding="utf-8"))
    assert data["LotId"] == "LOT1.1A"
    assert data["WaferIDs"] == ["LOT1.1", "LOT1.2"]
    assert data["GoodDieCount"] == ["99", "8"]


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


def test_end_lot_process_command_rewrites_stale_json_with_current_pdpw_before_api(tmp_path, monkeypatch, caplog):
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
    send_flow = []

    def fake_preview(payload):
        send_flow.append(('preview', handler._format_lot_summary_preview(payload)))
        return True

    def finish_final_report(_wafer_folder, _t_report):
        (wafer_folder / "die_count.txt").write_text(
            "TOTAL=10\nPASS=2\nFAIL=8\nGOOD DIE COUNT=8\n",
            encoding="utf-8",
        )
        return str(wafer_folder / "die_count.txt")

    def fake_send(json_path, payload=None):
        send_flow.append(('send', None))
        sent_payloads.append(json.loads(Path(json_path).read_text(encoding="utf-8")))
        return True, "API OK"

    monkeypatch.setattr(handler, "_write_die_count_report", finish_final_report)
    monkeypatch.setattr(handler, "_show_lot_summary_preview", fake_preview)
    monkeypatch.setattr(handler, "_send_lot_summary_json_to_api", fake_send)

    raw_cmd = "CMD=MACH_CMD MID=PROBER-01 TID=202605060659476961 CMD_TYPE=INSTRUCTION LOT_NAME=LOT1 INST_NAME=END_LOT"
    ok, code, response, status = handler.process_command(raw_cmd)

    assert ok is True
    assert code == 0
    assert sent_payloads
    assert sent_payloads[0]["GoodDieCount"] == ["8"]
    assert json.loads(stale_json.read_text(encoding="utf-8"))["GoodDieCount"] == ["8"]
    assert [item[0] for item in send_flow] == ["preview", "send"]
    assert "LOT1.1 | 8" in send_flow[0][1]
    assert "Operator choice: SEND NOW | lot=LOT1" in caplog.text


def test_end_lot_dont_send_yet_saves_json_without_calling_api(tmp_path, monkeypatch, caplog):
    lot_folder = tmp_path / "LOT1"
    wafer_folder = lot_folder / "1"
    wafer_folder.mkdir(parents=True)
    report_path = wafer_folder / "die_count.txt"
    report_path.write_text(
        "TOTAL=10\nPASS=2\nFAIL=8\nGOOD DIE COUNT=8\n",
        encoding="utf-8",
    )
    (wafer_folder / "wafer_t_locations.txt").write_text(
        "# Total T locations: 10\n" + "\n".join(f"X{i}Y{i}" for i in range(10)),
        encoding="utf-8",
    )
    window = SimpleNamespace(
        _resolve_current_wafer_folder=lambda: str(wafer_folder),
        _wafer_lot_name="LOT1",
        _wafer_device_name="DEV1",
        _wafer_result_summary={"1": {"pass": 2, "fail": 8, "total": 10, "path": str(wafer_folder)}},
        _wafer_result_history=["1"],
        config={},
    )
    handler = EndLotCommand(main_window=window)
    api_calls = []

    monkeypatch.setattr(handler, "_wait_for_pending_wafer_generations", lambda: True)
    monkeypatch.setattr(handler, "_run_end_lot_reports", lambda _folder: str(report_path))
    monkeypatch.setattr(handler, "_ensure_all_wafer_reports", lambda *_args: True)
    monkeypatch.setattr(handler, "_refresh_wafer_result_table_from_reports", lambda *_args: True)
    monkeypatch.setattr(handler, "_get_wafers_marked_for_rerun", lambda: [])
    monkeypatch.setattr(handler, "_get_wafers_with_good_die_count_equal_pdpw", lambda *_args: [])
    monkeypatch.setattr(handler, "_get_wafers_below_good_die_threshold", lambda *_args: [])
    monkeypatch.setattr(handler, "_show_lot_summary_preview", lambda _payload: False)
    monkeypatch.setattr(
        handler,
        "_send_lot_summary_once",
        lambda *_args: api_calls.append("send"),
    )

    ok, _code, _response, _status = handler.process_command(
        "CMD=MACH_CMD LOT_NAME=LOT1 INST_NAME=END_LOT"
    )

    saved_json = lot_folder / "lot_summary.json"
    assert ok is True
    assert saved_json.is_file()
    assert json.loads(saved_json.read_text(encoding="utf-8"))["GoodDieCount"] == ["8"]
    assert api_calls == []
    assert handler._last_lot_json_status["status"] == "DEFERRED"
    assert "still be acknowledged to Mapper" not in handler._last_lot_json_status["message"]
    assert "RUN state" not in handler._last_lot_json_status["message"]
    assert "Operator choice: DON'T SEND YET | lot=LOT1" in caplog.text


def test_end_lot_deferred_result_shows_fail_without_retry_button(monkeypatch):
    popup_calls = []
    monkeypatch.setattr(
        QtWidgets.QMessageBox,
        "information",
        lambda *_args: popup_calls.append(("information", _args)),
    )
    monkeypatch.setattr(
        QtWidgets.QMessageBox,
        "warning",
        lambda *_args: popup_calls.append(("warning", _args)),
    )

    MainWindow.show_end_lot_result(
        SimpleNamespace(_end_lot_loading_dialog=None),
        "DEFERRED",
        "JSON saved, but not sent to PROMIS.",
    )

    assert len(popup_calls) == 1
    kind, args = popup_calls[0]
    assert kind == "warning"
    assert args[1] == "PROMIS Update"
    assert args[2] == "FAIL\n\nData saved but not sent to PROMIS."
    assert args[3] == QtWidgets.QMessageBox.Ok


def test_end_lot_deferred_result_offers_retry_for_saved_json(tmp_path, monkeypatch):
    import Inking_Detection_1 as appmodule

    json_path = tmp_path / "lot_summary.json"
    json_path.write_text("{}", encoding="utf-8")
    captured = {"buttons": []}
    retry_calls = []

    class FakeMessageBox:
        Warning = 1
        NoButton = 0
        ActionRole = 2
        AcceptRole = 3

        def __init__(self, *_args):
            self._retry_button = None

        def addButton(self, label, _role):
            captured["buttons"].append(label)
            button = object()
            if label == "Retry":
                self._retry_button = button
            return button

        def exec_(self):
            pass

        def clickedButton(self):
            return self._retry_button

    monkeypatch.setattr(appmodule.QtWidgets, "QMessageBox", FakeMessageBox)
    window = SimpleNamespace(
        _end_lot_loading_dialog=None,
        _last_lot_json_status={"status": "DEFERRED", "path": str(json_path)},
        retry_end_lot_update=lambda: retry_calls.append(True),
    )

    MainWindow.show_end_lot_result(window, "DEFERRED", "Data saved but not sent to PROMIS.")

    assert captured["buttons"] == ["Retry", "OK"]
    assert retry_calls == [True]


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


def test_end_lot_api_uses_configured_ca_bundle(tmp_path, monkeypatch, caplog):
    import requests

    ca_bundle = str(tmp_path / "internal-ca.pem")
    handler = EndLotCommand(config={
        "network": {
            "lot_summary_api_url": "https://example.test/api/lot-summary",
            "lot_summary_api_ca_bundle": ca_bundle,
        }
    })
    sent = {}

    class Response:
        status_code = 200

        @staticmethod
        def raise_for_status():
            return None

    def fake_post(url, **kwargs):
        sent["url"] = url
        sent.update(kwargs)
        return Response()

    monkeypatch.setattr(requests, "post", fake_post)

    payload = {"UserId": "INK000", "Pwd": "test-secret", "LotId": "LOT1"}
    ok, message = handler._send_lot_summary_json_to_api("unused.json", payload=payload)

    assert ok is True
    assert message == "HTTP 200"
    assert sent["verify"] == ca_bundle
    assert "[END_LOT] Lot summary JSON sent successfully to API: HTTP 200" in caplog.text
    assert "[LOT_SUMMARY_API] Sending lot summary JSON to API: POST https://example.test/api/lot-summary" in caplog.text
    assert '"LotId": "LOT1"' in caplog.text
    assert '"Pwd": "[REDACTED]"' in caplog.text
    assert "test-secret" not in caplog.text
    assert sent["json"] == payload


def test_end_lot_api_uses_default_tls_verification_without_ca_override():
    handler = EndLotCommand(config={"network": {}})

    assert handler._get_lot_summary_api_ca_bundle() is True


def test_end_lot_api_can_match_postman_tls_verification_off(monkeypatch, caplog):
    import requests

    handler = EndLotCommand(config={
        "network": {
            "lot_summary_api_url": "https://example.test/api/lot-summary",
            "lot_summary_api_verify_tls": False,
        }
    })
    sent = {}

    class Response:
        status_code = 204
        text = ""

        @staticmethod
        def raise_for_status():
            return None

    def fake_post(url, **kwargs):
        sent.update(kwargs)
        return Response()

    monkeypatch.setattr(requests, "post", fake_post)

    ok, message = handler._send_lot_summary_json_to_api(
        "unused.json",
        payload={"LotId": "LOT1", "Pwd": "test-secret"},
    )

    assert ok is True
    assert message == "HTTP 204"
    assert sent["verify"] is False
    assert "TLS certificate verification is DISABLED" in caplog.text
    assert "test-secret" not in caplog.text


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


def test_end_lot_json_includes_final_wafer_before_api_send(tmp_path, monkeypatch):
    lot_folder = tmp_path / "LOT9"
    wafer_1 = lot_folder / "1"
    wafer_2 = lot_folder / "2"
    wafer_1.mkdir(parents=True)
    wafer_2.mkdir(parents=True)
    (wafer_1 / "die_count.txt").write_text("PASS=3\nFAIL=1\nTOTAL=10\n", encoding="utf-8")
    (wafer_1 / "wafer_t_locations.txt").write_text("# Total T locations: 10\n", encoding="utf-8")
    (wafer_2 / "die_count.txt").write_text("PASS=1\nFAIL=1\nTOTAL=10\n", encoding="utf-8")
    (wafer_2 / "wafer_t_locations.txt").write_text("# Total T locations: 10\n", encoding="utf-8")

    events = []
    table_snapshot = []

    def refresh_table():
        events.append("table")
        table_snapshot.append(dict(main_window._wafer_result_summary))

    main_window = SimpleNamespace(
        _wafer_lot_name="LOT9",
        _wafer_device_name="DEV9",
        _wafer_control_map_name="FET_TEST",
        _wafer_id="2",
        _prev_wafer_id="2",
        _wafer_generation_status={},
        _wafer_result_summary={"1": {"pass": 3, "fail": 1}},
        _wafer_result_history=["1"],
        _update_wafer_result_list=refresh_table,
        _resolve_current_wafer_folder=lambda: str(wafer_2),
    )
    handler = EndLotCommand(main_window=main_window)
    submitted = []
    report_generation = []

    def finish_last_wafer(wafer_folder):
        report_generation.append(wafer_folder)
        events.append("count")
        report_path = Path(wafer_folder) / "die_count.txt"
        report_path.write_text("PASS=4\nFAIL=2\nTOTAL=10\n", encoding="utf-8")
        return str(report_path)

    monkeypatch.setattr(handler, "_run_end_lot_reports", finish_last_wafer)
    write_summary_json = handler._write_lot_summary_json

    def write_json_after_table(*args, **kwargs):
        events.append("json")
        return write_summary_json(*args, **kwargs)

    monkeypatch.setattr(handler, "_write_lot_summary_json", write_json_after_table)

    def fake_send(json_path, payload=None):
        assert events.index("count") < events.index("table") < events.index("json")
        assert report_generation == [str(wafer_2)]
        assert (wafer_2 / "die_count.txt").is_file()
        submitted.append(json.loads(Path(json_path).read_text(encoding="utf-8")))
        events.append("api")
        return True, "API OK"

    monkeypatch.setattr(handler, "_send_lot_summary_json_to_api", fake_send)
    ok, code, _response, _status = handler.process_command(
        "CMD=MACH_CMD LOT_NAME=LOT9 INST_NAME=END_LOT"
    )

    assert ok is True
    assert code == 0
    assert len(submitted) == 1
    assert submitted[0]["WaferIDs"] == ["LOT9.1", "LOT9.2"]
    assert submitted[0]["GoodDieCount"] == ["7", "6"]
    assert table_snapshot[0]["2"]["pass"] == 4
    assert table_snapshot[0]["2"]["path"] == str(wafer_2)
    assert table_snapshot[0]["1"]["pass"] == 3
    assert events.index("count") < events.index("table") < events.index("json") < events.index("api")


def test_end_lot_blocks_api_when_final_json_count_is_stale(tmp_path, monkeypatch):
    lot_folder = tmp_path / "LOT9"
    wafer_folder = lot_folder / "1"
    wafer_folder.mkdir(parents=True)
    (wafer_folder / "wafer_t_locations.txt").write_text(
        "# Total T locations: 10\nX0Y0\nX1Y1\n", encoding="utf-8"
    )
    json_path = lot_folder / "lot_summary.json"
    main_window = SimpleNamespace(
        _wafer_lot_name="LOT9",
        _wafer_device_name="DEV9",
        _wafer_control_map_name="FET_TEST",
        _wafer_id="1",
        _prev_wafer_id="1",
        _wafer_generation_status={},
        _wafer_result_summary={},
        _wafer_result_history=[],
        _resolve_current_wafer_folder=lambda: str(wafer_folder),
        _update_wafer_result_list=lambda: None,
    )
    handler = EndLotCommand(main_window=main_window)

    def finish_last_wafer(folder):
        report_path = Path(folder) / "die_count.txt"
        report_path.write_text("PASS=4\nFAIL=2\nTOTAL=10\n", encoding="utf-8")
        return str(report_path)

    def write_stale_json(*_args, **_kwargs):
        json_path.write_text(json.dumps({
            "LotId": "LOT9",
            "WaferIDs": ["LOT9.1"],
            "GoodDieCount": ["999"],
        }), encoding="utf-8")
        return str(json_path)

    send_calls = []
    monkeypatch.setattr(handler, "_run_end_lot_reports", finish_last_wafer)
    monkeypatch.setattr(handler, "_write_lot_summary_json", write_stale_json)
    monkeypatch.setattr(handler, "_send_lot_summary_json_to_api", lambda *args, **kwargs: send_calls.append(args))

    ok, _code, _response, _status = handler.process_command(
        "CMD=MACH_CMD LOT_NAME=LOT9 INST_NAME=END_LOT"
    )

    assert ok is True
    assert send_calls == []
    assert main_window._last_lot_json_status["status"] == "FAIL"


def test_end_lot_blocks_api_when_any_wafer_good_die_count_is_below_50_percent(tmp_path, monkeypatch, caplog):
    lot_folder = tmp_path / "LOT1"
    wafer_1 = lot_folder / "1"
    wafer_2 = lot_folder / "2"
    wafer_3 = lot_folder / "3"
    for wafer in (wafer_1, wafer_2, wafer_3):
        wafer.mkdir(parents=True)
    (wafer_1 / "die_count.txt").write_text("PASS=21\nFAIL=4712\nTOTAL=4733\n", encoding="utf-8")
    (wafer_1 / "wafer_t_locations.txt").write_text("# Total T locations: 4733\n", encoding="utf-8")
    # This wafer's local report is smaller, but the control map PDPW is 4733.
    (wafer_2 / "die_count.txt").write_text("PASS=0\nFAIL=30\nTOTAL=30\n", encoding="utf-8")
    (wafer_2 / "wafer_t_locations.txt").write_text("# Total T locations: 30\n", encoding="utf-8")
    (wafer_3 / "die_count.txt").write_text("PASS=4724\nFAIL=9\nTOTAL=4733\n", encoding="utf-8")
    (wafer_3 / "wafer_t_locations.txt").write_text("# Total T locations: 4733\n", encoding="utf-8")
    (tmp_path / "wafer_t_locations.txt").write_text("# Total T locations: 4733\n", encoding="utf-8")

    main_window = SimpleNamespace(
        _wafer_lot_name="LOT1",
        _wafer_device_name="DEV1",
        _wafer_control_map_name="FET_TEST",
        _wafer_id="3",
        _prev_wafer_id="3",
        _wafer_generation_status={},
        _wafer_result_summary={},
        _wafer_result_history=[],
        _resolve_current_wafer_folder=lambda: str(wafer_3),
        _update_wafer_result_list=lambda: None,
    )
    handler = EndLotCommand(main_window=main_window)
    send_calls = []

    monkeypatch.setattr(handler, "_resolve_control_map_report_folder", lambda: str(tmp_path))

    def preserve_reports(wafer_folder):
        return str(Path(wafer_folder) / "die_count.txt")

    monkeypatch.setattr(handler, "_run_end_lot_reports", preserve_reports)
    monkeypatch.setattr(handler, "_send_lot_summary_json_to_api", lambda *args, **kwargs: send_calls.append(args))

    ok, _code, _response, _status = handler.process_command(
        "CMD=MACH_CMD LOT_NAME=LOT1 INST_NAME=END_LOT"
    )

    assert ok is True
    assert send_calls == []
    assert handler._last_lot_json_status["status"] == "FAIL"
    assert handler._last_lot_json_status["message"] == (
        "IDC Fail Update All Good Die Count to Promis.\n\n"
        "Wafer 2 not run IDC yet.\n\nWafer 3 is low yield."
    )
    assert "[END_LOT] API send blocked: IDC Fail Update All Good Die Count to Promis." in caplog.text
    assert "Wafer 2 not run IDC yet.\n\nWafer 3 is low yield." in caplog.text


def test_end_lot_reports_rerun_and_below_50_percent_wafers_together(tmp_path, monkeypatch, caplog):
    lot_folder = tmp_path / "LOT1"
    wafer_1 = lot_folder / "1"
    wafer_2 = lot_folder / "2"
    wafer_3 = lot_folder / "3"
    wafer_4 = lot_folder / "4"
    for wafer in (wafer_1, wafer_2, wafer_3, wafer_4):
        wafer.mkdir(parents=True)
    (wafer_1 / "die_count.txt").write_text("PASS=200\nFAIL=4533\nTOTAL=4733\n", encoding="utf-8")
    (wafer_1 / "wafer_t_locations.txt").write_text("# Total T locations: 4733\n", encoding="utf-8")
    (wafer_2 / "die_count.txt").write_text("PASS=0\nFAIL=30\nTOTAL=30\n", encoding="utf-8")
    (wafer_2 / "wafer_t_locations.txt").write_text("# Total T locations: 30\n", encoding="utf-8")
    (wafer_3 / "die_count.txt").write_text("PASS=0\nFAIL=4733\nTOTAL=4733\n", encoding="utf-8")
    (wafer_3 / "wafer_t_locations.txt").write_text("# Total T locations: 4733\n", encoding="utf-8")
    (wafer_4 / "die_count.txt").write_text("PASS=4300\nFAIL=433\nTOTAL=4733\n", encoding="utf-8")
    (wafer_4 / "wafer_t_locations.txt").write_text("# Total T locations: 4733\n", encoding="utf-8")
    (tmp_path / "wafer_t_locations.txt").write_text("# Total T locations: 4733\n", encoding="utf-8")

    main_window = SimpleNamespace(
        _wafer_lot_name="LOT1",
        _wafer_device_name="DEV1",
        _wafer_control_map_name="FET_TEST",
        _wafer_id="3",
        _prev_wafer_id="3",
        _wafer_generation_status={},
        _wafer_result_summary={
            "1": {"pass": 200, "path": str(wafer_1)},
            "2": {"pass": 0, "path": str(wafer_2)},
            "3": {"pass": 0, "path": str(wafer_3)},
            "4": {"pass": 4300, "path": str(wafer_4)},
        },
        _wafer_result_history=["1", "2", "3", "4"],
        _resolve_current_wafer_folder=lambda: str(wafer_3),
        _update_wafer_result_list=lambda: None,
        _format_wafer_display_name=lambda wafer_id: str(wafer_id),
    )
    handler = EndLotCommand(main_window=main_window)
    send_calls = []

    monkeypatch.setattr(handler, "_resolve_control_map_report_folder", lambda: str(tmp_path))
    monkeypatch.setattr(
        handler,
        "_run_end_lot_reports",
        lambda folder: str(Path(folder) / "die_count.txt"),
    )
    monkeypatch.setattr(handler, "_send_lot_summary_json_to_api", lambda *args, **kwargs: send_calls.append(args))

    ok, _code, _response, _status = handler.process_command(
        "CMD=MACH_CMD LOT_NAME=LOT1 INST_NAME=END_LOT"
    )

    expected_message = (
        "IDC Fail Update All Good Die Count to Promis.\n\n"
        "Wafer 2 and wafer 3 not run IDC yet.\n\nWafer 4 is low yield."
    )
    assert ok is True
    assert send_calls == []
    assert handler._last_lot_json_status["status"] == "FAIL"
    assert handler._last_lot_json_status["message"] == expected_message
    assert "[END_LOT] API send blocked: " + expected_message in caplog.text


def test_good_die_threshold_allows_exactly_50_percent(tmp_path):
    wafer_folder = tmp_path / "5"
    wafer_folder.mkdir()
    (wafer_folder / "die_count.txt").write_text("PASS=5\nFAIL=5\nTOTAL=10\n", encoding="utf-8")
    (wafer_folder / "wafer_t_locations.txt").write_text("# Total T locations: 10\n", encoding="utf-8")
    handler = EndLotCommand()

    low_ratio_wafers = handler._get_wafers_below_good_die_threshold(
        str(tmp_path), "LOT1", {"WaferIDs": ["LOT1.5"], "GoodDieCount": ["5"]}
    )

    assert low_ratio_wafers == []


def test_good_die_threshold_flags_counts_below_50_percent(tmp_path):
    wafer_folder = tmp_path / "5"
    wafer_folder.mkdir()
    (wafer_folder / "die_count.txt").write_text("PASS=6\nFAIL=4\nTOTAL=10\n", encoding="utf-8")
    (wafer_folder / "wafer_t_locations.txt").write_text("# Total T locations: 10\n", encoding="utf-8")
    handler = EndLotCommand()

    low_ratio_wafers = handler._get_wafers_below_good_die_threshold(
        str(tmp_path), "LOT1", {"WaferIDs": ["LOT1.5"], "GoodDieCount": ["4"]}
    )

    assert low_ratio_wafers == [("5", 0.4)]


def test_equal_good_die_count_and_pdpw_triggers_rerun_popup_even_when_pass_is_nonzero(tmp_path, monkeypatch):
    lot_folder = tmp_path / 'LOT1'
    wafer_folder = lot_folder / '1'
    wafer_folder.mkdir(parents=True)
    (wafer_folder / 'die_count.txt').write_text('PASS=5\nFAIL=10\nTOTAL=15\n', encoding='utf-8')
    (wafer_folder / 'wafer_t_locations.txt').write_text('# Total T locations: 15\n', encoding='utf-8')
    (tmp_path / 'wafer_t_locations.txt').write_text('# Total T locations: 10\n', encoding='utf-8')
    handler = EndLotCommand()
    monkeypatch.setattr(handler, '_resolve_control_map_report_folder', lambda: str(tmp_path))

    matching_wafers = handler._get_wafers_with_good_die_count_equal_pdpw(
        str(lot_folder),
        'LOT1',
        {'WaferIDs': ['LOT1.1'], 'GoodDieCount': ['10']},
    )

    assert matching_wafers == ['1']
    assert handler._lot_validation_failure_message(matching_wafers, []) == (
        'IDC Fail Update All Good Die Count to Promis.\n\nWafer 1 not run IDC yet.'
    )


def test_end_lot_result_popup_displays_specific_failure_reason(monkeypatch):
    captured = {}
    monkeypatch.setattr(
        QtWidgets.QMessageBox,
        "warning",
        lambda *_args: captured.setdefault("text", _args[2]),
    )
    window = SimpleNamespace(_end_lot_loading_dialog=None)
    reason = (
        "IDC Fail Update All Good Die Count to Promis.\n\n"
        "Wafer 2 and wafer 3 are low yield."
    )

    MainWindow.show_end_lot_result(window, "FAIL", reason)

    assert captured["text"] == f"FAIL\n\n{reason}"


def test_end_lot_payload_preview_can_defer_submission(monkeypatch):
    import Inking_Detection_1 as appmodule

    captured = {"buttons": []}

    class FakeMessageBox:
        Information = 1
        AcceptRole = 2
        RejectRole = 3

        def __init__(self, _parent):
            self._defer_button = None

        def setIcon(self, _icon):
            pass

        def setWindowTitle(self, title):
            captured["title"] = title

        def setText(self, text):
            captured["text"] = text

        def addButton(self, label, _role):
            captured["buttons"].append(label)
            button = object()
            if label == "Don't Send Yet":
                self._defer_button = button
            return button

        def setDefaultButton(self, _button):
            pass

        def exec_(self):
            pass

        def clickedButton(self):
            return self._defer_button

    monkeypatch.setattr(appmodule.QtWidgets, "QMessageBox", FakeMessageBox)
    window = SimpleNamespace()

    send_now = MainWindow.show_end_lot_payload_preview(
        window,
        "Lot: LOT1\nLOT1.1 | 8",
    )

    assert send_now is False
    assert window._end_lot_payload_send_now is False
    assert captured["title"] == "PROMIS Data Review"
    assert captured["buttons"] == ["OK", "Don't Send Yet"]
    assert "LOT1.1 | 8" in captured["text"]


def test_end_lot_preview_choice_false_defers_api_submission():
    handler = EndLotCommand()
    handler.main_window = SimpleNamespace(
        thread=lambda: QtCore.QThread.currentThread(),
        isVisible=lambda: True,
        show_end_lot_payload_preview=lambda _message: False,
    )

    assert handler._show_lot_summary_preview({"LotId": "LOT1"}) is False


def test_end_lot_preview_does_not_auto_approve_when_main_window_hidden():
    handler = EndLotCommand()
    handler.main_window = SimpleNamespace(
        thread=lambda: QtCore.QThread.currentThread(),
        isVisible=lambda: False,
        show_end_lot_payload_preview=lambda _message: True,
    )

    assert handler._show_lot_summary_preview({"LotId": "LOT1"}) is None


def test_end_lot_preview_invocation_failure_does_not_default_to_send(monkeypatch, caplog):
    handler = EndLotCommand()
    handler.main_window = SimpleNamespace(
        thread=lambda: QtCore.QThread(),
        _end_lot_payload_send_now=False,
        show_end_lot_payload_preview=lambda _message: True,
    )
    monkeypatch.setattr(
        QtCore.QMetaObject,
        "invokeMethod",
        staticmethod(lambda *_args, **_kwargs: False),
    )

    send_now = handler._show_lot_summary_preview({"LotId": "LOT1"})

    assert send_now is None
    assert "Could not show lot summary preview" in caplog.text


def test_end_lot_preview_uses_blocking_signal_when_invoke_method_fails(monkeypatch):
    handler = EndLotCommand()
    captured = {}

    class PreviewSignal:
        def emit(self, message):
            captured["message"] = message
            handler.main_window._end_lot_payload_send_now = True

    handler.main_window = SimpleNamespace(
        thread=lambda: QtCore.QThread(),
        _end_lot_payload_send_now=False,
        show_end_lot_payload_preview=lambda _message: True,
        signal_show_end_lot_payload_preview=PreviewSignal(),
    )
    monkeypatch.setattr(
        QtCore.QMetaObject,
        "invokeMethod",
        staticmethod(lambda *_args, **_kwargs: False),
    )

    send_now = handler._show_lot_summary_preview({"LotId": "LOT1"})

    assert send_now is True
    assert "Lot: LOT1" in captured["message"]


def test_end_lot_result_popup_displays_combined_rerun_and_low_ratio_reason(monkeypatch):
    captured = {}
    monkeypatch.setattr(
        QtWidgets.QMessageBox,
        "warning",
        lambda *_args: captured.setdefault("text", _args[2]),
    )
    window = SimpleNamespace(_end_lot_loading_dialog=None)
    reason = (
        "IDC Fail Update All Good Die Count to Promis.\n\n"
        "Wafer 2 and wafer 3 not run IDC yet.\n\nWafer 4 is low yield."
    )

    MainWindow.show_end_lot_result(window, "FAIL", reason)

    assert captured["text"] == f"FAIL\n\n{reason}"


def test_end_lot_result_popup_uses_generic_reason_for_api_connection_failure(monkeypatch):
    captured = {}
    monkeypatch.setattr(
        QtWidgets.QMessageBox,
        "warning",
        lambda *_args: captured.setdefault("text", _args[2]),
    )
    window = SimpleNamespace(_end_lot_loading_dialog=None)

    MainWindow.show_end_lot_result(
        window,
        "FAIL",
        "Lot summary could not be updated to PROMIS. Please check the connection or application log.",
    )

    assert captured["text"] == "FAIL\n\nIDC Fail Update All Good Die Count to Promis"


def test_end_lot_success_popup_has_only_ok_button(monkeypatch):
    captured = {}
    monkeypatch.setattr(
        QtWidgets.QMessageBox,
        "information",
        lambda *_args: captured.setdefault("args", _args),
    )

    MainWindow.show_end_lot_result(
        SimpleNamespace(_end_lot_loading_dialog=None),
        "SUCCESS",
        "Lot summary has been successfully updated to PROMIS.",
    )

    assert captured["args"][1] == "PROMIS Update"
    assert captured["args"][3] == QtWidgets.QMessageBox.Ok


def test_end_lot_connection_failure_popup_offers_retry_for_saved_json(tmp_path, monkeypatch):
    import Inking_Detection_1 as appmodule

    json_path = tmp_path / "lot_summary.json"
    json_path.write_text("{}", encoding="utf-8")
    retry_calls = []
    captured = {"buttons": []}

    class FakeMessageBox:
        Warning = 1
        NoButton = 0
        ActionRole = 2
        AcceptRole = 3

        def __init__(self, *_args):
            self._retry_button = None

        def addButton(self, label, _role):
            captured["buttons"].append(label)
            button = object()
            if label == "Retry":
                self._retry_button = button
            return button

        def exec_(self):
            pass

        def clickedButton(self):
            return self._retry_button

    monkeypatch.setattr(appmodule.QtWidgets, "QMessageBox", FakeMessageBox)
    window = SimpleNamespace(
        _end_lot_loading_dialog=None,
        _last_lot_json_status={"retryable": True, "path": str(json_path)},
        retry_end_lot_update=lambda: retry_calls.append(True),
    )

    MainWindow.show_end_lot_result(
        window,
        "FAIL",
        "IDC Fail Update All Good Die Count to Promis",
    )

    assert captured["buttons"] == ["Retry", "OK"]
    assert retry_calls == [True]


def test_end_lot_failed_send_offers_retry_even_when_failure_is_not_transient(tmp_path, monkeypatch):
    import Inking_Detection_1 as appmodule

    json_path = tmp_path / "lot_summary.json"
    json_path.write_text("{}", encoding="utf-8")
    retry_calls = []
    captured = {"buttons": []}

    class FakeMessageBox:
        Warning = 1
        NoButton = 0
        ActionRole = 2
        AcceptRole = 3

        def __init__(self, *_args):
            self._retry_button = None

        def addButton(self, label, _role):
            captured["buttons"].append(label)
            button = object()
            if label == "Retry":
                self._retry_button = button
            return button

        def exec_(self):
            pass

        def clickedButton(self):
            return self._retry_button

    monkeypatch.setattr(appmodule.QtWidgets, "QMessageBox", FakeMessageBox)
    window = SimpleNamespace(
        _end_lot_loading_dialog=None,
        _last_lot_json_status={
            "path": str(json_path),
            "send_attempted": True,
            "retryable": False,
        },
        retry_end_lot_update=lambda: retry_calls.append(True),
    )

    MainWindow.show_end_lot_result(
        window,
        "FAIL",
        "IDC Fail Update All Good Die Count to Promis",
    )

    assert captured["buttons"] == ["Retry", "OK"]
    assert retry_calls == [True]


def test_end_lot_validation_failure_never_offers_retry(tmp_path, monkeypatch):
    import Inking_Detection_1 as appmodule

    json_path = tmp_path / "lot_summary.json"
    json_path.write_text("{}", encoding="utf-8")
    captured = {}

    monkeypatch.setattr(
        appmodule.QtWidgets.QMessageBox,
        "warning",
        lambda *_args: captured.setdefault("text", _args[2]),
    )
    window = SimpleNamespace(
        _end_lot_loading_dialog=None,
        _last_lot_json_status={"retryable": True, "path": str(json_path)},
    )

    MainWindow.show_end_lot_result(
        window,
        "FAIL",
        "IDC Fail Update All Good Die Count to Promis.\n\nWafer 2 is low yield.",
    )

    assert captured["text"].endswith("Wafer 2 is low yield.")


def test_retry_end_lot_update_resends_saved_json_and_shows_success(tmp_path, monkeypatch):
    import Inking_Detection_1 as appmodule
    import inkdot_distance_handler as handler_module

    json_path = tmp_path / "lot_summary.json"
    json_path.write_text('{"WaferIDs": ["LOT1.1"]}', encoding="utf-8")
    handler = SimpleNamespace(
        _send_lot_summary_once=lambda path: (True, "HTTP 200"),
        _last_api_send_retryable=False,
    )
    captured = {}

    monkeypatch.setattr(handler_module, "get_end_lot_handler", lambda: handler)
    monkeypatch.setattr(
        appmodule.QtWidgets.QMessageBox,
        "information",
        lambda *_args: captured.setdefault("text", _args[2]),
    )
    window = SimpleNamespace(
        _last_lot_json_status={
            "status": "FAIL",
            "path": str(json_path),
            "retryable": True,
        }
    )

    MainWindow.retry_end_lot_update(window)

    assert window._last_lot_json_status["status"] == "SUCCESS"
    assert window._last_lot_json_status["retryable"] is False
    assert captured["text"] == "SUCCESS\n\nPlease Track Out This Lot"


def test_retry_end_lot_update_accepts_deferred_saved_json(tmp_path, monkeypatch):
    import Inking_Detection_1 as appmodule
    import inkdot_distance_handler as handler_module

    json_path = tmp_path / "lot_summary.json"
    json_path.write_text('{"WaferIDs": ["LOT1.1"]}', encoding="utf-8")
    handler = SimpleNamespace(
        _send_lot_summary_once=lambda path: (True, "HTTP 200"),
        _last_api_send_retryable=False,
    )
    monkeypatch.setattr(handler_module, "get_end_lot_handler", lambda: handler)
    monkeypatch.setattr(
        appmodule.QtWidgets.QMessageBox,
        "information",
        lambda *_args: None,
    )
    window = SimpleNamespace(
        _last_lot_json_status={
            "status": "DEFERRED",
            "path": str(json_path),
            "retryable": False,
        }
    )

    MainWindow.retry_end_lot_update(window)

    assert window._last_lot_json_status["status"] == "SUCCESS"
    assert window._last_lot_json_status["retryable"] is False


def test_retry_end_lot_update_keeps_retry_available_after_generic_send_failure(tmp_path, monkeypatch):
    import Inking_Detection_1 as appmodule
    import inkdot_distance_handler as handler_module

    json_path = tmp_path / "lot_summary.json"
    json_path.write_text('{"WaferIDs": ["LOT1.1"]}', encoding="utf-8")
    handler = SimpleNamespace(
        _send_lot_summary_once=lambda path: (False, "HTTP 400: API rejected update"),
        _last_api_send_retryable=False,
    )
    monkeypatch.setattr(handler_module, "get_end_lot_handler", lambda: handler)
    popup_calls = []
    window = SimpleNamespace(
        _last_lot_json_status={
            "status": "FAIL",
            "path": str(json_path),
            "retryable": True,
            "message": "IDC Fail Update All Good Die Count to Promis",
        },
        show_end_lot_result=lambda status, message: popup_calls.append((status, message)),
    )

    MainWindow.retry_end_lot_update(window)

    assert window._last_lot_json_status["retryable"] is True
    assert popup_calls == [("FAIL", "IDC Fail Update All Good Die Count to Promis")]


def test_end_lot_marks_only_connection_errors_as_retryable(monkeypatch, tmp_path, caplog):
    import requests

    handler = EndLotCommand()
    handler.config = {"network": {"lot_summary_api_url": "https://example.invalid/api"}}

    def raise_connection_error(*_args, **_kwargs):
        raise requests.ConnectionError("connection refused")

    monkeypatch.setattr(requests, "post", raise_connection_error)
    payload = {"UserId": "INK000", "Pwd": "test-secret", "LotId": "LOT1"}
    ok, _message = handler._send_lot_summary_json_to_api(str(tmp_path / "unused.json"), payload)
    assert ok is False
    assert handler._last_api_send_retryable is True
    assert "[LOT_SUMMARY_API] Failed to send lot summary JSON to API" in caplog.text
    assert "https://example.invalid/api" in caplog.text
    assert '"Pwd": "[REDACTED]"' in caplog.text
    assert "test-secret" not in caplog.text

    def raise_http_error(*_args, **_kwargs):
        response = requests.Response()
        response.status_code = 400
        response.raise_for_status()

    monkeypatch.setattr(requests, "post", raise_http_error)
    ok, _message = handler._send_lot_summary_json_to_api(str(tmp_path / "unused.json"), {})
    assert ok is False
    assert handler._last_api_send_retryable is False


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


def test_active_die_location_folder_keeps_full_idc_control_map_name(monkeypatch):
    import inkdot_distance_handler

    monkeypatch.setattr(inkdot_distance_handler.os, "makedirs", lambda *_args, **_kwargs: None)
    handler = EndLotCommand(
        main_window=SimpleNamespace(_wafer_control_map_name="FET_CY05_IDC")
    )

    folder = handler._resolve_control_map_report_folder()

    assert folder == os.path.join(
        r"\\myse02nfcifs\ISMF_InkDot\IDC\Active Die Location",
        "FET_CY05_IDC",
    )


def test_write_t_locations_report_overwrites_stale_shared_report_when_requested(tmp_path):
    cmap_path = tmp_path / "cmap.xml"
    cmap_path.write_text("<root><data><row>0T</row></data></root>", encoding="utf-8")
    active_die_location = tmp_path / "active_die_location"
    active_die_location.mkdir()
    shared_report = active_die_location / "wafer_t_locations.txt"
    shared_report.write_text("# Total T locations: 0\n", encoding="utf-8")

    handler = EndLotCommand(main_window=SimpleNamespace(_wafer_control_map_name="FET_TEST"))
    locations = handler._extract_t_locations_from_cmap(str(cmap_path))
    report_path = handler._write_t_locations_report(
        wafer_folder=str(active_die_location),
        cmap_path=str(cmap_path),
        locations=locations,
        control_map_folder=str(active_die_location),
        overwrite=True,
    )

    content = shared_report.read_text(encoding="utf-8")
    assert report_path == str(shared_report)
    assert "# Total T locations: 2" in content
    assert "X0Y0" in content
    assert "X1Y0" in content


def test_resolve_original_cmap_prefers_setup_source_over_wafer_copy(tmp_path):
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
    assert resolved == str(base_cmap)


def test_export_t_locations_does_not_replace_shared_cache_with_wafer_report(tmp_path):
    wafer_folder = tmp_path / "wafer"
    wafer_folder.mkdir()
    wafer_report = wafer_folder / "wafer_t_locations.txt"
    wafer_report.write_text("# Total T locations: 2\nX4Y5\nX6Y7\n", encoding="utf-8")
    control_map_folder = tmp_path / "control_map"
    control_map_folder.mkdir()

    handler = EndLotCommand(main_window=SimpleNamespace(_wafer_control_map_name="FET_TEST"))
    report_path = handler._export_t_locations_for_context(
        wafer_folder=str(wafer_folder),
        control_map_folder=str(control_map_folder),
    )

    assert report_path is None


def test_die_count_report_uses_total_t_locations_from_cmap(tmp_path):
    wafer_folder = tmp_path / "wafer"
    wafer_folder.mkdir()
    cmap_path = tmp_path / "cmap.xml"
    cmap_path.write_text("<root><data><row>000</row><row>0A0</row></data></root>", encoding="utf-8")
    (wafer_folder / "X0Y0.png").write_bytes(b"dummy")
    control_map_folder = tmp_path / "control_map"
    control_map_folder.mkdir()

    handler = EndLotCommand(main_window=SimpleNamespace(_wafer_control_map_name="FET_TEST"))
    report_path = handler._export_t_locations_for_context(
        str(wafer_folder),
        str(cmap_path),
        control_map_folder=str(control_map_folder),
    )
    die_report = handler._write_die_count_report(str(wafer_folder), str(report_path))

    assert die_report is not None
    content = Path(die_report).read_text(encoding='utf-8')
    assert "TOTAL=5" in content


def test_die_count_report_counts_unique_pass_locations(tmp_path):
    wafer_folder = tmp_path / "wafer"
    wafer_folder.mkdir()
    t_report = wafer_folder / "wafer_t_locations.txt"
    t_report.write_text("# Total T locations: 2\nX24Y0\nX24Y1\n", encoding="utf-8")

    green_image = np.zeros((40, 40, 3), dtype=np.uint8)
    cv2.rectangle(green_image, (5, 5), (30, 30), (0, 255, 0), -1)
    cv2.imwrite(str(wafer_folder / "X24Y0.png"), green_image)
    cv2.imwrite(str(wafer_folder / "retry_X24Y0.png"), green_image)
    cv2.imwrite(str(wafer_folder / "X24Y1.png"), green_image)

    handler = EndLotCommand(main_window=SimpleNamespace(_wafer_control_map_name="FET_TEST"))
    report_path = handler._write_die_count_report(str(wafer_folder), str(t_report))
    content = Path(report_path).read_text(encoding="utf-8")

    assert "PASS=2" in content
    assert "X24Y0.png 1\nCOUNTED_PASS_LOCATIONS=X24Y0" in content
    assert "X24Y1.png 1\nCOUNTED_PASS_LOCATIONS=X24Y1" in content
    assert "FAIL_LOCATIONS=NONE" not in content


def test_die_count_report_ignores_green_images_without_die_locations(tmp_path):
    wafer_folder = tmp_path / "wafer"
    wafer_folder.mkdir()
    locations = [f"X{x}Y0" for x in range(10)]
    t_report = wafer_folder / "wafer_t_locations.txt"
    t_report.write_text("\n".join(locations) + "\n", encoding="utf-8")

    green_image = np.zeros((40, 40, 3), dtype=np.uint8)
    cv2.rectangle(green_image, (5, 5), (30, 30), (0, 255, 0), -1)
    for location in locations:
        cv2.imwrite(str(wafer_folder / f"{location}.png"), green_image)
    # Auxiliary green images are not die records because they lack a location.
    cv2.imwrite(str(wafer_folder / "overview.png"), green_image)

    handler = EndLotCommand(main_window=SimpleNamespace(_wafer_control_map_name="FET_TEST"))
    report_path = handler._write_die_count_report(str(wafer_folder), str(t_report))
    content = Path(report_path).read_text(encoding="utf-8")

    assert "PASS=10" in content
    assert "GOOD DIE COUNT=0" in content
    assert "overview.png" not in content


def test_die_count_report_filters_sidecar_pass_locations_by_wafer_t_locations(tmp_path):
    wafer_folder = tmp_path / "wafer"
    wafer_folder.mkdir()
    raw_pass_locations = [
        f"X{x}Y{y}"
        for x in range(35, 40)
        for y in range(4, 9)
    ]
    allowed_locations = [
        location for location in raw_pass_locations if location != "X38Y4"
    ]
    allowed_locations.append("X50Y50")
    t_report = wafer_folder / "wafer_t_locations.txt"
    t_report.write_text("\n".join(allowed_locations) + "\n", encoding="utf-8")

    image_path = wafer_folder / "X35Y4.png"
    cv2.imwrite(str(image_path), np.zeros((40, 40, 3), dtype=np.uint8))
    sidecar_path = wafer_folder / "X35Y4.location_count.file"
    sidecar_path.write_text(
        "RAW_PASS=25\n"
        f"RAW_PASS_LOCATIONS={','.join(raw_pass_locations)}\n",
        encoding="utf-8",
    )

    handler = EndLotCommand(main_window=SimpleNamespace(_wafer_control_map_name="FET_TEST"))
    report_path = handler._write_die_count_report(str(wafer_folder), str(t_report))
    content = Path(report_path).read_text(encoding="utf-8")

    expected_locations = ",".join(sorted(set(allowed_locations) & set(raw_pass_locations)))
    assert "PASS=24" in content
    assert "TOTAL=25" in content
    assert f"X35Y4.png 24\nCOUNTED_PASS_LOCATIONS={expected_locations}" in content
    assert "X38Y4" not in content.split("COUNTED_PASS_LOCATIONS=", 1)[1].splitlines()[0]


def test_die_count_report_lists_counted_passes_for_each_sidecar(tmp_path):
    wafer_folder = tmp_path / "wafer"
    wafer_folder.mkdir()
    t_report = wafer_folder / "wafer_t_locations.txt"
    t_report.write_text(
        "X35Y4\nX35Y5\nX36Y4\nX41Y5\nX42Y6\n",
        encoding="utf-8",
    )
    images_folder = wafer_folder / "images"
    images_folder.mkdir()
    first_image = images_folder / "X35Y4.png"
    second_image = images_folder / "X40Y4.png"
    first_image.write_bytes(b"")
    second_image.write_bytes(b"")
    (images_folder / "X35Y4.location_count.file").write_text(
        "RAW_PASS=25\n"
        "RAW_PASS_LOCATIONS=X35Y4,X35Y5,X35Y6,X35Y7,X35Y8,X36Y4,X36Y5,X36Y6,X36Y7,X36Y8,X37Y4,X37Y5,X37Y6,X37Y7,X37Y8,X38Y4,X38Y5,X38Y6,X38Y7,X38Y8,X39Y4,X39Y5,X39Y6,X39Y7,X39Y8\n"
        "COUNTED_PASS=3\n"
        "COUNTED_PASS_LOCATIONS=X35Y4,X35Y5,X36Y4\n",
        encoding="utf-8",
    )
    (images_folder / "X40Y4.location_count.file").write_text(
        "RAW_PASS=2\n"
        "RAW_PASS_LOCATIONS=X41Y5,X42Y6\n"
        "COUNTED_PASS=2\n"
        "COUNTED_PASS_LOCATIONS=X41Y5,X42Y6\n",
        encoding="utf-8",
    )

    handler = EndLotCommand(main_window=SimpleNamespace(_wafer_control_map_name="FET_TEST"))
    report_path = handler._write_die_count_report(str(wafer_folder), str(t_report))
    content = Path(report_path).read_text(encoding="utf-8")

    assert "PASS=5" in content
    assert "GOOD DIE COUNT=0" in content
    assert "FAIL=" not in content
    assert "TOTAL=5" in content
    assert "X35Y4.png 3\nCOUNTED_PASS_LOCATIONS=X35Y4,X35Y5,X36Y4" in content
    assert "X40Y4.png 2\nCOUNTED_PASS_LOCATIONS=X41Y5,X42Y6" in content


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
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    handler = MainWindow()
    handler._current_insp_location = "X0Y0"
    handler._last_displayed_box_states = {(0, 0): "pass"}
    handler._last_grid_cells = [(5, 5, 25, 25)]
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
    assert "RAW_FAIL=" not in content
    assert "RAW_FAIL_LOCATIONS=" not in content
    assert "COUNTED_FAIL=" not in content
    assert "COUNTED_FAIL_LOCATIONS=" not in content

    report_path = image_dir / "location_.txt"
    assert not report_path.exists()


def test_live_location_count_filters_by_wafer_t_locations(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    handler = MainWindow()
    handler._current_insp_location = "X35Y4"
    handler._last_displayed_box_states = {
        (col, row): "pass" for col in range(5) for row in range(5)
    }
    handler._last_grid_cells = [
        (col * 10, row * 10, col * 10 + 5, row * 10 + 5)
        for col in range(5)
        for row in range(5)
    ]
    handler._resolve_current_wafer_folder = lambda: str(tmp_path)

    excluded = {"X38Y4", "X39Y4", "X38Y5", "X39Y5"}
    t_report = tmp_path / "wafer_t_locations.txt"
    t_report.write_text(
        "\n".join(
            f"X{35 + col}Y{4 + row}"
            for col in range(5)
            for row in range(5)
            if f"X{35 + col}Y{4 + row}" not in excluded
        )
        + "\n",
        encoding="utf-8",
    )

    image_dir = tmp_path / "images"
    image_dir.mkdir()
    image_path = image_dir / "X35Y4.png"
    handler._write_live_location_count_file(str(image_path))

    content = (image_dir / "X35Y4.location_count.file").read_text(encoding="utf-8")
    counted_line = next(line for line in content.splitlines() if line.startswith("COUNTED_PASS_LOCATIONS="))
    counted_locations = set(counted_line.partition("=")[2].split(","))
    assert len(counted_locations) == 21
    assert counted_locations.isdisjoint(excluded)
    assert "RAW_PASS=25" in content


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
    assert "not generated" in msg.lower()


def test_start_wafer_reports_write_t_and_die_count_files(tmp_path, monkeypatch):
    wafer_folder = tmp_path / "wafer"
    wafer_folder.mkdir()

    cmap_path = tmp_path / "cmap.xml"
    cmap_path.write_text("<root><data><row>0</row><row>0</row></data></root>", encoding="utf-8")

    image_path = wafer_folder / "X0Y0.png"
    img = np.zeros((120, 120, 3), dtype=np.uint8)
    cv2.rectangle(img, (10, 10), (40, 40), (0, 255, 0), -1)
    cv2.rectangle(img, (50, 10), (80, 40), (0, 0, 255), -1)
    cv2.imwrite(str(image_path), img)

    cache_folder = tmp_path / "active_die_location"
    cache_folder.mkdir()
    active_wafer_folder = [wafer_folder]
    main_window = SimpleNamespace(
        _wafer_control_map_name="FET_TEST",
        _idc_cmap_source_path=str(cmap_path),
        _resolve_current_wafer_folder=lambda: str(active_wafer_folder[0]),
    )

    import inkdot_distance_handler
    from inkdot_distance_handler import StartWaferCommand

    monkeypatch.setattr(
        inkdot_distance_handler.EndLotCommand,
        "_resolve_control_map_report_folder",
        lambda _self: str(cache_folder),
    )

    handler = StartWaferCommand(main_window=main_window)
    is_valid, error_code, response, msg = handler.process_command(
        "CMD=MACH_CMD MID=PROBER-01 TID=202605060659476961 CMD_TYPE=INSTRUCTION WAFER_ID=1 INST_NAME=START_WAFER"
    )

    assert is_valid is True
    assert error_code == 0
    assert "CMD=CMD_ACK" in response
    wafer_report = wafer_folder / "wafer_t_locations.txt"
    assert wafer_report.exists()
    wafer_report_content = wafer_report.read_text(encoding="utf-8")
    assert "# Total T locations: 2" in wafer_report_content
    assert "X0Y0" in wafer_report_content
    assert "X0Y1" in wafer_report_content
    shared_report = cache_folder / "wafer_t_locations.txt"
    assert shared_report.exists()
    assert shared_report.read_text(encoding="utf-8") == wafer_report_content
    assert (wafer_folder / "die_count.txt").exists()

    with open(wafer_folder / "die_count.txt", "r", encoding="utf-8") as fh:
        die_count_content = fh.read()

    assert "PASS=1" in die_count_content
    assert "GOOD DIE COUNT=1" in die_count_content
    assert "FAIL=" not in die_count_content
    assert "X0Y0.png 1\nCOUNTED_PASS_LOCATIONS=X0Y0" in die_count_content
    assert "FAIL_LOCATIONS=NONE" not in die_count_content

    second_wafer_folder = tmp_path / "wafer_2"
    second_wafer_folder.mkdir()
    active_wafer_folder[0] = second_wafer_folder
    cmap_path.unlink()

    is_valid, error_code, response, _msg = handler.process_command(
        "CMD=MACH_CMD MID=PROBER-01 TID=202605060659476962 CMD_TYPE=INSTRUCTION WAFER_ID=2 INST_NAME=START_WAFER"
    )

    assert is_valid is True
    assert error_code == 0
    second_wafer_report = second_wafer_folder / "wafer_t_locations.txt"
    assert second_wafer_report.read_text(encoding="utf-8") == wafer_report_content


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


def test_next_start_wafer_shows_previous_wafer_counting_row_immediately(tmp_path, monkeypatch):
    import Inking_Detection_1 as app_module

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    monkeypatch.setitem(app_module.RESOLVED, 'tink_dir', str(tmp_path))
    previous_folder = tmp_path / 'TEST' / 'DEV1' / 'LOT1' / '1'
    previous_folder.mkdir(parents=True)

    class DeferredThread:
        def __init__(self, target, daemon=True):
            self.target = target

        def start(self):
            pass

    monkeypatch.setattr(app_module.threading, 'Thread', DeferredThread)
    win = app_module.MainWindow()
    win._wafer_control_map_name = 'FET_TEST'
    win._wafer_device_name = 'DEV1'
    win._wafer_lot_name = 'LOT1'
    win._wafer_id = '2'
    win._wafer_result_summary = {}
    win._wafer_result_history = []
    win._wafer_generation_status = {}
    win.show_end_lot_loading = lambda *args, **kwargs: None

    result = win._flush_previous_wafer_reports('1', 'START_WAFER')

    assert result == str(previous_folder)
    assert win._wafer_result_summary['1']['path'] == str(previous_folder)
    assert win._wafer_generation_status['1'] == 'Counting Inked Dies'
    row_texts = [win.wafer_results_list.item(i).text() for i in range(win.wafer_results_list.count())]
    assert any('1 | — (Counting Inked Dies)' in text for text in row_texts)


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
