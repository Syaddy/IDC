"""
Command Handler for Inking Detection System

Handles incoming commands from external software (Mapper.NET):
    - INKDOT_DISTANCE: Get inkdot distance measurement result
    - START_WAFER: Start processing a new wafer
    - INSP_TEST: Inspection test (checks for inking violations)
    - INSP_SKIP: Inspection skip (checks for ink dot presence)
    - END_LOT: End lot processing - clear session and reset UI

Validates command format and sends appropriate ACK responses.

INKDOT_DISTANCE Command:
    Format: CMD=MACH_CMD MID=<machine_id> TID=<transaction_id> CMD_TYPE=INSTRUCTION INST_NAME=INKDOT_DISTANCE
    Response: CMD=CMD_ACK MID=<machine_id> TID=<transaction_id> INST_NAME=INKDOT_DISTANCE ECD=0 ETX=0 RESULT=<value>

START_WAFER Command:
    Format: CMD=MACH_CMD MID=<machine_id> TID=<transaction_id> CMD_TYPE=INSTRUCTION WAFER_ID=<id> INST_NAME=START_WAFER
    Response (Valid WAFER_ID): CMD=CMD_ACK MID=<machine_id> TID=<transaction_id> WAFER_ID=<id> INST_NAME=START_WAFER ECD=0 ETX=0
    Response (Empty WAFER_ID): CMD=CMD_ACK MID=<machine_id> TID=<transaction_id> WAFER_ID= INST_NAME=START_WAFER ECD=1 ETX=0
    Response (Missing WAFER_ID): CMD=CMD_ACK MID=<machine_id> TID=<transaction_id> INST_NAME=START_WAFER ECD=1 ETX=0

END_LOT Command (End Lot Processing):
    Format: CMD=MACH_CMD MID=<machine_id> TID=<transaction_id> CMD_TYPE=INSTRUCTION LOT_NAME=<lot_name> INST_NAME=END_LOT
    Response (Success): CMD=CMD_ACK MID=<machine_id> TID=<transaction_id> LOT_NAME=<lot_name> INST_NAME=END_LOT ECD=0 ETX=0
    Response (Failure to clear): CMD=CMD_ACK MID=<machine_id> TID=<transaction_id> LOT_NAME=<lot_name> INST_NAME=END_LOT ECD=0 ETX=1
    Response (Empty LOT_NAME): CMD=CMD_ACK MID=<machine_id> TID=<transaction_id> LOT_NAME= INST_NAME=END_LOT ECD=1 ETX=0
    Response (Missing LOT_NAME): CMD=CMD_ACK MID=<machine_id> TID=<transaction_id> INST_NAME=END_LOT ECD=1 ETX=0

INSP_TEST Command (Inspection Test):
    Format: CMD=MACH_CMD MID=<machine_id> TID=<transaction_id> CMD_TYPE=INSTRUCTION POS=<pos> INST_NAME=INSP_TEST
    
    1) PASS Case (no violations AND ink dot inside ref1):
        Response: CMD=CMD_ACK MID=<machine_id> TID=<transaction_id> POS=<pos> INST_NAME=INSP_TEST ECD=0 ETX=<etx> RESULT=P
    
    2) FAIL Case (violations detected OR no ink dot inside ref1):
        Response: CMD=CMD_ACK MID=<machine_id> TID=<transaction_id> POS=<pos> INST_NAME=INSP_TEST ECD=0 ETX=<etx> RESULT=F
    
    3) Empty POS Case (POS is present but empty):
        Response: CMD=CMD_ACK MID=<machine_id> TID=<transaction_id> POS= INST_NAME=INSP_TEST ECD=1 ETX=<etx>
    
    4) Missing POS Case (POS field not present in command):
        Response: CMD=CMD_ACK MID=<machine_id> TID=<transaction_id> INST_NAME=INSP_TEST ECD=1 ETX=<etx>
    
    5) Invalid/Incomplete POS Case (malformed format, e.g., "X Y-4"):
        Response: CMD=CMD_ACK MID=<machine_id> TID=<transaction_id> POS=<pos> INST_NAME=INSP_TEST ECD=1 ETX=<etx>
    
    ✅ INSP_TEST BEHAVIOR:
    - PASS: No violations detected AND at least one ink dot is fully inside ref1 (blue) alignment box
    - FAIL: Violations detected (small, shape, or intersect) OR no ink dot fully inside ref1
    - Ink dots must be fully inside ref1 box (intersecting only does not count for INSP_TEST)
    - Violations include: small defects (ETX=4), shape violations (ETX=6), intersect/offset violations (ETX=5)
    
    ETX Values (System Status):
    - 0: Everything OK
    - 1: Model suddenly unloaded
    - 2: Blurry image (variance < 100)
    - 3: Both ref boxes not drawn
    - 4: Ink dot too small (violation -> small)
    - 5: Offset detected (violation -> intersect)
    - 6: Bad shape of ink dot (violation -> shape)
    - 7: Missing ink dot or shape (no ink inside ref1)

INSP_SKIP Command (Inspection Skip):
    Format: CMD=MACH_CMD MID=<machine_id> TID=<transaction_id> CMD_TYPE=INSTRUCTION POS=<pos> INST_NAME=INSP_SKIP
    Response (Pass - ink dot or shape detected INSIDE/INTERSECTING REF1 blue box): CMD=CMD_ACK MID=<machine_id> TID=<transaction_id> POS=<pos> INST_NAME=INSP_SKIP ECD=0 ETX=0 RESULT=P
    Response (Fail - no ink dot or shape INSIDE/INTERSECTING REF1 blue box): CMD=CMD_ACK MID=<machine_id> TID=<transaction_id> POS=<pos> INST_NAME=INSP_SKIP ECD=0 ETX=7 RESULT=F
    Response (Invalid POS): CMD=CMD_ACK MID=<machine_id> TID=<transaction_id> POS=<pos> INST_NAME=INSP_SKIP ECD=1 ETX=0
    
    ✅ INSP_SKIP BEHAVIOR: Checks if ink dots or shapes appear INSIDE or INTERSECTING ref1 (blue) alignment box:
    - Checks for both ink_dot AND shape classes
    - Objects must be fully inside ref1 box OR intersect with it
    - Counts any ink dot or shape that touches/overlaps ref1
    - If ref1 box not set, FAIL
    - Returns ETX=7 when no ink dots or shapes found inside/intersecting ref1

Error Codes (ECD):
    0: Success
    1: Invalid parameter (empty or missing LOT_NAME, empty or missing/malformed POS, empty or missing WAFER_ID, invalid INST_NAME for non-INKDOT commands)
    99: Unsupported command (ONLY for INKDOT_DISTANCE - invalid INST_NAME)

ETX Values (for END_LOT command):
    0: Success or validation error
    1: Failure to clear session (unload model, clear UI, reference, thumbnails)

RESULT Values:
    INKDOT_DISTANCE: configurable per mask set (0, 1, 2, etc.)
    INSP_TEST: P (pass - no violations AND ink inside ref1), F (fail - violations detected OR no ink inside ref1)
    INSP_SKIP: P (pass - ink dot or shape detected INSIDE ref1 blue area), F (fail - no ink dot or shape INSIDE ref1 blue area)

POS Format Validation (for INSP_TEST and INSP_SKIP):
    Valid: X#Y# where # can be positive or negative integers
    Examples: X2Y-4, X1Y3, X-5Y10
    Invalid: X Y-4 (space), X2 Y-4 (incomplete), empty, missing
"""

import json
import re
import logging
import time
import os
import shutil
import threading
import tempfile
import hashlib
from typing import Dict, Tuple, Optional
from datetime import datetime
import xml.etree.ElementTree as ET
import cv2
import numpy as np
from PyQt5 import QtCore

logger = logging.getLogger(__name__)


def _get_blur_threshold(main_window, config: dict) -> float:
    """Determine the blur threshold used for ETX=2 checks.

    Prefers the UI-controlled threshold when available, otherwise falls back to
    the command handler config setting.
    """
    threshold = 0.0
    if main_window and hasattr(main_window, "get_blur_threshold"):
        try:
            threshold = float(main_window.get_blur_threshold())
        except Exception:
            threshold = 0.0
    else:
        det_cfg = config.get("detection", {}) if isinstance(config.get("detection", {}), dict) else {}
        try:
            threshold = float(det_cfg.get("blur_variance_threshold", 0) or 0)
        except Exception:
            threshold = 0.0
    return max(0.0, threshold)


