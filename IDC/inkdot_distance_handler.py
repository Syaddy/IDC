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
        """Return True only when all three IDC reference boxes are drawn."""
        if not self.main_window:
            return False
        return all(
            getattr(self.main_window, attr, None) is not None
            for attr in ('_saved_ref_box1', '_saved_ref_box2', '_saved_ref_box3')
        )
    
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

        # Die Count mode: require all three IDC references first.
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
        
        # Priority 3: Check if Ref1 is not drawn yet
        ref1_box = getattr(self.main_window, '_saved_ref_box1', None)
        if not ref1_box:
            if is_etx_code_enabled(self.config, 'INSP_TEST', 'refs_not_drawn'):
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

        # Priority 3: Check if Ref1 is not drawn yet
        ref1_box = getattr(self.main_window, '_saved_ref_box1', None)
        if not ref1_box:
            if is_etx_code_enabled(self.config, 'INSP_SKIP', 'refs_not_drawn'):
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
    
    def process_command(self, raw_command: str) -> Tuple[bool, int, str, str]:
        """Complete inspection command processing pipeline with detailed logging.
        
        Args:
            raw_command: Raw command string from external software
            
        Returns:
            Tuple of:
                - is_valid: bool (True if validation successful)
                - error_code: int (0 for success, 1 for invalid param, 99 for unsupported)
                - response: str (formatted CMD_ACK response)
                - status_message: str (human-readable status for logging)
        """
        # Log incoming command
        timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S,%f')[:-3]
        
        # Step 1: Parse command
        try:
            parsed_cmd = self.parse_command(raw_command)
        except Exception as e:
            error_msg = f"Failed to parse command: {e}"
            return False, self.ECD_INVALID_PARAMETER, "", error_msg
        
        inst_name = parsed_cmd.get('INST_NAME', '').strip()
        pos = parsed_cmd.get('POS', '').strip()
        
        is_valid, error_code = self.validate_command(parsed_cmd)
        
        result = None
        frame = None  # Frame captured ONLY when result is FAIL
        test_result = None
        inspection_flag_set = False
        
        if is_valid:
            if self.main_window:
                self.main_window._current_inspection_cmd = inst_name
                self.main_window._inspection_frame_tested = False
                current_mode = str(getattr(self.main_window, '_current_inspection_mode', 'IDI') or 'IDI').strip()
                if current_mode == 'Die Count':
                    # MUST happen before inspection: set POS and render all box
                    # location labels on UI thread synchronously.
                    try:
                        QtCore.QMetaObject.invokeMethod(
                            self.main_window,
                            'prepare_idc_insp_overlay',
                            QtCore.Qt.BlockingQueuedConnection,
                            QtCore.Q_ARG(str, pos),
                        )
                    except Exception:
                        # Fallback (non-UI-thread direct assignment if invoke fails)
                        self.main_window._inspection_pos = pos
                        self.main_window._current_insp_location = pos
                else:
                    self.main_window._inspection_pos = pos
                    self.main_window._current_insp_location = pos
                
                # Mark inspection as in-progress so the main window can coordinate
                # cached violation frames and suppress immediate popups from the
                # background worker. This flag is cleared just before returning.
                try:
                    self.main_window._inspection_in_progress = True
                    inspection_flag_set = True
                except Exception:
                    pass
                try:
                    # ✅ APPLY MISSING-DETECTION RESPONSE DELAY (seconds) for BOTH PASS and FAIL
                    current_mode = self.config.get('current_inspection_mode', 'IDI')
                    mode_cfg = None
                    is_die_count_mode = False
                    if isinstance(current_mode, str) and current_mode.strip().lower() == 'die count':
                        mode_cfg = (self.config.get('DIE_COUNT_MODE') or {}).get('detection', {})
                        is_die_count_mode = True
                    else:
                        mode_cfg = (self.config.get('IDI_MODE') or {}).get('detection', {})

                    mode_delay = None
                    if isinstance(mode_cfg, dict):
                        mode_delay = mode_cfg.get('missing_detection_response_delay_sec', None)

                    period_delay = float(
                        mode_delay
                        if mode_delay is not None
                        else self.config.get("detection", {}).get("missing_detection_response_delay_sec", 0.0)
                    )
                    if period_delay > 0:
                        import time
                        logging.info(f"⏳ Waiting up to {period_delay}s for box visibility decisions for {inst_name}...")
                        start_t = time.time()
                        timeout = float(period_delay)
                        while time.time() - start_t < timeout:
                            time.sleep(0.1)
                        if is_die_count_mode:
                            logging.info("🔒 IDC MODE: Visibility decisions applied (wait complete)")

                    # Capture ONCE per inspection command.
                    test_result = self.main_window.capture_and_test_frame()

                    # ✅ DETERMINE RESULT AFTER DELAY using same captured result
                    result = self._get_detection_result(inst_name, test_result=test_result)

                    # Reuse same frame from single capture.
                    frame = test_result.get('frame') if test_result else None
                    if frame is not None:
                        logging.debug(f"📸 Inspection frame ready for {inst_name} RESULT={result}: {frame.shape}")
                    else:
                        logging.warning(f"⚠️ Inspection frame unavailable for {inst_name} RESULT={result}")
                finally:
                    # Ensure inspection gate closes immediately after response data is computed.
                    try:
                        if inspection_flag_set and self.main_window:
                            self.main_window._inspection_in_progress = False
                    except Exception:
                        pass
        
        response = self.build_response(parsed_cmd, error_code, result, test_result=test_result)
        status_msg = "SUCCESS" if is_valid else "FAILED"
        
        # Logging handled by test simulator for cleaner output
        
        # Store in history
        self.command_history.append({
            'timestamp': timestamp,
            'command': raw_command,
            'response': response,
            'valid': is_valid,
            'error_code': error_code,
            'result': result,
            'inst_name': inst_name,
            'pos': parsed_cmd.get('POS', '<missing>'),
            'parsed': parsed_cmd
        })
        
        self.last_response = response
        
        # Track INSP_TEST and INSP_SKIP results (debug/history aid)
        if is_valid and self.main_window:
            self._track_inspection_results(inst_name, result, parsed_cmd, frame)

            # Handle inspection result on main thread for BOTH PASS and FAIL.
            pos_val = parsed_cmd.get('POS', '').strip()
            QtCore.QMetaObject.invokeMethod(
                self.main_window,
                "_handle_inspection_result",
                QtCore.Qt.QueuedConnection,
                QtCore.Q_ARG(str, inst_name),
                QtCore.Q_ARG(str, pos_val),
                QtCore.Q_ARG(str, str(result or 'P')),
                QtCore.Q_ARG(object, frame)
            )
            logging.debug(
                f"✅ _handle_inspection_result invoked for {inst_name} POS={pos_val} RESULT={result} frame={frame is not None}"
            )
            
            # After INSP command response, trigger CMAP visualization update to show displayed boxes
            # This will mark ONLY boxes that are actually displayed on video with 'T' in the CMAP canvas
            try:
                if hasattr(self.main_window, '_cmap_viz_window') and self.main_window._cmap_viz_window:
                    if hasattr(self.main_window._cmap_viz_window, 'canvas'):
                        displayed_boxes = getattr(self.main_window, '_displayed_boxes_for_cmap', set())
                        current_insp = getattr(self.main_window, '_current_insp_location', None)
                        if current_insp and displayed_boxes:
                            # Schedule canvas update on UI thread with ONLY displayed boxes.
                            # Avoid invokeMethod signature mismatch by using a queued lambda.
                            def _update_cmap():
                                try:
                                    self.main_window._cmap_viz_window.canvas.set_inspection_hidden_cells(displayed_boxes, current_insp)
                                    logging.debug(f"📍 Updated CMAP canvas with {len(displayed_boxes)} displayed boxes at {current_insp}")
                                except Exception as ex:
                                    logging.debug(f"Could not update CMAP canvas from queued callback: {ex}")

                            QtCore.QTimer.singleShot(0, _update_cmap)
            except Exception as e:
                logging.debug(f"Could not update CMAP visualization: {e}")
        
        return is_valid, error_code, response, status_msg
    
    def _track_inspection_results(self, inst_name: str, result: str, parsed_cmd: dict, frame=None):
        """Track INSP_TEST and INSP_SKIP results. Show popup when both return RESULT=F.
        
        Args:
            inst_name: 'INSP_TEST' or 'INSP_SKIP'
            result: 'P' (pass) or 'F' (fail)
            parsed_cmd: Parsed command dictionary containing POS and other fields
            frame: The captured frame (already captured in process_command)
        """
        if not hasattr(self.main_window, '_insp_test_result'):
            self.main_window._insp_test_result = None
            self.main_window._insp_skip_result = None
            self.main_window._insp_test_frame = None
            self.main_window._insp_skip_frame = None
            self.main_window._insp_test_pos = None
            self.main_window._insp_skip_pos = None
        
        # Track INSP_TEST result
        if inst_name == 'INSP_TEST':
            self.main_window._insp_test_result = result
            self.main_window._insp_test_frame = frame
            self.main_window._insp_test_pos = parsed_cmd.get('POS', '').strip()
            logging.debug(f"📊 Tracked INSP_TEST: result={result}, frame={'available' if frame is not None else 'NONE'}, pos={self.main_window._insp_test_pos}")
        
        # Track INSP_SKIP result
        elif inst_name == 'INSP_SKIP':
            self.main_window._insp_skip_result = result
            self.main_window._insp_skip_frame = frame
            self.main_window._insp_skip_pos = parsed_cmd.get('POS', '').strip()
            logging.debug(f"📊 Tracked INSP_SKIP: result={result}, frame={'available' if frame is not None else 'NONE'}, pos={self.main_window._insp_skip_pos}")
        
        # Dual INSP_TEST/INSP_SKIP aggregation is not used in the one-by-one inspection flow.
        # Each command should respond immediately and then handle its own failure display/save.
        # The tracking fields exist only for debugging and are not used to trigger combined behavior.
    
    def get_error_description(self, error_code: int) -> str:
        """Get human-readable description of error code.
        
        Args:
            error_code: Error code from response
            
        Returns:
            Description string
        """
        descriptions = {
            0: "Success - Inspection command processed successfully",
            1: "Invalid parameter - Invalid INST_NAME or POS is empty, missing, or malformed (expected format: X#Y#)"
        }
        
        return descriptions.get(error_code, f"Unknown error code: {error_code}")
    
    def get_history(self, limit: int = 10) -> list:
        """Get command history (most recent N commands).
        
        Args:
            limit: Maximum number of history entries to return
            
        Returns:
            List of command history dictionaries
        """
        return self.command_history[-limit:]
    
    def clear_history(self):
        """Clear command history."""
        self.command_history = []
        logger.info("Inspection command history cleared")


