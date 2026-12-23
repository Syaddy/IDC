import json

import Inking_Detection_1 as app_module
from Inking_Detection_1 import MainWindow


def test_load_lot_summary_json_does_not_infer_rows_from_folders_when_json_missing(tmp_path):
    app_module.RESOLVED = {"tink_dir": str(tmp_path)}
    lot_dir = tmp_path / "CMAP01" / "DEV01" / "LOT1.1A"
    lot_dir.mkdir(parents=True)

    wafer_1 = lot_dir / "1"
    wafer_2 = lot_dir / "2"
    wafer_1.mkdir()
    wafer_2.mkdir()
    (wafer_1 / "die_count.txt").write_text("PASS=3\nFAIL=1\nTOTAL=4\n", encoding="utf-8")
    (wafer_1 / "wafer_t_locations.txt").write_text("# Total T locations: 10\n", encoding="utf-8")
    (wafer_2 / "die_count.txt").write_text("PASS=7\nFAIL=2\nTOTAL=9\n", encoding="utf-8")
    (wafer_2 / "wafer_t_locations.txt").write_text("# Total T locations: 12\n", encoding="utf-8")

    window = MainWindow.__new__(MainWindow)
    window._wafer_lot_name = "LOT1.1A"
    window._wafer_device_name = "DEV01"
    window._wafer_control_map_name = "CMAP01"
    window._wafer_result_summary = {}
    window._wafer_result_history = []

    loaded = window._load_lot_summary_json_into_results()

    assert loaded is False
    assert window._wafer_result_summary == {}
    assert window._wafer_result_history == []
    assert not (lot_dir / "lot_summary.json").exists()


def test_load_lot_summary_json_populates_wafer_results_from_wafer_folder_lot_id(tmp_path):
    app_module.RESOLVED = {"tink_dir": str(tmp_path)}
    lot_dir = tmp_path / "DK63_IDC" / "TINK04" / "WMCFA1BW2DS-FAB" / "DQ13223.1W"
    lot_dir.mkdir(parents=True)
    summary_path = lot_dir / "lot_summary.json"
    summary = {
        "LotId": "DQ13223.1W",
        "EqpId": "TINK04",
        "WaferIDs": ["DQ13223.1", "DQ13223.2", "DQ13223.3", "DQ13223.10"],
        "GoodDieCount": ["12", "14", "9", "8"],
        "comment": "Total Inked DIe",
    }
    summary_path.write_text(json.dumps(summary), encoding="utf-8")

    window = MainWindow.__new__(MainWindow)
    window._wafer_lot_name = "WMCFA1BW2DS-FAB"
    window._wafer_device_name = "TINK04"
    window._wafer_control_map_name = "FET_DK63_IDC"
    window._wafer_id = "DQ13223.1W"
    window.session_info = {"wafer_id": "DQ13223.1W", "wafer_folder": str(lot_dir)}
    window._wafer_result_summary = {}
    window._wafer_result_history = []

    loaded = window._load_lot_summary_json_into_results(
        lot_name="WMCFA1BW2DS-FAB",
        device_name="TINK04",
        control_map_name="FET_DK63_IDC",
    )

    assert loaded is True
    assert window._wafer_result_summary["1"]["pdpw"] == 12
    assert window._wafer_result_summary["10"]["pdpw"] == 8