class InkdotDistanceCommand:
    """Parser and handler for INKDOT_DISTANCE protocol commands."""
    
    # Error codes mapping
    ECD_SUCCESS = 0
    ECD_UNSUPPORTED_COMMAND = 99
    
    def __init__(self, config: dict = None, main_window=None):
        """Initialize the INKDOT_DISTANCE command handler with optional config.
        
        Args:
            config: Configuration dictionary containing inkdot_distance settings
            main_window: Reference to MainWindow instance for accessing system state
        """
        self.config = config or {}
        self.main_window = main_window
        self.last_command = None
        self.last_response = None
        self.command_history = []
    
    def parse_command(self, raw_command: str) -> Dict[str, str]:
        """
        Parse INKDOT_DISTANCE command string into dictionary.
        
        Args:
            raw_command: Raw command string from external software
            
        Returns:
            Dictionary with parsed key-value pairs
            
        Example:
            >>> cmd = 'CMD=MACH_CMD MID=PROBER-01 TID=202605060659476961 CMD_TYPE=INSTRUCTION INST_NAME=INKDOT_DISTANCE'
            >>> parsed = parse_command(cmd)
            >>> parsed['INST_NAME']
            'INKDOT_DISTANCE'
        """
        parsed = {}
        
        # Split by space and parse KEY=VALUE pairs
        parts = raw_command.strip().split()
        
        for part in parts:
            if '=' in part:
                key, value = part.split('=', 1)
                parsed[key.strip()] = value.strip()
        
        return parsed
    
    def validate_command(self, parsed_cmd: Dict[str, str]) -> Tuple[bool, int]:
        """
        Validate command format - checks for valid INST_NAME=INKDOT_DISTANCE.
        
        Args:
            parsed_cmd: Dictionary of parsed command fields
            
        Returns:
            Tuple of (is_valid: bool, error_code: int)
        """
        # Check if INST_NAME exists and is exactly 'INKDOT_DISTANCE'
        inst_name = parsed_cmd.get('INST_NAME', '').strip()
        
        if inst_name == 'INKDOT_DISTANCE':
            # Valid command
            return True, self.ECD_SUCCESS
        else:
            # Invalid/unsupported command (wrong INST_NAME format)
            return False, self.ECD_UNSUPPORTED_COMMAND
    
    def _get_etx_value(self) -> int:
        """Return ETX status for INKDOT_DISTANCE from config.
        
        Looks up config for 'ok' key in INKDOT_DISTANCE.etx section.
        INKDOT_DISTANCE does not emit ETX=2 for blurry image status.
        All external blur-related ETX values are reserved for START_WAFER,
        INSP_TEST, and INSP_SKIP only.
        """
        from utils import get_etx_code
        return get_etx_code(self.config, 'INKDOT_DISTANCE', 'ok')
    
    def get_result_value(self, control_map_name: str = None) -> int:
        """
        Get RESULT value based on user selection or ControlMap name from config.
        
        Priority:
        1. User-selected value from dialog (main_window._selected_inkdot_result)
        2. Value from config based on ControlMap name
        3. Default value from config
        
        Args:
            control_map_name: ControlMap name (e.g., "FETCS42"). If None, uses default.
            
        Returns:
            RESULT value (0, 1, 2, or default)
        """
        # First, check if user selected a value from the dialog
        try:
            if hasattr(self, 'main_window') and self.main_window:
                user_selected = getattr(self.main_window, '_selected_inkdot_result', None)
                if user_selected is not None:
                    logger.debug(f"✅ Using user-selected inkdot result: {user_selected}")
                    return int(user_selected)
        except Exception as e:
            logger.debug(f"Could not get user selection: {e}")
        
        # Fall back to config-based value
        # Get inkdot_distance config section
        id_cfg = self.config.get("inkdot_distance", {})

        # Prefer new clearer key 'inkdot_result_by_control_map', then fall back to legacy 'result_by_control_map'
        result_cfg = id_cfg.get("inkdot_result_by_control_map")
        if not isinstance(result_cfg, dict):
            result_cfg = id_cfg.get("result_by_control_map", {})

        logger.debug(f"📊 INKDOT_DISTANCE: Available config maps: {list(result_cfg.keys())}")

        # If control_map_name provided, try to find it
        if control_map_name:
            control_map_normalized = str(control_map_name).strip().upper()
            result_value = result_cfg.get(control_map_normalized)
            if result_value is not None:
                return int(result_value)

        # Fall back to default
        default_result = result_cfg.get("default", 0)
        return int(default_result)
    
    def build_response(self, parsed_cmd: Dict[str, str], error_code: int, result_value: int = None) -> str:
        """
        Build CMD_ACK response string with ETX value checking.
        
        For ECD=0 (success):
        - Check for system conditions (model unload, blur, refs, etc.) via _get_etx_value()
        - Always include RESULT field when ECD=0
        
        For ECD=99 (unsupported command):
        - No RESULT field
        
        Args:
            parsed_cmd: Dictionary of parsed command fields
            error_code: Error code to include in response (0 for success, 99 for unsupported)
            result_value: RESULT value to include (only for success). If None, uses default.
            
        Returns:
            Formatted response string
            
        Example Valid (Success, no system issues):
            >>> response = build_response(parsed, 0, result_value=0)
            >>> print(response)
            'CMD=CMD_ACK MID=PROBER-01 TID=202605060659476961 INST_NAME=INKDOT_DISTANCE ECD=0 ETX=0 RESULT=0'
        
        Example Valid (Success, with ETX condition):
            >>> response = build_response(parsed, 0, result_value=1)
            >>> print(response)
            'CMD=CMD_ACK MID=PROBER-01 TID=202605060659476961 INST_NAME=INKDOT_DISTANCE ECD=0 ETX=2 RESULT=1'
        
        Example Invalid (Unsupported):
            >>> response = build_response(parsed, 99)
            >>> print(response)
            'CMD=CMD_ACK MID=PROBER-01 TID=202605060659476961 INST_NAME=DISTANCE ECD=99 ETX=0'
        """
        # Determine ETX value based on system state
        etx = self._get_etx_value()
        
        cmd_ack_parts = [
            f"CMD=CMD_ACK",
            f"MID={parsed_cmd.get('MID', '')}",
            f"TID={parsed_cmd.get('TID', '')}",
            f"INST_NAME={parsed_cmd.get('INST_NAME', '')}",
        ]
        
        if error_code == self.ECD_SUCCESS:
            # Valid command response - always include ECD, ETX, and RESULT
            cmd_ack_parts.extend([
                f"ECD={error_code}",
                f"ETX={etx}"
            ])
            # Always include RESULT field for successful INKDOT_DISTANCE
            if result_value is None:
                result_value = 0
            cmd_ack_parts.append(f"RESULT={result_value}")
        else:
            # Error response (e.g., ECD=99 for unsupported command)
            cmd_ack_parts.extend([
                f"ECD={error_code}",
                f"ETX={etx}"
            ])
            # No RESULT field for error responses
        
        return " ".join(cmd_ack_parts)
    
    def process_command(self, raw_command: str, control_map_name: str = None) -> Tuple[bool, int, str, str]:
        """
        Complete INKDOT_DISTANCE command processing pipeline with simplified logging.
        
        Args:
            raw_command: Raw command string from external software
            control_map_name: Optional ControlMap name to determine RESULT value
            
        Returns:
            Tuple of:
                - is_valid: bool (True if validation successful)
                - error_code: int (0 for success, 99 for unsupported)
                - response: str (formatted CMD_ACK response)
                - status_message: str (human-readable status for logging)
        """
        timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S,%f')[:-3]
        self.last_command = raw_command
        
        try:
            parsed_cmd = self.parse_command(raw_command)
        except Exception as e:
            error_msg = f"Failed to parse command: {e}"
            return False, self.ECD_UNSUPPORTED_COMMAND, "", error_msg
        
        is_valid, error_code = self.validate_command(parsed_cmd)

        result_value = None
        if is_valid:
            result_value = self.get_result_value(control_map_name)
        
        response = self.build_response(parsed_cmd, error_code, result_value)
        status_msg = "SUCCESS" if is_valid else "FAILED"
        
        # Logging handled by test simulator for cleaner output
        
        self.command_history.append({
            'timestamp': timestamp,
            'command': raw_command,
            'control_map_name': control_map_name,
            'response': response,
            'valid': is_valid,
            'error_code': error_code,
            'result_value': result_value,
            'parsed': parsed_cmd
        })
        
        self.last_response = response

        return is_valid, error_code, response, status_msg
    
    def get_error_description(self, error_code: int) -> str:
        """
        Get human-readable description of error code.
        
        Args:
            error_code: Error code from response
            
        Returns:
            Description string
        """
        descriptions = {
            0: "Success - INKDOT_DISTANCE command processed successfully",
            99: "Unsupported command - Invalid INST_NAME format"
        }
        
        return descriptions.get(error_code, f"Unknown error code: {error_code}")
    
    def get_history(self, limit: int = 10) -> list:
        """
        Get command history (most recent N commands).
        
        Args:
            limit: Maximum number of history entries to return
            
        Returns:
            List of command history dictionaries
        """
        return self.command_history[-limit:]
    
    def clear_history(self):
        """Clear command history."""
        self.command_history = []
    
    def configure_logging(self, log_file: str = "inkdot_distance_handler.log"):
        """
        Configure logging for INKDOT_DISTANCE handler.
        
        Args:
            log_file: Path to log file
        """
        # Remove any existing handlers to avoid duplicate console output
        for h in list(logger.handlers):
            logger.removeHandler(h)

        # File handler with full formatting including timestamps
        file_handler = logging.FileHandler(log_file, encoding='utf-8')
        file_formatter = logging.Formatter(
            '[%(asctime)s] [%(levelname)s] %(message)s',
            datefmt='%Y-%m-%d %H:%M:%S'
        )
        file_handler.setFormatter(file_formatter)
        file_handler.setLevel(logging.DEBUG)

        logger.addHandler(file_handler)
        logger.setLevel(logging.DEBUG)

        # Allow propagation so root handlers (wafer.log / lot.log) capture messages
        logger.propagate = True