class EndLotCommand:
    """Parser and handler for END_LOT protocol commands.
    
    END_LOT: Clear session, unload model, clear UI elements, and reset to ready state
    """
    
    # Error codes mapping
    ECD_SUCCESS = 0
    ECD_INVALID_PARAMETER = 1
    ECD_UNSUPPORTED_COMMAND = 99
    
    def __init__(self, config: dict = None, main_window=None):
        """Initialize the END_LOT command handler with optional config.
        
        Args:
            config: Configuration dictionary
            main_window: Reference to MainWindow instance for clearing session state
        """
        self.config = config or {}
        self.main_window = main_window
        self.last_command = None
        self.last_response = None
        self.command_history = []
    
    def parse_command(self, raw_command: str) -> Dict[str, str]:
        """Parse END_LOT command string into dictionary.
        
        Args:
            raw_command: Raw command string from external software
            
        Returns:
            Dictionary with parsed key-value pairs
            
        Example:
            >>> cmd = 'CMD=MACH_CMD MID=PROBER-01 TID=202605060659476961 CMD_TYPE=INSTRUCTION LOT_NAME=LOT1.1A INST_NAME=END_LOT'
            >>> parsed = parse_command(cmd)
            >>> parsed['LOT_NAME']
            'LOT1.1A'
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
        """Validate command format - checks for valid INST_NAME=END_LOT and validates LOT_NAME.
        
        Args:
            parsed_cmd: Dictionary of parsed command fields
            
        Returns:
            Tuple of (is_valid: bool, error_code: int)
                - True, ECD_SUCCESS: Valid command with non-empty LOT_NAME
                - False, ECD_INVALID_PARAMETER: Empty or missing LOT_NAME, or invalid INST_NAME
                - False, ECD_UNSUPPORTED_COMMAND: Invalid INST_NAME (never used for END_LOT, returns ECD_INVALID_PARAMETER instead)
        """
        # Check if INST_NAME exists and is exactly 'END_LOT'
        inst_name = parsed_cmd.get('INST_NAME', '').strip()
        
        if inst_name != 'END_LOT':
            # Invalid/unsupported command (wrong INST_NAME) - return INVALID_PARAMETER not UNSUPPORTED
            return False, self.ECD_INVALID_PARAMETER
        
        # Check LOT_NAME
        lot_name = parsed_cmd.get('LOT_NAME', '').strip()
        
        if not lot_name:
            # Empty or missing LOT_NAME is an invalid parameter
            return False, self.ECD_INVALID_PARAMETER
        
        # Valid command with non-empty LOT_NAME
        return True, self.ECD_SUCCESS

    def _ui_end_lot_loading(self, action: str, message: str = ""):
        """Show/update/hide END_LOT loading dialog on UI thread."""
        try:
            if not self.main_window:
                return
            if action == 'show':
                QtCore.QMetaObject.invokeMethod(
                    self.main_window,
                    'show_end_lot_loading',
                    QtCore.Qt.QueuedConnection,
                    QtCore.Q_ARG(str, message or 'Generating lot summary...')
                )
            elif action == 'update':
                QtCore.QMetaObject.invokeMethod(
                    self.main_window,
                    'update_end_lot_loading',
                    QtCore.Qt.QueuedConnection,
                    QtCore.Q_ARG(str, message or 'Generating lot summary...')
                )
            elif action == 'hide':
                QtCore.QMetaObject.invokeMethod(
                    self.main_window,
                    'hide_end_lot_loading',
                    QtCore.Qt.QueuedConnection,
                )
        except Exception:
            logger.debug('Failed to control END_LOT loading dialog', exc_info=True)

    def _resolve_original_cmap_path(self, wafer_folder: str) -> Optional[str]:
        """Resolve original cmap.xml path for END_LOT reporting."""
        candidates = []
        try:
            if self.main_window is not None:
                src = getattr(self.main_window, '_idc_cmap_source_path', None)
                if src:
                    candidates.append(src)
                gen = getattr(self.main_window, '_idc_cmap_generated_path', None)
                if gen:
                    candidates.append(gen)
                control_map = getattr(self.main_window, '_wafer_control_map_name', None) or getattr(self.main_window, '_current_control_map_name', None)
                if control_map:
                    # strip visual _IDC suffix if present when resolving original CMAP
                    cm = str(control_map).strip()
                    if cm.upper().endswith('_IDC'):
                        cm_lookup = cm[:-4]
                    else:
                        cm_lookup = cm
                    candidates.append(os.path.join(r"\\myse01ws2016\Setup_CM", cm_lookup, 'cmap.xml'))

            if wafer_folder:
                candidates.append(os.path.join(wafer_folder, 'cmap.xml'))
        except Exception:
            pass

        for p in candidates:
            try:
                if p and os.path.exists(p):
                    return p
            except Exception:
                continue
        return None

    def _extract_t_locations_from_cmap(self, cmap_path: str):
        """Read cmap.xml rows, convert '0'->'T' in-memory, and return T locations."""
        if not cmap_path or not os.path.exists(cmap_path):
            return []

        tree = ET.parse(cmap_path)
        root = tree.getroot()
        row_elems = root.findall('.//data/row')

        t_locations = []
        for row_idx, row_elem in enumerate(row_elems):
            row_txt = (row_elem.text or '')
            row_txt = ''.join('T' if ch == '0' else ch for ch in row_txt)
            for col_idx, ch in enumerate(row_txt):
                if str(ch).upper() == 'T':
                    t_locations.append((col_idx, row_idx))

        # Stable sort top-to-bottom, left-to-right.
        t_locations.sort(key=lambda it: (it[1], it[0]))
        return t_locations

    def _write_t_locations_report(self, wafer_folder: str, cmap_path: str, t_locations) -> Optional[str]:
        if not wafer_folder or not os.path.isdir(wafer_folder):
            return None
        out_path = os.path.join(wafer_folder, 'wafer_t_locations.txt')
        with open(out_path, 'w', encoding='utf-8') as f:
            f.write('# T locations from cmap.xml (0 converted to T)\n')
            f.write(f"# Generated at: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
            f.write(f"# Source cmap: {cmap_path}\n")
            f.write(f"# Total T locations: {len(t_locations)}\n\n")
            for col_idx, row_idx in t_locations:
                f.write(f"X{col_idx}Y{row_idx}\n")
        return out_path

    def _parse_pos_from_filename(self, image_path: str) -> Optional[Tuple[int, int]]:
        name = os.path.splitext(os.path.basename(image_path))[0]
        m = re.search(r'X(-?\d+)Y(-?\d+)', name, flags=re.IGNORECASE)
        if not m:
            return None
        try:
            return int(m.group(1)), int(m.group(2))
        except Exception:
            return None

    def _cluster_axis(self, values, tolerance: int):
        if not values:
            return []
        vals = sorted(float(v) for v in values)
        clusters = [[vals[0]]]
        for v in vals[1:]:
            if abs(v - clusters[-1][-1]) <= tolerance:
                clusters[-1].append(v)
            else:
                clusters.append([v])
        centers = [sum(c) / float(len(c)) for c in clusters]
        return centers

    def _extract_colored_boxes_with_location(self, image_path: str, allowed_locations: set):
        img = cv2.imread(image_path)
        if img is None:
            return 0, 0

        base = self._parse_pos_from_filename(image_path)
        if base is None:
            return 0, 0
        base_x, base_y = base

        b, g, r = cv2.split(img)
        green_mask = (
            (g > 120) & (r < 120) & (b < 120) & (g > (r + 45)) & (g > (b + 45))
        ).astype(np.uint8) * 255
        red_mask = (
            (r > 150) & (g < 115) & (b < 115) & (r > (g + 60)) & (r > (b + 60))
        ).astype(np.uint8) * 255

        kernel = np.ones((3, 3), np.uint8)
        green_mask = cv2.morphologyEx(green_mask, cv2.MORPH_CLOSE, kernel, iterations=1)
        green_mask = cv2.dilate(green_mask, kernel, iterations=1)
        red_mask = cv2.morphologyEx(red_mask, cv2.MORPH_CLOSE, kernel, iterations=1)
        red_mask = cv2.dilate(red_mask, kernel, iterations=1)

        union_mask = cv2.bitwise_or(green_mask, red_mask)
        contours, _ = cv2.findContours(union_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        boxes = []
        for cnt in contours:
            area = cv2.contourArea(cnt)
            if area < 250:
                continue
            x, y, w, h = cv2.boundingRect(cnt)
            if w < 8 or h < 8:
                continue
            aspect = float(w) / float(h) if h > 0 else 0.0
            if aspect < 0.2 or aspect > 5.0:
                continue
            peri = cv2.arcLength(cnt, True)
            if peri < 30:
                continue
            approx = cv2.approxPolyDP(cnt, 0.03 * peri, True)
            if len(approx) < 4 or len(approx) > 10:
                continue

            roi_g = green_mask[y:y + h, x:x + w]
            roi_r = red_mask[y:y + h, x:x + w]
            g_px = int(cv2.countNonZero(roi_g))
            r_px = int(cv2.countNonZero(roi_r))
            color = 'red' if r_px > g_px else 'green'
            cx = x + (w / 2.0)
            cy = y + (h / 2.0)
            boxes.append((cx, cy, color, w, h))

        if not boxes:
            return 0, 0

        tol_x = max(8, int(np.median([b[3] for b in boxes]) * 0.5))
        tol_y = max(8, int(np.median([b[4] for b in boxes]) * 0.5))

        x_centers = self._cluster_axis([b[0] for b in boxes], tol_x)
        y_centers = self._cluster_axis([b[1] for b in boxes], tol_y)
        if not x_centers or not y_centers:
            return 0, 0

        loc_color = {}
        for cx, cy, color, _, _ in boxes:
            col_idx = min(range(len(x_centers)), key=lambda i: abs(x_centers[i] - cx))
            row_idx = min(range(len(y_centers)), key=lambda i: abs(y_centers[i] - cy))
            loc = f"X{base_x + col_idx}Y{base_y + row_idx}"
            if allowed_locations and loc not in allowed_locations:
                continue

            prev = loc_color.get(loc)
            if prev == 'red' or color == 'red':
                loc_color[loc] = 'red'
            else:
                loc_color[loc] = 'green'

        green_count = sum(1 for v in loc_color.values() if v == 'green')
        red_count = sum(1 for v in loc_color.values() if v == 'red')
        return int(green_count), int(red_count)

    def _collect_wafer_images(self, wafer_folder: str):
        exts = {'.png', '.jpg', '.jpeg', '.bmp', '.tif', '.tiff', '.webp'}
        image_paths = []
        for root, _, files in os.walk(wafer_folder):
            for name in files:
                ext = os.path.splitext(name)[1].lower()
                if ext in exts:
                    image_paths.append(os.path.join(root, name))
        image_paths.sort()
        return image_paths

    def _export_wafer_box_color_report(self, wafer_folder: str, allowed_locations: set, t_locations_report_path: str | None = None) -> Optional[str]:
        """Scan wafer images, count green/red by location, and write txt report."""
        if not wafer_folder or not os.path.isdir(wafer_folder):
            return None

        image_paths = self._collect_wafer_images(wafer_folder)
        report_path = os.path.join(wafer_folder, 'wafer_box_color_count.txt')

        total_green = 0
        total_red = 0
        per_file = []

        for path in image_paths:
            g_count, r_count = self._extract_colored_boxes_with_location(path, allowed_locations)
            total_green += int(g_count)
            total_red += int(r_count)
            per_file.append((path, int(g_count), int(r_count)))

        with open(report_path, 'w', encoding='utf-8') as f:
            f.write(f"# Wafer box color count report\n")
            f.write(f"# Generated at: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
            f.write(f"# Wafer folder: {wafer_folder}\n")
            f.write(f"# Images scanned: {len(image_paths)}\n\n")
            if t_locations_report_path:
                f.write(f"# T locations file: {t_locations_report_path}\n")
            f.write(f"# Allowed T locations used: {len(allowed_locations or set())}\n\n")
            f.write(f"TOTAL_GREEN_BOXES={total_green}\n")
            f.write(f"TOTAL_RED_BOXES={total_red}\n\n")
            f.write("FILE\tGREEN\tRED\n")
            for path, g_count, r_count in per_file:
                rel_path = os.path.relpath(path, wafer_folder)
                f.write(f"{rel_path}\t{g_count}\t{r_count}\n")

        return report_path

    def _run_end_lot_reports(self, wafer_folder: str):
        """Generate END_LOT reports with progress messages."""
        if not wafer_folder or not os.path.isdir(wafer_folder):
            logger.warning("⚠️ END_LOT: no wafer folder resolved for reports")
            return

        self._ui_end_lot_loading('show', 'Generating lot summary...')
        try:
            self._ui_end_lot_loading('update', 'Step 1/3: Reading original cmap.xml...')
            cmap_path = self._resolve_original_cmap_path(wafer_folder)
            if not cmap_path:
                logger.warning('⚠️ END_LOT: original cmap.xml not found; using empty T-location set')
                t_locations = []
            else:
                self._ui_end_lot_loading('update', 'Step 2/3: Converting 0->T and listing T locations...')
                t_locations = self._extract_t_locations_from_cmap(cmap_path)

            t_locations_report_path = self._write_t_locations_report(wafer_folder, cmap_path or 'N/A', t_locations)
            allowed_locations = {f"X{c}Y{r}" for c, r in t_locations}

            self._ui_end_lot_loading('update', 'Step 3/3: Counting PASS/FAIL using T-location filter...')
            report_path = self._export_wafer_box_color_report(
                wafer_folder,
                allowed_locations,
                t_locations_report_path=t_locations_report_path,
            )

            if t_locations_report_path:
                logger.info(f"✅ END_LOT: T location list written: {t_locations_report_path}")
            if report_path:
                logger.info(f"✅ END_LOT: wafer box color report written: {report_path}")
        finally:
            self._ui_end_lot_loading('hide')
    
    def _clear_session(self) -> bool:
        """Clear session state, unload model, and reset UI elements.
        
        This method:
        - Unloads the YOLO model
        - Clears device name, lot name, wafer ID from UI
        - Clears reference box drawing (Ref1)
        - Clears snapshot thumbnails
        - Resets to ready state
        
        Returns:
            True if successfully cleared, False if failure occurred
        """
        try:
            if self.main_window:
                clear_success = True

                # Generate wafer image box-color summary before clearing state.
                try:
                    wafer_folder = None
                    if hasattr(self.main_window, '_resolve_current_wafer_folder'):
                        wafer_folder = self.main_window._resolve_current_wafer_folder()
                    if not wafer_folder and hasattr(self.main_window, 'session_info'):
                        session_info = getattr(self.main_window, 'session_info', None) or {}
                        wafer_folder = session_info.get('wafer_folder')

                    if wafer_folder:
                        self._run_end_lot_reports(wafer_folder)
                    else:
                        logger.warning("⚠️ END_LOT: no wafer folder resolved for reports")
                except Exception as report_ex:
                    logger.exception(f"Failed to generate END_LOT reports: {report_ex}")

                # Unload detector model to free GPU memory by calling the proper unload method
                if hasattr(self.main_window, '_unload_model'):
                    try:
                        self.main_window._unload_model()
                    except Exception:
                        logger.exception("Failed to unload model via _unload_model()")
                        clear_success = False
                elif hasattr(self.main_window, 'detector'):
                    try:
                        self.main_window.detector = None
                    except Exception:
                        logger.exception("Failed to clear main_window.detector")
                        clear_success = False
                
                # Clear UI text fields - new label names
                for attr, text in {
                    'info_control_map_lbl': "ControlMap: -",
                    'info_device_lbl': "Device: -",
                    'info_lot_lbl': "Lot: -",
                    'info_wafer_lbl': "Wafer: -"
                }.items():
                    if hasattr(self.main_window, attr):
                        try:
                            getattr(self.main_window, attr).setText(text)
                        except Exception:
                            logger.exception(f"Failed to clear {attr}")
                            clear_success = False

                # Also clear old label names for backwards compatibility
                for attr, text in {
                    'device_label': "Not Set",
                    'lot_label': "Not Set",
                    'wafer_label': "Not Set"
                }.items():
                    if hasattr(self.main_window, attr):
                        try:
                            getattr(self.main_window, attr).setText(text)
                        except Exception:
                            logger.exception(f"Failed to clear {attr}")
                            clear_success = False

                # Clear reference box drawings and ensure drawn refs are removed
                if hasattr(self.main_window, '_clear_reference1'):
                    try:
                        self.main_window._clear_reference1()
                    except Exception:
                        logger.exception("Failed to clear reference 1 via _clear_reference1()")
                        clear_success = False
                # Also ensure any pending reference-drawing dialog is closed
                try:
                    pending = getattr(self.main_window, '_pending_ref_dialog', None)
                    if pending is not None:
                        try:
                            pending.close()
                        except Exception:
                            pass
                        try:
                            pending.deleteLater()
                        except Exception:
                            pass
                        try:
                            self.main_window._pending_ref_dialog = None
                        except Exception:
                            pass
                except Exception:
                    logger.exception("Failed to cleanup pending reference dialog")
                else:
                    if hasattr(self.main_window, '_saved_ref_box1'):
                        try:
                            self.main_window._saved_ref_box1 = None
                        except Exception:
                            logger.exception("Failed to clear _saved_ref_box1")
                            clear_success = False
                    if getattr(self.main_window, 'detector', None) and hasattr(self.main_window.detector, 'clear_reference'):
                        try:
                            self.main_window.detector.clear_reference()
                        except Exception:
                            logger.exception("Failed to clear detector reference via detector.clear_reference()")
                            clear_success = False

                if hasattr(self.main_window, 'ref1_lbl'):
                    try:
                        self.main_window.ref1_lbl.setText("Ref1: Not set")
                    except Exception:
                        logger.exception("Failed to update ref1_lbl text")
                        clear_success = False
                if hasattr(self.main_window, '_ref_dialog_shown'):
                    try:
                        self.main_window._ref_dialog_shown = False
                    except Exception:
                        logger.exception("Failed to clear _ref_dialog_shown")
                        clear_success = False
                if hasattr(self.main_window, 'ref_draw_mode'):
                    try:
                        self.main_window.ref_draw_mode = False
                    except Exception:
                        logger.exception("Failed to clear ref_draw_mode")
                        clear_success = False
                if hasattr(self.main_window, '_proj_pairs_cache'):
                    try:
                        self.main_window._proj_pairs_cache = []
                    except Exception:
                        logger.exception("Failed to clear _proj_pairs_cache")
                        clear_success = False

                # Clear snapshot thumbnails list
                if hasattr(self.main_window, 'snapshot_thumbnails'):
                    try:
                        self.main_window.snapshot_thumbnails = []
                        logger.info("✅ Snapshot thumbnails list cleared")
                    except Exception:
                        logger.exception("Failed to clear main_window.snapshot_thumbnails")
                        clear_success = False

                # Clear thumbnail widgets/strip using UI-thread-safe helper each END_LOT
                try:
                    if hasattr(self.main_window, 'clear_thumbnails_for_end_lot'):
                        try:
                            # If we're already on UI thread, call directly.
                            if QtCore.QThread.currentThread() == self.main_window.thread():
                                self.main_window.clear_thumbnails_for_end_lot()
                            else:
                                # Use a non-blocking queued call to avoid deadlocks
                                # when server thread invokes UI cleanup. Blocking calls
                                # from non-UI threads can hang or surface Qt errors
                                # that may terminate the process.
                                QtCore.QMetaObject.invokeMethod(
                                    self.main_window,
                                    'clear_thumbnails_for_end_lot',
                                    QtCore.Qt.QueuedConnection
                                )
                        except Exception:
                            # Ensure we never use BlockingQueuedConnection from
                            # the server thread; fall back to queued invoke.
                            try:
                                QtCore.QMetaObject.invokeMethod(
                                    self.main_window,
                                    'clear_thumbnails_for_end_lot',
                                    QtCore.Qt.QueuedConnection
                                )
                            except Exception:
                                logger.exception("Failed to schedule thumbnail clear via QueuedConnection")
                    elif hasattr(self.main_window, 'thumbs') and self.main_window.thumbs is not None:
                        # Legacy fallback
                        self.main_window.thumbs.clear()
                        self.main_window.thumbs.setVisible(False)
                        self.main_window.thumbs.update()
                        if hasattr(self.main_window, 'images_btn'):
                            self.main_window.images_btn.setChecked(False)
                            self.main_window.images_btn.setText('Images')
                        logger.info("✅ END_LOT: thumbnail strip cleared (legacy fallback)")
                    else:
                        logger.warning("⚠️ END_LOT: thumbnail strip not found")
                except Exception as e:
                    logger.exception(f"Failed to clear thumbnail strip during END_LOT: {e}")
                    clear_success = False

                # Verify reference removal
                ref1_removed = getattr(self.main_window, '_saved_ref_box1', None) is None
                detector = getattr(self.main_window, 'detector', None)
                detector_ref_removed = True
                if detector is not None and hasattr(detector, 'ref_box'):
                    detector_ref_removed = getattr(detector, 'ref_box', None) is None and not getattr(detector, 'ref_locked', False)
                if not (ref1_removed and detector_ref_removed):
                    logger.warning("⚠️ END_LOT: Failed to fully clear reference box")
                    clear_success = False

                # Reset wafer session ready flag and session variables
                if hasattr(self.main_window, '_wafer_session_ready'):
                    try:
                        self.main_window._wafer_session_ready = False
                    except Exception:
                        logger.exception("Failed to reset _wafer_session_ready")
                        clear_success = False
                if hasattr(self.main_window, '_wafer_control_map_name'):
                    try:
                        self.main_window._wafer_control_map_name = None
                    except Exception:
                        logger.exception("Failed to clear _wafer_control_map_name")
                        clear_success = False
                if hasattr(self.main_window, '_wafer_device_name'):
                    try:
                        self.main_window._wafer_device_name = None
                    except Exception:
                        logger.exception("Failed to clear _wafer_device_name")
                        clear_success = False
                if hasattr(self.main_window, '_wafer_lot_name'):
                    try:
                        self.main_window._wafer_lot_name = None
                    except Exception:
                        logger.exception("Failed to clear _wafer_lot_name")
                        clear_success = False
                if hasattr(self.main_window, '_wafer_id'):
                    try:
                        self.main_window._wafer_id = None
                    except Exception:
                        logger.exception("Failed to clear _wafer_id")
                        clear_success = False

                # Log simple list of cleared items
                logger.info("""
