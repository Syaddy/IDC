#!/usr/bin/env python3
"""
Simple test to verify START_WAFER command processing and folder creation.
"""

import sys
import json
import os
import types
from datetime import datetime

import pytest

import Inking_Detection_1

# Test configuration 
test_config = {
    "tink_id": "TINK04",
    "mapper": {
        "host": "0.0.0.0",
        "port": 50001
    }
}

def test_start_wafer_command():
    """Test START_WAFER command parsing and response generation."""
    
    import inkdot_distance_handler
    
    print("=" * 80)
    print("TEST: START_WAFER Command Processing")
    print("=" * 80)
    
    # Configure handler with test config
    inkdot_distance_handler.configure_handler(test_config)
    
    # Test cases: (command, expected_ecd, description)
    test_cases = [
        (
            "CMD=MACH_CMD MID=PROBER-01 TID=202605060659476961 CMD_TYPE=INSTRUCTION WAFER_ID=WF001 INST_NAME=START_WAFER",
            0,
            "Valid WAFER_ID"
        ),
        (
            "CMD=MACH_CMD MID=PROBER-01 TID=202605060659476961 CMD_TYPE=INSTRUCTION WAFER_ID= INST_NAME=START_WAFER",
            1,
            "Empty WAFER_ID"
        ),
        (
            "CMD=MACH_CMD MID=PROBER-01 TID=202605060659476961 CMD_TYPE=INSTRUCTION INST_NAME=START_WAFER",
            1,
            "Missing WAFER_ID"
        ),
    ]
    
    all_passed = True
    
    for command, expected_ecd, description in test_cases:
        print(f"\n{'='*80}")
        print(f"Test: {description}")
        print(f"Command: {command}")
        print(f"Expected ECD: {expected_ecd}")
        print(f"{'='*80}")
        
        # Get handler (singleton)
        handler = inkdot_distance_handler.get_start_wafer_handler()
        
        # Ensure handler has config
        handler.config = test_config
        
        # Process command
        is_valid, error_code, response, msg = handler.process_command(command)
        
        print(f"Valid: {is_valid}")
        print(f"Error Code: {error_code}")
        print(f"Response: {response}")
        print(f"Status: {msg}")
        
        # Verify ECD
        if error_code == expected_ecd:
            print(f"[PASS] ECD = {error_code} (expected {expected_ecd})")
        else:
            print(f"[FAIL] ECD = {error_code} (expected {expected_ecd})")
            all_passed = False
    
    print("\n" + "=" * 80)
    if all_passed:
        print("[SUCCESS] All START_WAFER tests passed!")
    else:
        print("[FAILURE] Some START_WAFER tests failed!")
    print("=" * 80)
    
    return all_passed


def test_start_wafer_removes_existing_wafer_folder_before_ack(tmp_path, monkeypatch):
    """A repeated START_WAFER for the same wafer should clear the old folder before ACK."""
    monkeypatch.setattr(Inking_Detection_1, 'RESOLVED', {'tink_dir': str(tmp_path)})

    fake_main = types.SimpleNamespace(
        _wafer_control_map_name='FET_CTRLMAP',
        _wafer_device_name='DEV01',
        _wafer_lot_name='LOT01'
    )
    server = Inking_Detection_1.ConnectionServer(main_window=fake_main, config={})

    stale_wafer_folder = tmp_path / 'CTRLMAP' / 'DEV01' / 'LOT01' / '25'
    stale_wafer_folder.mkdir(parents=True)
    (stale_wafer_folder / 'old_data.txt').write_text('stale', encoding='utf-8')

    is_valid, response, wafer_id = server._process_start_wafer({'WAFER_ID': '25'})

    assert is_valid is True
    assert wafer_id == '25'
    assert 'CMD_ACK' in response
    assert not stale_wafer_folder.exists()


if __name__ == "__main__":
    try:
        success = test_start_wafer_command()
        sys.exit(0 if success else 1)
    except Exception as e:
        print(f"Test Error: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