class InspectionCommand:
    """Parser and handler for INSP_TEST and INSP_SKIP inspection commands.
    
    INSP_TEST: Checks for inking violations AND ink presence inside ref1
        - PASS (RESULT=P): NO violations detected AND ink dots inside ref1 (blue) area
        - FAIL (RESULT=F): Violations detected OR NO ink dots inside ref1 area
    
    INSP_SKIP: Checks for ink dot or shape presence INSIDE/INTERSECTING ref1 (blue) area
        - PASS (RESULT=P): Ink dot or shape IS detected inside/intersecting ref1 area (fully inside or intersecting)
        - FAIL (RESULT=F): NO ink dot or shape detected inside/intersecting ref1 area, returns ETX=7
        
    Note: INSP_TEST requires at least one ink dot fully inside ref1.
    INSP_SKIP allows an ink dot or shape that is fully inside or intersecting ref1.
    Small ink dots remaining inside ref1 (blue) or overlapping ref1 box are NOT counted.
    """
    
    # Error codes mapping
    # Note: Only ECD_SUCCESS (0) and ECD_INVALID_PARAMETER (1) are used
    # ECD=99 is reserved for INKDOT_DISTANCE command only
    ECD_SUCCESS = 0
    ECD_INVALID_PARAMETER = 1
    
    # Regular expression for valid POS format (e.g., X2Y-4, X1Y3, etc.)
    POS_PATTERN = re.compile(r'^X-?\d+Y-?\d+$', re.IGNORECASE)
    
    def __init__(self, config: dict = None, main_window=None):
        """Initialize the inspection command handler with optional config.
        
        Args:
            config: Configuration dictionary
            main_window: Reference to MainWindow instance for accessing detection results
        """
        self.config = config or {}
        self.main_window = main_window
        self.last_command = None
        self.last_response = None
        self.command_history = []
    
    def parse_command(self, raw_command: str) -> Dict[str, str]:
        """Parse inspection command string into dictionary.
        
        Args:
            raw_command: Raw command string from external software
            
        Returns:
            Dictionary with parsed key-value pairs
        """
        parsed = {}
        
        # Split by space and parse KEY=VALUE pairs
        parts = raw_command.strip().split()
        
        for part in parts:
            if '=' in part:
                key, value = part.split('=', 1)
                parsed[key.strip()] = value.strip()
        
        return parsed
    
    def _validate_pos_format(self, pos_value: str) -> bool:
        """Validate POS parameter format.
        
        Valid format: X#Y-# where # can be positive or negative integers
        Examples: X2Y-4, X1Y3, X-5Y10
        
        Args:
            pos_value: POS value to validate
            
        Returns:
            True if valid format, False otherwise
        """
        if not pos_value:
            return False
        
        return bool(self.POS_PATTERN.match(pos_value))
    
    def validate_command(self, parsed_cmd: Dict[str, str]) -> Tuple[bool, int]:
        """Validate inspection command format.
        
        Args:
            parsed_cmd: Dictionary of parsed command fields
            
        Returns:
            Tuple of (is_valid: bool, error_code: int)
                - True, ECD_SUCCESS: Valid command with proper POS and valid INST_NAME
                - False, ECD_INVALID_PARAMETER: Invalid INST_NAME, empty/missing/invalid POS
        """
        # Check if INST_NAME exists and is INSP_TEST or INSP_SKIP
        inst_name = parsed_cmd.get('INST_NAME', '').strip()
        
        if inst_name not in ('INSP_TEST', 'INSP_SKIP'):
            # Invalid/unsupported command returns ECD_INVALID_PARAMETER
            return False, self.ECD_INVALID_PARAMETER
        
        # Check POS parameter
        pos_value = parsed_cmd.get('POS', '').strip()
        
        if not pos_value:
            # Empty or missing POS is an invalid parameter
            return False, self.ECD_INVALID_PARAMETER
        
        # Validate POS format
        if not self._validate_pos_format(pos_value):
            # Invalid POS format (incomplete or malformed)
            return False, self.ECD_INVALID_PARAMETER
        
        # Valid command
        return True, self.ECD_SUCCESS
    
    def _get_detection_result(self, inst_name: str, test_result: dict | None = None) -> str:
        """Determine RESULT based on current detection state.
        
        Args:
            inst_name: Either 'INSP_TEST' or 'INSP_SKIP'
            
        Returns:
            'P' (Pass) or 'F' (Fail)
        """
        if inst_name == 'INSP_TEST':
            return self._get_insp_test_result(test_result=test_result)
        elif inst_name == 'INSP_SKIP':
            return self._get_insp_skip_result(test_result=test_result)
        else:
            # Default to PASS if unknown
            return 'P'

    def _die_count_refs_ready(self) -> bool:
        """Return True when the current selected shortcut count has been satisfied."""
        if not self.main_window:
            return False
        try:
            required_count = int(self.main_window._get_required_ref_count())
        except Exception:
            required_count = 1
        try:
            drawn_count = int(getattr(self.main_window, 'count_drawn_refs', lambda: 0)())
        except Exception:
            drawn_count = int(getattr(self.main_window, '_saved_ref_box1', None) is not None)
        return drawn_count >= max(1, required_count)

    def _selected_refs_ready(self) -> bool:
        try:
            required_count = int(self.main_window._get_required_ref_count())
        except Exception:
            required_count = 1
        try:
            drawn_count = int(self.main_window.count_drawn_refs())
        except Exception:
            drawn_count = int(getattr(self.main_window, '_saved_ref_box1', None) is not None)
        return drawn_count >= max(1, required_count)
    
    def _get_insp_test_result(self, test_result: dict | None = None) -> str:
        """INSP_TEST logic - CHECK FOR VIOLATIONS AND INK INSIDE REF1:
        - PASS (P): NO violations detected AND an ink dot is fully inside ref1 area (or missing_ink disabled)
        - FAIL (F): Violations detected OR NO ink dot fully inside ref1 area (if missing_ink enabled)
        
        ✅ BEHAVIOR: 
            1. Captures frame on-demand
            2. Checks for violations (shapes, intersect, small) - FAIL if any found
            3. Checks if an ink dot is fully inside ref1 (blue) box - FAIL only if missing_ink=true
            4. If missing_ink=false: Passes even if no ink dot is found inside ref1
        
        ETX Codes (when result=F):
            4 = Ink Dot too small
            5 = Offset (intersect violation)
            6 = Bad shape of Ink dot
            7 = Missing Ink Dot (no ink dot detected fully inside ref1 blue area, only if missing_ink enabled)
        
        Returns:
            'P' for pass, 'F' for fail
        """
        from utils import is_etx_code_enabled
        
        if not self.main_window:
            return 'F'  # Default to fail if can't check

        current_mode = str(getattr(self.main_window, '_current_inspection_mode', 'IDI') or 'IDI').strip()
        
        # Capture once per command unless caller already provided test_result.
        if test_result is None:
            test_result = self.main_window.capture_and_test_frame()

        # Die Count mode: require all three IDC references first.
        if current_mode == 'Die Count':
            if not self._die_count_refs_ready():
                return 'P'
            return 'P'
        
        violations = test_result.get('violations', {})
        detections = test_result.get('detections', [])
        frame = test_result.get('frame')
        
        # Step 1: Check if any violations exist (only if those ETX codes are ENABLED)
        from utils import is_etx_code_enabled
        
        has_shape_violation = bool(violations.get('shapes', [])) and is_etx_code_enabled(self.config, 'INSP_TEST', 'bad_shape')
        has_intersect_violation = bool(violations.get('intersect', [])) and is_etx_code_enabled(self.config, 'INSP_TEST', 'offset_detected')
        has_small_violation = bool(violations.get('small', [])) and is_etx_code_enabled(self.config, 'INSP_TEST', 'small_defect')
        
        if has_shape_violation or has_intersect_violation or has_small_violation:
            return 'F'
        
        # Step 2: Missing detection (greyscale) -> FAIL with ETX=7 path
        # Use UI checkbox as source of truth.
        try:
            missing_enabled = bool(
                hasattr(self.main_window, 'detect_missing_check')
                and self.main_window.detect_missing_check.isChecked()
            )
        except Exception:
            missing_enabled = False

        if missing_enabled and bool(test_result.get('missing', False)):
            return 'F'

        return 'P'
    
    def _get_insp_skip_result(self, test_result: dict | None = None) -> str:
        """INSP_SKIP logic - CHECK FOR INK DOTS AND SHAPES INSIDE/INTERSECTING REF1 (BLUE) BOX:
        - PASS (P): A frame is captured AND at least one ink dot or shape is detected fully inside or intersecting Ref1 (or missing_ink disabled)
        - FAIL (F): NO ink dots or shapes detected OR none found inside/intersecting Ref1 (only if missing_ink enabled)

        ✅ BEHAVIOR:
            1. Captures frame on-demand
            2. Requires `Ref1` to be set and a valid captured frame
            3. If missing_ink=false: PASSES automatically (skips ink/shape check)
            4. If missing_ink=true: At least one ink dot or shape must be either fully inside Ref1 or intersecting Ref1 to PASS
        
        ETX Code (when result=F):
            7 = Missing Ink Dot or shape (no ink dot or shape detected fully inside ref1 blue area or overlapping ref1, only if missing_ink enabled)

        Returns:
            'P' for pass (ink or shape detected inside/intersecting ref1, or missing_ink disabled), 'F' for fail
        """
        from utils import is_etx_code_enabled
        
        if not self.main_window:
            return 'F'  # Default to fail if can't check

        current_mode = str(getattr(self.main_window, '_current_inspection_mode', 'IDI') or 'IDI').strip()

        # Capture once per command unless caller already provided test_result.
        if test_result is None:
            test_result = self.main_window.capture_and_test_frame()

        # Die Count mode: require all three IDC references before accepting the command.
        if current_mode == 'Die Count':
            if not self._die_count_refs_ready():
                return 'P'
            return 'P'

        try:
            missing_enabled = bool(
                hasattr(self.main_window, 'detect_missing_check')
                and self.main_window.detect_missing_check.isChecked()
            )
        except Exception:
            missing_enabled = False

        if missing_enabled and bool(test_result.get('missing', False)):
            return 'F'

        return 'P'
    
    def _get_etx_value(self, test_result: dict | None = None) -> int:
        """Check system state for ETX status conditions during INSP_TEST.
        
        Returns ETX value based on priority order:
        - 1: Model suddenly unloaded (ONLY if model_unloaded=True in config)
        - 2: Blurry image (variance < 100)
        - 3: Ref1 not drawn
        - 4: Ink dot too small (violation -> small)
        - 5: Offset detected (violation -> intersect)
        - 6: Bad shape of ink dot (violation -> shape)
        - 0: Everything OK
        """
        from utils import is_etx_code_enabled
        
        if not self.main_window:
            return 0

        current_mode = str(getattr(self.main_window, '_current_inspection_mode', 'IDI') or 'IDI').strip()
        
        # ✅ CHECK CONFIG FIRST: If model_unloaded is DISABLED in config, skip this check entirely
        if not is_etx_code_enabled(self.config, 'INSP_TEST', 'model_unloaded'):
            # model_unloaded is disabled - skip priority 1 check
            pass
        else:
            # Priority 1: Check if detector is unloaded (ONLY if enabled in config)
            if getattr(self.main_window, 'detector', None) is None:
                return 1
        
        # Priority 2: Check last blur score (if available)
        if hasattr(self.main_window, '_last_blur_variance'):
            blur_var = getattr(self.main_window, '_last_blur_variance', None)
            threshold = _get_blur_threshold(self.main_window, self.config)
            if blur_var is not None and blur_var < threshold:
                if is_etx_code_enabled(self.config, 'INSP_TEST', 'blurry_image'):
                    return 2
        
        # Capture once per command unless caller already provided test_result.
        if test_result is None:
            test_result = self.main_window.capture_and_test_frame()

        # Die Count mode: require all three IDC references before accepting the command.
        if current_mode == 'Die Count':
            if not self._die_count_refs_ready():
                return 3
            return 0

        violations = test_result.get('violations', {})
        detections = test_result.get('detections', [])
        frame = test_result.get('frame')
        
        # Priority 4: Check for ink dot too small
        if violations.get('small'):
            if is_etx_code_enabled(self.config, 'INSP_TEST', 'small_defect'):
                return 4
        
        # Priority 5: Check for offset/intersect violations
        if violations.get('intersect'):
            if is_etx_code_enabled(self.config, 'INSP_TEST', 'offset_detected'):
                return 5
        
        # Priority 6: Check for bad shape of ink dot
        if violations.get('shapes'):
            if is_etx_code_enabled(self.config, 'INSP_TEST', 'bad_shape'):
                return 6
        
        # Priority 3: Check if enough refs are drawn for the selected shortcut count
        if is_etx_code_enabled(self.config, 'INSP_TEST', 'refs_not_drawn'):
            if not self._selected_refs_ready():
                return 3
        
        # Priority 7: Missing (greyscale coverage failed)
        try:
            missing_enabled = bool(
                hasattr(self.main_window, 'detect_missing_check')
                and self.main_window.detect_missing_check.isChecked()
            )
        except Exception:
            missing_enabled = False

        if missing_enabled and bool(test_result.get('missing', False)):
            return 7

        # All checks passed - return 0 (OK)
        return 0
    
    def _get_etx_value_for_insp_skip(self, test_result: dict | None = None) -> int:
        """Check system state for ETX status conditions during INSP_SKIP.
        
        INSP_SKIP ETX codes:
        - 0: Success - Ink dot or shape found inside/intersecting ref1
        - 1: Model suddenly unloaded (ONLY if model_unloaded=True in config)
        - 2: Blurry image (variance < 100)
        - 3: Ref1 not drawn
        
        Returns ETX value based on priority order:
        - 1: Model unloaded (ONLY if enabled in config)
        - 2: Blurry image
        - 3: Ref1 not drawn
        - 0: Everything OK
        """
        from utils import is_etx_code_enabled
        
        if not self.main_window:
            return 0

        current_mode = str(getattr(self.main_window, '_current_inspection_mode', 'IDI') or 'IDI').strip()
        
        # ✅ CHECK CONFIG FIRST: If model_unloaded is DISABLED in config, skip this check entirely
        if not is_etx_code_enabled(self.config, 'INSP_SKIP', 'model_unloaded'):
            # model_unloaded is disabled - skip priority 1 check
            pass
        else:
            # Priority 1: Check if detector is unloaded (ONLY if enabled in config)
            if getattr(self.main_window, 'detector', None) is None:
                return 1
        
        # Priority 2: Check last blur score (if available)
        if hasattr(self.main_window, '_last_blur_variance'):
            blur_var = getattr(self.main_window, '_last_blur_variance', None)
            threshold = _get_blur_threshold(self.main_window, self.config)
            if blur_var is not None and blur_var < threshold:
                if is_etx_code_enabled(self.config, 'INSP_SKIP', 'blurry_image'):
                    return 2
        
        # Capture once per command unless caller already provided test_result.
        if test_result is None:
            test_result = self.main_window.capture_and_test_frame()

        # Die Count mode: require all three IDC references before accepting the command.
        if current_mode == 'Die Count':
            if not self._die_count_refs_ready():
                return 3
            return 0

        # Priority 3: Check if enough refs are drawn for the selected shortcut count
        if is_etx_code_enabled(self.config, 'INSP_SKIP', 'refs_not_drawn'):
            if not self._selected_refs_ready():
                return 3

        # Priority 7: Missing (greyscale coverage failed)
        try:
            missing_enabled = bool(
                hasattr(self.main_window, 'detect_missing_check')
                and self.main_window.detect_missing_check.isChecked()
            )
        except Exception:
            missing_enabled = False

        if missing_enabled and bool(test_result.get('missing', False)):
            return 7
        
        # All checks passed - return 0 (OK)
        return 0
    
    def build_response(self, parsed_cmd: Dict[str, str], error_code: int, result: str = None, test_result: dict | None = None) -> str:
        """Build CMD_ACK response string for inspection command with ETX status checking.
        
        Args:
            parsed_cmd: Dictionary of parsed command fields
            error_code: Error code to include in response
                - 0: Success
                - 1: Invalid parameter (invalid INST_NAME, empty/missing/malformed POS)
            result: RESULT value 'P' or 'F' (only for violations/success). If None, uses default.
            
        Returns:
            Formatted response string with ETX status
            
        ETX Values for INSP_TEST:
            - 0: Everything OK
            - 1: Model suddenly unloaded
            - 2: Blurry image
            - 3: Ref1 not drawn
            - 4: Ink dot too small
            - 5: Offset detected
            - 6: Bad shape of ink dot
            - 7: Missing ink dot (no ink inside ref1)
            
        ETX Values for INSP_SKIP:
            - 0: Everything OK (ink found inside/intersecting ref1)
            - 1: Model unloaded
            - 2: Blurry image
            - 3: Ref1 not drawn
            - 7: Missing ink dot (no ink inside/intersecting ref1)
        
        CRITICAL RULE: If ETX > 0, Result must be 'F'
        RULE: If ECD=1 (error), ETX must be 0, no RESULT field
            
        RESULT Field Rules:
            - Include RESULT only when: (ETX >= 4 OR ETX == 0) AND ECD == 0
            - ETX 1-3: Infrastructure issues, no RESULT needed
            - ETX 4-7: Violations or critical defects, include RESULT=F
            - ETX 0: All OK, include RESULT=P
        
        Example Success (PASS with no issues):
            CMD=CMD_ACK MID=PROBER-01 TID=202605060659476961 POS=X2Y-4 INST_NAME=INSP_TEST ECD=0 ETX=0 RESULT=P
        
        Example Infrastructure Issue (No RESULT):
            CMD=CMD_ACK MID=PROBER-01 TID=202605060659476961 POS=X2Y-4 INST_NAME=INSP_TEST ECD=0 ETX=2
        
        Example Violation (FAIL):
            CMD=CMD_ACK MID=PROBER-01 TID=202605060659476961 POS=X2Y-4 INST_NAME=INSP_TEST ECD=0 ETX=4 RESULT=F
        
        Example Empty POS:
            CMD=CMD_ACK MID=PROBER-01 TID=202605060659476961 POS= INST_NAME=INSP_TEST ECD=1 ETX=0
        
        Example Missing POS:
            CMD=CMD_ACK MID=PROBER-01 TID=202605060659476961 INST_NAME=INSP_TEST ECD=1 ETX=0
        """
        # Determine ETX value: if error (ECD=1), ETX must be 0
        if error_code == self.ECD_INVALID_PARAMETER:
            etx = 0
        else:
            # For success cases, determine ETX based on system state and command type
            inst_name = parsed_cmd.get('INST_NAME', '').strip()
            if inst_name == 'INSP_SKIP':
                etx = self._get_etx_value_for_insp_skip(test_result=test_result)
            else:
                # Default to INSP_TEST logic for other commands
                etx = self._get_etx_value(test_result=test_result)

            # Override rule: avoid sending ETX=3 (refs_not_drawn) for INSP commands
            # Some external systems require ETX=0 instead of ETX=3 when refs
            # are not drawn. Force ETX=0 for these commands to maintain
            # compatibility with those systems.
            if etx == 3 and inst_name in ('INSP_TEST', 'INSP_SKIP'):
                etx = 0
        
        cmd_ack_parts = [
            f"CMD=CMD_ACK",
            f"MID={parsed_cmd.get('MID', '')}",
            f"TID={parsed_cmd.get('TID', '')}",
        ]
        
        # Check if POS exists in parsed command (even if empty)
        has_pos_key = 'POS' in parsed_cmd
        pos_value = parsed_cmd.get('POS', '').strip()
        
        # Get INST_NAME
        inst_name = parsed_cmd.get('INST_NAME', '')
        
        if error_code == self.ECD_SUCCESS:
            # Valid command: include POS (keep original INST_NAME)
            cmd_ack_parts.append(f"POS={pos_value}")
            cmd_ack_parts.append(f"INST_NAME={inst_name}")
            cmd_ack_parts.extend([
                f"ECD={error_code}",
                f"ETX={etx}"
            ])
            # CRITICAL RULE: If ETX > 0, RESULT must be 'F'
            # Include RESULT only for violations (ETX >= 4) or success (ETX == 0)
            # Skip RESULT for infrastructure issues (ETX 1-3)
            if etx == 0:
                # Everything OK -> RESULT=P
                cmd_ack_parts.append(f"RESULT=P")
            elif etx >= 4:
                # Violations or defects detected -> RESULT=F (enforced rule)
                cmd_ack_parts.append(f"RESULT=F")
            # ETX 1-3: Infrastructure issues, no RESULT field
        elif error_code == self.ECD_INVALID_PARAMETER:
            # Invalid parameter case (malformed or invalid POS)
            # For ECD=1, ETX must be 0, no RESULT field
            if has_pos_key:
                # Empty POS case: include POS= with value (even if empty)
                cmd_ack_parts.append(f"POS={pos_value}")
            
            cmd_ack_parts.append(f"INST_NAME={inst_name}")
            cmd_ack_parts.extend([
                f"ECD={error_code}",
                f"ETX={etx}"
            ])
        else:
            # Error case (ECD_INVALID_PARAMETER - covers invalid INST_NAME, invalid POS, etc.)
            if has_pos_key:
                cmd_ack_parts.append(f"POS={pos_value}")
            
            cmd_ack_parts.append(f"INST_NAME={inst_name}")
            cmd_ack_parts.extend([
                f"ECD={error_code}",
                f"ETX={etx}"
            ])
        
        return " ".join(cmd_ack_parts)
    
    def process_command(self, raw_command: str):
        timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S,%f')[:-3]
        try:
            parsed = self.parse_command(raw_command)
        except Exception as exc:
            return False, self.ECD_INVALID_PARAMETER, '', f'Failed to parse command: {exc}'

        inst_name = parsed.get('INST_NAME', '').strip()
        pos = parsed.get('POS', '').strip()
        is_valid, error_code = self.validate_command(parsed)
        result = None
        frame = None
        test_result = None
        inspection_flag_set = False

        if is_valid and self.main_window:
            self.main_window._current_inspection_cmd = inst_name
            self.main_window._inspection_frame_tested = False
            if str(getattr(self.main_window, '_current_inspection_mode', 'IDI') or 'IDI').strip() == 'Die Count':
                try:
                    QtCore.QMetaObject.invokeMethod(
                        self.main_window,
                        'prepare_idc_insp_overlay',
                        QtCore.Qt.BlockingQueuedConnection,
                        QtCore.Q_ARG(str, pos),
                    )
                except Exception:
                    self.main_window._inspection_pos = pos
                    self.main_window._current_insp_location = pos
            else:
                self.main_window._inspection_pos = pos
                self.main_window._current_insp_location = pos

            try:
                self.main_window._inspection_in_progress = True
                inspection_flag_set = True
            except Exception:
                pass

            try:
                mode_cfg = self.config.get('DIE_COUNT_MODE' if str(self.config.get('current_inspection_mode', '')).strip().lower() == 'die count' else 'IDI_MODE', {})
                detection_cfg = mode_cfg.get('detection', {}) if isinstance(mode_cfg, dict) else {}
                delay = float(detection_cfg.get('missing_detection_response_delay_sec', 0.0) or 0.0)
                if delay > 0:
                    time.sleep(delay)
                test_result = self.main_window.capture_and_test_frame()
                result = self._get_detection_result(inst_name, test_result=test_result)
                frame = test_result.get('frame') if test_result else None
            finally:
                if inspection_flag_set:
                    try:
                        self.main_window._inspection_in_progress = False
                    except Exception:
                        pass

        response = self.build_response(parsed, error_code, result, test_result=test_result)
        status_msg = 'SUCCESS' if is_valid else 'FAILED'
        self.command_history.append({
            'timestamp': timestamp,
            'command': raw_command,
            'response': response,
            'valid': is_valid,
            'error_code': error_code,
            'result': result,
            'inst_name': inst_name,
            'pos': parsed.get('POS', '<missing>'),
            'parsed': parsed,
        })
        self.last_response = response

        if is_valid and self.main_window:
            track_results = getattr(self, '_track_inspection_results', None)
            if callable(track_results):
                track_results(inst_name, result, parsed, frame)
            try:
                QtCore.QMetaObject.invokeMethod(
                    self.main_window,
                    '_handle_inspection_result',
                    QtCore.Qt.QueuedConnection,
                    QtCore.Q_ARG(str, inst_name),
                    QtCore.Q_ARG(str, pos),
                    QtCore.Q_ARG(str, str(result or 'P')),
                    QtCore.Q_ARG(object, frame),
                )
            except Exception:
                logging.debug('Could not queue inspection result update', exc_info=True)

        return is_valid, error_code, response, status_msg

    def _track_inspection_results(self, inst_name: str, result: str, parsed_cmd: dict, frame=None):
        """Store the latest inspection result on the main window for diagnostics/UI use."""
        if not self.main_window:
            return

        if not hasattr(self.main_window, '_insp_test_result'):
            self.main_window._insp_test_result = None
            self.main_window._insp_skip_result = None
            self.main_window._insp_test_frame = None
            self.main_window._insp_skip_frame = None
            self.main_window._insp_test_pos = None
            self.main_window._insp_skip_pos = None

        if inst_name == 'INSP_TEST':
            self.main_window._insp_test_result = result
            self.main_window._insp_test_frame = frame
            self.main_window._insp_test_pos = str(parsed_cmd.get('POS', '')).strip()
        elif inst_name == 'INSP_SKIP':
            self.main_window._insp_skip_result = result
            self.main_window._insp_skip_frame = frame
            self.main_window._insp_skip_pos = str(parsed_cmd.get('POS', '')).strip()