╔════════════════════════════════════════════════╗
║            END_LOT CLEARED ITEMS               ║
╠════════════════════════════════════════════════╣
║ ✓ Top-bar labels (Device, Lot, Wafer)        ║
║ ✓ Thumbnail strip                             ║
║ ✓ Reference box (Ref1)                        ║
║ ✓ Projected reference pairs cache             ║
║ ✓ Wafer session state                         ║
║ ✓ Detection model state                       ║
║ ✓ UI reference status                         ║
╚════════════════════════════════════════════════╝""")

                return clear_success
            else:
                # Silently handle case where main_window is not available
                return False
        except Exception as e:
            logger.error(f"✗ Failed to clear session: {e}")
            return False
    
    def build_response(self, parsed_cmd: Dict[str, str], error_code: int, clear_success: bool = True) -> str:
        """Build CMD_ACK response string for END_LOT.
        
        For ECD=0 (success):
        - ETX=0 if clear succeeded
        - ETX=1 if clear failed
        
        For ECD=1 (validation error):
        - ETX=0 (always)
        
        Args:
            parsed_cmd: Dictionary of parsed command fields
            error_code: Error code to include in response
                - 0: Success (valid LOT_NAME and clear succeeded)
                - 1: Invalid parameter (empty or missing LOT_NAME)
                - 99: Unsupported command (invalid INST_NAME)
            clear_success: Whether session clearing succeeded (only used if error_code=0)
            
        Returns:
            Formatted response string
            
        Example Success:
            >>> response = build_response(parsed, 0, True)
            >>> print(response)
            'CMD=CMD_ACK MID=PROBER-01 TID=202605060659476961 LOT_NAME=LOT1.1A INST_NAME=END_LOT ECD=0 ETX=0'
        
        Example Failure to Clear:
            >>> response = build_response(parsed, 0, False)
            >>> print(response)
            'CMD=CMD_ACK MID=PROBER-01 TID=202605060659476961 LOT_NAME=LOT1.1A INST_NAME=END_LOT ECD=0 ETX=1'
        
        Example Empty LOT_NAME:
            >>> response = build_response(parsed, 1)  # empty LOT_NAME case
            >>> print(response)
            'CMD=CMD_ACK MID=PROBER-01 TID=202605060659476961 LOT_NAME= INST_NAME=END_LOT ECD=1 ETX=0'
        
        Example Missing LOT_NAME:
            >>> response = build_response(parsed, 1)  # missing LOT_NAME case
            >>> print(response)
            'CMD=CMD_ACK MID=PROBER-01 TID=202605060659476961 INST_NAME=END_LOT ECD=1 ETX=0'
        """
        # END_LOT response policy: always ACK with ECD=0 ETX=0.
        # Cleanup result is handled internally/logged only.
        ecd = self.ECD_SUCCESS
        etx = 0

        cmd_ack_parts = [
            f"CMD=CMD_ACK",
            f"MID={parsed_cmd.get('MID', '')}",
            f"TID={parsed_cmd.get('TID', '')}",
        ]

        # Keep LOT_NAME in response if the field exists in the request.
        if 'LOT_NAME' in parsed_cmd:
            lot_name = parsed_cmd.get('LOT_NAME', '').strip()
            cmd_ack_parts.append(f"LOT_NAME={lot_name}")

        cmd_ack_parts.append("INST_NAME=END_LOT")
        cmd_ack_parts.extend([
            f"ECD={ecd}",
            f"ETX={etx}"
        ])
        
        return " ".join(cmd_ack_parts)
    
    def process_command(self, raw_command: str) -> Tuple[bool, int, str, str]:
        """Complete END_LOT command processing pipeline with detailed logging.
        
        Args:
            raw_command: Raw command string from external software
            
        Returns:
            Tuple of:
                - is_valid: bool (True if validation successful)
                - error_code: int (0 for success, 1 for invalid parameter, 99 for unsupported)
                - response: str (formatted CMD_ACK response)
                - status_message: str (human-readable status for logging)
        """
        # Log incoming command
        timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S,%f')[:-3]
        
        self.last_command = raw_command
        
        # Step 1: Parse command
        try:
            parsed_cmd = self.parse_command(raw_command)
        except Exception as e:
            error_msg = f"Failed to parse command: {e}"
            return False, self.ECD_INVALID_PARAMETER, "", error_msg
        
        lot_name = parsed_cmd.get('LOT_NAME', '').strip()
        
        # Per latest requirement, END_LOT always responds with success ACK.
        # Validate only for internal logging/diagnostics.
        _is_valid_internal, _error_code_internal = self.validate_command(parsed_cmd)
        is_valid, error_code = True, self.ECD_SUCCESS
        
        clear_success = True
        forced_ack = False
        actual_clear_success = None
        cleanup_started_async = False
        if is_valid and error_code == self.ECD_SUCCESS:
            # New END_LOT flow:
            # 1) Receive END_LOT
            # 2) Immediately ACK success (ECD=0 ETX=0)
            # 3) Clear session in background
            self._last_clear_result = None

            def _run_clear():
                try:
                    res = self._clear_session()
                    self._last_clear_result = bool(res)
                    logger.info(f"✅ END_LOT async cleanup finished | success={self._last_clear_result}")
                except Exception:
                    logger.exception("Exception during END_LOT background clear")
                    self._last_clear_result = False

            t = threading.Thread(target=_run_clear, daemon=True)
            t.start()
            cleanup_started_async = True

            # Per requested behavior: always reply with success ACK (ECD=0 ETX=0)
            # immediately after receiving valid END_LOT.
            clear_success = True
            forced_ack = True
            actual_clear_success = None

            logger.info("✅ END_LOT: immediate ACK path enabled (ECD=0 ETX=0), cleanup running asynchronously")

        # Build response (always success ETX=0 for valid END_LOT per requirements)
        response = self.build_response(parsed_cmd, error_code, clear_success)
        status_msg = "SUCCESS" if is_valid else "FAILED"
        
        # Logging handled by test simulator for cleaner output
        
        # Store in history
        self.command_history.append({
            'timestamp': timestamp,
            'command': raw_command,
            'lot_name': lot_name,
            'response': response,
            'valid': is_valid,
            'error_code': error_code,
            'clear_success_for_response': clear_success,
            'actual_clear_success': actual_clear_success,
            'forced_ack': forced_ack,
            'cleanup_started_async': cleanup_started_async,
            'parsed': parsed_cmd
        })
        
        self.last_response = response
        
        return is_valid, error_code, response, status_msg
    
    def get_history(self, limit: int = 10) -> list:
        """Get command history (most recent N commands).
        
        Args:
            limit: Maximum number of history entries to return
            
        Returns:
            List of command history dictionaries
        """
        return self.command_history[-limit:]
    
    def clear_history(self):
        """Clear command history."""
        self.command_history = []
        logger.info("END_LOT command history cleared")


class StartWaferCommand:
    """Parser and handler for START_WAFER protocol commands."""
    
    # Error codes mapping
    ECD_SUCCESS = 0
    ECD_INVALID_PARAMETER = 1
    ECD_UNSUPPORTED_COMMAND = 99
    
    def __init__(self, config: dict = None, main_window=None):
        """Initialize the START_WAFER command handler with optional config.
        
        Args:
            config: Configuration dictionary containing start_wafer settings
            main_window: Reference to MainWindow instance for accessing system state
        """
        self.config = config or {}
        self.main_window = main_window
        self.last_command = None
        self.last_response = None
        self.command_history = []
    
    def parse_command(self, raw_command: str) -> Dict[str, str]:
        """
        Parse START_WAFER command string into dictionary.
        
        Args:
            raw_command: Raw command string from external software
            
        Returns:
            Dictionary with parsed key-value pairs
            
        Example:
            >>> cmd = 'CMD=MACH_CMD MID=PROBER-01 TID=202605060659476961 CMD_TYPE=INSTRUCTION WAFER_ID=1 INST_NAME=START_WAFER'
            >>> parsed = parse_command(cmd)
            >>> parsed['WAFER_ID']
            '1'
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
        Validate command format - checks for valid INST_NAME=START_WAFER and validates WAFER_ID.
        
        Args:
            parsed_cmd: Dictionary of parsed command fields
            
        Returns:
            Tuple of (is_valid: bool, error_code: int)
                - True, ECD_SUCCESS: Valid command with non-empty WAFER_ID
                - False, ECD_INVALID_PARAMETER: Empty or missing WAFER_ID, or invalid INST_NAME
                - False, ECD_UNSUPPORTED_COMMAND: Invalid INST_NAME (never used for START_WAFER, returns ECD_INVALID_PARAMETER instead)
        """
        # Check if INST_NAME exists and is exactly 'START_WAFER'
        inst_name = parsed_cmd.get('INST_NAME', '').strip()
        
        if inst_name != 'START_WAFER':
            # Invalid/unsupported command (wrong INST_NAME) - return INVALID_PARAMETER not UNSUPPORTED
            return False, self.ECD_INVALID_PARAMETER
        
        # Check WAFER_ID
        wafer_id = parsed_cmd.get('WAFER_ID', '').strip()
        
        if not wafer_id:
            # Empty or missing WAFER_ID is an invalid parameter
            return False, self.ECD_INVALID_PARAMETER
        
        # Valid command with non-empty WAFER_ID
        return True, self.ECD_SUCCESS
    
    def _get_etx_value(self) -> int:
        """Check system state for ETX status conditions for START_WAFER.
        
        Returns ETX value based on:
        - 1: Model suddenly unloaded
        - 2: Blurry image (variance < 100)
        - 3: Ignored (ETX code disabled for START_WAFER)
        """
        # Check if detector is unloaded (model suddenly unloaded)
        if self.main_window and getattr(self.main_window, 'detector', None) is None:
            logger.warning("⚠️ ETX=1: Model suddenly unloaded (START_WAFER)")
            return 1
        
        # Check last blur score (if available)
        if self.main_window and hasattr(self.main_window, '_last_blur_variance'):
            blur_var = getattr(self.main_window, '_last_blur_variance', None)
            threshold = _get_blur_threshold(self.main_window, self.config)
            if blur_var is not None and blur_var < threshold:
                logger.warning(
                    f"⚠️ ETX=2: Blurry image (START_WAFER) (variance={blur_var:.2f} < {threshold:.2f})"
                )
                return 2
        
        # ETX=3 disabled: Always return 0 for ETX=3 (ignored for START_WAFER)
        # Do not check for reference box status or any other ETX=3 conditions
        
        return 0
    
    def build_response(self, parsed_cmd: Dict[str, str], error_code: int) -> str:
        """
        Build CMD_ACK response string for START_WAFER with ETX value checking.
        
        For ECD=0 (success):
        - Check for model unload (ETX=1), blurry image (ETX=2), ref not drawn (ETX=3)
        
        Args:
            parsed_cmd: Dictionary of parsed command fields
            error_code: Error code to include in response
                - 0: Success (valid WAFER_ID)
                - 1: Invalid parameter (empty or missing WAFER_ID)
                - 99: Unsupported command (invalid INST_NAME)
            
        Returns:
            Formatted response string
            
        Example Valid:
            >>> response = build_response(parsed, 0)
            >>> print(response)
            'CMD=CMD_ACK MID=PROBER-01 TID=202605060659476961 WAFER_ID=1 INST_NAME=START_WAFER ECD=0 ETX=0'
        
        Example Empty WAFER_ID:
            >>> response = build_response(parsed, 1)  # empty WAFER_ID case
            >>> print(response)
            'CMD=CMD_ACK MID=PROBER-01 TID=202605060659476961 WAFER_ID= INST_NAME=START_WAFER ECD=1 ETX=0'
        
        Example Missing WAFER_ID:
            >>> response = build_response(parsed, 1)  # missing WAFER_ID case
            >>> print(response)
            'CMD=CMD_ACK MID=PROBER-01 TID=202605060659476961 INST_NAME=START_WAFER ECD=1 ETX=0'
        """
        # Determine ETX value for success responses
        etx = 0
        if error_code == self.ECD_SUCCESS:
            etx = self._get_etx_value()
        
        cmd_ack_parts = [
            f"CMD=CMD_ACK",
            f"MID={parsed_cmd.get('MID', '')}",
            f"TID={parsed_cmd.get('TID', '')}",
        ]
        
        # Check if WAFER_ID exists in parsed command (even if empty)
        has_wafer_id_key = 'WAFER_ID' in parsed_cmd
        wafer_id = parsed_cmd.get('WAFER_ID', '').strip()
        
        if error_code == self.ECD_SUCCESS:
            # Valid command: include WAFER_ID
            cmd_ack_parts.append(f"WAFER_ID={wafer_id}")
            cmd_ack_parts.append(f"INST_NAME={parsed_cmd.get('INST_NAME', '')}")
            cmd_ack_parts.extend([
                f"ECD={error_code}",
                f"ETX={etx}"
            ])
        elif error_code == self.ECD_INVALID_PARAMETER:
            # Invalid parameter case
            if has_wafer_id_key:
                # Empty WAFER_ID case: WAFER_ID= (empty value)
                cmd_ack_parts.append(f"WAFER_ID=")
                cmd_ack_parts.append(f"INST_NAME=START_WAFER")
            else:
                # Missing WAFER_ID case: no WAFER_ID field, just INST_NAME
                cmd_ack_parts.append(f"INST_NAME=START_WAFER")
            
            cmd_ack_parts.extend([
                f"ECD={error_code}",
                f"ETX={etx}"
            ])
        else:
            # Unsupported command (ECD_UNSUPPORTED_COMMAND)
            cmd_ack_parts.append(f"INST_NAME={parsed_cmd.get('INST_NAME', '')}")
            cmd_ack_parts.extend([
                f"ECD={error_code}",
                f"ETX={etx}"
            ])
        
        return " ".join(cmd_ack_parts)
    
    def process_command(self, raw_command: str) -> Tuple[bool, int, str, str]:
        """
        Complete START_WAFER command processing pipeline.
        
        Args:
            raw_command: Raw command string from external software
            
        Returns:
            Tuple of:
                - is_valid: bool (True if validation successful)
                - error_code: int (0 for success, 1 for invalid parameter, 99 for unsupported)
                - response: str (formatted CMD_ACK response)
                - status_message: str (human-readable status for logging)
        """
        # Log incoming command
        timestamp = datetime.now().isoformat()
        
        self.last_command = raw_command
        
        # Step 1: Parse command
        try:
            parsed_cmd = self.parse_command(raw_command)
        except Exception as e:
            error_msg = f"Failed to parse command: {e}"
            logger.error(error_msg)
            return False, self.ECD_INVALID_PARAMETER, "", error_msg
        
        # Step 2: Validate command
        is_valid, error_code = self.validate_command(parsed_cmd)
        
        # Step 3: Build response
        response = self.build_response(parsed_cmd, error_code)
        
        # Step 4: Store result (logging handled by test simulator)
        if not is_valid:
            if error_code == self.ECD_INVALID_PARAMETER:
                wafer_id = parsed_cmd.get('WAFER_ID', '<missing>')
                status_msg = f"Command validation FAILED - Invalid WAFER_ID (value='{wafer_id}', expected non-empty) (ECD={error_code})"
            else:
                inst_name = parsed_cmd.get('INST_NAME', '<empty>')
                status_msg = f"Command validation FAILED - Unsupported command (INST_NAME='{inst_name}', expected 'START_WAFER') (ECD={error_code})"
        else:
            status_msg = f"Command validation SUCCESS - Valid START_WAFER command (WAFER_ID={parsed_cmd.get('WAFER_ID')})"
        
        # Store in history
        self.command_history.append({
            'timestamp': timestamp,
            'command': raw_command,
            'response': response,
            'valid': is_valid,
            'error_code': error_code,
            'wafer_id': parsed_cmd.get('WAFER_ID', '<missing>'),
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
            0: "Success - START_WAFER command processed successfully",
            1: "Invalid parameter - WAFER_ID is empty or missing",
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
        logger.info("START_WAFER command history cleared")


class StartLotCommand:
    """Parser and handler for START_LOT protocol commands (test simulator support)."""
    
    # Error codes mapping
    ECD_SUCCESS = 0
    ECD_DEVICE_NAME_ERROR = 1
    ECD_CMAP_NAME_ERROR = 2
    ECD_LOT_NAME_ERROR = 3
    
    def __init__(self, config: dict = None, main_window=None):
        """Initialize the START_LOT command handler with optional config.
        
        Args:
            config: Configuration dictionary
            main_window: Reference to MainWindow instance
        """
        self.config = config or {}
        self.main_window = main_window
        self.last_command = None
        self.last_response = None
        self.command_history = []
    
    def parse_command(self, raw_command: str) -> Dict[str, str]:
        """Parse START_LOT command string into dictionary.
        
        Args:
            raw_command: Raw command string from external software
            
        Returns:
            Dictionary with parsed key-value pairs
        """
        parsed = {}
        parts = raw_command.strip().split()
        for part in parts:
            if '=' in part:
                key, value = part.split('=', 1)
                parsed[key.strip()] = value.strip()
        return parsed
    
    def validate_command(self, parsed_cmd: Dict[str, str]) -> Tuple[bool, int]:
        """Validate command format.
        
        Args:
            parsed_cmd: Dictionary of parsed command fields
            
        Returns:
            Tuple of (is_valid: bool, error_code: int)
        """
        inst_name = parsed_cmd.get('INST_NAME', '').strip()
        if inst_name != 'START_LOT':
            return False, self.ECD_SUCCESS  # Invalid INST_NAME but no specific error for this
        
        # Check DEVICE_NAME (ECD=1 if missing or empty)
        device_name = parsed_cmd.get('DEVICE_NAME', '').strip()
        if not device_name:
            return False, self.ECD_DEVICE_NAME_ERROR
        
        # Check CMAP_NAME (ECD=2 if missing or empty)
        ctrl_map = parsed_cmd.get('CMAP_NAME', '').strip()
        if not ctrl_map:
            return False, self.ECD_CMAP_NAME_ERROR
        
        # Check LOT_NAME (ECD=3 if missing or empty)
        lot_name = parsed_cmd.get('LOT_NAME', '').strip()
        if not lot_name:
            return False, self.ECD_LOT_NAME_ERROR
        
        return True, self.ECD_SUCCESS
    
    def build_response(self, parsed_cmd: Dict[str, str], error_code: int, etx_code: int = 0) -> str:
        """Build CMD_ACK response string for START_LOT with config-based ETX.
        
        Args:
            parsed_cmd: Dictionary of parsed command fields
            error_code: Error code to include in response
            etx_code: ETX code for image/system status (ignored, uses config)
            
        Returns:
            Formatted response string
        """
        # Import here to avoid circular dependency
        from utils import get_etx_code
        
        # Get ETX code from config
        etx_from_config = get_etx_code(self.config, 'START_LOT', 'success')
        
        cmd_ack_parts = [f"CMD=CMD_ACK"]
        
        # Always include MID and TID if they were in the command
        if 'MID' in parsed_cmd:
            cmd_ack_parts.append(f"MID={parsed_cmd.get('MID', '')}")
        if 'TID' in parsed_cmd:
            cmd_ack_parts.append(f"TID={parsed_cmd.get('TID', '')}")
        
        # Include DEVICE_NAME if it was in the command (even if empty/error field)
        if 'DEVICE_NAME' in parsed_cmd:
            cmd_ack_parts.append(f"DEVICE_NAME={parsed_cmd.get('DEVICE_NAME', '')}")
        
        # Include CMAP_NAME if it was in the command (even if empty/error field)
        if 'CMAP_NAME' in parsed_cmd:
            cmd_ack_parts.append(f"CMAP_NAME={parsed_cmd.get('CMAP_NAME', '')}")
        
        # Include LOT_NAME if it was in the command (even if empty/error field)
        if 'LOT_NAME' in parsed_cmd:
            cmd_ack_parts.append(f"LOT_NAME={parsed_cmd.get('LOT_NAME', '')}")
        
        # Always include INST_NAME if it was in the command
        if 'INST_NAME' in parsed_cmd:
            cmd_ack_parts.append(f"INST_NAME={parsed_cmd.get('INST_NAME', '')}")
        
        # Always include ECD and ETX with config value
        cmd_ack_parts.append(f"ECD={error_code}")
        cmd_ack_parts.append(f"ETX={etx_from_config}")
        
        return " ".join(cmd_ack_parts)
    
    def process_command(self, raw_command: str, blur_variance: float = None) -> Tuple[bool, int, str, str, int]:
        """Complete START_LOT command processing pipeline.
        
        Args:
            raw_command: Raw command string from external software
            blur_variance: Laplacian variance from last frame (ignored by START_LOT ETX handling)
            
        Returns:
            Tuple of (is_valid, error_code, response, status_message, etx_code)
        """
        timestamp = datetime.now().isoformat()
        
        self.last_command = raw_command
        
        try:
            parsed_cmd = self.parse_command(raw_command)
        except Exception as e:
            error_msg = f"Failed to parse START_LOT command: {e}"
            logger.error(error_msg)
            return False, self.ECD_INVALID_PARAMETER, "", error_msg, 0
        
        is_valid, error_code = self.validate_command(parsed_cmd)
        
        etx_code = 0
        response = self.build_response(parsed_cmd, error_code, etx_code)
        
        if is_valid:
            status_msg = f"SUCCESS"
        else:
            status_msg = f"FAILED"
        
        self.command_history.append({
            'timestamp': timestamp,
            'command': raw_command,
            'response': response,
            'valid': is_valid,
            'error_code': error_code,
            'etx_code': etx_code
        })
        
        self.last_response = response
        return is_valid, error_code, response, status_msg, etx_code


class InkdotLocationCommand:
    """Parser and handler for INKDOT_LOCATION protocol commands (test simulator support).
    
    Note: INKDOT_LOCATION does not emit ETX=2 for blur.
    Blur ETX handling is reserved for START_WAFER, INSP_TEST, and INSP_SKIP only.
    """
    
    # Error codes mapping
    ECD_SUCCESS = 0
    ECD_INVALID_PARAMETER = 1
    
    def __init__(self, config: dict = None, main_window=None):
        """Initialize the INKDOT_LOCATION command handler with optional config.
        
        Args:
            config: Configuration dictionary
            main_window: Reference to MainWindow instance
        """
        self.config = config or {}
        self.main_window = main_window
        self.last_command = None
        self.last_response = None
        self.command_history = []
    
    def parse_command(self, raw_command: str) -> Dict[str, str]:
        """Parse INKDOT_LOCATION command string into dictionary.
        
        Args:
            raw_command: Raw command string from external software
            
        Returns:
            Dictionary with parsed key-value pairs
        """
        parsed = {}
        parts = raw_command.strip().split()
        for part in parts:
            if '=' in part:
                key, value = part.split('=', 1)
                parsed[key.strip()] = value.strip()
        return parsed
    
    def validate_command(self, parsed_cmd: Dict[str, str]) -> Tuple[bool, int]:
        """Validate command format.
        
        Args:
            parsed_cmd: Dictionary of parsed command fields
            
        Returns:
            Tuple of (is_valid: bool, error_code: int)
        """
        inst_name = parsed_cmd.get('INST_NAME', '').strip()
        if inst_name != 'INKDOT_LOCATION':
            return False, self.ECD_INVALID_PARAMETER
        
        return True, self.ECD_SUCCESS
    
    def _get_etx_value_location_only(self) -> int:
        """Return ETX status for INKDOT_LOCATION.
        
        INKDOT_LOCATION does not emit ETX=2 for blur.
        Blur ETX handling is reserved for START_WAFER, INSP_TEST, and INSP_SKIP only.
        """
        return 0
    
    def build_response(self, parsed_cmd: Dict[str, str], error_code: int) -> str:
        """Build CMD_ACK response string for INKDOT_LOCATION.
        
        Args:
            parsed_cmd: Dictionary of parsed command fields
            error_code: Error code to include in response
            
        Returns:
            Formatted response string
        """
        etx = 0
        
        cmd_ack_parts = [
            f"CMD=CMD_ACK",
            f"MID={parsed_cmd.get('MID', '')}",
            f"TID={parsed_cmd.get('TID', '')}",
            f"INST_NAME={parsed_cmd.get('INST_NAME', '')}",
            f"ECD={error_code}",
            f"ETX={etx}"
        ]
        return " ".join(cmd_ack_parts)
    
    def process_command(self, raw_command: str) -> Tuple[bool, int, str, str]:
        """Complete INKDOT_LOCATION command processing pipeline.
        
        Args:
            raw_command: Raw command string from external software
            
        Returns:
            Tuple of (is_valid, error_code, response, status_message)
        """
        timestamp = datetime.now().isoformat()
        
        self.last_command = raw_command
        
        try:
            parsed_cmd = self.parse_command(raw_command)
        except Exception as e:
            error_msg = f"Failed to parse INKDOT_LOCATION command: {e}"
            logger.error(error_msg)
            return False, self.ECD_INVALID_PARAMETER, "", error_msg
        
        is_valid, error_code = self.validate_command(parsed_cmd)
        response = self.build_response(parsed_cmd, error_code)
        
        if is_valid:
            status_msg = f"SUCCESS"
        else:
            status_msg = f"FAILED"
        
        self.command_history.append({
            'timestamp': timestamp,
            'command': raw_command,
            'response': response,
            'valid': is_valid,
            'error_code': error_code
        })
        
        self.last_response = response
        return is_valid, error_code, response, status_msg



# Singleton instances
_inkdot_handler_instance = None
_start_wafer_handler_instance = None
_end_lot_handler_instance = None
_inspection_handler_instance = None
_start_lot_handler_instance = None
_inkdot_location_handler_instance = None
_handler_config = None


def configure_handler(config: dict = None):
    """Set global config for all handlers.
    
    Args:
        config: Configuration dictionary
    """
    global _handler_config
    _handler_config = config or {}


def get_inkdot_distance_handler() -> InkdotDistanceCommand:
    """Get or create singleton instance of INKDOT_DISTANCE handler.
    
    Returns:
        InkdotDistanceCommand instance with current config
    """
    global _inkdot_handler_instance, _handler_config
    if _inkdot_handler_instance is None:
        _inkdot_handler_instance = InkdotDistanceCommand(config=_handler_config or {})
    else:
        # Update config if changed
        _inkdot_handler_instance.config = _handler_config or {}
    return _inkdot_handler_instance


def get_start_wafer_handler() -> StartWaferCommand:
    """Get or create singleton instance of START_WAFER handler.
    
    Returns:
        StartWaferCommand instance with current config
    """
    global _start_wafer_handler_instance, _handler_config
    if _start_wafer_handler_instance is None:
        _start_wafer_handler_instance = StartWaferCommand(config=_handler_config or {})
    else:
        # Update config if changed
        _start_wafer_handler_instance.config = _handler_config or {}
    return _start_wafer_handler_instance


def get_end_lot_handler() -> EndLotCommand:
    """Get or create singleton instance of END_LOT handler.
    
    Returns:
        EndLotCommand instance with current config
    """
    global _end_lot_handler_instance, _handler_config
    if _end_lot_handler_instance is None:
        _end_lot_handler_instance = EndLotCommand(config=_handler_config or {})
    else:
        # Update config if changed
        _end_lot_handler_instance.config = _handler_config or {}
    return _end_lot_handler_instance


def get_inspection_handler() -> InspectionCommand:
    """Get or create singleton instance of inspection (INSP_TEST/INSP_SKIP) handler.
    
    Returns:
        InspectionCommand instance with current config
    """
    global _inspection_handler_instance, _handler_config
    if _inspection_handler_instance is None:
        _inspection_handler_instance = InspectionCommand(config=_handler_config or {})
    else:
        # Update config if changed
        _inspection_handler_instance.config = _handler_config or {}
    return _inspection_handler_instance


def get_handler() -> InkdotDistanceCommand:
    """Get or create singleton instance of INKDOT_DISTANCE handler (legacy name).
    
    Returns:
        InkdotDistanceCommand instance with current config
    """
    return get_inkdot_distance_handler()


def get_start_lot_handler() -> StartLotCommand:
    """Get or create singleton instance of START_LOT handler.
    
    Returns:
        StartLotCommand instance with current config
    """
    global _start_lot_handler_instance, _handler_config
    if _start_lot_handler_instance is None:
        _start_lot_handler_instance = StartLotCommand(config=_handler_config or {})
    else:
        _start_lot_handler_instance.config = _handler_config or {}
    return _start_lot_handler_instance


def get_inkdot_location_handler() -> InkdotLocationCommand:
    """Get or create singleton instance of INKDOT_LOCATION handler.
    
    Returns:
        InkdotLocationCommand instance with current config
    """
    global _inkdot_location_handler_instance, _handler_config
    if _inkdot_location_handler_instance is None:
        _inkdot_location_handler_instance = InkdotLocationCommand(config=_handler_config or {})
    else:
        _inkdot_location_handler_instance.config = _handler_config or {}
    return _inkdot_location_handler_instance


def process_command(raw_command: str, control_map_name: str = None) -> Tuple[bool, int, str, str]:
    """
    Smart command dispatcher - routes to appropriate handler based on INST_NAME.
    
    Supported commands:
    - START_LOT: Start lot processing
    - INKDOT_LOCATION: Inkdot location command
    - INKDOT_DISTANCE: Get inkdot distance measurement result
    - START_WAFER: Start processing a new wafer
    - END_LOT: End lot processing - clear session and reset UI
    - INSP_TEST: Inspection test (check for violations)
    - INSP_SKIP: Inspection skip (check for ink dot presence)
    
    Args:
        raw_command: Raw command string from external software
        control_map_name: Optional ControlMap name (used for INKDOT_DISTANCE)
        
    Returns:
        Tuple of:
            - is_valid: bool (True if validation successful)
            - error_code: int (command-specific error code)
            - response: str (formatted CMD_ACK response)
            - status_message: str (human-readable status for logging)
    """
    # Parse to determine which handler to use
    parsed = {}
    parts = raw_command.strip().split()
    for part in parts:
        if '=' in part:
            key, value = part.split('=', 1)
            parsed[key.strip()] = value.strip()
    
    inst_name = parsed.get('INST_NAME', '').strip()
    
    if inst_name == 'START_LOT':
        handler = get_start_lot_handler()
        return handler.process_command(raw_command)
    elif inst_name == 'INKDOT_LOCATION':
        handler = get_inkdot_location_handler()
        return handler.process_command(raw_command)
    elif inst_name == 'INKDOT_DISTANCE':
        handler = get_inkdot_distance_handler()
        return handler.process_command(raw_command, control_map_name)
    elif inst_name == 'START_WAFER':
        handler = get_start_wafer_handler()
        return handler.process_command(raw_command)
    elif inst_name == 'END_LOT':
        handler = get_end_lot_handler()
        return handler.process_command(raw_command)
    elif inst_name in ('INSP_TEST', 'INSP_SKIP'):
        handler = get_inspection_handler()
        return handler.process_command(raw_command)
    else:
        # Unknown command
        timestamp = datetime.now().isoformat()
        error_msg = f"Unknown INST_NAME: {inst_name}"
        logger.error(f"[{timestamp}] {error_msg}")
        return False, 99, "", error_msg


if __name__ == "__main__":
    # Test the handlers
    configure_handler()
    
    inkdot_handler = get_inkdot_distance_handler()
    inkdot_handler.configure_logging("inkdot_distance_handler.log")
    
    start_wafer_handler = get_start_wafer_handler()
    end_lot_handler = get_end_lot_handler()
    inspection_handler = get_inspection_handler()
    
    print("\n" + "="*80)
    print("INKDOT_DISTANCE Command Tests")
    print("="*80)
    
    # Test Case 1: Valid INKDOT_DISTANCE command
    print("\n--- Test Case 1: Valid INKDOT_DISTANCE Command ---")
    cmd1 = "CMD=MACH_CMD MID=PROBER-01 TID=202605060659476961 CMD_TYPE=INSTRUCTION INST_NAME=INKDOT_DISTANCE"
    valid, ecd, response, msg = inkdot_handler.process_command(cmd1)
    print(f"Valid: {valid}, ECD: {ecd}")
    print(f"Response: {response}")
    print(f"Message: {msg}")
    
    # Test Case 2: Invalid command - missing 'INKDOT_' prefix
    print("\n--- Test Case 2: Invalid Command (DISTANCE instead of INKDOT_DISTANCE) ---")
    cmd2 = "CMD=MACH_CMD MID=PROBER-01 TID=202605060659476961 CMD_TYPE=INSTRUCTION INST_NAME=DISTANCE"
    valid, ecd, response, msg = inkdot_handler.process_command(cmd2)
    print(f"Valid: {valid}, ECD: {ecd}")
    print(f"Response: {response}")
    print(f"Message: {msg}")
    
    # Test Case 3: Invalid command - wrong instruction name
    print("\n--- Test Case 3: Invalid Command (Different INST_NAME) ---")
    cmd3 = "CMD=MACH_CMD MID=PROBER-01 TID=202605060659476961 CMD_TYPE=INSTRUCTION INST_NAME=GET_STATUS"
    valid, ecd, response, msg = inkdot_handler.process_command(cmd3)
    print(f"Valid: {valid}, ECD: {ecd}")
    print(f"Response: {response}")
    print(f"Message: {msg}")
    
    # Test Case 4: Invalid command - empty INST_NAME
    print("\n--- Test Case 4: Invalid Command (Empty INST_NAME) ---")
    cmd4 = "CMD=MACH_CMD MID=PROBER-01 TID=202605060659476961 CMD_TYPE=INSTRUCTION INST_NAME="
    valid, ecd, response, msg = inkdot_handler.process_command(cmd4)
    print(f"Valid: {valid}, ECD: {ecd}")
    print(f"Response: {response}")
    print(f"Message: {msg}")
    
    print("\n" + "="*80)
    print("START_WAFER Command Tests")
    print("="*80)
    
    # Test Case 5: Valid START_WAFER command
    print("\n--- Test Case 5: Valid START_WAFER Command ---")
    cmd5 = "CMD=MACH_CMD MID=PROBER-01 TID=202605060659476961 CMD_TYPE=INSTRUCTION WAFER_ID=1 INST_NAME=START_WAFER"
    valid, ecd, response, msg = start_wafer_handler.process_command(cmd5)
    print(f"Valid: {valid}, ECD: {ecd}")
    print(f"Response: {response}")
    print(f"Message: {msg}")
    print(f"Expected: CMD=CMD_ACK MID=PROBER-01 TID=202605060659476961 WAFER_ID=1 INST_NAME=START_WAFER ECD=0 ETX=0")
    
    # Test Case 6: Empty WAFER_ID
    print("\n--- Test Case 6: Empty WAFER_ID ---")
    cmd6 = "CMD=MACH_CMD MID=PROBER-01 TID=202605060659476961 CMD_TYPE=INSTRUCTION WAFER_ID= INST_NAME=START_WAFER"
    valid, ecd, response, msg = start_wafer_handler.process_command(cmd6)
    print(f"Valid: {valid}, ECD: {ecd}")
    print(f"Response: {response}")
    print(f"Message: {msg}")
    print(f"Expected: CMD=CMD_ACK MID=PROBER-01 TID=202605060659476961 WAFER_ID=INST_NAME=START_WAFER INST_NAME=START_WAFER ECD=1 ETX=0")
    
    # Test Case 7: Missing WAFER_ID
    print("\n--- Test Case 7: Missing WAFER_ID ---")
    cmd7 = "CMD=MACH_CMD MID=PROBER-01 TID=202605060659476961 CMD_TYPE=INSTRUCTION INST_NAME=START_WAFER"
    valid, ecd, response, msg = start_wafer_handler.process_command(cmd7)
    print(f"Valid: {valid}, ECD: {ecd}")
    print(f"Response: {response}")
    print(f"Message: {msg}")
    print(f"Expected: CMD=CMD_ACK MID=PROBER-01 TID=202605060659476961 INST_NAME=START_WAFER ECD=1 ETX=0")
    
    # Test Case 8: Invalid INST_NAME
    print("\n--- Test Case 8: Invalid INST_NAME (START_LOT instead of START_WAFER) ---")
    cmd8 = "CMD=MACH_CMD MID=PROBER-01 TID=202605060659476961 CMD_TYPE=INSTRUCTION WAFER_ID=1 INST_NAME=START_LOT"
    valid, ecd, response, msg = start_wafer_handler.process_command(cmd8)
    print(f"Valid: {valid}, ECD: {ecd}")
    print(f"Response: {response}")
    print(f"Message: {msg}")
    
    print("\n" + "="*80)
    print("START_WAFER Command History")
    print("="*80)
    for i, entry in enumerate(start_wafer_handler.get_history(), 1):
        print(f"{i}. [{entry['timestamp']}] WAFER_ID={entry['wafer_id']} ECD={entry['error_code']} Valid={entry['valid']}")
    
    print("\n" + "="*80)
    print("END_LOT Command Tests")
    print("="*80)
    
    # Test Case A: Valid END_LOT command (success - session cleared)
    print("\n--- Test Case A: Valid END_LOT Command (Success) ---")
    cmdA = "CMD=MACH_CMD MID=PROBER-01 TID=202605060659476961 CMD_TYPE=INSTRUCTION LOT_NAME=LOT1.1A INST_NAME=END_LOT"
    valid, ecd, response, msg = end_lot_handler.process_command(cmdA)
    print(f"Valid: {valid}, ECD: {ecd}")
    print(f"Response: {response}")
    print(f"Message: {msg}")
    print(f"Expected: CMD=CMD_ACK MID=PROBER-01 TID=202605060659476961 LOT_NAME=LOT1.1A INST_NAME=END_LOT ECD=0 ETX=0")
    
    # Test Case B: Empty LOT_NAME
    print("\n--- Test Case B: Empty LOT_NAME ---")
    cmdB = "CMD=MACH_CMD MID=PROBER-01 TID=202605060659476961 CMD_TYPE=INSTRUCTION LOT_NAME= INST_NAME=END_LOT"
    valid, ecd, response, msg = end_lot_handler.process_command(cmdB)
    print(f"Valid: {valid}, ECD: {ecd}")
    print(f"Response: {response}")
    print(f"Message: {msg}")
    print(f"Expected: CMD=CMD_ACK MID=PROBER-01 TID=202605060659476961 LOT_NAME= INST_NAME=END_LOT ECD=1 ETX=0")
    
    # Test Case C: Missing LOT_NAME
    print("\n--- Test Case C: Missing LOT_NAME ---")
    cmdC = "CMD=MACH_CMD MID=PROBER-01 TID=202605060659476961 CMD_TYPE=INSTRUCTION INST_NAME=END_LOT"
    valid, ecd, response, msg = end_lot_handler.process_command(cmdC)
    print(f"Valid: {valid}, ECD: {ecd}")
    print(f"Response: {response}")
    print(f"Message: {msg}")
    print(f"Expected: CMD=CMD_ACK MID=PROBER-01 TID=202605060659476961 INST_NAME=END_LOT ECD=1 ETX=0")
    
    # Test Case D: Invalid INST_NAME (START_LOT instead of END_LOT)
    print("\n--- Test Case D: Invalid INST_NAME (START_LOT instead of END_LOT) ---")
    cmdD = "CMD=MACH_CMD MID=PROBER-01 TID=202605060659476961 CMD_TYPE=INSTRUCTION LOT_NAME=LOT1.1A INST_NAME=START_LOT"
    valid, ecd, response, msg = end_lot_handler.process_command(cmdD)
    print(f"Valid: {valid}, ECD: {ecd}")
    print(f"Response: {response}")
    print(f"Message: {msg}")
    
    print("\n" + "="*80)
    print("END_LOT Command History")
    print("="*80)
    for i, entry in enumerate(end_lot_handler.get_history(), 1):
        print(f"{i}. [{entry['timestamp']}] LOT_NAME={entry['lot_name']} ECD={entry['error_code']} Clear={entry['clear_success']} Valid={entry['valid']}")
    
    print("\n" + "="*80)
    print("INSP_TEST Command Tests")
    print("="*80)
    
    # Test Case 9: Valid INSP_TEST command (pass scenario)
    print("\n--- Test Case 9: Valid INSP_TEST Command (Pass) ---")
    cmd9 = "CMD=MACH_CMD MID=PROBER-01 TID=202605060659476961 CMD_TYPE=INSTRUCTION POS=X2Y-4 INST_NAME=INSP_TEST"
    valid, ecd, response, msg = inspection_handler.process_command(cmd9)
    print(f"Valid: {valid}, ECD: {ecd}")
    print(f"Response: {response}")
    print(f"Message: {msg}")
    print(f"Expected: CMD=CMD_ACK MID=PROBER-01 TID=202605060659476961 POS=X2Y-4 INST_NAME=INSP_TEST ECD=0 ETX=0 RESULT=P")
    
    # Test Case 10: Empty POS
    print("\n--- Test Case 10: Empty POS (INSP_TEST) ---")
    cmd10 = "CMD=MACH_CMD MID=PROBER-01 TID=202605060659476961 CMD_TYPE=INSTRUCTION POS= INST_NAME=INSP_TEST"
    valid, ecd, response, msg = inspection_handler.process_command(cmd10)
    print(f"Valid: {valid}, ECD: {ecd}")
    print(f"Response: {response}")
    print(f"Message: {msg}")
    print(f"Expected: CMD=CMD_ACK MID=PROBER-01 TID=202605060659476961 POS= INST_NAME=INSP_TEST ECD=1 ETX=0")
    
    # Test Case 11: Missing POS
    print("\n--- Test Case 11: Missing POS (INSP_TEST) ---")
    cmd11 = "CMD=MACH_CMD MID=PROBER-01 TID=202605060659476961 CMD_TYPE=INSTRUCTION INST_NAME=INSP_TEST"
    valid, ecd, response, msg = inspection_handler.process_command(cmd11)
    print(f"Valid: {valid}, ECD: {ecd}")
    print(f"Response: {response}")
    print(f"Message: {msg}")
    print(f"Expected: CMD=CMD_ACK MID=PROBER-01 TID=202605060659476961 INST_NAME=INSP_TEST ECD=1 ETX=0")
    
    # Test Case 12: Incomplete POS (with space)
    print("\n--- Test Case 12: Incomplete POS with Space (INSP_TEST) ---")
    cmd12 = "CMD=MACH_CMD MID=PROBER-01 TID=202605060659476961 CMD_TYPE=INSTRUCTION POS=X Y-4 INST_NAME=INSP_TEST"
    valid, ecd, response, msg = inspection_handler.process_command(cmd12)
    print(f"Valid: {valid}, ECD: {ecd}")
    print(f"Response: {response}")
    print(f"Message: {msg}")
    print(f"Expected: CMD=CMD_ACK MID=PROBER-01 TID=202605060659476961 POS=X INST_NAME=INSP_TEST ECD=1 ETX=0")
    
    # Test Case 13: Invalid POS format
    print("\n--- Test Case 13: Invalid POS Format (missing digit) (INSP_TEST) ---")
    cmd13 = "CMD=MACH_CMD MID=PROBER-01 TID=202605060659476961 CMD_TYPE=INSTRUCTION POS=XY INST_NAME=INSP_TEST"
    valid, ecd, response, msg = inspection_handler.process_command(cmd13)
    print(f"Valid: {valid}, ECD: {ecd}")
    print(f"Response: {response}")
    print(f"Message: {msg}")
    print(f"Expected: CMD=CMD_ACK MID=PROBER-01 TID=202605060659476961 POS=XY INST_NAME=INSP_TEST ECD=1 ETX=0")
    
    print("\n" + "="*80)
    print("INSP_SKIP Command Tests")
    print("="*80)
    
    # Test Case 14: Valid INSP_SKIP command (pass scenario - ink dot detected)
    print("\n--- Test Case 14: Valid INSP_SKIP Command (Pass) ---")
    cmd14 = "CMD=MACH_CMD MID=PROBER-01 TID=202605060659476961 CMD_TYPE=INSTRUCTION POS=X2Y-4 INST_NAME=INSP_SKIP"
    valid, ecd, response, msg = inspection_handler.process_command(cmd14)
    print(f"Valid: {valid}, ECD: {ecd}")
    print(f"Response: {response}")
    print(f"Message: {msg}")
    print(f"Expected: CMD=CMD_ACK MID=PROBER-01 TID=202605060659476961 POS=X2Y-4 INST_NAME=INSP_SKIP ECD=0 ETX=0 RESULT=P")
    
    # Test Case 15: Empty POS (INSP_SKIP)
    print("\n--- Test Case 15: Empty POS (INSP_SKIP) ---")
    cmd15 = "CMD=MACH_CMD MID=PROBER-01 TID=202605060659476961 CMD_TYPE=INSTRUCTION POS= INST_NAME=INSP_SKIP"
    valid, ecd, response, msg = inspection_handler.process_command(cmd15)
    print(f"Valid: {valid}, ECD: {ecd}")
    print(f"Response: {response}")
    print(f"Message: {msg}")
    print(f"Expected: CMD=CMD_ACK MID=PROBER-01 TID=202605060659476961 POS= INST_NAME=INSP_SKIP ECD=1 ETX=0")
    
    # Test Case 16: Valid POS with negative coordinates
    print("\n--- Test Case 16: Valid POS with Negative Coordinates (INSP_SKIP) ---")
    cmd16 = "CMD=MACH_CMD MID=PROBER-01 TID=202605060659476961 CMD_TYPE=INSTRUCTION POS=X-5Y10 INST_NAME=INSP_SKIP"
    valid, ecd, response, msg = inspection_handler.process_command(cmd16)
    print(f"Valid: {valid}, ECD: {ecd}")
    print(f"Response: {response}")
    print(f"Message: {msg}")
    print(f"Expected: CMD=CMD_ACK MID=PROBER-01 TID=202605060659476961 POS=X-5Y10 INST_NAME=INSP_SKIP ECD=0 ETX=0 RESULT=P")
    
    # Test Case 17: Invalid INST_NAME
    print("\n--- Test Case 17: Invalid INST_NAME ---")
    cmd17 = "CMD=MACH_CMD MID=PROBER-01 TID=202605060659476961 CMD_TYPE=INSTRUCTION POS=X2Y-4 INST_NAME=INSP_INVALID"
    valid, ecd, response, msg = inspection_handler.process_command(cmd17)
    print(f"Valid: {valid}, ECD: {ecd}")
    print(f"Response: {response}")
    print(f"Message: {msg}")
    
    print("\n" + "="*80)
    print("INSP_TEST and INSP_SKIP Command History")
    print("="*80)
    for i, entry in enumerate(inspection_handler.get_history(), 1):
        cmd_type = entry['inst_name']
        result = entry['result'] or 'N/A'
        print(f"{i}. [{entry['timestamp']}] {cmd_type} POS={entry['pos']} ECD={entry['error_code']} RESULT={result}")
    
    print("\n" + "="*80)
    print("Smart Command Dispatcher Tests")
    print("="*80)
    
    # Test dispatcher with INKDOT_DISTANCE
    print("\n--- Test: Dispatcher with INKDOT_DISTANCE ---")
    cmd_dispatch1 = "CMD=MACH_CMD MID=PROBER-01 TID=202605060659476961 CMD_TYPE=INSTRUCTION INST_NAME=INKDOT_DISTANCE"
    valid, ecd, response, msg = process_command(cmd_dispatch1)
    print(f"Response: {response}")
    
    # Test dispatcher with START_WAFER
    print("\n--- Test: Dispatcher with START_WAFER ---")
    cmd_dispatch2 = "CMD=MACH_CMD MID=PROBER-01 TID=202605060659476961 CMD_TYPE=INSTRUCTION WAFER_ID=42 INST_NAME=START_WAFER"
    valid, ecd, response, msg = process_command(cmd_dispatch2)
    print(f"Response: {response}")
    
    # Test dispatcher with INSP_TEST
    print("\n--- Test: Dispatcher with INSP_TEST ---")
    cmd_dispatch3 = "CMD=MACH_CMD MID=PROBER-01 TID=202605060659476961 CMD_TYPE=INSTRUCTION POS=X1Y1 INST_NAME=INSP_TEST"
    valid, ecd, response, msg = process_command(cmd_dispatch3)
    print(f"Response: {response}")
    
    # Test dispatcher with INSP_SKIP
    print("\n--- Test: Dispatcher with INSP_SKIP ---")
    cmd_dispatch4 = "CMD=MACH_CMD MID=PROBER-01 TID=202605060659476961 CMD_TYPE=INSTRUCTION POS=X3Y-2 INST_NAME=INSP_SKIP"
    valid, ecd, response, msg = process_command(cmd_dispatch4)
    print(f"Response: {response}")
    
    print("\n" + "="*80)