def test_load_lot_summary_json_only_shows_wafer_ids_present_in_json(tmp_path):
    app_module.RESOLVED = {"tink_dir": str(tmp_path)}
    lot_dir = tmp_path / "CMAP01" / "DEV01" / "LOT1.1A"
    lot_dir.mkdir(parents=True)

    active_wafer = lot_dir / "2"
    active_wafer.mkdir()
    (active_wafer / "die_count.txt").write_text("PASS=6\nFAIL=1\nTOTAL=7\n", encoding="utf-8")
    (active_wafer / "wafer_t_locations.txt").write_text("# Total T locations: 9\n", encoding="utf-8")

    summary_path = lot_dir / "lot_summary.json"
    summary_path.write_text(json.dumps({
        "LotId": "LOT1.1A",
        "EqpId": "DEV01",
        "WaferIDs": ["LOT1.1", "LOT1.2", "LOT1.5"],
        "GoodDieCount": ["11", "6", "17"],
    }), encoding="utf-8")

    window = MainWindow.__new__(MainWindow)
    window._wafer_lot_name = "LOT1.1A"
    window._wafer_device_name = "DEV01"
    window._wafer_control_map_name = "CMAP01"
    window._wafer_result_summary = {}
    window._wafer_result_history = []

    loaded = window._load_lot_summary_json_into_results()

    assert loaded is True
    assert list(window._wafer_result_summary.keys()) == ["1", "2", "5"]
    assert window._wafer_result_summary["2"]["pdpw"] == 6
    assert window._wafer_result_summary["1"]["pdpw"] == 11


def test_load_lot_summary_json_populates_wafer_results(tmp_path):
    app_module.RESOLVED = {"tink_dir": str(tmp_path)}
    lot_dir = tmp_path / "CMAP01" / "DEV01" / "LOT1.1A"
    lot_dir.mkdir(parents=True)
    summary_path = lot_dir / "lot_summary.json"
    summary = {
        "LotId": "LOT1.1A",
        "EqpId": "DEV01",
        "WaferIDs": ["LOT1.1", "LOT1.1", "LOT1.DQ87689.25"],
        "GoodDieCount": ["0", "0", "24"],
        "comment": "Total Inked DIe",
    }
    summary_path.write_text(json.dumps(summary), encoding="utf-8")

    window = MainWindow.__new__(MainWindow)
    window._wafer_lot_name = "LOT1.1A"
    window._wafer_device_name = "DEV01"
    window._wafer_control_map_name = "CMAP01"
    window._wafer_result_summary = {}
    window._wafer_result_history = []

    loaded = window._load_lot_summary_json_into_results()

    assert loaded is True
    assert window._wafer_result_summary["1"]["pass"] == 0
    assert window._wafer_result_summary["25"]["pass"] == 24
    assert len(window._wafer_result_summary) == 2
    assert window._format_wafer_display_name("dq99999.2") == "2"
    assert window._format_wafer_display_name("dq99999.1") == "1"


def test_lot_summary_excludes_reference_drawing_entry(tmp_path):
    app_module.RESOLVED = {"tink_dir": str(tmp_path)}
    lot_dir = tmp_path / "CMAP01" / "DEV01" / "DQ94823"
    lot_dir.mkdir(parents=True)
    for wafer_id in ("DQ94823.3", "DQ94823.9", "DQ94823.23", "DQ94823.Reference Drawing"):
        (lot_dir / wafer_id).mkdir()

    summary_path = lot_dir / "lot_summary.json"
    summary_path.write_text(json.dumps({
        "LotId": "DQ94823",
        "EqpId": "DEV01",
        "WaferIDs": ["DQ94823.3", "DQ94823.9", "DQ94823.23", "DQ94823.Reference Drawing"],
        "GoodDieCount": ["13944", "13909", "13994", "0"],
    }), encoding="utf-8")

    window = MainWindow.__new__(MainWindow)
    window._wafer_lot_name = "DQ94823"
    window._wafer_device_name = "DEV01"
    window._wafer_control_map_name = "CMAP01"
    window._wafer_result_summary = {}
    window._wafer_result_history = []

    loaded = window._load_lot_summary_json_into_results()

    assert loaded is True
    updated_summary = json.loads(summary_path.read_text(encoding="utf-8"))
    assert "DQ94823.Reference Drawing" not in updated_summary["WaferIDs"]
    assert len(updated_summary["WaferIDs"]) == 3
    assert updated_summary["GoodDieCount"] == ["13944", "13909", "13994"]