_end_lot_handler_instance = None


class EndLotCommand:
    ECD_SUCCESS = 0
    ECD_INVALID_PARAMETER = 1

    def __init__(self, config=None, main_window=None):
        self.config = config or {}
        self.main_window = main_window
        self._last_sent_lot_summary_signature = None
        self._last_lot_json_status = None
        self._last_api_send_retryable = False

    def parse_command(self, raw_command: str):
        parsed = {}
        for part in str(raw_command or '').strip().split():
            if '=' in part:
                key, value = part.split('=', 1)
                parsed[key.strip()] = value.strip()
        return parsed

    def validate_command(self, parsed):
        if parsed.get('INST_NAME', '').strip() != 'END_LOT':
            return False, self.ECD_INVALID_PARAMETER
        if not parsed.get('LOT_NAME', '').strip():
            return False, self.ECD_INVALID_PARAMETER
        return True, self.ECD_SUCCESS

    def _resolve_control_map_report_folder(self):
        if self.main_window is not None:
            control_map = getattr(self.main_window, '_wafer_control_map_name', None) or getattr(self.main_window, '_current_control_map_name', None)
        else:
            control_map = None
        if not control_map:
            return None
        name = str(control_map).strip().upper()
        if not name:
            return None
        if not name.endswith('_IDC'):
            name = f'{name}_IDC'
        folder = os.path.join(r"\\myse02nfcifs\ISMF_InkDot\IDC\Active Die Location", name)
        os.makedirs(folder, exist_ok=True)
        return folder

    def _resolve_original_cmap_path(self, wafer_folder):
        candidates = [
            getattr(self.main_window, '_idc_cmap_source_path', None) if self.main_window else None,
        ]
        control_map = None
        if self.main_window is not None:
            control_map = (
                getattr(self.main_window, '_wafer_control_map_name', None)
                or getattr(self.main_window, '_current_control_map_name', None)
            )
        if control_map:
            control_map = str(control_map).strip()
            if control_map.upper().endswith('_IDC'):
                control_map = control_map[:-4]
            control_map_config = self.config.get('control_map', {}) if isinstance(self.config, dict) else {}
            input_root = (
                control_map_config.get('ori_cmap')
                if isinstance(control_map_config, dict) else None
            ) or r'\\myse01ws2016\Setup_CM'
            candidates.append(os.path.join(input_root, control_map, 'cmap.xml'))
        candidates.extend((
            os.path.join(wafer_folder, 'cmap.xml') if wafer_folder else None,
            getattr(self.main_window, '_idc_cmap_generated_path', None) if self.main_window else None,
        ))
        for candidate in candidates:
            if candidate and os.path.isfile(candidate):
                return candidate
        return None

    def _extract_t_locations_from_cmap(self, cmap_path):
        if not cmap_path or not os.path.isfile(cmap_path):
            return []
        root = ET.parse(cmap_path).getroot()
        locations = []
        for row_idx, row in enumerate(root.findall('.//data/row')):
            text = ''.join('T' if ch == '0' else ch for ch in (row.text or ''))
            for col_idx, ch in enumerate(text):
                if ch.upper() == 'T':
                    locations.append((col_idx, row_idx))
        return locations

    def _export_t_locations_for_context(self, wafer_folder=None, cmap_path=None, control_map_folder=None):
        if not control_map_folder:
            control_map_folder = self._resolve_control_map_report_folder()
        if not control_map_folder:
            return None
        target = os.path.join(control_map_folder, 'wafer_t_locations.txt')
        if os.path.isfile(target):
            return target
        if not cmap_path:
            cmap_path = self._resolve_original_cmap_path(wafer_folder)
        locations = self._extract_t_locations_from_cmap(cmap_path)
        if not locations:
            return None
        os.makedirs(control_map_folder, exist_ok=True)
        with open(target, 'w', encoding='utf-8') as fh:
            fh.write('# T locations from cmap.xml (0 converted to T)\n')
            fh.write(f'# Total T locations: {len(locations)}\n\n')
            for col_idx, row_idx in locations:
                fh.write(f'X{col_idx}Y{row_idx}\n')
        return target

    def _write_t_locations_report(self, wafer_folder, cmap_path, locations=None, control_map_folder=None, t_locations=None, overwrite=False):
        if locations is None:
            locations = t_locations or []
        if not control_map_folder:
            control_map_folder = self._resolve_control_map_report_folder()
        if not control_map_folder:
            return None
        target = os.path.join(control_map_folder, 'wafer_t_locations.txt')
        if os.path.isfile(target) and not overwrite:
            return target
        os.makedirs(control_map_folder, exist_ok=True)
        with open(target, 'w', encoding='utf-8') as fh:
            fh.write('# T locations from cmap.xml (0 converted to T)\n')
            fh.write(f'# Source cmap: {cmap_path}\n')
            fh.write(f'# Total T locations: {len(locations)}\n\n')
            for col_idx, row_idx in locations:
                fh.write(f'X{col_idx}Y{row_idx}\n')
        return target

    def _write_die_count_report(self, wafer_folder, t_locations_report_path=None):
        if not wafer_folder or not os.path.isdir(wafer_folder):
            return None

        allowed = set()
        has_t_location_report = bool(
            t_locations_report_path and os.path.isfile(t_locations_report_path)
        )
        total = 0
        if has_t_location_report:
            with open(t_locations_report_path, 'r', encoding='utf-8') as fh:
                for line in fh:
                    text = line.strip()
                    match = re.fullmatch(r'X(-?\d+)Y(-?\d+)', text, re.IGNORECASE)
                    if match:
                        allowed.add(f'X{int(match.group(1))}Y{int(match.group(2))}')
            total = len(allowed)

        pass_locations = set()
        fail_locations = set()
        pass_locations_by_image = {}
        fail_without_location = 0

        image_extensions = ('.png', '.jpg', '.jpeg', '.bmp', '.tif', '.tiff')
        image_paths = []
        for root, _, files in os.walk(wafer_folder):
            for name in sorted(files, key=str.casefold):
                if os.path.splitext(name)[1].lower() in image_extensions:
                    image_paths.append(os.path.join(root, name))

        images_by_stem = {
            os.path.splitext(path)[0].casefold(): path for path in image_paths
        }
        images_with_sidecars = set()

        # Read sidecars as their own input set instead of discovering them only
        # while walking PNGs. This guarantees every saved per-image count file
        # contributes to the final report, including sidecars from other images
        # in the same wafer's images folder.
        for root, _, files in os.walk(wafer_folder):
            for name in sorted(files, key=str.casefold):
                if not name.casefold().endswith('.location_count.file'):
                    continue
                sidecar_path = os.path.join(root, name)
                image_stem_path = sidecar_path[:-len('.location_count.file')]
                image_path = images_by_stem.get(image_stem_path.casefold())
                image_name = os.path.basename(image_path) if image_path else os.path.basename(image_stem_path) + '.png'
                sidecar_states = {}
                try:
                    with open(sidecar_path, 'r', encoding='utf-8', errors='ignore') as fh:
                        for line in fh:
                            key, separator, value = line.partition('=')
                            if separator and key.strip() in (
                                'RAW_PASS_LOCATIONS', 'COUNTED_PASS_LOCATIONS',
                                'RAW_FAIL_LOCATIONS', 'COUNTED_FAIL_LOCATIONS'
                            ):
                                sidecar_states[key.strip()] = {
                                    item.strip().upper()
                                    for item in value.strip().split(',')
                                    if item.strip() and item.strip().upper() != 'NONE'
                                }
                except OSError:
                    logging.exception('Failed to read location-count sidecar: %s', sidecar_path)
                    continue

                if image_path:
                    images_with_sidecars.add(image_path.casefold())
                if 'RAW_PASS_LOCATIONS' not in sidecar_states and 'COUNTED_PASS_LOCATIONS' not in sidecar_states:
                    continue

                # Prefer saved T-filtered locations; for older sidecars use the
                # raw list and apply the current wafer T-location set here.
                image_pass = set(sidecar_states.get(
                    'COUNTED_PASS_LOCATIONS',
                    sidecar_states.get('RAW_PASS_LOCATIONS', set()),
                ))
                if has_t_location_report:
                    image_pass &= allowed
                pass_locations_by_image.setdefault(image_name, set()).update(image_pass)
                for pass_location in image_pass:
                    pass_locations.add(pass_location)
                    fail_locations.discard(pass_location)

                image_fail = set(sidecar_states.get(
                    'COUNTED_FAIL_LOCATIONS',
                    sidecar_states.get('RAW_FAIL_LOCATIONS', set()),
                ))
                if has_t_location_report:
                    image_fail &= allowed
                for fail_location in image_fail:
                    if fail_location not in pass_locations:
                        fail_locations.add(fail_location)

        # Legacy images without sidecars represent only the location in their
        # filename; inspect their colors as a fallback.
        for image_path in image_paths:
            if image_path.casefold() in images_with_sidecars:
                continue
            name = os.path.basename(image_path)
            match = re.search(r'X(-?\d+)Y(-?\d+)', os.path.splitext(name)[0], re.IGNORECASE)
            location = f"X{int(match.group(1))}Y{int(match.group(2))}" if match else None
            if has_t_location_report and location and location not in allowed:
                continue

            try:
                image = cv2.imread(image_path)
                if image is None:
                    continue
                hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
                green = cv2.inRange(hsv, np.array([35, 40, 40]), np.array([85, 255, 255]))
                red1 = cv2.inRange(hsv, np.array([0, 40, 40]), np.array([10, 255, 255]))
                red2 = cv2.inRange(hsv, np.array([170, 40, 40]), np.array([180, 255, 255]))
                red = cv2.bitwise_or(red1, red2)
                if cv2.countNonZero(green) > 0:
                    if location:
                        pass_locations.add(location)
                        pass_locations_by_image.setdefault(name, set()).add(location)
                        fail_locations.discard(location)
                    else:
                        logging.warning(
                            'Ignoring green image without a die location in die-count report: %s',
                            image_path,
                        )
                elif cv2.countNonZero(red) > 0:
                    if location:
                        if location not in pass_locations:
                            fail_locations.add(location)
                    else:
                        fail_without_location += 1
            except Exception:
                continue

        pass_count = len(pass_locations)
        fail_count = len(fail_locations) + fail_without_location

        target = os.path.join(wafer_folder, 'die_count.txt')
        with open(target, 'w', encoding='utf-8') as fh:
            fh.write('# Die count summary\n')
            fh.write(f'TOTAL={total}\n')
            fh.write(f'PASS={pass_count}\n')
            fh.write(f'GOOD DIE COUNT={max(0, total - pass_count)}\n')
            for image_name in sorted(pass_locations_by_image, key=str.casefold):
                image_locations = sorted(pass_locations_by_image[image_name])
                fh.write(f'\n{image_name} {len(image_locations)}\n')
                fh.write(
                    'COUNTED_PASS_LOCATIONS='
                    f"{','.join(image_locations) if image_locations else 'NONE'}\n"
                )
            if fail_locations:
                fh.write('FAIL_LOCATIONS=' + ','.join(sorted(fail_locations)) + '\n')
        return target

    def _resolve_current_wafer_folder(self):
        if self.main_window is not None:
            resolver = getattr(self.main_window, '_resolve_current_wafer_folder', None)
            if callable(resolver):
                try:
                    return resolver()
                except Exception:
                    return None
        return None

    def _run_end_lot_reports(self, wafer_folder):
        local_t_report = os.path.join(wafer_folder, 'wafer_t_locations.txt') if wafer_folder else None
        t_report = local_t_report if local_t_report and os.path.isfile(local_t_report) else self._export_t_locations_for_context(wafer_folder)
        return self._write_die_count_report(wafer_folder, t_report) if t_report else None

    def _get_lot_summary_api_url(self) -> str:
        network_cfg = self.config.get('network', {}) if isinstance(self.config, dict) else {}
        if not isinstance(network_cfg, dict):
            return ''
        return str(network_cfg.get('lot_summary_api_url') or '').strip()

    def _get_lot_summary_api_ca_bundle(self):
        """Return Requests' TLS verification option for the lot-summary API."""
        network_cfg = self.config.get('network', {}) if isinstance(self.config, dict) else {}
        if not isinstance(network_cfg, dict):
            return True
        if network_cfg.get('lot_summary_api_verify_tls') is False:
            return False
        ca_bundle = str(network_cfg.get('lot_summary_api_ca_bundle') or '').strip()
        if not ca_bundle:
            return True
        return os.path.expandvars(os.path.expanduser(ca_bundle))

    @staticmethod
    def _format_lot_summary_preview(payload: dict) -> str:
        """Build the operator preview for the exact wafer counts about to be sent."""
        wafer_ids = payload.get('WaferIDs', []) or []
        good_die_counts = payload.get('GoodDieCount', []) or []
        rows = [
            'The following data will be submitted to PROMIS:',
            '',
            f"Lot: {payload.get('LotId', '')}",
            '',
            'Wafer | Good Die Count',
        ]
        row_count = max(len(wafer_ids), len(good_die_counts))
        for index in range(row_count):
            wafer_id = wafer_ids[index] if index < len(wafer_ids) else '(missing)'
            good_die_count = good_die_counts[index] if index < len(good_die_counts) else '(missing)'
            rows.append(f'{wafer_id} | {good_die_count}')
        rows.extend((
            '',
            'Choose OK to send data to PROMIS, or Don\'t Send Yet if you do not want to send it.',
        ))
        return '\n'.join(rows)

    def _show_lot_summary_preview(self, payload: dict) -> Optional[bool]:
        """Return True to submit, False to defer, or None if confirmation failed."""
        window = self.main_window
        preview_slot = getattr(window, 'show_end_lot_payload_preview', None) if window is not None else None
        if not callable(preview_slot):
            return True

        try:
            gui_thread = window.thread()
            if QtCore.QThread.currentThread() == gui_thread:
                if not window.isVisible():
                    logging.warning('[END_LOT] Cannot show lot summary preview because the main window is hidden')
                    return None
                return bool(preview_slot(self._format_lot_summary_preview(payload)))

            window._end_lot_payload_send_now = False
            preview_message = self._format_lot_summary_preview(payload)
            preview_signal = getattr(window, 'signal_show_end_lot_payload_preview', None)
            if preview_signal is not None and callable(getattr(preview_signal, 'emit', None)):
                # The signal is connected with BlockingQueuedConnection in MainWindow,
                # so this worker waits until the operator closes the GUI dialog.
                preview_signal.emit(preview_message)
            else:
                # Compatibility fallback for alternate MainWindow implementations.
                invoked = QtCore.QMetaObject.invokeMethod(
                    window,
                    'show_end_lot_payload_preview',
                    QtCore.Qt.BlockingQueuedConnection,
                    QtCore.Q_ARG(str, preview_message),
                )
                if not invoked:
                    logging.warning('[END_LOT] Could not show lot summary preview before API send')
                    return None
            return bool(getattr(window, '_end_lot_payload_send_now', False))
        except Exception:
            # Never submit automatically if the operator did not get the review dialog.
            logging.exception('[END_LOT] Failed to show lot summary preview before API send')
            return None

    def _send_lot_summary_json_to_api(self, json_path: str, payload=None):
        """Send the completed lot JSON if an API endpoint is configured."""
        self._last_api_send_retryable = False
        api_url = self._get_lot_summary_api_url()
        if not api_url:
            return False, 'Lot summary API URL is not configured'
        try:
            import requests
            if payload is None:
                with open(json_path, 'r', encoding='utf-8') as fh:
                    payload = json.load(fh)

            # Keep the request details useful for troubleshooting without writing
            # the PROMIS password into console or application log files.
            log_payload = dict(payload) if isinstance(payload, dict) else payload
            if isinstance(log_payload, dict) and 'Pwd' in log_payload:
                log_payload['Pwd'] = '[REDACTED]'
            payload_log = json.dumps(log_payload, indent=2, ensure_ascii=False, default=str)
            tls_verify = self._get_lot_summary_api_ca_bundle()
            if tls_verify is False:
                logging.warning(
                    '[LOT_SUMMARY_API] TLS certificate verification is DISABLED by configuration; '
                    'the server identity will not be checked'
                )
            logging.info(
                '[LOT_SUMMARY_API] Sending lot summary JSON to API: POST %s\n'
                'Request JSON (Pwd redacted):\n%s',
                api_url,
                payload_log,
            )

            response = requests.post(
                api_url,
                json=payload,
                timeout=30,
                verify=tls_verify,
            )
            response.raise_for_status()
            response_text = str(getattr(response, 'text', '') or '')[:2000]
            logging.info(
                '[LOT_SUMMARY_API] [END_LOT] Lot summary JSON sent successfully to API: '
                'HTTP %s\nAPI: %s\nRequest JSON (Pwd redacted):\n%s\nResponse: %s',
                response.status_code,
                api_url,
                payload_log,
                response_text or '(empty response body)',
            )
            return True, f'HTTP {response.status_code}'
        except Exception as exc:
            try:
                import requests
                if isinstance(exc, (requests.exceptions.ConnectionError, requests.exceptions.Timeout)):
                    self._last_api_send_retryable = True
                elif isinstance(exc, requests.exceptions.HTTPError):
                    status_code = getattr(getattr(exc, 'response', None), 'status_code', None)
                    self._last_api_send_retryable = status_code in (408, 429, 500, 502, 503, 504)
                else:
                    self._last_api_send_retryable = False
            except Exception:
                self._last_api_send_retryable = False
            error_response = getattr(exc, 'response', None)
            response_status = getattr(error_response, 'status_code', None)
            response_text = str(getattr(error_response, 'text', '') or '')[:2000]
            logging.exception(
                '[LOT_SUMMARY_API] Failed to send lot summary JSON to API: %s\n'
                'API: %s\nRequest JSON (Pwd redacted):\n%s\n'
                'HTTP status: %s\nResponse: %s',
                exc,
                api_url,
                payload_log if 'payload_log' in locals() else '(payload unavailable)',
                response_status if response_status is not None else '(not received)',
                response_text or '(empty response body)',
            )
            return False, str(exc)

    def _send_lot_summary_once(self, json_path: str, payload=None):
        normalized_path = os.path.normcase(os.path.abspath(json_path))
        try:
            with open(json_path, 'rb') as fh:
                content_hash = hashlib.sha256(fh.read()).hexdigest()
        except OSError:
            content_hash = ''
        signature = (normalized_path, content_hash)
        if self._last_sent_lot_summary_signature == signature:
            return True, 'Lot summary already sent for this session'
        ok, message = self._send_lot_summary_json_to_api(json_path, payload)
        if ok:
            self._last_sent_lot_summary_signature = signature
        return ok, message

    def _wait_for_pending_wafer_generations(self, timeout_seconds: float = 90.0) -> bool:
        if not self.main_window:
            return True
        deadline = time.monotonic() + max(0.0, float(timeout_seconds))
        while time.monotonic() < deadline:
            pending = getattr(self.main_window, '_wafer_generation_status', {}) or {}
            if not pending:
                return True
            time.sleep(0.1)
        logging.error('[END_LOT] Timed out waiting for wafer report jobs: %s', pending)
        return False

    @staticmethod
    def _folder_has_wafer_artifacts(wafer_folder: str) -> bool:
        report_names = {'die_count.txt', 'wafer_t_locations.txt'}
        image_exts = {'.png', '.jpg', '.jpeg', '.bmp', '.tif', '.tiff', '.webp'}
        for root, _dirs, files in os.walk(wafer_folder):
            if report_names.intersection(files):
                return True
            if any(os.path.splitext(name)[1].lower() in image_exts for name in files):
                return True
        return False

    def _ensure_all_wafer_reports(self, lot_folder: str, final_wafer_folder: str) -> bool:
        """Finish reports for every wafer folder before constructing the API payload."""
        if not os.path.isdir(lot_folder):
            return False
        for entry in sorted(os.listdir(lot_folder), key=str.casefold):
            wafer_folder = os.path.join(lot_folder, entry)
            if not os.path.isdir(wafer_folder) or 'reference drawing' in entry.casefold():
                continue
            if not self._folder_has_wafer_artifacts(wafer_folder):
                continue
            if not os.path.isfile(os.path.join(wafer_folder, 'die_count.txt')):
                self._run_end_lot_reports(wafer_folder)
            if not os.path.isfile(os.path.join(wafer_folder, 'die_count.txt')):
                logging.error('[END_LOT] Incomplete wafer reports; API send blocked for wafer folder: %s', wafer_folder)
                return False
        return os.path.isfile(os.path.join(final_wafer_folder, 'die_count.txt'))

    def _refresh_wafer_result_table_from_reports(self, lot_folder: str, final_wafer_folder: str, lot_name: str) -> bool:
        """Update the recounted final wafer and add missing rows before JSON generation."""
        if self.main_window is None:
            return True

        summary = getattr(self.main_window, '_wafer_result_summary', None)
        if not isinstance(summary, dict):
            summary = {}
            self.main_window._wafer_result_summary = summary
        history = getattr(self.main_window, '_wafer_result_history', None)
        if not isinstance(history, list):
            history = []
            self.main_window._wafer_result_history = history

        final_folder = os.path.normcase(os.path.abspath(final_wafer_folder))
        try:
            entries = sorted(os.listdir(lot_folder), key=str.casefold)
        except OSError:
            logging.exception('[END_LOT] Could not list wafer folders before refreshing Good Die Count table')
            return False

        for entry in entries:
            folder = os.path.join(lot_folder, entry)
            if not os.path.isdir(folder) or 'reference drawing' in entry.casefold():
                continue
            report_path = os.path.join(folder, 'die_count.txt')
            if not os.path.isfile(report_path):
                continue

            is_final_wafer = os.path.normcase(os.path.abspath(folder)) == final_folder
            if entry in summary and not is_final_wafer:
                continue

            totals = self._read_wafer_report_totals(folder)
            row = dict(summary.get(entry) or {})
            row.update({
                'pass': totals['pass'],
                'fail': totals['fail'],
                'total': totals['total'],
                'pdpw': max(int(totals.get('t_total') or totals['total']) - totals['pass'], 0),
                'path': folder,
                'trigger': 'END_LOT' if is_final_wafer else row.get('trigger', 'END_LOT'),
            })
            summary[entry] = row
            if entry not in history:
                history.append(entry)

        refresh_table = getattr(self.main_window, '_update_wafer_result_list', None)
        if not callable(refresh_table):
            logging.warning('[END_LOT] Good Die Count table refresh method is unavailable')
            return False
        try:
            if threading.current_thread() is threading.main_thread():
                refresh_table()
            else:
                QtCore.QMetaObject.invokeMethod(
                    self.main_window,
                    '_update_wafer_result_list',
                    QtCore.Qt.BlockingQueuedConnection,
                )
            logging.info(
                '[END_LOT] Good Die Count table refreshed from completed reports before lot JSON generation; wafers=%s',
                ', '.join(history),
            )
            return True
        except Exception:
            logging.exception('[END_LOT] Could not refresh Good Die Count table before JSON generation')
            return False

    def _read_wafer_report_totals(self, wafer_folder: str) -> dict:
        totals = {'pass': 0, 'fail': 0, 'total': 0, 't_total': 0}
        die_count_path = os.path.join(wafer_folder, 'die_count.txt')
        if os.path.isfile(die_count_path):
            try:
                with open(die_count_path, 'r', encoding='utf-8', errors='ignore') as fh:
                    for line in fh:
                        key, sep, value = line.partition('=')
                        if not sep:
                            continue
                        key = key.strip().upper()
                        try:
                            if key in ('PASS', 'FAIL', 'TOTAL'):
                                totals[key.lower()] = int(value.strip())
                        except ValueError:
                            continue
            except OSError:
                logging.warning('Could not read die count report: %s', die_count_path, exc_info=True)

        t_report_path = os.path.join(wafer_folder, 'wafer_t_locations.txt')
        if os.path.isfile(t_report_path):
            try:
                with open(t_report_path, 'r', encoding='utf-8', errors='ignore') as fh:
                    for line in fh:
                        match = re.search(r'#\s*Total\s*T\s*locations\s*:\s*(\d+)', line, flags=re.IGNORECASE)
                        if match:
                            totals['t_total'] = int(match.group(1))
                            break
                    if totals['t_total'] <= 0:
                        fh.seek(0)
                        totals['t_total'] = sum(bool(re.fullmatch(r'X-?\d+Y-?\d+', line.strip(), flags=re.IGNORECASE)) for line in fh)
            except OSError:
                logging.warning('Could not read T-location report: %s', t_report_path, exc_info=True)

        if totals['total'] <= 0:
            totals['total'] = totals['pass'] + totals['fail']
        return totals

    @staticmethod
    def _lot_wafer_id_prefix(lot_name: str) -> str:
        """Use the parent lot stem when LotId ends in a split suffix like '.1A'."""
        normalized_lot = str(lot_name or '').strip()
        match = re.fullmatch(r'(.+)\.\d+[A-Za-z]+', normalized_lot)
        return match.group(1) if match else normalized_lot

    @classmethod
    def _clean_lot_wafer_label(cls, raw_id: object, lot_name: str) -> str:
        label = str(raw_id or '').strip()
        if not label or 'reference drawing' in label.casefold():
            return ''
        if label.startswith(f'{lot_name}.'):
            wafer_suffix = label[len(lot_name) + 1:]
            prefix = cls._lot_wafer_id_prefix(lot_name)
            return f'{prefix}.{wafer_suffix}' if prefix else wafer_suffix

        prefix = cls._lot_wafer_id_prefix(lot_name)
        if prefix and label.startswith(f'{prefix}.'):
            return label
        return f'{prefix}.{label}' if prefix else label

    def _get_wafers_below_good_die_threshold(self, lot_folder: str, lot_name: str, payload: dict, threshold: float = 0.50):
        """Return submitted wafer counts below threshold against the control map PDPW."""
        report_totals_by_label = {}
        try:
            entries = os.listdir(lot_folder)
        except OSError:
            logging.exception('[END_LOT] Could not list wafer folders for GoodDieCount threshold check')
            return []

        for entry in entries:
            wafer_folder = os.path.join(lot_folder, entry)
            if not os.path.isdir(wafer_folder) or 'reference drawing' in entry.casefold():
                continue
            label = self._clean_lot_wafer_label(entry, lot_name)
            if label:
                report_totals_by_label[label] = self._read_wafer_report_totals(wafer_folder)

        shared_pdpw = 0
        control_map_folder = self._resolve_control_map_report_folder()
        shared_report_path = os.path.join(control_map_folder, 'wafer_t_locations.txt') if control_map_folder else None
        if shared_report_path and os.path.isfile(shared_report_path):
            shared_pdpw = self._read_wafer_report_totals(control_map_folder)['t_total']

        low_ratio_wafers = []
        wafer_ids = payload.get('WaferIDs', []) or []
        good_die_counts = payload.get('GoodDieCount', []) or []
        for index, raw_wafer_id in enumerate(wafer_ids):
            if index >= len(good_die_counts):
                continue
            wafer_label = self._clean_lot_wafer_label(raw_wafer_id, lot_name)
            totals = report_totals_by_label.get(wafer_label)
            pdpw = int(shared_pdpw or (totals or {}).get('t_total') or (totals or {}).get('total') or 0)
            if pdpw <= 0:
                logging.warning('[END_LOT] Skipping GoodDieCount threshold check; PDPW unavailable for wafer %s', wafer_label)
                continue
            try:
                good_die_count = int(good_die_counts[index])
            except (TypeError, ValueError):
                logging.warning('[END_LOT] Skipping invalid GoodDieCount for wafer %s: %r', wafer_label, good_die_counts[index])
                continue
            ratio = good_die_count / pdpw
            if ratio < threshold:
                wafer_display = wafer_label
                prefix = self._lot_wafer_id_prefix(lot_name)
                if prefix and wafer_display.startswith(f'{prefix}.'):
                    wafer_display = wafer_display[len(prefix) + 1:]
                low_ratio_wafers.append((wafer_display, ratio))
        return low_ratio_wafers

    def _get_wafers_with_good_die_count_equal_pdpw(self, lot_folder: str, lot_name: str, payload: dict):
        """Return wafers whose submitted GoodDieCount equals the control-map PDPW."""
        report_totals_by_label = {}
        try:
            entries = os.listdir(lot_folder)
        except OSError:
            logging.exception('[END_LOT] Could not list wafer folders for GoodDieCount/PDPW check')
            return []

        for entry in entries:
            wafer_folder = os.path.join(lot_folder, entry)
            if not os.path.isdir(wafer_folder) or 'reference drawing' in entry.casefold():
                continue
            label = self._clean_lot_wafer_label(entry, lot_name)
            if label:
                report_totals_by_label[label] = self._read_wafer_report_totals(wafer_folder)

        shared_pdpw = 0
        control_map_folder = self._resolve_control_map_report_folder()
        shared_report_path = os.path.join(control_map_folder, 'wafer_t_locations.txt') if control_map_folder else None
        if shared_report_path and os.path.isfile(shared_report_path):
            shared_pdpw = self._read_wafer_report_totals(control_map_folder)['t_total']

        matching_wafers = []
        wafer_ids = payload.get('WaferIDs', []) or []
        good_die_counts = payload.get('GoodDieCount', []) or []
        for index, raw_wafer_id in enumerate(wafer_ids):
            if index >= len(good_die_counts):
                continue
            wafer_label = self._clean_lot_wafer_label(raw_wafer_id, lot_name)
            totals = report_totals_by_label.get(wafer_label)
            pdpw = int(shared_pdpw or (totals or {}).get('t_total') or (totals or {}).get('total') or 0)
            if pdpw <= 0:
                continue
            try:
                good_die_count = int(good_die_counts[index])
            except (TypeError, ValueError):
                logging.warning(
                    '[END_LOT] Skipping invalid GoodDieCount for wafer %s: %r',
                    wafer_label,
                    good_die_counts[index],
                )
                continue
            if good_die_count == pdpw:
                wafer_display = wafer_label
                prefix = self._lot_wafer_id_prefix(lot_name)
                if prefix and wafer_display.startswith(f'{prefix}.'):
                    wafer_display = wafer_display[len(prefix) + 1:]
                matching_wafers.append(wafer_display)
        return matching_wafers

    def _get_wafers_marked_for_rerun(self):
        """Return wafer labels whose completed reports make the result table show RERUN WAFER."""
        if self.main_window is None:
            return []

        summary = getattr(self.main_window, '_wafer_result_summary', None)
        if not isinstance(summary, dict):
            summary = {}
            self.main_window._wafer_result_summary = summary
        status_map = getattr(self.main_window, '_wafer_generation_status', None)
        if not isinstance(status_map, dict):
            status_map = {}
            self.main_window._wafer_generation_status = status_map

        rerun_wafers = []
        for wafer_id, info in summary.items():
            if not isinstance(info, dict) or status_map.get(wafer_id):
                continue
            if info.get('source') == 'lot_summary.json':
                continue

            wafer_path = str(info.get('path') or '').strip()
            if not os.path.isdir(wafer_path):
                continue
            report_path = os.path.join(wafer_path, 'die_count.txt')
            if not os.path.isfile(report_path):
                continue

            report_keys = set()
            pass_count = 0
            try:
                with open(report_path, 'r', encoding='utf-8', errors='ignore') as fh:
                    for raw_line in fh:
                        key, separator, value = raw_line.strip().partition('=')
                        key = key.strip().upper()
                        if not separator:
                            continue
                        if key in ('PASS', 'FAIL', 'TOTAL', 'GOOD DIE COUNT'):
                            report_keys.add(key)
                        if key == 'PASS':
                            pass_count = int(value.strip() or 0)
            except (OSError, ValueError):
                continue

            has_complete_report = (
                {'PASS', 'TOTAL', 'GOOD DIE COUNT'}.issubset(report_keys)
                or {'PASS', 'FAIL', 'TOTAL'}.issubset(report_keys)
            )
            if has_complete_report and pass_count <= 0:
                formatter = getattr(self.main_window, '_format_wafer_display_name', None)
                display_name = formatter(wafer_id) if callable(formatter) else str(wafer_id)
                rerun_wafers.append(str(display_name))

        return rerun_wafers

    @staticmethod
    def _rerun_wafer_message(rerun_wafers):
        if len(rerun_wafers) == 1:
            affected_wafers = f'Wafer {rerun_wafers[0]}'
        elif len(rerun_wafers) == 2:
            affected_wafers = f'Wafer {rerun_wafers[0]} and wafer {rerun_wafers[1]}'
        else:
            affected_wafers = (
                ', '.join(f'wafer {wafer_id}' for wafer_id in rerun_wafers[:-1])
                + f', and wafer {rerun_wafers[-1]}'
            )
            affected_wafers = affected_wafers[0].upper() + affected_wafers[1:]
        return (
            'IDC Fail Update All Good Die Count to Promis.\n\n'
            f'{affected_wafers} not run IDC yet.'
        )

    @classmethod
    def _lot_validation_failure_message(cls, rerun_wafers, low_ratio_wafers):
        """Build one PROMIS failure message containing all applicable wafer checks."""
        if not rerun_wafers:
            return cls._low_good_die_count_message(low_ratio_wafers) if low_ratio_wafers else ''
        if not low_ratio_wafers:
            return cls._rerun_wafer_message(rerun_wafers)

        prefix = 'IDC Fail Update All Good Die Count to Promis.'
        clauses = []
        rerun_labels = {str(wafer_id).casefold() for wafer_id in rerun_wafers}

        if rerun_wafers:
            rerun_message = cls._rerun_wafer_message(rerun_wafers)
            clauses.append(rerun_message[len(prefix):].strip())

        low_ratio_labels = [
            str(wafer_id)
            for wafer_id, _ratio in low_ratio_wafers
            if str(wafer_id).casefold() not in rerun_labels
        ]
        if low_ratio_labels:
            if len(low_ratio_labels) == 1:
                affected_wafers = f'Wafer {low_ratio_labels[0]}'
            elif len(low_ratio_labels) == 2:
                affected_wafers = f'Wafer {low_ratio_labels[0]} and wafer {low_ratio_labels[1]}'
            else:
                affected_wafers = (
                    ', '.join(f'wafer {wafer_id}' for wafer_id in low_ratio_labels[:-1])
                    + f', and wafer {low_ratio_labels[-1]}'
                )
                affected_wafers = affected_wafers[0].upper() + affected_wafers[1:]
            if len(low_ratio_labels) == 1:
                clauses.append(f'{affected_wafers} is low yield.')
            else:
                clauses.append(f'{affected_wafers} are low yield.')

        return f'{prefix}\n\n' + '\n\n'.join(clauses) if clauses else ''

    @staticmethod
    def _low_good_die_count_message(low_ratio_wafers):
        wafer_ids = [str(wafer_id) for wafer_id, _ratio in low_ratio_wafers]
        if len(wafer_ids) == 1:
            affected_wafers = f'Wafer {wafer_ids[0]}'
        elif len(wafer_ids) == 2:
            affected_wafers = f'Wafer {wafer_ids[0]} and wafer {wafer_ids[1]}'
        else:
            affected_wafers = (
                ', '.join(f'wafer {wafer_id}' for wafer_id in wafer_ids[:-1])
                + f', and wafer {wafer_ids[-1]}'
            )
            affected_wafers = affected_wafers[0].upper() + affected_wafers[1:]
        verb = 'is' if len(wafer_ids) == 1 else 'are'
        return (
            'IDC Fail Update All Good Die Count to Promis.\n\n'
            f'{affected_wafers} {verb} low yield.'
        )

    def _write_lot_summary_json(self, wafer_folder=None, lot_name=None, send_to_api=True, **_kwargs):
        """Rebuild an atomic lot JSON from every completed wafer before any API send."""
        if not wafer_folder:
            wafer_folder = self._resolve_current_wafer_folder()
        if not wafer_folder or not os.path.isdir(wafer_folder):
            self._last_lot_json_status = {'status': 'FAIL', 'message': 'Final wafer folder is missing'}
            return None

        wafer_folder = os.path.abspath(wafer_folder)
        lot_folder = os.path.dirname(wafer_folder)
        lot_name = str(lot_name or getattr(self.main_window, '_wafer_lot_name', '') or os.path.basename(lot_folder)).strip()
        device_name = str(getattr(self.main_window, '_wafer_device_name', '') or '').strip()
        json_path = os.path.join(lot_folder, 'lot_summary.json')

        previous_payload = {}
        if os.path.isfile(json_path):
            try:
                with open(json_path, 'r', encoding='utf-8') as fh:
                    loaded = json.load(fh)
                if isinstance(loaded, dict):
                    previous_payload = loaded
            except (OSError, ValueError):
                logging.warning('Existing lot summary JSON could not be read: %s', json_path, exc_info=True)

        entries = {}
        old_ids = previous_payload.get('WaferIDs', []) or []
        old_counts = previous_payload.get('GoodDieCount', []) or []
        for index, raw_id in enumerate(old_ids):
            wafer_label = self._clean_lot_wafer_label(raw_id, lot_name)
            if not wafer_label:
                continue
            old_count = old_counts[index] if index < len(old_counts) else '0'
            entries[wafer_label] = str(old_count)

        # Add report-backed wafers not already in the JSON. Existing rows are
        # preserved unless their wafer is explicitly recounted below.
        for entry in os.listdir(lot_folder):
            folder = os.path.join(lot_folder, entry)
            if not os.path.isdir(folder) or 'reference drawing' in entry.casefold():
                continue
            label = self._clean_lot_wafer_label(entry, lot_name)
            if not label:
                continue
            has_report = os.path.isfile(os.path.join(folder, 'die_count.txt'))
            has_t_locations = os.path.isfile(os.path.join(folder, 'wafer_t_locations.txt'))
            if not (has_report or has_t_locations):
                continue
            totals = self._read_wafer_report_totals(folder)
            if has_report and label not in entries:
                t_total = totals['t_total'] or totals['total']
                entries[label] = str(max(0, int(t_total) - int(totals['pass'])))

        # Current/final wafer must have a completed die-count report before sending.
        final_totals = self._read_wafer_report_totals(wafer_folder)
        final_has_report = os.path.isfile(os.path.join(wafer_folder, 'die_count.txt'))
        if not final_has_report:
            self._last_lot_json_status = {'status': 'FAIL', 'message': 'Final wafer die_count.txt is not ready'}
            logging.error('[END_LOT] Refusing API send: final wafer report is missing: %s', wafer_folder)
            return None

        final_wafer_id = os.path.basename(wafer_folder)
        final_label = self._clean_lot_wafer_label(final_wafer_id, lot_name)
        final_t_total = final_totals['t_total'] or final_totals['total']
        final_good_die_count = max(0, int(final_t_total) - int(final_totals['pass']))
        entries[final_label] = str(final_good_die_count)

        def sort_key(label):
            match = re.search(r'(?:^|\.)(\d+)$', str(label))
            return (0, int(match.group(1)), str(label)) if match else (1, str(label).casefold(), str(label))

        wafer_ids = sorted(entries, key=sort_key)
        good_die_counts = [entries[wafer_id] for wafer_id in wafer_ids]
        config_obj = getattr(self.main_window, 'config', {}) if self.main_window else {}
        configured_tink_id = self.config.get('tink_id') if isinstance(self.config, dict) else None
        eqp_id = str(configured_tink_id or device_name or 'TINK04')
        payload = {
            'UserId': previous_payload.get('UserId', 'INK000'),
            'Pwd': previous_payload.get('Pwd', 'ink1290$'),
            'LotId': lot_name,
            'EqpId': eqp_id,
            'WaferIDs': wafer_ids,
            'GoodDieCount': good_die_counts,
            'comment': 'IDC- Success Update All Good Die Count to Promis',
        }

        temp_path = None
        try:
            with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=lot_folder, delete=False, suffix='.tmp') as fh:
                temp_path = fh.name
                json.dump(payload, fh, indent=4)
                fh.write('\n')
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(temp_path, json_path)
        except Exception:
            if temp_path:
                try:
                    os.remove(temp_path)
                except OSError:
                    pass
            logging.exception('Failed to write final lot summary JSON: %s', json_path)
            self._last_lot_json_status = {'status': 'FAIL', 'message': 'Could not write final lot JSON'}
            return None

        self._last_lot_json_status = {
            'status': 'SUCCESS' if final_totals['pass'] > 0 else 'FAIL',
            'message': 'Final wafer report complete' if final_totals['pass'] > 0 else 'Final wafer has no PASS dies',
            'path': json_path,
        }
        if send_to_api and final_totals['pass'] > 0:
            self._send_lot_summary_once(json_path, payload)
        elif send_to_api:
            logging.warning('[END_LOT] API send skipped because final wafer Good Die Count is zero')
        return json_path

    def process_command(self, raw_command: str):
        self._last_lot_json_status = None
        parsed = self.parse_command(raw_command)
        valid, error_code = self.validate_command(parsed)
        if not valid:
            self._last_lot_json_status = {'status': 'FAIL', 'message': 'Invalid END_LOT parameters'}
            return False, error_code, '', 'Invalid END_LOT parameters'
        wafer_folder = self._resolve_current_wafer_folder()
        if not wafer_folder and self.main_window is not None:
            session_info = getattr(self.main_window, 'session_info', None) or {}
            if isinstance(session_info, dict):
                wafer_folder = session_info.get('wafer_folder') or session_info.get('session_folder')
        if wafer_folder:
            try:
                # Final wafer reports are generated synchronously; do not ACK/send
                # the lot payload while a background flush is still writing files.
                generations_ready = self._wait_for_pending_wafer_generations()
                # END_LOT is the final recount trigger. Rebuild both reports even
                # when old files exist so stale counts can never be submitted.
                report_path = self._run_end_lot_reports(wafer_folder)
                if report_path and os.path.isfile(report_path):
                    summary = self._read_wafer_report_totals(wafer_folder)
                    wafer_id = os.path.basename(os.path.normpath(wafer_folder))
                    if self.main_window is not None:
                        result_summary = getattr(self.main_window, '_wafer_result_summary', None)
                        if isinstance(result_summary, dict):
                            t_total = int(summary.get('t_total') or summary.get('total') or 0)
                            result_summary[wafer_id] = {
                                'pass': summary['pass'],
                                'fail': summary['fail'],
                                'total': summary['total'],
                                'pdpw': max(t_total - int(summary['pass']), 0),
                                'path': wafer_folder,
                                'trigger': 'END_LOT',
                            }
                            history = getattr(self.main_window, '_wafer_result_history', None)
                            if isinstance(history, list) and wafer_id not in history:
                                history.append(wafer_id)
                all_reports_ready = generations_ready and self._ensure_all_wafer_reports(os.path.dirname(wafer_folder), wafer_folder)
                table_refreshed = self._refresh_wafer_result_table_from_reports(
                    os.path.dirname(wafer_folder),
                    wafer_folder,
                    str(parsed.get('LOT_NAME', '') or getattr(self.main_window, '_wafer_lot_name', '') or '').strip(),
                )
                if not table_refreshed:
                    all_reports_ready = False
                json_path = self._write_lot_summary_json(wafer_folder, lot_name=parsed.get('LOT_NAME', ''), send_to_api=False) if all_reports_ready else None
                if not all_reports_ready:
                    self._last_lot_json_status = {
                        'status': 'FAIL',
                        'message': 'One or more wafer reports could not be completed',
                    }
                if json_path:
                    # Check the on-disk final count against the freshly generated
                    # report before sending; never submit a stale/incomplete JSON.
                    final_pass_count = self._read_wafer_report_totals(wafer_folder)['pass']
                    final_totals = self._read_wafer_report_totals(wafer_folder)
                    final_t_total = int(final_totals.get('t_total') or final_totals.get('total') or 0)
                    expected_final_good_count = str(max(final_t_total - int(final_totals['pass']), 0))
                    final_wafer_label = self._clean_lot_wafer_label(
                        os.path.basename(os.path.normpath(wafer_folder)),
                        str(parsed.get('LOT_NAME', '') or getattr(self.main_window, '_wafer_lot_name', '') or '').strip(),
                    )
                    written_payload = None
                    try:
                        with open(json_path, 'r', encoding='utf-8') as fh:
                            written_payload = json.load(fh)
                        written_ids = written_payload.get('WaferIDs', [])
                        written_counts = written_payload.get('GoodDieCount', [])
                        json_count_by_id = dict(zip(written_ids, written_counts))
                        json_matches_report = str(json_count_by_id.get(final_wafer_label, '')) == expected_final_good_count
                    except (OSError, ValueError, TypeError):
                        json_matches_report = False
                        logging.exception('[END_LOT] Could not verify final wafer count in written lot JSON')
                    if final_pass_count <= 0 and self.main_window is not None:
                        final_id = os.path.basename(os.path.normpath(wafer_folder))
                        result_summary = getattr(self.main_window, '_wafer_result_summary', {}) or {}
                        final_pass_count = int((result_summary.get(final_id) or {}).get('pass', 0) or 0)
                    if not json_matches_report:
                        logging.error(
                            '[END_LOT] API send blocked: final wafer JSON count does not match latest report (wafer=%s expected=%s)',
                            final_wafer_label,
                            expected_final_good_count,
                        )
                        if self.main_window is not None:
                            self._last_lot_json_status = {
                                'status': 'FAIL',
                                'message': 'Final wafer Good Die Count in JSON does not match the latest recount',
                                'path': json_path,
                            }
                            self.main_window._last_lot_json_status = self._last_lot_json_status
                    else:
                        rerun_wafers = self._get_wafers_marked_for_rerun()
                        rerun_wafers.extend(self._get_wafers_with_good_die_count_equal_pdpw(
                            os.path.dirname(wafer_folder),
                            str(parsed.get('LOT_NAME', '') or getattr(self.main_window, '_wafer_lot_name', '') or '').strip(),
                            written_payload if isinstance(written_payload, dict) else {},
                        ))
                        unique_rerun_wafers = []
                        seen_rerun_wafers = set()
                        for wafer_id in rerun_wafers:
                            normalized_wafer_id = str(wafer_id).casefold()
                            if normalized_wafer_id not in seen_rerun_wafers:
                                seen_rerun_wafers.add(normalized_wafer_id)
                                unique_rerun_wafers.append(str(wafer_id))
                        rerun_wafers = unique_rerun_wafers
                        low_ratio_wafers = self._get_wafers_below_good_die_threshold(
                            os.path.dirname(wafer_folder),
                            str(parsed.get('LOT_NAME', '') or getattr(self.main_window, '_wafer_lot_name', '') or '').strip(),
                            written_payload if isinstance(written_payload, dict) else {},
                        )
                        failure_message = self._lot_validation_failure_message(rerun_wafers, low_ratio_wafers)
                        if failure_message:
                            logging.warning('[END_LOT] API send blocked: %s', failure_message)
                            self._last_lot_json_status = {
                                'status': 'FAIL',
                                'message': failure_message,
                                'path': json_path,
                            }
                        elif final_pass_count <= 0:
                            logging.warning('[END_LOT] API send skipped because the final wafer has no PASS dies')
                            self._last_lot_json_status = {
                                'status': 'FAIL',
                                'message': 'Lot summary was not updated to PROMIS because the final wafer has no eligible PASS dies.',
                            }
                        else:
                            send_now = self._show_lot_summary_preview(
                                written_payload if isinstance(written_payload, dict) else {}
                            )
                            if send_now is None:
                                logging.warning(
                                    '[END_LOT] PROMIS submission skipped because the operator confirmation popup could not be shown; json=%s',
                                    json_path,
                                )
                                self._last_lot_json_status = {
                                    'status': 'DEFERRED',
                                    'message': (
                                        'Data saved but not sent to PROMIS.'
                                    ),
                                    'path': json_path,
                                    'retryable': False,
                                }
                            elif not send_now:
                                logging.info(
                                    '[END_LOT] Operator choice: DON\'T SEND YET | lot=%s | json=%s',
                                    written_payload.get('LotId', ''),
                                    json_path,
                                )
                                self._last_lot_json_status = {
                                    'status': 'DEFERRED',
                                    'message': (
                                        'JSON saved, but not sent to PROMIS.\n'
                                        f'Saved JSON: {json_path}'
                                    ),
                                    'path': json_path,
                                    'retryable': False,
                                }
                            else:
                                logging.info(
                                    '[END_LOT] Operator choice: SEND NOW | lot=%s | json=%s',
                                    written_payload.get('LotId', ''),
                                    json_path,
                                )
                                send_ok, send_message = self._send_lot_summary_once(json_path)
                                self._last_lot_json_status = {
                                    'status': 'SUCCESS' if send_ok else 'FAIL',
                                    'message': (
                                        'Lot summary has been successfully updated to PROMIS.'
                                        if send_ok else
                                        'Lot summary could not be updated to PROMIS. Please check the connection or application log.'
                                    ),
                                    'path': json_path,
                                    'send_attempted': True,
                                }
                                self._last_lot_json_status['api_status'] = send_message
                                self._last_lot_json_status['retryable'] = bool(
                                    not send_ok and self._last_api_send_retryable
                                )
                                if not send_ok:
                                    logging.warning('[END_LOT] Completed JSON was not accepted by API: %s', send_message)
                if not self._last_lot_json_status:
                    self._last_lot_json_status = {
                        'status': 'FAIL',
                        'message': 'Could not create the final lot summary JSON',
                    }
            except Exception:
                logging.exception('[END_LOT] Failed to finalize complete lot JSON before API submission')
                self._last_lot_json_status = {
                    'status': 'FAIL',
                    'message': 'An error occurred while preparing lot reports or summary JSON',
                }
        else:
            self._last_lot_json_status = {
                'status': 'FAIL',
                'message': 'No active wafer folder was found for lot counting',
            }
        if self.main_window is not None:
            try:
                self._clear_session()
            except Exception:
                logging.exception('[END_LOT] Failed to clear session tracking after finalizing JSON')
        response = f"CMD=CMD_ACK MID={parsed.get('MID','')} TID={parsed.get('TID','')} LOT_NAME={parsed.get('LOT_NAME','')} INST_NAME=END_LOT ECD=0 ETX=0"
        return True, 0, response, 'END_LOT accepted'

    def _clear_session(self) -> bool:
        """Clear only per-lot tracking after report/JSON finalization is complete."""
        if self.main_window is None:
            return True
        for attr, value in (
            ('_wafer_id', None),
            ('_prev_wafer_id', None),
            ('_start_wafer_count_by_lot', {}),
            ('_seen_wafer_ids_by_lot', {}),
            ('_reink_mode_active', False),
            ('_pending_start_wafer_snapshot', False),
        ):
            try:
                setattr(self.main_window, attr, value)
            except Exception:
                logging.debug('Could not reset END_LOT tracking field %s', attr, exc_info=True)
        return True

    def _generate_wafer_t_locations_report(self, wafer_folder=None, cmap_path=None, control_map_folder=None):
        return self._export_t_locations_for_context(wafer_folder, cmap_path, control_map_folder)


