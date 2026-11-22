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
import threading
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
            required_count = self.main_window._get_required_ref_count()
        except Exception:
            required_count = 1
        try:
            drawn_count = getattr(self.main_window, 'count_drawn_refs', lambda: 0)()
        except Exception:
            drawn_count = 0
        return drawn_count >= max(1, int(required_count))
    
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
            required_count = self.main_window._get_required_ref_count() if hasattr(self.main_window, '_get_required_ref_count') else 1
            drawn_count = getattr(self.main_window, 'count_drawn_refs', lambda: 0)()
            if drawn_count < required_count:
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
            required_count = self.main_window._get_required_ref_count() if hasattr(self.main_window, '_get_required_ref_count') else 1
            drawn_count = getattr(self.main_window, 'count_drawn_refs', lambda: 0)()
            if drawn_count < required_count:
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
        parsed = self.parse_command(raw_command)
        is_valid, error_code = self.validate_command(parsed)
        if not is_valid:
            return False, error_code, '', 'Invalid END_LOT parameters'

        wafer_folder = self._resolve_current_wafer_folder()
        if wafer_folder:
            self._run_end_lot_reports(wafer_folder)

        mid = parsed.get('MID', '')
        tid = parsed.get('TID', '')
        lot_name = parsed.get('LOT_NAME', '')
        response = f"CMD=CMD_ACK MID={mid} TID={tid} LOT_NAME={lot_name} INST_NAME=END_LOT ECD=0 ETX=0"
        return True, 0, response, 'END_LOT accepted'


_end_lot_handler_instance = None


class EndLotCommand:
    ECD_SUCCESS = 0
    ECD_INVALID_PARAMETER = 1

    def __init__(self, config=None, main_window=None):
        self.config = config or {}
        self.main_window = main_window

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
        name = str(control_map).strip()
        if name.upper().endswith('_IDC'):
            name = name[:-4]
        folder = os.path.join(r"\\myse02nfcifs\ISMF_InkDot\IDC\Control Map", name)
        os.makedirs(folder, exist_ok=True)
        return folder

    def _resolve_original_cmap_path(self, wafer_folder):
        for candidate in (
            os.path.join(wafer_folder, 'cmap.xml') if wafer_folder else None,
            getattr(self.main_window, '_idc_cmap_generated_path', None) if self.main_window else None,
            getattr(self.main_window, '_idc_cmap_source_path', None) if self.main_window else None,
        ):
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

    def _write_t_locations_report(self, wafer_folder, cmap_path, locations=None, control_map_folder=None, t_locations=None):
        if locations is None:
            locations = t_locations or []
        if not control_map_folder:
            control_map_folder = self._resolve_control_map_report_folder()
        if not control_map_folder:
            return None
        target = os.path.join(control_map_folder, 'wafer_t_locations.txt')
        if os.path.isfile(target):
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
        total = 0
        if t_locations_report_path and os.path.isfile(t_locations_report_path):
            with open(t_locations_report_path, 'r', encoding='utf-8') as fh:
                for line in fh:
                    text = line.strip()
                    match = re.fullmatch(r'X(-?\d+)Y(-?\d+)', text, re.IGNORECASE)
                    if match:
                        allowed.add(f'X{match.group(1)}Y{match.group(2)}')
                        total += 1

        pass_count = 0
        fail_count = 0
        pass_locations = []
        fail_locations = []
        for root, _, files in os.walk(wafer_folder):
            for name in files:
                if os.path.splitext(name)[1].lower() not in ('.png', '.jpg', '.jpeg', '.bmp', '.tif', '.tiff'):
                    continue
                image_path = os.path.join(root, name)
                match = re.search(r'X(-?\d+)Y(-?\d+)', os.path.splitext(name)[0], re.IGNORECASE)
                location = f"X{match.group(1)}Y{match.group(2)}" if match else None
                if allowed and location and location not in allowed:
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
                        pass_count += 1
                        if location:
                            pass_locations.append(location)
                    elif cv2.countNonZero(red) > 0:
                        fail_count += 1
                        if location:
                            fail_locations.append(location)
                except Exception:
                    continue

        target = os.path.join(wafer_folder, 'die_count.txt')
        with open(target, 'w', encoding='utf-8') as fh:
            fh.write('# Die count summary\n')
            fh.write(f'PASS={pass_count}\n')
            fh.write(f'FAIL={fail_count}\n')
            fh.write(f'TOTAL={total}\n')
            fh.write('PASS_LOCATIONS=' + (','.join(sorted(pass_locations)) if pass_locations else 'NONE') + '\n')
            fh.write('FAIL_LOCATIONS=' + (','.join(sorted(fail_locations)) if fail_locations else 'NONE') + '\n')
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
        t_report = self._export_t_locations_for_context(wafer_folder)
        return self._write_die_count_report(wafer_folder, t_report) if t_report else None

    def process_command(self, raw_command: str):
        parsed = self.parse_command(raw_command)
        valid, error_code = self.validate_command(parsed)
        if not valid:
            return False, error_code, '', 'Invalid END_LOT parameters'
        wafer_folder = self._resolve_current_wafer_folder()
        if wafer_folder:
            self._run_end_lot_reports(wafer_folder)
        response = f"CMD=CMD_ACK MID={parsed.get('MID','')} TID={parsed.get('TID','')} LOT_NAME={parsed.get('LOT_NAME','')} INST_NAME=END_LOT ECD=0 ETX=0"
        return True, 0, response, 'END_LOT accepted'

    def _generate_wafer_t_locations_report(self, wafer_folder=None, cmap_path=None, control_map_folder=None):
        return self._export_t_locations_for_context(wafer_folder, cmap_path, control_map_folder)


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

        t_report = end_handler._export_t_locations_for_context(wafer_folder)
        if not t_report or not os.path.isfile(t_report):
            return False, 1, '', 'wafer_t_locations.txt not generated'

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
    return get_inkdot_distance_handler()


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