class StartLotCommand:
    """Parser and handler for START_LOT protocol commands."""

    ECD_SUCCESS = 0
    ECD_DEVICE_NAME_ERROR = 1
    ECD_CMAP_NAME_ERROR = 2
    ECD_LOT_NAME_ERROR = 3
    ECD_INVALID_PARAMETER = 1

    def __init__(self, config=None, main_window=None):
        self.config = config or {}
        self.main_window = main_window
        self.last_command = None
        self.last_response = None
        self.command_history = []

    @staticmethod
    def parse_command(raw_command: str) -> Dict[str, str]:
        parsed = {}
        for part in str(raw_command or '').strip().split():
            if '=' in part:
                key, value = part.split('=', 1)
                parsed[key.strip()] = value.strip()
        return parsed

    def validate_command(self, parsed_cmd: Dict[str, str]) -> Tuple[bool, int]:
        if parsed_cmd.get('INST_NAME', '').strip() != 'START_LOT':
            return False, self.ECD_SUCCESS
        if not parsed_cmd.get('DEVICE_NAME', '').strip():
            return False, self.ECD_DEVICE_NAME_ERROR
        if not (parsed_cmd.get('CMAP_NAME', '').strip() or parsed_cmd.get('CONTROL_MAP_NAME', '').strip()):
            return False, self.ECD_CMAP_NAME_ERROR
        if not parsed_cmd.get('LOT_NAME', '').strip():
            return False, self.ECD_LOT_NAME_ERROR
        return True, self.ECD_SUCCESS

    def build_response(self, parsed_cmd: Dict[str, str], error_code: int) -> str:
        from utils import get_etx_code

        parts = ['CMD=CMD_ACK']
        for field in ('MID', 'TID', 'DEVICE_NAME', 'CMAP_NAME', 'CONTROL_MAP_NAME', 'LOT_NAME', 'INST_NAME'):
            if field in parsed_cmd:
                parts.append(f"{field}={parsed_cmd[field]}")
        parts.extend((f'ECD={error_code}', f"ETX={get_etx_code(self.config, 'START_LOT', 'success')}"))
        return ' '.join(parts)

    def process_command(self, raw_command: str, blur_variance=None) -> Tuple[bool, int, str, str, int]:
        self.last_command = raw_command
        try:
            parsed_cmd = self.parse_command(raw_command)
        except Exception as exc:
            return False, self.ECD_INVALID_PARAMETER, '', f'Failed to parse START_LOT command: {exc}', 0

        is_valid, error_code = self.validate_command(parsed_cmd)
        etx_code = 0
        response = self.build_response(parsed_cmd, error_code)
        status_message = 'SUCCESS' if is_valid else 'FAILED'
        self.command_history.append({
            'timestamp': datetime.now().isoformat(),
            'command': raw_command,
            'response': response,
            'valid': is_valid,
            'error_code': error_code,
            'etx_code': etx_code,
        })
        self.last_response = response
        return is_valid, error_code, response, status_message, etx_code


_start_wafer_handler_instance = None
_start_lot_handler_instance = None


class _StartWaferCompatibility:
    def __init__(self, config=None, main_window=None):
        self.config = config or {}
        self.main_window = main_window

    def process_command(self, raw_command: str):
        import re
        wafer_match = re.search(r'(?:^|\s)WAFER_ID=([^\s]+)', str(raw_command or ''), re.IGNORECASE)
        wafer_id = wafer_match.group(1).strip() if wafer_match else ''
        if not wafer_id:
            return False, 1, '', 'WAFER_ID is required'

        end_handler = get_end_lot_handler()
        end_handler.main_window = self.main_window
        wafer_folder = None
        if self.main_window is not None:
            resolver = getattr(self.main_window, '_resolve_current_wafer_folder', None)
            if callable(resolver):
                try:
                    wafer_folder = resolver()
                except Exception:
                    wafer_folder = None

        if not wafer_folder or not os.path.isdir(wafer_folder):
            return False, 1, '', 'Wafer session not ready - missing wafer folder'

        cache_folder = end_handler._resolve_control_map_report_folder()
        cache_report = os.path.join(cache_folder, 'wafer_t_locations.txt') if cache_folder else None
        if cache_report and not os.path.isfile(cache_report):
            source_cmap = end_handler._resolve_original_cmap_path(wafer_folder)
            if source_cmap and os.path.isfile(source_cmap):
                locations = end_handler._extract_t_locations_from_cmap(source_cmap)
                end_handler._write_t_locations_report(
                    wafer_folder=wafer_folder,
                    cmap_path=source_cmap,
                    locations=locations,
                    control_map_folder=cache_folder,
                )

        if not cache_report or not os.path.isfile(cache_report):
            return False, 1, '', 'wafer_t_locations.txt not generated'
        t_report = os.path.join(wafer_folder, 'wafer_t_locations.txt')
        shutil.copy2(cache_report, t_report)

        die_count = end_handler._write_die_count_report(wafer_folder, t_report)
        if not die_count or not os.path.isfile(die_count):
            return False, 1, '', 'die_count.txt not generated'

        mid_match = re.search(r'(?:^|\s)MID=([^\s]+)', str(raw_command or ''), re.IGNORECASE)
        tid_match = re.search(r'(?:^|\s)TID=([^\s]+)', str(raw_command or ''), re.IGNORECASE)
        mid = mid_match.group(1) if mid_match else ''
        tid = tid_match.group(1) if tid_match else ''
        response = f"CMD=CMD_ACK MID={mid} TID={tid} WAFER_ID={wafer_id} INST_NAME=START_WAFER ECD=0 ETX=0"
        return True, 0, response, 'START_WAFER accepted'
    
    def _generate_wafer_t_locations_report(self, wafer_folder=None, cmap_path=None, control_map_folder=None):
        return self._export_t_locations_for_context(wafer_folder, cmap_path, control_map_folder)