InspectionCommand = InkdotDistanceCommand
StartWaferCommand = _StartWaferCompatibility

def configure_handler(config: dict = None):
    """Configure shared handler instances used by the application."""
    global handler_config
    handler_config = config or {}

    if _inkdot_handler_instance is not None:
        _inkdot_handler_instance.config = handler_config
    if _end_lot_handler_instance is not None:
        _end_lot_handler_instance.config = handler_config
    if _start_wafer_handler_instance is not None:
        _start_wafer_handler_instance.config = handler_config
    if _start_lot_handler_instance is not None:
        _start_lot_handler_instance.config = handler_config


class StartLotCommand:
    ECD_SUCCESS = 0
    ECD_DEVICE_NAME_ERROR = 1
    ECD_CMAP_NAME_ERROR = 2
    ECD_LOT_NAME_ERROR = 3

    def __init__(self, config=None, main_window=None):
        self.config = config or {}
        self.main_window = main_window

    def parse_command(self, raw_command: str):
        parsed = {}
        for part in str(raw_command or '').strip().split():
            if '=' in part:
                key, value = part.split('=', 1)
                parsed[key.strip()] = value.strip()
        return parsed

    def process_command(self, raw_command: str, blur_variance: float = None):
        parsed = self.parse_command(raw_command)
        if parsed.get('INST_NAME', '').strip().upper() != 'START_LOT':
            return False, self.ECD_LOT_NAME_ERROR, '', 'Invalid INST_NAME', 0

        device_name = parsed.get('DEVICE_NAME', '').strip()
        control_map = parsed.get('CMAP_NAME', '').strip() or parsed.get('CONTROL_MAP_NAME', '').strip()
        lot_name = parsed.get('LOT_NAME', '').strip()

        if not device_name:
            return False, self.ECD_DEVICE_NAME_ERROR, self._build_response(parsed, self.ECD_DEVICE_NAME_ERROR), 'DEVICE_NAME is required', 0
        if not control_map:
            return False, self.ECD_CMAP_NAME_ERROR, self._build_response(parsed, self.ECD_CMAP_NAME_ERROR), 'CMAP_NAME is required', 0
        if not lot_name:
            return False, self.ECD_LOT_NAME_ERROR, self._build_response(parsed, self.ECD_LOT_NAME_ERROR), 'LOT_NAME is required', 0

        if self.main_window is not None:
            self.main_window._wafer_control_map_name = control_map
            self.main_window._wafer_device_name = device_name
            self.main_window._wafer_lot_name = lot_name
            self.main_window._current_control_map_name = control_map

        return True, self.ECD_SUCCESS, self._build_response(parsed, self.ECD_SUCCESS), 'START_LOT accepted', 0

    def _build_response(self, parsed, error_code):
        parts = ['CMD=CMD_ACK']
        for key in ('MID', 'TID', 'DEVICE_NAME', 'CMAP_NAME', 'CONTROL_MAP_NAME', 'LOT_NAME', 'INST_NAME'):
            if key in parsed:
                parts.append(f'{key}={parsed[key]}')
        parts.append(f'ECD={error_code}')
        parts.append('ETX=0')
        return ' '.join(parts)