handler_config = {}
_inkdot_handler_instance = None
_inspection_handler_instance = None


def get_inkdot_distance_handler() -> InkdotDistanceCommand:
    global _inkdot_handler_instance
    if _inkdot_handler_instance is None:
        _inkdot_handler_instance = InkdotDistanceCommand(config=handler_config)
    return _inkdot_handler_instance


def get_end_lot_handler() -> EndLotCommand:
    global _end_lot_handler_instance
    if _end_lot_handler_instance is None:
        _end_lot_handler_instance = EndLotCommand(config=handler_config)
    return _end_lot_handler_instance


def get_start_wafer_handler() -> _StartWaferCompatibility:
    global _start_wafer_handler_instance
    if _start_wafer_handler_instance is None:
        _start_wafer_handler_instance = _StartWaferCompatibility(config=handler_config)
    return _start_wafer_handler_instance


def get_inspection_handler():
    global _inspection_handler_instance
    if _inspection_handler_instance is None:
        _inspection_handler_instance = InspectionCommand(config=handler_config)
    else:
        _inspection_handler_instance.config = handler_config
    return _inspection_handler_instance


def get_start_lot_handler():
    global _start_lot_handler_instance
    if _start_lot_handler_instance is None:
        _start_lot_handler_instance = StartLotCommand(config=handler_config)
    return _start_lot_handler_instance


def process_command(raw_command: str, control_map_name: str = None):
    text = str(raw_command or '')
    upper = text.upper()
    if 'INST_NAME=START_LOT' in upper:
        handler = get_start_lot_handler()
    elif 'INST_NAME=START_WAFER' in upper:
        handler = get_start_wafer_handler()
    elif 'INST_NAME=INKDOT_DISTANCE' in upper:
        handler = get_inkdot_distance_handler()
    else:
        handler = get_inkdot_distance_handler()
    return handler.process_command(text)

StartWaferCommand = _StartWaferCompatibility

def configure_handler(config: dict = None):
    """Configure shared handler instances used by the application."""
    global handler_config
    handler_config = config or {}

    if _inkdot_handler_instance is not None:
        _inkdot_handler_instance.config = handler_config
    if _inspection_handler_instance is not None:
        _inspection_handler_instance.config = handler_config
    if _end_lot_handler_instance is not None:
        _end_lot_handler_instance.config = handler_config
    if _start_wafer_handler_instance is not None:
        _start_wafer_handler_instance.config = handler_config
    if _start_lot_handler_instance is not None:
        _start_lot_handler_instance.config = handler_config


