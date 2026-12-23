# -*- coding: utf-8 -*-
import sys
import errno
from pathlib import Path

project_root = Path(__file__).resolve().parent
venv_python = (project_root / ".venv64" / "Scripts" / "python.exe").resolve()
current_python = Path(sys.executable).resolve()
venv_prefix = Path(sys.prefix).resolve() if getattr(sys, "prefix", None) else None
is_frozen_app = bool(getattr(sys, "frozen", False)) or hasattr(sys, "_MEIPASS")

# Force the project to run with the bundled virtual environment for source
# execution. The system Python is incompatible with the pinned NumPy/PyTorch
# stack used by this app, but a packaged PyInstaller build is already running in
# its own isolated runtime and must not be blocked by the same check.
if not is_frozen_app and not (
    current_python == venv_python
    or (venv_prefix is not None and str(venv_prefix).lower().endswith(".venv64"))
):
    message = (
        "\nERROR: Wrong Python environment detected.\n"
        f"Current interpreter: {sys.executable}\n"
        f"Expected interpreter: {venv_python}\n\n"
        "Use one of these commands from the project root:\n"
        "  .\\.venv64\\Scripts\\python.exe .\\Inking_Detection_1.py\n"
        "  .\\.venv64\\Scripts\\Activate.ps1\n"
        "  python .\\Inking_Detection_1.py\n\n"
        "The global Python is using NumPy 2.x, which is incompatible with the\n"
        "PyTorch/Ultralytics stack in this project.\n"
    )
    print(message, file=sys.stderr)
    sys.exit(1)

import time
import os
import ctypes
import cv2
import torch
import json
import shutil
import logging
import re
import threading

class SafeFileHandler(logging.FileHandler):
    """Reopen invalid file streams without emitting logging's stderr traceback."""
    def emit(self, record):
        try:
            super().emit(record)
        except (OSError, ValueError):
            pass

    def handleError(self, record):
        # StreamHandler.emit handles write/flush errors internally by calling
        # handleError, so catching around super().emit() alone cannot suppress
        # the traceback. On Windows, stale file handles (especially on network
        # shares) can fail flush with EINVAL; clear the stream so the next emit
        # reopens the file instead of printing a logging-error traceback.
        error = sys.exc_info()[1]
        if isinstance(error, OSError) and error.errno == errno.EINVAL:
            stream = self.stream
            self.stream = None
            if stream is not None:
                try:
                    stream.close()
                except (OSError, ValueError):
                    pass
            return
        super().handleError(record)

logging.FileHandler = SafeFileHandler
import queue
import numpy as np
import math
import xml.etree.ElementTree as ET
from datetime import datetime  

import ContinueHotKey
import checkfront
import utils
from inkdot_distance_handler import EndLotCommand
try:
    import keyboard
except Exception:
    keyboard = None
    logging.warning("keyboard module not installed. Hotkey helper may be unavailable. Install with: pip install keyboard")
import gpu_monitor
import test_command_simulator

from PyQt5 import QtWidgets, QtCore, QtGui
from PyQt5.QtCore import Qt
from camera import CameraThread
from detection import Detector, classify_greyscale_coverage_state, classify_inspection_box_state
from test_command_simulator import TestCommandSimulator


class LoadingDialog(QtWidgets.QDialog):
    """Simple modal loading dialog with an indeterminate progress bar."""
    def __init__(self, parent=None, message: str = "Loading Inking Detection, please wait..."):
        super().__init__(parent)
        self.setWindowFlags(QtCore.Qt.Dialog | QtCore.Qt.FramelessWindowHint | QtCore.Qt.WindowStaysOnTopHint)
        self.setModal(True)
        self.setObjectName("LoadingDialog")
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        self._label = QtWidgets.QLabel(message)
        self._label.setAlignment(Qt.AlignCenter)
        self._label.setWordWrap(True)
        font = self._label.font()
        font.setPointSize(11)
        self._label.setFont(font)
        layout.addWidget(self._label)
        self._bar = QtWidgets.QProgressBar(self)
        self._bar.setRange(0, 0)  # indeterminate / busy
        self._bar.setFixedHeight(14)
        layout.addWidget(self._bar)
        self.setFixedSize(440, 124)

    def set_message(self, message: str):
        try:
            self._label.setText(str(message))
            QtWidgets.QApplication.processEvents()
        except Exception:
            pass

    def message(self):
        try:
            return str(self._label.text())
        except Exception:
            return ""

    def set_progress(self, pct: int | None, message: str | None = None):
        """Set determinate progress (0-100). If pct is None, set indeterminate busy state.

        Optionally update the message as well.
        """
        try:
            if message is not None:
                self._label.setText(str(message))
            if pct is None:
                self._bar.setRange(0, 0)
            else:
                v = max(0, min(100, int(pct)))
                self._bar.setRange(0, 100)
                self._bar.setValue(v)
            QtWidgets.QApplication.processEvents()
        except Exception:
            pass


class DraggableDialog(QtWidgets.QDialog):
    """Frameless dialog that can be dragged anywhere on screen."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self._drag_position = None
        self.setWindowFlags(QtCore.Qt.Dialog | QtCore.Qt.FramelessWindowHint | QtCore.Qt.WindowStaysOnTopHint)
        self.setModal(False)

    def mousePressEvent(self, event):
        if event.button() == QtCore.Qt.LeftButton:
            self._drag_position = event.globalPos() - self.frameGeometry().topLeft()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if event.buttons() & QtCore.Qt.LeftButton and self._drag_position is not None:
            self.move(event.globalPos() - self._drag_position)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._drag_position = None
        super().mouseReleaseEvent(event)

# ===== CMAP VISUALIZATION POPUP =====
class CMAPVisualizerWindow(QtWidgets.QMainWindow):
    """Popup window showing CMAP grid visualization with zoom controls and rulers."""
    
    def __init__(self, cmap_path: str, parent=None):
        super().__init__(parent)
        self.cmap_path = cmap_path
        self.setWindowTitle("CMAP Visualization")
        # Window flags: standard window + stays on top + taskbar button
        self.setWindowFlags(QtCore.Qt.Window | QtCore.Qt.WindowStaysOnTopHint)
        # Prefer project Designer.png as app icon when available
        try:
            icon_path = os.path.join(os.path.dirname(__file__), 'image', 'Designer.png')
            if os.path.exists(icon_path):
                self.setWindowIcon(QtGui.QIcon(icon_path))
            else:
                self.setWindowIcon(QtGui.QIcon())
        except Exception:
            self.setWindowIcon(QtGui.QIcon())
        self.grid_data = []  # List of row strings from generated cmap.xml
        self.original_grid_data = []  # List of row strings from original CMAP (Setup_CM)
        self.greyscale_values = {}  # Store {(col, row): (intensity_pct, coverage_pct)}
        self.load_cmap_data()
        self.load_original_cmap_data()  # Load original for comparison
        self.setup_ui()
        self.resize(1200, 800)
        self.setGeometry(100, 100, 1200, 800)
        self._fit_scheduled = False
    
    def showEvent(self, event):
        """Handle window show event - ensure taskbar visibility."""
        super().showEvent(event)
        self.raise_()
        self.activateWindow()
        logging.info('âœ… CMAP window shown')
    
    def changeEvent(self, event):
        """Handle window state changes (minimize/restore)."""
        if event.type() == QtCore.QEvent.WindowStateChange:
            if self.isMinimized():
                logging.info('âž¡ï¸ CMAP window minimized to taskbar')
            elif self.isMaximized():
                logging.info('â¬†ï¸ CMAP window maximized')
            else:
                logging.info('â¬…ï¸ CMAP window restored')
        super().changeEvent(event)
        
    def load_cmap_data(self):
        """Parse cmap.xml and extract row data."""
        try:
            import xml.etree.ElementTree as ET
            tree = ET.parse(self.cmap_path)
            root = tree.getroot()
            data_elem = root.find('.//data')
            if data_elem is not None:
                for row_elem in data_elem.findall('row'):
                    text = row_elem.text or ""
                    self.grid_data.append(text)
            logging.info(f'âœ… Loaded CMAP data: {len(self.grid_data)} rows')
        except Exception as e:
            logging.error(f'âŒ Failed to load CMAP data: {e}')
            self.grid_data = []
    
    def load_original_cmap_data(self):
        """Load original CMAP from Setup_CM for comparison."""
        try:
            control_map_name = getattr(self.parent(), '_wafer_control_map_name', None)
            # if UI shows a visual suffix like _IDC, strip it for Setup_CM lookup
            if control_map_name and str(control_map_name).upper().endswith('_IDC'):
                control_map_name_lookup = str(control_map_name)[:-4]
            else:
                control_map_name_lookup = control_map_name
            if str(control_map_name_lookup or '').strip().upper() == 'FET_BB83_AZ':
                control_map_name_lookup = 'FET_BB83'
            if not control_map_name:
                logging.debug("No control map name available for original CMAP")
                return
            
            # Build path to original CMAP: \\myse01ws2016\Setup_CM\{control_map_name_lookup}\cmap.xml
            original_cmap_path = f"\\\\myse01ws2016\\Setup_CM\\{control_map_name_lookup}\\cmap.xml"
            
            if not os.path.exists(original_cmap_path):
                logging.debug(f"Original CMAP not found at: {original_cmap_path}")
                return
            
            import xml.etree.ElementTree as ET
            tree = ET.parse(original_cmap_path)
            root = tree.getroot()
            data_elem = root.find('.//data')
            if data_elem is not None:
                for row_elem in data_elem.findall('row'):
                    text = row_elem.text or ""
                    self.original_grid_data.append(text)
            logging.info(f'âœ… Loaded original CMAP data: {len(self.original_grid_data)} rows from {original_cmap_path}')
        except Exception as e:
            logging.debug(f"Could not load original CMAP: {e}")
            self.original_grid_data = []
    
    def setup_ui(self):
        """Create the visualization UI with zoom controls, canvas and rulers."""
        central_widget = QtWidgets.QWidget()
        self.setCentralWidget(central_widget)
        main_layout = QtWidgets.QVBoxLayout(central_widget)
        main_layout.setContentsMargins(5, 5, 5, 5)
        main_layout.setSpacing(5)
        
        # === Toolbar with zoom controls ===
        toolbar = QtWidgets.QHBoxLayout()
        
        # Zoom out button
        zoom_out_btn = QtWidgets.QPushButton("Zoom -")
        zoom_out_btn.setMaximumWidth(50)
        zoom_out_btn.setToolTip("Zoom out (smaller cells)")
        toolbar.addWidget(zoom_out_btn)
        
        # Zoom label
        self.zoom_label = QtWidgets.QLabel("Zoom: 100%")
        self.zoom_label.setMinimumWidth(100)
        toolbar.addWidget(self.zoom_label)
        
        # Zoom in button
        zoom_in_btn = QtWidgets.QPushButton("Zoom +")
        zoom_in_btn.setMaximumWidth(50)
        zoom_in_btn.setToolTip("Zoom in (larger cells)")
        toolbar.addWidget(zoom_in_btn)
        
        # Reset zoom button
        reset_zoom_btn = QtWidgets.QPushButton("Reset")
        reset_zoom_btn.setMaximumWidth(70)
        reset_zoom_btn.setToolTip("Reset to default zoom")
        toolbar.addWidget(reset_zoom_btn)
        
        # Fit to window button
        fit_btn = QtWidgets.QPushButton("Fit")
        fit_btn.setMaximumWidth(70)
        fit_btn.setToolTip("Fit grid to window")
        toolbar.addWidget(fit_btn)
        
        toolbar.addStretch()
        main_layout.addLayout(toolbar)
        
        # === Scroll area for canvas (for large grids) ===
        scroll_area = QtWidgets.QScrollArea()
        scroll_area.setWidgetResizable(False)
        scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        scroll_area.setStyleSheet("QScrollArea { background-color: white; }")
        
        # Canvas for visualization
        self.canvas = CMAPCanvas(self.grid_data, original_grid_data=self.original_grid_data)
        self.canvas.greyscale_values = self.greyscale_values  # Share greyscale values reference
        self.canvas.setSizePolicy(QtWidgets.QSizePolicy.Fixed, QtWidgets.QSizePolicy.Fixed)
        self.canvas.resize(self.canvas.sizeHint())
        self.canvas.setMinimumSize(self.canvas.sizeHint())
        # Apply any previously tested positions from MainWindow
        if hasattr(self.parent(), '_tested_positions_cache'):
            cache = self.parent()._tested_positions_cache
            if cache:
                for pos in cache:
                    self.canvas.tested_positions.add(pos)
                logging.info(f"âœ… Applied {len(self.canvas.tested_positions)} cached tested positions to new CMAP window: {cache}")
                # Schedule a repaint for after the UI is fully initialized
                QtCore.QTimer.singleShot(100, self.canvas.update)
        scroll_area.setWidget(self.canvas)
        main_layout.addWidget(scroll_area)
        
        # Connect zoom buttons
        zoom_out_btn.clicked.connect(self._zoom_out)
        zoom_in_btn.clicked.connect(self._zoom_in)
        reset_zoom_btn.clicked.connect(self._reset_zoom)
        fit_btn.clicked.connect(self._fit_to_window)
        
        # Mouse wheel zoom support
        self.canvas.wheel_zoom_signal.connect(self._on_wheel_zoom)
        
        # Status bar
        status_bar = self.statusBar()
        num_cols = max(len(row) for row in self.grid_data) if self.grid_data else 0
        status_bar.showMessage(f"CMAP Grid: {len(self.grid_data)} rows Ã— {num_cols} cols")
    
    def _zoom_in(self):
        """Increase zoom level."""
        self.canvas.cell_size = min(50, self.canvas.cell_size + 2)
        self._update_zoom_label()
        self.canvas.resize(self.canvas.sizeHint())
        self.canvas.update()
    
    def _zoom_out(self):
        """Decrease zoom level."""
        self.canvas.cell_size = max(5, self.canvas.cell_size - 2)
        self._update_zoom_label()
        self.canvas.resize(self.canvas.sizeHint())
        self.canvas.update()
    
    def _reset_zoom(self):
        """Reset zoom to default (1 cell = 20 pixels)."""
        self.canvas.cell_size = 20
        self._update_zoom_label()
        self.canvas.resize(self.canvas.sizeHint())
        self.canvas.update()
    
    def _fit_to_window(self):
        """Auto-fit grid to window size (non-blocking)."""
        if not self.grid_data:
            return
        
        # Use deferred execution to avoid blocking
        QtCore.QTimer.singleShot(100, self._do_fit_to_window)
    
    def _do_fit_to_window(self):
        """Perform the actual fit calculation (deferred)."""
        try:
            if not self.grid_data:
                return
            
            num_cols = max(len(row) for row in self.grid_data)
            num_rows = len(self.grid_data)
            
            # Allow UI to update
            QtWidgets.QApplication.processEvents()
            
            # Get available space
            available_w = self.width() - self.canvas.ruler_width - 50
            available_h = self.height() - self.canvas.ruler_height - 120
            
            # Ensure positive dimensions
            if available_w <= 0 or available_h <= 0:
                logging.warning('âš ï¸ Invalid window dimensions for fit')
                return
            
            # Calculate optimal cell size
            cell_w = max(5, available_w // max(1, num_cols))
            cell_h = max(5, available_h // max(1, num_rows))
            optimal_size = min(cell_w, cell_h, 50)  # Cap at 50px
            
            # Apply new cell size
            self.canvas.cell_size = optimal_size
            self._update_zoom_label()
            self.canvas.resize(self.canvas.sizeHint())
            self.canvas.setMinimumSize(self.canvas.sizeHint())
            
            # Allow another UI update
            QtWidgets.QApplication.processEvents()
            
            # Trigger redraw
            self.canvas.update()
            
            logging.info(f'âœ… Auto-fit complete: cell_size={optimal_size}px, zoom={int((optimal_size/20.0)*100)}%')
        except Exception as e:
            logging.error(f'âŒ Auto-fit failed: {e}')
    
    def _on_wheel_zoom(self, delta: int):
        """Handle mouse wheel zoom."""
        if delta > 0:
            self._zoom_in()
        else:
            self._zoom_out()
    
    def _update_zoom_label(self):
        """Update zoom percentage label."""
        pct = int((self.canvas.cell_size / 20.0) * 100)
        self.zoom_label.setText(f"Zoom: {pct}%")


class CMAPCanvas(QtWidgets.QWidget):
    """Canvas widget for rendering CMAP grid with zoom and rulers."""
    
    wheel_zoom_signal = QtCore.pyqtSignal(int)  # delta for wheel zoom
    
    def __init__(self, grid_data: list, parent=None, original_grid_data: list = None):
        super().__init__(parent)
        self.grid_data = grid_data
        self.original_grid_data = original_grid_data or []  # Original CMAP for comparison
        self.cell_size = 20  # pixels per character
        self.ruler_width = 40
        self.ruler_height = 40
        self.setStyleSheet("background-color: white;")
        self.setFocusPolicy(QtCore.Qt.StrongFocus)
        self.setMouseTracking(True)
        
        # Blinking animation for red cells
        self.blink_state = True  # True = visible, False = hidden
        self.blink_timer = QtCore.QTimer()
        self.blink_timer.timeout.connect(self._on_blink_tick)
        self.blink_timer.start(500)  # Blink every 500ms
        
        # Track tested positions (row, col) that should be green
        self.tested_positions = set()
        
        # Track hidden cells from current INSP command - for marking visible boxes with 'T'
        self.hidden_cells_from_insp = set()  # Set of (col, row) tuples that are hidden
        self.current_insp_location = None  # e.g., "X9Y6"
        self.displayed_box_states = {}  # Track IDC video box result states for CMAP rendering
        self.greyscale_values = {}  # Store {(col, row): (intensity_pct, coverage_pct)}
        
        # Track INSP location B/P markers that changed to T
        self.insp_t_markers = set()  # Set of (col, row) tuples marked as T from INSP location
    
    def _on_blink_tick(self):
        """Toggle blink state and repaint."""
        self.blink_state = not self.blink_state
        self.update()  # Trigger repaint
    
    def mark_position_tested(self, row: int, col: int):
        """Mark a position as tested (will show green instead of blinking red).
        
        Note: Stores as (col, row) tuple for grid lookup.
        """
        if (col, row) not in self.tested_positions:
            self.tested_positions.add((col, row))
            logging.info(f"ðŸŸ¢ Canvas marked position ({col}, {row}) as tested. Total tested: {len(self.tested_positions)}")
            # Force immediate and aggressive repaint
            self.update()
            self.repaint()  # Synchronous repaint
            QtWidgets.QApplication.processEvents()  # Ensure paint event is processed immediately
        else:
            logging.debug(f"Position ({col}, {row}) already marked as tested")
    
    def clear_tested_positions(self):
        """Clear all tested positions."""
        self.tested_positions.clear()
        logging.info("ðŸ”´ Cleared all tested positions")
        self.update()
    
    def set_inspection_hidden_cells(self, hidden_cells: set, insp_location: str):
        """Set which cells are hidden for current inspection (for 'T' marking).
        
        Accumulates 'T' marks across multiple locations - previous marks remain.
        
        Args:
            hidden_cells: Set of (col, row) tuples that are displayed at this location
            insp_location: Current inspection location like "X9Y6"
        """
        # Accumulate new cells instead of replacing (keeps previous 'T' marks)
        self.hidden_cells_from_insp.update(hidden_cells) if hidden_cells else None
        self.current_insp_location = insp_location
        logging.info(f"ðŸŽ¯ CMAP canvas: Added {len(hidden_cells) if hidden_cells else 0} marked cells for {insp_location}. Total marked: {len(self.hidden_cells_from_insp)}")
        
        self.update()

    def set_inspection_box_states(self, box_states: dict):
        """Store current IDC video box result states for CMAP rendering."""
        if not isinstance(box_states, dict):
            return
        self.displayed_box_states.update(box_states)
        logging.info(f"ðŸŽ¯ CMAP canvas: updated {len(box_states)} IDC video box states (total={len(self.displayed_box_states)})")
        self.update()
    
    def set_greyscale_values(self, col: int, row: int, intensity_min_or_single, intensity_max: float = None, coverage_pct: float = None):
        """Update greyscale intensity and coverage values for a specific box position.
        
        Supports two calling formats:
        1. set_greyscale_values(col, row, intensity_min, intensity_max, coverage)
           - Shows: {65%-70%} C:92%
        2. set_greyscale_values(col, row, intensity, coverage)
           - Shows: {85%} C:92%
        
        Args:
            col: Column index (0-based)
            row: Row index (0-based)
            intensity_min_or_single: Intensity minimum (if intensity_max provided) or single intensity value
            intensity_max: Intensity maximum (optional)
            coverage_pct: Coverage percentage (optional if using format 1)
        """
        try:
            if intensity_max is not None and coverage_pct is not None:
                # Format 1: (min, max, coverage) - intensity range
                self.greyscale_values[(col, row)] = (intensity_min_or_single, intensity_max, coverage_pct)
                logging.debug(f"ðŸŽ¨ Updated greyscale for ({col},{row}): intensity={intensity_min_or_single:.1f}%-{intensity_max:.1f}%, coverage={coverage_pct:.1f}%")
            else:
                # Format 2: (intensity, coverage) - single intensity value
                self.greyscale_values[(col, row)] = (intensity_min_or_single, intensity_max)
                logging.debug(f"ðŸŽ¨ Updated greyscale for ({col},{row}): intensity={intensity_min_or_single:.1f}%, coverage={intensity_max:.1f}%")
            self.update()  # Trigger repaint to show new values
        except Exception as e:
            logging.debug(f"Error updating greyscale values: {e}")
    
    
    def get_cell_color_category(self, col: int, row: int) -> str:
        """Determine CMAP cell color category at (col, row).
        
        Returns: 'green', 'yellow', 'purple', 'cyan', 'grey', or 'unknown'
        
        Special case: T cells that came from X in original CMAP return 'yellow' 
        (indicating they should be hidden on video display)
        """
        if row < 0 or col < 0 or row >= len(self.grid_data):
            return 'unknown'
        
        row_data = self.grid_data[row]
        if col >= len(row_data):
            return 'unknown'
        
        is_tested = (col, row) in self.tested_positions
        char = row_data[col].upper()
        
        # If tested, it's green
        if is_tested:
            return 'green'
        
        # Get original character for comparison
        original_char = '.'
        if self.original_grid_data and row < len(self.original_grid_data):
            orig_row = self.original_grid_data[row]
            if col < len(orig_row):
                original_char = orig_row[col]
        
        if char == 'X':
            if original_char.upper() in {'.', 'X'}:
                return 'yellow'
            else:  # Original was T or another non-dot state
                return 'purple'
        elif char == 'T':
            # T cells that came from X in original should be YELLOW (hidden on video)
            if original_char.upper() == 'X':
                return 'yellow'
            else:
                return 'cyan'
        else:  # . or other
            return 'grey'

    def count_visible_pass_fail(self) -> tuple:
        """Count visible green/red cells in the current CMAP canvas state."""
        green_count = 0
        red_count = 0

        for row_idx, row_text in enumerate(self.grid_data):
            for col_idx, _ in enumerate(row_text):
                base_color = self.get_cell_color_category(col_idx, row_idx)
                box_state = self.displayed_box_states.get((col_idx, row_idx))

                # Fail overlay is displayed as red only when the underlying cell is not yellow.
                if str(box_state).lower() == 'fail' and base_color != 'yellow':
                    red_count += 1
                    continue

                # Pass overlay is displayed as green only when the underlying cell is not yellow.
                if str(box_state).lower() == 'pass' and base_color != 'yellow':
                    green_count += 1
                    continue

                # If no overlay applies, count the green tested cells.
                if base_color == 'green':
                    green_count += 1

        return green_count, red_count
    
    def is_cell_live(self, col: int, row: int) -> bool:
        """Check if a cell is a live/active test area (not grey dead zone).
        
        A cell is LIVE if in the ORIGINAL CMAP it's NOT a '.' (dot).
        Grey cells have '.' which means they're dead zones.
        
        Returns True if cell should be marked with 'T', False if it's a dead zone.
        """
        try:
            # Check ORIGINAL grid data to determine if cell is live or dead zone
            if not self.original_grid_data or row < 0 or col < 0:
                return True  # Keep mark if can't determine
            
            if row >= len(self.original_grid_data):
                return False  # Out of bounds = grey
            
            orig_row = self.original_grid_data[row]
            if col >= len(orig_row):
                return False  # Out of bounds = grey
            
            original_char = orig_row[col].upper()
            
            # If original character is '.', it's a grey dead zone - NOT live
            # If it's anything else (X, T, etc.), it's a live test area
            is_live = (original_char != '.')
            
            return is_live
            
        except Exception as e:
            logging.debug(f"Error checking if cell ({col},{row}) is live: {e}")
            return True  # Keep mark on error
    
    def wheelEvent(self, event):
        """Handle mouse wheel for zooming."""
        if event.angleDelta().y() > 0:
            self.wheel_zoom_signal.emit(1)  # Zoom in
        else:
            self.wheel_zoom_signal.emit(-1)  # Zoom out
        event.accept()
        
    def paintEvent(self, event):
        """Paint the grid with X (red), T (cyan), and . (light gray)."""
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.Antialiasing)
        
        if not self.grid_data:
            painter.drawText(50, 50, "No CMAP data loaded")
            return
        
        num_cols = max(len(row) for row in self.grid_data) if self.grid_data else 0
        num_rows = len(self.grid_data)
        
        # Draw horizontal ruler (top)
        self._draw_x_ruler(painter, num_cols)
        
        # Draw vertical ruler (left)
        self._draw_y_ruler(painter, num_rows)
        
        # Draw grid points
        self._draw_grid(painter, num_cols, num_rows)
        
        painter.end()
    
    def _draw_x_ruler(self, painter: QtGui.QPainter, num_cols: int):
        """Draw horizontal ruler with column indices."""
        start_x = self.ruler_width
        start_y = 0
        
        # Ruler background
        painter.fillRect(start_x, start_y, num_cols * self.cell_size, self.ruler_height, QtGui.QColor(240, 240, 240))
        painter.drawRect(start_x, start_y, num_cols * self.cell_size, self.ruler_height)
        
        # Draw tick marks and numbers
        painter.setPen(QtCore.Qt.black)
        font = painter.font()
        font.setPointSize(8)
        painter.setFont(font)
        
        for col in range(0, num_cols, max(1, num_cols // 10)):  # Show every ~10th mark
            x = start_x + col * self.cell_size + self.cell_size // 2
            painter.drawLine(int(x), int(start_y + self.ruler_height - 5), int(x), int(start_y + self.ruler_height))
            painter.drawText(int(x - 10), int(start_y + 5), 20, 15, QtCore.Qt.AlignCenter, str(col))
    
    def _draw_y_ruler(self, painter: QtGui.QPainter, num_rows: int):
        """Draw vertical ruler with row indices."""
        start_x = 0
        start_y = self.ruler_height
        
        # Ruler background
        painter.fillRect(start_x, start_y, self.ruler_width, num_rows * self.cell_size, QtGui.QColor(240, 240, 240))
        painter.drawRect(start_x, start_y, self.ruler_width, num_rows * self.cell_size)
        
        # Draw tick marks and numbers
        painter.setPen(QtCore.Qt.black)
        font = painter.font()
        font.setPointSize(8)
        painter.setFont(font)
        
        for row in range(0, num_rows, max(1, num_rows // 10)):  # Show every ~10th mark
            y = start_y + row * self.cell_size + self.cell_size // 2
            painter.drawLine(int(self.ruler_width - 5), int(y), int(self.ruler_width), int(y))
            painter.drawText(int(5), int(y - 10), 30, 20, QtCore.Qt.AlignCenter, str(row))
    
    def _draw_grid(self, painter: QtGui.QPainter, num_cols: int, num_rows: int):
        """Draw grid with color-coded points: X=red (movement), T=cyan (good/tested), .=light gray. 
        
        For X positions, compare with original CMAP:
        - If original is "." (dot): RED with blinking
        - If original is "X" or "T": PURPLE with blinking
        - If tested/passed: GREEN (no blink)
        
        INSP Command Enhancement:
        - Boxes NOT in hidden_cells_from_insp are marked with 'T' text overlay (trace marking)
        - This shows which boxes are visible/active after INSP command processing
        """
        offset_x = self.ruler_width
        offset_y = self.ruler_height
        
        # Log tested positions on first paint (avoid spam)
        if not hasattr(self, '_draw_grid_logged'):
            self._draw_grid_logged = True
            if self.tested_positions:
                logging.debug(f"ðŸŽ¨ Drawing grid with tested positions: {self.tested_positions}")
            if self.original_grid_data:
                logging.debug(f"ðŸŽ¨ Original CMAP available for comparison: {len(self.original_grid_data)} rows")
        
        green_count = 0
        yellow_count = 0
        purple_count = 0
        
        # Set up font for color labels
        label_font = painter.font()
        label_font.setPointSize(8)
        label_font.setBold(True)
        painter.setFont(label_font)
        painter.setPen(QtGui.QPen(QtGui.QColor(0, 0, 0), 1))  # Black text for labels
        
        for row_idx, row_text in enumerate(self.grid_data):
            for col_idx, char in enumerate(row_text):
                x = offset_x + col_idx * self.cell_size
                y = offset_y + row_idx * self.cell_size
                
                rect = QtCore.QRect(int(x), int(y), self.cell_size, self.cell_size)
                is_tested = (col_idx, row_idx) in self.tested_positions  # Format: (col, row)
                
                if char.upper() == 'X':
                    # X position - check original CMAP to determine color
                    original_char = '.'  # Default to dot if not available
                    if self.original_grid_data and row_idx < len(self.original_grid_data):
                        row_data = self.original_grid_data[row_idx]
                        if col_idx < len(row_data):
                            original_char = row_data[col_idx]
                    
                    # Determine color based on original
                    if is_tested:
                        # Tested X position: always GREEN
                        painter.fillRect(rect, QtGui.QColor(0, 200, 0))  # Green
                        green_count += 1
                        label = "GR"  # Green
                    elif original_char.upper() in {'.', 'X'}:
                        # Original was dot or original X: YELLOW with blinking
                        if self.blink_state:
                            painter.fillRect(rect, QtGui.QColor(255, 255, 0))  # Bright yellow
                        else:
                            painter.fillRect(rect, QtGui.QColor(255, 255, 150))  # Light yellow
                        yellow_count += 1
                        label = "Y"  # Yellow
                    else:  # Original was 'T' or another non-dot state
                        # Original was T: PURPLE with blinking
                        if self.blink_state:
                            painter.fillRect(rect, QtGui.QColor(200, 0, 200))  # Bright purple
                        else:
                            painter.fillRect(rect, QtGui.QColor(220, 100, 220))  # Light purple
                        purple_count += 1
                        label = "P"  # Purple
                    painter.drawRect(rect)
                
                elif char.upper() == 'T':
                    # T position - if original CMAP had X here, show yellow box
                    original_char = '.'
                    if self.original_grid_data and row_idx < len(self.original_grid_data):
                        row_data = self.original_grid_data[row_idx]
                        if col_idx < len(row_data):
                            original_char = row_data[col_idx]

                    if original_char.upper() == 'X':
                        painter.fillRect(rect, QtGui.QColor(255, 255, 0))
                        painter.drawRect(rect)
                    else:
                        painter.fillRect(rect, QtGui.QColor(0, 200, 255))
                        painter.drawRect(rect)
                else:
                    # Light gray for . and others (unchanged)
                    painter.fillRect(rect, QtGui.QColor(220, 220, 220))
                    painter.drawRect(rect)
                    label = "G"  # Grey
                
                # Apply IDC video result overlay if this cell has a displayed video box state
                box_state = self.displayed_box_states.get((col_idx, row_idx))
                if box_state and self.get_cell_color_category(col_idx, row_idx) != 'yellow':
                    overlay_color = None
                    if box_state == 'pass':
                        overlay_color = QtGui.QColor(0, 180, 0, 255)
                    elif box_state == 'fail':
                        # Use blue for fail/low-coverage to match video overlay (RGB)
                        overlay_color = QtGui.QColor(0, 0, 255, 255)
                    elif box_state == 'ignore':
                        overlay_color = QtGui.QColor(0, 0, 255, 220)
                    if overlay_color:
                        painter.fillRect(rect, overlay_color)
                        painter.setPen(QtGui.QPen(QtGui.QColor(0, 0, 0), 1))
                        painter.drawRect(rect)
                
                # Display greyscale intensity and coverage values as text on the box
                if (col_idx, row_idx) in self.greyscale_values:
                    try:
                        values = self.greyscale_values[(col_idx, row_idx)]
                        # Normalize to (int_min, int_max, coverage)
                        if isinstance(values, (list, tuple)) and len(values) >= 3 and values[2] is not None:
                            intensity_min, intensity_max, coverage_pct = values[0], values[1], values[2]
                            gs_text = f"{{{float(intensity_min):.0f}%-{float(intensity_max):.0f}%}} C:{float(coverage_pct):.0f}%"
                        elif isinstance(values, (list, tuple)) and len(values) >= 2:
                            intensity_pct = values[0]
                            coverage_pct = values[1] if len(values) > 1 else None
                            if coverage_pct is None:
                                gs_text = f"{{{float(intensity_pct):.0f}%}} C:--%"
                            else:
                                gs_text = f"{{{float(intensity_pct):.0f}%}} C:{float(coverage_pct):.0f}%"
                        else:
                            gs_text = str(values)

                        # Choose contrasting text color depending on box/background brightness
                        # Determine current background color for this box. Prefer overlay_color if present.
                        try:
                            # default to medium dark if not determinable
                            bg_qcolor = QtGui.QColor(40, 40, 40)
                            # Try to infer from previously-drawn overlay_color (if any)
                            if box_state and 'overlay_color' in locals() and overlay_color is not None:
                                # overlay_color is a QtGui.QColor
                                bg_qcolor = overlay_color
                            else:
                                # Attempt to pick based on label/filled color heuristics (reuse rect fill colors)
                                # If the rect was filled with bright colors earlier (yellow/cyan/light gray), pick black
                                # We approximate by checking the 'label' variable where available
                                if 'label' in locals() and label in {"Y", "G", "P", "GR", "T"}:
                                    # For yellow or light fills, use black
                                    if label in {"Y", "G"}:
                                        bg_qcolor = QtGui.QColor(255, 255, 0)
                                    elif label == "P":
                                        bg_qcolor = QtGui.QColor(200, 0, 200)
                                    else:
                                        bg_qcolor = QtGui.QColor(220, 220, 220)

                            r = bg_qcolor.red(); g = bg_qcolor.green(); b = bg_qcolor.blue()
                            luminance = 0.299 * r + 0.587 * g + 0.114 * b
                            text_color = QtGui.QColor(0, 0, 0) if luminance > 160 else QtGui.QColor(255, 255, 255)
                        except Exception:
                            text_color = QtGui.QColor(255, 255, 255)

                        # Set up font for greyscale text (smaller than color labels)
                        gs_font = painter.font()
                        gs_font.setPointSize(max(6, int(self.cell_size * 0.25)))
                        gs_font.setBold(False)
                        painter.setFont(gs_font)
                        painter.setPen(QtGui.QPen(text_color, 1))

                        # Draw text centered in the box
                        text_rect = QtCore.QRect(int(x) + 2, int(y) + 2, self.cell_size - 4, self.cell_size - 4)
                        painter.drawText(text_rect, QtCore.Qt.AlignCenter, gs_text)

                        # Reset font back to label font and pen
                        painter.setFont(label_font)
                        painter.setPen(QtGui.QPen(QtGui.QColor(0, 0, 0), 1))
                    except Exception:
                        logging.debug("Failed to draw greyscale text for cell (%d,%d)", col_idx, row_idx)
                
        if green_count > 0 or yellow_count > 0 or purple_count > 0:
            logging.debug(f"ðŸŸ¢ {green_count} green | ðŸŸ¡ {yellow_count} yellow | ðŸŸ£ {purple_count} purple cells")

    def _pixel_to_cell(self, pixel_x: int, pixel_y: int) -> tuple:
        """Convert pixel coordinates to grid cell coordinates (col, row)."""
        offset_x = self.ruler_width
        offset_y = self.ruler_height
        
        # Check if within grid bounds
        if pixel_x < offset_x or pixel_y < offset_y:
            return None, None
        
        col = (pixel_x - offset_x) // self.cell_size
        row = (pixel_y - offset_y) // self.cell_size
        
        # Validate bounds
        if row < 0 or col < 0 or row >= len(self.grid_data):
            return None, None
        
        if col >= len(self.grid_data[row]):
            return None, None
        
        return col, row
    
    def mousePressEvent(self, event):
        """Handle mouse click to show X,Y coordinates."""
        if event.button() == QtCore.Qt.LeftButton:
            col, row = self._pixel_to_cell(event.x(), event.y())
            if col is not None and row is not None:
                status_msg = f"X={col}, Y={row}"
                logging.info(f"ðŸ–±ï¸ Clicked: {status_msg}")
                
                # Update window title or status bar
                parent_window = self.parent()
                if parent_window and hasattr(parent_window, 'statusBar'):
                    try:
                        parent_window.statusBar().showMessage(status_msg, 3000)  # Show for 3 seconds
                    except Exception:
                        pass
                
                # Also show tooltip at cursor
                try:
                    global_pos = self.mapToGlobal(event.pos())
                    QtWidgets.QToolTip.showText(global_pos, status_msg)
                except Exception:
                    pass
    
    def mouseMoveEvent(self, event):
        """Handle mouse move to show current cell position in CMAP visualization."""
        col, row = self._pixel_to_cell(event.x(), event.y())
        
        # Only show tooltip if mouse is over a valid cell
        if col is not None and row is not None:
            try:
                # Show persistent tooltip at cursor (CMAP visualization only)
                global_pos = self.mapToGlobal(event.pos())
                QtWidgets.QToolTip.showText(global_pos, f"X={col}, Y={row}")
            except Exception:
                pass
        else:
            # Hide tooltip when not over grid
            QtWidgets.QToolTip.hideText()
    
    def sizeHint(self):
        """Return the recommended size based on grid dimensions."""
        if not self.grid_data:
            return QtCore.QSize(400, 300)
        num_cols = max(len(row) for row in self.grid_data)
        num_rows = len(self.grid_data)
        w = self.ruler_width + num_cols * self.cell_size + 20
        h = self.ruler_height + num_rows * self.cell_size + 20
        return QtCore.QSize(w, h)


# ===== CUSTOM RANGE SLIDER WIDGET =====
class SingleThresholdSlider(QtWidgets.QWidget):
    """Custom single-handle slider for greyscale coverage threshold (0-100 range).
    
    Emits a single value and changes color:
    - Blue if value is below threshold (bad coverage)
    - Green if value is above threshold (good coverage)
    """
    valueChanged = QtCore.pyqtSignal(int)  # Emits single value
    
    def __init__(self, threshold=50, parent=None):
        super().__init__(parent)
        self.value = 50
        self.threshold = threshold  # Value above which handle is green
        self.handle_rect = None
        self.dragging = False
        self._track_margin = 30
        self._handle_pick_radius = 12
        self.setMinimumHeight(24)
        self.setMouseTracking(True)
        self.setFocusPolicy(QtCore.Qt.StrongFocus)
        self.setStyleSheet("background: transparent;")

    def _track_rect(self):
        track_height = 5
        track_y = (self.height() - track_height) // 2
        return QtCore.QRect(self._track_margin, track_y, max(1, self.width() - (self._track_margin * 2)), track_height)

    def _value_to_x(self, value):
        tr = self._track_rect()
        effective_width = max(1, tr.width() - 1)
        return tr.left() + (float(value) / 100.0) * effective_width

    def _x_to_value(self, x):
        tr = self._track_rect()
        right_inclusive = tr.left() + max(1, tr.width() - 1)
        clamped_x = max(tr.left(), min(int(x), right_inclusive))
        ratio = (clamped_x - tr.left()) / max(1, (tr.width() - 1))
        return int(round(ratio * 100))

    def _set_cursor_for_pos(self, pos):
        handle_x = self._value_to_x(self.value)
        x = pos.x()
        if abs(x - handle_x) <= self._handle_pick_radius:
            self.setCursor(QtCore.Qt.SizeHorCursor)
        else:
            self.unsetCursor()
        
    def mousePressEvent(self, event):
        """Detect handle click or jump to clicked position."""
        if event.button() != QtCore.Qt.LeftButton:
            return

        handle_x = self._value_to_x(self.value)
        click_x = event.pos().x()

        if self.handle_rect and self.handle_rect.contains(event.pos()):
            self.dragging = True
        elif abs(click_x - handle_x) <= self._handle_pick_radius:
            self.dragging = True
        else:
            # Jump to clicked position
            self.value = self._x_to_value(click_x)
            self.valueChanged.emit(self.value)
            self.dragging = True
            self.update()

        if self.dragging:
            self.setCursor(QtCore.Qt.SizeHorCursor)
            
    def mouseMoveEvent(self, event):
        """Drag handle and update value."""
        if not self.dragging:
            self._set_cursor_for_pos(event.pos())
            return

        self.value = max(0, min(100, self._x_to_value(event.x())))
        self.valueChanged.emit(self.value)
        self.update()
        
    def mouseReleaseEvent(self, event):
        """Stop dragging."""
        self.dragging = False
        self._set_cursor_for_pos(event.pos())

    def leaveEvent(self, event):
        self.unsetCursor()
        super().leaveEvent(event)
        
    def paintEvent(self, event):
        """Draw single-handle slider with color-coded handle."""
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.Antialiasing)
        
        # Draw track background (gradient)
        track_rect = self._track_rect()
        track_y = track_rect.y()
        track_height = track_rect.height()
        
        gradient = QtGui.QLinearGradient(track_rect.left(), 0, track_rect.right(), 0)
        gradient.setColorAt(0, QtGui.QColor("#ffffff"))  # White
        gradient.setColorAt(1, QtGui.QColor("#000000"))  # Black
        painter.fillRect(track_rect, gradient)
        painter.drawRect(track_rect)
        
        # Determine handle color based on threshold
        handle_x = self._value_to_x(self.value)
        if self.value >= self.threshold:
            handle_color = QtGui.QColor("#4CAF50")  # Green for good coverage
            border_color = QtGui.QColor("#388E3C")
        else:
            handle_color = QtGui.QColor("#2196F3")  # Blue for poor coverage
            border_color = QtGui.QColor("#1976D2")
        
        # Draw handle
        handle_size = 12
        self.handle_rect = QtCore.QRect(int(handle_x - handle_size // 2), track_y - 4, handle_size, track_height + 8)
        painter.fillRect(self.handle_rect, handle_color)
        painter.setPen(QtGui.QPen(border_color, 2))
        painter.drawRect(self.handle_rect)
        
        painter.end()
        
    def set_value(self, val):
        """Set slider value programmatically."""
        self.value = max(0, min(100, val))
        self.update()

    def set_threshold(self, threshold):
        """Set the threshold value for color change."""
        self.threshold = max(0, min(100, threshold))
        self.update()


class DualRangeSlider(QtWidgets.QWidget):
    """Custom dual-handle range slider for 0-100 range."""
    rangeChanged = QtCore.pyqtSignal(int, int)  # Emits min, max values
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self.min_value = 30
        self.max_value = 70
        self.min_handle_rect = None
        self.max_handle_rect = None
        self.dragging_min = False
        self.dragging_max = False
        self.dragging_range = False
        self._drag_offset_value = 0
        self._track_margin = 30
        self._handle_pick_radius = 12
        self.setMinimumHeight(24)
        self.setMouseTracking(True)
        self.setFocusPolicy(QtCore.Qt.StrongFocus)
        self.setStyleSheet("background: transparent;")

    def _track_rect(self):
        track_height = 5
        track_y = (self.height() - track_height) // 2
        return QtCore.QRect(self._track_margin, track_y, max(1, self.width() - (self._track_margin * 2)), track_height)

    def _value_to_x(self, value):
        tr = self._track_rect()
        # Use width-1 so value=100 maps to the right-most pixel inside the track
        effective_width = max(1, tr.width() - 1)
        return tr.left() + (float(value) / 100.0) * effective_width

    def _x_to_value(self, x):
        tr = self._track_rect()
        right_inclusive = tr.left() + max(1, tr.width() - 1)
        clamped_x = max(tr.left(), min(int(x), right_inclusive))
        ratio = (clamped_x - tr.left()) / max(1, (tr.width() - 1))
        return int(round(ratio * 100))

    def _set_cursor_for_pos(self, pos):
        min_x = self._value_to_x(self.min_value)
        max_x = self._value_to_x(self.max_value)
        x = pos.x()
        if abs(x - min_x) <= self._handle_pick_radius or abs(x - max_x) <= self._handle_pick_radius:
            self.setCursor(QtCore.Qt.SizeHorCursor)
        elif min_x <= x <= max_x:
            self.setCursor(QtCore.Qt.OpenHandCursor)
        else:
            self.unsetCursor()
        
    def mousePressEvent(self, event):
        """Detect which handle/range is clicked."""
        if event.button() != QtCore.Qt.LeftButton:
            return

        min_x = self._value_to_x(self.min_value)
        max_x = self._value_to_x(self.max_value)
        click_x = event.pos().x()

        # Prioritize exact handle hit when available.
        if self.min_handle_rect and self.min_handle_rect.contains(event.pos()):
            self.dragging_min = True
        elif self.max_handle_rect and self.max_handle_rect.contains(event.pos()):
            self.dragging_max = True
        else:
            dist_min = abs(click_x - min_x)
            dist_max = abs(click_x - max_x)

            # Near handle => select nearest handle (flexible pick area).
            if dist_min <= self._handle_pick_radius or dist_max <= self._handle_pick_radius:
                self.dragging_min = (dist_min <= dist_max)
                self.dragging_max = not self.dragging_min
            # Clicked between handles => drag whole selected range.
            elif min_x < click_x < max_x:
                self.dragging_range = True
                self._drag_offset_value = self._x_to_value(click_x) - self.min_value
            # Outside range => jump nearest handle to click position and start drag.
            else:
                new_value = self._x_to_value(click_x)
                if dist_min <= dist_max:
                    self.min_value = min(new_value, self.max_value)
                    self.dragging_min = True
                else:
                    self.max_value = max(new_value, self.min_value)
                    self.dragging_max = True
                self.rangeChanged.emit(self.min_value, self.max_value)
                self.update()

        if self.dragging_range:
            self.setCursor(QtCore.Qt.ClosedHandCursor)
        elif self.dragging_min or self.dragging_max:
            self.setCursor(QtCore.Qt.SizeHorCursor)
            
    def mouseMoveEvent(self, event):
        """Drag handles and update values."""
        if not (self.dragging_min or self.dragging_max or self.dragging_range):
            self._set_cursor_for_pos(event.pos())
            return

        new_value = self._x_to_value(event.x())
        
        if self.dragging_min:
            # Allow min to go up to max+1 so they can be separated from same value
            self.min_value = max(0, min(new_value, self.max_value + 1))
            if self.min_value > self.max_value:
                self.max_value = self.min_value
        elif self.dragging_max:
            # Allow max to go down to min-1 so they can be separated from same value
            self.max_value = min(100, max(new_value, self.min_value - 1))
            if self.max_value < self.min_value:
                self.min_value = self.max_value
        elif self.dragging_range:
            span = self.max_value - self.min_value
            target_min = new_value - self._drag_offset_value
            target_min = max(0, min(target_min, 100 - span))
            self.min_value = target_min
            self.max_value = target_min + span
        
        self.rangeChanged.emit(self.min_value, self.max_value)
        self.update()
        
    def mouseReleaseEvent(self, event):
        """Stop dragging."""
        self.dragging_min = False
        self.dragging_max = False
        self.dragging_range = False
        self._set_cursor_for_pos(event.pos())

    def leaveEvent(self, event):
        self.unsetCursor()
        super().leaveEvent(event)
        
    def paintEvent(self, event):
        """Draw the range slider."""
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.Antialiasing)
        
        # Draw track background (gradient)
        track_rect = self._track_rect()
        track_y = track_rect.y()
        track_height = track_rect.height()
        
        gradient = QtGui.QLinearGradient(track_rect.left(), 0, track_rect.right(), 0)
        gradient.setColorAt(0, QtGui.QColor("#ffffff"))  # White
        gradient.setColorAt(1, QtGui.QColor("#000000"))  # Black
        painter.fillRect(track_rect, gradient)
        painter.drawRect(track_rect)
        
        # Draw active range (use conversion helpers to avoid off-by-one mismatch)
        min_x = self._value_to_x(self.min_value)
        max_x = self._value_to_x(self.max_value)
        active_rect = QtCore.QRect(int(min_x), track_y, max(1, int(max_x - min_x)), track_height)
        painter.fillRect(active_rect, QtGui.QColor("#2196F3"))  # Blue highlight
        
        # Draw min handle
        handle_size = 12
        min_x_center = min_x
        self.min_handle_rect = QtCore.QRect(int(min_x_center - handle_size // 2), track_y - 4, handle_size, track_height + 8)
        painter.fillRect(self.min_handle_rect, QtGui.QColor("#2196F3"))
        painter.setPen(QtGui.QPen(QtGui.QColor("#1976D2"), 2))
        painter.drawRect(self.min_handle_rect)
        
        # Draw max handle
        max_x_center = max_x
        self.max_handle_rect = QtCore.QRect(int(max_x_center - handle_size // 2), track_y - 4, handle_size, track_height + 8)
        painter.fillRect(self.max_handle_rect, QtGui.QColor("#2196F3"))
        painter.setPen(QtGui.QPen(QtGui.QColor("#1976D2"), 2))
        painter.drawRect(self.max_handle_rect)
        
        painter.end()
        
    def set_values(self, min_val, max_val):
        """Set slider values programmatically."""
        self.min_value = max(0, min(min_val, 100))
        self.max_value = max(0, min(max_val, 100))
        if self.min_value > self.max_value:
            self.min_value, self.max_value = self.max_value, self.min_value
        self.update()  # Trigger repaint to reflect new values
        self.update()

UNC_ROOT = r"\\myse02nfcifs\ISMF_InkDot\Data"
LOG_ROOT = r"\\myse02nfcifs\ISMF_InkDot\Log"

def _get_app_dir() -> str:
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))

def _to_tink_id(val: str) -> str:
    if not val:
        return ""
    s = str(val).strip()

    m_num = re.fullmatch(r"(\d{1,})", s)
    if m_num:
        return f"TINK{m_num.group(1)}".upper()

    if s.upper().startswith("TINK"):
        return s.upper()

    s2 = re.sub(r"[^\w\.-]+", "_", s).strip("_")
    return s2

def detect_tink_id() -> str:
    try:
        cfg_path = os.path.join(_get_app_dir(), "config.json")
        if os.path.exists(cfg_path):
            with open(cfg_path, "r", encoding="utf-8") as f:
                cfg = json.load(f)
            cfg_tid = _to_tink_id(cfg.get("tink_id", ""))
            if cfg_tid:
                return cfg_tid
    except Exception:
        pass

    argv = sys.argv[1:]
    for flag in ("--tink", "-t"):
        if flag in argv:
            try:
                idx = argv.index(flag)
                candidate = argv[idx + 1] if idx + 1 < len(argv) else ""
                tid = _to_tink_id(candidate)
                if tid:
                    return tid
            except Exception:
                pass

    env_tid = _to_tink_id(os.environ.get("TINK_ID", ""))
    if env_tid:
        return env_tid

    paths_to_scan = [__file__, os.getcwd()]
    for p in paths_to_scan:
        m = re.search(r"(TINK\d{1,})", p, re.IGNORECASE)
        if m:
            tid = m.group(1).upper()
            return tid

    return "TINK04"

TINK_ID = detect_tink_id()

APP_DIR = _get_app_dir()
CONFIG_FILE = os.path.join(APP_DIR, "config.json")


class RangeSlider(QtWidgets.QWidget):
    """A simple horizontal range slider with two handles.

    Emits `rangeChanged(int, int)` when the user changes the handles.
    """
    rangeChanged = QtCore.pyqtSignal(int, int)

    def __init__(self, parent=None, minimum=0, maximum=255, start_min=None, start_max=None):
        super().__init__(parent)
        self._min = int(minimum)
        self._max = int(maximum)
        self._low = int(start_min if start_min is not None else self._min)
        self._high = int(start_max if start_max is not None else self._max)
        self.setMinimumHeight(28)
        self.setMinimumWidth(220)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self._active_handle = None
        self._margin = 8

    def setRange(self, minimum, maximum):
        self._min = int(minimum)
        self._max = int(maximum)
        self.update()

    def setValues(self, low, high):
        self._low = max(self._min, int(low))
        self._high = min(self._max, int(high))
        self.update()

    def values(self):
        return (self._low, self._high)

    def paintEvent(self, ev):
        p = QtGui.QPainter(self)
        r = self.rect().adjusted(self._margin, 10, -self._margin, -10)
        # Draw groove
        groove_color = QtGui.QColor(200, 200, 200)
        p.setPen(QtCore.Qt.NoPen)
        p.setBrush(groove_color)
        p.drawRect(r)
        # Draw span
        w = r.width()
        if self._max > self._min:
            low_x = r.left() + int((self._low - self._min) / (self._max - self._min) * w)
            high_x = r.left() + int((self._high - self._min) / (self._max - self._min) * w)
        else:
            low_x = r.left()
            high_x = r.right()
        span_rect = QtCore.QRect(low_x, r.top(), max(4, high_x - low_x), r.height())
        p.setBrush(QtGui.QColor(100, 200, 150))
        p.drawRect(span_rect)
        # Draw handles
        handle_w = 14
        handle_color = QtGui.QColor(80, 80, 80)
        p.setBrush(handle_color)
        p.drawRect(low_x - handle_w // 2, r.top() - 4, handle_w, r.height() + 8)
        p.drawRect(high_x - handle_w // 2, r.top() - 4, handle_w, r.height() + 8)
    
    

    def mousePressEvent(self, ev):
        r = self.rect().adjusted(self._margin, 10, -self._margin, -10)
        w = r.width()
        if self._max > self._min:
            low_x = r.left() + int((self._low - self._min) / (self._max - self._min) * w)
            high_x = r.left() + int((self._high - self._min) / (self._max - self._min) * w)
        else:
            low_x = r.left()
            high_x = r.right()
        pos = ev.pos().x()
        # choose handle if within 20px, otherwise choose by side
        dist_low = abs(pos - low_x)
        dist_high = abs(pos - high_x)
        if dist_low <= 20 and dist_low <= dist_high:
            self._active_handle = 'low'
        elif dist_high <= 20 and dist_high < dist_low:
            self._active_handle = 'high'
        else:
            # if clicked left of center choose low, else high
            center = (low_x + high_x) // 2
            self._active_handle = 'low' if pos <= center else 'high'
        self._move_handle(pos)

    def mouseMoveEvent(self, ev):
        # provide hover cursor feedback near handles
        r = self.rect().adjusted(self._margin, 10, -self._margin, -10)
        w = r.width()
        if self._max > self._min:
            low_x = r.left() + int((self._low - self._min) / (self._max - self._min) * w)
            high_x = r.left() + int((self._high - self._min) / (self._max - self._min) * w)
        else:
            low_x = r.left()
            high_x = r.right()
        posx = ev.pos().x()
        if self._active_handle:
            self._move_handle(posx)
        else:
            if abs(posx - low_x) <= 20 or abs(posx - high_x) <= 20:
                self.setCursor(Qt.PointingHandCursor)
            else:
                self.unsetCursor()

    def mouseReleaseEvent(self, ev):
        self._active_handle = None

    def _move_handle(self, x):
        r = self.rect().adjusted(self._margin, 10, -self._margin, -10)
        w = r.width()
        rel = (x - r.left()) / max(1, w)
        val = int(self._min + rel * (self._max - self._min))
        if self._active_handle == 'low':
            val = max(self._min, min(val, self._high))
            if val != self._low:
                self._low = val
                self.rangeChanged.emit(self._low, self._high)
                self.update()
        elif self._active_handle == 'high':
            val = min(self._max, max(val, self._low))
            if val != self._high:
                self._high = val
                self.rangeChanged.emit(self._low, self._high)
                self.update()


class ToggleSwitch(QtWidgets.QCheckBox):
    """A simple grey toggle switch with white sliding knob.

    No text insideâ€”labels are placed externally in the layout.
    """
    def __init__(self, parent=None, width=56, height=28):
        super().__init__(parent)
        self.setChecked(False)
        self._width = width
        self._height = height
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QtWidgets.QSizePolicy.Fixed, QtWidgets.QSizePolicy.Fixed)

    def sizeHint(self):
        return QtCore.QSize(self._width, self._height)

    def mousePressEvent(self, event):
        """Toggle state on any click within the toggle."""
        self.setChecked(not self.isChecked())

    def paintEvent(self, event):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        w = self.width()
        h = self.height()
        
        # Colors - always grey background
        bg_color = QtGui.QColor(180, 180, 180)    # Grey
        knob_color = QtGui.QColor(255, 255, 255)  # White knob
        disabled_color = QtGui.QColor(150, 150, 150)

        # Background
        rect = QtCore.QRectF(0.5, 0.5, w - 1, h - 1)
        radius = h / 2.0
        if not self.isEnabled():
            p.setBrush(disabled_color)
        else:
            p.setBrush(bg_color)
        p.setPen(QtCore.Qt.NoPen)
        p.drawRoundedRect(rect, radius, radius)

        # Knob
        margin = max(2, int(h * 0.08))
        knob_d = h - margin * 2
        if self.isChecked():
            knob_x = w - margin - knob_d
        else:
            knob_x = margin
        knob_rect = QtCore.QRectF(knob_x, margin, knob_d, knob_d)
        p.setBrush(knob_color)
        p.drawEllipse(knob_rect)
        p.end()


def _default_config_for(tink_id: str) -> dict:
    logs_dir = os.path.join(LOG_ROOT, tink_id)
    os.makedirs(logs_dir, exist_ok=True)

    return {
        # ============================================================================
        # GLOBAL CONFIG (shared by all inspection modes)
        # ============================================================================
        "tink_id": tink_id,
        "current_inspection_mode": "Die Count",  # Default inspection mode: "IDI" or "Die Count"
        "paths": {
            "root_data_dir": UNC_ROOT,
            "tink_dir": os.path.join(UNC_ROOT, "{tink_id}"),
            "logs_dir": os.path.join(LOG_ROOT, "{tink_id}")
        },
        "paths_by_mode": {
            "IDI": {
                "root_data_dir": UNC_ROOT,
                "tink_dir": os.path.join(UNC_ROOT, "{tink_id}"),
                "logs_dir": os.path.join(LOG_ROOT, "{tink_id}")
            },
            "Die Count": {
                "root_data_dir": r"\\myse02nfcifs\ISMF_InkDot\IDC\Data",
                "tink_dir": r"\\myse02nfcifs\ISMF_InkDot\IDC\Data\{tink_id}",
                "logs_dir": os.path.join(LOG_ROOT, "{tink_id}")
            }
        },
        # Control map source/output settings for IDC cmap regeneration
        "control_map": {
            "ori_cmap": r"\\myse01ws2016\Setup_CM",
            "new_cmap": r"\\myse01ws2016\Setup_CM"
        },
        "logging": {"level": "INFO"},
        "camera_by_mode": {
            "Die Count": {"index": 0, "width": 854, "height": 480, "fps": 0, "backend": "opencv"}
        },
        "mapper": {"title_re": r"Mapper.NET.*", "dialog_re": r"Prober.*"},
        "ui": {
            "continue_countdown_seconds": 2,
            "fill_label": False,
            "expand_password": "111222333"
        },
        "network": {
            "enable_server": True,
            "host": "127.0.0.1",
            "port": 4000,
            "heartbeat_interval": 600.0,
            "inactivity_disconnect_timeout_seconds": 900,
            "protocol": {
                "field_separator": " ",
                "assignment": "=",
                "line_ending": "\n",
                "receive": {
                    "default_fields": ["CMD", "MID", "TID", "INST_NAME"],
                    "commands": {
                        "START_LOT": ["CMD", "MID", "TID", "CONTROL_MAP_NAME", "DEVICE_NAME", "LOT_NAME", "INST_NAME"],
                        "START_WAFER": ["CMD", "MID", "TID", "WAFER_ID", "INST_NAME"],
                        "INSP_TEST": ["CMD", "MID", "TID", "POS", "INST_NAME"],
                        "INSP_SKIP": ["CMD", "MID", "TID", "POS", "INST_NAME"],
                        "END_LOT": ["CMD", "MID", "TID", "LOT_NAME", "INST_NAME"],
                        "INKDOT_DISTANCE": ["CMD", "MID", "TID", "CONTROL_MAP_NAME", "DEVICE_NAME", "LOT_NAME", "WAFER_ID", "POS", "INST_NAME"]
                    }
                },
                "response": {
                    "default_fields": ["CMD", "MID", "TID", "INST_NAME", "ECD", "ETX"],
                    "commands": {
                        "START_LOT": ["CMD", "MID", "TID", "DEVICE_NAME", "LOT_NAME", "INST_NAME", "ECD", "ETX"],
                        "START_WAFER": ["CMD", "MID", "TID", "WAFER_ID", "INST_NAME", "ECD", "ETX"],
                        "INSP_TEST": ["CMD", "MID", "TID", "POS", "INST_NAME", "ECD", "ETX", "RESULT"],
                        "INSP_SKIP": ["CMD", "MID", "TID", "POS", "INST_NAME", "ECD", "ETX", "RESULT"],
                        "END_LOT": ["CMD", "MID", "TID", "LOT_NAME", "INST_NAME", "ECD", "ETX"],
                        "INKDOT_DISTANCE": ["CMD", "MID", "TID", "INST_NAME", "ECD", "ETX", "RESULT"]
                    },
                    "unknown_command": ["CMD", "MID", "TID", "INST_NAME", "ECD", "ETX"]
                }
            }
        },
        "command_codes": {
            "START_LOT": {"ecd": {"success": 0, "invalid_parameter": 1}, "etx": {"success": 0}},
            "START_WAFER": {"ecd": {"success": 0, "invalid_parameter": 1}, "etx": {"success": 0, "model_unloaded": 1, "blurry_image": 2, "refs_not_drawn": 3}},
            "INSP_TEST": {"ecd": {"success": 0, "invalid_parameter": 1}, "etx": {"ok": 0, "model_unloaded": 1, "blurry_image": 2, "refs_not_drawn": 3, "small_defect": 4, "offset_detected": 5, "bad_shape": 6}},
            "INSP_SKIP": {"ecd": {"success": 0, "invalid_parameter": 1}, "etx": {"ok": 0, "model_unloaded": 1, "blurry_image": 2, "refs_not_drawn": 3}},
            "END_LOT": {"ecd": {"success": 0, "invalid_parameter": 1}, "etx": {"success": 0, "failure_to_clear": 1}},
            "INKDOT_DISTANCE": {"ecd": {"success": 0, "unsupported_command": 99}, "etx": {"ok": 0}}
        },

        # Timeouts and durations for network/command operations (seconds)
        "timeouts": {
            # Maximum seconds to wait for END_LOT cleanup before forcing ACK
            "end_lot_cleanup_seconds": 10
        },

        # UI-detection defaults (global; can be overridden by mode-specific detection settings)
        "detection_controls": {
            "ink_conf_pct": 38.0,
            "shape_conf_pct": 85.0,
            "area_pct": 0.0,
            "blur_variance": 0.0,
            "detect_shape": True,
            "detect_small": True,
            "detect_intersect": True,
            "detect_missing": True,
            "show_grid_refs": True,
            "force_pass_mode": False
        },

        # ============================================================================
        # IDI MODE CONFIG
        # ============================================================================
        # Full model-based detection with all ETX codes and shape analysis
        "IDI_MODE": {
            "detection": {
                "iou_nms_threshold": 0.10,
                "blur_variance_threshold": 0,
                # Greyscale / Missing detection defaults (percentages and seconds)
                "greyscale_intensity_min_pct": 70,
                "greyscale_intensity_max_pct": 100,
                "greyscale_coverage_fail_min_pct": 0.0,
                "greyscale_coverage_fail_max_pct": 50.0,
                "enable_greyscale_detection": True,
                "missing_detection_response_delay_sec": 0.1,
                "inference_detection_response_delay_sec": 0.1,
                "ignore_shape_violations_by_control_map": {"AD77": 5},
                # Ref1 label margin as percentage of box height (0-100)
                "ref1_label_margin_pct": 10.0
            },
            "enabled_etx_codes": {
                "global": {"success": True, "ok": True, "failure_to_clear": True, "model_unloaded": True, "blurry_image": True, "refs_not_drawn": True, "small_defect": True, "offset_detected": True, "bad_shape": True, "unsupported_command": True},
                "START_LOT": {"success": True},
                "START_WAFER": {"success": True, "model_unloaded": True, "blurry_image": True, "refs_not_drawn": True},
                "INSP_TEST": {"ok": True, "model_unloaded": True, "blurry_image": True, "refs_not_drawn": True, "small_defect": True, "offset_detected": True, "bad_shape": True, "missing_ink": True},
                "INSP_SKIP": {"ok": True, "model_unloaded": True, "blurry_image": True, "refs_not_drawn": True, "missing_ink": True},
                "END_LOT": {"success": True, "failure_to_clear": True},
                "INKDOT_DISTANCE": {"ok": True}
            }
        },

        # ============================================================================
        # DIE COUNT MODE CONFIG
        # ============================================================================
        # Lightweight counting mode without model; only blurry_image, refs_not_drawn, missing_ink
        "DIE_COUNT_MODE": {
            "detection": {
                "iou_nms_threshold": 0.10,
                "blur_variance_threshold": 0,
                # Mirror greyscale defaults for die-count mode so UI/config behaves consistently
                "greyscale_intensity_min_pct": 70,
                "greyscale_intensity_max_pct": 100,
                "greyscale_coverage_fail_min_pct": 0.0,
                "greyscale_coverage_fail_max_pct": 50.0,
                "enable_greyscale_detection": True,
                "missing_detection_response_delay_sec": 0.1,
                # Ref1 label margin as percentage of box height (0-100)
                "ref1_label_margin_pct": 10.0
            },
            "enabled_etx_codes": {
                "global": {"success": False, "ok": False, "failure_to_clear": False, "model_unloaded": False, "blurry_image": True, "refs_not_drawn": True, "small_defect": False, "offset_detected": False, "bad_shape": False, "unsupported_command": False},
                "START_LOT": {"success": False},
                "START_WAFER": {"success": False, "model_unloaded": False, "blurry_image": True, "refs_not_drawn": True},
                "INSP_TEST": {"ok": False, "model_unloaded": False, "blurry_image": True, "refs_not_drawn": False, "small_defect": False, "offset_detected": False, "bad_shape": False, "missing_ink": True},
                "INSP_SKIP": {"ok": False, "model_unloaded": False, "blurry_image": True, "refs_not_drawn": False, "missing_ink": True},
                "END_LOT": {"success": False, "failure_to_clear": False},
                "INKDOT_DISTANCE": {"ok": False}
            }
        }
    }

def _deep_fill(dst: dict, src: dict) -> bool:
    changed = False
    for k, v in src.items():
        if k not in dst:
            dst[k] = v
            changed = True
        else:
            if isinstance(v, dict) and isinstance(dst[k], dict):
                changed |= _deep_fill(dst[k], v)
    return changed

def _expand_vars_and_user(path: str) -> str:
    if not isinstance(path, str):
        return path
    try:
        path = os.path.expandvars(os.path.expanduser(path))
        path = os.path.normpath(path)
    except Exception:
        pass
    return path

def _apply_placeholders(s: str, placeholders: dict) -> str:
    if not isinstance(s, str):
        return s
    try:
        return s.format(**placeholders)
    except Exception:
        return s

def _resolve_paths_from_config(cfg: dict, tink_id: str, app_dir: str) -> dict:
    placeholders = {
        "tink_id": tink_id,
        "TINK_ID": tink_id,
        "app_dir": app_dir,
        "APP_DIR": app_dir,
    }

    paths = cfg.get("paths", {}) if isinstance(cfg.get("paths"), dict) else {}
    paths_by_mode = cfg.get("paths_by_mode", {}) if isinstance(cfg.get("paths_by_mode"), dict) else {}

    # Allow Die Count mode to use separate data/log folders under the UNC root
    mode = (cfg.get('current_inspection_mode') or '').strip()
    try:
        is_die_count_mode = mode.lower() == 'die count'
    except Exception:
        is_die_count_mode = False

    if is_die_count_mode:
        default_root = r"\\myse02nfcifs\ISMF_InkDot\IDC\Data"
        default_logs = r"\\myse02nfcifs\ISMF_InkDot\IDC\Log"
        mode_key = "Die Count"
    else:
        default_root = UNC_ROOT
        default_logs = LOG_ROOT
        mode_key = "IDI"

    mode_paths = paths_by_mode.get(mode_key, {}) if isinstance(paths_by_mode.get(mode_key, {}), dict) else {}

    root_data_dir_raw = mode_paths.get("root_data_dir", paths.get("root_data_dir", default_root))
    tink_dir_raw = mode_paths.get("tink_dir", paths.get("tink_dir", os.path.join(root_data_dir_raw, "{tink_id}")))
    if mode_key == "Die Count":
        # Force shared log directory for both IDI and Die Count modes.
        logs_dir_raw = paths.get("logs_dir", os.path.join(LOG_ROOT, "{tink_id}"))
    else:
        logs_dir_raw = mode_paths.get("logs_dir", paths.get("logs_dir", os.path.join(default_logs, "{tink_id}")))

    root_data_dir = _expand_vars_and_user(_apply_placeholders(root_data_dir_raw, placeholders))
    placeholders.update({"root_data_dir": root_data_dir})

    tink_dir = _expand_vars_and_user(_apply_placeholders(tink_dir_raw, placeholders))
    logs_dir = _expand_vars_and_user(_apply_placeholders(logs_dir_raw, placeholders))

    log_cfg = cfg.get("logging", {}) if isinstance(cfg.get("logging"), dict) else {}
    log_level = (log_cfg.get("level") or "INFO").upper()

    def _rel_to_app_if_needed(p: str) -> str:
        if not p:
            return p
        if not os.path.isabs(p):
            return os.path.normpath(os.path.join(app_dir, p))
        return p

    root_data_dir = _rel_to_app_if_needed(root_data_dir)
    tink_dir = _rel_to_app_if_needed(tink_dir)
    logs_dir = _rel_to_app_if_needed(logs_dir)

    return {
        "root_data_dir": root_data_dir,
        "tink_dir": tink_dir,
        "logs_dir": logs_dir,
        "log_level": log_level
    }

if not os.path.exists(CONFIG_FILE):
    os.makedirs(APP_DIR, exist_ok=True)
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(_default_config_for(TINK_ID), f, indent=4)

with open(CONFIG_FILE, "r", encoding="utf-8") as f:
    config = json.load(f)

DETECTION_CFG = config.get("detection", {})
IOU_NMS_THRESHOLD = float(DETECTION_CFG.get("iou_nms_threshold", 0.45))

changed = _deep_fill(config, _default_config_for(TINK_ID))

# Remove legacy duplicate key; replaced by mode-specific
# `missing_detection_response_delay_sec`.
try:
    if isinstance(config.get("detection"), dict):
        _legacy_missing_delay = config["detection"].pop("period_of_missing_inspection", None)
        if _legacy_missing_delay is not None:
            changed = True
except Exception:
    pass

# Read greyscale / missing detection defaults from config (fall back to neutral, mode-independent values - NOT IDI-biased)
# NOTE: These are ONLY fallbacks if mode-specific config is missing. Always prefer mode-specific values.
_idi_det_cfg = (config.get("IDI_MODE") or {}).get("detection", {}) if isinstance(config.get("IDI_MODE"), dict) else {}
_die_det_cfg = (config.get("DIE_COUNT_MODE") or {}).get("detection", {}) if isinstance(config.get("DIE_COUNT_MODE"), dict) else {}

# Use neutral defaults that don't favor either mode (no IDI-first fallback chain)
GREYSCALE_INTENSITY_MIN_DEFAULT = 60  # Neutral midpoint, not IDI-biased
GREYSCALE_INTENSITY_MAX_DEFAULT = 100  # Safe upper bound for both modes
GREYSCALE_COVERAGE_FAIL_MIN_DEFAULT = 0.0  # Neutral zero
GREYSCALE_COVERAGE_FAIL_MAX_DEFAULT = 50.0  # Default coverage threshold
GREYSCALE_COVERAGE_DEFAULT = 50.0  # Consistent with default coverage threshold

# Missing detection delays: mode-specific defaults from config (editable after compile via config.json)
MISSING_DETECTION_RESPONSE_DELAY_IDI = float(_idi_det_cfg.get("missing_detection_response_delay_sec", 0.1))
MISSING_DETECTION_RESPONSE_DELAY_DIE_COUNT = float(_die_det_cfg.get("missing_detection_response_delay_sec", 0.1))
# NOTE: INFERENCE_DETECTION_RESPONSE_DELAY is IDI-only; don't read globally for Die Count contamination
INFERENCE_DETECTION_RESPONSE_DELAY = float(_idi_det_cfg.get("inference_detection_response_delay_sec", 0.1))

# Read UI detection controls from config
_ui_det_cfg = config.get("detection_controls", {}) if isinstance(config.get("detection_controls"), dict) else {}
INK_CONF_DEFAULT = float(_ui_det_cfg.get("ink_conf_pct", 38.0))
SHAPE_CONF_DEFAULT = float(_ui_det_cfg.get("shape_conf_pct", 85.0))
AREA_PCT_DEFAULT = float(_ui_det_cfg.get("area_pct", 0.0))
BLUR_VARIANCE_DEFAULT = float(_ui_det_cfg.get("blur_variance", config.get("detection", {}).get("blur_variance_threshold", 0.0)))
DETECT_SHAPE_DEFAULT = bool(_ui_det_cfg.get("detect_shape", True))
DETECT_SMALL_DEFAULT = bool(_ui_det_cfg.get("detect_small", True))
DETECT_INTERSECT_DEFAULT = bool(_ui_det_cfg.get("detect_intersect", True))
DETECT_MISSING_DEFAULT = bool(_ui_det_cfg.get("detect_missing", True))
SMALL_MIN_DEFAULT = float(_ui_det_cfg.get("small_min_pct", 2.0))
SMALL_MAX_DEFAULT = float(_ui_det_cfg.get("small_max_pct", 7.0))


UI_CFG = config.get("ui", {})

CONTINUE_COUNTDOWN_SECONDS = int(UI_CFG.get("continue_countdown_seconds", 2))
FILL_LABEL = bool(UI_CFG.get("fill_label", False))

cfg_tid = _to_tink_id(config.get("tink_id", "")) or TINK_ID
if config.get("tink_id") != cfg_tid:
    config["tink_id"] = cfg_tid
    changed = True

RESOLVED = _resolve_paths_from_config(config, cfg_tid, APP_DIR)


try:
    os.makedirs(RESOLVED["tink_dir"], exist_ok=True)
    os.makedirs(RESOLVED["logs_dir"], exist_ok=True)
except Exception:
    local_logs = os.path.join(APP_DIR, "logs", cfg_tid)
    os.makedirs(local_logs, exist_ok=True)
    RESOLVED["logs_dir"] = local_logs

if changed:
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=4)

TINK_ID = cfg_tid
DATA_TINK_DIR = RESOLVED["tink_dir"]
LOG_DIR = RESOLVED["logs_dir"]

ALLOWED_LOG_TOKENS = [
    "ðŸ“‹ Detection Controls State",
    "[LOT_SUMMARY_API]",
    "[COMMAND_RECEIVE]",
    "[COMMAND_RECEIVED]",
    "[RESPONSE_SENT]",
    "[RESPONSE_SENT_TO_MAPPER]",
    "[MODE_CHANGE]",
    "[THRESHOLD_UPDATE]",
    "ðŸ”˜ Mode toggled",
    "ðŸ”˜ Mode change confirmed"
]

class AllowedConsoleFilter(logging.Filter):
    def filter(self, record):
        if record.levelno >= logging.WARNING:
            return True
        if record.levelno != logging.INFO:
            return False
        msg = record.getMessage()
        return any(token in msg for token in ALLOWED_LOG_TOKENS)

# Logging initialized at session start (no global file handler)
formatter = logging.Formatter("%(asctime)s - %(levelname)s - %(message)s")
root_logger = logging.getLogger()
root_logger.setLevel(getattr(logging, RESOLVED["log_level"], logging.INFO))

# Remove any existing console/file handlers to avoid duplicate output
for h in list(root_logger.handlers):
    try:
        # Remove file handlers
        if isinstance(h, logging.FileHandler):
            root_logger.removeHandler(h)
            continue
        # Remove stream handlers that write to stdout (prevents duplicate console lines)
        if isinstance(h, logging.StreamHandler) and getattr(h, "stream", None) is sys.stdout:
            root_logger.removeHandler(h)
    except Exception:
        pass

# Use a single filtered console handler; file handlers will be added per-session
file_handler = logging.StreamHandler(sys.stdout)
file_handler.setLevel(root_logger.level)
file_handler.setFormatter(formatter)
file_handler.addFilter(AllowedConsoleFilter())
root_logger.addHandler(file_handler)

class DailyLogFilter(logging.Filter):
    def filter(self, record):
        if record.levelno >= logging.WARNING:
            return True
        if record.levelno != logging.INFO:
            return False
        msg = record.getMessage()
        allowed_tokens = [
            "ðŸ”€ Startup inspection mode",
            "[LOT_SUMMARY_API]",
            "[MODE_STARTUP]",
            "[MODE_CHANGE]",
            "ðŸ“‹ Detection Controls State",
            "[THRESHOLD_UPDATE]",
            "[COMMAND_RECEIVE]",
            "[RESPONSE_SENT]",
            "[RESPONSE_SENT_TO_MAPPER]"
        ]
        return any(token in msg for token in allowed_tokens)

# Add a single daily log file in the shared Log directory.
try:
    os.makedirs(LOG_DIR, exist_ok=True)
    log_date = datetime.now().strftime("%Y%m%d")
    daily_log_path = os.path.join(LOG_DIR, f"{log_date}.log")
    daily_file_handler = logging.FileHandler(daily_log_path, encoding="utf-8")
    daily_file_handler.setLevel(root_logger.level)
    daily_file_handler.setFormatter(formatter)
    daily_file_handler.addFilter(DailyLogFilter())
    root_logger.addHandler(daily_file_handler)
    logging.getLogger(__name__).debug(f"Daily log file handler initialized: {daily_log_path}")
except Exception as e:
    logging.warning(f"Failed to initialize daily log file at {LOG_DIR}: {e}")

logger = logging.getLogger(__name__)
# NOTE: move verbose startup logs and runtime thread starts into __main__
# so importing this module from other modules does not re-run application
# startup side-effects (previously caused duplicate "Application started" logs).

try:
    from pywinauto.application import Application
except ImportError:
    Application = None
    logger.warning("pywinauto not installed. Mapper.NET automation may be limited. Install with: pip install pywinauto")

try:
    import pyautogui
except (ImportError, ModuleNotFoundError):
    pyautogui = None
    logger.warning("pyautogui not installed. Hotkey fallback may be unavailable. Install with: pip install pyautogui")

try:
    logger.info(f"Python Version: {sys.version.split()[0]}")
    from PyQt5 import QtCore as _qtcore_
    logger.info(f"PyQt Version: {_qtcore_.PYQT_VERSION_STR}")
    logger.info(f"Torch Version: {torch.__version__}")
except Exception:
    pass

_P_COOLDOWN = 0.4
_last_p_time = 0


def _coerce_to_str(value):
    if value is None:
        return ""
    if isinstance(value, (set, list, tuple)):
        for v in value:
            if v:
                return str(v).strip()
        return ""
    if isinstance(value, dict):
        for k in ("title", "name", "window_title"):
            if k in value and value[k]:
                return str(value[k]).strip()
        return str(value).strip()
    return str(value).strip()

def _is_app_or_mapper(fg_title: str) -> bool:
    if not fg_title:
        return False
    s = str(fg_title).strip()
    if "Inking_Detection_System_" in s or "Die_Count_System_" in s:
        return True
    if "Live Stream Fullscreen" in s:
        return True
    if "Image Snapped" in s:
        return True
    if s.startswith("Mapper.NET"):
        return True
    return False

def start_instant_mapper_p():
    # Require at least one method to send a key: either (pywinauto + keyboard) or pyautogui alone.
    title_re = config.get("mapper", {}).get("title_re", None)
    if not title_re:
        logging.debug("start_instant_mapper_p: mapper title_re not configured")
        return

    if Application is None and pyautogui is None:
        logging.warning("âš ï¸ Neither pywinauto nor pyautogui available; Mapper.NET automation disabled. Install with: pip install pywinauto pyautogui")
        return

    if keyboard is None and pyautogui is None:
        logging.warning("âš ï¸ Neither keyboard nor pyautogui available; cannot send hotkeys. Install with: pip install keyboard pyautogui")
        return

    last_p_time = 0
    P_COOLDOWN = 0.4

    def send_p_to_mapper_local():
        # Preferred: use pywinauto to focus the Mapper window, then send with keyboard if available.
        try:
            if Application is not None:
                try:
                    app = Application(backend="uia").connect(title_re=title_re, timeout=0.3)
                    dlg = app.window(title_re=title_re)
                    dlg.set_focus()
                except Exception:
                    # Focus failed, but we can still try to send keys via pyautogui or keyboard
                    logging.debug("pywinauto: could not focus Mapper window; continuing to key send attempts")

            # Send 'p' using the best available method
            if keyboard is not None:
                try:
                    keyboard.send("p", do_press=True, do_release=True)
                    logging.info("âš¡ Sent 'P' to Mapper.NET via keyboard module")
                    return True
                except Exception as e:
                    logging.debug(f"keyboard.send failed: {e}")

            if pyautogui is not None:
                try:
                    pyautogui.press('p')
                    logging.info("âš¡ Sent 'P' to Mapper.NET via pyautogui")
                    return True
                except Exception as e:
                    logging.debug(f"pyautogui.press failed: {e}")

            logging.warning("âš ï¸ Failed to send 'P' to Mapper.NET: no working backend available")
            return False
        except Exception as e:
            logging.warning(f"âš ï¸ Failed to send 'P' (hotkey): {e}")
            return False

    def on_key_event(e):
        nonlocal last_p_time
        try:
            if not e:
                return
            if getattr(e, "event_type", None) != "down":
                return
            name = getattr(e, "name", None)
            if not isinstance(name, str) or name.lower() != "p":
                return
        except Exception as _ex:
            logging.debug(f"âš ï¸ Ignoring keyboard event (malformed): {_ex}")
            return

        now = time.time()
        if now - last_p_time < P_COOLDOWN:
            return

        fg = _coerce_to_str(checkfront.get_foreground_window_info())
        if _is_app_or_mapper(fg):
            last_p_time = now
            threading.Thread(
                target=send_p_to_mapper_local,
                daemon=True
            ).start()

    logging.info("ðŸŸ  Instant Mapper.NET listener active â€” press 'P'.")
    keyboard.hook(on_key_event)
    keyboard.wait()


def send_p_to_mapper() -> bool:
    """Send a single 'p' keystroke to Mapper.NET using available backends.

    Returns True on success, False otherwise.
    """
    title_re = config.get("mapper", {}).get("title_re", None)
    if not title_re:
        logging.debug("send_p_to_mapper: mapper title_re not configured")
        return False

    try:
        if Application is not None:
            try:
                app = Application(backend="uia").connect(title_re=title_re, timeout=0.3)
                dlg = app.window(title_re=title_re)
                dlg.set_focus()
            except Exception:
                logging.debug("pywinauto: could not focus Mapper window; continuing to key send attempts")

        # Try keyboard module first
        if keyboard is not None:
            try:
                keyboard.send("p", do_press=True, do_release=True)
                logging.info("âš¡ Sent 'P' to Mapper.NET via keyboard module")
                return True
            except Exception as e:
                logging.debug(f"keyboard.send failed: {e}")

        # Fallback to pyautogui
        if pyautogui is not None:
            try:
                pyautogui.press('p')
                logging.info("âš¡ Sent 'P' to Mapper.NET via pyautogui")
                return True
            except Exception as e:
                logging.debug(f"pyautogui.press failed: {e}")

        logging.warning("âš ï¸ Failed to send 'P' to Mapper.NET: no working backend available")
        return False
    except Exception as e:
        logging.warning(f"âš ï¸ Failed to send 'P' (hotkey): {e}")
        return False

# Runtime listeners are started only when running as the main application.

_HWND_RE = re.compile(r"HWND=0x([0-9A-Fa-f]+)")
_PARENT_RE = re.compile(r"Parent=0x([0-9A-Fa-f]+)")
hwnd = None
parent_hwnd = None

class _HWNDLogCatcher(logging.Handler):
    def emit(self, record):
        global hwnd, parent_hwnd
        msg = record.getMessage()
        if "HWND=0x" in msg:
            m = _HWND_RE.search(msg)
            p = _PARENT_RE.search(msg)
            if m:
                try:
                    hwnd = int(m.group(1), 16)
                    logging.debug(f"âœ… HWND initialized: 0x{hwnd:08X} ({hwnd})")
                except ValueError:
                    logging.warning("âš ï¸ Failed to convert HWND hex to int.")
            if p:
                try:
                    parent_hwnd = int(p.group(1), 16)
                    logging.info(f"â„¹ï¸ Parent HWND: 0x{parent_hwnd:08X} ({parent_hwnd})")
                except ValueError:
                    logging.warning("âš ï¸ Failed to convert Parent HWND hex to int.")

def _run_continue_and_capture_hwnd():
    catcher = _HWNDLogCatcher()
    root = logging.getLogger()
    root.addHandler(catcher)
    try:
        ContinueHotKey.main()
    finally:
        root.removeHandler(catcher)

BM_CLICK = 0x00F5
SendMessageW = ctypes.windll.user32.SendMessageW

def click_button():
    global hwnd
    _run_continue_and_capture_hwnd()
    if hwnd:
        SendMessageW(hwnd, BM_CLICK, 0, 0)
        logging.debug(f"âœ… Clicked button on HWND=0x{hwnd:08X}")
    else:
        logging.warning("âš ï¸ HWND not initialized yet.")

_LAST_ENTER_TS = 0
_DEBOUNCE_MS = 250

def _debounced_enter():
    global _LAST_ENTER_TS
    now_ms = time.time() * 1000
    if now_ms - _LAST_ENTER_TS >= _DEBOUNCE_MS:
        _LAST_ENTER_TS = now_ms
        return True
    return False

def start_enter_listener():
    if keyboard is None:
        return

    def on_key_event(e):
        try:
            if not e:
                return
            if getattr(e, "event_type", None) != "down":
                return
            name = getattr(e, "name", None)
            if not isinstance(name, str) or name.lower() not in ("enter", "return"):
                return
        except Exception as _ex:
            logging.debug(f"âš ï¸ Ignoring keyboard event (malformed): {_ex}")
            return

        raw_fg = checkfront.get_foreground_window_info()
        fg = _coerce_to_str(raw_fg)

        if not _is_app_or_mapper(fg):
            return

        logging.info("âœ… ENTER pressed")

    
        click_button()

      
        app = QtWidgets.QApplication.instance()
        if app:
            w = app.activeWindow()
            if w and hasattr(w, "detect_paused") and w.detect_paused:
                QtCore.QTimer.singleShot(0, w._on_continue)

    keyboard.hook(on_key_event)
    keyboard.wait()
# Runtime key listeners are started only when running as the main application.

NEAR_EPS = 2.0 

def box_area(box):
    x1, y1, x2, y2 = map(float, box)
    return max(1.0, (x2 - x1) * (y2 - y1))

def is_fully_inside(inner, outer, eps=NEAR_EPS):
    xi1, yi1, xi2, yi2 = map(float, inner)
    xo1, yo1, xo2, yo2 = map(float, outer)
    return (xi1 >= xo1 - eps and yi1 >= yo1 - eps and
            xi2 <= xo2 + eps and yi2 <= yo2 + eps)

def intersects_excluding_same_side(a, b, min_overlap=1.0, eps=NEAR_EPS):
    x1A, y1A, x2A, y2A = map(float, a)
    x1B, y1B, x2B, y2B = map(float, b)

    x_left   = max(x1A, x1B)
    y_top    = max(y1A, y1B)
    x_right  = min(x2A, x2B)
    y_bottom = min(y2A, y2B)

    overlap_w = x_right - x_left
    overlap_h = y_bottom - y_top

    if overlap_w > 0 and overlap_h > 0:
        inter_area = overlap_w * overlap_h
        if inter_area < min_overlap:
            return False
        if is_fully_inside(a, b, eps) or is_fully_inside(b, a, eps):
            return False
        return True
    return False

def normalize_class(name: str) -> str:
    if not name:
        return ""
    s = re.sub(r"[^a-z0-9]+", "", str(name).lower())

    if s in {"inkdot", "ink", "dot", "inkdotorange", "inkdotred", "inkdots"}:
        return "ink_dot"
    if s.startswith("inkdot") or (s.startswith("ink") and "dot" in s):
        return "ink_dot"

    if s in {"die", "refdie", "dies", "diewindow", "diewafer", "diearea", "ref"}:
        return "die"
    if s.startswith("die"):
        return "die"

    if s in {"keypattern", "key", "keypatterns", "keypatternwith", "keypatternwithout"}:
        return "key_pattern"

    if s in {"doughnut", "donut", "ring", "shape", "shapes", "defectring"}:
        return "shape"

    return s

def compute_iou(boxA, boxB):
    ax1, ay1, ax2, ay2 = map(float, boxA)
    bx1, by1, bx2, by2 = map(float, boxB)

    ix1 = max(ax1, bx1)
    iy1 = max(ay1, by1)
    ix2 = min(ax2, bx2)
    iy2 = min(ay2, by2)

    if ix2 <= ix1 or iy2 <= iy1:
        return 0.0

    inter = (ix2 - ix1) * (iy2 - iy1)
    areaA = (ax2 - ax1) * (ay2 - ay1)
    areaB = (bx2 - bx1) * (by2 - by1)

    return inter / (areaA + areaB - inter)

def apply_iou_nms(detections, iou_threshold):
    """
    Removes duplicate detections using IoU.
    Confidence is used ONLY to choose which box to keep.
    """

    if not detections:
        return []

    detections = sorted(detections, key=lambda d: d[1], reverse=True)
    kept = []

    for det in detections:
        cls, conf, area_pct, box = det[0], det[1], det[2], det[3]
        ncls = normalize_class(cls)
        overlap = False

        for k_det in kept:
            k_cls, k_conf, k_area, k_box = k_det[0], k_det[1], k_det[2], k_det[3]
            if ncls != normalize_class(k_cls):
                continue

            if compute_iou(box, k_box) >= iou_threshold:
                overlap = True
                break

        if not overlap:
            kept.append(det)

    return kept

def filter_detections_by_class_confidence(
    detections,
    ink_conf_pct: float,
    shape_conf_pct: float,
):
   
    ink_thr = float(ink_conf_pct) / 100.0
    shape_thr = float(shape_conf_pct) / 100.0

    filtered = []

    for det in detections:
        cls, conf, area_pct, box = det[0], det[1], det[2], det[3]
        ncls = normalize_class(cls)

        if ncls == "ink_dot":
            if conf >= ink_thr:
                filtered.append(det)

        elif ncls == "shape":
            if conf >= shape_thr:
                filtered.append(det)

        else:
           
            filtered.append(det)

    return filtered

def _grid_cells_from_ref(ref_box, image_shape, only_full=True):
    
    if not ref_box or not image_shape:
        return ([], None)

    H, W = image_shape[:2]
    x1, y1, x2, y2 = map(float, ref_box)

    cell_w = max(1.0, x2 - x1)
    cell_h = max(1.0, y2 - y1)

    cx_ref = (x1 + x2) / 2.0
    cy_ref = (y1 + y2) / 2.0

    gx0 = cx_ref - cell_w / 2.0
    gy0 = cy_ref - cell_h / 2.0

    cells = []
    for row in (-1, 0, 1):
        for col in (-1, 0, 1):
            cx = gx0 + col * cell_w
            cy = gy0 + row * cell_h

            cx1 = int(round(cx))
            cy1 = int(round(cy))
            cx2 = int(round(cx + cell_w))
            cy2 = int(round(cy + cell_h))

            if only_full:
                if (
                    cx1 < 0 or cy1 < 0 or
                    cx2 > W or cy2 > H or
                    (cx2 - cx1) < 1 or
                    (cy2 - cy1) < 1
                ):
                    continue

            cells.append((cx1, cy1, cx2, cy2))

    return cells, (gx0, gy0, cell_w, cell_h)

def _rect_intersection(a, b):
    ax1, ay1, ax2, ay2 = map(float, a)
    bx1, by1, bx2, by2 = map(float, b)
    x1 = max(ax1, bx1); y1 = max(ay1, by1)
    x2 = min(ax2, bx2); y2 = min(ay2, by2)
    if x2 > x1 and y2 > y1:
        return (x1, y1, x2, y2)
    return None

def _rects_overlap(a, b, min_overlap=1.0):
    inter = _rect_intersection(a, b)
    if not inter:
        return False
    x1, y1, x2, y2 = inter
    return (x2 - x1) * (y2 - y1) >= float(min_overlap)

def _mean_bgr_color(img, box):
    x1, y1, x2, y2 = map(int, box)
    roi = img[y1:y2, x1:x2]
    if roi.size == 0:
        return None
    return roi.mean(axis=(0, 1))  # BGR


def _bgr_distance(c1, c2):
    if c1 is None or c2 is None:
        return float("inf")
    return float(np.linalg.norm(np.array(c1) - np.array(c2)))


def _majority_color(colors, tol=35.0):
    if not colors:
        return None

    clusters = []
    for c in colors:
        placed = False
        for cluster in clusters:
            if _bgr_distance(cluster[0], c) <= tol:
                cluster.append(c)
                placed = True
                break
        if not placed:
            clusters.append([c])

    clusters.sort(key=len, reverse=True)
    return np.mean(clusters[0], axis=0)

def detect_greyscale_missing_in_cells(
    frame_gray,
    grid_cells,
    intensity_min: int = 30,
    intensity_max: int = 70,
    coverage_fail_min: float = 0.0,
    coverage_fail_max: float = 30.0
):
    """
    Detect missing ink based on greyscale intensity for each grid cell (Die Count mode).
    
    Args:
        frame_gray: Grayscale frame
        grid_cells: List of cell tuples [(x1, y1, x2, y2), ...]
        intensity_min: Minimum greyscale intensity (0=white, 100=black) as percentage
        intensity_max: Maximum greyscale intensity (0=white, 100=black) as percentage
        coverage_fail_min: Coverage lower bound for the fail range
        coverage_fail_max: Coverage upper bound for the fail range
    
    Returns:
        Dictionary: {cell_index: (state: str, coverage: float)}
            state is one of 'ignored', 'missing', 'pass'
    """
    if frame_gray is None or not grid_cells:
        return {}
    
    results = {}
    try:
        for idx, cell_box in enumerate(grid_cells):
            x1, y1, x2, y2 = map(int, cell_box)
            x1, x2 = max(0, x1), min(frame_gray.shape[1], x2)
            y1, y2 = max(0, y1), min(frame_gray.shape[0], y2)
            
            if x1 >= x2 or y1 >= y2:
                results[idx] = ('ignored', 0.0)
                continue
            
            roi = frame_gray[y1:y2, x1:x2]
            roi_size = roi.size
            
            # Convert intensity range (0-100) to pixel values (0-255)
            min_pixel = int(255 * (1 - intensity_max / 100.0))  # Note: inverted
            max_pixel = int(255 * (1 - intensity_min / 100.0))  # Note: inverted
            
            min_pixel = max(0, min_pixel)
            max_pixel = min(255, max_pixel)
            
            # Count pixels within intensity range
            matching_pixels = np.sum((roi >= min_pixel) & (roi <= max_pixel))
            coverage = (matching_pixels / roi_size) * 100.0
            
            state = classify_greyscale_coverage_state(
                coverage,
                coverage_fail_min=coverage_fail_min,
                coverage_fail_max=coverage_fail_max,
            )
            results[idx] = (state, coverage)
    except Exception as e:
        logging.debug(f"Error in detect_greyscale_missing_in_cells: {e}")
    
    return results

def detect_greyscale_missing(
    frame_gray,
    ref1_box,
    intensity_min: int = 30,
    intensity_max: int = 70,
    coverage_threshold: float = 30.0
):
    """
    Detect missing ink based on greyscale intensity analysis within ref1 box.
    
    Args:
        frame_gray: Grayscale frame
        ref1_box: Reference box (x1, y1, x2, y2)
        intensity_min: Minimum greyscale intensity (0=white, 100=black) as percentage
        intensity_max: Maximum greyscale intensity (0=white, 100=black) as percentage
        coverage_threshold: If coverage < this %, mark as MISSING
    
    Returns:
        Tuple of (is_missing: bool, coverage_percentage: float)
    """
    if frame_gray is None or ref1_box is None:
        return False, 0.0
    
    try:
        x1, y1, x2, y2 = map(int, ref1_box)
        x1, x2 = max(0, x1), min(frame_gray.shape[1], x2)
        y1, y2 = max(0, y1), min(frame_gray.shape[0], y2)
        
        if x1 >= x2 or y1 >= y2:
            return False, 0.0
        
        roi = frame_gray[y1:y2, x1:x2]
        roi_size = roi.size
        
        # Convert intensity range (0-100) to pixel values (0-255)
        # 0% = 255 (white), 100% = 0 (black)
        min_pixel = int(255 * (1 - intensity_max / 100.0))  # Note: inverted (max intensity = lower pixel value)
        max_pixel = int(255 * (1 - intensity_min / 100.0))  # Note: inverted
        
        min_pixel = max(0, min_pixel)
        max_pixel = min(255, max_pixel)
        
        # Count pixels within intensity range
        matching_pixels = np.sum((roi >= min_pixel) & (roi <= max_pixel))
        coverage = (matching_pixels / roi_size) * 100.0
        
        is_missing = coverage <= coverage_threshold
        return is_missing, coverage
    except Exception as e:
        logging.debug(f"Error in detect_greyscale_missing: {e}")
        return False, 0.0

def find_bad_inking_pairs(
    detections,
    ref1_box,
    image_shape,
    small_min_pct: float = 2.0,
    small_max_pct: float = 7.0,
    detect_intersect: bool = True,
    detect_shape: bool = True,
    detect_small: bool = True,
    max_shapes_per_frame: int = 5,
    mask_set: str | None = None,
    control_map_name: str | None = None,
    command_name: str = "INSP_TEST",
    reink_mode_active: bool = False,
):

    # Prefer control map name (CMAP_NAME) when resolving shape-ignore rules.
    # Fall back to mask_set for backward compatibility.
    mask = (control_map_name or mask_set or "").strip().upper()

    det_cfg = config.get("detection", {})

    # Prefer clearer config key: 'ignore_shape_violations_by_control_map'
    # Backwards-compatible lookup order:
    # 1. det_cfg['ignore_shape_violations_by_control_map'] (new)
    # 2. det_cfg['shape_rules']['ignore_violation_if_shapes_gte'] (legacy)
    # 3. det_cfg['shape_rules'] (legacy direct mapping)
    ignore_map_candidates = []

    im_new = det_cfg.get("ignore_shape_violations_by_control_map")
    if isinstance(im_new, dict):
        ignore_map_candidates.append(im_new)

    sr = det_cfg.get("shape_rules")
    if isinstance(sr, dict):
        iv = sr.get("ignore_violation_if_shapes_gte")
        if isinstance(iv, dict):
            ignore_map_candidates.append(iv)
        else:
            # shape_rules may itself be a direct mapping in some configs
            ignore_map_candidates.append(sr)

    ignore_src = {}
    for cand in ignore_map_candidates:
        if cand:
            ignore_src = cand
            break

    ignore_if_gte = {k.strip().upper(): int(v) for k, v in (ignore_src or {}).items()}

    ignore_limit = None
    if mask:
        ignore_limit = ignore_if_gte.get(mask)

    shapes = [(cls, box) for det in detections for cls, _, _, box in [det[:4]]
              if normalize_class(cls) == "shape"]
    ink_dots = [(cls, box) for det in detections for cls, _, _, box in [det[:4]]
                if normalize_class(cls) == "ink_dot"]

    shape_count = len(shapes)

    violations = {
        "shapes": [],
        "small": [],
        "intersect": [],
    }

    # Check if "bad_shape" ETX is enabled (only check shapes if enabled)
    from utils import is_etx_code_enabled
    bad_shape_enabled = is_etx_code_enabled(config, command_name, "bad_shape")
    
    if detect_shape and bad_shape_enabled:
        if ignore_limit is not None and shape_count >= ignore_limit:
            logging.info(
                "ðŸŸ¡ Shape violation ignored | mask=%s | shapes=%d >= ignore_limit=%d",
                mask, shape_count, ignore_limit
            )
        elif ref1_box:
            for _cls, shape in shapes:
                if is_fully_inside(shape, ref1_box, eps=NEAR_EPS) or _rects_overlap(shape, ref1_box, 0.5):
                    violations["shapes"].append(shape)

    if not (ref1_box and image_shape):
        return violations

    # Check if "small_defect" ETX is enabled (only check small if enabled)
    small_defect_enabled = is_etx_code_enabled(config, command_name, "small_defect")
    
    if detect_small and small_defect_enabled:
        mn = min(float(small_min_pct), float(small_max_pct))
        mx = max(float(small_min_pct), float(small_max_pct))

        ref_area = box_area(ref1_box)
        if ref_area > 0:
            for _cls, ink_box in ink_dots:
                if not is_fully_inside(ink_box, ref1_box, eps=NEAR_EPS):
                    continue
                ink_area = box_area(ink_box)
                pct = round((ink_area / ref_area) * 100.0, 1)
                if mn <= pct <= mx:
                    violations["small"].append((ink_box, ref1_box))

    # Check if "offset_detected" ETX is enabled (only check intersect if enabled)
    offset_detected_enabled = is_etx_code_enabled(config, command_name, "offset_detected")
    
    if detect_intersect and offset_detected_enabled:
        # Intersect/offset special handling (IDI mode special-case):
        # 
        # SCENARIO A: NO fully-contained ink dot inside Ref1
        #   â†’ ANY intersecting outside ink dot is AUTO VIOLATION (ETX=5)
        #
        # SCENARIO B: YES fully-contained ink dot inside Ref1
        #   â†’ Compare intersecting outside ink dot (B) with largest inside ink dot (A)
        #   â†’ Use "Contamination size (% of reference)" threshold:
        #      - If Ink Dot B size â‰¥ threshold% of Ink Dot A size â†’ VIOLATION
        #      - If Ink Dot B size < threshold% of Ink Dot A size â†’ ACCEPT (ignore)
        #
        # "Contamination size (%)" is configurable (default 50%):
        # - 50% means: outside ink dot must be at least 50% of inside ink dot's size to be flagged as violation

        idi_det_cfg = (config.get("IDI_MODE") or {}).get("detection", {}) if isinstance(config.get("IDI_MODE"), dict) else {}
        contamination_threshold_pct = float(det_cfg.get("contamination_size_pct", det_cfg.get("intersect_size_acceptance_pct", idi_det_cfg.get("contamination_size_pct", idi_det_cfg.get("intersect_size_acceptance_pct", 50.0)))))
        inside_ink_boxes = [ink_box for _cls, ink_box in ink_dots if is_fully_inside(ink_box, ref1_box, eps=NEAR_EPS)]
        outside_intersecting = [ink_box for _cls, ink_box in ink_dots
                                if (not is_fully_inside(ink_box, ref1_box, eps=NEAR_EPS))
                                and intersects_excluding_same_side(ink_box, ref1_box, 1.0, NEAR_EPS)]

        # REINK mode (IDI): ignore contamination threshold.
        # If there is any ink dot fully inside Ref1, suppress outside-intersect
        # violations. If no inside ink exists, outside-intersect remains violation.
        if reink_mode_active:
            if outside_intersecting and inside_ink_boxes:
                logging.debug(
                    "âœ… REINK intersect ignored: inside ink dot exists fully inside Ref1"
                )
            else:
                for ink_box in outside_intersecting:
                    violations["intersect"].append((ink_box, ref1_box))
                    logging.debug(
                        "ðŸš¨ REINK intersect violation: outside ink intersects Ref1 (threshold bypassed)"
                    )
            return violations

        if not inside_ink_boxes:
            # SCENARIO A: No inside ink dot â†’ Any intersecting outside ink dot is AUTO VIOLATION
            for ink_box in outside_intersecting:
                violations["intersect"].append((ink_box, ref1_box))
                logging.debug(
                    "ðŸš¨ Intersect violation (SCENARIO A): Outside ink dot detected intersecting Ref1 with NO inside ink dot present"
                )
        else:
            # SCENARIO B: Inside ink dot exists â†’ Compare sizes with contamination threshold
            inside_max_area = max((box_area(b) for b in inside_ink_boxes), default=0.0)
            if inside_max_area <= 0:
                # Fallback: treat all intersecting outside boxes as violations
                for ink_box in outside_intersecting:
                    violations["intersect"].append((ink_box, ref1_box))
            else:
                for ink_box in outside_intersecting:
                    outside_area = box_area(ink_box)
                    # Calculate contamination percentage: (Ink Dot B / Ink Dot A) * 100%
                    contamination_pct = (outside_area / inside_max_area) * 100.0
                    
                    if contamination_pct >= contamination_threshold_pct:
                        # Ink Dot B â‰¥ threshold% of Ink Dot A â†’ VIOLATION
                        violations["intersect"].append((ink_box, ref1_box))
                        logging.debug(
                            "ðŸš¨ Intersect violation (SCENARIO B): Outside ink dot (%.1f%% of inside) exceeds contamination threshold (%.1f%%)",
                            contamination_pct, contamination_threshold_pct
                        )
                    else:
                        # Ink Dot B < threshold% of Ink Dot A â†’ ACCEPT (ignore small contamination)
                        logging.debug(
                            "âœ… Small contamination ignored (%.1f%% < threshold %.1f%%)",
                            contamination_pct, contamination_threshold_pct
                        )

    return violations

def apply_red_override(drawn, violations, ink_masks, detections, box_thick=None):
    red = (255, 0, 0)
    # Use provided box_thick (usually self.BOX_THICK) or fall back to 3 for visibility
    violation_thick = int(box_thick) if box_thick is not None else 3

    for shape_box in violations.get("shapes", []):
        x1, y1, x2, y2 = map(int, shape_box)
        cv2.rectangle(drawn, (x1, y1), (x2, y2), red, violation_thick)

    for ink_box, _ in violations.get("small", []):
        x1, y1, x2, y2 = map(int, ink_box)
        cv2.rectangle(drawn, (x1, y1), (x2, y2), red, violation_thick)

    for ink_box, _ in violations.get("intersect", []):
        ix1, iy1, ix2, iy2 = map(int, ink_box)
        cv2.rectangle(drawn, (ix1, iy1), (ix2, iy2), red, violation_thick)

    return drawn


def _draw_detection_counts(drawn, detections, origin=(12, 18), font_scale=0.6, color=(255, 255, 255), thickness=2):
    """Draw total counts of shapes and ink dots at the top-left of the image.

    This helper is used to overlay a small readable box showing the total
    number of detected `shape` and `ink_dot` classes on each displayed frame.
    """
    if drawn is None:
        return drawn

    total_shape_count = 0
    total_ink_dot_count = 0
    try:
        if detections:
            for det in detections:
                try:
                    cls = det[0]
                except Exception:
                    continue
                ncls = normalize_class(cls)
                if ncls == "shape":
                    total_shape_count += 1
                elif ncls == "ink_dot":
                    total_ink_dot_count += 1
    except Exception:
        pass

    x0, y0 = origin
    try:
        lines = [f"Shapes: {total_shape_count}", f"Ink dots: {total_ink_dot_count}"]
        # calculate background box
        max_w = 0
        max_h = 0
        for t in lines:
            (tw, th), _ = cv2.getTextSize(t, cv2.FONT_HERSHEY_SIMPLEX, font_scale, thickness)
            max_w = max(max_w, tw)
            max_h = max(max_h, th)

        pad_x = 8
        pad_y = 6
        rect_x1 = max(0, x0 - 4)
        rect_y1 = max(0, y0 - max_h - pad_y)
        rect_x2 = rect_x1 + max_w + pad_x
        rect_y2 = rect_y1 + (max_h + 6) * len(lines) + pad_y

        overlay = drawn.copy()
        cv2.rectangle(overlay, (rect_x1, rect_y1), (rect_x2, rect_y2), (0, 0, 0), -1)
        alpha = 0.5
        cv2.addWeighted(overlay, alpha, drawn, 1 - alpha, 0, drawn)

        y = rect_y1 + max_h + 2
        for t in lines:
            cv2.putText(drawn, t, (rect_x1 + 4, y), cv2.FONT_HERSHEY_SIMPLEX, font_scale, color, thickness, cv2.LINE_AA)
            y += max_h + 6
    except Exception:
        pass

    return drawn

class DetectionWorker(QtCore.QObject):
    result_ready = QtCore.pyqtSignal(object, object, object, object)  
    idle = QtCore.pyqtSignal()

    def __init__(self, detector: Detector):
        super().__init__()
        self.detector = detector

    @QtCore.pyqtSlot(object, float)
    def run_once(self, frame, blur_variance):
        try:
            logging.info(
                "[WORKER] Processing frame | blur=%.2f",
                blur_variance
            )
            raw_copy = frame.copy()

            # Preserve original color BGR for processing when possible.
            try:
                if isinstance(frame, np.ndarray) and frame.ndim == 3 and frame.shape[2] == 3:
                    frame_for_detection = frame
                elif isinstance(frame, np.ndarray) and frame.ndim == 2:
                    frame_for_detection = cv2.cvtColor(frame, cv2.COLOR_GRAY2BGR)
                else:
                    frame_for_detection = frame
            except Exception:
                frame_for_detection = frame

            drawn, detections, ref_box = self.detector.process_frame(
                frame_for_detection, blur_variance=blur_variance, return_results=True
            )

            logging.info("[WORKER] Result ready | detections=%d",
                         len(detections) if detections else 0)

            # Emit result to main thread
            self.result_ready.emit(drawn, detections, ref_box, raw_copy)

        except Exception as ex:
            logging.exception("DetectionWorker error: %s", ex)
        finally:
            self.idle.emit()

class ClickableLabel(QtWidgets.QLabel):
    clicked = QtCore.pyqtSignal()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.setCursor(Qt.PointingHandCursor)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


class ThumbnailStrip(QtWidgets.QWidget):
    def __init__(self, thumb_size=(160, 120), max_items=20, parent=None):
        super().__init__(parent)
        self.thumb_w, self.thumb_h = thumb_size
        self.max_items = max_items
        self.items = []

        self.inner = QtWidgets.QWidget()
        self.inner_layout = QtWidgets.QHBoxLayout(self.inner)
        self.inner_layout.setContentsMargins(6, 6, 6, 6)
        self.inner_layout.setSpacing(6)

        self.scroll = QtWidgets.QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setWidget(self.inner)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setMinimumHeight(self.thumb_h + 40)
        self.scroll.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)

        layout = QtWidgets.QVBoxLayout(self)
        layout.addWidget(self.scroll)

    def add_thumbnail(self, np_img, folder_name=None, show_label=True):
        if np_img is None:
            return

        if np_img.ndim == 2:
            rgb = cv2.cvtColor(np_img, cv2.COLOR_GRAY2RGB)
        elif np_img.shape[2] == 4:
            rgb = cv2.cvtColor(np_img, cv2.COLOR_BGRA2RGB)
        else:
            rgb = cv2.cvtColor(np_img, cv2.COLOR_BGR2RGB)

        rgb = np.ascontiguousarray(rgb)
        h, w, ch = rgb.shape
        qimg = QtGui.QImage(rgb.data, w, h, 3 * w, QtGui.QImage.Format_RGB888).copy()
        pix = QtGui.QPixmap.fromImage(qimg).scaled(self.thumb_w, self.thumb_h, Qt.KeepAspectRatio, Qt.SmoothTransformation)

        container = QtWidgets.QVBoxLayout()
        widget = QtWidgets.QWidget()
        widget.setLayout(container)

        lbl_img = ClickableLabel()
        lbl_img.setPixmap(pix)
        lbl_img.setFixedSize(self.thumb_w, self.thumb_h)
        lbl_img.clicked.connect(lambda img=np_img: self._show_popup(img))
        container.addWidget(lbl_img, alignment=Qt.AlignCenter)

        if show_label and folder_name is not None:
            lbl_txt = QtWidgets.QLabel(folder_name)
            lbl_txt.setAlignment(Qt.AlignCenter)
            lbl_txt.setStyleSheet("font-size:11px; color:#aaa;")
            container.addWidget(lbl_txt)

        self.inner_layout.addWidget(widget)
        self.items.append(widget)

        while len(self.items) > self.max_items:
            old = self.items.pop(0)
            old.setParent(None)
            old.deleteLater()

        self.scroll.horizontalScrollBar().setValue(self.scroll.horizontalScrollBar().maximum())

    def _show_popup(self, np_img):
        top = self.window()
        if not isinstance(top, QtWidgets.QWidget):
            top = self.parent()

        popup = ImagePopup(np_img, top, from_thumbnail=True)
        popup.setModal(False)
        popup.setWindowModality(Qt.NonModal)
        popup.show()
        popup.raise_()
        popup.activateWindow()

    def clear(self):
        """Clear all thumbnail items from the strip."""
        for it in self.items:
            it.setParent(None)
            it.deleteLater()
        self.items.clear()
        
        # Also clear any remaining items in the layout
        while self.inner_layout.count() > 0:
            item = self.inner_layout.takeAt(0)
            if item and item.widget():
                item.widget().setParent(None)
                item.widget().deleteLater()
        
        # Force update
        self.update()

class PartLotDialog(QtWidgets.QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Insert")
        self.setModal(True)

        self.mask_set = ""

        layout = QtWidgets.QFormLayout(self)

        self.mask_edit = QtWidgets.QLineEdit()
        self.part_edit = QtWidgets.QLineEdit()
        self.lot_edit = QtWidgets.QLineEdit()

        self.mask_edit.setPlaceholderText("Enter Mask Set")
        self.part_edit.setPlaceholderText("Enter Part ID")
        self.lot_edit.setPlaceholderText("Enter Lot ID")

        regex = QtCore.QRegularExpression(r"^[A-Za-z0-9_\-]{1,64}$")
        validator = QtGui.QRegularExpressionValidator(regex, self)
        self.mask_edit.setValidator(validator)
        self.part_edit.setValidator(validator)
        self.lot_edit.setValidator(validator)

        layout.addRow("Mask Set:", self.mask_edit)
        layout.addRow("Part ID:", self.part_edit)
        layout.addRow("Lot ID:", self.lot_edit)

        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel
        )
        layout.addWidget(buttons)

        self.ok_btn = buttons.button(QtWidgets.QDialogButtonBox.Ok)
        cancel_btn = buttons.button(QtWidgets.QDialogButtonBox.Cancel)

        if self.ok_btn:
            self.ok_btn.setAutoDefault(False)
            self.ok_btn.setDefault(False)
        if cancel_btn:
            cancel_btn.setAutoDefault(False)
            cancel_btn.setDefault(False)

        self.ok_btn.setEnabled(False)

        self.mask_edit.textChanged.connect(self._update_ok_enabled)
        self.part_edit.textChanged.connect(self._update_ok_enabled)
        self.lot_edit.textChanged.connect(self._update_ok_enabled)

        self.part_edit.returnPressed.connect(self.lot_edit.setFocus)
        self.lot_edit.returnPressed.connect(self._try_accept)
        # If user types just 'p' in the Lot field and presses Enter, treat it as
        # an explicit request to send the 'P' hotkey to Mapper.NET (same as
        # pressing the physical 'P' key while app is focused).
        def _lot_enter_handler():
            txt = self.lot_edit.text().strip()
            if txt.lower() == 'p' and self.ok_btn is not None and not self.ok_btn.isEnabled():
                # Avoid conflicting with normal accept behavior; spawn sender thread
                threading.Thread(target=send_p_to_mapper, daemon=True).start()
                # Clear the field to avoid accidental accepts
                self.lot_edit.clear()
                return
            # Otherwise, proceed with normal accept
            self._try_accept()

        self.lot_edit.returnPressed.disconnect()
        self.lot_edit.returnPressed.connect(_lot_enter_handler)

        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        self.setTabOrder(self.mask_edit, self.part_edit)
        self.setTabOrder(self.part_edit, self.lot_edit)
        self.setTabOrder(self.lot_edit, self.ok_btn)

    def _update_ok_enabled(self):
        fields_ok = all([
            bool(self.mask_edit.text().strip()),
            bool(self.part_edit.text().strip()),
            bool(self.lot_edit.text().strip()),
        ])
        self.ok_btn.setEnabled(fields_ok)

    def _try_accept(self):
        if self.ok_btn.isEnabled():
            self.accept()

    def accept(self):
        self.mask_set = self.mask_edit.text().strip()
        self.part_id = self.part_edit.text().strip()
        self.lot_id = self.lot_edit.text().strip()

        if not self.mask_set or not self.part_id or not self.lot_id:
            QtWidgets.QMessageBox.warning(
                self, "Missing", "Mask Set, Part ID and Lot ID are required."
            )
            return

        super().accept()

class ImagePopup(QtWidgets.QDialog):
    def __init__(self, np_img, log_text_or_parent=None, parent=None, *, from_thumbnail=False, is_inspection=False):
        """
        Args:
            np_img: Image to display
            log_text_or_parent: Log text or parent widget
            parent: Parent widget
            from_thumbnail: Whether this is from thumbnail
            is_inspection: Whether this is from INSP_TEST/INSP_SKIP (shows only Close button, no warning on close)
        """
        self.from_thumbnail = from_thumbnail
        self.is_inspection = is_inspection

        if isinstance(log_text_or_parent, str):
            log_text = log_text_or_parent
        elif isinstance(log_text_or_parent, QtWidgets.QWidget):
            parent = log_text_or_parent
            log_text = ""
        else:
            log_text = ""

        super().__init__(parent)
        self.setWindowTitle("Image Snapped")
        self.setWindowFlags(self.windowFlags() | Qt.WindowCloseButtonHint)

        layout = QtWidgets.QVBoxLayout(self)

        self.np_img = None
        try:
            self.np_img = np_img.copy() if isinstance(np_img, np.ndarray) else None
        except Exception:
            self.np_img = None

        if np_img is None:
            raise ValueError("ImagePopup requires a valid image array")

        if np_img.ndim == 2:
            rgb = cv2.cvtColor(np_img, cv2.COLOR_GRAY2RGB)
        elif np_img.shape[2] == 4:
            rgb = cv2.cvtColor(np_img, cv2.COLOR_BGRA2RGB)
        else:
            rgb = cv2.cvtColor(np_img, cv2.COLOR_BGR2RGB)

        rgb = np.ascontiguousarray(rgb)
        h, w, ch = rgb.shape
        qimg = QtGui.QImage(rgb.data, w, h, 3 * w, QtGui.QImage.Format_RGB888).copy()
        self.qimg = qimg
        self.original_pix = QtGui.QPixmap.fromImage(self.qimg)
        self._rgb = rgb

        screen = QtWidgets.QApplication.primaryScreen().availableGeometry()
        max_width, max_height = screen.width() - 100, screen.height() - 150
        win_width = min(w, max_width)
        win_height = min(h, max_height)
        self.resize(win_width, win_height)

        w_ratio = win_width / w
        h_ratio = win_height / h
        self.scale_factor = min(w_ratio, h_ratio, 1.0)

        self.pix = self.original_pix.scaled(
            self.original_pix.size() * self.scale_factor,
            QtCore.Qt.KeepAspectRatio,
            QtCore.Qt.SmoothTransformation
        )

        self.label = QtWidgets.QLabel()
        self.label.setPixmap(self.pix)
        self.label.setAlignment(QtCore.Qt.AlignCenter)

        self.scroll = QtWidgets.QScrollArea()
        self.scroll.setWidget(self.label)
        self.scroll.setWidgetResizable(True)
        layout.addWidget(self.scroll, stretch=3)

        btn_layout = QtWidgets.QHBoxLayout()
        zoom_in_btn = QtWidgets.QPushButton("Zoom In")
        zoom_out_btn = QtWidgets.QPushButton("Zoom Out")
        reset_btn = QtWidgets.QPushButton("Reset Zoom")

        btn_layout.addWidget(zoom_in_btn)
        btn_layout.addWidget(zoom_out_btn)
        btn_layout.addWidget(reset_btn)
        btn_layout.addStretch(1)

        # Add Close button only (no Continue button)
        close_btn = QtWidgets.QPushButton("Close")
        close_btn.setStyleSheet("""
            QPushButton {
                background-color: #dc3545; color: white;
                font-size: 14px; font-weight: bold;
                padding: 6px 16px; border-radius: 6px;
            }
            QPushButton:hover { background-color: #c82333; }
            QPushButton:pressed { background-color: #bd2130; }
        """)
        btn_layout.addWidget(close_btn)
        layout.addLayout(btn_layout)

        close_btn.clicked.connect(self.close)
        zoom_in_btn.clicked.connect(self.zoom_in)
        zoom_out_btn.clicked.connect(self.zoom_out)
        reset_btn.clicked.connect(self.reset_zoom)


    def _find_main_parent(self):
        p = self.parent()
        for _ in range(20):
            if hasattr(p, "_on_continue") and hasattr(p, "modes"):
                return p
            p = getattr(p, "parent", lambda: None)()
        w = self.window()
        if hasattr(w, "_on_continue"):
            return w
        return None

    def _continue_via_parent(self):
        main = self._find_main_parent()
        if main and hasattr(main, "_on_continue"):
            main._on_continue()
            self.close()


    def zoom_in(self):
        self.scale_factor *= 1.25
        self.apply_zoom()

    def zoom_out(self):
        self.scale_factor /= 1.25
        self.apply_zoom()

    def reset_zoom(self):
        self.scale_factor = 1.0
        self.apply_zoom()

    def apply_zoom(self):
        pix = self.original_pix.scaled(
            self.original_pix.size() * self.scale_factor,
            QtCore.Qt.KeepAspectRatio,
            QtCore.Qt.SmoothTransformation
        )
        self.label.setPixmap(pix)


    def closeEvent(self, event):
        """Handle popup close event.
        
        For inspection popups (INSP_TEST/INSP_SKIP): Just close, no warning.
        For thumbnail popups: Close without warning.
        For other popups: Show continue warning only if not inspection.
        """
        if self.from_thumbnail or self.is_inspection:
            event.accept()
            return

        try:
            main = self._find_main_parent()
            if main:
                main.detect_paused = True
                main._show_continue_warning()
                logging.info("ðŸŸ¥ Violation popup closed â€” waiting for CONTINUE")
        except Exception as e:
            logging.exception("Popup close handling failed: %s", e)

        event.accept()

def write_detection_state(session_dir: str, state: str):
    try:
        if not session_dir:
            return

        os.makedirs(session_dir, exist_ok=True)

        log_path = os.path.join(session_dir, "detection_state.log")
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]

        with open(log_path, "a", encoding="utf-8") as f:
            f.write(f"{ts} | DETECTION {state}\n")

    except Exception:
        logging.exception("Failed to write detection_state.log")


class ReferenceDrawingDialog(QtWidgets.QDialog):
    """Dialog to prompt user to draw Ref1."""
    
    def __init__(self, parent=None, main_window=None, control_map_name="", device_name="", lot_name="", wafer_id=""):
        super().__init__(parent)
        self.main_window = main_window
        self.control_map_name = control_map_name
        self.device_name = device_name
        self.lot_name = lot_name
        self.wafer_id = wafer_id
        
        self.setWindowTitle("Draw Reference Box")
        self.setModal(False)  # Non-modal so user can interact with video
        self.setWindowFlags((self.windowFlags() | QtCore.Qt.WindowStaysOnTopHint) & ~QtCore.Qt.WindowCloseButtonHint)
        self.setWindowFlag(QtCore.Qt.WindowCloseButtonHint, False)
        self._allow_close = False
        
        # Position dialog at TOP-LEFT, OUTSIDE the main video area
        if main_window and hasattr(main_window, 'video_lbl'):
            self.move(10, 80)
        
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        # Session info removed per request (ControlMap/Device/Lot/Wafer)
        
        # Step 1: Instructions text - removed per request
        
        # Step 2: Inkdot Position selector - ONLY in IDI mode (skip in DIE COUNT)
        self.result_combo = None
        self.ref_count_combo = None
        is_die_count_mode = getattr(main_window, '_current_inspection_mode', None) == "Die Count" if main_window else False
        
        if not is_die_count_mode:
            # IDI mode: Show Inkdot Position selector
            try:
                lbl = QtWidgets.QLabel("Inkdot Position Result:")
                lbl.setStyleSheet("font-size:10pt; color:#222;")
                combo = QtWidgets.QComboBox()
                # Provide numeric choices 0-2 (INKDOT_DISTANCE supports only 0,1,2)
                for i in range(0, 3):
                    combo.addItem(str(i))
                combo.setCurrentText("0")
                self.result_combo = combo

                h = QtWidgets.QHBoxLayout()
                h.addWidget(lbl)
                h.addWidget(combo)
                layout.addLayout(h)
            except Exception:
                self.result_combo = None
        else:
            # DIE COUNT mode: do not ask for visible-dice; drawing proceeds immediately
            self.ref_count_combo = None

        # Always allow the user to choose how many reference boxes to draw
        try:
            lbl2 = QtWidgets.QLabel("Number of reference boxes:")
            lbl2.setStyleSheet("font-size:10pt; color:#222;")
            combo2 = QtWidgets.QComboBox()
            combo2.addItems(["1", "2", "3"])
            # Default: Die Count suggested 3, otherwise 1
            try:
                default_count = "3" if is_die_count_mode else "1"
                combo2.setCurrentText(default_count)
            except Exception:
                pass
            self.ref_count_combo = combo2

            h2 = QtWidgets.QHBoxLayout()
            h2.addWidget(lbl2)
            h2.addWidget(combo2)
            layout.addLayout(h2)
        except Exception:
            self.ref_count_combo = None

        layout.addSpacing(8)
        
        # Step 3: Buttons - Only OK button with instructions
        ok_instr = QtWidgets.QLabel("Click OK to draw a blue ROI on the video, then draw boxes inside it.")
        ok_instr.setStyleSheet("font-size:10pt; color:#222;")
        ok_instr.setWordWrap(True)
        layout.addWidget(ok_instr)
        
        buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok)
        layout.addWidget(buttons)
        
        self.ok_btn = buttons.button(QtWidgets.QDialogButtonBox.Ok)
        if self.ok_btn:
            self.ok_btn.setAutoDefault(False)
            self.ok_btn.setDefault(True)
            self.ok_btn.setEnabled(True)  # Always enabled - user can proceed immediately
            self.ok_btn.setStyleSheet("background-color: #4CAF50; color: white; font-weight: bold;")
        
        buttons.accepted.connect(self.on_accept)
        
        self.setMaximumWidth(300)
        self.setMinimumWidth(280)
        # Temporarily disable main window ESC shortcut while this dialog is active
        try:
            if self.main_window and hasattr(self.main_window, 'esc_shortcut'):
                try:
                    self._prev_esc_enabled = self.main_window.esc_shortcut.isEnabled()
                    self.main_window.esc_shortcut.setEnabled(False)
                except Exception:
                    self._prev_esc_enabled = None
            else:
                self._prev_esc_enabled = None
        except Exception:
            self._prev_esc_enabled = None
    
    def on_accept(self):
        """Handle OK button click - close dialog and let user draw references."""
        logging.debug("âœ… Reference drawing dialog shown - drawing is now ALLOWED")
        
        self._allow_close = True
        
        # Set flag to allow drawing
        if self.main_window:
            # Store selection (if dropdown added) - default to 0 for IDI, 3 for Die Count
            try:
                sel = getattr(self, 'result_combo', None)
                if sel is not None:
                    try:
                        self.main_window._selected_inkdot_result = int(sel.currentText())
                    except Exception:
                        self.main_window._selected_inkdot_result = 0
                else:
                    if not hasattr(self.main_window, '_selected_inkdot_result'):
                        self.main_window._selected_inkdot_result = 0
            except Exception:
                pass

            # Store user-selected reference count (1/2/3) if provided
            try:
                rc = getattr(self, 'ref_count_combo', None)
                if rc is not None and self.main_window is not None:
                    try:
                        self.main_window._selected_ref_count = int(rc.currentText())
                    except Exception:
                        self.main_window._selected_ref_count = None
                else:
                    if not hasattr(self.main_window, '_selected_ref_count'):
                        self.main_window._selected_ref_count = None
            except Exception:
                pass

            # Log and print the user's selected reference count (1/2/3)
            try:
                sel_count = getattr(self.main_window, '_selected_ref_count', None)
                if sel_count is None:
                    logging.info("Reference boxes selection: None (no selection)")
                    print("Reference boxes selection: None")
                else:
                    logging.info(f"Reference boxes selection: {sel_count}")
                    print(f"Reference boxes selection: {sel_count}")
            except Exception:
                pass

            # No manual die-count selection; estimation will be performed at draw time

            # Update the status bar label for inkdot result (thread-safe)
            try:
                if self.main_window and hasattr(self.main_window, 'info_inkdot_result_lbl'):
                    val = getattr(self.main_window, '_selected_inkdot_result', None)
                    txt = f"Inkdot Position: {int(val)}" if val is not None else "Inkdot Position: -"
                    QtCore.QMetaObject.invokeMethod(
                        self.main_window.info_inkdot_result_lbl,
                        'setText',
                        QtCore.Qt.QueuedConnection,
                        QtCore.Q_ARG(str, txt)
                    )
            except Exception:
                pass

            self.main_window._ref_dialog_shown = False
            self.main_window._begin_roi_selection()
            # Ensure the current frame remains visible while the ROI is being drawn.
            try:
                frame = getattr(self.main_window, '_last_display_frame', None)
                if frame is not None:
                    try:
                        QtCore.QTimer.singleShot(0, lambda: self.main_window._show_frame(frame))
                    except Exception:
                        try:
                            self.main_window._show_frame(frame)
                        except Exception:
                            pass
            except Exception:
                pass
        
        # Trigger model loading after reference is drawn
        try:
            if hasattr(self.main_window, '_load_model'):
                logging.info("ðŸ”„ Reference drawn - triggering model load...")
                try:
                    QtCore.QTimer.singleShot(100, self.main_window._load_model)
                except Exception:
                    try:
                        QtCore.QTimer.singleShot(0, self.main_window._load_model)
                    except Exception:
                        self.main_window._load_model()
        except Exception as e:
            logging.warning(f"âš ï¸ Could not trigger model load after ref dialog: {e}")
        
        # Properly close and destroy the dialog
        # Restore main window ESC shortcut if we disabled it
        try:
            if getattr(self, 'main_window', None) and getattr(self, '_prev_esc_enabled', None) is not None:
                try:
                    self.main_window.esc_shortcut.setEnabled(bool(self._prev_esc_enabled))
                except Exception:
                    pass
        except Exception:
            pass

        self.accept()  # Emit accepted signal
        self.hide()    # Hide immediately
        self.close()   # Close the window
        self.deleteLater()  # Schedule deletion (Qt safe deletion)
    
    def closeEvent(self, event):
        """Handle close event - only allow closing after OK is clicked."""
        if not getattr(self, '_allow_close', False):
            logging.warning("âš ï¸ Reference drawing dialog close blocked - OK required")
            event.ignore()
            return

        # Restore main window ESC shortcut if we disabled it
        try:
            if getattr(self, 'main_window', None) and getattr(self, '_prev_esc_enabled', None) is not None:
                try:
                    self.main_window.esc_shortcut.setEnabled(bool(self._prev_esc_enabled))
                except Exception:
                    pass
        except Exception:
            pass

        self.deleteLater()  # Schedule deletion
        event.accept()  # Accept the close event

    def reject(self):
        """Override reject to disable Escape and close shortcuts."""
        if not getattr(self, '_allow_close', False):
            logging.warning("âš ï¸ Reference drawing dialog reject blocked - OK required")
            return
        super().reject()

    def keyPressEvent(self, event):
        """Disable Escape key from closing the dialog until OK is pressed."""
        if event.key() == QtCore.Qt.Key_Escape and not getattr(self, '_allow_close', False):
            logging.warning("âš ï¸ Escape press ignored on reference dialog until OK")
            event.accept()
            return
        super().keyPressEvent(event)


class ConnectionServer:
    """Simple TCP server to accept connections from external software."""
    
    def __init__(self, host: str = "127.0.0.1", port: int = 8888, main_window=None, config: dict = None):
        self.host = self._resolve_listen_host(host)
        self.port = port
        self.server_socket = None
        self.running = False
        self.client_connected = False
        self.client_address = None
        self.last_command_time = None  # Timestamp of last received command
        # Timestamp (datetime) when a scheduled disconnect should trigger, or None
        self._scheduled_disconnect_at = None
        self.thread = None
        self.main_window = main_window  # Reference to MainWindow for session updates
        self.config = config or {}  # Configuration dictionary
        self._current_control_map_name = None  # Store control map from START_LOT for INKDOT_DISTANCE

    def schedule_disconnect(self, seconds: float):
        """Schedule a disconnect after `seconds` seconds. If seconds <= 0, cancels schedule.

        The server's per-connection loop checks `_scheduled_disconnect_at` and will
        close the client connection when the scheduled time arrives.
        """
        try:
            secs = float(seconds or 0)
        except Exception:
            secs = 0.0

        if secs <= 0:
            self._scheduled_disconnect_at = None
            logging.info(f"[SCHEDULED_DISCONNECT] Canceled scheduled disconnect")
            return

        from datetime import datetime, timedelta
        self._scheduled_disconnect_at = datetime.now() + timedelta(seconds=secs)
        logging.info(f"[SCHEDULED_DISCONNECT] Will disconnect in {secs:.1f}s at {self._scheduled_disconnect_at.isoformat()}")

    def _resolve_listen_host(self, host: str) -> str:
        """Resolve the actual host to bind the TCP server to.

        If the configured host is the local default ('127.0.0.1' or empty),
        bind to all interfaces so the server listens on the current active IP
        instead of falling back to a meaningless loopback-only address.
        """
        if host in (None, "", "127.0.0.1"):
            return "0.0.0.0"
        return host
    
    def start(self):
        """Start the server in a background thread."""
        if self.running:
            return
        
        self.running = True
        self.thread = threading.Thread(target=self._run_server, daemon=True)
        self.thread.start()
        logging.debug(f"âœ… Connection Server started on {self.host}:{self.port}")
    
    def stop(self):
        """Stop the server."""
        self.running = False
        if self.server_socket:
            try:
                self.server_socket.close()
            except Exception:
                pass
        logging.info("ðŸ›‘ Connection Server stopped")
    
    def _get_command_format(self) -> dict:
        network_cfg = self.config.get("network", {}) if isinstance(self.config.get("network", {}), dict) else {}
        command_format = network_cfg.get("command_format", {})
        return command_format if isinstance(command_format, dict) else {}

    def _get_receive_format(self) -> dict:
        fmt = self._get_command_format().get("receive", {})
        if not isinstance(fmt, dict):
            fmt = {}
        return {
            "field_separator": fmt.get("field_separator", " "),
            "assignment": fmt.get("assignment", "=")
        }

    def _get_response_format(self) -> dict:
        fmt = self._get_command_format().get("response", {})
        if not isinstance(fmt, dict):
            fmt = {}
        return {
            "field_separator": fmt.get("field_separator", " "),
            "assignment": fmt.get("assignment", "="),
            "line_ending": fmt.get("line_ending", "\n")
        }

    def _get_blur_threshold(self) -> float:
        """Return the active blur threshold for ETX checks.
        Prefers the UI control when present and falls back to configuration.
        """
        if self.main_window and hasattr(self.main_window, "get_blur_threshold"):
            try:
                return max(0.0, float(self.main_window.get_blur_threshold()))
            except Exception:
                pass

        det_cfg = self.config.get("detection", {}) if isinstance(self.config.get("detection", {}), dict) else {}
        try:
            return max(0.0, float(det_cfg.get("blur_variance_threshold", 0) or 0))
        except Exception:
            return 0.0

    def _parse_command(self, command_str: str) -> dict:
        """Parse KEY=VALUE command string into dictionary."""
        fmt = self._get_receive_format()
        field_separator = fmt.get("field_separator", " ")
        assignment = fmt.get("assignment", "=")

        parsed = {}
        stripped = command_str.strip()
        if not stripped:
            return parsed

        if not field_separator or field_separator.isspace():
            parts = stripped.split()
        else:
            parts = stripped.split(field_separator)

        for part in parts:
            if assignment in part:
                key, value = part.split(assignment, 1)
                parsed[key.strip()] = value.strip()
        return parsed
    
    def _check_etx_value(self) -> int:
        """Check system state for ETX status conditions from config.
        
        Only returns ETX codes that are ENABLED in config.
        If an ETX code is disabled (false), that condition is skipped entirely.
        
        Returns ETX value based on:
        - success (0): Everything OK
        - model_unloaded (1): Model suddenly unloaded (only if ENABLED)
        - blurry_image (2): Blurry image (only if ENABLED)
        """
        from utils import get_etx_code, is_etx_code_enabled
        
        # Check if detector is unloaded (ONLY if ETX is enabled in config)
        if is_etx_code_enabled(self.config, 'INSP_TEST', 'model_unloaded'):
            if self.main_window and getattr(self.main_window, 'detector', None) is None:
                etx_code = get_etx_code(self.config, 'INSP_TEST', 'model_unloaded')
                logging.warning(f"âš ï¸ ETX={etx_code}: Model suddenly unloaded")
                return etx_code
        
        # Check last blur score (ONLY if ETX is enabled in config)
        if is_etx_code_enabled(self.config, 'INSP_TEST', 'blurry_image'):
            if self.main_window and hasattr(self.main_window, '_last_blur_variance'):
                blur_var = getattr(self.main_window, '_last_blur_variance', None)
                threshold = self._get_blur_threshold()
                if blur_var is not None and blur_var < threshold:
                    etx_code = get_etx_code(self.config, 'INSP_TEST', 'blurry_image')
                    logging.warning(
                        f"âš ï¸ ETX={etx_code}: Blurry image (variance={blur_var:.2f} < {threshold:.2f})"
                    )
                    return etx_code
        
        return get_etx_code(self.config, 'INSP_TEST', 'ok')
    
    def _check_etx_value_for_wafer(self) -> int:
        """Check system state for ETX status conditions for START_WAFER from config.
        
        Only returns ETX codes that are ENABLED in config.
        If an ETX code is disabled (false), that condition is skipped entirely.
        
        Returns ETX value based on config:
        - success (0): Everything OK - ref1 drawn (model will load asynchronously)
        - blurry_image (2): Blurry image (only if ENABLED)
        - refs_not_drawn (3): Reference not drawn (only if ENABLED)
        
        NOTE: We do NOT check if detector is None here, because model loads asynchronously
        after the response is sent. This method only checks reference drawing and blur status.
        """
        from utils import get_etx_code, is_etx_code_enabled
        
        # Check last blur score (ONLY if ETX is enabled in config)
        if is_etx_code_enabled(self.config, 'START_WAFER', 'blurry_image'):
            if self.main_window and hasattr(self.main_window, '_last_blur_variance'):
                blur_var = getattr(self.main_window, '_last_blur_variance', None)
                threshold = self._get_blur_threshold()
                if blur_var is not None and blur_var < threshold:
                    etx_code = get_etx_code(self.config, 'START_WAFER', 'blurry_image')
                    logging.warning(
                        f"âš ï¸ ETX={etx_code}: Blurry image (variance={blur_var:.2f} < {threshold:.2f})"
                    )
                    return etx_code
        
        # Check if reference box is drawn (ONLY if ETX is enabled in config)
        if is_etx_code_enabled(self.config, 'START_WAFER', 'refs_not_drawn'):
            if self.main_window:
                ref1_drawn = getattr(self.main_window, '_saved_ref_box1', None) is not None
                if not ref1_drawn:
                    etx_code = get_etx_code(self.config, 'START_WAFER', 'refs_not_drawn')
                    logging.warning(f"âš ï¸ ETX={etx_code}: Reference not drawn (Ref1={ref1_drawn})")
                    return etx_code
        
        # Everything OK
        etx_code = get_etx_code(self.config, 'START_WAFER', 'success')
        logging.debug(f"âœ… ETX={etx_code}: START_WAFER system ready (model loaded, ref1 drawn, blur OK)")
        return etx_code
    
    def _check_etx_for_start_wafer_after_model_load(self) -> int:
        """Check ETX status AFTER model loads for START_WAFER from config.
        
        Only returns ETX codes that are ENABLED in config.
        If an ETX code is disabled (false), that condition is skipped entirely.
        
        Called after model has been loaded and before sending CMD_ACK response.
        Checks based on config:
        - model_unloaded: Model suddenly unloaded (only if ENABLED)
        - blurry_image: Blurry image (only if ENABLED)
        - refs_not_drawn: Reference not drawn (only if ENABLED)
        
        Returns ETX value from config (success if all OK, or specific ETX code if issue found).
        """
        from utils import get_etx_code, is_etx_code_enabled
        
        # Check if detector is loaded (ONLY if ETX is enabled in config)
        if is_etx_code_enabled(self.config, 'START_WAFER', 'model_unloaded'):
            if self.main_window and getattr(self.main_window, 'detector', None) is None:
                etx_code = get_etx_code(self.config, 'START_WAFER', 'model_unloaded')
                logging.warning(f"âš ï¸ ETX={etx_code}: Model suddenly unloaded after loading")
                return etx_code
        
        # Check last blur score (ONLY if ETX is enabled in config)
        if is_etx_code_enabled(self.config, 'START_WAFER', 'blurry_image'):
            if self.main_window and hasattr(self.main_window, '_last_blur_variance'):
                blur_var = getattr(self.main_window, '_last_blur_variance', None)
                threshold = self._get_blur_threshold()
                if blur_var is not None and blur_var < threshold:
                    etx_code = get_etx_code(self.config, 'START_WAFER', 'blurry_image')
                    logging.warning(
                        f"âš ï¸ ETX={etx_code}: Blurry image (variance={blur_var:.2f} < {threshold:.2f})"
                    )
                    return etx_code
        
        # Check if reference box is drawn AFTER model load (ONLY if ETX is enabled in config)
        if is_etx_code_enabled(self.config, 'START_WAFER', 'refs_not_drawn'):
            if self.main_window:
                ref1_drawn = getattr(self.main_window, '_saved_ref_box1', None) is not None
                if not ref1_drawn:
                    etx_code = get_etx_code(self.config, 'START_WAFER', 'refs_not_drawn')
                    logging.warning(f"âš ï¸ ETX={etx_code}: Reference not drawn after model load (Ref1={ref1_drawn})")
                    return etx_code
        
        etx_code = get_etx_code(self.config, 'START_WAFER', 'success')
        logging.debug(f"âœ… ETX={etx_code}: START_WAFER ready after model load - all conditions satisfied")
        return etx_code
    
    def _check_etx_value_for_ref_box(self) -> int:
        """Check system state for ETX status after reference box is drawn from config.
        
        This is called immediately after the user draws the reference box to validate system state
        before responding to START_WAFER commands.
        
        Returns ETX value based on config:
        - success (0): Everything OK - Model loaded, blur above configured threshold
        - model_unloaded (1): Model suddenly unloaded
        - blurry_image (2): Blurry image (variance below configured threshold)
        """
        from utils import get_etx_code
        
        # Check if detector is loaded
        if self.detector is None:
            etx_code = get_etx_code(self.config, 'START_WAFER', 'model_unloaded')
            logging.warning(f"âš ï¸ ETX={etx_code}: Model not loaded after reference box drawing")
            return etx_code
        
        # Check last blur score (if available)
        if hasattr(self, '_last_blur_variance'):
            blur_var = getattr(self, '_last_blur_variance', None)
            threshold = self._get_blur_threshold()
            if blur_var is not None and blur_var < threshold:
                etx_code = get_etx_code(self.config, 'START_WAFER', 'blurry_image')
                logging.warning(
                    f"âš ï¸ ETX={etx_code}: Blurry image at reference drawing (variance={blur_var:.2f} < {threshold:.2f})"
                )
                return etx_code
        
        # Everything OK
        etx_code = get_etx_code(self.config, 'START_WAFER', 'success')
        logging.debug(f"âœ… ETX={etx_code}: Reference box drawing completed, system ready")
        return etx_code
    
    def _process_start_lot(self, parsed_cmd: dict) -> tuple:
        """Process START_LOT command and return (is_valid, response, control_map_name, device_name, lot_name, etx).
        
        Uses StartLotCommand handler for proper validation and error code assignment with field exclusion.
        """
        from inkdot_distance_handler import StartLotCommand
        
        # Reconstruct command string from parsed_cmd
        raw_command = " ".join(f"{k}={v}" for k, v in parsed_cmd.items())
        
        # Get current blur variance (if available)
        blur_variance = getattr(self, '_last_blur_variance', None)
        
        # Use handler for validation and proper error codes
        handler = StartLotCommand(config=self.config or {}, main_window=self)
        is_valid, error_code, response, status_msg, etx_code = handler.process_command(raw_command, blur_variance=blur_variance)
        
        if not is_valid:
            if status_msg == getattr(StartLotCommand, 'CMAP_SUFFIX_ERROR_MESSAGE', None) and self.main_window:
                self.main_window.signal_show_start_lot_map_error.emit(status_msg)
            return False, response, None, None, None, etx_code
        
        # Extract validated fields - CMAP_NAME is the primary field name in START_LOT command
        control_map_name = parsed_cmd.get('CMAP_NAME', '').strip()  # Primary: CMAP_NAME from START_LOT
        if not control_map_name:
            control_map_name = parsed_cmd.get('CONTROL_MAP_NAME', '').strip()  # Fallback
        
        device_name = parsed_cmd.get('DEVICE_NAME', '').strip()
        lot_name = parsed_cmd.get('LOT_NAME', '').strip()
        
        logging.debug(f"ðŸ“‹ START_LOT Fields: CMAP_NAME='{control_map_name}', DEVICE_NAME='{device_name}', LOT_NAME='{lot_name}'")
        
        return True, response, control_map_name, device_name, lot_name, etx_code
    
    def _resolve_wafer_folder_path(self, wafer_id: str):
        """Resolve the target folder for a wafer under the current lot/control map/device."""
        if not wafer_id:
            return None

        try:
            control_map_name = None
            device_name = None
            lot_name = None

            if self.main_window:
                control_map_name = getattr(self.main_window, '_wafer_control_map_name', None)
                device_name = getattr(self.main_window, '_wafer_device_name', None)
                lot_name = getattr(self.main_window, '_wafer_lot_name', None)

            if not control_map_name:
                control_map_name = getattr(self, '_current_control_map_name', None)
            if not device_name:
                device_name = getattr(self, '_wafer_device_name', None)
            if not lot_name:
                lot_name = getattr(self, '_wafer_lot_name', None)

            if not control_map_name or not device_name or not lot_name:
                return None

            control_map_name = str(control_map_name).strip()
            if control_map_name.startswith("FET_"):
                control_map_name = control_map_name[4:]

            base_root = None
            if isinstance(RESOLVED, dict):
                base_root = RESOLVED.get('tink_dir')
            if not base_root:
                return None

            return os.path.join(base_root, control_map_name, device_name, lot_name, str(wafer_id))
        except Exception:
            logging.exception("Failed to resolve wafer folder path")
            return None

    def _delete_existing_wafer_folder_if_present(self, wafer_id: str) -> bool:
        """Delete an existing folder for the same wafer before allowing START_WAFER to succeed.

        Uses a guarded recursive delete so stale session folders are removed reliably even when
        files are partially locked or the tree is nested and not yet fully closed.
        """
        target_path = self._resolve_wafer_folder_path(wafer_id)
        if not target_path or not os.path.exists(target_path):
            return False

        try:
            def _report_delete_progress(message: str, percent: int):
                if not self.main_window:
                    return
                try:
                    QtCore.QMetaObject.invokeMethod(
                        self.main_window,
                        'show_stale_wafer_delete_loading',
                        QtCore.Qt.QueuedConnection,
                        QtCore.Q_ARG(str, message),
                        QtCore.Q_ARG(int, int(percent))
                    )
                except Exception:
                    pass

            _report_delete_progress(f"Deleting stale wafer folder {wafer_id}... 0%", 0)

            try:
                if os.path.isdir(target_path):
                    shutil.rmtree(target_path, ignore_errors=True)
            except Exception:
                logging.warning(f"âš ï¸ Recursive delete failed for stale wafer folder {target_path}; retrying with manual cleanup", exc_info=True)
                try:
                    for root, dirs, files in os.walk(target_path, topdown=False):
                        for name in files:
                            file_path = os.path.join(root, name)
                            try:
                                if os.path.exists(file_path):
                                    os.remove(file_path)
                            except Exception:
                                logging.warning(f"âš ï¸ Failed to remove stale file during START_WAFER cleanup: {file_path}")
                        for name in dirs:
                            dir_path = os.path.join(root, name)
                            try:
                                if os.path.isdir(dir_path):
                                    os.rmdir(dir_path)
                            except Exception:
                                logging.warning(f"âš ï¸ Failed to remove stale directory during START_WAFER cleanup: {dir_path}")
                    if os.path.isdir(target_path):
                        os.rmdir(target_path)
                except Exception:
                    logging.warning(f"âš ï¸ Manual cleanup also failed for stale wafer folder {target_path}", exc_info=True)
                    return False

            _report_delete_progress(f"Deleting stale wafer folder {wafer_id}... 100%", 100)
            try:
                QtCore.QMetaObject.invokeMethod(
                    self.main_window,
                    'hide_stale_wafer_delete_loading',
                    QtCore.Qt.QueuedConnection
                )
            except Exception:
                pass
            logging.info(f"ðŸ—‘ï¸ Removed stale wafer folder before START_WAFER response: {target_path}")
            return True
        except Exception:
            logging.exception(f"âš ï¸ Failed to remove stale wafer folder before START_WAFER response: {target_path}")
            try:
                if self.main_window:
                    QtCore.QMetaObject.invokeMethod(self.main_window, 'hide_stale_wafer_delete_loading', QtCore.Qt.QueuedConnection)
            except Exception:
                pass
            return False

    def _process_start_wafer(self, parsed_cmd: dict) -> tuple:
        """Process START_WAFER command and return (is_valid, response, wafer_id).
        
        If a matching wafer folder already exists, remove it before the ACK is returned so
        the new wafer session starts from a clean state.
        """
        # Validate WAFER_ID
        wafer_id = parsed_cmd.get('WAFER_ID', '').strip()
        
        if not wafer_id:
            ecd = 1
            response = self._build_response(parsed_cmd, 'START_WAFER', ecd)
            return False, response, None

        # Remove stale folder for the same wafer before responding to START_WAFER.
        try:
            self._delete_existing_wafer_folder_if_present(wafer_id)
        except Exception:
            logging.exception(f"âš ï¸ Failed during stale wafer cleanup for wafer {wafer_id}")

        # Generate the shared Active Die Location report once, then copy it into each wafer folder.
        try:
            wafer_folder = self._resolve_wafer_folder_path(wafer_id)
            if wafer_folder:
                os.makedirs(wafer_folder, exist_ok=True)
                import inkdot_distance_handler
                report_handler = inkdot_distance_handler.EndLotCommand(config=self.config, main_window=self.main_window)
                wafer_report = os.path.join(wafer_folder, 'wafer_t_locations.txt')
                cache_folder = report_handler._resolve_control_map_report_folder()
                cache_report = os.path.join(cache_folder, 'wafer_t_locations.txt') if cache_folder else None
                if cache_report and not os.path.isfile(cache_report):
                    cmap_path = report_handler._resolve_original_cmap_path(wafer_folder)
                    if cmap_path and os.path.isfile(cmap_path):
                        locations = report_handler._extract_t_locations_from_cmap(cmap_path)
                        report_handler._write_t_locations_report(
                            wafer_folder=wafer_folder,
                            cmap_path=cmap_path,
                            locations=locations,
                            control_map_folder=cache_folder,
                        )
                        logging.info(
                            "[START_WAFER] Generated shared Active Die Location report from original CMAP %s: %s (%d locations)",
                            cmap_path,
                            cache_report,
                            len(locations),
                        )
                if cache_report and os.path.isfile(cache_report):
                    shutil.copy2(cache_report, wafer_report)
                    logging.info("[START_WAFER] Copied shared Active Die Location report to wafer folder: %s", wafer_report)
                else:
                    logging.warning("[START_WAFER] Active Die Location report unavailable; wafer report was not copied")
        except Exception:
            logging.exception("[START_WAFER] Failed to prepare wafer_t_locations.txt")

        # Show wafer ID in top bar (use thread-safe MainWindow slot)
        if self.main_window:
            try:
                QtCore.QMetaObject.invokeMethod(
                    self.main_window,
                    'set_wafer_label',
                    QtCore.Qt.QueuedConnection,
                    QtCore.Q_ARG(str, wafer_id)
                )

            except Exception as e:
                logging.error(f"Failed to show mode dialog via invokeMethod: {e}")

        ecd = 0
        response = self._build_response(parsed_cmd, 'START_WAFER', ecd)
        return True, response, wafer_id

    def _request_reference_draw_after_inkdot_distance(self):
        """Prompt for Ref1 if not already drawn.

        In IDI mode: Keep existing reference if already drawn; only prompt if not yet drawn.
        In Die Count mode: Same behavior - keep existing ref, only prompt if missing.
        """
        if not self.main_window:
            return

        # Only clear ref if it doesn't exist yet - do NOT clear an existing ref
        # The ref persists across INKDOT_DISTANCE commands until END_LOT is received
        if self.main_window._saved_ref_box1 is not None:
            # Ref already drawn - no need to clear it or prompt again
            logging.info("âœ… Reference already drawn - reusing existing reference for INKDOT_DISTANCE")
            return
        
        # Ref not drawn yet - show dialog to let user draw it
        self.main_window.ref_draw_mode = True
        self.main_window.ref_draw_target = 1
        self.main_window._hide_prev_grid = True

        # Force a new dialog every time: if there's an existing pending dialog,
        # close it so we can show a fresh one. Also reset the shown flag so the
        # dialog will be re-created and drawing allowed when OK is clicked.
        pending = getattr(self.main_window, '_pending_ref_dialog', None)
        if pending is not None:
            try:
                try:
                    pending.close()
                except Exception:
                    pass
                try:
                    pending.deleteLater()
                except Exception:
                    pass
            finally:
                try:
                    self.main_window._pending_ref_dialog = None
                except Exception:
                    pass

        # Ensure drawing flag is reset so the new dialog enables drawing
        try:
            self.main_window._ref_dialog_shown = False
            # Clear any previous inkdot result selection
            try:
                self.main_window._selected_inkdot_result = None
            except Exception:
                pass
        except Exception:
            pass

        # Call show_ref_dialog() to display the reference drawing dialog
        QtCore.QMetaObject.invokeMethod(
            self.main_window,
            'show_ref_dialog',
            QtCore.Qt.QueuedConnection
        )

    def _build_response(self, parsed_cmd: dict, inst_name: str, ecd: int, ref_drawn=False, etx_value=None) -> str:
        """Build CMD_ACK response with ETX value from config.
        
        Only returns ETX codes that are ENABLED in config.
        If an ETX code is disabled (false), it will NOT be returned.
        
        For ECD=0 (success):
        - START_WAFER: Use ETX value from after-load checks or config default
        
        Parameters:
            parsed_cmd: Parsed command dictionary
            inst_name: Instruction name (START_LOT, START_WAFER, etc.)
            ecd: Error code (0 for success, 1 for validation failure)
            ref_drawn: Whether references were successfully drawn (START_WAFER)
            etx_value: Explicit ETX value to use (for START_WAFER after model load check)
        """
        from utils import get_etx_code, is_etx_code_enabled
        
        # Determine ETX value based on command type and ECD
        etx = 0
        if ecd == 0:  # Only check ETX for success responses
            if etx_value is not None:
                etx = etx_value
            elif inst_name == 'START_WAFER':
                # ETX=3 (refs_not_drawn) is DISABLED for START_WAFER
                # Fallback to success code from config
                etx = get_etx_code(self.config, 'START_WAFER', 'success')
            else:
                # For other commands, use config default
                etx = get_etx_code(self.config, inst_name, 'success')
        
        resp_fmt = self._get_response_format()
        field_separator = resp_fmt.get("field_separator", " ")
        assignment = resp_fmt.get("assignment", "=")

        parts = [
            f"CMD{assignment}CMD_ACK",
            f"MID{assignment}{parsed_cmd.get('MID', '')}",
            f"TID{assignment}{parsed_cmd.get('TID', '')}",
        ]
        
        if inst_name == 'START_LOT':
            parts.extend([
                f"DEVICE_NAME{assignment}{parsed_cmd.get('DEVICE_NAME', '')}",
                f"LOT_NAME{assignment}{parsed_cmd.get('LOT_NAME', '')}",
            ])
        elif inst_name == 'START_WAFER':
            # Only include WAFER_ID if it exists in the parsed command (even if empty)
            # Missing WAFER_ID: don't include the field
            # Empty WAFER_ID: include WAFER_ID= with empty value
            if 'WAFER_ID' in parsed_cmd:
                parts.append(f"WAFER_ID{assignment}{parsed_cmd.get('WAFER_ID', '')}")
        
        parts.extend([
            f"INST_NAME{assignment}{inst_name}",
            f"ECD{assignment}{ecd}",
            f"ETX{assignment}{etx}"
        ])
        
        return field_separator.join(parts)
    
    def _handle_command(self, command: str) -> str:
        """Route and handle incoming commands."""
        import inkdot_distance_handler
        from datetime import datetime
        # Parse command to check type
        parsed = self._parse_command(command)
        inst_name = parsed.get('INST_NAME', 'UNKNOWN').strip()
        
        # âœ… FORCE PASS MODE: If enabled, return success for all commands
        # BUT: Still require reference drawing for INKDOT_DISTANCE
        if self.main_window and hasattr(self.main_window, 'force_pass_check'):
            if self.main_window.force_pass_check.isChecked():
                logging.warning("ðŸ”´ FORCE PASS MODE ENABLED - Returning success for all commands")
                
                # Special case: INKDOT_DISTANCE still requires ref drawing, then return success
                if inst_name == 'INKDOT_DISTANCE':
                    logging.info("ðŸ“‹ INKDOT_DISTANCE - Still requesting reference drawing even in FORCE PASS mode")
                    # Show ref dialog (non-blocking) and return success immediately.
                    if self.main_window:
                        QtCore.QMetaObject.invokeMethod(
                            self.main_window,
                            'show_ref_dialog',
                            QtCore.Qt.QueuedConnection
                        )

                    # Do not wait for user to draw ref; respond immediately.
                    response = self._build_response(parsed, inst_name, 0)
                    logging.info(f"[FORCE_PASS] Immediate response (no wait) {response}")
                    return response

                # Ensure START_WAFER still updates UI and initializes wafer session
                # even when FORCE PASS mode is enabled. This prevents the server
                # from returning success-only without performing the side-effects
                # (UI labels, folder initialization) expected by external systems.
                if inst_name == 'START_WAFER':
                    logging.info("ðŸ”´ FORCE PASS MODE: still processing START_WAFER UI updates")
                    try:
                        # Reuse existing START_WAFER processing helper for validation
                        is_valid, response_full, wafer_id_ret = self._process_start_wafer(parsed)

                        if is_valid and self.main_window:
                            # update stored wafer/session info
                            control_map_val = getattr(self, '_current_control_map_name', None) or getattr(self.main_window, '_wafer_control_map_name', None)
                            device_val = getattr(self, '_wafer_device_name', None) or getattr(self.main_window, '_wafer_device_name', None)
                            lot_val = getattr(self, '_wafer_lot_name', None) or getattr(self.main_window, '_wafer_lot_name', None)

                            try:
                                if control_map_val and device_val and lot_val:
                                    self.main_window._ensure_lot_log_handler(control_map_val, device_val, lot_val, getattr(self, 'client_address', None))
                            except Exception as e:
                                logging.error(f"Failed to ensure lot folder for START_WAFER (force-pass): {e}")

                            # Store wafer_id and mark session ready
                            self.main_window._wafer_id = wafer_id_ret
                            self.main_window._wafer_session_ready = True
                            self.main_window._first_wafer_session_complete = True

                            # Thread-safe UI update
                            try:
                                QtCore.QMetaObject.invokeMethod(
                                    self.main_window,
                                    'set_wafer_label',
                                    QtCore.Qt.QueuedConnection,
                                    QtCore.Q_ARG(str, wafer_id_ret)
                                )
                            except Exception as e:
                                logging.error(f"Failed to update wafer label (force-pass): {e}")

                            # Initialize session folders on main thread
                            try:
                                QtCore.QMetaObject.invokeMethod(
                                    self.main_window,
                                    "_auto_initialize_wafer_session",
                                    QtCore.Qt.QueuedConnection,
                                )
                            except Exception as e:
                                logging.error(f"Failed to call _auto_initialize_wafer_session (force-pass): {e}")

                            # Update previous wafer tracker
                            self.main_window._prev_wafer_id = wafer_id_ret

                        # Build and return a success response for FORCE PASS
                        response = self._build_response(parsed, inst_name, 0)
                        logging.info(f"[FORCE_PASS] START_WAFER processed with UI updates: {response}")
                        return response
                    except Exception as e:
                        logging.error(f"Exception while processing START_WAFER in FORCE PASS: {e}")
                        # fall through to generic success response
                        response = self._build_response(parsed, inst_name, 0)
                        return response
                
                # For other commands: Return success without checks
                if inst_name == 'INSP_TEST':
                    # INSP_TEST response: ECD=0, ETX=0, RESULT=P
                    response = self._build_response(parsed, inst_name, 0, ref_drawn=True, etx_value=0)
                    # Append RESULT=P
                    response = response.replace(f"ETX{self._get_response_format().get('assignment', '=')}0", 
                                              f"ETX{self._get_response_format().get('assignment', '=')}0 RESULT{self._get_response_format().get('assignment', '=')}P")
                    logging.info(f"[FORCE_PASS] {response}")
                    return response
                elif inst_name == 'INSP_SKIP':
                    # INSP_SKIP response: ECD=0, ETX=0, RESULT=P
                    response = self._build_response(parsed, inst_name, 0, ref_drawn=True, etx_value=0)
                    response = response.replace(f"ETX{self._get_response_format().get('assignment', '=')}0", 
                                              f"ETX{self._get_response_format().get('assignment', '=')}0 RESULT{self._get_response_format().get('assignment', '=')}P")
                    logging.info(f"[FORCE_PASS] {response}")
                    return response
                elif inst_name != 'START_LOT':
                    # For other commands: ECD=0, ETX=0
                    response = self._build_response(parsed, inst_name, 0, ref_drawn=True, etx_value=0)
                    logging.info(f"[FORCE_PASS] {response}")
                    return response
        
        parsed = self._parse_command(command)
        inst_name = parsed.get('INST_NAME', '').strip()
        timestamp = datetime.now().isoformat()
        
        logging.info(f"[COMMAND_RECEIVE] {timestamp} {command}")
        
        if inst_name == 'START_LOT':
            control_map_name = parsed.get('CONTROL_MAP_NAME', '').strip()
            device_name = parsed.get('DEVICE_NAME', '').strip()
            lot_name = parsed.get('LOT_NAME', '').strip()
            
            is_valid, response, control_map_ret, device_name_ret, lot_name_ret, etx_code = self._process_start_lot(parsed)
            
            if is_valid and self.main_window:
                self.main_window._ensure_lot_log_handler(
                    control_map_ret,
                    device_name_ret,
                    lot_name_ret,
                    getattr(self, 'client_address', None)
                )
            
            if is_valid and self.main_window:
                # Store in main window for later use
                self.main_window._wafer_control_map_name = control_map_ret
                self.main_window._wafer_device_name = device_name_ret
                self.main_window._wafer_lot_name = lot_name_ret

                # Reset lot-specific START_WAFER tracking for the new lot
                self.main_window._start_wafer_count_by_lot = {}
                self.main_window._seen_wafer_ids_by_lot = {}
                self.main_window._wafer_result_summary = {}
                self.main_window._wafer_result_history = []
                self.main_window._wafer_generation_status = {}
                self.main_window._load_lot_summary_json_into_results(
                    lot_name=lot_name_ret,
                    device_name=device_name_ret,
                    control_map_name=control_map_ret,
                )
                try:
                    QtCore.QMetaObject.invokeMethod(
                        self.main_window,
                        'set_reink_mode_indicator',
                        QtCore.Qt.QueuedConnection,
                        QtCore.Q_ARG(bool, False)
                    )
                except Exception:
                    pass
                
                # Also store in ConnectionServer instance for INKDOT_DISTANCE lookup
                self._current_control_map_name = control_map_ret
                
                self.main_window._wafer_session_ready = False  # Not ready until START_WAFER succeeds

                # âœ… Set IDI lot active flag to prevent mode switching until END_LOT
                is_idi_mode = str(getattr(self.main_window, '_current_inspection_mode', 'IDI') or 'IDI').strip().lower() == 'idi'
                if is_idi_mode:
                    self.main_window._idi_lot_active = True
                    logging.info("ðŸ”’ IDI lot activated - mode switching disabled until END_LOT")

                try:
                    self.main_window._log_detection_control_state("START_LOT")
                except Exception as e:
                    logging.warning(f"Failed to log detection control state at START_LOT: {e}")

                # Update UI labels directly (thread-safe via Qt's internal mechanisms)
                try:
                    cm_val = control_map_ret
                    dn_val = device_name_ret
                    ln_val = lot_name_ret
                    # Use invokeMethod for thread-safe Qt calls from worker thread
                    QtCore.QMetaObject.invokeMethod(
                        self.main_window.info_control_map_lbl, 
                        "setText", 
                        QtCore.Qt.QueuedConnection,
                        QtCore.Q_ARG(str, f"ControlMap: {cm_val}")
                    )
                    QtCore.QMetaObject.invokeMethod(
                        self.main_window.info_device_lbl, 
                        "setText", 
                        QtCore.Qt.QueuedConnection,
                        QtCore.Q_ARG(str, f"Device: {dn_val}")
                    )
                    QtCore.QMetaObject.invokeMethod(
                        self.main_window.info_lot_lbl, 
                        "setText", 
                        QtCore.Qt.QueuedConnection,
                        QtCore.Q_ARG(str, f"Lot: {ln_val}")
                    )
                except Exception as e:
                    logging.error(f"Failed to update UI labels: {e}")
                # After START_LOT UI is updated, lock the inspection mode selection
                # (mode is chosen via top-bar toggle prior to START_LOT).
                try:
                    if self.main_window:
                        # âœ… REMOVED: Mode toggle is always available - user can switch anytime
                        logging.info("âœ… START_LOT received - Mode toggle REMAINS ENABLED (user can switch anytime)")
                        # Reflect current mode in the UI label
                        try:
                            cur_mode = getattr(self.main_window, '_current_inspection_mode', 'IDI')
                            QtCore.QMetaObject.invokeMethod(
                                self.main_window.mode_lbl,
                                'setText',
                                QtCore.Qt.QueuedConnection,
                                QtCore.Q_ARG(str, f"Mode: {cur_mode} Mode")
                            )
                        except Exception:
                            pass

                        # START_LOT will not show a ref dialog immediately.
                        # Reference drawing should be requested only by the next INKDOT_DISTANCE command.
                        logging.info("ðŸ“‹ START_LOT received - reference drawing will be triggered by the next INKDOT_DISTANCE command only")
                        
                        # In Die Count mode, prepare CMAP visualization folder immediately after START_LOT
                        try:
                            is_die_count = str(getattr(self.main_window, '_current_inspection_mode', 'IDI') or 'IDI').strip().lower() == 'die count'
                            if is_die_count:
                                # Create lot folder early at START_LOT for IDC.
                                # Save to: \\myse02nfcifs\ISMF_InkDot\IDC\Data\<TINK>\<ControlMap>\<Device>\<Lot>
                                if hasattr(self.main_window, '_wafer_device_name') and self.main_window._wafer_device_name and hasattr(self.main_window, '_wafer_lot_name') and self.main_window._wafer_lot_name:
                                    clean_control_map = control_map_ret.replace("FET_", "")
                                    idc_data_root = r"\\myse02nfcifs\ISMF_InkDot\IDC\Data"
                                    tink_folder = os.path.join(idc_data_root, TINK_ID)
                                    control_map_folder = os.path.join(tink_folder, clean_control_map)
                                    device_folder = os.path.join(control_map_folder, self.main_window._wafer_device_name)
                                    lot_folder_path = os.path.join(device_folder, self.main_window._wafer_lot_name)
                                    os.makedirs(lot_folder_path, exist_ok=True)
                                    
                                    # Store lot folder path in main_window so CMAP generation can use it
                                    self.main_window._idc_lot_folder_path = lot_folder_path
                                    logging.info(f"âœ… Die Count: Lot folder created at START_LOT: {lot_folder_path}")
                                    logging.info(f"âœ… Stored lot folder path for CMAP generation: {lot_folder_path}")
                                    
                                    # If CMAP files already exist, copy them to lot folder
                                    try:
                                        import shutil
                                        files_copied = False

                                        cfg_cm = (self.config or {}).get('control_map', {}) if isinstance((self.config or {}).get('control_map', {}), dict) else {}
                                        output_root = str(cfg_cm.get('new_cmap') or r"\\myse01ws2016\Setup_CM").strip()
                                        output_root = os.path.normpath(os.path.expandvars(os.path.expanduser(output_root)))

                                        # Try multiple possible locations for cmap.xml
                                        temp_cmap = os.path.join(output_root, f"{clean_control_map}_IDC", 'cmap.xml')
                                        logging.debug(f"ðŸ” Checking for cmap.xml at: {temp_cmap}")
                                        
                                        if os.path.exists(temp_cmap):
                                            lot_cmap_path = os.path.join(lot_folder_path, 'cmap.xml')
                                            logging.info(f"ðŸ“‹ Copying cmap.xml FROM: {temp_cmap}")
                                            logging.info(f"ðŸ“‹ Copying cmap.xml TO: {lot_cmap_path}")
                                            
                                            shutil.copy2(temp_cmap, lot_cmap_path)
                                            
                                            # VERIFY file exists after copy
                                            if os.path.exists(lot_cmap_path):
                                                file_size = os.path.getsize(lot_cmap_path)
                                                logging.info(f"âœ… VERIFIED: cmap.xml exists in lot folder. Size: {file_size} bytes")
                                                files_copied = True
                                            else:
                                                logging.error(f"âŒ FAILED: cmap.xml copy verification - file not found!")
                                        else:
                                            logging.info(f"â„¹ï¸ cmap.xml not found at source: {temp_cmap}")
                                        
                                        if not files_copied:
                                            logging.info(f"â„¹ï¸ CMAP files not found yet at START_LOT - will be copied after generation")
                                    except Exception as e:
                                        logging.error(f"âŒ Error checking/copying existing CMAP files at START_LOT: {e}")
                                        import traceback
                                        logging.error(f"Traceback: {traceback.format_exc()}")
                        except Exception as e:
                            logging.debug(f"âš ï¸ Could not prepare Die Count lot folder at START_LOT: {e}")
                except Exception as e:
                    logging.error(f"Failed to lock inspection mode after START_LOT: {e}")

                status = "SUCCESS"
            else:
                status = "FAILED"
            
            logging.info(response)
            return response
        
        elif inst_name == 'START_WAFER':
            wafer_id = parsed.get('WAFER_ID', '').strip()
            
            is_valid, response, wafer_id_ret = self._process_start_wafer(parsed)
            
            if is_valid and self.main_window:
                # Ensure lot folder/log is opened for the current lot/control map/device
                control_map_val = getattr(self, '_current_control_map_name', None) or getattr(self.main_window, '_wafer_control_map_name', None)
                device_val = getattr(self, '_wafer_device_name', None) or getattr(self.main_window, '_wafer_device_name', None)
                lot_val = getattr(self, '_wafer_lot_name', None) or getattr(self.main_window, '_wafer_lot_name', None)
                try:
                    if control_map_val and device_val and lot_val:
                        self.main_window._ensure_lot_log_handler(control_map_val, device_val, lot_val, getattr(self, 'client_address', None))
                except Exception as e:
                    logging.error(f"Failed to ensure lot folder for START_WAFER: {e}")
                # Capture the real previous wafer before overwriting app state.
                previous_wafer_id = getattr(self.main_window, '_prev_wafer_id', None) or getattr(self.main_window, '_wafer_id', None)
                # Check if this is a NEW wafer ID (different from previous)
                is_new_wafer = wafer_id_ret != self.main_window._prev_wafer_id
                
                # Store wafer_id and mark session as ready
                self.main_window._wafer_id = wafer_id_ret
                self.main_window._wafer_session_ready = True  # References drawn, now ready!
                current_mode = str(getattr(self.main_window, '_current_inspection_mode', 'IDI') or 'IDI').strip().lower()
                snapshot_modes = {'idi', 'idc', 'die count'}
                self.main_window._pending_start_wafer_snapshot = current_mode in snapshot_modes
                self.main_window._first_wafer_session_complete = True  # Mark first session complete

                # REINK mode: in IDI mode, if the same wafer ID appears again under the same lot.
                try:
                    current_lot_key = (getattr(self.main_window, '_wafer_lot_name', None) or lot_val or '').strip()
                    seen_by_lot = getattr(self.main_window, '_seen_wafer_ids_by_lot', None)
                    if not isinstance(seen_by_lot, dict):
                        seen_by_lot = {}
                        self.main_window._seen_wafer_ids_by_lot = seen_by_lot

                    lot_seen = seen_by_lot.get(current_lot_key)
                    if not isinstance(lot_seen, set):
                        lot_seen = set()
                        seen_by_lot[current_lot_key] = lot_seen

                    is_reink_same_wafer = wafer_id_ret in lot_seen
                    lot_seen.add(wafer_id_ret)

                    show_reink = (current_mode == 'idi') and is_reink_same_wafer
                    prev_reink_state = bool(getattr(self.main_window, '_reink_mode_active', False))
                    QtCore.QMetaObject.invokeMethod(
                        self.main_window,
                        'set_reink_mode_indicator',
                        QtCore.Qt.QueuedConnection,
                        QtCore.Q_ARG(bool, bool(show_reink))
                    )
                    if prev_reink_state != bool(show_reink):
                        if show_reink:
                            logging.info(
                                f"[MODE_CHANGE] ðŸ” REINK MODE ENABLED (START_WAFER repeat in lot='{current_lot_key}', wafer='{wafer_id_ret}')"
                            )
                        else:
                            logging.info(
                                f"[MODE_CHANGE] ðŸ” REINK MODE DISABLED (new wafer in lot='{current_lot_key}', wafer='{wafer_id_ret}')"
                            )
                except Exception as e:
                    logging.warning(f"Failed to evaluate REINK mode for START_WAFER: {e}")
                
                # Capture the real previous wafer before overwriting app state.
                previous_wafer_id = getattr(self.main_window, '_prev_wafer_id', None) or getattr(self.main_window, '_wafer_id', None)
                if previous_wafer_id and str(previous_wafer_id).strip() != str(wafer_id_ret).strip():
                    try:
                        QtCore.QMetaObject.invokeMethod(
                            self.main_window,
                            '_flush_previous_wafer_reports',
                            QtCore.Qt.QueuedConnection,
                            QtCore.Q_ARG(str, previous_wafer_id),
                            QtCore.Q_ARG(str, 'START_WAFER')
                        )
                    except Exception as e:
                        logging.warning(f"âš ï¸ Failed to queue previous wafer reports flush on START_WAFER: {e}")

                # Step 1: Update UI labels via main thread (thread-safe)
                try:
                    # Use MainWindow thread-safe slot to avoid race when label not yet created
                    QtCore.QMetaObject.invokeMethod(
                        self.main_window,
                        'set_wafer_label',
                        QtCore.Qt.QueuedConnection,
                        QtCore.Q_ARG(str, wafer_id_ret)
                    )
                except Exception as e:
                    logging.error(f"Failed to update wafer label via set_wafer_label: {e}")
                
                # Step 2: Create/initialize folder structure
                QtCore.QMetaObject.invokeMethod(
                    self.main_window,
                    "_auto_initialize_wafer_session",
                    QtCore.Qt.QueuedConnection
                )

                self.main_window._wafer_id = wafer_id_ret
                self.main_window._prev_wafer_id = wafer_id_ret
                status = "SUCCESS"
            else:
                status = "FAILED"
            
            logging.info(response)
            return response
        
        elif inst_name == 'INSP_TEST':
            pos = parsed.get('POS', '').strip()
            current_mode = str(getattr(self.main_window, '_current_inspection_mode', 'IDI') or 'IDI').strip().lower() if self.main_window else 'idi'
            is_snapshot_mode = current_mode in ('idi', 'idc', 'die count')

            if self.main_window and is_snapshot_mode and getattr(self.main_window, '_pending_start_wafer_snapshot', False):
                try:
                    self.main_window._maybe_save_start_wafer_snapshot()
                except Exception as e:
                    logging.warning(f"âš ï¸ Failed to save pending START_WAFER snapshot on INSP_TEST: {e}")
            
            # Route to inspection handler
            inspection_handler = inkdot_distance_handler.get_inspection_handler()
            inspection_handler.main_window = self.main_window  # Ensure main_window reference is set
            # Call handler and tolerate different return shapes to avoid unpack errors
            try:
                handler_ret = inspection_handler.process_command(command)
                if isinstance(handler_ret, tuple):
                    if len(handler_ret) == 4:
                        is_valid, error_code, response, msg = handler_ret
                    elif len(handler_ret) == 5:
                        # Backwards/alternate shape includes extra etx/status - ignore extra
                        is_valid, error_code, response, msg, _ = handler_ret
                    else:
                        logging.error(f"Unexpected handler return shape for INSP_TEST: len={len(handler_ret)}")
                        raise ValueError("Unexpected handler return shape")
                else:
                    # Handler returned a single response string
                    is_valid = True
                    error_code = 0
                    response = str(handler_ret)
                    msg = "OK"
            except Exception as e:
                # Log full exception and re-raise to trigger response error fallback upstream
                logging.exception(f"Exception while processing INSP_TEST: {e}")
                raise
            
            status = "SUCCESS" if is_valid else "FAILED"
            logging.info(response)
            
            # Reload model after responding to INSP_TEST
            if hasattr(self, "_load_model"):
                try:
                    QtCore.QTimer.singleShot(0, self._load_model)
                except Exception:
                    try:
                        QtCore.QMetaObject.invokeMethod(self, "_load_model", QtCore.Qt.QueuedConnection)
                    except Exception:
                        self._load_model()
            
            # Frame display is handled via _handle_inspection_failure signal
            # which is invoked by the inspection handler when RESULT=F
            
            return response
        
        elif inst_name == 'INSP_SKIP':
            pos = parsed.get('POS', '').strip()
            current_mode = str(getattr(self.main_window, '_current_inspection_mode', 'IDI') or 'IDI').strip().lower() if self.main_window else 'idi'
            is_snapshot_mode = current_mode in ('idi', 'idc', 'die count')

            if self.main_window and is_snapshot_mode and getattr(self.main_window, '_pending_start_wafer_snapshot', False):
                try:
                    self.main_window._maybe_save_start_wafer_snapshot()
                except Exception as e:
                    logging.warning(f"âš ï¸ Failed to save pending START_WAFER snapshot on INSP_SKIP: {e}")

            # Route to inspection handler
            inspection_handler = inkdot_distance_handler.get_inspection_handler()
            inspection_handler.main_window = self.main_window  # Ensure main_window reference is set
            # Call handler and tolerate different return shapes to avoid unpack errors
            try:
                handler_ret = inspection_handler.process_command(command)
                if isinstance(handler_ret, tuple):
                    if len(handler_ret) == 4:
                        is_valid, error_code, response, msg = handler_ret
                    elif len(handler_ret) == 5:
                        # Backwards/alternate shape includes extra etx/status - ignore extra
                        is_valid, error_code, response, msg, _ = handler_ret
                    else:
                        logging.error(f"Unexpected handler return shape for INSP_SKIP: len={len(handler_ret)}")
                        raise ValueError("Unexpected handler return shape")
                else:
                    # Handler returned a single response string
                    is_valid = True
                    error_code = 0
                    response = str(handler_ret)
                    msg = "OK"
            except Exception as e:
                logging.exception(f"Exception while processing INSP_SKIP: {e}")
                raise
            
            status = "SUCCESS" if is_valid else "FAILED"
            logging.info(response)
            
            # Reload model after responding to INSP_SKIP
            if hasattr(self, "_load_model"):
                try:
                    QtCore.QTimer.singleShot(0, self._load_model)
                except Exception:
                    try:
                        QtCore.QMetaObject.invokeMethod(self, "_load_model", QtCore.Qt.QueuedConnection)
                    except Exception:
                        self._load_model()
            
            return response
        
        elif inst_name == 'END_LOT':
            lot_name = parsed.get('LOT_NAME', '').strip()

            # Add short-lived file handler to capture END_LOT flow and unexpected errors
            end_lot_log = None
            try:
                root_logger = logging.getLogger()
                end_lot_log = logging.FileHandler('end_lot_flow.log', encoding='utf-8')
                end_lot_log.setLevel(logging.DEBUG)
                end_lot_formatter = logging.Formatter('[%(asctime)s] [%(levelname)s] %(message)s', datefmt='%Y-%m-%d %H:%M:%S')
                end_lot_log.setFormatter(end_lot_formatter)
                root_logger.addHandler(end_lot_log)
                logging.debug("[END_LOT] Started end_lot_flow.log capture")
            except Exception:
                logging.exception("Failed to attach end_lot_flow.log handler")

            # Route to END_LOT handler (catch exceptions to avoid crashing)
            end_lot_handler = inkdot_distance_handler.get_end_lot_handler()
            end_lot_handler.main_window = self.main_window  # Ensure main_window reference is set
            if self.main_window:
                self.main_window._end_lot_counting_active = True
                try:
                    QtCore.QMetaObject.invokeMethod(
                        self.main_window,
                        'show_end_lot_loading',
                        QtCore.Qt.QueuedConnection,
                        QtCore.Q_ARG(str, 'Counting final wafer and preparing lot summary...'),
                        QtCore.Q_ARG(int, 0)
                    )
                except Exception:
                    logging.debug('Could not show END_LOT counting dialog', exc_info=True)
            try:
                is_valid, error_code, response, msg = end_lot_handler.process_command(command)
            except Exception as e:
                logging.exception(f"Exception while processing END_LOT: {e}")
                is_valid, error_code, response, msg = False, 1, '', f"Exception: {e}"
            finally:
                if self.main_window:
                    try:
                        QtCore.QMetaObject.invokeMethod(
                            self.main_window,
                            '_update_wafer_result_list',
                            QtCore.Qt.QueuedConnection
                        )
                        lot_status = getattr(end_lot_handler, '_last_lot_json_status', None)
                        completion_deferred = bool(
                            is_valid
                            and isinstance(lot_status, dict)
                            and str(lot_status.get('status', '')).upper() == 'DEFERRED'
                        )
                        completion_success = bool(
                            is_valid
                            and isinstance(lot_status, dict)
                            and str(lot_status.get('status', '')).upper() == 'SUCCESS'
                        )
                        if completion_success:
                            completion_message = str(lot_status.get('message') or 'Lot reports and summary were created successfully.')
                        else:
                            failure_message = lot_status.get('message') if isinstance(lot_status, dict) else None
                            completion_message = str(
                                failure_message
                                or msg
                                or 'Lot reports or summary could not be completed. Check the log.'
                            )
                        self.main_window._last_lot_json_status = {
                            **(lot_status if isinstance(lot_status, dict) else {}),
                            'status': (
                                'SUCCESS' if completion_success else
                                'DEFERRED' if completion_deferred else
                                'FAIL'
                            ),
                            'message': completion_message,
                        }
                        QtCore.QMetaObject.invokeMethod(
                            self.main_window,
                            'update_end_lot_loading',
                            QtCore.Qt.QueuedConnection,
                            QtCore.Q_ARG(str, 'Lot counting finished. See the result.'),
                            QtCore.Q_ARG(int, 100)
                        )
                        QtCore.QMetaObject.invokeMethod(
                            self.main_window,
                            'show_end_lot_result',
                            QtCore.Qt.QueuedConnection,
                            QtCore.Q_ARG(
                                str,
                                'SUCCESS' if completion_success else 'DEFERRED' if completion_deferred else 'FAIL',
                            ),
                            QtCore.Q_ARG(str, completion_message),
                        )
                    except Exception:
                        logging.debug('Could not finish END_LOT counting dialog/update', exc_info=True)
                    finally:
                        self.main_window._end_lot_counting_active = False

            # âœ… Clear IDI lot active flag when END_LOT succeeds so user can switch modes
            if is_valid and self.main_window:
                self.main_window._idi_lot_active = False
                logging.info("ðŸ”“ IDI lot ended - mode switching re-enabled")

            status = "SUCCESS" if is_valid else "FAILED"
            # Clear inkdot result UI when lot ends
            try:
                if is_valid and self.main_window and hasattr(self.main_window, 'info_inkdot_result_lbl'):
                    # clear selected value and UI label (thread-safe)
                    try:
                        self.main_window._selected_inkdot_result = None
                    except Exception:
                        pass
                    try:
                        QtCore.QMetaObject.invokeMethod(
                            self.main_window.info_inkdot_result_lbl,
                            'setText',
                            QtCore.Qt.QueuedConnection,
                            QtCore.Q_ARG(str, "Inkdot: -")
                        )
                    except Exception:
                        pass
            except Exception:
                pass

            # Handle connection close based on clear success
            if is_valid:
                # SUCCESS: schedule immediate disconnect (tiny positive delay so loop triggers)
                logging.info(f"âœ… END_LOT: Clear successful - scheduling immediate disconnect")
                try:
                    self.schedule_disconnect(0.01)
                except Exception:
                    logging.exception('Failed to schedule immediate disconnect; forcing immediate mark')
                    try:
                        from datetime import datetime
                        self._scheduled_disconnect_at = datetime.now()
                    except Exception:
                        pass
            else:
                # FAILURE: do not automatically close the connection.
                logging.warning("âš ï¸ END_LOT: Clear failed - connection will remain open until remote closes (no automatic timeout)")

            logging.info(response)

            # Remove temporary end_lot file handler if added
            try:
                if end_lot_log is not None:
                    logging.getLogger().removeHandler(end_lot_log)
                    end_lot_log.close()
                    logging.debug("[END_LOT] Removed end_lot_flow.log handler")
            except Exception:
                logging.exception("Failed to remove end_lot_flow.log handler")

            return response
        
        elif inst_name == 'INKDOT_DISTANCE':
            # In Die Count mode: references are already drawn after control map prompt (no need to ask again)
            # In IDI mode: show standard reference drawing dialog with inkdot position selector
            if self.main_window:
                current_mode = getattr(self.main_window, '_current_inspection_mode', 'IDI')
                
                force_pass_requested = getattr(self.main_window, '_pending_force_pass_inkdot_distance', False)
                if current_mode == 'Die Count':
                    # âœ… Die Count mode: Refs are already drawn after control map name prompt
                    # Wait only for the number of refs the operator selected (or timeout gracefully).
                    logging.info("ðŸ“‹ INKDOT_DISTANCE in Die Count mode: refs already drawn after control map prompt (checking...)")
                    
                    required_ref_count = self.main_window._get_required_ref_count()

                    # Wait for the selected number of IDC refs (with timeout for safety)
                    timeout_sec = 30
                    start_wait = time.time()
                    refs_ready = False
                    while True:
                        drawn_ref_count = self.main_window.count_drawn_refs()
                        refs_ready = self.main_window._required_refs_drawn()
                        if refs_ready:
                            logging.info(
                                "âœ… Selected IDC refs drawn (%s/%s) - proceeding to respond to INKDOT_DISTANCE",
                                drawn_ref_count,
                                required_ref_count,
                            )
                            break
                        if getattr(self.main_window, '_pending_force_pass_inkdot_distance', False):
                            logging.info("ðŸŸ¡ Force pass requested during Die Count INKDOT_DISTANCE wait - skipping reference drawing")
                            break
                        elapsed = time.time() - start_wait
                        if elapsed > timeout_sec:
                            logging.warning(
                                "âš ï¸ INKDOT_DISTANCE timeout waiting for %s refs (have %s, waited %.1fs) - aborting; operator can use Track In to enter a control map and draw refs",
                                required_ref_count,
                                drawn_ref_count,
                                elapsed,
                            )
                            break
                        time.sleep(0.1)

                    if not refs_ready:
                        try:
                            parsed = self._parse_command(command)
                            if self.main_window:
                                try:
                                    self.main_window._selected_inkdot_result = None
                                except Exception:
                                    pass
                                try:
                                    self.main_window._pending_force_pass_inkdot_distance = False
                                except Exception:
                                    pass
                            response = self._build_response(parsed, 'INKDOT_DISTANCE', ecd=1)
                            logging.error(f"âŒ INKDOT_DISTANCE aborted: IDC refs are missing after {timeout_sec}s. Use Track In to enter the control map and draw refs. Response={response}")
                            return response
                        except Exception:
                            logging.exception('Error while aborting INKDOT_DISTANCE after missing refs timeout')
                            parsed = self._parse_command(command)
                            return self._build_response(parsed, 'INKDOT_DISTANCE', ecd=1)

                    # Show confirmation dialog after refs are drawn, before allowing INKDOT_DISTANCE to proceed
                    if self.main_window:
  
                        # Ensure we have a control map name set; if not, ask operator now
                        cm_name = getattr(self.main_window, '_wafer_control_map_name', None) or getattr(self, '_current_control_map_name', None)
                        if not cm_name:
                            logging.warning('INKDOT_DISTANCE has no control map; operator must click Track In to enter one.')
                            response = self._build_response(self._parse_command(command), 'INKDOT_DISTANCE', ecd=1)
                            return response
                        control_map_name = cm_name or getattr(self, '_current_control_map_name', None) or 'UNKNOWN'
                        # CMap already generated after ref drawing; do not generate or block here.
                        generated_path = getattr(self, '_idc_cmap_generated_path', None)
                        if generated_path:
                            logging.info(f"ðŸ“‹ IDC cmap already generated for {control_map_name}: {generated_path}")
                        else:
                            logging.info(f"ðŸ“‹ IDC cmap not found yet for {control_map_name}; automatic generation occurs after ref drawing.")

                    # Set POS to 0 for Die Count mode (no inkdot position selector)
                    self.main_window._selected_inkdot_result = 0
                    
                else:
                    # IDI mode: standard reference drawing with inkdot position selector
                    logging.info("ðŸ“‹ INKDOT_DISTANCE in IDI mode: requesting reference dialog")
                    if force_pass_requested:
                        logging.info("ðŸŸ¡ Force pass already requested before IDI ref drawing - skipping reference drawing")
                    else:
                        QtCore.QMetaObject.invokeMethod(
                            self.main_window,
                            'show_ref_dialog',
                            QtCore.Qt.QueuedConnection
                        )
                        
                    # Wait for ref to be drawn (no timeout)
                    while True:
                        ref1_drawn = getattr(self.main_window, '_saved_ref_box1', None) is not None
                        if ref1_drawn:
                            logging.info("âœ… Ref1 drawn - proceeding to load model and respond")
                            break
                        if getattr(self.main_window, '_pending_force_pass_inkdot_distance', False):
                            logging.info("ðŸŸ¡ Force pass requested during IDI INKDOT_DISTANCE wait - skipping reference drawing")
                            break
                        time.sleep(0.1)
                        
                    # Load model if not already loaded (IDI only)
                    if not force_pass_requested:
                        try:
                            if getattr(self.main_window, 'detector', None) is None:
                                logging.info("ðŸ”„ Loading model before responding to INKDOT_DISTANCE")
                                # Invoke model loading on main thread via Qt signal
                                QtCore.QMetaObject.invokeMethod(
                                    self.main_window,
                                    '_load_model',
                                    QtCore.Qt.BlockingQueuedConnection
                                )
                                # Wait for model to load (max 30 seconds)
                                load_start = time.time()
                                while time.time() - load_start < 30:
                                    if getattr(self.main_window, 'detector', None) is not None:
                                        logging.info("âœ… Model loaded")
                                        break
                                    if getattr(self.main_window, '_pending_force_pass_inkdot_distance', False):
                                        logging.info("ðŸŸ¡ Force pass requested while loading model - skipping further load wait")
                                        break
                                    time.sleep(0.5)
                        except Exception as e:
                            logging.error(f"Error loading model: {e}")
                    else:
                        logging.info("ðŸŸ¡ Force pass already requested before IDI ref drawing - skipping reference drawing and model load")
            
            # Now process and respond to INKDOT_DISTANCE
            inkdot_handler = inkdot_distance_handler.get_inkdot_distance_handler()
            inkdot_handler.config = self.config or {}
            inkdot_handler.main_window = self.main_window
            is_valid, error_code, response, msg = inkdot_handler.process_command(command, self._current_control_map_name)

            # âœ… FORCE PASS override for INKDOT_DISTANCE
            if self.main_window and getattr(self.main_window, '_pending_force_pass_inkdot_distance', False):
                parsed = self._parse_command(command)
                response = self._build_response(parsed, 'INKDOT_DISTANCE', ecd=0, etx_value=1)
                logging.info(
                    "ðŸŸ¢ FORCE PASS ACTIVE: Overriding INKDOT_DISTANCE response for MID=%s TID=%s -> %s",
                    parsed.get('MID', ''), parsed.get('TID', ''), response
                )
                is_valid = True
                error_code = 0
                msg = "Force pass activated - INKDOT_DISTANCE successful"
                # Reset the flag after use
                self.main_window._pending_force_pass_inkdot_distance = False
                logging.info("ðŸ”„ Force pass flag reset for next command")

            status = "SUCCESS" if is_valid else "FAILED"
            logging.info(response)

            # Update inkdot result label from selected value or handler fallback
            try:
                if self.main_window and hasattr(self.main_window, 'info_inkdot_result_lbl'):
                    val = getattr(self.main_window, '_selected_inkdot_result', None)
                    # If handler returned a RESULT field in msg/response, prefer that
                    if val is None:
                        # try to parse RESULT from response string
                        m = re.search(r"RESULT=([0-9Pp]+)", response)
                        if m:
                            txt_val = m.group(1)
                            txt = f"Inkdot Position: {txt_val}"
                        else:
                            txt = "Inkdot Position: -"
                    else:
                        txt = f"Inkdot Position: {int(val)}"

                    QtCore.QMetaObject.invokeMethod(
                        self.main_window.info_inkdot_result_lbl,
                        'setText',
                        QtCore.Qt.QueuedConnection,
                        QtCore.Q_ARG(str, txt)
                    )
            except Exception:
                pass

            return response
        
        elif inst_name == 'INKDOT_LOCATION':
            # Route to INKDOT_LOCATION handler
            inkdot_location_handler = inkdot_distance_handler.get_inkdot_location_handler()
            inkdot_location_handler.main_window = self.main_window  # Ensure main_window reference is set
            is_valid, error_code, response, msg = inkdot_location_handler.process_command(command)
            
            status = "SUCCESS" if is_valid else "FAILED"
            logging.info(response)
            return response
        
        else:
            # Unknown command - log and return generic response
            response = self._build_response(parsed, inst_name, 99)
            status = "FAILED"
            logging.info(response)
            return response
    
    def _run_server(self):
        """Main server loop with comprehensive connection and command logging."""
        import socket
        import time
        from datetime import datetime

        while self.running:
            try:
                self.server_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                self.server_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                self.server_socket.bind((self.host, self.port))
                self.server_socket.listen(1)

                logging.debug(f"âœ… Server listening on {self.host}:{self.port}")

                while self.running:
                    try:
                        self.server_socket.settimeout(1.0)
                        client_socket, client_address = self.server_socket.accept()
                        
                        # Create a new log file for this connection session
                        # Log path: \\myse02nfcifs\ISMF_InkDot\Log\TINK_ID\YYYYMMDD.log
                        log_date = datetime.now().strftime("%Y%m%d")
                        connection_log_name = f"{log_date}.log"
                        connection_log_path = os.path.join(LOG_DIR, connection_log_name)
                        
                        logging.debug(f"[DEBUG] Connection accepted from {client_address}")
                        logging.debug(f"[DEBUG] LOG_DIR: {LOG_DIR}")
                        logging.debug(f"[DEBUG] Connection log path: {connection_log_path}")
                        
                        # Ensure LOG_DIR exists - try UNC path first, fallback to local
                        log_dir_to_use = LOG_DIR
                        try:
                            os.makedirs(LOG_DIR, exist_ok=True)
                            # Test write permission by trying to create a test file
                            test_file = os.path.join(LOG_DIR, ".write_test")
                            with open(test_file, "w") as f:
                                f.write("test")
                            os.remove(test_file)
                            logging.debug(f"[DEBUG] Log directory verified (writable): {LOG_DIR}")
                        except Exception as e:
                            logging.debug(f"[DEBUG] Failed to use UNC path {LOG_DIR}: {e}")
                            logging.debug(f"[DEBUG] Falling back to local logs directory")
                            # Fallback to local logs directory
                            local_logs_dir = os.path.join(APP_DIR, "logs", TINK_ID)
                            os.makedirs(local_logs_dir, exist_ok=True)
                            log_dir_to_use = local_logs_dir
                            connection_log_path = os.path.join(local_logs_dir, connection_log_name)
                            logging.debug(f"[DEBUG] Using fallback log directory: {log_dir_to_use}")
                        
                        # Remove old file handlers for this connection
                        for h in list(logging.getLogger().handlers):
                            if isinstance(h, logging.FileHandler) and connection_log_path in h.baseFilename:
                                logging.getLogger().removeHandler(h)
                                h.close()
                        
                        # Add new file handler for this connection (append mode to preserve existing logs)
                        try:
                            formatter = logging.Formatter("%(asctime)s - %(levelname)s - %(message)s")
                            connection_handler = logging.FileHandler(connection_log_path, mode="a", encoding="utf-8")
                            connection_handler.setFormatter(formatter)
                            
                            class ConnectionLogFilter(logging.Filter):
                                def filter(self, record):
                                    if record.levelno != logging.INFO:
                                        return False
                                    msg = record.getMessage()
                                    allowed_tokens = [
                                        "ðŸ“‹ Detection Controls State",
                                        "[COMMAND_RECEIVE]",
                                        "[COMMAND_RECEIVED]",
                                        "[RESPONSE_SENT]",
                                        "[RESPONSE_SENT_TO_MAPPER]",
                                        "[MODE_CHANGE]",
                                        "ðŸ”˜ Mode toggled",
                                        "ðŸ”˜ Mode change confirmed"
                                    ]
                                    return any(token in msg for token in allowed_tokens)

                            connection_handler.addFilter(ConnectionLogFilter())
                            logging.getLogger().addHandler(connection_handler)
                            connection_handler.flush()
                            logging.debug(f"[DEBUG] Log file handler created successfully at: {connection_log_path}")

                        except Exception as e:
                            logging.error(f"Failed to create log file {connection_log_path}: {e}")
                        
                        logging.info(f"\n{'='*80}")
                        logging.info(f"[CONNECTION_SESSION_START]")
                        logging.info(f"  [LOG_FILE] {connection_log_path}")
                        logging.info(f"  [TIMESTAMP] {datetime.now().isoformat()}")
                        logging.info(f"{'='*80}\n")
                        logging.getLogger().handlers[-1].flush()
                        
                        self.client_connected = True
                        self.client_address = client_address
                        if self.main_window:
                            QtCore.QMetaObject.invokeMethod(
                                self.main_window,
                                "_update_network_status_labels",
                                QtCore.Qt.QueuedConnection
                            )

                        connection_time = datetime.now().isoformat()
                        client_ip = client_address[0]
                        client_port = client_address[1]
                        
                        server_name = socket.gethostname()
                        logging.info(f"\n[CONNECTION_ESTABLISHED]")
                        logging.info(f"  [SERVER_HOST] {server_name}")
                        logging.info(f"  [SERVER_BIND] {self.host}:{self.port}")
                        logging.info(f"  [TIMESTAMP] {connection_time}")
                        logging.info(f"  [CLIENT_IP] {client_ip}")
                        logging.info(f"  [CLIENT_PORT] {client_port}")
                        logging.info(f"  [CONNECTION_STATUS] External software connected")

                        # Enable TCP Keepalive to detect dead connections early
                        # This prevents "ghost" connections and keeps the link alive
                        try:
                            client_socket.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
                            
                            # Windows-specific TCP keepalive settings (15 seconds idle before probes)
                            # Shorter idle time detects dead connections faster
                            if hasattr(socket, 'TCP_KEEPIDLE'):
                                client_socket.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE, 15)
                            if hasattr(socket, 'TCP_KEEPINTVL'):
                                client_socket.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPINTVL, 3)
                            if hasattr(socket, 'TCP_KEEPCNT'):
                                client_socket.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPCNT, 5)
                            
                            # Disable Nagle's algorithm for faster response (TCP_NODELAY)
                            client_socket.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                            
                            # Set send buffer size for more reliable transmission
                            client_socket.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 65536)
                            client_socket.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 65536)
                            
                            logging.debug(f"[SOCKET_CONFIG] TCP keepalive and optimization settings applied")
                        except Exception as e:
                            logging.warning(f"[SOCKET_CONFIG] Could not apply all socket options: {e}")
                        
                        # Keep socket blocking with keepalive; do NOT enforce an application-level socket timeout
                        # per configuration â€” connection is closed only when remote side closes or keepalive detects failure.
                        logging.info(f"[SOCKET_CONFIG] Using TCP keepalive; no application socket timeout configured")
                        
                        command_count = 0
                        last_activity_time = datetime.now()
                        # Read heartbeat interval from config (0 or <=0 disables heartbeat)
                        network_cfg = self.config.get("network", {}) if isinstance(self.config.get("network", {}), dict) else {}
                        try:
                            heartbeat_interval = float(network_cfg.get("heartbeat_interval", 45.0) or 0.0)
                        except Exception:
                            heartbeat_interval = 45.0
                        last_heartbeat_time = datetime.now()
                        heartbeat_count = 0

                        while self.client_connected:
                            try:
                                # Check if we need to send a heartbeat ping
                                current_time = datetime.now()
                                time_since_heartbeat = (current_time - last_heartbeat_time).total_seconds()
                                time_since_activity = (current_time - last_activity_time).total_seconds()
                                
                                # If heartbeat is enabled and no activity for interval, send heartbeat to keep connection alive
                                if (heartbeat_interval > 0 and 
                                    time_since_heartbeat > heartbeat_interval and 
                                    time_since_activity > heartbeat_interval):
                                    try:
                                        # Send a heartbeat/keepalive marker
                                        heartbeat = "HEARTBEAT=PING\n"
                                        client_socket.sendall(heartbeat.encode('utf-8'))
                                        heartbeat_count += 1
                                        last_heartbeat_time = datetime.now()
                                        logging.info(f"[HEARTBEAT_SENT] #{heartbeat_count} to {client_ip}:{client_port}")
                                    except Exception as e:
                                        logging.warning(f"[HEARTBEAT_FAILED]: {e}")
                                        # Continue - don't close connection on heartbeat failure
                                
                                data = client_socket.recv(1024)
                                if data:
                                    last_activity_time = datetime.now()
                                    command = data.decode('utf-8', errors='ignore').strip()
                                
                                # Skip heartbeat responses
                                if command.startswith("HEARTBEAT"):
                                    logging.debug(f"[HEARTBEAT_RESPONSE] Received heartbeat response from {client_ip}")
                                    continue
                                    
                                if command:  # Only process non-empty commands
                                    command_count += 1
                                    self.last_command_time = datetime.now()
                                    logging.info(f"[COMMAND_RECEIVED] #{command_count}: {command}")

                                    # Handle the command and send response
                                    try:
                                        response = self._handle_command(command)
                                        terminator = self._get_response_format().get("line_ending", "\n")
                                        
                                        # DEBUG: Log response content BEFORE sending
                                        if 'INSP_TEST' in command or 'INSP_SKIP' in command:
                                            logging.info(f"[INSPECTION_RESPONSE_DEBUG] Full response: {response}")
                                            if 'RESULT=' in response:
                                                result_part = [p for p in response.split() if 'RESULT=' in p]
                                                logging.info(f"[INSPECTION_RESPONSE_DEBUG] RESULT field: {result_part}")
                                            else:
                                                logging.warning(f"[INSPECTION_RESPONSE_DEBUG] WARNING: No RESULT field in response!")
                                        
                                        client_socket.sendall((response + terminator).encode('utf-8'))
                                        logging.debug(f"[RESPONSE_SENT] Response sent successfully")
                                        logging.info(f"[RESPONSE_SENT_TO_MAPPER] {response}")
                                        # If this was a successful END_LOT response, close connection immediately
                                        try:
                                            if 'INST_NAME=END_LOT' in command and 'ECD=0' in response:
                                                logging.info("[END_LOT] Successful END_LOT response sent; closing connection immediately.")
                                                # Mark as not connected and break to trigger cleanup/close
                                                self.client_connected = False
                                                break
                                        except Exception:
                                            pass
                                    except Exception as e:
                                        error_time = datetime.now().isoformat()
                                        logging.error(f"\n[RESPONSE_ERROR]")
                                        logging.error(f"  [TIMESTAMP] {error_time}")
                                        logging.error(f"  [ERROR] {str(e)[:100]}")
                                        
                                        # Try to send error response if possible
                                        try:
                                            err_response = "CMD=CMD_ACK INST_NAME=ERROR ECD=99 ETX=0\n"
                                            client_socket.sendall(err_response.encode('utf-8'))
                                        except:
                                            pass
                                        
                                        # Continue - don't close connection on response error
                            except socket.timeout:
                                # Timeout is normal - connection still alive, just no data yet
                                logging.debug(f"[SOCKET_TIMEOUT] Normal timeout - connection still alive")
                                continue
                            # Check for scheduled disconnect (set by END_LOT handler)
                            try:
                                if getattr(self, '_scheduled_disconnect_at', None):
                                    from datetime import datetime
                                    if datetime.now() >= self._scheduled_disconnect_at:
                                        logging.info("[SCHEDULED_DISCONNECT] Scheduled disconnect time reached; closing connection")
                                        break
                            except Exception:
                                pass
                            except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError) as e:
                                # Mapper closed/crashed - close connection gracefully
                                error_time = datetime.now().isoformat()
                                logging.error(f"\n[CONNECTION_LOST]")
                                logging.error(f"  [TIMESTAMP] {error_time}")
                                logging.error(f"  [REASON] {type(e).__name__}: {str(e)}")
                                logging.error(f"  [COMMANDS_PROCESSED] {command_count}")
                                logging.error(f"  [HEARTBEATS_SENT] {heartbeat_count}")
                                break
                            except OSError as e:
                                # OS-level socket errors (network unreachable, etc.)
                                error_time = datetime.now().isoformat()
                                logging.error(f"\n[OS_SOCKET_ERROR]")
                                logging.error(f"  [TIMESTAMP] {error_time}")
                                logging.error(f"  [ERROR] {type(e).__name__}: {str(e)}")
                                # Wait briefly before retrying
                                import time
                                time.sleep(0.5)
                            except Exception as e:
                                # Any other unexpected error - log and attempt recovery
                                error_time = datetime.now().isoformat()
                                logging.error(f"\n[UNEXPECTED_ERROR]")
                                logging.error(f"  [TIMESTAMP] {error_time}")
                                logging.error(f"  [ERROR] {type(e).__name__}: {str(e)[:200]}")
                                # Continue - keep connection alive
                                continue

                        self.client_connected = False
                        if self.main_window:
                            QtCore.QMetaObject.invokeMethod(
                                self.main_window,
                                "_update_network_status_labels",
                                QtCore.Qt.QueuedConnection
                            )
                        disconnect_time = datetime.now().isoformat()
                        time_connected = (datetime.now() - datetime.fromisoformat(connection_time)).total_seconds()
                        logging.info(f"\n[CONNECTION_CLOSED]")
                        logging.info(f"  [TIMESTAMP] {disconnect_time}")
                        logging.info(f"  [DURATION_SECONDS] {time_connected:.1f}")
                        logging.info(f"  [TOTAL_COMMANDS] {command_count}")
                        logging.info(f"  [HEARTBEATS_SENT] {heartbeat_count}")
                        logging.info(f"  [STATUS] Waiting for reconnection...")
                        logging.info(f"\n{'='*80}")
                        logging.info(f"[CONNECTION_SESSION_END]")
                        logging.info(f"  [TIMESTAMP] {disconnect_time}")
                        logging.info(f"{'='*80}\n")
                        
                        # Flush all handlers to ensure logs are written
                        for h in logging.getLogger().handlers:
                            try:
                                h.flush()
                            except:
                                pass

                        # Gracefully close socket connection
                        try:
                            # Attempt graceful shutdown first
                            client_socket.shutdown(socket.SHUT_RDWR)
                        except (OSError, socket.error):
                            # Socket already closed or other OS error - that's OK
                            pass
                        finally:
                            try:
                                client_socket.close()
                            except (OSError, socket.error):
                                pass
                    except socket.timeout:
                        continue
                    except Exception as e:
                        logging.error(f"[ERROR] Exception accepting client: {e}")
                        continue
            except Exception as e:
                if not self.running:
                    break
                error_time = datetime.now().isoformat()
                logging.error(f"\n[SERVER_ERROR]")
                logging.error(f"  [TIMESTAMP] {error_time}")
                logging.error(f"  [ERROR] Failed to start or run server: {e}")
                if self.server_socket:
                    try:
                        self.server_socket.close()
                    except Exception:
                        pass
                    self.server_socket = None
                time.sleep(2)
                continue
            finally:
                if self.server_socket:
                    try:
                        self.server_socket.close()
                    except Exception:
                        pass
                    self.server_socket = None

        stop_time = datetime.now().isoformat()
        logging.info(f"\n[SERVER_STOPPED]")
        logging.info(f"  [TIMESTAMP] {stop_time}")
        logging.info(f"{'='*80}")


class MainWindow(QtWidgets.QWidget):
    HANDLE_SZ = 8
    
    # Signals for thread-safe operations from worker thread
    signal_show_violation_popup = QtCore.pyqtSignal(object)  # Emits drawn image
    signal_show_start_lot_map_error = QtCore.pyqtSignal(str)
    signal_show_end_lot_payload_preview = QtCore.pyqtSignal(str)

    def _on_signal_show_start_lot_map_error(self, message):
        """Show START_LOT map validation errors safely on the Qt UI thread."""
        QtWidgets.QMessageBox.warning(self, "Invalid Control Map Name", message)
    
    def _on_signal_show_violation_popup(self, violation_frame):
        """Slot for thread-safe violation popup display from worker thread."""
        try:
            if violation_frame is None:
                logging.warning("âš ï¸ Cannot show popup: violation_frame is None")
                return
            # Always create and show a fresh popup for each violation emission.
            # This ensures the popup is shown every time a violation occurs
            # (previous behavior only showed the first popup per session).
            try:
                popup = ImagePopup(violation_frame, self)
                popup.setModal(False)
                popup.show()
                # Keep reference to latest popup for potential later use
                self._violation_popup = popup
                logging.info("âœ… Violation popup shown (thread-safe)")
            except Exception as e:
                logging.error(f"Failed to create/show violation popup: {e}")
        except Exception as e:
            logging.error(f"Failed to show violation popup: {e}")

    @QtCore.pyqtSlot(object, str, str, str, str)
    def _handle_dual_inspection_failure(
        self,
        frame,
        insp_test_result,
        insp_skip_result,
        insp_test_pos="",
        insp_skip_pos="",
    ):
        """Handle a simultaneous INSP_TEST/INSP_SKIP failure on the main Qt thread."""
        try:
            if frame is None:
                logging.warning("âš ï¸ Cannot handle dual inspection failure: frame is None")
                return

            if not self.session_info or not self.session_info.get("wafer_folder"):
                logging.warning(
                    "âš ï¸ Cannot handle dual inspection failure: session wafer folder is unavailable"
                )
                return

            save_image = self._prepare_inspection_save_image(frame)

            is_die_count_mode = getattr(self, '_current_inspection_mode', None) == "Die Count"
            if not is_die_count_mode:
                try:
                    popup_frame = save_image if save_image is not None else frame
                    popup = ImagePopup(popup_frame, self)
                    popup.is_inspection = True
                    popup.setModal(True)
                    popup.setWindowFlags(popup.windowFlags() | QtCore.Qt.WindowStaysOnTopHint)
                    popup.setWindowTitle("Dual Inspection Failure")
                    popup.resize(900, 700)
                    popup.show()
                    logging.info(
                        "âœ… Dual inspection failure popup shown "
                        f"(INSP_TEST POS={insp_test_pos}, INSP_SKIP POS={insp_skip_pos})"
                    )
                except Exception as popup_ex:
                    logging.warning(f"âš ï¸ Failed to show dual failure popup: {popup_ex}")

            test_saved = self.save_inspection_image(
                save_image if save_image is not None else frame,
                "active_die",
                pos_str=insp_test_pos,
                reason="DUAL_FAILURE_INSP_TEST",
                command_type="INSP_TEST",
            )
            skip_saved = self.save_inspection_image(
                save_image if save_image is not None else frame,
                "non_active_die",
                pos_str=insp_skip_pos,
                reason="DUAL_FAILURE_INSP_SKIP",
                command_type="INSP_SKIP",
            )

            logging.info(
                "âœ… Dual inspection failure handled: "
                f"INSP_TEST={insp_test_result} POS={insp_test_pos}, "
                f"INSP_SKIP={insp_skip_result} POS={insp_skip_pos}"
            )

            if test_saved[0] or skip_saved[0]:
                logging.info(
                    "âœ… Saved dual failure images: "
                    f"active_die={test_saved[1]} non_active_die={skip_saved[1]}"
                )
        except Exception as e:
            logging.exception(f"âŒ Error handling dual inspection failure: {e}")

    def _show_inspection_failure_popup(self, display_frame, inst_name: str, pos: str):
        """Show inspection failure popup and force it visible on top.

        This method is used for INSP_TEST/INSP_SKIP FAIL handling to avoid
        intermittent first-time popup invisibility.
        """
        try:
            # Close stale popup first so a fresh one is always presented.
            old_popup = getattr(self, "_violation_popup", None)
            if old_popup is not None:
                try:
                    old_popup.close()
                except Exception:
                    pass

            popup = ImagePopup(display_frame, self, is_inspection=True)
            popup.setModal(False)
            popup.setWindowModality(QtCore.Qt.NonModal)
            popup.setWindowFlag(QtCore.Qt.WindowStaysOnTopHint, True)
            popup.setWindowFlag(QtCore.Qt.Window, True)
            popup.setWindowTitle(f"{inst_name} FAIL @ {pos}" if pos else f"{inst_name} FAIL")

            popup.show()
            popup.raise_()
            popup.activateWindow()

            # Re-raise shortly after show to handle focus races on first popup.
            QtCore.QTimer.singleShot(30, popup.raise_)
            QtCore.QTimer.singleShot(30, popup.activateWindow)

            self._violation_popup = popup
            logging.info(f"âœ… Inspection failure popup shown for {inst_name} at {pos}")
            return True
        except Exception as popup_ex:
            logging.warning(f"âš ï¸ Failed to show inspection failure popup: {popup_ex}")
            return False
        
    def _resolve_current_wafer_folder(self):
        """Resolve wafer folder from current session or wafer attributes."""
        try:
            if self.session_info and self.session_info.get("wafer_folder"):
                return self.session_info.get("wafer_folder")
        except Exception:
            pass

        try:
            if hasattr(self, '_wafer_id') and self._wafer_id and hasattr(self, '_wafer_device_name') and self._wafer_device_name and hasattr(self, '_wafer_lot_name') and self._wafer_lot_name:
                control_map_for_folder = self._wafer_control_map_name if hasattr(self, '_wafer_control_map_name') else 'UNKNOWN'
                if isinstance(control_map_for_folder, str) and control_map_for_folder.startswith("FET_"):
                    control_map_for_folder = control_map_for_folder[4:]

                base_folder = RESOLVED.get("tink_dir", "YOLO_snapshots")
                control_map_folder = os.path.join(base_folder, control_map_for_folder)
                device_folder = os.path.join(control_map_folder, self._wafer_device_name)
                lot_folder = os.path.join(device_folder, self._wafer_lot_name)
                return os.path.join(lot_folder, self._wafer_id)
        except Exception:
            pass

        return None

    def _inspection_result_display_name(self, result_u: str) -> str:
        if result_u == 'F':
            return 'FAIL'
        if result_u == 'I':
            return 'IGNORE'
        return 'PASS'

    def _update_wafer_summary(self, wafer_folder: str, pos_str: str, result_name: str, command_type: str, filename: str = 'N/A', pass_count_override=None, fail_count_override=None, ignored_count_override=None):
        # Wafer-level summary files are deprecated. This function is intentionally
        # left as a no-op to avoid writing `wafer_summary.txt` files.
        return

    def _parse_die_count_summary(self, die_count_path: str):
        """Read PASS, GOOD DIE COUNT, and TOTAL from die_count.txt."""
        if not die_count_path or not os.path.exists(die_count_path):
            return {'pass': 0, 'fail': 0, 'good_die_count': 0, 'total': 0, 'path': die_count_path}
        pass_total = 0
        fail_total = 0
        good_die_count = 0
        total_total = 0
        try:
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
                    elif line.upper().startswith('GOOD DIE COUNT='):
                        try:
                            good_die_count = int(line.split('=', 1)[1])
                        except ValueError:
                            good_die_count = 0
                    elif line.startswith('TOTAL='):
                        try:
                            total_total = int(line.split('=', 1)[1])
                        except ValueError:
                            total_total = 0
        except Exception:
            pass
        if total_total <= 0:
            total_total = pass_total + fail_total
        if good_die_count <= 0 and total_total > pass_total:
            good_die_count = total_total - pass_total
        return {
            'pass': int(pass_total),
            'fail': int(fail_total),
            'good_die_count': int(good_die_count),
            'total': int(total_total),
            'path': die_count_path,
        }

    def _load_lot_summary_json_into_results(self, lot_name: str | None = None, device_name: str | None = None,
                                            control_map_name: str | None = None) -> bool:
        """Load existing lot_summary.json data for the current lot into the die-count wafer table."""
        try:
            lot_name = (lot_name or getattr(self, '_wafer_lot_name', '') or '').strip()
            device_name = (device_name or getattr(self, '_wafer_device_name', '') or '').strip()
            control_map_name = (control_map_name or getattr(self, '_wafer_control_map_name', '') or '').strip()

            if not lot_name:
                return False

            def _parse_die_count_file(die_count_path: str) -> dict:
                pass_total = 0
                fail_total = 0
                good_die_count = 0
                total_total = 0
                if not die_count_path or not os.path.exists(die_count_path):
                    return {'pass': 0, 'fail': 0, 'good_die_count': 0, 'total': 0, 'path': die_count_path}
                try:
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
                            elif line.upper().startswith('GOOD DIE COUNT='):
                                try:
                                    good_die_count = int(line.split('=', 1)[1])
                                except ValueError:
                                    good_die_count = 0
                            elif line.startswith('TOTAL='):
                                try:
                                    total_total = int(line.split('=', 1)[1])
                                except ValueError:
                                    total_total = 0
                except Exception:
                    return {'pass': 0, 'fail': 0, 'good_die_count': 0, 'total': 0, 'path': die_count_path}
                if total_total <= 0:
                    total_total = pass_total + fail_total
                if good_die_count <= 0 and total_total > pass_total:
                    good_die_count = total_total - pass_total
                return {
                    'pass': int(pass_total),
                    'fail': int(fail_total),
                    'good_die_count': int(good_die_count),
                    'total': int(total_total),
                    'path': die_count_path,
                }

            def _safe_attr(name: str, default=None):
                try:
                    return getattr(self, name, default)
                except RuntimeError:
                    return default

            def _candidate_lot_summary_files() -> list[str]:
                base_root = RESOLVED.get('tink_dir', 'YOLO_snapshots') if isinstance(RESOLVED, dict) else 'YOLO_snapshots'
                if not isinstance(base_root, str):
                    base_root = str(base_root)
                candidates = []
                active_wafer_id = ''
                active_wafer_id = str(_safe_attr('_wafer_id', '') or '').strip()
                session_info = _safe_attr('session_info', {}) or {}
                if isinstance(session_info, dict):
                    active_wafer_id = (str(session_info.get('wafer_id') or active_wafer_id) or active_wafer_id).strip()
                    wafer_folder = session_info.get('wafer_folder') or session_info.get('session_folder')
                    if wafer_folder:
                        candidates.append(str(wafer_folder))
                        candidates.append(os.path.join(str(wafer_folder), 'lot_summary.json'))
                        candidates.append(os.path.dirname(str(wafer_folder)))

                candidate_roots = [base_root]
                for root in candidate_roots:
                    if not root:
                        continue
                    if control_map_name:
                        clean_control_map = control_map_name.replace('FET_', '')
                        candidates.append(os.path.join(root, clean_control_map, device_name, lot_name) if device_name else os.path.join(root, clean_control_map, lot_name))
                        candidates.append(os.path.join(root, control_map_name, device_name, lot_name) if device_name else os.path.join(root, control_map_name, lot_name))
                        if active_wafer_id:
                            candidates.append(os.path.join(root, clean_control_map, device_name, lot_name, active_wafer_id) if device_name else os.path.join(root, clean_control_map, lot_name, active_wafer_id))
                            candidates.append(os.path.join(root, control_map_name, device_name, lot_name, active_wafer_id) if device_name else os.path.join(root, control_map_name, lot_name, active_wafer_id))
                    if device_name:
                        candidates.append(os.path.join(root, device_name, lot_name))
                        if active_wafer_id:
                            candidates.append(os.path.join(root, device_name, lot_name, active_wafer_id))
                    candidates.append(os.path.join(root, lot_name))
                    if active_wafer_id:
                        candidates.append(os.path.join(root, lot_name, active_wafer_id))
                if os.path.isabs(lot_name):
                    candidates.append(os.path.join(lot_name, 'lot_summary.json'))
                    candidates.append(lot_name)
                    if active_wafer_id:
                        candidates.append(os.path.join(lot_name, active_wafer_id))
                seen = set()
                ordered = []
                for item in candidates:
                    if not item:
                        continue
                    candidate = os.path.normpath(str(item))
                    if candidate in seen:
                        continue
                    seen.add(candidate)
                    ordered.append(candidate)
                return ordered

            def _build_summary_from_lot_directory(candidate_dir: str) -> dict:
                summary = {}
                if not os.path.isdir(candidate_dir):
                    return summary
                for entry in sorted(os.listdir(candidate_dir), key=lambda item: str(item).lower()):
                    wafer_path = os.path.join(candidate_dir, entry)
                    if not os.path.isdir(wafer_path):
                        continue
                    normalized_id, display_label = self._normalize_lot_summary_wafer_item(entry)
                    if not normalized_id:
                        continue
                    die_count_path = os.path.join(wafer_path, 'die_count.txt')
                    die_count_info = _parse_die_count_file(die_count_path)
                    pass_total = int(die_count_info.get('pass', 0) or 0)
                    fail_total = int(die_count_info.get('fail', 0) or 0)
                    total_total = int(die_count_info.get('total', 0) or 0)
                    if total_total <= 0:
                        total_total = pass_total + fail_total
                    t_total = total_total
                    wafer_t_locations_path = os.path.join(wafer_path, 'wafer_t_locations.txt')
                    if os.path.exists(wafer_t_locations_path):
                        try:
                            with open(wafer_t_locations_path, 'r', encoding='utf-8', errors='ignore') as fh:
                                for line in fh:
                                    match = re.search(r'#\s*Total\s*T\s*locations\s*:\s*(\d+)', line, flags=re.IGNORECASE)
                                    if match:
                                        t_total = int(match.group(1))
                                        break
                        except Exception:
                            pass
                    summary[display_label] = {
                        'pass': pass_total,
                        'fail': fail_total,
                        'total': total_total,
                        'pdpw': max(t_total - pass_total, 0),
                        'path': wafer_path,
                        'trigger': 'existing_wafer_folder',
                    }
                return summary

            summary_from_json = {}
            json_candidate = None
            for candidate in _candidate_lot_summary_files():
                if os.path.isdir(candidate):
                    candidate_json_path = os.path.join(candidate, 'lot_summary.json')
                else:
                    candidate_json_path = candidate
                if not os.path.isfile(candidate_json_path):
                    continue

                try:
                    with open(candidate_json_path, 'r', encoding='utf-8') as fh:
                        payload = json.load(fh)
                except Exception:
                    logging.warning(f"âš ï¸ Failed to read lot summary JSON at {candidate_json_path}", exc_info=True)
                    continue

                if not isinstance(payload, dict):
                    continue

                original_wafer_ids = payload.get('WaferIDs', []) or []
                original_good_counts = payload.get('GoodDieCount', []) or []
                filtered_wafer_ids = []
                filtered_good_counts = []
                for index, wafer_id in enumerate(original_wafer_ids):
                    normalized_id, _ = self._normalize_lot_summary_wafer_item(wafer_id)
                    if not normalized_id:
                        continue
                    filtered_wafer_ids.append(wafer_id)
                    if index < len(original_good_counts):
                        filtered_good_counts.append(original_good_counts[index])

                if filtered_wafer_ids != original_wafer_ids:
                    payload['WaferIDs'] = filtered_wafer_ids
                    payload['GoodDieCount'] = filtered_good_counts
                    try:
                        with open(candidate_json_path, 'w', encoding='utf-8') as fh:
                            json.dump(payload, fh, indent=4)
                            fh.write('\n')
                        logging.info("Removed non-wafer entries from lot summary: %s", candidate_json_path)
                    except Exception:
                        logging.warning("Failed to clean non-wafer entries from lot summary: %s", candidate_json_path, exc_info=True)

                payload_lot_id = str(payload.get('LotId') or '').strip()
                active_wafer_id = str(_safe_attr('_wafer_id', '') or '').strip()
                session_info = _safe_attr('session_info', {}) or {}
                if isinstance(session_info, dict):
                    active_wafer_id = str(session_info.get('wafer_id') or active_wafer_id or '').strip()
                if payload_lot_id and payload_lot_id != lot_name and payload_lot_id != active_wafer_id:
                    if payload_lot_id.lower() != lot_name.lower() and payload_lot_id.lower() != active_wafer_id.lower():
                        continue

                json_candidate = candidate_json_path
                wafer_ids = filtered_wafer_ids
                good_counts = filtered_good_counts
                summary_from_json = {}

                for index, wafer_id in enumerate(wafer_ids):
                    wafer_name = str(wafer_id).strip()
                    if not wafer_name:
                        continue
                    normalized_id, display_label = self._normalize_lot_summary_wafer_item(wafer_name)
                    if not normalized_id:
                        continue
                    try:
                        pdpw_value = int(str(good_counts[index]) if index < len(good_counts) else 0)
                    except (TypeError, ValueError):
                        pdpw_value = 0
                    summary_from_json[display_label] = {
                        'pass': pdpw_value,
                        'fail': 0,
                        'total': pdpw_value,
                        'pdpw': pdpw_value,
                        'path': candidate_json_path,
                        'trigger': 'lot_summary.json',
                        'source': 'lot_summary.json',
                    }

                if summary_from_json:
                    self._wafer_result_summary = dict(sorted(summary_from_json.items(), key=lambda item: self._wafer_sort_key(item[0], item[1])))
                    self._wafer_result_history = list(self._wafer_result_summary.keys())
                    self._wafer_generation_status = {}
                    try:
                        QtCore.QMetaObject.invokeMethod(self, '_update_wafer_result_list', QtCore.Qt.QueuedConnection)
                    except Exception:
                        pass
                    logging.info(f"âœ… START_LOT loaded {len(summary_from_json)} wafer entries from existing lot summary: {json_candidate}")
                    break

            if summary_from_json:
                self._wafer_result_summary = dict(sorted(summary_from_json.items(), key=lambda item: self._wafer_sort_key(item[0], item[1])))
                self._wafer_result_history = list(self._wafer_result_summary.keys())
                self._wafer_generation_status = {}
                try:
                    QtCore.QMetaObject.invokeMethod(self, '_update_wafer_result_list', QtCore.Qt.QueuedConnection)
                except Exception:
                    pass
                logging.info("START_LOT loaded %s wafer entries from existing lot summary: %s", len(summary_from_json), json_candidate)
                return True

            # Do not infer/display wafers from folders when there is no lot JSON.
            self._wafer_result_summary = {}
            self._wafer_result_history = []
            self._wafer_generation_status = {}
            try:
                QtCore.QMetaObject.invokeMethod(self, '_update_wafer_result_list', QtCore.Qt.QueuedConnection)
            except Exception:
                pass
            logging.info("No lot_summary.json found for lot %s; wafer count table remains hidden until results exist", lot_name)
            return False
        except Exception:
            logging.warning("âš ï¸ Failed to load existing lot summary into die-count table", exc_info=True)
            return False

    def _format_wafer_display_name(self, wafer_id: object) -> str:
        """Render a compact wafer label while keeping explicit wafer prefixes like 'W1'."""
        raw = str(wafer_id or '').strip()
        if not raw:
            return '0'

        # Strip a lot prefix like "LOT1.1A.2" or "dq99999.2" to just the wafer suffix "2".
        if '.' in raw:
            suffix = raw.rsplit('.', 1)[1].strip()
            if suffix and suffix.replace('.', '').isdigit():
                return suffix

        # Preserve labels that are already explicit wafer IDs such as "W1" or "wafer_1".
        if re.search(r'[A-Za-z]', raw) and re.search(r'\d', raw):
            return raw

        match = re.search(r'(\d+)$', raw)
        if match:
            return match.group(1)
        return raw

    def _normalize_lot_summary_wafer_item(self, wafer_id: object) -> tuple[str, str | None]:
        """Return a clean wafer ID and display label, skipping non-wafer entries."""
        raw = str(wafer_id or '').strip()
        if not raw:
            return '', None

        if 'reference drawing' in raw.casefold():
            return '', None

        if '.' in raw:
            suffix = raw.rsplit('.', 1)[1].strip()
            if suffix and suffix.replace('.', '').isdigit():
                return suffix, suffix

        # Preserve explicit wafer IDs like "W1" or "wafer_1".
        if re.search(r'[A-Za-z]', raw) and re.search(r'\d', raw):
            return raw, raw

        # Ignore entries that are plainly the lot name (e.g. 'LOT1.1' or 'LOT1.1A')
        if re.fullmatch(r'[A-Za-z]+[0-9A-Za-z._-]*', raw) and not re.search(r'\d+$', raw):
            return '', None

        # If the value ends with a number, use the trailing numeric suffix.
        match = re.search(r'(\d+)$', raw)
        if match:
            return match.group(1), match.group(1)
        return raw, raw

    def _get_wafer_result_panel_dimensions(self, item_count: int, row_height: int = 28):
        """Return a dialog height that matches the current content up to the available window capacity."""
        min_height = 170
        content_height = 32 + max(item_count, 1) * row_height
        preferred_height = max(min_height, content_height)

        if self.isVisible() and self.frameGeometry().height() > 0:
            available_height = max(min_height, self.frameGeometry().height() - 120)
        else:
            screen = QtWidgets.QApplication.primaryScreen()
            available_height = (screen.availableGeometry().height() * 0.7) if screen is not None else 600
            available_height = max(min_height, available_height)

        fit_height = min(preferred_height, int(available_height))
        scrollbar_policy = QtCore.Qt.ScrollBarAlwaysOff if content_height <= fit_height else QtCore.Qt.ScrollBarAsNeeded
        return fit_height, scrollbar_policy

    @QtCore.pyqtSlot()
    def _read_wafer_t_location_total(self, info: dict | None) -> int:
        candidate_paths = []
        try:
            import inkdot_distance_handler
            report_handler = inkdot_distance_handler.get_end_lot_handler()
            report_handler.main_window = self
            control_map_folder = report_handler._resolve_control_map_report_folder()
            if control_map_folder:
                candidate_paths.append(os.path.join(control_map_folder, 'wafer_t_locations.txt'))
        except Exception:
            pass
        path_value = (info or {}).get('path', None)
        if path_value:
            candidate_paths.append(path_value)
            candidate_paths.append(os.path.join(os.path.dirname(path_value), 'wafer_t_locations.txt'))
        """Read the wafer_total T-location total from the wafer_t_locations.txt file for a summary item."""
        if not isinstance(info, dict):
            return 0
        path_value = str(info.get('path') or '').strip()
        total_value = info.get('total', info.get('dies'))
        try:
            total_value = int(total_value) if total_value is not None else 0
        except (TypeError, ValueError):
            total_value = 0

        candidate_paths = []
        if path_value:
            candidate_paths.append(path_value)
            candidate_paths.append(os.path.join(os.path.dirname(path_value), 'wafer_t_locations.txt'))
        candidate_paths.append(os.path.join(os.path.dirname(path_value), 'wafer_t_locations.txt')) if path_value else None

        seen = set()
        for candidate in candidate_paths:
            norm = os.path.normpath(candidate)
            if not candidate or norm in seen:
                continue
            seen.add(norm)
            if os.path.isfile(candidate):
                try:
                    with open(candidate, 'r', encoding='utf-8', errors='ignore') as fh:
                        for line in fh:
                            match = re.search(r'#\s*Total\s*T\s*locations\s*:\s*(\d+)', line, flags=re.IGNORECASE)
                            if match:
                                return int(match.group(1))
                except Exception:
                    continue
        if total_value > 0:
            return total_value
        return 0

    def _wafer_sort_key(self, wafer_id: object, info: dict | None = None):
        """Prefer active wafer folders before JSON-derived PDPW entries while keeping numeric ordering stable."""
        key = str(wafer_id or '').strip()
        trigger = str((info or {}).get('trigger', '') or '').lower()
        numeric_value = 0
        if key.isdigit():
            numeric_value = int(key)
        elif re.search(r'(\d+)$', key):
            numeric_value = int(re.search(r'(\d+)$', key).group(1))
        prefix_rank = 0 if trigger == 'existing_wafer_folder' else 1
        return (prefix_rank, numeric_value, key)

    @QtCore.pyqtSlot()
    def _update_wafer_result_list(self):
        """Render a visible per-wafer result list for the current lot."""
        try:
            list_widget = getattr(self, 'wafer_results_list', None)
            if list_widget is None:
                return
            list_widget.clear()
            ordered = []
            summary_map = getattr(self, '_wafer_result_summary', {}) or {}
            for wafer_id, info in sorted(summary_map.items(), key=lambda item: self._wafer_sort_key(item[0], item[1])):
                ordered.append((wafer_id, info))

            if not ordered:
                list_widget.setVisible(False)
                dialog = getattr(self, 'wafer_results_dialog', None)
                if dialog is not None:
                    dialog.hide()
                return

            header_item = QtWidgets.QListWidgetItem("WFR | Good Die Count")
            header_font = header_item.font()
            header_font.setBold(True)
            header_item.setFont(header_font)
            header_item.setFlags(QtCore.Qt.NoItemFlags)
            list_widget.addItem(header_item)

            status_map = getattr(self, '_wafer_generation_status', {}) or {}
            seen_display_names = set()
            for wafer_id, info in ordered:
                display_wafer = self._format_wafer_display_name(wafer_id)
                if display_wafer in seen_display_names:
                    continue
                seen_display_names.add(display_wafer)

                pass_total = int(info.get('pass', 0) if isinstance(info, dict) else 0)
                report_good_die_count = None
                explicit_pdpw = None
                if isinstance(info, dict):
                    try:
                        explicit_pdpw = int(info.get('pdpw'))
                    except (TypeError, ValueError):
                        explicit_pdpw = None
                total_t_locations = self._read_wafer_t_location_total(info if isinstance(info, dict) else None)
                if total_t_locations <= 0:
                    total_t_locations = int(info.get('total', info.get('dies', pass_total)) if isinstance(info, dict) else pass_total)
                if explicit_pdpw is not None:
                    pdpw = explicit_pdpw
                else:
                    pdpw = max(total_t_locations - pass_total, 0)

                status_text = status_map.get(wafer_id)
                die_count_path = None
                if isinstance(info, dict):
                    wafer_path = str(info.get('path') or '').strip()
                    if wafer_path:
                        die_count_path = os.path.join(wafer_path, 'die_count.txt')

                has_complete_report = False
                if die_count_path and os.path.isfile(die_count_path):
                    try:
                        report_keys = set()
                        report_values = {}
                        with open(die_count_path, 'r', encoding='utf-8', errors='ignore') as fh:
                            for raw_line in fh:
                                line = raw_line.strip()
                                if '=' in line:
                                    key, value = line.split('=', 1)
                                    key = key.strip().upper()
                                    value = value.strip()
                                    if key in ('PASS', 'FAIL', 'TOTAL', 'GOOD DIE COUNT'):
                                        report_keys.add(key)
                                        report_values[key] = value
                        has_complete_report = (
                            {'PASS', 'TOTAL', 'GOOD DIE COUNT'}.issubset(report_keys)
                            or {'PASS', 'FAIL', 'TOTAL'}.issubset(report_keys)
                        )
                        if has_complete_report:
                            pass_total = int(report_values.get('PASS', '0') or 0)
                            if 'GOOD DIE COUNT' in report_values:
                                report_good_die_count = int(report_values['GOOD DIE COUNT'] or 0)
                                pdpw = report_good_die_count
                    except (OSError, ValueError):
                        has_complete_report = False

                has_summary_good_die_count = (
                    isinstance(info, dict)
                    and info.get('source') == 'lot_summary.json'
                    and explicit_pdpw is not None
                )
                if status_text:
                    item_value = '—'
                elif has_summary_good_die_count:
                    # The lot JSON is the available completed summary at START_LOT;
                    # show its value immediately, including a valid count of zero.
                    item_value = str(pdpw)
                elif not has_complete_report:
                    item_value = '—'
                elif pass_total <= 0:
                    item_value = 'RERUN WAFER'
                else:
                    item_value = str(pdpw)

                if status_text:
                    item_text = f"⏳ {display_wafer} | {item_value} ({status_text})"
                elif has_complete_report:
                    item_text = f"✅ {display_wafer} | {item_value}"
                else:
                    item_text = f"{display_wafer} | {item_value}"
                item = QtWidgets.QListWidgetItem(item_text)
                list_widget.addItem(item)

            last_lot_status = getattr(self, '_last_lot_json_status', None)
            if isinstance(last_lot_status, dict):
                status_state = str(last_lot_status.get('status', 'FAIL')).upper()
                status_item = QtWidgets.QListWidgetItem(status_state)
                status_item.setFlags(QtCore.Qt.NoItemFlags)
                list_widget.addItem(status_item)

            list_widget.setVisible(True)
            list_widget.scrollToTop()
            try:
                scrollbar = list_widget.verticalScrollBar()
                if scrollbar is not None:
                    scrollbar.setValue(0)
            except Exception:
                pass

            item_count = list_widget.count()
            row_height = 28
            fit_height, scrollbar_policy = self._get_wafer_result_panel_dimensions(item_count, row_height)
            if getattr(self, 'wafer_results_dialog', None) is not None:
                dialog = self.wafer_results_dialog
                dialog.setMinimumHeight(170)
                dialog.setMaximumHeight(16777215)
                dialog.setMaximumWidth(16777215)
                dialog.resize(max(dialog.width(), 260), fit_height + 30)
                dialog.setSizeGripEnabled(True)
                dialog.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Expanding)
                list_widget.setVerticalScrollBarPolicy(scrollbar_policy)
                list_widget.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
                list_widget.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Expanding)
                list_widget.setFixedHeight(max(120, fit_height))
                list_widget.setMaximumHeight(16777215)
                list_widget.setMaximumWidth(16777215)

            parent_dialog = getattr(self, 'wafer_results_dialog', None)
            if parent_dialog is not None:
                if not parent_dialog.isVisible():
                    parent_dialog.show()
                parent_dialog.raise_()
                parent_dialog.activateWindow()
                try:
                    top_left = self.frameGeometry().topLeft()
                    parent_dialog.move(top_left.x() + 20, top_left.y() + 40)
                except Exception:
                    parent_dialog.move(self.geometry().center().x() - parent_dialog.width() // 2,
                                       self.geometry().center().y() - parent_dialog.height() // 2)
        except Exception:
            logging.debug('Failed to update wafer results list', exc_info=True)
    @QtCore.pyqtSlot(str, str)
    def _flush_previous_wafer_reports(self, previous_wafer_id: str, trigger: str = 'START_WAFER'):
        """Generate die_count.txt and wafer_t_locations.txt for the previous wafer when the next wafer/END_LOT arrives."""
        if not previous_wafer_id:
            logging.warning("[PREVIOUS_WAFER_FLUSH] No previous wafer ID available; skipping export.")
            return None

        current_wafer_id = getattr(self, '_wafer_id', None)
        if current_wafer_id and str(current_wafer_id) == str(previous_wafer_id) and str(trigger).upper() != 'END_LOT':
            logging.info("[PREVIOUS_WAFER_FLUSH] Skipping export because current wafer and previous wafer are the same: %s", previous_wafer_id)
            return None

        lot_name = str(getattr(self, '_wafer_lot_name', '') or '').strip()
        device_name = str(getattr(self, '_wafer_device_name', '') or '').strip()
        control_map_name = str(getattr(self, '_wafer_control_map_name', '') or '').strip()

        if not lot_name or not device_name or not control_map_name:
            session_info = getattr(self, 'session_info', None) or {}
            lot_name = lot_name or str(session_info.get('lot_name', '') or '').strip()
            device_name = device_name or str(session_info.get('device_name', '') or '').strip()
            control_map_name = control_map_name or str(session_info.get('control_map_name', '') or '').strip()

        if not lot_name or not device_name or not control_map_name:
            logging.warning(
                "[PREVIOUS_WAFER_FLUSH] Missing lot/device/control_map metadata for previous wafer '%s' (lot=%r, device=%r, control_map=%r); cannot generate reports.",
                previous_wafer_id,
                lot_name,
                device_name,
                control_map_name,
            )
            return None

        control_map_for_folder = control_map_name
        if control_map_for_folder.startswith('FET_'):
            control_map_for_folder = control_map_for_folder[4:]

        base_folder = RESOLVED.get('tink_dir', 'YOLO_snapshots')
        expected_folder = os.path.join(base_folder, control_map_for_folder, device_name, lot_name, previous_wafer_id)
        wafer_folder = expected_folder

        if not os.path.isdir(wafer_folder):
            session_folder = getattr(self, 'session_info', {}).get('wafer_folder') if isinstance(getattr(self, 'session_info', None), dict) else None
            candidate_folders = []
            if session_folder and os.path.basename(session_folder) == str(previous_wafer_id):
                candidate_folders.append(session_folder)

            candidate_folders.extend([
                os.path.join(base_folder, control_map_for_folder, device_name, lot_name, previous_wafer_id),
                os.path.join(base_folder, device_name, lot_name, control_map_for_folder, previous_wafer_id),
                os.path.join(base_folder, lot_name, device_name, control_map_for_folder, previous_wafer_id),
                os.path.join(base_folder, lot_name, control_map_for_folder, device_name, previous_wafer_id),
                os.path.join(base_folder, control_map_for_folder, lot_name, device_name, previous_wafer_id),
            ])

            seen = set()
            for candidate in candidate_folders:
                normalized = os.path.normcase(os.path.normpath(candidate))
                if normalized not in seen:
                    seen.add(normalized)
                    if os.path.isdir(candidate):
                        wafer_folder = candidate
                        break
            else:
                for root, dirs, _files in os.walk(base_folder):
                    if os.path.basename(root) == str(previous_wafer_id):
                        wafer_folder = root
                        break
                if not os.path.isdir(wafer_folder):
                    logging.warning(
                        "[PREVIOUS_WAFER_FLUSH] Wafer folder for previous wafer '%s' not found at expected path: %s",
                        previous_wafer_id,
                        expected_folder,
                    )
                    return None

        try:
            import inkdot_distance_handler
            end_lot_handler = inkdot_distance_handler.get_end_lot_handler()
            end_lot_handler.main_window = self
        except Exception as e:
            logging.warning(f"[PREVIOUS_WAFER_FLUSH] Could not initialize end_lot_handler: {e}")
            return None

        # Ensure status map exists
        if not hasattr(self, '_wafer_generation_status'):
            self._wafer_generation_status = {}
        self._wafer_generation_status[previous_wafer_id] = "Counting Inked Dies"
        if not isinstance(getattr(self, '_wafer_result_summary', None), dict):
            self._wafer_result_summary = {}
        if not isinstance(getattr(self, '_wafer_result_history', None), list):
            self._wafer_result_history = []
        summary_row = dict(self._wafer_result_summary.get(previous_wafer_id) or {})
        summary_row.setdefault('pass', 0)
        summary_row.setdefault('fail', 0)
        summary_row.setdefault('total', 0)
        summary_row['path'] = wafer_folder
        summary_row['trigger'] = trigger
        self._wafer_result_summary[previous_wafer_id] = summary_row
        if previous_wafer_id not in self._wafer_result_history:
            self._wafer_result_history.append(previous_wafer_id)
        # Show the previous wafer's progress as soon as the next START_WAFER
        # arrives; the worker replaces this row with the completed Good Die Count.
        self._update_wafer_result_list()
        self.show_end_lot_loading(
            f"Counting completed wafer {previous_wafer_id}. Please keep the application open.",
            0
        )

        # Run export and report generation in background thread to avoid blocking UI
        def _worker_generate():
            try:
                QtCore.QMetaObject.invokeMethod(self, '_update_wafer_result_list', QtCore.Qt.QueuedConnection)

                t_report_path = None
                try:
                    t_report_path = end_lot_handler._export_t_locations_for_context(wafer_folder)
                except Exception as ex:
                    logging.exception(f"[PREVIOUS_WAFER_FLUSH] Failed exporting T-locations for {previous_wafer_id}: {ex}")

                QtCore.QMetaObject.invokeMethod(self, '_update_wafer_result_list', QtCore.Qt.QueuedConnection)
                QtCore.QMetaObject.invokeMethod(
                    self,
                    'update_end_lot_loading',
                    QtCore.Qt.QueuedConnection,
                    QtCore.Q_ARG(str, f"Counting completed wafer {previous_wafer_id}. Please keep the application open."),
                    QtCore.Q_ARG(int, 60)
                )

                die_count_path = None
                try:
                    die_count_path = end_lot_handler._write_die_count_report(wafer_folder, t_report_path) if t_report_path else None
                except Exception as ex:
                    logging.exception(f"[PREVIOUS_WAFER_FLUSH] Failed writing die_count for {previous_wafer_id}: {ex}")

                if not die_count_path:
                    QtCore.QMetaObject.invokeMethod(
                        self,
                        'update_end_lot_loading',
                        QtCore.Qt.QueuedConnection,
                        QtCore.Q_ARG(str, f"Could not finish counting wafer {previous_wafer_id}. Check the log."),
                        QtCore.Q_ARG(int, 100)
                    )
                    logging.warning(
                        "[PREVIOUS_WAFER_FLUSH] FAILED: previous wafer '%s' generated T-locations='%s' but die_count.txt was not created in '%s'",
                        previous_wafer_id,
                        t_report_path,
                        wafer_folder,
                    )
                    # ensure status cleared
                    self._wafer_generation_status.pop(previous_wafer_id, None)
                    QtCore.QMetaObject.invokeMethod(self, '_update_wafer_result_list', QtCore.Qt.QueuedConnection)
                    return

                # Persist the freshly counted wafer immediately, not only at END_LOT.
                json_updated = False
                try:
                    lot_summary_path = end_lot_handler._write_lot_summary_json(
                        wafer_folder=wafer_folder,
                        lot_name=lot_name,
                        send_to_api=False,
                    )
                    json_updated = bool(lot_summary_path)
                    if not json_updated:
                        logging.error("[PREVIOUS_WAFER_FLUSH] Could not update lot_summary.json after recount: %s", wafer_folder)
                except Exception:
                    logging.exception("[PREVIOUS_WAFER_FLUSH] Failed updating lot_summary.json after recount")

                # Update the visible row with the newly counted Good Die Count.
                try:
                    summary = self._parse_die_count_summary(die_count_path)
                    report_totals = end_lot_handler._read_wafer_report_totals(wafer_folder)
                    total_t_locations = int(report_totals.get('t_total') or report_totals.get('total') or 0)
                    summary['pdpw'] = max(total_t_locations - int(summary.get('pass', 0) or 0), 0)
                    summary['path'] = wafer_folder
                    summary['trigger'] = trigger
                    self._wafer_result_summary[previous_wafer_id] = summary
                    if previous_wafer_id not in self._wafer_result_history:
                        self._wafer_result_history.append(previous_wafer_id)
                except Exception:
                    logging.exception("[PREVIOUS_WAFER_FLUSH] Failed to parse or record die count summary")

                # Mark generation complete and update UI
                self._wafer_generation_status.pop(previous_wafer_id, None)
                QtCore.QMetaObject.invokeMethod(self, '_update_wafer_result_list', QtCore.Qt.QueuedConnection)
                QtCore.QMetaObject.invokeMethod(
                    self,
                    'update_end_lot_loading',
                    QtCore.Qt.QueuedConnection,
                    QtCore.Q_ARG(
                        str,
                        f"Wafer {previous_wafer_id} count and JSON update complete. You may continue."
                        if json_updated else
                        f"Wafer {previous_wafer_id} count complete, but JSON update failed. Check the log."
                    ),
                    QtCore.Q_ARG(int, 100)
                )
                logging.info(
                    "[PREVIOUS_WAFER_FLUSH] SUCCESS: previous wafer '%s' generated both files in '%s' | die_count='%s' | wafer_t_locations='%s' | trigger=%s",
                    previous_wafer_id,
                    wafer_folder,
                    die_count_path,
                    t_report_path,
                    trigger,
                )

            except Exception:
                logging.exception("[PREVIOUS_WAFER_FLUSH] Unexpected counting error for wafer %s", previous_wafer_id)
                QtCore.QMetaObject.invokeMethod(
                    self,
                    'update_end_lot_loading',
                    QtCore.Qt.QueuedConnection,
                    QtCore.Q_ARG(str, f"Counting wafer {previous_wafer_id} failed. Check the log."),
                    QtCore.Q_ARG(int, 100)
                )
            finally:
                self._wafer_generation_status.pop(previous_wafer_id, None)
                try:
                    QtCore.QMetaObject.invokeMethod(self, '_update_wafer_result_list', QtCore.Qt.QueuedConnection)
                except Exception:
                    pass
                try:
                    QtCore.QMetaObject.invokeMethod(self, 'hide_end_lot_loading', QtCore.Qt.QueuedConnection)
                except Exception:
                    pass

        th = threading.Thread(target=_worker_generate, daemon=True)
        th.start()
        return wafer_folder

    def _update_lot_summary(self, lot_folder: str, wafer_id: str, result_name: str):
        try:
            # Aggregate per-wafer numeric totals by reading each wafer's wafer_summary.txt
            if not lot_folder or not os.path.isdir(lot_folder):
                return

            lot_id = str(getattr(self, '_wafer_lot_name', '') or '').strip() or os.path.basename(lot_folder)

            def format_wafer_label(wafer_key: str) -> str:
                raw_key = str(wafer_key or '').strip()
                if not raw_key:
                    return lot_id
                if lot_id and not raw_key.startswith(f"{lot_id}."):
                    return f"{lot_id}.{raw_key}"
                return raw_key

            wafer_totals = {}

            for entry in os.listdir(lot_folder):
                wafer_path = os.path.join(lot_folder, entry)
                if not os.path.isdir(wafer_path):
                    continue

                pass_total = 0
                fail_total = 0
                ignored_total = 0

                wafer_summary_path = os.path.join(wafer_path, 'wafer_summary.txt')
                if os.path.exists(wafer_summary_path):
                    try:
                        with open(wafer_summary_path, 'r', encoding='utf-8') as wf:
                            for line in wf:
                                line = line.strip()
                                if not line or line.startswith('#'):
                                    continue
                                # Expect lines like: location:X2Y-4 cmd:INSP_TEST pass:1 fail:0 ignored:0 file:X2Y-4.png
                                parts = line.split()
                                kv = {}
                                for p in parts:
                                    if ':' in p:
                                        k, v = p.split(':', 1)
                                        kv[k.lower()] = v
                                try:
                                    pass_total += int(kv.get('pass', '0'))
                                except Exception:
                                    pass
                                try:
                                    fail_total += int(kv.get('fail', '0'))
                                except Exception:
                                    pass
                                try:
                                    ignored_total += int(kv.get('ignored', '0'))
                                except Exception:
                                    pass
                    except Exception:
                        logging.debug(f"Failed to read wafer summary for {entry}", exc_info=True)

                wafer_totals[entry] = (pass_total, fail_total, ignored_total)

            # Write aggregated lot summary into lot root.
            summary_path = os.path.join(lot_folder, 'lot_summary.txt')
            total_pass = sum(v[0] for v in wafer_totals.values())
            total_fail = sum(v[1] for v in wafer_totals.values())
            total_ignored = sum(v[2] for v in wafer_totals.values())
            total_all = sum(sum(v) for v in wafer_totals.values())

            with open(summary_path, 'w', encoding='utf-8') as f:
                f.write(f"# LOT SUMMARY for {os.path.basename(lot_folder)}\n")
                f.write('# WAFER_ID PASS FAIL IGNORED TOTAL\n')
                for wafer_key in sorted(wafer_totals.keys()):
                    p, fa, ig = wafer_totals[wafer_key]
                    f.write(f"{format_wafer_label(wafer_key)} {p} {fa} {ig} {p+fa+ig}\n")
                f.write('\n')
                f.write(f"# TOTAL PASS={total_pass} FAIL={total_fail} IGNORED={total_ignored} TOTAL={total_all}\n")

        except Exception as e:
            logging.exception(f"âŒ Failed to update lot summary: {e}")

    def _update_inspection_summaries(self, wafer_folder: str, pos_str: str, result_u: str, command_type: str, filename: str = 'N/A', pass_count=None, fail_count=None, ignored_count=None):
        try:
            if not wafer_folder:
                return
            result_name = self._inspection_result_display_name(result_u)

            # If caller didn't provide numeric per-frame counts, try to use
            # last-drawn grid counts stored on the instance.
            if pass_count is None:
                pass_count = getattr(self, '_last_die_count_pass_boxes', None)
            if fail_count is None:
                fail_count = getattr(self, '_last_die_count_fail_boxes', None)
            if ignored_count is None:
                ignored_count = getattr(self, '_last_die_count_ignored_boxes', None)

            # We no longer write wafer_summary.txt. Lot-level summary of saved
            # CMAP visualizations is maintained by recording each CMAP save
            # (performed by `_save_cmap_visualization_to_lot`). Nothing to do here.
        except Exception as e:
            logging.exception(f"âŒ Failed to update inspection summaries: {e}")

    def _write_live_location_count_file(self, image_path: str | None = None, frame=None):
        """Write the current live pass/fail location state for the saved image.

        RAW_* reflects the actual detected green/red cells currently visible.
        COUNTED_* reflects the same set filtered by the current T-location list.

        This can run before the image file exists. In that case, the caller can
        pass the live frame and the target path will be inferred from the active
        inspection position.
        """
        try:
            if not image_path and frame is None:
                return

            if frame is not None and image_path is None:
                image_path = self._resolve_live_target_path_for_frame()
            if not image_path:
                return

            raw_pass = set()
            raw_fail = set()

            def _base_grid_position() -> tuple[int, int] | None:
                insp_location = getattr(self, '_current_insp_location', None) or ''
                start_pos = self._parse_inspection_pos(insp_location)
                if start_pos:
                    return start_pos

                base_name = os.path.splitext(os.path.basename(image_path))[0]
                match = re.match(r'^X(-?\d+)Y(-?\d+)$', base_name, re.IGNORECASE)
                if match:
                    try:
                        return (int(match.group(1)), int(match.group(2)))
                    except ValueError:
                        return None
                return None

            def _loc_for_grid(col_idx: int, row_idx: int) -> str:
                start_pos = _base_grid_position()
                if start_pos:
                    start_col, start_row = start_pos
                    return f"X{start_col + col_idx}Y{start_row + row_idx}"
                return f"X{col_idx}Y{row_idx}"

            box_states = getattr(self, '_last_displayed_box_states', {}) or {}
            grid_boxes = getattr(self, '_last_grid_cells', []) or []

            if not box_states and not grid_boxes:
                return
            if grid_boxes and box_states and any(state == 'ignore' for state in box_states.values()) and len(box_states) < len(grid_boxes):
                return

            # DEBUG: log current in-memory state to help diagnose mismatches
            try:
                logging.debug(
                    "[LIVE_LOCATION_DEBUG] image_path=%s box_states_count=%d grid_boxes_count=%d",
                    image_path,
                    len(box_states),
                    len(grid_boxes),
                )
                if box_states:
                    # log up to first 20 entries for readability
                    sample = list(box_states.items())[:20]
                    logging.debug("[LIVE_LOCATION_DEBUG] box_states_sample=%s", sample)
            except Exception:
                pass

            # Use the final processed box states from the UI as the source of truth.
            # We do not read the saved image here. The first box is anchored to the
            # image filename or inspection POS, and the rest are assigned by the box
            # grid layout (left/top coordinate spacing), which matches how the grid was
            # generated in the app.
            if box_states:
                for (col_idx, row_idx), state in box_states.items():
                    try:
                        loc = _loc_for_grid(col_idx, row_idx)
                        if state == 'pass':
                            raw_pass.add(loc)
                        elif state == 'fail':
                            raw_fail.add(loc)
                    except Exception:
                        continue

            if not raw_pass and not raw_fail and box_states:
                for (col_idx, row_idx), state in box_states.items():
                    loc = _loc_for_grid(col_idx, row_idx)
                    if state == 'pass':
                        raw_pass.add(loc)
                    elif state == 'fail':
                        raw_fail.add(loc)

            wafer_folder = self._resolve_current_wafer_folder()
            allowed = None
            t_report = None
            if wafer_folder and os.path.isdir(wafer_folder):
                t_report = os.path.join(wafer_folder, 'wafer_t_locations.txt')
                if os.path.exists(t_report):
                    try:
                        allowed = set()
                        with open(t_report, 'r', encoding='utf-8', errors='ignore') as report:
                            for line in report:
                                match = re.fullmatch(
                                    r'X(-?\d+)Y(-?\d+)', line.strip(), re.IGNORECASE
                                )
                                if match:
                                    allowed.add(
                                        f'X{int(match.group(1))}Y{int(match.group(2))}'
                                    )
                    except OSError:
                        # The report exists, so do not count locations when it
                        # cannot be read; failing open would include non-T sites.
                        logging.exception(
                            'Failed to read wafer T-location report: %s', t_report
                        )
                        allowed = set()

            counted_pass = sorted(raw_pass if allowed is None else (raw_pass & set(allowed)))
            counted_fail = sorted(raw_fail if allowed is None else (raw_fail & set(allowed)))

            all_locations = set()
            if box_states:
                for (col_idx, row_idx) in box_states:
                    all_locations.add(_loc_for_grid(col_idx, row_idx))
            elif grid_boxes:
                cols = max(1, len(set(bx for bx, _, _, _ in grid_boxes)))
                for idx, _ in enumerate(grid_boxes):
                    col_idx = idx % cols
                    row_idx = idx // cols
                    all_locations.add(_loc_for_grid(col_idx, row_idx))

            all_locations = sorted(all_locations)

            img_dir = os.path.dirname(image_path) or '.'
            img_name = os.path.splitext(os.path.basename(image_path))[0]
            sidecar_path = os.path.join(img_dir, f"{img_name}.location_count.file")
            os.makedirs(img_dir, exist_ok=True)

            report_lines = [
                f"# Location count for image: {os.path.basename(image_path)}",
                f"# Generated at: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
                f"RAW_PASS={len(raw_pass)}",
                f"RAW_PASS_LOCATIONS={','.join(sorted(raw_pass)) if raw_pass else 'NONE'}",
                f"COUNTED_PASS={len(counted_pass)}",
                f"COUNTED_PASS_LOCATIONS={','.join(counted_pass) if counted_pass else 'NONE'}",
                f"ALL_LOCATIONS={','.join(all_locations) if all_locations else 'NONE'}",
            ]
            if raw_fail:
                report_lines.extend([
                    f"RAW_FAIL={len(raw_fail)}",
                    f"RAW_FAIL_LOCATIONS={','.join(sorted(raw_fail))}",
                ])
            if counted_fail:
                report_lines.extend([
                    f"COUNTED_FAIL={len(counted_fail)}",
                    f"COUNTED_FAIL_LOCATIONS={','.join(counted_fail)}",
                ])

            # Preserve an existing sidecar created earlier; do not overwrite the first-write.
            if os.path.exists(sidecar_path):
                logging.info(f"Preserving existing sidecar (not overwriting): {sidecar_path}")
            else:
                with open(sidecar_path, 'w', encoding='utf-8') as f:
                    f.write("\n".join(report_lines) + "\n")
        except Exception:
            logging.exception("Failed to write live location_count sidecar")

    def _resolve_live_target_path_for_frame(self):
        """Infer the target image path for a live frame before the image is saved."""
        try:
            pos = (getattr(self, '_current_insp_location', '') or '').strip().upper()
            if not pos:
                pos = (getattr(self, '_inspection_pos', '') or '').strip().upper()
            if pos:
                base_dir = self._resolve_current_wafer_folder() or os.getcwd()
                if os.path.isdir(base_dir):
                    return os.path.join(base_dir, f"{pos}.png")
            return None
        except Exception:
            return None

    @QtCore.pyqtSlot(str, str, str, object)
    def _handle_inspection_result(self, inst_name: str, pos: str, result: str, frame):
        """Handle INSP_TEST/INSP_SKIP result artifacts.

        - FAIL (IDI/Die Count): popup + thumbnail + save
        - PASS (IDI): no popup, no save/thumbnail
        - PASS (Die Count): no popup, but still save + thumbnail
        """
        try:
            result_u = (result or "").strip().upper()
            if result_u not in ("P", "F", "I"):
                result_u = "P"
            
            current_mode = str(getattr(self, '_current_inspection_mode', 'IDI') or 'IDI').strip()
            is_die_count_mode = (current_mode == 'Die Count')
            
            # Mark position as green in CMAP only on successful result (RESULT=P)
            # For IDC (Die Count) mode, SKIP marking - keep red boxes red even on PASS
            if result_u == 'P' and not is_die_count_mode:
                self._mark_cmap_position_tested(pos)

            if is_die_count_mode:
                self._apply_inspection_result_to_die_count_boxes(result_u, pos)
            
            # Change B and P color markers to T at INSP location (for location-related cells)
            if pos:
                self._change_bp_markers_to_t_at_insp_location(pos)

            if frame is None:
                logging.warning(f"âš ï¸ Cannot handle {inst_name} result={result_u}: frame is None")
                return

            wafer_folder = self._resolve_current_wafer_folder()
            if not wafer_folder:
                logging.warning(f"âš ï¸ Cannot handle {inst_name} result={result_u}: wafer_folder unavailable")
                return

            save_image = self._prepare_inspection_save_image(frame, None)
            display_frame = save_image if save_image is not None else frame

            # Always show the snapped/annotated frame on main video display.
            self._show_frame(display_frame)

            # Keep the IDI display on the selected Inkdot Position value.
            try:
                if hasattr(self, 'info_inkdot_result_lbl') and self.info_inkdot_result_lbl.isVisible():
                    txt = None
                    if not is_die_count_mode and hasattr(self, '_selected_inkdot_result'):
                        val = getattr(self, '_selected_inkdot_result', None)
                        if val is not None:
                            txt = f"Inkdot Position: {int(val)}"
                    if txt is None:
                        txt = f"Inkdot Position: {pos}" if pos else "Inkdot Position: -"
                    self.info_inkdot_result_lbl.setText(txt)
            except Exception:
                pass

            # PASS handling policy:
            # - No popup for PASS in any mode.
            # - Only Die Count keeps PASS artifacts (thumbnail + save).
            if result_u == 'P' and not is_die_count_mode:
                self._update_inspection_summaries(wafer_folder, pos, result_u, inst_name, 'N/A')
                logging.info(f"âœ… {inst_name} RESULT=P in IDI mode: no popup, no save/thumbnail")
                self._reset_etx_state()
                self._inspection_pos = ''
                return

            if inst_name == 'INSP_TEST':
                subfolder = 'active_die'
            else:
                subfolder = 'non_active_die'

            # Ensure session_info has wafer folder for saving.
            if not self.session_info:
                self.session_info = {}
            if not self.session_info.get("wafer_folder"):
                self.session_info["wafer_folder"] = wafer_folder

            reason = 'inspection_failure' if result_u == 'F' else 'inspection_pass'
            async_save = bool(is_die_count_mode)
            success, filename, full_path = self.save_inspection_image(
                display_frame,
                subfolder_name=subfolder,
                pos_str=pos,
                reason=reason,
                command_type=inst_name,
                async_save=async_save,
            )

            # The sidecar is generated before the file save so it reflects the
            # currently visible box state immediately as the inspection result is
            # processed.

            # Ensure summaries are updated for every inspection result.
            self._update_inspection_summaries(wafer_folder, pos, result_u, inst_name, filename if filename else 'N/A')

            # Always add thumbnail for both PASS and FAIL.
            try:
                self._ensure_thumbs_visible()
                if hasattr(self, 'thumbs') and self.thumbs is not None:
                    if success and filename:
                        thumb_label = os.path.splitext(filename)[0]
                    else:
                        thumb_label = f"{inst_name}_{pos}_{result_u}".strip("_")
                    self.thumbs.add_thumbnail(display_frame, thumb_label)
                    try:
                        self.thumbs.update()
                    except Exception:
                        pass
            except Exception as thumb_ex:
                logging.warning(f"âš ï¸ Failed to add thumbnail for {inst_name} result={result_u}: {thumb_ex}")

            if success:
                if async_save:
                    logging.info(f"âœ… {inst_name} RESULT={result_u} image queued for save: {subfolder}/{filename}")
                else:
                    logging.info(f"âœ… {inst_name} RESULT={result_u} image saved to {subfolder}/{filename}")
                logging.info(f"   Full path: {full_path}")
            else:
                logging.warning(f"âš ï¸ Failed to save {inst_name} RESULT={result_u} image")

            if result_u == 'F':
                if not is_die_count_mode:
                    self._show_inspection_failure_popup(display_frame, inst_name, pos)
                self._ref_box_turn_red = True
                self._ref_box_red_timer.stop()
                self._ref_box_red_timer.start()

            # Reset ETX state after image handling.
            self._reset_etx_state()
            self._inspection_pos = ''

        except Exception as e:
            logging.exception(f"âŒ Error handling {inst_name} inspection result: {e}")
        finally:
            # After each INSP command response in Die Count mode, clear
            # temporary per-cell PASS/FAIL states so the next frame redraws
            # all grid boxes with the default blue color.
            try:
                current_mode = str(getattr(self, '_current_inspection_mode', 'IDI') or 'IDI').strip()
                if current_mode == 'Die Count':
                    # Keep the inspection-result box colors visible after each INSP command.
                    self._current_insp_location = None
                    self._inspection_pos = ''
            except Exception:
                pass

    def _apply_inspection_result_to_die_count_boxes(self, result: str, pos: str | None = None):
        """Persist an inspection PASS/FAIL result as the visual state for Die Count boxes."""
        try:
            current_mode = str(getattr(self, '_current_inspection_mode', 'IDI') or 'IDI').strip()
            if current_mode != 'Die Count':
                return

            state = classify_inspection_box_state(result)
            grid_cells = list(getattr(self, '_last_grid_cells', []) or [])
            if not grid_cells:
                self._die_count_inspection_result_states = {}
                return

            self._die_count_inspection_result_states = {
                idx: state for idx in range(len(grid_cells))
            }
            self._last_inspection_box_state = state
            self._last_inspection_box_state_pos = pos or ''
            logging.debug(f"ðŸ§­ Applied Die Count inspection state {state} to {len(grid_cells)} boxes at {pos or '-'}")
        except Exception:
            logging.debug("Failed to apply inspection box state", exc_info=True)

    @QtCore.pyqtSlot(str, str, object)
    def _handle_inspection_failure(self, inst_name: str, pos: str, frame):
        """Backward-compatible wrapper for legacy failure-only invocations."""
        self._handle_inspection_result(inst_name, pos, 'F', frame)
        
    def __init__(self, splash: QtWidgets.QDialog | None = None):
        super().__init__()
        self.signal_show_start_lot_map_error.connect(self._on_signal_show_start_lot_map_error)
        self.signal_show_end_lot_payload_preview.connect(
            self.show_end_lot_payload_preview,
            QtCore.Qt.BlockingQueuedConnection,
        )
        # Optional splash dialog shown during startup. Close when ready.
        self._splash = splash
        
        self.config = config  # Initialize config from global variable
        
        # Initialize CMAP tested positions cache (persists across window opens/closes)
        self._tested_positions_cache = set()
        
        # Initialize accumulated INSP marks cache (in-memory only)
        self._accumulated_insp_marks = set()  # Set of (col, row) tuples from all INSP commands

        # By default, hide the interactive inspection review dialog; set
        # `self._inspection_review_dialog_enabled = True` to re-enable it.
        self._inspection_review_dialog_enabled = False
        
        self._blink_timer = QtCore.QTimer(self) 
        self._blink_timer.setInterval(500)  # ms
        self._blink_timer.timeout.connect(self._toggle_warning_blink)
        self._blink_visible = True

        self.frame_id = 0
        self.last_stop_frame_id = None

        self.setWindowTitle(f"Die_Count_System_{TINK_ID}.02")
        self.resize(1400, 900)

        self.view_zoom = 1.0
        self.view_cx = None
        self.view_cy = None
        self._dragging = False
        self._last_mouse_pos = None
        self._last_frame_shape = None 

        self._wheel_cooldown_until = 0.0

        self._view_roi = None
        self._pixmap_rect = None
        self._render_map = None

        self._saved_ref_box1 = None
        self._saved_ref_box2 = None
        self._saved_ref_box3 = None
        self._alignment_box = None
        self._alignment_box_draw_mode = False
        self._first_wafer_session_complete = False  # Flag: track if first wafer session completed
        self.ref_draw_mode = False
        self.ref_draw_target = 1
        self._roi_box = None
        self._roi_draw_mode = False
        self._roi_dragging = None
        
        # IDC mode: track current inspection location for XY labels on boxes
        self._current_insp_location = None  # e.g., "X9Y6"
        self._current_insp_wxh = (9, 5)  # Width x Height of box grid
        self._rb_origin_local_pos = None
        self._rb_active = False
        self._current_insp_hidden_cells = set()  # Track which IDC boxes are hidden after INSP cmd - for CMAP visualization
        self._displayed_boxes_for_cmap = set()  # Track which boxes are displayed on video (for CMAP 'T' marking only)
        self._displayed_box_states_for_cmap = {}  # Track current IDC video box result colors for CMAP visualization
        self._accumulated_displayed_boxes = set()  # Accumulate all displayed boxes across multiple INSP locations
        self._ref_dialog_shown = False  # Flag: drawing only allowed when dialog shown
        self._pending_ref_dialog = None  # Keep dialog alive while shown

        self.ref_edit_mode = False
        self.ref_edit_target = 1
        self._edit_active = False
        self._edit_handle = None
        self._edit_last_img_pt = None
        self._edit_start_box = None
 
        self._hide_prev_grid = False

        # âœ… Ref box red highlight: turns red for 3 seconds when inspection fails
        self._ref_box_turn_red = False
        self._ref_box_red_timer = QtCore.QTimer(self)
        self._ref_box_red_timer.setSingleShot(True)
        self._ref_box_red_timer.setInterval(3000)  # 3 seconds
        self._ref_box_red_timer.timeout.connect(self._on_ref_box_red_timeout)

        self._hover_label_pos = None
        self._hover_img_pt = None
        self._hover_target = None
        self._hover_handle = None

        self._proj_pairs_cache = []
        self._hover_is_projected = False
        self._hover_proj_cell = None
        self._hover_proj_box = None

        self._edit_is_projected = False
        self._edit_cell_box = None
        self._edit_start_proj_box = None

        self.worker_thread = None
        self.worker = None
        self.worker_busy = False

        self._violation_popup = None
        
        # Track blur variance for ETX checking
        self._last_blur_variance = None
   
        # Ref1 default color: yellow (BGR)
        self.COLOR_REF1 = (0, 255, 255)  # Yellow for Ref boxes
        # After IDC cmap generation is confirmed, force all ref boxes to blue.
        self._idc_refs_force_blue = False
        self.BOX_THICK = 1
        
        # ETX and violation display state
        self._current_etx_code = None  # Current ETX code (4=small, 5=offset, 6=shape, 7=missing)
        self._current_violation_type = None  # violation type: "small", "intersect", "shape", etc.
        self._current_violation_accuracy = None  # accuracy percentage
        self._current_violation_size = None  # size (for small violations)
        self._current_detected_min_pct = None  # Detected greyscale min intensity percentage
        self._current_detected_max_pct = None  # Detected greyscale max intensity percentage
        self._pending_display_frame = None  # Frame to display when _display_pending_frame() is called
        self._last_die_count_pass_boxes = 0
        self._last_die_count_fail_boxes = 0
        self._die_count_inspection_result_states = {}
        self._pending_force_pass_inkdot_distance = False

        self.session_info = None
        self.collect_folder = None
        self._image_save_queue = queue.Queue(maxsize=128)
        self._image_save_worker_stop = threading.Event()
        self._image_save_worker_thread = None
        self._start_async_image_save_worker()
        
        # Wafer session variables (from START_LOT and START_WAFER commands)
        self._wafer_control_map_name = None
        self._wafer_device_name = None
        self._wafer_lot_name = None
        self._wafer_id = None
        self._prev_wafer_id = None  # Track previous wafer ID to detect new wafers
        self._wafer_session_ready = False  # True only after START_WAFER succeeds
        self._start_wafer_count_by_lot = {}  # Count successful START_WAFER commands per lot for second-event export
        self._seen_wafer_ids_by_lot = {}  # Track seen wafer IDs within each lot for reink detection
        self._wafer_result_summary = {}  # wafer_id -> {'pass': int, 'fail': int, 'path': str, 'trigger': str}
        self._wafer_result_history = []  # ordered history of wafer results for UI list
        self._wafer_generation_status = {}  # wafer_id -> progress text during report generation
        self._end_lot_counting_active = False
        self._reink_mode_active = False
        self._pending_start_wafer_snapshot = False  # Take snapshot on first INSP_TEST or INSP_SKIP after START_WAFER
        self._idi_lot_active = False  # True after START_LOT in IDI mode; blocks mode switching until END_LOT
        self._current_inspection_mode = 'Die Count'
        
        # Detection state for inspection commands (INSP_TEST, INSP_SKIP)
        self._last_detection_violations = None  # Store violations from last detection
        self._last_frame_detections = None  # Store detections from last frame
        # Inspection command coordination
        self._inspection_in_progress = False  # True while INSP_TEST/INSP_SKIP processing a capture
        self._last_violation_frame = None  # Cached annotated frame when a violation was detected
        self._last_violation_ts = 0.0

        # Update splash (if present) while building UI
        try:
            if getattr(self, "_splash", None) is not None:
                try:
                    self._splash.set_progress(5, "Starting: building UI...")
                except Exception:
                    pass
        except Exception:
            pass

        self._setup_ui()
        # Defer prompting for control map until after UI is shown
        try:
            # Ensure we only prompt once after UI show
            self._startup_prompted_for_control_map = False
        except Exception:
            pass

        try:
            if getattr(self, "_splash", None) is not None:
                try:
                    self._splash.set_progress(25, "UI initialized...")
                except Exception:
                    pass
        except Exception:
            pass
        # Apply mode-specific UI visibility at startup according to config
        try:
            # Mode label removed from display
            # Update controls visibility (hides model controls for Die Count)
            if hasattr(self, '_update_controls_for_mode'):
                self._update_controls_for_mode(self._current_inspection_mode)
        except Exception:
            pass

        self.rubberband = QtWidgets.QRubberBand(QtWidgets.QRubberBand.Rectangle, self.video_lbl)

        self._state_init()

        cam_cfg = self._get_camera_config()

        self.camera = CameraThread(cfg=cam_cfg)
        self.detector = None
        try:
            if getattr(self, "_splash", None) is not None:
                try:
                    self._splash.set_progress(50, "Camera initialized...")
                except Exception:
                    pass
        except Exception:
            pass

        self.ink_masks = []

        self.last_drawn = None
        self.last_results = None

        self.timer = QtCore.QTimer()
        self.timer.timeout.connect(self._on_update_frame)
        self.timer.start(0)
        logging.info("ðŸ“º [MainWindow] Frame update timer started (0ms interval - runs as fast as possible)")

        self._continue_countdown_timer = QtCore.QTimer()
        self._continue_countdown_timer.setInterval(1000)
        self._continue_countdown_timer.timeout.connect(self._on_continue_countdown)
        self._continue_countdown = 0

        # GPU Monitoring Timer (refresh every 500ms)
        self._gpu_monitor_timer = QtCore.QTimer()
        self._gpu_monitor_timer.setInterval(500)
        self._gpu_monitor_timer.timeout.connect(self._on_update_gpu_stats)
        self._gpu_monitor_timer.start()

        # GPU/device info will be displayed in _after_show_layout_ready() after window is shown

        # Initialize Network Server for external connections
        network_cfg = config.get("network", {})
        enable_server = network_cfg.get("enable_server", True)
        server_host = network_cfg.get("host", "127.0.0.1")
        server_port = network_cfg.get("port", 8888)

        self._network_enabled = enable_server
        self._network_host = server_host
        self._network_port = server_port
        self.connection_server = None
        if enable_server:
            self.connection_server = ConnectionServer(host=server_host, port=server_port, main_window=self, config=config)
            # Configure the inkdot_distance_handler with the same config
            import inkdot_distance_handler
            inkdot_distance_handler.configure_handler(config)
            self.connection_server.start()
            try:
                if getattr(self, "_splash", None) is not None:
                    try:
                        self._splash.set_progress(75, "Network server starting...")
                    except Exception:
                        pass
            except Exception:
                pass
            self._update_network_status_labels()
        else:
            logging.info("â¸ï¸ Network server disabled in config")
            self._update_network_status_labels()

        self._last_display_frame = None

        self.fullscreen_window = None
        self.is_fullscreen = False

        self.video_lbl.setFocus(Qt.OtherFocusReason)

        self.stop_shortcut = QtWidgets.QShortcut(QtGui.QKeySequence("S"), self)
        self.stop_shortcut.activated.connect(self._on_stop_hotkey)  # GATED

        self.esc_shortcut = QtWidgets.QShortcut(QtGui.QKeySequence("Escape"), self)
        self.esc_shortcut.activated.connect(self._on_escape)
        
        # Connect signals for thread-safe operations
        self.signal_show_violation_popup.connect(self._on_signal_show_violation_popup)

        QtCore.QTimer.singleShot(0, self._toggle_video_fullscreen)

        # Close the splash dialog (if provided) now that initialization is finished.
        try:
            if getattr(self, "_splash", None) is not None:
                try:
                    try:
                        self._splash.set_progress(100, "Ready")
                    except Exception:
                        pass
                    self._splash.close()
                except Exception:
                    pass
        except Exception:
            pass

    def showEvent(self, event):
        super().showEvent(event)
        QtCore.QTimer.singleShot(0, self._after_show_layout_ready)

    def _after_show_layout_ready(self):
        try:
            if self._last_display_frame is not None:
                self._show_frame(self._last_display_frame)
            else:
                w = max(1, self.video_lbl.width())
                h = max(1, self.video_lbl.height())
                placeholder = np.zeros((h, w, 3), dtype=np.uint8)
                self._show_frame(placeholder)
            
            # Display GPU/device info immediately after UI is fully loaded
            self._refresh_gpu_device_info()
        except Exception:
            pass

    def _setup_ui(self):
        self._main_layout = QtWidgets.QVBoxLayout(self)
        main_layout = self._main_layout
        main_layout.setContentsMargins(8, 8, 8, 8)
        main_layout.setSpacing(8)

        self.top_bar = QtWidgets.QWidget()
        top_row = QtWidgets.QHBoxLayout(self.top_bar)
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(6)

        self.top_continue_btn = QtWidgets.QPushButton("CONTINUE")
        self.top_continue_btn.setFixedHeight(36)
        self.top_continue_btn.setVisible(False)
        self.top_continue_btn.setStyleSheet("""
            QPushButton {
                background-color: #dc3545;
                color: white;
                border-radius: 8px;
                padding: 6px 14px;
                font-weight: bold;
                font-size: 14px;
            }
            QPushButton:hover { background-color: #c82333; }
            QPushButton:pressed { background-color: #bd2130; }
        """)
        self.top_continue_btn.clicked.connect(self._on_continue)

        icon_path = r"C:\Users\zbtc3y\Documents\Syad\Inking Detection 1\Inking Detection 1\icon\fullscreen.jpg"
        self.fullscreen_btn = QtWidgets.QPushButton()
        self.fullscreen_btn.setToolTip("Fullscreen")
        if os.path.exists(icon_path):
            icon = QtGui.QIcon(icon_path)
            self.fullscreen_btn.setIcon(icon)
            self.fullscreen_btn.setIconSize(QtCore.QSize(24, 24))
        else:
            self.fullscreen_btn.setText("⛶")
            font = self.fullscreen_btn.font()
            font.setPointSize(14)
            self.fullscreen_btn.setFont(font)

        self.fullscreen_btn.setStyleSheet("""
            QPushButton {
                background-color: #ffffff;
                color: #000000;
                border: 1px solid #333333;
                border-radius: 8px;
                padding: 6px;
            }
            QPushButton:hover {
                background-color: #f2f2f2;
                border: 1px solid #4d4d4d;
            }
            QPushButton:pressed {
                background-color: #ff8c00;
                border: 1px solid #cc6f00;
                color: #000000;
        }""")
        self.fullscreen_btn.setFixedSize(36, 36)
        self.fullscreen_btn.clicked.connect(self._toggle_video_fullscreen)

        # New button for forcing INKDOT_DISTANCE pass
        self.force_pass_inkdot_btn = QtWidgets.QPushButton("End Process")
        self.force_pass_inkdot_btn.setFixedSize(120, 36)
        self.force_pass_inkdot_btn.setToolTip("Click to force the next INKDOT_DISTANCE response to ECD=0, ETX=1")
        self.force_pass_inkdot_btn.clicked.connect(self._on_force_pass_inkdot_distance_clicked)
        self.force_pass_inkdot_btn.hide()  # âœ… Add this line
        self.force_pass_inkdot_btn.setStyleSheet("""
            QPushButton {
                background-color: #ffffff;
                color: #000000;
                border: 1px solid #333333;
                border-radius: 8px;
                padding: 6px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #f2f2f2;
                border: 1px solid #4d4d4d;
            }
        """)

        self.network_info_lbl = QtWidgets.QLabel("Connect to: --:--")
        self.network_info_lbl.setToolTip("Host and port for external software to connect to")
        self.network_info_lbl.setStyleSheet("""
            QLabel {
                color: #222222;
                background-color: rgba(240, 248, 255, 220);
                border: 1px solid #b0b0b0;
                border-radius: 10px;
                padding: 4px 10px;
                font-size: 11px;
            }
        """)
        self.network_info_lbl.setFixedHeight(36)
        self.network_info_lbl.setVisible(False)

        self.network_status_lbl = QtWidgets.QLabel("Disconnected")
        self.network_status_lbl.setStyleSheet("""
            QLabel {
                color: white;
                background-color: #dc3545;
                border-radius: 10px;
                padding: 4px 10px;
                font-weight: bold;
                font-size: 11px;
            }
        """)
        self.network_status_lbl.setFixedHeight(36)
        self.network_status_lbl.setVisible(False)

        self.zoom_reset_btn = QtWidgets.QPushButton("Reset")
        self.zoom_reset_btn.setFixedHeight(36)
        self.zoom_reset_btn.setToolTip("Reset Zoom")
        self.zoom_reset_btn.clicked.connect(self._reset_zoom)
        self.zoom_reset_btn.hide()

        self.expand_btn = QtWidgets.QPushButton()
        self.expand_btn.setCheckable(True)
        self.expand_btn.setChecked(False)
        self.expand_btn.setStyleSheet("""
            QPushButton {
                background-color: darkorange;
                color: white;
                border-radius: 8px;
                padding: 6px 12px;
                font-weight: bold;
                font-size: 14px;
            }
            QPushButton:hover { background-color: orange; }
            QPushButton:pressed { background-color: #ff8c00; }
            QPushButton:checked { background-color: #ff7f00; }
        """)

        self.idc_confirm_btn = QtWidgets.QPushButton("Generate cmap")
        self.idc_confirm_btn.setEnabled(False)
        self.idc_confirm_btn.setVisible(False)
        self.idc_confirm_btn.setFixedHeight(36)
        self.idc_confirm_btn.clicked.connect(self._on_idc_confirm_btn_clicked)

        self.track_in_btn = QtWidgets.QPushButton("Track In")
        self.track_in_btn.setVisible(False)
        self.track_in_btn.setFixedHeight(36)
        self.track_in_btn.setToolTip("Enter a new control map and draw its reference boxes")
        self.track_in_btn.setStyleSheet("""
            QPushButton {
                background-color: #198754;
                color: white;
                border: none;
                border-radius: 8px;
                padding: 6px 12px;
                font-weight: bold;
            }
            QPushButton:hover { background-color: #157347; }
            QPushButton:pressed { background-color: #146c43; }
        """)
        self.track_in_btn.clicked.connect(self._on_track_in_clicked)

        self.ref_reset_btn = QtWidgets.QPushButton("Reset")
        self.ref_reset_btn.setToolTip("Clear current reference boxes and re-enter ROI drawing")
        self.ref_reset_btn.setFixedHeight(36)
        self.ref_reset_btn.setVisible(False)
        self.ref_reset_btn.setStyleSheet("""
            QPushButton {
                background-color: #dc3545;
                color: white;
                border: none;
                border-radius: 8px;
                padding: 6px 12px;
                font-weight: bold;
            }
            QPushButton:hover { background-color: #c82333; }
            QPushButton:pressed { background-color: #b21f2d; }
        """)
        self.ref_reset_btn.clicked.connect(self._reset_reference_and_overlay_state)

        self.pdpw_lbl = QtWidgets.QLabel("PDPW: -")
        self.pdpw_lbl.setFixedHeight(36)
        self.pdpw_lbl.setStyleSheet("color: #0066cc; font-weight: bold; padding: 0 4px;")
        self.pdpw_lbl.setVisible(False)

        top_row.addWidget(self.top_continue_btn)
        top_row.addWidget(self.fullscreen_btn)
        top_row.addWidget(self.force_pass_inkdot_btn)
        top_row.addWidget(self.track_in_btn)
        top_row.addWidget(self.idc_confirm_btn)
        top_row.addWidget(self.ref_reset_btn)
        top_row.addWidget(self.pdpw_lbl)
        top_row.addWidget(self.network_info_lbl)
        top_row.addWidget(self.network_status_lbl)
        
        camera_lbl = QtWidgets.QLabel("")
        camera_lbl.setVisible(False)

        mode_layout = QtWidgets.QHBoxLayout()
        mode_layout.setContentsMargins(0, 0, 0, 0)
        mode_layout.setSpacing(6)
        mode_layout.addWidget(camera_lbl)
        self.reink_mode_lbl = QtWidgets.QLabel("")
        self.reink_mode_lbl.setStyleSheet(
            "color: #b71c1c; font-weight: bold; font-size: 11px; "
            "background-color: rgba(255, 235, 238, 170); padding: 2px 6px; border-radius: 4px;"
        )
        self.reink_mode_lbl.setVisible(False)
        mode_layout.addWidget(self.reink_mode_lbl)
        top_row.addLayout(mode_layout)
        top_row.addStretch(1)
        top_row.addWidget(self.expand_btn)
        self._main_layout.addWidget(self.top_bar)

        self.status_bar = QtWidgets.QWidget()
        status_row = QtWidgets.QHBoxLayout(self.status_bar)
        status_row.setContentsMargins(0, 0, 0, 0)
        status_row.setSpacing(10)

        self.model_status_lbl = QtWidgets.QLabel("Model: Not loaded")
        self.ref_lbl = QtWidgets.QLabel("Reference: Not set")

        # Info: Inkdot Position label (shown in IDI mode next to Ref state)
        # Create label here so other components can update it (ReferenceDrawingDialog, handlers)
        self.info_inkdot_result_lbl = QtWidgets.QLabel("Inkdot Position: -")
        # Match `ref_lbl` font/appearance&
        try:
            self.info_inkdot_result_lbl.setFont(self.ref_lbl.font())
        except Exception:
            pass

        self.info_control_map_lbl = QtWidgets.QLabel("ControlMap: -")
        self.info_device_lbl = QtWidgets.QLabel("Device: -")
        self.info_lot_lbl = QtWidgets.QLabel("Lot: -")
        self.info_wafer_lbl = QtWidgets.QLabel("Wafer: -")

        subtle = "color:#555;"
        # Enhanced styling for session info - more visible
        info_style = "color: #0066cc; font-weight: bold; background-color: rgba(200, 220, 255, 100); padding: 2px 4px; border-radius: 3px;"
        self.info_control_map_lbl.setStyleSheet(info_style)
        # Make the inkdot label match the `ref_lbl` font/style (do not change ref style)
        try:
            self.info_inkdot_result_lbl.setFont(self.ref_lbl.font())
        except Exception:
            pass
        self.info_device_lbl.setStyleSheet(info_style)
        self.info_lot_lbl.setStyleSheet(info_style)
        self.info_wafer_lbl.setStyleSheet(info_style)

        self.blur_lbl = QtWidgets.QLabel("Blur: N/A")
        self.blur_lbl.setStyleSheet("color: #1a73e8; font-weight: bold;")
        self.fps_lbl = QtWidgets.QLabel("FPS:0")
        self.fps_lbl.setStyleSheet("font-weight: bold;")
        self.status_gpu_lbl = QtWidgets.QLabel("GPU: -")
        self.status_gpu_lbl.setStyleSheet("color: #0066cc; font-weight: bold;")
        self.idc_die_count_status_lbl = QtWidgets.QLabel("WXH: -")
        self.idc_die_count_status_lbl.setStyleSheet("color: #0066cc; font-weight: bold;")
        self.idc_die_count_status_lbl.setVisible(False)

        status_row.addWidget(self.model_status_lbl)
        status_row.addWidget(self.ref_lbl)
        status_row.addWidget(self.info_inkdot_result_lbl)
        status_row.addWidget(self.info_control_map_lbl)
        status_row.addWidget(self.info_device_lbl)
        status_row.addWidget(self.info_lot_lbl)
        status_row.addWidget(self.info_wafer_lbl)
        status_row.addWidget(self.idc_die_count_status_lbl)
        status_row.addStretch(1)
        status_row.addWidget(self.status_gpu_lbl)
        status_row.addWidget(self.blur_lbl)
        status_row.addWidget(self.fps_lbl)

        self._main_layout.addWidget(self.status_bar)

        self.wafer_results_dialog = DraggableDialog(self)
        self.wafer_results_dialog.setObjectName("waferResultsDialog")
        self.wafer_results_dialog.resize(260, 220)
        self.wafer_results_dialog.setMinimumWidth(180)
        self.wafer_results_dialog.setMinimumHeight(160)
        self.wafer_results_dialog.setMaximumSize(16777215, 16777215)
        self.wafer_results_dialog.setSizeGripEnabled(True)
        self.wafer_results_dialog.setWindowFlags(
            self.wafer_results_dialog.windowFlags() | QtCore.Qt.WindowMinMaxButtonsHint | QtCore.Qt.WindowStaysOnTopHint
        )
        self.wafer_results_dialog.setStyleSheet("""
            QDialog {
                background: rgba(245, 245, 245, 220);
                border: 1px solid #cfcfcf;
                border-radius: 10px;
            }
        """)

        popup_layout = QtWidgets.QVBoxLayout(self.wafer_results_dialog)
        popup_layout.setContentsMargins(12, 12, 12, 12)
        popup_layout.setSpacing(8)

        self.wafer_results_list = QtWidgets.QListWidget(self.wafer_results_dialog)
        self.wafer_results_list.setAlternatingRowColors(True)
        self.wafer_results_list.setMinimumHeight(120)
        self.wafer_results_list.setMinimumWidth(180)
        self.wafer_results_list.setMaximumHeight(16777215)
        self.wafer_results_list.setMaximumWidth(16777215)
        self.wafer_results_list.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarAsNeeded)
        self.wafer_results_list.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.wafer_results_list.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Expanding)
        self.wafer_results_list.setVisible(True)
        self.wafer_results_list.setStyleSheet("""
            QListWidget {
                background: rgba(245, 245, 245, 220);
                border: 1px solid #d0d0d0;
                border-radius: 8px;
                padding: 4px;
                color: #1a1a1a;
            }
            QListWidget::item {
                padding: 6px 8px;
            }
        """)
        popup_layout.addWidget(self.wafer_results_list, stretch=1)

        self.wafer_results_dialog.hide()
        # Flag to track when operator hid results via Control Map entry
        self._wafer_results_hidden_by_ctrlmap = False

        self.splitter = QtWidgets.QSplitter(Qt.Horizontal)
        self.splitter.setChildrenCollapsible(False)

        left_frame = QtWidgets.QFrame()
        lf_layout = QtWidgets.QVBoxLayout(left_frame)
        lf_layout.setContentsMargins(0, 0, 0, 0)

        self.warning_widget = QtWidgets.QWidget()
        warn_layout = QtWidgets.QHBoxLayout(self.warning_widget)
        warn_layout.setContentsMargins(0, 0, 0, 0)
        self.warning_lbl = QtWidgets.QLabel("")
        self.warning_lbl.setStyleSheet("""
            background-color: rgba(200,0,0,200);
            color: white;
            font-size:14px;
            font-weight:bold;
            padding:6px;
            border-radius:5px;
        """)
        self.warning_lbl.setAlignment(Qt.AlignCenter)
        self.continue_btn = QtWidgets.QPushButton("Continue")
        self.continue_btn.setEnabled(False)
        self.continue_btn.setStyleSheet("""
            QPushButton {
                background-color: #28a745; color: white;
                font-size: 18px; font-weight: bold;
                padding: 10px 26px; border-radius: 8px;
            }
            QPushButton:disabled { background-color: #a5d6a7; color: #ffffff; }
            QPushButton:hover:!disabled { background-color: #218838; }
        """)
        self.continue_btn.setVisible(False)

        self.warning_widget.hide()
        warn_layout.addWidget(self.warning_lbl)
        warn_layout.addWidget(self.continue_btn)
        lf_layout.addWidget(self.warning_widget)

        self.wafer_results_list.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Expanding)
        self.wafer_results_list.setMinimumWidth(180)
        self.wafer_results_list.setMaximumWidth(16777215)

        self.video_lbl = QtWidgets.QLabel()
        self.video_lbl.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Expanding)
        self.video_lbl.setMinimumSize(640, 320)
        self.video_lbl.setAlignment(Qt.AlignCenter)
        self.video_lbl.setStyleSheet("background: #000000;")
        self.video_lbl.setScaledContents(False)

        video_row = QtWidgets.QWidget()
        video_row_layout = QtWidgets.QHBoxLayout(video_row)
        video_row_layout.setContentsMargins(0, 0, 0, 0)
        video_row_layout.setSpacing(8)
        video_row_layout.addWidget(self.video_lbl, 1)
        lf_layout.addWidget(video_row)

        self.video_lbl.setMouseTracking(True)
        self.video_lbl.setFocusPolicy(Qt.StrongFocus)
        self.video_lbl.installEventFilter(self)

        self.splitter.addWidget(left_frame)

        self.controls_widget = QtWidgets.QWidget()
        ctrl_layout = QtWidgets.QVBoxLayout(self.controls_widget)
        ctrl_layout.setContentsMargins(6, 6, 6, 6)

        group = QtWidgets.QGroupBox("Detection Controls")
        form = QtWidgets.QFormLayout()
        self.conf_spin = QtWidgets.QDoubleSpinBox()
        self.conf_spin.setRange(0, 100)
        self.conf_spin.setValue(INK_CONF_DEFAULT)

        self.shape_conf_spin = QtWidgets.QDoubleSpinBox()
        self.shape_conf_spin.setRange(0, 100)
        self.shape_conf_spin.setValue(SHAPE_CONF_DEFAULT)

        form.addRow("Ink Dot Conf (%)", self.conf_spin)
        form.addRow("Shape Conf (%)", self.shape_conf_spin)
        self.area_spin = QtWidgets.QDoubleSpinBox(self.controls_widget)
        self.area_spin.setRange(0,100)
        self.area_spin.setValue(AREA_PCT_DEFAULT)
        form.addRow("Area (% of ref)", self.area_spin)
        self._area_threshold_row_index = form.rowCount() - 1
        self.blur_spin = QtWidgets.QDoubleSpinBox(self.controls_widget)
        self.blur_spin.setRange(0,1000)
        self.blur_spin.setValue(BLUR_VARIANCE_DEFAULT)
        form.addRow("Blur (variance)", self.blur_spin)
        
        # Store form row references for model-related controls to hide them in Die Count mode
        self._form_model_rows = []
        for i in range(form.rowCount() - 4, form.rowCount() - 1):
            self._form_model_rows.append(i)
        
        # Grayscale Coverage and Intensity controls removed - related to disabled missing_ink detection

        # Period of Inference Inspection (seconds) - how long to wait for ink detection before checking inference

        # Removed deprecated checkboxes: Show Only Bad Inking & Collect Only On Violation
        # Small Ink Min/Max controls removed - not needed in die count mode

        # Read from current mode's config (needed for both small and greyscale sliders)
        current_mode = str(getattr(self, '_current_inspection_mode', 'IDI') or 'IDI').strip()
        is_die_count_mode = (current_mode.lower() == "die count")
        mode_cfg_key = "DIE_COUNT_MODE" if is_die_count_mode else "IDI_MODE"
        mode_cfg = self.config.get(mode_cfg_key, {}).get("detection", {}) if isinstance(self.config.get(mode_cfg_key), dict) else {}

        self.detect_shape_check = QtWidgets.QCheckBox("Detect 'Shape'")
        self.detect_shape_check.setChecked(DETECT_SHAPE_DEFAULT)
        form.addRow(self.detect_shape_check)

        self.detect_small_check = QtWidgets.QCheckBox("Detect 'Small Ink Dot'")
        self.detect_small_check.setChecked(DETECT_SMALL_DEFAULT)
        form.addRow(self.detect_small_check)
        
        # Small Ink Dot Range Slider (min/max as % of reference box size)
        small_min_default = float(mode_cfg.get("small_min_pct", SMALL_MIN_DEFAULT))
        small_max_default = float(mode_cfg.get("small_max_pct", SMALL_MAX_DEFAULT))
        
        small_layout = QtWidgets.QHBoxLayout()
        small_layout.setContentsMargins(0, 0, 0, 0)
        small_layout.setSpacing(5)
        
        self._small_range_min = small_min_default
        self._small_range_max = small_max_default
        self.small_range_slider = DualRangeSlider()
        self.small_range_slider.set_values(int(small_min_default), int(small_max_default))
        self.small_range_slider.rangeChanged.connect(self._on_small_range_slider_changed)
        
        self.small_min_value_lbl = QtWidgets.QLabel(f"{int(small_min_default)}%")
        self.small_min_value_lbl.setMinimumWidth(35)
        self.small_min_value_lbl.setAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
        self.small_max_value_lbl = QtWidgets.QLabel(f"{int(small_max_default)}%")
        self.small_max_value_lbl.setMinimumWidth(35)
        self.small_max_value_lbl.setAlignment(QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter)
        
        small_layout.addWidget(self.small_min_value_lbl)
        small_layout.addWidget(self.small_range_slider, 1)
        small_layout.addWidget(self.small_max_value_lbl)
        self._small_ink_dot_row_index = form.rowCount()  # Track row index for hiding in IDC mode
        form.addRow("   Size Range (% of ref)", small_layout)

        self.detect_intersect_check = QtWidgets.QCheckBox("Detect 'Intersect'")
        self.detect_intersect_check.setChecked(DETECT_INTERSECT_DEFAULT)
        form.addRow(self.detect_intersect_check)

        # Intersect size acceptance: percent threshold comparing outside intersecting
        # inkdot area vs inside-ref inkdot area. Editable per-mode via UI.
        try:
            intersect_default = float(mode_cfg.get("contamination_size_pct", mode_cfg.get("intersect_size_acceptance_pct", 50.0)))
        except Exception:
            intersect_default = 50.0
        self.intersect_accept_spin = QtWidgets.QDoubleSpinBox()
        self.intersect_accept_spin.setRange(0, 100)
        self.intersect_accept_spin.setSingleStep(1.0)
        self.intersect_accept_spin.setValue(intersect_default)
        self.intersect_accept_spin.setSuffix(" %")
        #self.intersect_accept_spin.setToolTip("If contaminate size â‰¥ value of ink dot inside ref, STOP")
        self._intersect_accept_row_index = form.rowCount()  # Track row index for hiding in IDC mode
        form.addRow("Contamination size (% of reference)", self.intersect_accept_spin)

        # Missing checkbox removed - missing_ink detection disabled

        # Store references to model-related controls for dynamic visibility toggling in DIE COUNT MODE
        self._model_related_controls = [
            (self.conf_spin, "Ink Dot Conf (%)"),
            (self.shape_conf_spin, "Shape Conf (%)"),
            (self.detect_shape_check, "Detect 'Shape'"),
            (self.detect_small_check, "Detect 'Small Ink Dot'"),
            (self.detect_intersect_check, "Detect 'Intersect'"),
        ]

        # ===== GREYSCALE INTENSITY DETECTION (IDI Mode Only) =====
        self.greyscale_mode_label = QtWidgets.QLabel("--- Greyscale Detection (IDI Mode) ---")
        form.addRow(self.greyscale_mode_label)
        
        # Greyscale Intensity Range: keep only dual-handle dragger (no min/max boxes)
        intensity_range_layout = QtWidgets.QHBoxLayout()
        intensity_range_layout.setContentsMargins(0, 0, 0, 0)
        intensity_range_layout.setSpacing(6)
        
        # Dual-handle range slider
        slider_layout = QtWidgets.QHBoxLayout()
        slider_layout.setContentsMargins(0, 0, 0, 0)
        slider_layout.setSpacing(5)
        
        # mode_cfg already defined above, just reuse it
        intensity_min_default = int(mode_cfg.get("greyscale_intensity_min_pct", GREYSCALE_INTENSITY_MIN_DEFAULT))
        intensity_max_default = int(mode_cfg.get("greyscale_intensity_max_pct", GREYSCALE_INTENSITY_MAX_DEFAULT))
        
        self._range_slider_min = intensity_min_default
        self._range_slider_max = intensity_max_default
        self.greyscale_intensity_range_slider = DualRangeSlider()
        self.greyscale_intensity_range_slider.set_values(self._range_slider_min, self._range_slider_max)
        self.greyscale_intensity_range_slider.rangeChanged.connect(self._on_dual_range_slider_changed)
        
        self.greyscale_min_value_lbl = QtWidgets.QLabel(f"{self._range_slider_min}%")
        self.greyscale_min_value_lbl.setMinimumWidth(35)
        self.greyscale_min_value_lbl.setAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
        self.greyscale_max_value_lbl = QtWidgets.QLabel(f"{self._range_slider_max}%")
        self.greyscale_max_value_lbl.setMinimumWidth(35)
        self.greyscale_max_value_lbl.setAlignment(QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter)
        
        slider_layout.addWidget(self.greyscale_min_value_lbl)
        slider_layout.addWidget(self.greyscale_intensity_range_slider, 1)
        slider_layout.addWidget(self.greyscale_max_value_lbl)
        
        # Assemble main layout
        intensity_range_layout.addLayout(slider_layout, 1)
        
        form.addRow("Intensity Range (0%=White, 100%=Black)", intensity_range_layout)
        
        # Greyscale Coverage Threshold (single value) with color-coded handle
        coverage_layout = QtWidgets.QHBoxLayout()
        coverage_layout.setContentsMargins(0, 0, 0, 0)
        coverage_layout.setSpacing(5)
        
        # Read from current mode's config - use max as the threshold value
        coverage_min_default = float(mode_cfg.get("greyscale_coverage_fail_min_pct", GREYSCALE_COVERAGE_FAIL_MIN_DEFAULT))
        coverage_max_default = float(mode_cfg.get("greyscale_coverage_fail_max_pct", GREYSCALE_COVERAGE_FAIL_MAX_DEFAULT))
        # Use max as the single threshold for the new slider
        coverage_threshold_default = coverage_max_default
        self._coverage_threshold = coverage_threshold_default
        self._coverage_range_min = 0.0  # For backward compatibility
        self._coverage_range_max = coverage_threshold_default  # For backward compatibility
        self.greyscale_coverage_threshold_slider = SingleThresholdSlider(threshold=int(coverage_threshold_default))
        self.greyscale_coverage_threshold_slider.setMinimumHeight(40)
        self.greyscale_coverage_threshold_slider.set_value(int(coverage_threshold_default))
        self.greyscale_coverage_threshold_slider.valueChanged.connect(self._on_coverage_threshold_slider_changed)
        
        self.greyscale_coverage_value_lbl = QtWidgets.QLabel(f"{int(coverage_threshold_default)}%")
        self.greyscale_coverage_value_lbl.setMinimumWidth(35)
        self.greyscale_coverage_value_lbl.setAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
        
        coverage_layout.addWidget(self.greyscale_coverage_value_lbl)
        coverage_layout.addWidget(self.greyscale_coverage_threshold_slider, 1)
        form.addRow("Coverage Pass Threshold %", coverage_layout)
        
        # Missing Detection Timing
        timing_layout = QtWidgets.QHBoxLayout()
        self.missing_timing_spin = QtWidgets.QDoubleSpinBox()
        self.missing_timing_spin.setRange(0, 10)
        missing_delay_fallback = MISSING_DETECTION_RESPONSE_DELAY_DIE_COUNT if is_die_count_mode else MISSING_DETECTION_RESPONSE_DELAY_IDI
        missing_delay_default = float(mode_cfg.get("missing_detection_response_delay_sec", missing_delay_fallback))
        self.missing_timing_spin.setValue(missing_delay_default)
        self.missing_timing_spin.setSuffix("s")
        self.missing_timing_spin.setToolTip("Delay before sending missing detection result to Mapper.NET (after INSP_TEST/INSP_SKIP command received)")
        timing_layout.addWidget(self.missing_timing_spin)
        form.addRow("Missing Detection Response Delay", timing_layout)

        # Inference Detection Timing (ink dot / shape)
        inference_timing_layout = QtWidgets.QHBoxLayout()
        self.period_inference_spin = QtWidgets.QDoubleSpinBox()
        self.period_inference_spin.setRange(0, 10)
        self.period_inference_spin.setSingleStep(0.05)
        self.period_inference_spin.setValue(float(INFERENCE_DETECTION_RESPONSE_DELAY))
        self.period_inference_spin.setSuffix("s")
        self.period_inference_spin.setToolTip("Delay before running inference-based inspection (ink dot / shape) after INSP_TEST/INSP_SKIP command received")
        inference_timing_layout.addWidget(self.period_inference_spin)
        self.inference_delay_label = QtWidgets.QLabel("Inference Detection Response Delay")
        form.addRow(self.inference_delay_label, inference_timing_layout)
        
        # Missing Detection Enable Checkbox
        self.detect_missing_check = QtWidgets.QCheckBox("Detect 'Missing' (Greyscale)")
        self.detect_missing_check.setVisible(False)
        # Default checked state is driven by persistent config if available,
        # otherwise fall back to the current mode's greyscale detection setting.
        try:
            detection_controls = self.config.get('detection_controls', {}) if isinstance(self.config.get('detection_controls'), dict) else {}
            enabled_flag = detection_controls.get('detect_missing', None)
            if enabled_flag is None:
                mode_key = 'DIE_COUNT_MODE' if getattr(self, '_current_inspection_mode', '').strip().lower() == 'die count' else 'IDI_MODE'
                enabled_flag = bool((self.config.get(mode_key, {}) or {}).get('detection', {}).get('enable_greyscale_detection', True))
            self.detect_missing_check.setChecked(bool(enabled_flag))
        except Exception:
            self.detect_missing_check.setChecked(True)
        self.detect_missing_check.setToolTip("Enable missing ink detection based on greyscale coverage")
        form.addRow(self.detect_missing_check)

        self.grid_check = QtWidgets.QCheckBox("Show Grid / Refs (G)")
        try:
            detection_controls = self.config.get('detection_controls', {}) if isinstance(self.config.get('detection_controls'), dict) else {}
            self.grid_check.setChecked(bool(detection_controls.get('show_grid_refs', True)))
        except Exception:
            self.grid_check.setChecked(True)
        form.addRow(self.grid_check)

        self.video_grayscale_check = QtWidgets.QCheckBox("Video display in greyscale")
        try:
            detection_controls = self.config.get('detection_controls', {}) if isinstance(self.config.get('detection_controls'), dict) else {}
            self.video_grayscale_check.setChecked(bool(detection_controls.get('video_display_grayscale', False)))
        except Exception:
            self.video_grayscale_check.setChecked(False)
        self.video_grayscale_check.setToolTip("Show the live video in grayscale while keeping detection overlays and logic unchanged.")
        form.addRow(self.video_grayscale_check)

        self.force_pass_check = QtWidgets.QCheckBox("Force Pass All Commands (Testing Mode)")
        self.force_pass_check.setVisible(False)
        try:
            detection_controls = self.config.get('detection_controls', {}) if isinstance(self.config.get('detection_controls'), dict) else {}
            self.force_pass_check.setChecked(bool(detection_controls.get('force_pass_mode', False)))
        except Exception:
            self.force_pass_check.setChecked(False)
        self.force_pass_check.setStyleSheet("color: #FF6B6B; font-weight: bold;")
        self.force_pass_check.setToolTip("When checked, all commands return ECD=0, ETX=0, RESULT=P")
        form.addRow(self.force_pass_check)

        self.badInking_cd = QtWidgets.QDoubleSpinBox(); self.badInking_cd.setRange(0,300); self.badInking_cd.setValue(2)
        self.badInking_cd_lbl = QtWidgets.QLabel("Bad Inking Cooldown (s)")
        form.addRow(self.badInking_cd_lbl, self.badInking_cd)
        # Hidden in UI (requested for IDI mode)
        self.badInking_cd.setVisible(False)
        self.badInking_cd_lbl.setVisible(False)

        # Add Testing Button
        test_button_layout = QtWidgets.QHBoxLayout()
        self.test_button = QtWidgets.QPushButton("Connect")
        self.test_button.setStyleSheet("background-color: #FF6B6B; color: white; font-weight: bold; padding: 8px;")
        self.test_button.setToolTip("Simulate sending the configured fake IP and port, then execute test commands locally")
        self.test_button.clicked.connect(self._on_testing_button_clicked)
        
        self.test_stop_button = QtWidgets.QPushButton("Stop Test")
        self.test_stop_button.setStyleSheet("background-color: #FFA500; color: white; font-weight: bold; padding: 8px;")
        self.test_stop_button.setEnabled(False)
        self.test_stop_button.setToolTip("Stop the running test sequence or dummy command sequence")
        self.test_stop_button.clicked.connect(self._on_test_stop_button_clicked)
        
        self.test_status_label = QtWidgets.QLabel("Ready")
        self.test_status_label.setStyleSheet("color: green; font-weight: bold;")
        
        test_button_layout.addWidget(self.test_button)
        test_button_layout.addWidget(self.test_stop_button)
        test_button_layout.addWidget(self.test_status_label)
        form.addRow(test_button_layout)

        # Add Dummy Command Sequence fields for manual testing
        self.dummy_cmd_fields = []
        dummy_commands_widget = QtWidgets.QWidget()
        dummy_commands_layout = QtWidgets.QGridLayout(dummy_commands_widget)
        dummy_commands_layout.setContentsMargins(0, 0, 0, 0)
        dummy_commands_layout.setHorizontalSpacing(6)
        dummy_commands_layout.setVerticalSpacing(4)

        default_commands = [
            "CMD=MACH_CMD MID=PROBER-01 TID=202605060659476961 CMD_TYPE=INSTRUCTION DEVICE_NAME=DEVICENAME-SWF CMAP_NAME=CMAP_NAME LOT_NAME=LOT1.1A INST_NAME=START_LOT",
            "CMD=MACH_CMD MID=PROBER-01 TID=202605060659476961 CMD_TYPE=INSTRUCTION INST_NAME=INKDOT_DISTANCE",
            "CMD=MACH_CMD MID=PROBER-01 TID=202605060659476961 CMD_TYPE=INSTRUCTION WAFER_ID=1 INST_NAME=START_WAFER",
            "CMD=MACH_CMD MID=PROBER-01 TID=202605060659476961 CMD_TYPE=INSTRUCTION POS=X2Y-4 INST_NAME=INSP_TEST",
            "CMD=MACH_CMD MID=PROBER-01 TID=202605060659476961 CMD_TYPE=INSTRUCTION POS=X2Y-4 INST_NAME=INSP_SKIP",
            "CMD=MACH_CMD MID=PROBER-01 TID=202605060659476961 CMD_TYPE=INSTRUCTION LOT_NAME=LOT1.1A INST_NAME=END_LOT",
            "CMD=MACH_CMD MID=PROBER-01 TID=202605060659476961 CMD_TYPE=INSTRUCTION  DEVICE_NAME=DEVICENAME-SWF CMAP_NAME=CMAP_NAME2 LOT_NAME=LOT1.1A INST_NAME=START_LOT",
            "CMD=MACH_CMD MID=PROBER-01 TID=202605060659476961 CMD_TYPE=INSTRUCTION INST_NAME=INKDOT_DISTANCE",
            "CMD=MACH_CMD MID=PROBER-01 TID=202605060659476961 CMD_TYPE=INSTRUCTION  WAFER_ID=2 INST_NAME=START_WAFER"
        ]

        for idx, cmd in enumerate(default_commands):
            label = QtWidgets.QLabel(f"{idx + 1}.")
            edit = QtWidgets.QLineEdit(cmd)
            edit.setPlaceholderText("Paste raw Mapper.NET command here")
            edit.setMinimumWidth(520)
            self.dummy_cmd_fields.append(edit)
            dummy_commands_layout.addWidget(label, idx, 0, Qt.AlignTop)
            dummy_commands_layout.addWidget(edit, idx, 1)

        form.addRow(dummy_commands_widget)

        # Button: show IDC cmap <row> blocks (generated cmap.xml)
        self.show_idc_cmap_btn = QtWidgets.QPushButton("Show IDC cmap (rows)")
        self.show_idc_cmap_btn.setToolTip("Show <row> entries from the generated IDC cmap.xml")
        self.show_idc_cmap_btn.clicked.connect(self._on_show_idc_cmap_rows)
        form.addRow(self.show_idc_cmap_btn)

        self.idc_die_count_lbl = QtWidgets.QLabel("WXH: -")
        self.idc_die_count_lbl.setStyleSheet("font-weight:bold;")
        self.idc_die_count_lbl.setVisible(False)
        form.addRow("Die Count WXH:", self.idc_die_count_lbl)

        group.setLayout(form)
        ctrl_layout.addWidget(group)

        # Add GPU/Device Info Section
        gpu_group = QtWidgets.QGroupBox("GPU / Device & Model Info")
        gpu_layout = QtWidgets.QFormLayout()
        
        self.device_status_lbl = QtWidgets.QLabel("Status: Not Loaded")
        self.device_type_lbl = QtWidgets.QLabel("Device: -")
        self.gpu_model_lbl = QtWidgets.QLabel("GPU Model: -")
        self.driver_version_lbl = QtWidgets.QLabel("Driver Version: -")
        self.cuda_version_lbl = QtWidgets.QLabel("CUDA Version: -")
        self.pytorch_version_lbl = QtWidgets.QLabel("PyTorch Version: -")
        self.sm_capability_lbl = QtWidgets.QLabel("GPU SM Capability: -")
        self.pytorch_sm_support_lbl = QtWidgets.QLabel("PyTorch SM Support: -")
        self.sm_compatibility_lbl = QtWidgets.QLabel("SM Compatibility: -")
        self.compatible_lbl = QtWidgets.QLabel("Compatible: -")
        
        # Model Compatibility Labels
        self.model_format_lbl = QtWidgets.QLabel("Model Format: -")
        self.model_size_lbl = QtWidgets.QLabel("Model Size: -")
        self.model_compatible_lbl = QtWidgets.QLabel("Model Compatible: -")
        self.model_compat_details_lbl = QtWidgets.QLabel("")
        self.model_compat_details_lbl.setWordWrap(True)
        self.model_compat_details_lbl.setStyleSheet("color: #666; font-size: 9pt; margin-top: 4px;")
        
        # GPU Usage Live Monitoring Labels
        self.gpu_usage_lbl = QtWidgets.QLabel("GPU Usage: -")
        self.gpu_memory_lbl = QtWidgets.QLabel("GPU Memory: -")
        self.gpu_temp_lbl = QtWidgets.QLabel("GPU Temp: -")
        
        # Style labels
        self.compatible_lbl.setStyleSheet("color: #555;")
        self.model_compatible_lbl.setStyleSheet("color: #555;")
        self.gpu_usage_lbl.setStyleSheet("color: #0066cc; font-weight: bold;")
        self.gpu_memory_lbl.setStyleSheet("color: #0066cc; font-weight: bold;")
        self.gpu_temp_lbl.setStyleSheet("color: #0066cc; font-weight: bold;")
        
        gpu_layout.addRow("Status:", self.device_status_lbl)
        gpu_layout.addRow("Device:", self.device_type_lbl)
        gpu_layout.addRow("GPU Model:", self.gpu_model_lbl)
        gpu_layout.addRow("Driver Version:", self.driver_version_lbl)
        gpu_layout.addRow("CUDA Version:", self.cuda_version_lbl)
        gpu_layout.addRow("PyTorch Version:", self.pytorch_version_lbl)
        gpu_layout.addRow("GPU SM Capability:", self.sm_capability_lbl)
        gpu_layout.addRow("PyTorch SM Support:", self.pytorch_sm_support_lbl)
        gpu_layout.addRow("SM Compatibility:", self.sm_compatibility_lbl)
        gpu_layout.addRow("Compatible:", self.compatible_lbl)
        gpu_layout.addRow("â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€", QtWidgets.QLabel(""))  # Separator - GPU
        gpu_layout.addRow("Model Format:", self.model_format_lbl)
        gpu_layout.addRow("Model Size:", self.model_size_lbl)
        gpu_layout.addRow("Model Compat:", self.model_compatible_lbl)
        gpu_layout.addRow("", self.model_compat_details_lbl)
        gpu_layout.addRow("â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€", QtWidgets.QLabel(""))  # Separator - Monitor
        gpu_layout.addRow("Usage:", self.gpu_usage_lbl)
        gpu_layout.addRow("Memory:", self.gpu_memory_lbl)
        gpu_layout.addRow("Temp:", self.gpu_temp_lbl)
        
        gpu_group.setLayout(gpu_layout)
        self.gpu_group = gpu_group
        ctrl_layout.addWidget(gpu_group)

        self.snap_btn = QtWidgets.QPushButton("Snap Now")
        self.folder_combo = QtWidgets.QComboBox(); self.folder_combo.addItems(["ink dot", "shape", "intersect", "key pattern"])
        self.open_folder_btn = QtWidgets.QPushButton("Open Session Folder")
        ctrl_layout.addWidget(self.snap_btn)
        ctrl_layout.addWidget(self.folder_combo)
        ctrl_layout.addWidget(self.open_folder_btn)
        ctrl_layout.addStretch(1)

        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.controls_widget)
        scroll.setMinimumWidth(300)
        self.splitter.addWidget(scroll)

        self.splitter.setStretchFactor(0,4)
        self.splitter.setStretchFactor(1,1)
        self._main_layout.addWidget(self.splitter, stretch=1)

        self.images_btn = QtWidgets.QPushButton("Images", self)
        self.images_btn.setCheckable(True)
        self.images_btn.setChecked(False)
        self._main_layout.addWidget(self.images_btn)

        self.thumbs = ThumbnailStrip(thumb_size=(160, 120), max_items=24)
        self._main_layout.addWidget(self.thumbs)
        self.thumbs.setVisible(False)
        self.images_btn.toggled.connect(self.on_images_toggled)

        self.snap_btn.clicked.connect(self._on_snap_now)
        self.open_folder_btn.clicked.connect(self._on_open_folder)
        self.continue_btn.clicked.connect(self._on_continue)
        self._continue_btn_text = self.continue_btn.text()

        self.grid_check.toggled.connect(self._on_grid_toggled)

        # Log detection control updates for traceability
        self.conf_spin.valueChanged.connect(lambda _: self._on_detection_control_changed("Ink Dot Confidence"))
        self.shape_conf_spin.valueChanged.connect(lambda _: self._on_detection_control_changed("Shape Confidence"))
        self.area_spin.valueChanged.connect(lambda _: self._on_detection_control_changed("Area Threshold"))
        self.blur_spin.valueChanged.connect(lambda _: self._on_detection_control_changed("Blur Variance"))
        self.detect_shape_check.toggled.connect(lambda checked: self._on_detection_control_changed("Detect 'Shape'"))
        self.detect_small_check.toggled.connect(lambda checked: self._on_detection_control_changed("Detect 'Small Ink Dot'"))
        self.detect_intersect_check.toggled.connect(lambda checked: self._on_detection_control_changed("Detect 'Intersect'"))
        self.greyscale_intensity_range_slider.rangeChanged.connect(lambda min_val, max_val: self._on_detection_control_changed("Greyscale Intensity Range"))
        self.greyscale_coverage_threshold_slider.valueChanged.connect(lambda value: self._on_detection_control_changed("Greyscale Coverage Threshold"))
        self.missing_timing_spin.valueChanged.connect(lambda _: self._on_detection_control_changed("Missing Detection Delay"))
        self.period_inference_spin.valueChanged.connect(lambda _: self._on_detection_control_changed("Inference Detection Delay"))
        self.detect_missing_check.toggled.connect(lambda checked: self._on_detection_control_changed("Detect 'Missing'"))
        self.grid_check.toggled.connect(lambda checked: self._on_detection_control_changed("Show Grid / Refs"))
        self.video_grayscale_check.toggled.connect(lambda checked: self._on_detection_control_changed("Video display grayscale"))
        self.force_pass_check.toggled.connect(lambda checked: self._on_detection_control_changed("Force Pass Mode"))
        # Wire intersect acceptance UI control (persisted per-mode)
        try:
            self.intersect_accept_spin.valueChanged.connect(lambda _: self._on_detection_control_changed("Intersect Size Acceptance"))
            self.intersect_accept_spin.valueChanged.connect(self._on_intersect_accept_changed)
        except Exception:
            pass

        # Persist delay controls immediately when changed
        self.missing_timing_spin.valueChanged.connect(self._on_missing_timing_changed)
        self.period_inference_spin.valueChanged.connect(self._on_period_inference_changed)


        self.expand_btn.toggled.connect(self._on_toggle_expand)
        self._on_toggle_expand(False)

        # Info labels removed - no longer needed

    # _on_small_range_changed removed - small ink controls removed

    # _on_missing_check_changed removed - missing_ink detection disabled


    # _on_period_missing_changed removed - missing_ink detection disabled

    def _on_dual_range_slider_changed(self, min_val, max_val):
        """Update cached min/max range values when slider changes."""
        try:
            self._range_slider_min = min_val
            self._range_slider_max = max_val
            if hasattr(self, 'greyscale_min_value_lbl'):
                self.greyscale_min_value_lbl.setText(f"{min_val}%")
            if hasattr(self, 'greyscale_max_value_lbl'):
                self.greyscale_max_value_lbl.setText(f"{max_val}%")
        except Exception as e:
            logging.debug(f"Error updating from dual range slider: {e}")

    def _on_coverage_range_slider_changed(self, min_val, max_val):
        """Update cached coverage fail range values when slider changes."""
        try:
            self._coverage_range_min = min_val
            self._coverage_range_max = max_val
            if hasattr(self, 'greyscale_coverage_min_value_lbl'):
                self.greyscale_coverage_min_value_lbl.setText(f"{min_val}%")
            if hasattr(self, 'greyscale_coverage_max_value_lbl'):
                self.greyscale_coverage_max_value_lbl.setText(f"{max_val}%")
        except Exception as e:
            logging.debug(f"Error updating from coverage range slider: {e}")

    def _on_coverage_threshold_slider_changed(self, value):
        """Update cached coverage threshold value when slider changes."""
        try:
            self._coverage_threshold = value
            # For backward compatibility, set min to 0 and max to the threshold
            self._coverage_range_min = 0.0
            self._coverage_range_max = float(value)
            if hasattr(self, 'greyscale_coverage_value_lbl'):
                self.greyscale_coverage_value_lbl.setText(f"{value}%")
        except Exception as e:
            logging.debug(f"Error updating from coverage threshold slider: {e}")

    def _on_small_range_slider_changed(self, min_val, max_val):
        """Update cached small ink dot range values when slider changes and persist to config."""
        try:
            self._small_range_min = min_val
            self._small_range_max = max_val
            if hasattr(self, 'small_min_value_lbl'):
                self.small_min_value_lbl.setText(f"{min_val}%")
            if hasattr(self, 'small_max_value_lbl'):
                self.small_max_value_lbl.setText(f"{max_val}%")
            
            # Persist to config
            global config
            current_mode = (config.get('current_inspection_mode') or 'IDI').strip().lower()
            mode_key = 'DIE_COUNT_MODE' if current_mode == 'die count' else 'IDI_MODE'
            
            if mode_key not in config or not isinstance(config.get(mode_key), dict):
                config[mode_key] = {}
            if 'detection' not in config[mode_key] or not isinstance(config[mode_key].get('detection'), dict):
                config[mode_key]['detection'] = {}
            
            config[mode_key]['detection']['small_min_pct'] = float(min_val)
            config[mode_key]['detection']['small_max_pct'] = float(max_val)
            
            try:
                self._save_config()
                logging.info(f"âœ… Updated small ink dot range -> {min_val:.1f}%-{max_val:.1f}% (saved to config.json)")
            except Exception as e:
                logging.warning(f"Failed to save small ink dot range to config: {e}")
        except Exception as e:
            logging.debug(f"Error updating from small range slider: {e}")

    def _on_period_inference_changed(self, *_):
        """Update period of inference inspection when user changes the UI control."""
        try:
            inference_val = float(self.period_inference_spin.value())
            global config
            current_mode = (config.get('current_inspection_mode') or 'IDI').strip().lower()
            mode_key = 'DIE_COUNT_MODE' if current_mode == 'die count' else 'IDI_MODE'

            if mode_key not in config or not isinstance(config.get(mode_key), dict):
                config[mode_key] = {}
            if 'detection' not in config[mode_key] or not isinstance(config[mode_key].get('detection'), dict):
                config[mode_key]['detection'] = {}

            # Canonical key for inference response delay.
            config[mode_key]['detection']['inference_detection_response_delay_sec'] = inference_val

            # Remove legacy keys if present.
            if isinstance(config.get('detection'), dict):
                config['detection'].pop('inspection_inference_wait_sec', None)
            if isinstance(config.get('detection_by_mode'), dict):
                for _k, _v in config['detection_by_mode'].items():
                    if isinstance(_v, dict):
                        _v.pop('inspection_inference_wait_sec', None)
            # Persist immediately
            try:
                with open(CONFIG_FILE, 'w', encoding='utf-8') as f:
                    json.dump(config, f, indent=4)
                logging.info(f"ðŸ”„ Updated inference detection response delay -> {inference_val:.2f}s (saved to config.json)")
            except Exception as e:
                logging.warning(f"Failed to persist config: {e}")
        except Exception as e:
            logging.warning(f"Failed to update period of inference inspection: {e}")

    def _on_missing_timing_changed(self, *_):
        """Update period of missing inspection delay when user changes the UI control."""
        try:
            missing_val = float(self.missing_timing_spin.value())
            global config
            current_mode = (config.get('current_inspection_mode') or 'IDI').strip().lower()

            mode_key = 'DIE_COUNT_MODE' if current_mode == 'die count' else 'IDI_MODE'
            if mode_key not in config or not isinstance(config.get(mode_key), dict):
                config[mode_key] = {}
            if 'detection' not in config[mode_key] or not isinstance(config[mode_key].get('detection'), dict):
                config[mode_key]['detection'] = {}

            # Canonical key for missing-detection response delay.
            config[mode_key]['detection']['missing_detection_response_delay_sec'] = missing_val

            # Remove legacy duplicate key if present.
            if isinstance(config.get('detection'), dict):
                config['detection'].pop('period_of_missing_inspection', None)

            try:
                with open(CONFIG_FILE, 'w', encoding='utf-8') as f:
                    json.dump(config, f, indent=4)
                logging.info(f"ðŸ”„ Updated missing detection response delay -> {missing_val:.2f}s (saved to config.json)")
            except Exception as e:
                logging.warning(f"Failed to persist config: {e}")
        except Exception as e:
            logging.warning(f"Failed to update missing detection response delay: {e}")

    def _on_intersect_accept_changed(self, *_):
        """Persist the intersect size acceptance percentage to the mode-specific config."""
        try:
            val = float(self.intersect_accept_spin.value()) if hasattr(self, 'intersect_accept_spin') else None
            if val is None:
                return
            global config
            current_mode = (config.get('current_inspection_mode') or 'IDI').strip().lower()
            mode_key = 'DIE_COUNT_MODE' if current_mode == 'die count' else 'IDI_MODE'
            if mode_key not in config or not isinstance(config.get(mode_key), dict):
                config[mode_key] = {}
            if 'detection' not in config[mode_key] or not isinstance(config[mode_key].get('detection'), dict):
                config[mode_key]['detection'] = {}

            # Keep both keys in sync for backward compatibility with older configs/logs.
            config[mode_key]['detection']['intersect_size_acceptance_pct'] = val
            config[mode_key]['detection']['contamination_size_pct'] = val

            # Remove legacy top-level keys if present.
            if isinstance(config.get('detection'), dict):
                config['detection'].pop('intersect_size_acceptance_pct', None)
                config['detection'].pop('contamination_size_pct', None)

            try:
                with open(CONFIG_FILE, 'w', encoding='utf-8') as f:
                    json.dump(config, f, indent=4)
                logging.info(f"ðŸ”„ Updated intersect size acceptance -> {val:.1f}% (saved to config.json)")
            except Exception as e:
                logging.warning(f"Failed to persist config: {e}")
        except Exception as e:
            logging.warning(f"Failed to update intersect size acceptance: {e}")

    def _get_detection_control_state(self) -> dict:
        """Return the current detection control values for logging and traceability."""
        try:
            current_mode = str(getattr(self, '_current_inspection_mode', 'IDI') or 'IDI').strip().lower()
            is_idi = (current_mode == 'idi')
            
            state = {
                'inspection_mode': getattr(self, '_current_inspection_mode', 'IDI'),
                'blur_variance_threshold': float(self.blur_spin.value()) if hasattr(self, 'blur_spin') else None,
                'detect_missing': bool(self.detect_missing_check.isChecked()) if hasattr(self, 'detect_missing_check') else None,
                'show_grid_refs': bool(self.grid_check.isChecked()) if hasattr(self, 'grid_check') else None,
                'video_display_grayscale': bool(self.video_grayscale_check.isChecked()) if hasattr(self, 'video_grayscale_check') else None,
                'force_pass_mode': bool(self.force_pass_check.isChecked()) if hasattr(self, 'force_pass_check') else None,
                'greyscale_intensity_min_pct': int(getattr(self, '_range_slider_min', 0)),
                'greyscale_intensity_max_pct': int(getattr(self, '_range_slider_max', 100)),
                'greyscale_coverage_fail_min_pct': float(getattr(self, '_coverage_range_min', 0.0)),
                'greyscale_coverage_fail_max_pct': float(getattr(self, '_coverage_range_max', 100.0)),
                'missing_detection_delay_sec': float(self.missing_timing_spin.value()) if hasattr(self, 'missing_timing_spin') else None,
            }
            
            # IDI mode: include model-specific thresholds
            if is_idi:
                state.update({
                    'inkdot_confidence_pct': float(self.conf_spin.value()) if hasattr(self, 'conf_spin') else None,
                    'shape_confidence_pct': float(self.shape_conf_spin.value()) if hasattr(self, 'shape_conf_spin') else None,
                    'area_threshold_pct': float(self.area_spin.value()) if hasattr(self, 'area_spin') else None,
                    'detect_shape': bool(self.detect_shape_check.isChecked()) if hasattr(self, 'detect_shape_check') else None,
                    'detect_small_ink_dot': bool(self.detect_small_check.isChecked()) if hasattr(self, 'detect_small_check') else None,
                    'small_ink_dot_min_pct': float(getattr(self, '_small_range_min', SMALL_MIN_DEFAULT)),
                    'small_ink_dot_max_pct': float(getattr(self, '_small_range_max', SMALL_MAX_DEFAULT)),
                    'detect_intersect': bool(self.detect_intersect_check.isChecked()) if hasattr(self, 'detect_intersect_check') else None,
                    'intersect_size_acceptance_pct': float(self.intersect_accept_spin.value()) if hasattr(self, 'intersect_accept_spin') else None,
                    'contamination_size_pct': float(self.intersect_accept_spin.value()) if hasattr(self, 'intersect_accept_spin') else None,
                    'inference_detection_delay_sec': float(self.period_inference_spin.value()) if hasattr(self, 'period_inference_spin') else None,
                })
            
            return state
        except Exception as e:
            logging.warning(f"Failed to build detection control state: {e}")
            return {}

    def _log_detection_control_state(self, context: str = ""):
        """Log the current detection controls state with an optional context."""
        try:
            state = self._get_detection_control_state()
            if context:
                logging.info(f"ðŸ“‹ Detection Controls State [{context}]: {json.dumps(state, separators=(', ', ': '), sort_keys=True)}")
            else:
                logging.info(f"ðŸ“‹ Detection Controls State: {json.dumps(state, separators=(', ', ': '), sort_keys=True)}")
        except Exception as e:
            logging.warning(f"Failed to log detection control state [{context}]: {e}")

    def _save_config(self):
        """Persist the current config dictionary to disk."""
        try:
            with open(CONFIG_FILE, 'w', encoding='utf-8') as f:
                json.dump(config, f, indent=4)
            logging.info("ðŸ”„ Saved updated config.json")
        except Exception as e:
            logging.warning(f"Failed to save config.json: {e}")

    def _on_detection_control_changed(self, control_name: str):
        """Log any change to detection control widgets for runtime traceability."""
        try:
            if not hasattr(self, 'config'):
                return
            logging.info(f"âœ³ï¸ Detection control changed: {control_name}")

            threshold_controls = {
                "Ink Dot Confidence",
                "Shape Confidence",
                "Area Threshold",
                "Blur Variance",
                "Greyscale Intensity Range",
                "Greyscale Coverage Range",
                "Missing Detection Delay",
                "Inference Detection Delay",
                "Intersect Size Acceptance"
            }
            if control_name in threshold_controls:
                value = None
                try:
                    if control_name == "Ink Dot Confidence":
                        value = float(self.conf_spin.value())
                    elif control_name == "Shape Confidence":
                        value = float(self.shape_conf_spin.value())
                    elif control_name == "Area Threshold":
                        value = float(self.area_spin.value())
                    elif control_name == "Blur Variance":
                        value = float(self.blur_spin.value())
                    elif control_name == "Greyscale Intensity Range":
                        value = (int(self._range_slider_min), int(self._range_slider_max)) if hasattr(self, '_range_slider_min') else None
                    elif control_name == "Greyscale Coverage Range":
                        value = (int(self._coverage_range_min), int(self._coverage_range_max)) if hasattr(self, '_coverage_range_min') else None
                    elif control_name == "Missing Detection Delay":
                        value = float(self.missing_timing_spin.value()) if hasattr(self, 'missing_timing_spin') else None
                    elif control_name == "Inference Detection Delay":
                        value = float(self.period_inference_spin.value()) if hasattr(self, 'period_inference_spin') else None
                    elif control_name == "Intersect Size Acceptance":
                        value = float(self.intersect_accept_spin.value()) if hasattr(self, 'intersect_accept_spin') else None
                except Exception:
                    value = None
                if value is not None:
                    logging.info(f"[THRESHOLD_UPDATE] {control_name} -> {value}")
                else:
                    logging.info(f"[THRESHOLD_UPDATE] {control_name} updated")

            # Persist the changed control to config so the user-selected value
            # is restored on next app launch.
            detection_controls = config.get('detection_controls', {})
            if not isinstance(detection_controls, dict):
                detection_controls = {}
                config['detection_controls'] = detection_controls

            current_mode = getattr(self, '_current_inspection_mode', 'IDI')
            mode_key = 'DIE_COUNT_MODE' if current_mode == 'Die Count' else 'IDI_MODE'
            mode_cfg = config.get(mode_key, {})
            if not isinstance(mode_cfg, dict):
                mode_cfg = {}
                config[mode_key] = mode_cfg
            mode_det = mode_cfg.get('detection', {})
            if not isinstance(mode_det, dict):
                mode_det = {}
                mode_cfg['detection'] = mode_det

            if control_name == "Ink Dot Confidence":
                detection_controls['ink_conf_pct'] = float(self.conf_spin.value())
            elif control_name == "Shape Confidence":
                detection_controls['shape_conf_pct'] = float(self.shape_conf_spin.value())
            elif control_name == "Area Threshold":
                detection_controls['area_pct'] = float(self.area_spin.value())
            elif control_name == "Blur Variance":
                detection_controls['blur_variance'] = float(self.blur_spin.value())
            elif control_name == "Detect 'Shape'":
                detection_controls['detect_shape'] = bool(self.detect_shape_check.isChecked())
            elif control_name == "Detect 'Small Ink Dot'":
                detection_controls['detect_small'] = bool(self.detect_small_check.isChecked())
            elif control_name == "Detect 'Intersect'":
                detection_controls['detect_intersect'] = bool(self.detect_intersect_check.isChecked())
            elif control_name == "Show Grid / Refs":
                detection_controls['show_grid_refs'] = bool(self.grid_check.isChecked())
            elif control_name == "Video display grayscale":
                detection_controls['video_display_grayscale'] = bool(self.video_grayscale_check.isChecked())
                if hasattr(self, '_last_display_frame') and self._last_display_frame is not None:
                    self._show_frame(self._last_display_frame)
            elif control_name == "Force Pass Mode":
                detection_controls['force_pass_mode'] = bool(self.force_pass_check.isChecked())
            elif control_name == "Detect 'Missing'":
                # Persist missing detection enable per current mode.
                detection_controls['detect_missing'] = bool(self.detect_missing_check.isChecked())
                mode_det['enable_greyscale_detection'] = bool(self.detect_missing_check.isChecked())
            elif control_name == "Greyscale Intensity Range":
                mode_det['greyscale_intensity_min_pct'] = int(self._range_slider_min)
                mode_det['greyscale_intensity_max_pct'] = int(self._range_slider_max)
            elif control_name == "Greyscale Coverage Range":
                mode_det['greyscale_coverage_fail_min_pct'] = float(self._coverage_range_min)
                mode_det['greyscale_coverage_fail_max_pct'] = float(self._coverage_range_max)
            elif control_name == "Missing Detection Delay":
                mode_det['missing_detection_response_delay_sec'] = float(self.missing_timing_spin.value())
            elif control_name == "Inference Detection Delay":
                mode_det['inference_detection_response_delay_sec'] = float(self.period_inference_spin.value())

            self._save_config()
            self._log_detection_control_state(control_name)
        except Exception as e:
            logging.warning(f"Failed to record detection control change for {control_name}: {e}")

    # _on_gray_coverage_changed removed - related to disabled missing_ink detection

    # _on_gray_intensity_changed removed - related to disabled missing_ink detection

    def _toggle_warning_blink(self):
        if not self.warning_widget.isVisible():
            return

        self._blink_visible = not self._blink_visible

        if self._blink_visible:
            self.warning_lbl.setStyleSheet("""
                background-color: rgba(200,0,0,230);
                color: white;
                font-size:14px;
                font-weight:bold;
                padding:6px;
                border-radius:5px;
            """)
        else:
            self.warning_lbl.setStyleSheet("""
                background-color: rgba(200,0,0,60);
                color: white;
                font-size:14px;
                font-weight:bold;
                padding:6px;
                border-radius:5px;
            """)

    def _show_continue_warning(self):
        self.warning_lbl.setText(
            "PLEASE PRESS BUTTON CONTINUE TO CONTINUE THE DETECTION"
        )

        self.warning_widget.show()
        self.top_continue_btn.setVisible(True)

        if not self._blink_timer.isActive():
            self._blink_visible = True
            self._blink_timer.start()
            
    def _hide_continue_warning(self):
        if self._blink_timer.isActive():
            self._blink_timer.stop()

        self.warning_widget.hide()
        self.top_continue_btn.setVisible(False)

    def _on_ref_box_red_timeout(self):
        """Timer callback: turn ref boxes back to normal color after 3 seconds."""
        self._ref_box_turn_red = False
        logging.info(f"âšª Reference boxes returned to normal color")

       
        self.warning_lbl.setStyleSheet("""
            background-color: rgba(200,0,0,200);
            color: white;
            font-size:14px;
            font-weight:bold;
            padding:6px;
            border-radius:5px;
        """)


            
    def _update_warning_visibility(self):
        if getattr(self, "detect_paused", False):
            if not self.warning_widget.isVisible():
                self.warning_widget.show()
        else:
            self._hide_continue_warning()

    def _on_toggle_expand(self, checked: bool):
        if checked:
            pwd, ok = QtWidgets.QInputDialog.getText(
                self,
                "Authorization Required",
                "Enter password to expand controls:",
                QtWidgets.QLineEdit.Password
            )

        
            expected_pwd = str(self.config.get("ui", {}).get("expand_password", "111222333"))
            if not ok or pwd != expected_pwd:
                QtWidgets.QMessageBox.warning(
                    self,
                    "Access Denied",
                    "Incorrect password."
                )
                self.expand_btn.blockSignals(True)
                self.expand_btn.setChecked(False)
                self.expand_btn.blockSignals(False)
                return

       
        if self.splitter.count() > 1:
            self.splitter.widget(1).setVisible(checked)

        self.expand_btn.setText(
            "Collapse Controls" if checked else "Expand Controls"
        )

    def on_images_toggled(self, checked: bool):
        self.thumbs.setVisible(checked)
        self.images_btn.setText("Back" if checked else "Images")

    @QtCore.pyqtSlot()
    def clear_thumbnails_for_end_lot(self):
        """Clear and hide thumbnail strip for END_LOT flow (UI-thread safe)."""
        try:
            if hasattr(self, 'thumbs') and self.thumbs is not None:
                self.thumbs.clear()
                self.thumbs.setVisible(False)
                self.thumbs.update()
            if hasattr(self, 'images_btn') and self.images_btn is not None:
                self.images_btn.blockSignals(True)
                self.images_btn.setChecked(False)
                self.images_btn.setText("Images")
                self.images_btn.blockSignals(False)
            if hasattr(self, 'snapshot_thumbnails'):
                self.snapshot_thumbnails = []
            logging.info("Thumbnail strip cleared and hidden")
        except Exception as e:
            logging.exception(f"END_LOT thumbnail clear failed: {e}")

    @QtCore.pyqtSlot()
    def _run_end_lot_cleanup_for_handler(self):
        """Run END_LOT session cleanup on the GUI thread.

        The TCP socket thread should not directly tear down PyQt widgets or
        clear references while the main window is still active, as that can
        crash the process during END_LOT. This slot marshals the actual cleanup
        onto the UI thread and stores the outcome for the async caller.
        """
        try:
            handler = getattr(self, '_end_lot_command_handler', None)
            result = bool(handler._clear_session()) if handler is not None else False
            self._end_lot_clear_result = result
            return result
        except Exception:
            logging.exception("Exception while running END_LOT cleanup on UI thread")
            self._end_lot_clear_result = False
            return False

    @QtCore.pyqtSlot(str, int)
    def show_end_lot_loading(self, message: str = "Generating lot summary...", progress: int = 0):
        """Show/update a small loading dialog for END_LOT post-processing."""
        try:
            dlg = getattr(self, '_end_lot_loading_dialog', None)
            if dlg is None:
                parent = self if threading.current_thread() is threading.main_thread() else None
                dlg = LoadingDialog(parent, message or "Generating lot summary...")
                dlg.setModal(False)
                self._end_lot_loading_dialog = dlg
            else:
                dlg.set_message(message or "Generating lot summary...")

            dlg.set_progress(progress if progress is not None else None, message or "Generating lot summary...")
            if not dlg.isVisible():
                dlg.show()
            dlg.raise_()
            dlg.activateWindow()
            QtWidgets.QApplication.processEvents()
        except Exception:
            logging.debug("Failed to show END_LOT loading dialog", exc_info=True)

    @QtCore.pyqtSlot(str, int)
    def update_end_lot_loading(self, message: str, progress: int = 0):
        """Update END_LOT loading dialog message and progress."""
        try:
            dlg = getattr(self, '_end_lot_loading_dialog', None)
            if dlg is None:
                self.show_end_lot_loading(message, progress)
                dlg = getattr(self, '_end_lot_loading_dialog', None)

            if dlg is not None:
                final_message = message if message is not None else "Generating lot summary..."
                if progress >= 100 and not final_message.strip():
                    final_message = "Counting complete. You may continue."
                dlg.set_progress(progress if progress is not None else None, final_message)

            QtWidgets.QApplication.processEvents()
        except Exception:
            logging.debug("Failed to update END_LOT loading dialog", exc_info=True)

    @QtCore.pyqtSlot(str)
    def show_end_lot_payload_preview(self, message: str):
        """Let the operator submit now or defer the PROMIS API send."""
        box = QtWidgets.QMessageBox(
            self,
        )
        box.setIcon(QtWidgets.QMessageBox.Information)
        box.setWindowTitle('PROMIS Data Review')
        box.setText(str(message or ''))
        send_button = box.addButton('OK', QtWidgets.QMessageBox.AcceptRole)
        box.addButton("Don't Send Yet", QtWidgets.QMessageBox.RejectRole)
        box.setDefaultButton(send_button)
        box.setWindowFlags(box.windowFlags() | QtCore.Qt.WindowStaysOnTopHint)
        box.setWindowModality(QtCore.Qt.ApplicationModal)
        box.show()
        box.raise_()
        box.activateWindow()
        QtWidgets.QApplication.processEvents()
        logging.info('[END_LOT] Operator PROMIS confirmation popup displayed')
        box.exec_()
        send_now = box.clickedButton() is send_button
        self._end_lot_payload_send_now = send_now
        logging.info('[END_LOT] Operator PROMIS confirmation choice: %s', 'SEND NOW' if send_now else 'DON\'T SEND YET')
        return send_now

    @QtCore.pyqtSlot(str, str)
    def show_end_lot_result(self, status: str, message: str):
        """Show a success, deferred, or failure result that remains until acknowledged."""
        try:
            dlg = getattr(self, '_end_lot_loading_dialog', None)
            if dlg is not None:
                dlg.hide()
                dlg.deleteLater()
                self._end_lot_loading_dialog = None

            if str(status).strip().upper() == 'DEFERRED':
                result_text = 'FAIL\n\nData saved but not sent to PROMIS.'
                last_status = getattr(self, '_last_lot_json_status', None) or {}
                json_path = str(last_status.get('path') or '') if isinstance(last_status, dict) else ''
                if json_path and os.path.isfile(json_path):
                    box = QtWidgets.QMessageBox(
                        QtWidgets.QMessageBox.Warning,
                        'PROMIS Update',
                        result_text,
                        QtWidgets.QMessageBox.NoButton,
                        self,
                    )
                    retry_button = box.addButton('Retry', QtWidgets.QMessageBox.ActionRole)
                    box.addButton('OK', QtWidgets.QMessageBox.AcceptRole)
                    box.exec_()
                    if box.clickedButton() is retry_button:
                        self.retry_end_lot_update()
                else:
                    QtWidgets.QMessageBox.warning(
                        self,
                        'PROMIS Update',
                        result_text,
                        QtWidgets.QMessageBox.Ok,
                    )
                return
            elif str(status).strip().upper() == 'SUCCESS':
                result_text = 'SUCCESS\n\nPlease Track Out This Lot'
                QtWidgets.QMessageBox.information(
                    self,
                    'PROMIS Update',
                    result_text,
                    QtWidgets.QMessageBox.Ok,
                )
            else:
                failure_message = str(message or '').strip()
                failure_message_lower = failure_message.casefold()
                validation_error = any(term in failure_message_lower for term in (
                    'low yield',
                    'not run idc yet',
                    'rerun wafer',
                    'rerun',
                    'does not match the latest recount',
                    'no eligible pass dies',
                    'one or more wafer reports',
                    'could not write final lot json',
                    'no active wafer folder',
                    'invalid end_lot',
                ))
                if not validation_error:
                    failure_message = 'IDC Fail Update All Good Die Count to Promis'

                result_text = f'FAIL\n\n{failure_message}'
                last_status = getattr(self, '_last_lot_json_status', None) or {}
                api_status = str(last_status.get('api_status') or '').casefold() if isinstance(last_status, dict) else ''
                connection_status = any(term in api_status for term in (
                    'connection', 'timed out', 'timeout', 'network', 'dns', 'refused',
                    'unreachable', 'remote disconnected', 'http 408', 'http 429',
                    'http 500', 'http 502', 'http 503', 'http 504',
                ))
                status_message = str(last_status.get('message') or '').casefold() if isinstance(last_status, dict) else ''
                generic_api_failure = (
                    'lot summary could not be updated to promis'
                    in status_message
                    or 'could not be updated to promis'
                    in status_message
                    or 'failed to send lot summary' in status_message
                    or 'check the connection or application log' in status_message
                )
                retryable_status = isinstance(last_status, dict) and (
                    bool(last_status.get('retryable'))
                    or bool(last_status.get('send_attempted'))
                    or connection_status
                    or generic_api_failure
                )
                can_retry = (
                    not validation_error
                    and retryable_status
                    and bool(last_status.get('path'))
                    and os.path.isfile(str(last_status.get('path')))
                )
                if can_retry:
                    box = QtWidgets.QMessageBox(
                        QtWidgets.QMessageBox.Warning,
                        'PROMIS Update',
                        result_text,
                        QtWidgets.QMessageBox.NoButton,
                        self,
                    )
                    retry_button = box.addButton('Retry', QtWidgets.QMessageBox.ActionRole)
                    box.addButton('OK', QtWidgets.QMessageBox.AcceptRole)
                    box.exec_()
                    if box.clickedButton() is retry_button:
                        self.retry_end_lot_update()
                else:
                    QtWidgets.QMessageBox.warning(
                        self,
                        'PROMIS Update',
                        result_text,
                        QtWidgets.QMessageBox.Ok,
                    )
        except Exception:
            logging.exception('Failed to show END_LOT result popup')

    def retry_end_lot_update(self):
        """Retry the saved lot JSON after a transient API connection failure."""
        last_status = getattr(self, '_last_lot_json_status', None) or {}
        if not isinstance(last_status, dict):
            return

        json_path = str(last_status.get('path') or '')
        status_message = str(last_status.get('message') or '').casefold()
        api_status = str(last_status.get('api_status') or '').casefold()
        validation_error = any(term in status_message for term in (
            'low yield', 'not run idc yet', 'rerun',
            'does not match the latest recount', 'no eligible pass dies',
        ))
        generic_api_failure = (
            'lot summary could not be updated to promis' in status_message
            or 'could not be updated to promis' in status_message
            or 'check the connection or application log' in status_message
        )
        connection_status = any(term in api_status for term in (
            'connection', 'timed out', 'timeout', 'network', 'dns', 'refused',
            'unreachable', 'remote disconnected', 'http 408', 'http 429',
            'http 500', 'http 502', 'http 503', 'http 504',
        ))
        if validation_error:
            return
        if not (
            bool(last_status.get('retryable'))
            or bool(last_status.get('send_attempted'))
            or str(last_status.get('status') or '').strip().upper() == 'DEFERRED'
            or generic_api_failure
            or connection_status
        ):
            return
        if not json_path or not os.path.isfile(json_path):
            return

        try:
            import inkdot_distance_handler

            handler = inkdot_distance_handler.get_end_lot_handler()
            send_ok, send_message = handler._send_lot_summary_once(json_path)
            if send_ok:
                self._last_lot_json_status = {
                    **last_status,
                    'status': 'SUCCESS',
                    'message': 'IDC Success Update All Good Die Count to Promis',
                    'api_status': send_message,
                    'retryable': False,
                }
                QtWidgets.QMessageBox.information(
                    self,
                    'PROMIS Update',
                    'SUCCESS\n\nPlease Track Out This Lot',
                    QtWidgets.QMessageBox.Ok,
                )
                return

            self._last_lot_json_status = {
                **last_status,
                'status': 'FAIL',
                'message': 'IDC Fail Update All Good Die Count to Promis',
                'api_status': send_message,
                # The saved summary is still valid. Keep manual retry available
                # for any generic PROMIS send failure; validation failures are
                # rejected before reaching this point.
                'retryable': True,
            }
            self.show_end_lot_result('FAIL', self._last_lot_json_status['message'])
        except Exception:
            logging.exception('Failed to retry sending lot summary JSON to PROMIS')
            QtWidgets.QMessageBox.warning(
                self,
                'PROMIS Update',
                'FAIL\n\nIDC Fail Update All Good Die Count to Promis',
                QtWidgets.QMessageBox.Ok,
            )

    @QtCore.pyqtSlot()
    def hide_end_lot_loading(self):
        """Hide END_LOT loading dialog if present."""
        try:
            if getattr(self, '_end_lot_counting_active', False) or (getattr(self, '_wafer_generation_status', {}) or {}):
                return
            dlg = getattr(self, '_end_lot_loading_dialog', None)
            if dlg is not None:
                dlg.hide()
                try:
                    dlg.deleteLater()
                except Exception:
                    pass
                self._end_lot_loading_dialog = None
            QtWidgets.QApplication.processEvents()
        except Exception:
            logging.debug("Failed to hide END_LOT loading dialog", exc_info=True)

    @QtCore.pyqtSlot(str, int)
    def show_stale_wafer_delete_loading(self, message: str = "Deleting stale wafer folder...", progress: int = 0):
        """Show a dedicated progress dialog for stale wafer folder cleanup."""
        try:
            dlg = getattr(self, '_stale_wafer_delete_dialog', None)
            if dlg is None:
                dlg = LoadingDialog(self, message or "Deleting stale wafer folder...")
                dlg.setModal(False)
                self._stale_wafer_delete_dialog = dlg
            else:
                dlg.set_message(message or "Deleting stale wafer folder...")

            dlg.set_progress(max(0, min(100, int(progress))), message or "Deleting stale wafer folder...")
            if not dlg.isVisible():
                dlg.show()
            dlg.raise_()
            dlg.activateWindow()
            QtWidgets.QApplication.processEvents()
        except Exception:
            logging.debug("Failed to show stale wafer delete dialog", exc_info=True)

    @QtCore.pyqtSlot()
    def hide_stale_wafer_delete_loading(self):
        """Hide the dedicated stale wafer delete progress dialog."""
        try:
            dlg = getattr(self, '_stale_wafer_delete_dialog', None)
            if dlg is not None:
                dlg.hide()
                try:
                    dlg.deleteLater()
                except Exception:
                    pass
                self._stale_wafer_delete_dialog = None
            QtWidgets.QApplication.processEvents()
        except Exception:
            logging.debug("Failed to hide stale wafer delete dialog", exc_info=True)

    def _start_continue_countdown(self, seconds=1):
        self._continue_countdown = seconds
        self.continue_btn.setText(f"Continue ({self._continue_countdown})")
        self.continue_btn.setEnabled(False)
        self._continue_countdown_timer.start()
        self._update_warning_visibility()

    def _on_continue_countdown(self):
        self._continue_countdown -= 1
        if self._continue_countdown <= 0:
            self._continue_countdown_timer.stop()
            self._load_model()
            if self._saved_ref_box1 and getattr(self, "detector", None):
                self.detector.set_reference_box(self._saved_ref_box1)
            self.detect_paused = False
            self.detect_paused = False
            self.detect_frame_snapped = False
            self.continue_btn.setText(self._continue_btn_text)
            self.continue_btn.setEnabled(False)
            self._hide_continue_warning()
            self._update_warning_visibility()
        else:
            self.continue_btn.setText(f"Continue ({self._continue_countdown})")
            self._update_warning_visibility()

    def _on_update_gpu_stats(self):
        """Update GPU/CPU usage statistics in real-time."""
        try:
            # Try GPU first
            gpu_stats = gpu_monitor.get_gpu_usage()
            
            if gpu_stats:
                # GPU is available - show GPU stats
                # Update GPU usage percentage
                util_str = f"{gpu_stats['utilization']:.1f}% | {gpu_stats['temperature']:.0f}Â°C"
                self.gpu_usage_lbl.setText(util_str)
                
                # Update memory usage
                mem_used = gpu_stats['memory_used'] / 1024.0  # Convert MB to GB
                mem_total = gpu_stats['memory_total'] / 1024.0
                mem_str = f"{mem_used:.2f}GB / {mem_total:.2f}GB ({gpu_stats['memory_percent']:.1f}%)"
                self.gpu_memory_lbl.setText(mem_str)
                
                # Update temperature with color coding
                temp = gpu_stats['temperature']
                if temp > 80:
                    temp_color = "#ff6600"  # Orange
                elif temp > 70:
                    temp_color = "#ffaa00"  # Yellow-orange
                else:
                    temp_color = "#00aa00"  # Green
                
                self.gpu_temp_lbl.setText(f"{temp:.0f}Â°C")
                self.gpu_temp_lbl.setStyleSheet(f"color: {temp_color}; font-weight: bold;")
                
                # Update status bar GPU label
                mem_gb = gpu_stats['memory_used'] / 1024.0
                sharpness_text = ""
                sharpness_pct = getattr(self, "_last_sharpness_pct", None)
                if sharpness_pct is not None:
                    sharpness_text = f" | Sharp: {sharpness_pct:.1f}%"
                self.status_gpu_lbl.setText(f"GPU: {gpu_stats['utilization']:.0f}% | {mem_gb:.1f}GB{sharpness_text}")
                
                # Color code status bar based on utilization
                if gpu_stats['utilization'] > 80:
                    self.status_gpu_lbl.setStyleSheet("color: #ff6600; font-weight: bold;")
                elif gpu_stats['utilization'] > 50:
                    self.status_gpu_lbl.setStyleSheet("color: #0066cc; font-weight: bold;")
                else:
                    self.status_gpu_lbl.setStyleSheet("color: #00aa00; font-weight: bold;")
            else:
                # GPU not available - show CPU stats instead
                cpu_stats = gpu_monitor.get_cpu_usage()
                
                if cpu_stats:
                    # Update GPU labels with CPU data
                    cpu_util = f"{cpu_stats['cpu_percent']:.1f}%"
                    self.gpu_usage_lbl.setText(cpu_util)
                    self.gpu_usage_lbl.setStyleSheet("color: #666; font-style: italic;")  # Gray italic for CPU
                    
                    # Update memory usage
                    mem_used = cpu_stats['memory_used'] / 1024.0  # Convert MB to GB
                    mem_total = cpu_stats['memory_total'] / 1024.0
                    mem_str = f"{mem_used:.2f}GB / {mem_total:.2f}GB ({cpu_stats['memory_percent']:.1f}%)"
                    self.gpu_memory_lbl.setText(mem_str)
                    self.gpu_memory_lbl.setStyleSheet("color: #666; font-style: italic;")
                    
                    # Update temperature label (use memory percent as indicator for CPU)
                    self.gpu_temp_lbl.setText(f"Cores: {cpu_stats['cpu_count']}")
                    self.gpu_temp_lbl.setStyleSheet("color: #666; font-style: italic;")
                    
                    # Update status bar
                    mem_gb = cpu_stats['memory_used'] / 1024.0
                    sharpness_text = ""
                    sharpness_pct = getattr(self, "_last_sharpness_pct", None)
                    if sharpness_pct is not None:
                        sharpness_text = f" | Sharp: {sharpness_pct:.1f}%"
                    self.status_gpu_lbl.setText(f"CPU: {cpu_stats['cpu_percent']:.0f}% | {mem_gb:.1f}GB{sharpness_text}")
                    
                    # Color code status bar based on CPU utilization
                    if cpu_stats['cpu_percent'] > 80:
                        self.status_gpu_lbl.setStyleSheet("color: #ff6600; font-weight: bold;")
                    elif cpu_stats['cpu_percent'] > 50:
                        self.status_gpu_lbl.setStyleSheet("color: #0066cc; font-weight: bold;")
                    else:
                        self.status_gpu_lbl.setStyleSheet("color: #00aa00; font-weight: bold;")
                else:
                    # No stats available at all
                    self.gpu_usage_lbl.setText("N/A")
                    self.gpu_memory_lbl.setText("N/A")
                    self.gpu_temp_lbl.setText("N/A")
                    self.gpu_usage_lbl.setStyleSheet("color: #999;")
                    self.gpu_memory_lbl.setStyleSheet("color: #999;")
                    self.gpu_temp_lbl.setStyleSheet("color: #999;")
                    self.status_gpu_lbl.setText("CPU: N/A")
                    self.status_gpu_lbl.setStyleSheet("color: #999;")
        except Exception as e:
            logging.warning(f"Failed to update GPU/CPU stats: {e}")

    def _get_model_path(self):
        if getattr(sys, "frozen", False):
            base_path = sys._MEIPASS
        else:
            base_path = os.path.dirname(__file__)
        return os.path.join(base_path, "models", "my_model.pt")

    def _update_camera_time_label(self):
        """Update the small label to show which camera backend is active."""
        try:
            backend_text = "Camera: Unknown"
            if hasattr(self, 'camera') and self.camera is not None:
                cam = self.camera
                backend = getattr(cam, 'backend', None)
                use_baumer = getattr(cam, '_use_baumer', False)
                if backend and str(backend).lower() == 'baumer' or use_baumer:
                    backend_text = 'Camera: Baumer'
                else:
                    idx = getattr(cam, 'camera_index', None)
                    if idx is None:
                        backend_text = 'Camera: OpenCV'
                    else:
                        backend_text = f'Camera: OpenCV [{idx}]'

            # Set the label (safe UI call)
            try:
                self.camera_time_lbl.setText(backend_text)
            except Exception:
                pass
        except Exception:
            try:
                self.camera_time_lbl.setText('Camera: Unknown')
            except Exception:
                pass

    @QtCore.pyqtSlot(bool)
    def set_reink_mode_indicator(self, active: bool):
        """Show/hide REINK mode indicator next to camera selector."""
        try:
            prev_state = bool(getattr(self, '_reink_mode_active', False))
            self._reink_mode_active = bool(active)
            if not hasattr(self, 'reink_mode_lbl') or self.reink_mode_lbl is None:
                return
            if self._reink_mode_active:
                self.reink_mode_lbl.setText("REINK MODE")
                self.reink_mode_lbl.setVisible(True)
            else:
                self.reink_mode_lbl.setText("")
                self.reink_mode_lbl.setVisible(False)

            # In REINK mode, contamination size threshold is bypassed by logic.
            # Disable the control to avoid operator confusion.
            if hasattr(self, 'intersect_accept_spin') and self.intersect_accept_spin is not None:
                self.intersect_accept_spin.setEnabled(not self._reink_mode_active)
                if self._reink_mode_active:
                    self.intersect_accept_spin.setToolTip("Disabled in REINK MODE: contamination threshold is bypassed")
                else:
                    self.intersect_accept_spin.setToolTip("Contamination size threshold for normal IDI intersect logic")

            if prev_state != self._reink_mode_active:
                if self._reink_mode_active:
                    logging.info("[MODE_CHANGE] ðŸ” REINK MODE ENABLED (contamination threshold bypassed)")
                else:
                    logging.info("[MODE_CHANGE] ðŸ” REINK MODE DISABLED (normal contamination threshold logic)")
        except Exception as e:
            logging.warning(f"Failed to update REINK mode indicator: {e}")

    def _refresh_gpu_device_info(self):
        """Populate GPU/device model info immediately without loading the detector."""
        try:
            import torch
            
            model_path = self._get_model_path()
            compat_info = gpu_monitor.check_gpu_compatibility()
            gpu_available = compat_info.get('available', False)

            # Get CUDA and PyTorch versions
            try:
                cuda_version = torch.version.cuda if hasattr(torch.version, 'cuda') else "N/A"
                pytorch_version = torch.__version__
            except:
                cuda_version = "Unknown"
                pytorch_version = "Unknown"

            if gpu_available:
                gpu_model = compat_info.get('model', 'Unknown GPU')
                optimization = compat_info.get('optimization_level', 'Unknown')
                compute_cap = compat_info.get('compute_capability', 'N/A')
                warnings = compat_info.get('warnings', [])

                if optimization == 'Optimized':
                    compatible_text = f"âœ“ Optimized ({compute_cap})"
                    compatible_color = "#00aa00"
                elif optimization == 'Compatible':
                    compatible_text = f"âœ“ Compatible ({compute_cap})"
                    compatible_color = "#0099cc"
                elif optimization == 'Partial':
                    compatible_text = f"âš  Partial ({compute_cap})"
                    compatible_color = "#ffaa00"
                else:
                    compatible_text = f"âœ— Limited ({compute_cap})"
                    compatible_color = "#ff6600"

                if warnings:
                    compatible_text += f" - {warnings[0]}"
                    self.compatible_lbl.setToolTip("; ".join(warnings))
                else:
                    self.compatible_lbl.setToolTip("")

                self.device_status_lbl.setText("Available")
                self.device_type_lbl.setText("GPU (NVIDIA)")
                self.gpu_model_lbl.setText(gpu_model)
                driver_version = gpu_monitor.get_nvidia_driver_version()
                self.driver_version_lbl.setText(f"v{driver_version}" if driver_version else "Unknown")
                
                # Add SM architecture info
                try:
                    import torch
                    sm_major, sm_minor = torch.cuda.get_device_capability(0)
                    sm_str = f"{sm_major}.{sm_minor}"
                    
                    # Map SM to architecture
                    if sm_major == 12:
                        sm_arch = "Blackwell / Ada" if sm_minor == 0 else "Modern Nvidia"
                    elif sm_major == 8 and sm_minor == 9:
                        sm_arch = "Ada Lovelace (RTX 5060/5880)"
                    elif sm_major == 8:
                        sm_arch = "Ada/Ampere"
                    elif sm_major == 7:
                        sm_arch = "Ampere (RTX 3060/3070/3080)"
                    else:
                        sm_arch = "Unknown"
                    
                    self.sm_capability_lbl.setText(f"{sm_str} ({sm_arch})")
                    self.sm_capability_lbl.setStyleSheet("color: #0066cc; font-weight: bold;")
                    
                    # PyTorch SM support based on CUDA version
                    if cuda_version.startswith("12."):
                        pytorch_sm = "SM 5.0-12.0+ (broad support)"
                        if cuda_version.startswith("12.8"):
                            pytorch_sm = "SM 5.0-12.0+ (Ada optimized)"
                    elif cuda_version.startswith("11."):
                        pytorch_sm = "SM 5.0-8.0 (Ampere)"
                    else:
                        pytorch_sm = "Unknown"
                    
                    self.pytorch_sm_support_lbl.setText(pytorch_sm)
                    
                    # SM compatibility check
                    if sm_major >= 7:
                        sm_compat = "âœ“ Compatible"
                        sm_compat_color = "#00cc00"
                    else:
                        sm_compat = "âœ— Incompatible"
                        sm_compat_color = "#ff0000"
                    
                    self.sm_compatibility_lbl.setText(sm_compat)
                    self.sm_compatibility_lbl.setStyleSheet(f"color: {sm_compat_color}; font-weight: bold;")
                except Exception as e:
                    self.sm_capability_lbl.setText("Unable to read")
                    self.pytorch_sm_support_lbl.setText("Unable to read")
                    full_err = str(e)
                    self.sm_compatibility_lbl.setText(f"Error: {full_err[:30]}")
                    self.sm_compatibility_lbl.setToolTip(full_err)
            else:
                self.device_status_lbl.setText("Available (CPU)")
                self.device_type_lbl.setText("CPU")
                self.gpu_model_lbl.setText("CPU Processing")
                self.driver_version_lbl.setText("N/A")
                self.sm_capability_lbl.setText("N/A")
                self.pytorch_sm_support_lbl.setText("CPU mode (no SM)")
                self.sm_compatibility_lbl.setText("N/A")
                compatible_text = "âœ“ CPU Mode"
                compatible_color = "#0099cc"

            # Set CUDA and PyTorch versions
            self.cuda_version_lbl.setText(str(cuda_version))
            self.pytorch_version_lbl.setText(str(pytorch_version))
            self.compatible_lbl.setText(compatible_text)
            self.compatible_lbl.setStyleSheet(f"color: {compatible_color}; font-weight: bold;")

            model_compat = gpu_monitor.check_model_compatibility(model_path, gpu_available)
            model_format = model_compat.get('model_format', 'Unknown')
            model_size = model_compat.get('model_size_mb', 0)
            model_warnings = model_compat.get('warnings', [])
            
            # Show functional compatibility status with detailed diagnostics
            if model_compat.get('compatible', False):
                running_on = model_compat.get('running_on', 'GPU' if gpu_available else 'CPU')
                model_text = f"âœ“ Compatible ({running_on})"
                model_color = "#00cc00"  # Green for success
                details_text = ""
                details_tooltip = f"Model is compatible and can run on {running_on}."
            else:
                model_text = "âœ— Functionally Incompatible"
                model_color = "#ff0000"  # Red for failure
                
                # Build detailed diagnostic message
                details_list = []
                if model_warnings:
                    for warning in model_warnings:
                        if "CUDA error" in warning or "kernel" in warning.lower():
                            # Extract kernel mismatch details
                            if "no kernel" in warning.lower():
                                details_list.append(
                                    f"ðŸ”´ CUDA Kernel Mismatch:\n"
                                    f"   â€¢ PyTorch version: {pytorch_version}\n"
                                    f"   â€¢ CUDA version (compiled): {cuda_version}\n"
                                    f"   â€¢ GPU arch may not match compiled CUDA kernel\n"
                                    f"   â€¢ Solution: Use PyTorch compatible with CUDA runtime"
                                )
                            else:
                                details_list.append(f"Error: {warning[:80]}")
                        else:
                            details_list.append(warning[:80])
                
                if not details_list and gpu_available:
                    details_list.append("GPU inference test failed. Check system compatibility.")

                details_text = "\n".join(details_list[:2])  # Show up to 2 lines of details
                details_tooltip = "\n".join(details_list) if details_list else model_compat.get('reason', '')
                if not details_tooltip:
                    details_tooltip = "No detailed reason provided. Check the logs for more info."

            self.model_format_lbl.setText(f"{model_format} ({model_size:.0f}MB)")
            self.model_size_lbl.setText(f"{model_size:.0f}MB")
            self.model_compatible_lbl.setText(model_text)
            self.model_compatible_lbl.setStyleSheet(f"color: {model_color}; font-weight: bold;")
            self.model_compatible_lbl.setToolTip(details_tooltip)
            self.model_compat_details_lbl.setText(details_text)
            self.model_compat_details_lbl.setToolTip(details_tooltip)
        except Exception as exc:
            logger.warning(f"Failed to refresh GPU/device info on startup: {exc}")

    def _on_testing_button_clicked(self):
        """Handle Connect button click - simulate dummy connection and pass all commands sequentially."""
        try:
            # Get all entered commands from the dummy command fields
            commands = self._get_dummy_command_texts()
            if not commands:
                QtWidgets.QMessageBox.warning(
                    self,
                    "No Commands",
                    "Please enter at least one command in the command fields."
                )
                return

            # Disable buttons during execution
            self.test_button.setEnabled(False)
            self.test_stop_button.setEnabled(True)
            self.test_status_label.setText("Connecting to fake IP/port...")
            self.test_status_label.setStyleSheet("color: orange; font-weight: bold;")
            
            fake_host = config.get('network', {}).get('host', '127.0.0.1')
            fake_port = config.get('network', {}).get('port', 8888)
            logging.info(f"ðŸ”Œ Connect button pressed: simulated fake IP/port sent as {fake_host}:{fake_port}")
            
            if hasattr(self, 'connection_server') and self.connection_server:
                self.connection_server.client_address = (fake_host, fake_port)
                self.connection_server.client_connected = True
                logging.info(f"ðŸ”Œ Simulated client address set to {fake_host}:{fake_port}")
                self._update_network_status_labels()
            
            logging.debug("ðŸ”— Simulating connection...")
            
            # Update progress label callback
            def update_progress(message: str):
                def _update():
                    if message.startswith("ERROR:"):
                        self.test_status_label.setText(message)
                        self.test_status_label.setStyleSheet("color: red; font-weight: bold;")
                        self.test_button.setEnabled(True)
                        self.test_stop_button.setEnabled(False)
                    elif "complete" in message.lower():
                        self.test_status_label.setText("Done - Ready to listen")
                        self.test_status_label.setStyleSheet("color: green; font-weight: bold;")
                        self.test_button.setEnabled(True)
                        self.test_stop_button.setEnabled(False)
                    else:
                        self.test_status_label.setText(f"Running: {message}")
                        self.test_status_label.setStyleSheet("color: orange; font-weight: bold;")
                QtCore.QTimer.singleShot(0, _update)
            
            # Create simulator instance and run the command sequence
            self.test_simulator = TestCommandSimulator(
                main_window=self,
                config=config
            )
            
            # Pass all commands in sequence
            self.test_simulator.run_command_sequence(commands, callback=update_progress)
            
            logging.debug("âœ… Connection: Ready for input")
        except Exception as e:
            logging.error(f"âŒ Failed to start dummy connection: {e}")
            self.test_status_label.setText(f"Error: {str(e)}")
            self.test_status_label.setStyleSheet("color: red; font-weight: bold;")
            self.test_button.setEnabled(True)
            self.test_stop_button.setEnabled(False)

    def _get_dummy_command_texts(self):
        commands = [line.text().strip() for line in self.dummy_cmd_fields if line.text().strip()]
        return commands

    def _on_test_stop_button_clicked(self):
        """Handle Stop Test button click - stop automated test sequence."""
        try:
            if hasattr(self, 'test_simulator') and self.test_simulator:
                self.test_simulator.stop_test()
                logging.info("â¹ï¸ Testing sequence stopped by user")
            
            # Re-enable test button and disable stop button
            self.test_button.setEnabled(True)
            self.test_stop_button.setEnabled(False)
            self.test_status_label.setText("Stopped")
            self.test_status_label.setStyleSheet("color: red; font-weight: bold;")
            
            # Print results if available
            if hasattr(self, 'test_simulator') and self.test_simulator:
                self.test_simulator.print_results()
        except Exception as e:
            logging.error(f"âŒ Failed to stop testing: {e}")

    def _on_continue(self):
        try:
            if getattr(self, "_violation_popup", None) is not None:
                self._violation_popup.close()
                self._violation_popup = None
                self._end_lot_loading_dialog = None
        except Exception:
            pass

        if getattr(self, "detector", None) is None and self.detect_paused:
            if not self._continue_countdown_timer.isActive():
                self._start_continue_countdown(CONTINUE_COUNTDOWN_SECONDS)
        click_button()
        self._hide_continue_warning()
        self._update_warning_visibility()

    def _on_force_pass_inkdot_distance_clicked(self):
        """Handle End Process button click - set flag to force next INKDOT_DISTANCE to ECD=0 ETX=1"""
        self._pending_force_pass_inkdot_distance = True
        logging.info("âœ… End Process button clicked - waiting for next INKDOT_DISTANCE command.")
        logging.info("   When received, the response sent to mapper will use MID/TID from that incoming command and force ECD=0 ETX=1.")
        logging.info("   Expected response template: CMD=CMD_ACK MID=<MID> TID=<TID> INST_NAME=INKDOT_DISTANCE ECD=0 ETX=1")
        # Optionally provide visual feedback
        self.force_pass_inkdot_btn.setStyleSheet("""
            QPushButton {
                background-color: #90EE90;
                color: #000000;
                border: 2px solid #28a745;
                border-radius: 8px;
                padding: 6px;
                font-weight: bold;
            }
        """)
        # Reset button appearance after 2 seconds
        QtCore.QTimer.singleShot(2000, self._reset_force_pass_button_style)

    def _reset_force_pass_button_style(self):
        """Reset button style after force pass is triggered"""
        if self._pending_force_pass_inkdot_distance:
            self.force_pass_inkdot_btn.setStyleSheet("""
                QPushButton {
                    background-color: #ffffff;
                    color: #000000;
                    border: 1px solid #333333;
                    border-radius: 8px;
                    padding: 6px;
                    font-weight: bold;
                }
                QPushButton:hover {
                    background-color: #f2f2f2;
                    border: 1px solid #4d4d4d;
                }
            """)

    def _stop_allowed_now(self) -> bool:
        try:
            raw_fg = checkfront.get_foreground_window_info()
            fg = _coerce_to_str(raw_fg)
            return _is_app_or_mapper(fg)
        except Exception:
            return False

    def _on_stop_hotkey(self):
        try:
            raw_fg = checkfront.get_foreground_window_info()
            fg = _coerce_to_str(raw_fg)
            if _is_app_or_mapper(fg):
                logging.info("âœ… Foreground accepted -> STOP triggered")
                self._on_stop()
            else:
                logging.info("â„¹ï¸ STOP ignored. Foreground: %r", fg)
        except Exception as e:
            logging.exception("STOP hotkey error: %s", e)

    def _on_fullscreen_key_press(self, event):
        if event.key() == Qt.Key_Escape and self.fullscreen_window:
            self.fullscreen_window.close()
        elif event.key() == Qt.Key_S:
            self._on_stop_hotkey()
        else:
            # Forward to the default QWidget key handler to avoid unbound-method errors
            try:
                QtWidgets.QWidget.keyPressEvent(self.fullscreen_window, event)
            except Exception:
                # As a fallback, ignore the event
                try:
                    event.ignore()
                except Exception:
                    pass

    def _restore_video_to_main(self):
        if self.fullscreen_window:
            lf_layout = self.splitter.widget(0).layout()
            lf_layout.insertWidget(1, self.video_lbl)
            self.video_lbl.setScaledContents(False)
            self.video_lbl.setAlignment(Qt.AlignCenter)
            self.video_lbl.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Expanding)
            self.fullscreen_window = None
            self.is_fullscreen = False
            if self._last_display_frame is not None:
                self._show_frame(self._last_display_frame)

    def _on_fullscreen_closed(self, event):
        self._restore_video_to_main()
        event.accept()

    def _toggle_video_fullscreen(self):
        if not self.is_fullscreen:
            self.fullscreen_window = QtWidgets.QDialog(self, flags=Qt.Window)
            self.fullscreen_window.setWindowTitle(f"Die_Count_System_{TINK_ID} â€” Live Stream Fullscreen")
            self.fullscreen_window.setWindowFlags(Qt.Window | Qt.FramelessWindowHint)
            self.fullscreen_window.showFullScreen()

            layout = QtWidgets.QVBoxLayout(self.fullscreen_window)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(0)

            self.video_lbl.setScaledContents(False)
            self.video_lbl.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Expanding)
            self.video_lbl.setAlignment(QtCore.Qt.AlignCenter)
            layout.addWidget(self.video_lbl, stretch=1)

            # Bind key press to main-window handler via a simple lambda so the
            # handler receives only the event (avoids unbound-method TypeError).
            self.fullscreen_window.keyPressEvent = lambda event: self._on_fullscreen_key_press(event)
            self.fullscreen_window.closeEvent = self._on_fullscreen_closed

            self.is_fullscreen = True
        else:
            if self.fullscreen_window:
                self.fullscreen_window.close()

    def _on_escape(self):
        try:
            if self.is_fullscreen and self.fullscreen_window:
                self.fullscreen_window.close()
                return

            if self.ref_draw_mode or self._rb_active:
                self._cancel_ref_draw()
                if self._last_display_frame is not None:
                    self._show_frame(self._last_display_frame)
                QtWidgets.QToolTip.showText(self.mapToGlobal(QtCore.QPoint(40, 60)), "Cancelled drawing")
                return

            if self.ref_edit_mode:
                self._exit_ref_edit_mode()
                if self._last_display_frame is not None:
                    self._show_frame(self._last_display_frame)
                QtWidgets.QToolTip.showText(self.mapToGlobal(QtCore.QPoint(40, 60)), "Exited edit mode")
                return

            if getattr(self, "_violation_popup", None) is not None:
                try:
                    self._violation_popup.close()
                except Exception:
                    pass
                self._violation_popup = None
                return

            self._reset_zoom()
        except Exception as e:
            logging.exception("ESC handler failed: %s", e)

    def _cancel_ref_draw(self):
        try:
            self.rubberband.hide()
        except Exception:
            pass
        self._rb_active = False
        self.ref_draw_mode = False
        self._rb_origin_local_pos = None
        self.video_lbl.setCursor(Qt.ArrowCursor)
        self._wheel_cooldown_until = time.time() + 0.3
        self._hide_prev_grid = False
    
    def _state_init(self):
        self.modes = ["detect"]
        self.frame_count = 0
        self.last_fps_time = time.time()

        self.detect_paused = False
        self.detect_frame_snapped = False

        self.last_bad_inking = 0
        self._last_idc_die_count_width = 0
        self._last_idc_die_count_height = 0
        self._last_idc_t_count = 0
        
        # Detection capability tracking
        self.detection_count = 0
        self.frame_since_load = 0
        self.can_detect = False
        # IDC cmap generation tracking
        self._idc_cmap_generated_for = None
        self._idc_cmap_generated_path = None
        self._idc_cmap_ready_to_generate = False
        self._idc_cmap_confirmed = False
        self._idc_use_generated_cmap_for_live_overlay = False
        self._last_generated_t_locations_report = None

    def _get_required_ref_count(self) -> int:
        """Return the number of reference boxes selected for the current session."""
        selected_count = getattr(self, '_selected_ref_count', None)
        if isinstance(selected_count, int) and selected_count in (1, 2, 3):
            return selected_count

        estimated_count = getattr(self, '_estimated_die_count_fit', None)
        if isinstance(estimated_count, int) and estimated_count in (1, 2, 3):
            return estimated_count

        if getattr(self, '_current_inspection_mode', None) == 'Die Count':
            return 3
        return 1

    def count_drawn_refs(self) -> int:
        """Count reference boxes that have actually been drawn."""
        return sum(
            getattr(self, name, None) is not None
            for name in ('_saved_ref_box1', '_saved_ref_box2', '_saved_ref_box3')
        )

    def _required_refs_drawn(self) -> bool:
        return self.count_drawn_refs() >= self._get_required_ref_count()

    def _set_idc_confirm_button_ready(self, enabled: bool):
        try:
            if not enabled:
                self._idc_cmap_confirmed = False
                self._last_generated_t_locations_report = None
            self._idc_cmap_ready_to_generate = enabled
            is_die_count = getattr(self, '_current_inspection_mode', None) == 'Die Count'
            should_show = is_die_count

            if should_show:
                try:
                    if not self.isVisible():
                        self.show()
                except Exception:
                    pass

            self.idc_confirm_btn.setVisible(should_show)
            self.ref_reset_btn.setVisible(should_show)
            if not enabled and hasattr(self, 'pdpw_lbl'):
                self.pdpw_lbl.setVisible(False)
            self.idc_confirm_btn.setEnabled(enabled and getattr(self, '_current_inspection_mode', None) == 'Die Count')
            self.ref_reset_btn.setEnabled(is_die_count)
            if enabled:
                self.idc_confirm_btn.setText('Generate cmap')
            else:
                self.idc_confirm_btn.setText('Generate cmap')
            logging.info(
                f'IDC confirm button ready state changed: ready={self._idc_cmap_ready_to_generate}, confirmed={self._idc_cmap_confirmed}, visible={self.idc_confirm_btn.isVisible()}, enabled={self.idc_confirm_btn.isEnabled()}'
            )
        except Exception as e:
            logging.error(f'âŒ Failed to update IDC confirm button state: {e}')

    def _start_alignment_box_draw(self):
        try:
            if self._saved_ref_box1 is None or self._saved_ref_box2 is None or self._saved_ref_box3 is None:
                QtWidgets.QToolTip.showText(
                    self.mapToGlobal(QtCore.QPoint(40, 60)),
                    "Draw all 3 refs first before the alignment box."
                )
                return

            self._alignment_box_draw_mode = True
            self._rb_origin_local_pos = None
            self._rb_active = False
            self.rubberband.hide()
            self.video_lbl.setCursor(Qt.CrossCursor)
            self._hide_prev_grid = True
            QtWidgets.QToolTip.showText(
                self.mapToGlobal(QtCore.QPoint(40, 60)),
                "Draw the alignment box. Only the border/edge pixels will be sampled."
            )
        except Exception:
            logging.exception("Failed to start alignment box draw")

    def _on_idc_confirm_btn_clicked(self):
        try:
            logging.info(
                f'IDC confirm button clicked: ready={getattr(self, "_idc_cmap_ready_to_generate", False)}, confirmed={getattr(self, "_idc_cmap_confirmed", False)}'
            )
            self._idc_cmap_ready_to_generate = True
            self._idc_cmap_confirmed = True
            # Keep refs yellow when result is not being shown.
            # (Result display logic still controls per-box colors.)
            self._idc_refs_force_blue = False
            try:
                self.update()
            except Exception:
                pass
            self.idc_confirm_btn.setEnabled(False)
            self.idc_confirm_btn.setText('Generating...')
            self.pdpw_lbl.setVisible(False)
            self._last_generated_t_locations_report = None
            logging.info('âœ… IDC cmap generation confirmed by user')
            generated_path = self._generate_idc_cmap_now()
            if generated_path:
                logging.info(f'ðŸŸ¢ IDC cmap generated on button click: {generated_path}')
                self._show_pdpw_from_t_locations_report()
                success_message = (
                    'New cmap.xml created successfully.\n\n'
                    'Press OK to continue.'
                )
                self.show_idc_cmap_ready_dialog(success_message)
            else:
                logging.error('âŒ IDC cmap generation failed on button click')
                try:
                    QtWidgets.QMessageBox.warning(
                        self,
                        'IDC cmap generation failed',
                        'Failed to generate the IDC cmap.xml. Check logs for details.',
                        QtWidgets.QMessageBox.Ok,
                    )
                except Exception as e:
                    logging.error(f'âŒ Failed to show IDC cmap failed dialog: {e}')
        except Exception as e:
            logging.error(f'âŒ IDC confirm button handler failed: {e}')
        finally:
            self._idc_cmap_confirmed = False
            self.idc_confirm_btn.setText('Generate cmap')
            self.idc_confirm_btn.setEnabled(getattr(self, '_current_inspection_mode', None) == 'Die Count')

    def _get_or_create_idc_t_locations_report(self, report_helper, input_cmap_path, generated_cmap_path):
        """Reuse the Active Die Location report, creating it from CMAP only when absent."""
        active_die_location_folder = report_helper._resolve_control_map_report_folder()
        if not active_die_location_folder:
            raise RuntimeError('Active Die Location folder could not be resolved')

        report_path = os.path.join(active_die_location_folder, 'wafer_t_locations.txt')
        if os.path.isfile(report_path):
            logging.info('Preserving existing Active Die Location wafer_t_locations.txt: %s', report_path)
            return report_path

        source_cmap_path = input_cmap_path if os.path.isfile(input_cmap_path) else generated_cmap_path
        t_locations = report_helper._extract_t_locations_from_cmap(source_cmap_path)
        return report_helper._write_t_locations_report(
            wafer_folder=active_die_location_folder,
            cmap_path=source_cmap_path,
            t_locations=t_locations,
            control_map_folder=active_die_location_folder,
        )

    def _show_pdpw_from_t_locations_report(self):
        """Show PDPW using the Total T locations value in wafer_t_locations.txt."""
        report_path = getattr(self, '_last_generated_t_locations_report', None)
        total_match = None
        try:
            if report_path and os.path.isfile(report_path):
                with open(report_path, 'r', encoding='utf-8', errors='ignore') as report_file:
                    for line in report_file:
                        match = re.match(r'^\s*#\s*Total\s+T\s+locations\s*:\s*(\d+)\s*$', line, re.IGNORECASE)
                        if match:
                            total_match = int(match.group(1))
                            break
        except Exception:
            logging.exception('Failed to read Total T locations from wafer_t_locations.txt')

        if total_match is None:
            self.pdpw_lbl.setVisible(False)
            logging.warning('PDPW not displayed: Total T locations was not found in the generated report')
            return

        self.pdpw_lbl.setText(f'PDPW:{total_match}')
        self.pdpw_lbl.setVisible(True)

    @staticmethod
    def _ensure_idc_cmap_output_dir(output_root, control_map_base):
        """Create a CMAP output directory without replacing a conflicting file."""
        preferred_dir = os.path.join(output_root, f'{control_map_base}_IDC')
        try:
            os.makedirs(preferred_dir, exist_ok=True)
            return preferred_dir
        except FileExistsError:
            # Another process may have created the directory between the initial
            # check and mkdir; only fall back if the colliding path is not a dir.
            if os.path.isdir(preferred_dir):
                return preferred_dir

        fallback_base = os.path.join(output_root, f'{control_map_base}_IDC_Generated')
        fallback_dir = fallback_base
        suffix = 2
        while os.path.exists(fallback_dir) and not os.path.isdir(fallback_dir):
            fallback_dir = f'{fallback_base}_{suffix}'
            suffix += 1
        os.makedirs(fallback_dir, exist_ok=True)
        logging.warning(
            'IDC CMAP output path exists as a file; using alternate output directory: %s -> %s',
            preferred_dir,
            fallback_dir,
        )
        return fallback_dir

    def _generate_idc_cmap_now(self):
        try:
            current_mode = getattr(self, '_current_inspection_mode', 'IDI')
            if current_mode != 'Die Count':
                logging.warning('IDC cmap generation requested outside Die Count mode')
                return None

            # displayed name may include the visual `_IDC` suffix; for backend lookup
            # we must use the original CMAP folder name (without the `_IDC` suffix).
            control_map_name = getattr(self, '_wafer_control_map_name', None) or getattr(self, '_current_control_map_name', None)
            control_map_name = str(control_map_name or '').strip()
            # derive base name used for reading original CMAP (remove trailing _IDC if present)
            if control_map_name.upper().endswith('_IDC'):
                control_map_base = control_map_name[:-4]
            else:
                control_map_base = control_map_name
            control_map_base = control_map_base.strip().upper()
            if control_map_base == 'FET_BB83_AZ':
                control_map_base = 'FET_BB83'
            cols = int(getattr(self, '_last_idc_die_count_width', 0) or 0)
            rows = int(getattr(self, '_last_idc_die_count_height', 0) or 0)

            if not control_map_name or cols <= 0 or rows <= 0:
                logging.warning('IDC cmap generation skipped: missing control map or WXH values')
                return None

            # Create lot folder early if wafer session is active
            # Save to: \\myse02nfcifs\ISMF_InkDot\IDC\Data\<TINK>\<ControlMap>\<Lot>
            lot_folder_path = None
            try:
                if hasattr(self, '_wafer_id') and self._wafer_id and hasattr(self, '_wafer_lot_name') and self._wafer_lot_name:
                    clean_control_map = control_map_base.replace("FET_", "")
                    idc_data_root = r"\\myse02nfcifs\ISMF_InkDot\IDC\Data"
                    tink_folder = os.path.join(idc_data_root, TINK_ID)
                    control_map_folder = os.path.join(tink_folder, clean_control_map)
                    lot_folder_path = os.path.join(control_map_folder, self._wafer_lot_name)
                    os.makedirs(lot_folder_path, exist_ok=True)
                    logging.info(f"âœ… Lot folder created early: {lot_folder_path}")
            except Exception as e:
                logging.debug(f"âš ï¸ Could not create lot folder: {e}")
                lot_folder_path = None

            cfg_cm = (self.config or {}).get('control_map', {}) if isinstance((self.config or {}).get('control_map', {}), dict) else {}
            input_root = str(cfg_cm.get('ori_cmap') or r"\\myse01ws2016\Setup_CM").strip()
            output_root = str(cfg_cm.get('new_cmap') or r"\\myse01ws2016\Setup_CM").strip()
            input_root = os.path.normpath(os.path.expandvars(os.path.expanduser(input_root)))
            output_root = os.path.normpath(os.path.expandvars(os.path.expanduser(output_root)))
            # Read original CMAP from the base folder (FET_xxx), not the visual _IDC one
            input_path = os.path.join(input_root, control_map_base, 'cmap.xml')
            # Ensure output folder ends with a single _IDC suffix
            out_dir = self._ensure_idc_cmap_output_dir(output_root, control_map_base)
            output_path = os.path.join(out_dir, 'cmap.xml')
            self._idc_cmap_source_path = input_path

            gen_w = cols
            gen_h = rows
            x_count = None
            try:
                with open(input_path, 'r', encoding='utf-8', errors='ignore') as f:
                    original_text = f.read()
                import re
                rows_text = re.findall(r'<row>(.*?)</row>', original_text, flags=re.S)
                x_count = sum(row.count('X') for row in rows_text)
            except Exception:
                x_count = None

            self._last_idc_key_pattern_count = x_count if x_count is not None else 0
            self._update_idc_die_count_label(cols=cols, rows=rows, t_count=0)

            from regenerate_cmap import generate_cmap
            generated_path = None
            simple_mode_success = False

            has_ref2 = getattr(self, '_saved_ref_box2', None) is not None
            has_ref3 = getattr(self, '_saved_ref_box3', None) is not None
            only_one_ref_drawn = not has_ref2 and not has_ref3

            if cols == 1 and rows == 1 and only_one_ref_drawn:
                try:
                    debug_dir = Path(output_path).parent / 'debug_1x1'
                    debug_dir.mkdir(parents=True, exist_ok=True)
                except Exception:
                    debug_dir = None
                try:
                    if debug_dir:
                        shutil.copy2(input_path, debug_dir / f'input_cmap_{int(time.time())}.xml')
                except Exception:
                    logging.exception('Failed to write debug input copy')

                try:
                    import xml.etree.ElementTree as ET
                    tree_src = ET.parse(input_path)
                    root_src = tree_src.getroot()
                    data_elem = root_src.find('.//data')
                    if data_elem is not None:
                        for row_elem in data_elem.findall('row'):
                            inner = row_elem.text or ''
                            row_elem.text = ''.join('X' if (c == '0' or c.upper() == 'T') else c for c in inner)
                    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
                    tree_src.write(output_path, encoding='utf-8', xml_declaration=True)
                    generated_path = output_path
                    simple_mode_success = True
                    try:
                        if debug_dir:
                            shutil.copy2(generated_path, debug_dir / f'output_cmap_{int(time.time())}.xml')
                    except Exception:
                        logging.exception('Failed to write debug output copy')
                except Exception:
                    logging.exception('1x1 strict replacement failed; copying original input to output')
                    try:
                        Path(output_path).parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(input_path, output_path)
                        generated_path = output_path
                    except Exception:
                        logging.exception('Failed to copy input to output for 1x1 fallback')
            else:
                generated_path = generate_cmap(
                    input_path=input_path,
                    output_path=output_path,
                    width=gen_w,
                    height=gen_h,
                    start_index=1,
                    marking_char='X',
                )

            if generated_path and os.path.exists(generated_path) and not simple_mode_success:
                try:
                    with open(generated_path, 'r', encoding='utf-8', errors='ignore') as f:
                        txt = f.read()
                    import re
                    def _fix_intermediate_dot_commas(text):
                        if not text:
                            return text
                        chars = list(text)
                        for i in range(1, len(chars) - 1):
                            if chars[i] in {'.', ','}:
                                if chars[i - 1].upper() == 'T' and chars[i + 1].upper() == 'T':
                                    chars[i] = 'T'
                        return ''.join(chars)

                    def _replace_zeros(m):
                        inner = m.group(2)
                        fixed = inner.replace('0', 'T')
                        return f"{m.group(1)}{_fix_intermediate_dot_commas(fixed)}{m.group(3)}"

                    if cols == 1 and rows == 1:
                        try:
                            import xml.etree.ElementTree as ET
                            root = ET.fromstring(txt)
                            data_elem = root.find('.//data')
                            if data_elem is not None:
                                for row_elem in data_elem.findall('row'):
                                    inner = row_elem.text or ''
                                    new_inner = ''.join('X' if (c == '0' or c.upper() == 'T') else c for c in inner)
                                    row_elem.text = new_inner
                            new_txt = ET.tostring(root, encoding='utf-8').decode('utf-8')
                        except Exception:
                            def _replace_t_and_zero_with_x(m):
                                inner = m.group(2)
                                return f"{m.group(1)}{inner.replace('T', 'X').replace('0', 'X')}{m.group(3)}"
                            new_txt = re.sub(r'(<row>)(.*?)(</row>)', _replace_t_and_zero_with_x, txt, flags=re.S)
                    else:
                        new_txt = re.sub(r'(<row>)(.*?)(</row>)', _replace_zeros, txt, flags=re.S)
                    if new_txt != txt:
                        try:
                            with open(generated_path, 'w', encoding='utf-8') as f:
                                f.write(new_txt)
                        except Exception:
                            try:
                                with open(generated_path, 'w', encoding='latin-1') as f:
                                    f.write(new_txt)
                            except Exception:
                                logging.exception('Failed to write post-processed cmap.xml')
                except Exception:
                    logging.exception('Failed to post-process generated cmap.xml')

            # Record which base control map we generated for (without visual _IDC)
            self._idc_cmap_generated_for = control_map_base
            self._idc_cmap_generated_path = generated_path
            if generated_path:
                self._last_idc_t_count = self._count_t_locations_in_cmap(input_path)
                self._update_idc_die_count_label(cols=cols, rows=rows, t_count=self._last_idc_t_count)
            
            # Intentionally do not link the live Die Count overlay to this generated file.
            # The overlay should continue using refs/results only.
            self._idc_use_generated_cmap_for_live_overlay = False
            self._displayed_box_states_for_cmap.clear()
            self._accumulated_insp_marks.clear()
            self._displayed_boxes_for_cmap = set()
            
            # Use stored lot folder path from START_LOT or derive it from the active lot/device/session info.
            idc_lot_folder = getattr(self, '_idc_lot_folder_path', None) or lot_folder_path
            if not idc_lot_folder:
                active_lot = str(getattr(self, '_wafer_lot_name', '') or '').strip()
                active_device = str(getattr(self, '_wafer_device_name', '') or '').strip()
                active_map = str(control_map_name or getattr(self, '_wafer_control_map_name', '') or '').strip()
                if active_lot and active_device and active_map:
                    clean_control_map = active_map.replace('FET_', '')
                    base_dir = r"\\myse02nfcifs\ISMF_InkDot\IDC\Data"
                    idc_lot_folder = os.path.join(base_dir, TINK_ID, clean_control_map, active_device, active_lot)
                    self._idc_lot_folder_path = idc_lot_folder
                    logging.info(f"â„¹ï¸ Recovered missing CMAP lot folder path for current session: {idc_lot_folder}")

            logging.info(f"ðŸ” DEBUG: generated_path = {generated_path}")
            logging.info(f"ðŸ” DEBUG: idc_lot_folder = {idc_lot_folder}")
            logging.info(f"ðŸ” DEBUG: lot_folder_path = {lot_folder_path}")

            # AGGRESSIVELY save CMAP to lot folder if session is active
            if generated_path:
                try:
                    report_helper = EndLotCommand(config=self.config, main_window=self)
                    t_report_path = self._get_or_create_idc_t_locations_report(
                        report_helper,
                        input_path,
                        generated_path,
                    )
                    self._last_generated_t_locations_report = t_report_path
                except Exception:
                    logging.exception('Failed to update wafer_t_locations.txt in Active Die Location')
                    self._last_generated_t_locations_report = None

                if not idc_lot_folder:
                    logging.info(f"â„¹ï¸ Skip CMAP copy: no active lot folder yet for generated file {generated_path}")
                else:
                    try:
                        if not os.path.exists(generated_path):
                            logging.error(f"âŒ Generated CMAP file does NOT exist: {generated_path}")
                        else:
                            logging.info(f"âœ“ Generated CMAP file exists: {generated_path}")

                        if not os.path.isdir(idc_lot_folder):
                            logging.info(f"â„¹ï¸ Lot folder not found; creating it before CMAP copy: {idc_lot_folder}")
                            os.makedirs(idc_lot_folder, exist_ok=True)
                            logging.info(f"âœ“ Created lot folder: {idc_lot_folder}")
                        else:
                            logging.info(f"âœ“ Lot folder exists: {idc_lot_folder}")

                        result_cmap_path = os.path.join(idc_lot_folder, 'cmap.xml')
                        shutil.copy2(generated_path, result_cmap_path)

                        if os.path.exists(result_cmap_path):
                            file_size = os.path.getsize(result_cmap_path)
                            logging.info(f"ðŸŽ‰ SUCCESS: cmap.xml COPIED to lot folder!")
                            logging.info(f"   Path: {result_cmap_path}")
                            logging.info(f"   Size: {file_size} bytes")
                        else:
                            logging.error(f"âŒ FAILED: cmap.xml was NOT copied to lot folder: {result_cmap_path}")
                    except Exception as e:
                        logging.error(f"âŒ ERROR copying CMAP to lot folder: {e}")
                        import traceback
                        logging.error(traceback.format_exc())
            else:
                logging.warning(f"âš ï¸ CMAP generation did not return a valid path; skip copy to lot folder")

            # NOTE: Skipping automatic CMAP PNG snapshot during generation.
            # Previously the code saved a PNG at the
            # idc_generate step which produced duplicate images (also saved
            # on START_WAFER(second+) and END_LOT). To avoid duplicates,
            # we only copy the generated cmap.xml here and defer PNG saving
            # to the START_WAFER/END_LOT flows.
            if idc_lot_folder and generated_path:
                logging.info("â„¹ï¸ Skipping automatic CMAP PNG save during idc_generate (prevent duplicates)")
            # After generating the cmap.xml, populate CMAP canvas greyscale values
            try:
                # Use the latest displayed frame if available to compute greyscale stats
                frame_for_measure = getattr(self, 'last_drawn', None)
                if frame_for_measure is None:
                    logging.debug('No recent frame available to compute greyscale values for generated CMAP')
                else:
                    # Ensure refs exist to compute boxes
                    ref1 = getattr(self, '_saved_ref_box1', None)
                    ref2 = getattr(self, '_saved_ref_box2', None)
                    ref3 = getattr(self, '_saved_ref_box3', None)
                    if not ref1:
                        logging.debug('Ref1 missing; cannot compute generated CMAP box greyscale values')
                    else:
                        try:
                            # Reuse the IDC box computation logic (tile using ref1/ref2/ref3)
                            H, W = frame_for_measure.shape[:2]

                            r1x1, r1y1, r1x2, r1y2 = map(float, ref1)
                            if ref2:
                                r2x1, r2y1, r2x2, r2y2 = map(float, ref2)
                                raw_x_gap = r2x1 - r1x2
                            else:
                                raw_x_gap = 0.0
                            if ref3:
                                r3x1, r3y1, r3x2, r3y2 = map(float, ref3)
                                raw_y_gap = r3y1 - r1y2
                            else:
                                raw_y_gap = 0.0

                            box_width = max(1.0, r1x2 - r1x1)
                            box_height = max(1.0, r1y2 - r1y1)

                            x_step = box_width + (raw_x_gap if raw_x_gap >= 0.0 else 0.0)
                            y_step = box_height + (raw_y_gap if raw_y_gap >= 0.0 else 0.0)

                            boxes = []
                            sel_count = getattr(self, '_selected_ref_count', None)
                            if isinstance(sel_count, int) and sel_count in (1, 2):
                                for col_idx in range(sel_count):
                                    x = r1x1 + col_idx * x_step
                                    y = r1y1
                                    if x + box_width <= W and y + box_height <= H and x >= 0 and y >= 0:
                                        boxes.append((int(round(x)), int(round(y)), int(round(x + box_width)), int(round(y + box_height))))
                            else:
                                y = r1y1
                                while y + box_height <= H:
                                    x = r1x1
                                    while x + box_width <= W:
                                        boxes.append((int(round(x)), int(round(y)), int(round(x + box_width)), int(round(y + box_height))))
                                        x += x_step
                                    y += y_step

                            if not boxes:
                                logging.debug('Generated cmap: no boxes computed from refs for greyscale population')
                            else:
                                # Prepare grayscale image and selected pixel thresholds
                                if len(frame_for_measure.shape) == 3:
                                    measure_gray = cv2.cvtColor(frame_for_measure.copy(), cv2.COLOR_BGR2GRAY)
                                else:
                                    measure_gray = frame_for_measure.copy()

                                intensity_min = int(getattr(self, '_range_slider_min', GREYSCALE_INTENSITY_MIN_DEFAULT))
                                intensity_max = int(getattr(self, '_range_slider_max', GREYSCALE_INTENSITY_MAX_DEFAULT))
                                selected_min_px = max(0, int(255 * (1 - intensity_max / 100.0)))
                                selected_max_px = min(255, int(255 * (1 - intensity_min / 100.0)))

                                cols = len(set([bx for bx, _, _, _ in boxes]))
                                greyscale_results = getattr(self, '_die_count_greyscale_results', {})

                                # Populate canvas greyscale values so CMAP window shows immediately
                                try:
                                    self._populate_generated_cmap_box_values(boxes, cols, greyscale_results, measure_gray, selected_min_px, selected_max_px)
                                    logging.info('Populated CMAP canvas greyscale values after cmap generation')
                                except Exception:
                                    logging.exception('Failed populating CMAP greyscale values after generation')
                        except Exception:
                            logging.exception('Error computing boxes for generated CMAP greyscale population')
            except Exception:
                logging.exception('Unexpected error while attempting to populate CMAP greyscale values after generation')

            return generated_path
        except Exception:
            logging.exception('Failed to generate IDC cmap now')
            return None

    def update_cmap_greyscale_values(self, col: int, row: int, intensity_min_or_single, intensity_max: float = None, coverage_pct: float = None):
        """Update greyscale intensity and coverage values displayed on CMAP canvas.
        
        Supports two calling formats:
        1. update_cmap_greyscale_values(col, row, intensity_min, intensity_max, coverage)
           - Displays: {65%-70%} C:92%
        2. update_cmap_greyscale_values(col, row, intensity, coverage)
           - Displays: {85%} C:92%
        
        Args:
            col: Column index (0-based)
            row: Row index (0-based)
            intensity_min_or_single: Intensity minimum (if intensity_max provided) or single value
            intensity_max: Intensity maximum (optional)
            coverage_pct: Coverage percentage (optional if using format 1)
        """
        try:
            if hasattr(self, '_cmap_viz_window') and self._cmap_viz_window is not None and hasattr(self._cmap_viz_window, 'canvas'):
                self._cmap_viz_window.canvas.set_greyscale_values(col, row, intensity_min_or_single, intensity_max, coverage_pct)
        except Exception as e:
            logging.debug(f"Could not update CMAP greyscale values: {e}")

    def _populate_generated_cmap_box_values(self, boxes: list, cols: int, greyscale_results: dict, measure_gray, selected_min_px: int, selected_max_px: int):
        """Populate the CMAP canvas with intensity/coverage text for all generated boxes immediately."""
        try:
            if not hasattr(self, '_cmap_viz_window') or self._cmap_viz_window is None:
                return
            canvas = getattr(self._cmap_viz_window, 'canvas', None)
            if canvas is None:
                return

            canvas.greyscale_values.clear()
            for idx, (ax1, ay1, ax2, ay2) in enumerate(boxes):
                row_idx = idx // cols
                col_idx = idx % cols

                roi = measure_gray[ay1:ay2, ax1:ax2] if measure_gray is not None else None
                if roi is None or roi.size == 0:
                    continue

                p5, p95 = np.percentile(roi, [5, 95])
                pct_a = (1.0 - (float(p5) / 255.0)) * 100.0
                pct_b = (1.0 - (float(p95) / 255.0)) * 100.0
                rng_min = int(round(min(pct_a, pct_b)))
                rng_max = int(round(max(pct_a, pct_b)))

                matching = np.sum((roi >= selected_min_px) & (roi <= selected_max_px))
                coverage = (float(matching) / float(roi.size)) * 100.0 if roi.size > 0 else 0.0

                canvas.set_greyscale_values(col_idx, row_idx, rng_min, rng_max, float(coverage))

            canvas.update()
        except Exception:
            logging.exception('Failed to populate generated CMAP box values')

    def _save_cmap_visualization_to_lot(self, lot_folder_path: str, cmap_xml_path: str, box_states: dict = None, marked_cells: set = None, viz_filename: str = 'cmap_visualization.png', svg_filename: str | None = 'cmap_visualization.svg'):
        """Save CMAP visualization image to lot folder.

        Args:
            box_states: Optional mapping {(col,row): state} where state is 'pass', 'fail', or 'ignore'.
            marked_cells: Optional set of (col,row) cells to mark as visible/T.
            viz_filename: Name of the PNG file to write.
            svg_filename: Optional name of the SVG file to write; if None, skip SVG output.
        """
        try:
            if not cmap_xml_path:
                logging.warning("âš ï¸ Missing cmap.xml path for CMAP visualization save")
                return

            # If lot folder path isn't provided, attempt to resolve via helper or
            # fallback to a local YOLO_snapshots folder so we always save something.
            if not lot_folder_path:
                try:
                    lot_folder_path = self._get_idc_lot_folder_path() if hasattr(self, '_get_idc_lot_folder_path') else None
                except Exception:
                    lot_folder_path = None
                if not lot_folder_path:
                    # fallback base
                    lot_folder_path = os.path.join(APP_DIR, 'YOLO_snapshots', getattr(self, '_wafer_control_map_name', '') or '', getattr(self, '_wafer_device_name', '') or '', getattr(self, '_wafer_lot_name', '') or '')
                    os.makedirs(lot_folder_path, exist_ok=True)

            # Normalize optional overlay data
            box_states = box_states or getattr(self, '_displayed_box_states_for_cmap', {}) or {}
            marked_cells = set(marked_cells or set())
            marked_cells |= getattr(self, '_current_insp_hidden_cells', set())
            marked_cells |= getattr(self, '_accumulated_insp_marks', set())

            # If a live CMAP canvas exists, use its current state for XML generation.
            saved = False
            live_canvas = None
            if hasattr(self, '_cmap_viz_window') and self._cmap_viz_window is not None:
                live_canvas = getattr(self._cmap_viz_window, 'canvas', None)
            if live_canvas is not None:
                try:
                    viz_path = os.path.join(lot_folder_path, viz_filename)
                    os.makedirs(os.path.dirname(viz_path), exist_ok=True)
                    QtWidgets.QApplication.processEvents()
                    pixmap = live_canvas.grab()
                    if pixmap and not pixmap.isNull():
                        if pixmap.save(viz_path, 'PNG'):
                            saved = True
                            logging.info(f"ðŸ“Š Saved live CMAP canvas snapshot to: {viz_path}")
                            if svg_filename:
                                try:
                                    self._save_cmap_visualization_svg_to_lot(
                                        lot_folder_path,
                                        live_canvas.grid_data,
                                        live_canvas.cell_size,
                                        live_canvas.ruler_width,
                                        live_canvas.ruler_height,
                                        svg_filename=svg_filename,
                                        box_states=getattr(live_canvas, 'displayed_box_states', {}),
                                        marked_cells=getattr(live_canvas, 'hidden_cells_from_insp', set())
                                    )
                                except Exception as e:
                                    logging.warning(f"âš ï¸ Failed to save live CMAP SVG to {lot_folder_path}: {e}")
                    if not saved and live_canvas.size().isValid() and not live_canvas.size().isEmpty():
                        qimg = QtGui.QImage(live_canvas.size(), QtGui.QImage.Format_ARGB32)
                        qimg.fill(QtCore.Qt.white)
                        painter = QtGui.QPainter(qimg)
                        live_canvas.render(painter)
                        painter.end()
                        if qimg.save(viz_path, 'PNG'):
                            saved = True
                            logging.info(f"ðŸ“Š Saved rendered live CMAP canvas snapshot to: {viz_path}")
                            if svg_filename:
                                try:
                                    self._save_cmap_visualization_svg_to_lot(
                                        lot_folder_path,
                                        live_canvas.grid_data,
                                        live_canvas.cell_size,
                                        live_canvas.ruler_width,
                                        live_canvas.ruler_height,
                                        svg_filename=svg_filename,
                                        box_states=getattr(live_canvas, 'displayed_box_states', {}),
                                        marked_cells=getattr(live_canvas, 'hidden_cells_from_insp', set())
                                    )
                                except Exception as e:
                                    logging.warning(f"âš ï¸ Failed to save live CMAP SVG to {lot_folder_path}: {e}")
                    if saved:
                        return
                    if not saved:
                        logging.warning(f"âš ï¸ Live CMAP canvas snapshot attempt failed: {viz_path}")
                except Exception as e:
                    logging.warning(f"âš ï¸ Live CMAP canvas render failed: {e}")

            # Render CMAP to image using parsed XML and current state if the live canvas wasn't saved.
            if not saved:
                from PIL import Image, ImageDraw
                
                # Load CMAP XML and parse grid data
                import xml.etree.ElementTree as ET
                tree = ET.parse(cmap_xml_path)
                root = tree.getroot()
                data_elem = root.find('.//data')
                grid_data = []
                if data_elem is not None:
                    for row_elem in data_elem.findall('row'):
                        text = row_elem.text or ""
                        grid_data.append(text)

                if not grid_data:
                    logging.debug("No grid data to visualize")
                    return
            
            # Calculate dimensions
            num_cols = max(len(row) for row in grid_data) if grid_data else 1
            num_rows = len(grid_data)
            cell_size = 10  # pixels per cell
            ruler_width = 40
            ruler_height = 40
            
            img_width = ruler_width + (num_cols * cell_size)
            img_height = ruler_height + (num_rows * cell_size)
            
            # Create image
            img = Image.new('RGB', (img_width, img_height), 'white')
            draw = ImageDraw.Draw(img)
            
            # Draw ruler (column numbers)
            for col in range(num_cols):
                x = ruler_width + col * cell_size
                draw.text((x + 2, 5), str(col % 10), fill='black')
            
            # Draw ruler (row numbers)
            for row in range(num_rows):
                y = ruler_height + row * cell_size
                draw.text((5, y + 2), str(row % 10), fill='black')
            
            # Draw grid using the same color logic as the GUI painter so saved PNG matches display.
            # Use original grid (if available on the main window) for X/T coloring decisions.
            # Use original CMAP data if available for accurate yellow/purple mapping.
            original_grid = getattr(self, 'original_grid_data', None) or getattr(self, '_original_grid_data', None)
            if not original_grid:
                control_map = getattr(self, '_wafer_control_map_name', None) or getattr(self, '_current_control_map_name', None)
                if control_map:
                    original_grid = self._load_idc_original_cmap_grid(control_map)

            for row, row_data in enumerate(grid_data):
                for col, char in enumerate(row_data):
                    x = ruler_width + col * cell_size
                    y = ruler_height + row * cell_size
                    # Determine original char for comparison (default '.')
                    original_char = '.'
                    if original_grid and row < len(original_grid):
                        row_orig = original_grid[row]
                        if col < len(row_orig):
                            original_char = row_orig[col]

                    # Default fill color
                    fill_color = (220, 220, 220)  # light gray

                    cu = char.upper()
                    if cu == 'X':
                        # X position - behavior matches GUI: tested->green, original dot/X->yellow, original T->purple
                        tested_positions = set()
                        if live_canvas is not None:
                            tested_positions = getattr(live_canvas, 'tested_positions', set())
                        else:
                            tested_positions = getattr(self, '_tested_positions_cache', set())
                        is_tested = (col, row) in tested_positions
                        if is_tested:
                            fill_color = (0, 200, 0)  # green
                        elif original_char.upper() in {'.', 'X'}:
                            fill_color = (255, 255, 0)  # bright yellow
                        else:
                            fill_color = (200, 0, 200)  # purple
                    elif cu == 'T':
                        if original_char.upper() == 'X':
                            fill_color = (255, 255, 0)
                        else:
                            fill_color = (0, 200, 255)  # cyan-like
                    else:
                        fill_color = (220, 220, 220)

                    # Draw cell rectangle
                    draw.rectangle([x, y, x + cell_size - 1, y + cell_size - 1], fill=fill_color, outline=(0, 0, 0))

                    # Overlay current box states if available (use same overlay colors as GUI)
                    state = box_states.get((col, row))
                    if state and str(state).lower() in {'pass', 'fail', 'ignore'}:
                        # Only overlay when not a yellow category in GUI logic (approximate)
                        if not (cu == 'X' and original_char.upper() in {'.', 'X'}):
                            state_l = str(state).lower()
                            overlay_color = {
                                'pass': (0, 180, 0, 255),
                                'fail': (255, 0, 0, 255),
                                'ignore': (0, 0, 255, 220),
                            }.get(state_l)
                            if overlay_color:
                                # draw overlay inset
                                ol = Image.new('RGBA', (cell_size - 4, cell_size - 4), overlay_color)
                                img.paste(ol, (x + 2, y + 2), ol)
                    elif (col, row) in marked_cells:
                        # Mark visible/T cell locations with a small yellow inset (outline)
                        draw.rectangle([x + 3, y + 3, x + cell_size - 4, y + cell_size - 4], outline=(255, 255, 0))
            
            # Save as PNG with aggressive verification
            viz_path = os.path.join(lot_folder_path, viz_filename)
            
            logging.info(f"ðŸ“Š Saving CMAP visualization to: {viz_path}")
            saved = False
            try:
                # Ensure parent dir exists
                os.makedirs(os.path.dirname(viz_path), exist_ok=True)
                img.save(viz_path, 'PNG')
                saved = os.path.exists(viz_path)
            except Exception as e:
                logging.warning(f"âš ï¸ Primary save failed for {viz_path}: {e}")

            # If primary save failed, attempt fallback to local YOLO_snapshots under APP_DIR
            if not saved:
                try:
                    fallback_base = os.path.join(APP_DIR, 'YOLO_snapshots')
                    control_map = getattr(self, '_wafer_control_map_name', None) or getattr(self, '_wafer_control_map', None) or ''
                    device = getattr(self, '_wafer_device_name', None) or ''
                    lot = getattr(self, '_wafer_lot_name', None) or ''
                    fallback_dir = os.path.join(fallback_base, control_map, device, lot)
                    os.makedirs(fallback_dir, exist_ok=True)
                    fallback_path = os.path.join(fallback_dir, viz_filename)
                    img.save(fallback_path, 'PNG')
                    logging.info(f"ðŸ“Œ Fallback: CMAP visualization saved to local path: {fallback_path}")
                    # Use fallback path for subsequent processing
                    viz_path = fallback_path
                    lot_folder_path = fallback_dir
                    saved = True
                except Exception as e:
                    logging.error(f"âŒ Fallback save also failed: {e}")

            # Also save interactive SVG if requested (use final viz folder)
            if svg_filename and saved:
                try:
                    self._save_cmap_visualization_svg_to_lot(lot_folder_path, grid_data, cell_size, ruler_width, ruler_height, svg_filename=svg_filename)
                except Exception as e:
                    logging.warning(f"âš ï¸ Failed to save CMAP SVG to {lot_folder_path}: {e}")
            
            # VERIFY PNG file was saved
            if os.path.exists(viz_path):
                file_size = os.path.getsize(viz_path)
                logging.info(f"ðŸŽ‰ SUCCESS: {viz_filename} SAVED!")
                logging.info(f"   Path: {viz_path}")
                logging.info(f"   Size: {file_size} bytes")

                # Compute pass/fail counts from the current CMAP visualization state.
                try:
                    if hasattr(self, '_cmap_viz_window') and self._cmap_viz_window and hasattr(self._cmap_viz_window, 'canvas'):
                        green_count, red_count = self._cmap_viz_window.canvas.count_visible_pass_fail()
                    else:
                        # Fallback to box state counts if the visualization window is not open.
                        box_states = box_states or getattr(self, '_displayed_box_states_for_cmap', {}) or {}
                        green_count = sum(1 for s in box_states.values() if str(s).lower() == 'pass')
                        red_count = sum(1 for s in box_states.values() if str(s).lower() == 'fail')
                except Exception:
                    green_count = 0
                    red_count = 0

                # Record summary entry in lot_summary.txt (aggregate per-image and overall totals)
                try:
                    self._record_cmap_save(lot_folder_path, viz_filename, green_count, red_count, 0)
                except Exception as e:
                    logging.warning(f"âš ï¸ Failed to record CMAP save to lot summary: {e}")
            else:
                logging.error(f"âŒ FAILED: {viz_filename} was NOT saved to: {viz_path}")
            
        except Exception as e:
            logging.error(f"âŒ ERROR saving CMAP visualization: {e}")
            import traceback
            logging.error(traceback.format_exc())

    def _get_idc_lot_folder_path(self) -> str | None:
        """Return the current IDC lot folder path if available."""
        try:
            if getattr(self, '_idc_lot_folder_path', None):
                return self._idc_lot_folder_path

            if self._wafer_control_map_name and self._wafer_device_name and self._wafer_lot_name:
                clean_control_map = self._wafer_control_map_name.replace("FET_", "")
                idc_data_root = r"\\myse02nfcifs\ISMF_InkDot\IDC\Data"
                tink_folder = os.path.join(idc_data_root, TINK_ID)
                return os.path.join(tink_folder, clean_control_map, self._wafer_device_name, self._wafer_lot_name)
        except Exception:
            pass
        return None

    def _load_idc_original_cmap_grid(self, control_map_name: str) -> list:
        """Load original CMAP grid rows from the configured Setup_CM path for accurate visualization colors."""
        try:
            if not control_map_name:
                return []
            # strip visual _IDC suffix if present when resolving original CMAP
            cm = str(control_map_name).strip()
            if cm.upper().endswith('_IDC'):
                cm_lookup = cm[:-4]
            else:
                cm_lookup = cm
            cfg_cm = (self.config or {}).get('control_map', {}) if isinstance((self.config or {}).get('control_map', {}), dict) else {}
            ori_root = str(cfg_cm.get('ori_cmap') or r"\\myse01ws2016\Setup_CM").strip()
            ori_root = os.path.normpath(os.path.expandvars(os.path.expanduser(ori_root)))
            original_cmap_path = os.path.join(ori_root, cm_lookup, 'cmap.xml')
            if not os.path.exists(original_cmap_path):
                logging.debug(f"Original CMAP not found at: {original_cmap_path}")
                return []
            import xml.etree.ElementTree as ET
            tree = ET.parse(original_cmap_path)
            root = tree.getroot()
            data_elem = root.find('.//data')
            if data_elem is None:
                return []
            rows = [row_elem.text or "" for row_elem in data_elem.findall('row')]
            logging.info(f"âœ… Loaded original CMAP grid for {control_map_name}: {len(rows)} rows")
            return rows
        except Exception as e:
            logging.debug(f"Failed to load original CMAP grid for {control_map_name}: {e}")
            return []

    def _save_cmap_visualization_svg_to_lot(self, lot_folder_path: str, grid_data: list, cell_size: int, ruler_width: int, ruler_height: int, svg_filename: str = 'cmap_visualization.svg', box_states: dict = None, marked_cells: set = None):
        """Save an interactive SVG representation of the CMAP visualization."""
        try:
            box_states = box_states or {}
            marked_cells = marked_cells or set()
            if not svg_filename:
                return
            svg_path = os.path.join(lot_folder_path, svg_filename)
            num_cols = max(len(row) for row in grid_data) if grid_data else 1
            num_rows = len(grid_data)
            width = ruler_width + (num_cols * cell_size)
            height = ruler_height + (num_rows * cell_size)

            def _svg_color(char: str) -> str:
                return {
                    'X': '#FF0000',
                    'T': '#00FFFF',
                    '.': '#C0C0C0',
                    'x': '#FF0000',
                    't': '#00FFFF',
                }.get(char, '#C8C8C8')

            # Build SVG content
            lines = [
                '<?xml version="1.0" encoding="UTF-8"?>',
                f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
                '  <style>',
                '    .cell { cursor: crosshair; }',
                '    .label { font: 10px sans-serif; fill: black; }',
                '  </style>',
                '  <rect x="0" y="0" width="100%" height="100%" fill="white" />',
            ]

            # Draw rulers
            for col in range(num_cols):
                x = ruler_width + col * cell_size
                lines.append(f'  <text x="{x + 2}" y="12" class="label">{col % 10}</text>')
            for row in range(num_rows):
                y = ruler_height + row * cell_size
                lines.append(f'  <text x="6" y="{y + 12}" class="label">{row % 10}</text>')

            # Draw cells with titles for hover
            for row_idx, row_data in enumerate(grid_data):
                for col_idx, char in enumerate(row_data):
                    x = ruler_width + col_idx * cell_size
                    y = ruler_height + row_idx * cell_size
                    fill_color = _svg_color(char)
                    title = f'X={col_idx} Y={row_idx} {char}'
                    lines.append(
                        f'  <g class="cell">'
                        f'    <rect x="{x}" y="{y}" width="{cell_size}" height="{cell_size}" fill="{fill_color}" stroke="black" />'
                    )
                    state = box_states.get((col_idx, row_idx))
                    if state in {'pass', 'fail', 'ignore'} and char not in {'X', 'T', 'x', 't'}:
                        state_color = {
                            'pass': '#00C800',
                            'fail': '#C80000',
                            'ignore': '#0000C8',
                        }[state]
                        lines.append(
                            f'    <rect x="{x + 2}" y="{y + 2}" width="{cell_size - 4}" height="{cell_size - 4}" fill="{state_color}" stroke="black" />'
                        )
                        title = f'X={col_idx} Y={row_idx} {char} ({state.upper()})'
                    elif (col_idx, row_idx) in marked_cells:
                        lines.append(
                            f'    <rect x="{x + 3}" y="{y + 3}" width="{cell_size - 6}" height="{cell_size - 6}" fill="none" stroke="#FFFF00" stroke-width="2" />'
                        )
                        title = f'X={col_idx} Y={row_idx} {char} (T)'
                    lines.append(f'    <title>{title}</title>')
                    lines.append('  </g>')

            lines.append('</svg>')
            with open(svg_path, 'w', encoding='utf-8') as svg_file:
                svg_file.write('\n'.join(lines))

            if os.path.exists(svg_path):
                file_size = os.path.getsize(svg_path)
                logging.info(f"ðŸŽ‰ SUCCESS: cmap_visualization.svg SAVED!")
                logging.info(f"   Path: {svg_path}")
                logging.info(f"   Size: {file_size} bytes")
            else:
                logging.error(f"âŒ FAILED: cmap_visualization.svg was NOT saved to: {svg_path}")

        except Exception as e:
            logging.error(f"âŒ ERROR saving CMAP visualization SVG: {e}")
            import traceback
            logging.error(traceback.format_exc())

    def _record_cmap_save(self, lot_folder: str, image_filename: str, pass_count: int, fail_count: int, ignored_count: int = 0):
        """Record a saved CMAP visualization entry into lot_summary.txt.

        The file format is simple plain-text listing per-image counts and a
        TOTAL line at the end. Existing entries for the same filename are
        replaced.
        """
        try:
            if not lot_folder:
                return
            os.makedirs(lot_folder, exist_ok=True)
            summary_path = os.path.join(lot_folder, 'lot_summary.txt')

            entries = {}
            # Load existing entries if present
            if os.path.exists(summary_path):
                try:
                    with open(summary_path, 'r', encoding='utf-8') as f:
                        for line in f:
                            line = line.strip()
                            if not line or line.startswith('#'):
                                continue
                            parts = line.split()
                            if len(parts) >= 4:
                                name = parts[0]
                                try:
                                    p = int(parts[1])
                                except Exception:
                                    p = 0
                                try:
                                    fa = int(parts[2])
                                except Exception:
                                    fa = 0
                                try:
                                    ig = int(parts[3])
                                except Exception:
                                    ig = 0
                                entries[name] = (p, fa, ig)
                except Exception:
                    logging.debug('Failed to read existing lot_summary.txt', exc_info=True)

            # Update entry for this image (use basename only)
            name_only = os.path.basename(image_filename)
            entries[name_only] = (int(pass_count or 0), int(fail_count or 0), int(ignored_count or 0))

            # Write back summary
            total_pass = sum(v[0] for v in entries.values())
            total_fail = sum(v[1] for v in entries.values())
            total_ignored = sum(v[2] for v in entries.values())
            total_all = total_pass + total_fail + total_ignored

            with open(summary_path, 'w', encoding='utf-8') as f:
                f.write(f"# LOT SUMMARY for {os.path.basename(lot_folder)}\n")
                f.write('# IMAGE PASS FAIL IGNORED\n')
                for img in sorted(entries.keys()):
                    p, fa, ig = entries[img]
                    f.write(f"{img} {p} {fa} {ig}\n")
                f.write('\n')
                f.write(f"# TOTAL PASS={total_pass} FAIL={total_fail} IGNORED={total_ignored} TOTAL={total_all}\n")
        except Exception:
            logging.exception('Failed to update lot_summary.txt')

    def _create_worker(self):
        self._destroy_worker()
        if getattr(self, "detector", None) is None:
            return
        self.worker_thread = QtCore.QThread(self)
        self.worker = DetectionWorker(self.detector)
        self.worker.moveToThread(self.worker_thread)
        self.worker_thread.start()
        self.worker.result_ready.connect(self._on_worker_result)
        self.worker.idle.connect(self._on_worker_idle)
        self.worker_busy = False
        self._worker_invoke = lambda frame, var: QtCore.QMetaObject.invokeMethod(
            self.worker,
            "run_once",
            QtCore.Qt.QueuedConnection,
            QtCore.Q_ARG(object, frame),
            QtCore.Q_ARG(float, float(var))
        )

    def _destroy_worker(self):
        self.worker_busy = False
        if self.worker_thread is not None:
            try:
                self.worker_thread.quit()
                self.worker_thread.wait(1000)
            except Exception:
                pass
        self.worker_thread = None
        self.worker = None

    def get_blur_threshold(self) -> float:
        """Return the current blur threshold from the UI control."""
        if hasattr(self, 'blur_spin'):
            try:
                return float(self.blur_spin.value())
            except Exception:
                return 0.0
        return 0.0

    def _enqueue_detection(self, frame, variance, frame_id=None):
        if self.worker is None or self.worker_busy or self.detector is None:
            logging.debug(f"[_enqueue_detection] SKIPPED: worker={self.worker is not None}, busy={self.worker_busy}, detector={self.detector is not None}")
            return

        logging.debug("[_enqueue_detection] ENQUEUEING frame")
        self.worker_busy = True

        logging.info(
            "[DETECT] Enqueue frame | frame_id=%s",
            frame_id
        )

        self.detector.set_thresholds(
            conf_threshold=float(self.conf_spin.value()),
            area_threshold=float(self.area_spin.value()),
            blur_threshold=float(self.blur_spin.value())
        )

        self._worker_invoke(frame.copy(), variance)

    def _ensure_thumbs_visible(self):
        if getattr(self, 'thumbs', None) is None:
            return
        if not self.thumbs.isVisible():
            self.thumbs.setVisible(True)
            if hasattr(self, 'images_btn'):
                self.images_btn.blockSignals(True)
                self.images_btn.setChecked(True)
                self.images_btn.setText("Back")
                self.images_btn.blockSignals(False)

    def _add_thumb(self, img, label):
        self._ensure_thumbs_visible()
        self.thumbs.add_thumbnail(img, label)

    def _draw_centered_grid(self, img, ref1_box):
        try:
            self._draw_centered_grid_OLD(img, ref1_box)
        except Exception as e:
            logging.debug(f"Failed to draw centered grid: {e}")

    def _draw_centered_grid_OLD(self, img, ref1_box):
        # DEPRECATED: No longer used. Grid generation moved to _draw_idc_grid for IDC mode.
        # Keeping for reference only.
        # Draw a tiled grid across the full image using Ref1 as the cell size.
        # Also store the computed cells in `self._last_grid_cells` for other uses.
        try:
            if img is None or ref1_box is None:
                return

            # If the user explicitly selected only 1 or 2 reference boxes,
            # avoid generating a full centered grid here (deprecated path).
            sel_count = getattr(self, '_selected_ref_count', None)
            if sel_count is None and hasattr(self, 'main_window'):
                sel_count = getattr(self.main_window, '_selected_ref_count', None)
            if isinstance(sel_count, int) and sel_count in (1, 2):
                logging.debug(f"Skipping deprecated centered grid: selected_ref_count={sel_count}")
                return

            H, W = img.shape[:2]
            x1, y1, x2, y2 = map(float, ref1_box)

            cell_w = max(1, int(round(x2 - x1)))
            cell_h = max(1, int(round(y2 - y1)))

            # Reference center
            cx = (x1 + x2) / 2.0
            cy = (y1 + y2) / 2.0

            # Choose an origin so that one cell is centered on the reference center.
            kx = int(math.floor(cx / float(cell_w))) if cell_w else 0
            ky = int(math.floor(cy / float(cell_h))) if cell_h else 0

            x0 = int(round(cx - (cell_w / 2.0) - kx * cell_w))
            y0 = int(round(cy - (cell_h / 2.0) - ky * cell_h))

            cells = []

            # Iterate columns and rows to cover full image area
            x = x0
            # Move left until the cell starts beyond the left edge
            while x + cell_w > 0:
                x -= cell_w
            # Step forward to first cell starting <=0
            while x + cell_w <= 0:
                x += cell_w

            col = 0
            while x < W:
                y = y0
                # move up
                while y + cell_h > 0:
                    y -= cell_h
                while y + cell_h <= 0:
                    y += cell_h

                row = 0
                while y < H:
                    x1c = int(round(x))
                    y1c = int(round(y))
                    x2c = int(round(x + cell_w))
                    y2c = int(round(y + cell_h))

                    # Clip to image bounds
                    rx1 = max(0, x1c)
                    ry1 = max(0, y1c)
                    rx2 = min(W, x2c)
                    ry2 = min(H, y2c)

                    # Only include full cells that completely fit inside the image.
                    if x1c >= 0 and y1c >= 0 and x2c <= W and y2c <= H and (x2c - x1c) > 0 and (y2c - y1c) > 0:
                        cells.append((x1c, y1c, x2c, y2c))

                    y += cell_h
                    row += 1

                x += cell_w
                col += 1

            # Save computed grid for later reference
            try:
                self._last_grid_cells = cells
            except Exception:
                pass

            # If the computed grid is too small to meaningfully tile the image
            # (e.g. fewer than 4 cells), skip drawing - grid cannot follow ref size.
            if len(cells) < 4:
                try:
                    self._last_grid_cells = []
                except Exception:
                    pass
                return

            # Draw visible ref-style rectangles for the Die Count grid.
            default_color = (255, 0, 0)      # blue for initial grid cells after the yellow ref is drawn
            pass_color = (0, 180, 0)         # green (BGR)
            # For coverage below threshold, use BLUE (BGR=(255,0,0)) instead of red
            fail_color = (255, 0, 0)         # blue (BGR) for low-coverage / missing
            ignore_color = (255, 0, 0)       # blue (BGR) for ignored cells below the coverage min
            # Match the grid line thickness to the Ref1 box thickness.
            thickness = max(1, int(getattr(self, 'BOX_THICK', 1)))

            # Prepare grayscale source BEFORE drawing so per-cell stats use
            # the current image content (not setup values, not drawn overlays).
            if len(img.shape) == 3:
                measure_gray = cv2.cvtColor(img.copy(), cv2.COLOR_BGR2GRAY)
            else:
                measure_gray = img.copy()

            # Selected intensity range (0=white, 100=black) converted to pixel range.
            intensity_min = int(getattr(self, '_range_slider_min', GREYSCALE_INTENSITY_MIN_DEFAULT))
            intensity_max = int(getattr(self, '_range_slider_max', GREYSCALE_INTENSITY_MAX_DEFAULT))
            selected_min_px = max(0, int(255 * (1 - intensity_max / 100.0)))
            selected_max_px = min(255, int(255 * (1 - intensity_min / 100.0)))
            
            # Get greyscale results for Die Count mode (if available)
            greyscale_results = getattr(self, '_die_count_greyscale_results', {})

            # Populate CMAP canvas greyscale values for all generated boxes
            try:
                cols = len(set([bx for bx, _, _, _ in cells])) if cells else 0
                # Ensure the CMAP canvas updates with latest frame-derived values
                if cols > 0:
                    # This will clear and set `canvas.greyscale_values` when a live canvas exists
                    try:
                        self._populate_generated_cmap_box_values(cells, cols, greyscale_results, measure_gray, selected_min_px, selected_max_px)
                    except Exception:
                        logging.debug('Failed to populate CMAP canvas during live grid draw', exc_info=True)
            except Exception:
                logging.debug('Error preparing CMAP population during grid draw', exc_info=True)
            inspection_result_states = getattr(self, '_die_count_inspection_result_states', {})
            pass_count = 0
            fail_count = 0
            ignored_count = 0
            
            for idx, (ax1, ay1, ax2, ay2) in enumerate(cells):
                cell_color = default_color
                coverage = None
                cell_state = None
                if idx in greyscale_results:
                    cell_state, coverage = greyscale_results[idx]
                    min_thresh = float(getattr(self, '_coverage_range_min', 0.0))
                    max_thresh = float(getattr(self, '_coverage_range_max', 0.0))
                    if coverage is None:
                        coverage = 0.0

                    state = classify_greyscale_coverage_state(coverage, min_thresh, max_thresh)
                    if state == 'missing':
                        # Treat 'missing' as IGNORE (blue) per new IDC rules
                        cell_color = ignore_color
                        thickness_cell = thickness
                        ignored_count += 1
                    elif state == 'pass':
                        cell_color = pass_color
                        thickness_cell = thickness
                        pass_count += 1
                    else:
                        cell_color = ignore_color
                        thickness_cell = thickness
                        ignored_count += 1
                else:
                    # If there is no stored greyscale result for this box, derive it from current ROI
                    coverage = 0.0
                    try:
                        roi = measure_gray[int(ay1):int(ay2), int(ax1):int(ax2)]
                        if roi.size > 0:
                            matching = np.sum((roi >= selected_min_px) & (roi <= selected_max_px))
                            coverage = (float(matching) / float(roi.size)) * 100.0
                    except Exception:
                        coverage = 0.0

                    min_thresh = float(getattr(self, '_coverage_range_min', 0.0))
                    max_thresh = float(getattr(self, '_coverage_range_max', 0.0))
                    state = classify_greyscale_coverage_state(coverage, min_thresh, max_thresh)
                    if state == 'missing':
                        # Treat 'missing' as IGNORE (blue) per new IDC rules
                        cell_color = ignore_color
                        thickness_cell = thickness
                        ignored_count += 1
                    elif state == 'pass':
                        cell_color = pass_color
                        thickness_cell = thickness
                        pass_count += 1
                    else:
                        cell_color = ignore_color
                        thickness_cell = thickness
                        ignored_count += 1

                cv2.rectangle(
                    img,
                    (int(ax1), int(ay1)),
                    (int(ax2) - 1, int(ay2) - 1),
                    cell_color,
                    thickness_cell,
                    cv2.LINE_AA,
                )

                # Keep the live Die Count overlay lightweight by only drawing
                # per-cell greyscale text when explicitly enabled.
                if getattr(self, '_show_die_count_cell_stats', False):
                    try:
                        roi = measure_gray[int(ay1):int(ay2), int(ax1):int(ax2)]
                        if roi.size > 0:
                            p5, p95 = np.percentile(roi, [5, 95])
                            pct_a = (1.0 - (float(p5) / 255.0)) * 100.0
                            pct_b = (1.0 - (float(p95) / 255.0)) * 100.0
                            rng_min = int(round(min(pct_a, pct_b)))
                            rng_max = int(round(max(pct_a, pct_b)))

                            if coverage is None:
                                matching = np.sum((roi >= selected_min_px) & (roi <= selected_max_px))
                                coverage = (float(matching) / float(roi.size)) * 100.0

                            blue_text = f"{{{rng_min}-{rng_max}}}"
                            red_text = f" {float(coverage):.1f}%"

                            cell_h = max(1, int(ay2) - int(ay1))
                            font = cv2.FONT_HERSHEY_SIMPLEX
                            font_scale = max(0.24, min(0.38, cell_h / 140.0))
                            text_thick = 1

                            (bw, bh), _ = cv2.getTextSize(blue_text, font, font_scale, text_thick)
                            (rw, rh), _ = cv2.getTextSize(red_text, font, font_scale, text_thick)
                            tw = bw + rw + 6
                            th = max(bh, rh)

                            tx = int(ax1) + 4
                            ty = int(ay1) + th + 6

                            # Keep text block inside cell bounds.
                            max_tx = int(ax2) - tw - 3
                            if tx > max_tx:
                                tx = max(int(ax1) + 1, max_tx)
                            if ty > int(ay2) - 3:
                                ty = max(int(ay1) + th + 1, int(ay2) - 3)

                            cv2.putText(img, blue_text, (tx, ty), font, font_scale, (255, 0, 0), text_thick, cv2.LINE_AA)
                            cv2.putText(img, red_text, (tx + bw + 4, ty), font, font_scale, (255, 0, 0), text_thick, cv2.LINE_AA)
                    except Exception:
                        logging.debug("Failed to draw die-count cell greyscale stats", exc_info=True)

            # Store and display per-frame pass/fail totals for Die Count grid cells.
            try:
                self._last_die_count_pass_boxes = int(pass_count)
                self._last_die_count_fail_boxes = int(fail_count)
                # Store ignored count as well so summaries can reflect overlay
                try:
                    self._last_die_count_ignored_boxes = int(ignored_count)
                except Exception:
                    self._last_die_count_ignored_boxes = 0
            except Exception:
                pass

            # Draw PASS/FAIL/IGN overlay only for IDC (Die Count) mode
            current_mode = str(getattr(self, '_current_inspection_mode', 'IDI') or 'IDI').strip()
            if current_mode == 'Die Count':
                self._draw_die_count_totals_overlay(img, pass_count, fail_count, ignored_count, getattr(self, '_inspection_pos', '') or '')

        except Exception:
            logging.exception("Failed to draw centered grid from Ref1")

    def _should_use_generated_cmap_for_live_overlay(self) -> bool:
        """Return whether the live Die Count overlay should consume the generated CMAP file."""
        return bool(getattr(self, '_idc_use_generated_cmap_for_live_overlay', False))

    def _load_idc_cmap_active_cells(self, cmap_path, cols, rows):
        """Load the generated IDC cmap and return active X cell coordinates."""
        if not self._should_use_generated_cmap_for_live_overlay():
            return None
        if not cmap_path or not os.path.exists(cmap_path) or cols <= 0 or rows <= 0:
            return None

        try:
            tree = ET.parse(cmap_path)
            root = tree.getroot()
            data = root.find(".//data")
            if data is None:
                return None

            row_elems = data.findall("row")
            row_step = max(1, rows)
            active_cells = set()
            block_step = max(1, cols)

            for box_row in range(rows):
                row_index = box_row * row_step
                if row_index >= len(row_elems):
                    break

                txt = (row_elems[row_index].text or "").strip()
                if not txt:
                    continue

                for char_index in range(0, len(txt), block_step):
                    if txt[char_index].upper() == 'X':
                        col_index = char_index // block_step
                        if 0 <= col_index < cols:
                            active_cells.add((box_row, col_index))

            return active_cells if active_cells else None
        except Exception:
            logging.exception('Failed to load IDC cmap active cells')
            return None

    def _load_idc_cmap_matrix(self, cmap_path):
        """Load the generated IDC cmap.xml into a 2D character matrix."""
        if not cmap_path or not os.path.exists(cmap_path):
            return None
        try:
            tree = ET.parse(cmap_path)
            root = tree.getroot()
            data = root.find('.//data')
            if data is None:
                return None
            matrix = []
            for row_elem in data.findall('row'):
                row_text = row_elem.text or ''
                matrix.append(list(row_text.strip()))
            return matrix if matrix else None
        except Exception:
            logging.exception('Failed to load IDC cmap matrix')
            return None

    def _load_idc_cmap_original_matrix(self, control_map_name):
        """Load the original control map cmap.xml matrix for X-origin comparison."""
        if not control_map_name:
            return None
        try:
            cfg_cm = (self.config or {}).get('control_map', {}) if isinstance((self.config or {}).get('control_map', {}), dict) else {}
            ori_root = str(cfg_cm.get('ori_cmap') or r"\\myse01ws2016\Setup_CM").strip()
            ori_root = os.path.normpath(os.path.expandvars(os.path.expanduser(ori_root)))
            input_path = os.path.join(ori_root, control_map_name, 'cmap.xml')
            return self._load_idc_cmap_matrix(input_path)
        except Exception:
            logging.exception('Failed to load original IDC cmap matrix')
            return None

    def _get_idc_cmap_inspection_hide_cells(self, cmap_path, cols, rows, selected_cell, control_map_name=None):
        """Determine which IDC boxes should be hidden for the selected inspection POS."""
        if selected_cell is None or cols <= 0 or rows <= 0:
            return None
        matrix = self._load_idc_cmap_matrix(cmap_path)
        if not matrix:
            return None

        orig_matrix = self._load_idc_cmap_original_matrix(control_map_name) if control_map_name else None
        map_height = len(matrix)
        map_width = len(matrix[0]) if map_height > 0 else 0
        sel_col, sel_row = selected_cell
        if sel_row < 0 or sel_col < 0 or sel_row >= map_height or sel_col >= map_width:
            return None

        # Determine a mapping from cmap char coordinates to displayed IDC box coordinates.
        block_w = map_width // cols if cols > 0 else 1
        block_h = map_height // rows if rows > 0 else 1
        block_w = max(1, block_w)
        block_h = max(1, block_h)

        hide_cells = set()
        for dy in range(rows):
            for dx in range(cols):
                matrix_r = sel_row + dy
                matrix_c = sel_col + dx
                if matrix_r >= map_height or matrix_c >= len(matrix[matrix_r]):
                    continue
                char = matrix[matrix_r][matrix_c].upper()
                if char == 'T':
                    continue
                if char not in {'X', '.'}:
                    continue
                if char == 'X' and orig_matrix is not None:
                    if matrix_r < len(orig_matrix) and matrix_c < len(orig_matrix[matrix_r]):
                        if orig_matrix[matrix_r][matrix_c].upper() == 'T':
                            continue
                box_col = min(cols - 1, matrix_c // block_w)
                box_row = min(rows - 1, matrix_r // block_h)
                hide_cells.add((box_col, box_row))

        return hide_cells if hide_cells else None

    def _parse_inspection_pos(self, pos_str):
        """Parse an inspection POS string like X2Y-4 into a zero-based grid coordinate."""
        if not pos_str:
            return None

        match = re.match(r'^X(-?\d+)Y(-?\d+)$', pos_str.strip(), re.IGNORECASE)
        if not match:
            return None

        try:
            col = int(match.group(1))
            row = int(match.group(2))
        except ValueError:
            return None

        if col < 0 or row < 0:
            return None

        return col, row

    def _draw_idc_grid(self, img, ref1_box, ref2_box, ref3_box, draw_stats: bool = False):
        """Generate and draw boxes based on 3 reference boxes in IDC mode with greyscale analysis.
        
        Box generation logic:
        - Box SIZE: Uses Ref1 dimensions (width and height)
        - Horizontal SPACING: Distance from right edge of Ref1 to left edge of Ref2
        - Vertical SPACING: Distance from bottom edge of Ref1 to top edge of Ref3
        - Tiles boxes across entire frame using these dimensions and spacings
        - Applies greyscale intensity and coverage analysis to each box
        """
        try:
            if img is None or not all([ref1_box, ref2_box, ref3_box]):
                logging.warning("IDC grid: Missing one or more reference boxes")
                self._update_idc_die_count_label()
                return

            H, W = img.shape[:2]

            # Extract reference box coordinates
            r1x1, r1y1, r1x2, r1y2 = map(float, ref1_box)
            r2x1, r2y1, r2x2, r2y2 = map(float, ref2_box)
            r3x1, r3y1, r3x2, r3y2 = map(float, ref3_box)

            # Box template dimensions from Ref1
            box_width = max(1.0, r1x2 - r1x1)
            box_height = max(1.0, r1y2 - r1y1)

            # Compute the horizontal and vertical steps from the reference positions.
            # Horizontal SPACING: gap between the right edge of Ref1 and left edge of Ref2.
            # Vertical SPACING: gap between the bottom edge of Ref1 and top edge of Ref3.
            raw_x_gap = r2x1 - r1x2
            raw_y_gap = r3y1 - r1y2

            # Avoid spamming identical warnings every frame. Only warn when the
            # measured raw gap changes noticeably from the last frame.
            prev_x = getattr(self, '_last_idc_raw_x_gap', None)
            prev_y = getattr(self, '_last_idc_raw_y_gap', None)
            _gap_change_thresh = 0.5

            if raw_x_gap < 0.0:
                x_step = box_width
                # Negative gaps are often a normal fallback case when the selected
                # references are not perfectly aligned; warn only for materially
                # large or changing gaps, not for every redraw cycle.
                gap_is_significant = abs(raw_x_gap) > 25.0
                if gap_is_significant and (prev_x is None or abs(raw_x_gap - prev_x) > _gap_change_thresh):
                    logging.warning(
                        f"IDC refs horizontally invalid (raw_x_gap={raw_x_gap:.1f}), using box_width={box_width:.1f}"
                    )
            else:
                x_step = box_width + raw_x_gap

            if raw_y_gap < 0.0:
                y_step = box_height
                gap_is_significant = abs(raw_y_gap) > 25.0
                if gap_is_significant and (prev_y is None or abs(raw_y_gap - prev_y) > _gap_change_thresh):
                    logging.warning(
                        f"IDC refs vertically invalid (raw_y_gap={raw_y_gap:.1f}), using box_height={box_height:.1f}"
                    )
            else:
                y_step = box_height + raw_y_gap

            # Save last observed gaps for change detection in subsequent frames.
            try:
                self._last_idc_raw_x_gap = float(raw_x_gap)
                self._last_idc_raw_y_gap = float(raw_y_gap)
            except Exception:
                # Non-critical: ignore failures to store historical values.
                pass

            logging.debug(
                f"IDC boxes: size={box_width:.1f}Ã—{box_height:.1f}, x_step={x_step:.1f}, y_step={y_step:.1f}, raw_x_gap={raw_x_gap:.1f}, raw_y_gap={raw_y_gap:.1f}"
            )

            # Show the real box size and the gap between boxes on the live video.
            gap_x = max(0.0, x_step - box_width)
            gap_y = max(0.0, y_step - box_height)
            overlay_text = f"Box={int(round(box_width))}x{int(round(box_height))}  GapX={int(round(gap_x))}  GapY={int(round(gap_y))}"
            cv2.putText(
                img,
                overlay_text,
                (12, 24),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.45,
                (255, 255, 255),
                1,
                cv2.LINE_AA,
            )

            # Generate boxes tiling across the frame
            boxes = []

            # If the user selected only 1 or 2 reference boxes, avoid generating
            # a full tiled grid (which can produce many small cells when Ref1
            # is small). Instead, only create the top-row inspection boxes at the
            # expected column positions (X0Y0, X1Y0).
            sel_count = getattr(self, '_selected_ref_count', None)
            if sel_count is None and hasattr(self, 'main_window'):
                sel_count = getattr(self.main_window, '_selected_ref_count', None)

            if isinstance(sel_count, int) and sel_count in (1, 2):
                # Only generate top-row boxes (row 0) up to sel_count columns.
                for col_idx in range(sel_count):
                    x = r1x1 + col_idx * x_step
                    y = r1y1
                    if x + box_width <= W and y + box_height <= H and x >= 0 and y >= 0:
                        box = (int(round(x)), int(round(y)), int(round(x + box_width)), int(round(y + box_height)))
                        if self._is_box_in_roi(box):
                            boxes.append(box)
                logging.debug(f"Generated {len(boxes)} top-row inspection boxes for selected_ref_count={sel_count}")
            else:
                y = r1y1
                while y + box_height <= H:
                    x = r1x1
                    while x + box_width <= W:
                        box = (int(round(x)), int(round(y)), int(round(x + box_width)), int(round(y + box_height)))
                        if self._is_box_in_roi(box):
                            boxes.append(box)
                        x += x_step
                    y += y_step
            # If the user selected to draw only 1 or 2 reference boxes, restrict
            # the generated inspection boxes to the first N boxes on the top row
            # (X0Y0, X1Y0). When selection is 3 or None, keep the full grid.
            try:
                sel_count = getattr(self, '_selected_ref_count', None)
                if sel_count is None and hasattr(self, 'main_window'):
                    sel_count = getattr(self.main_window, '_selected_ref_count', None)
                if isinstance(sel_count, int) and sel_count in (1, 2):
                    # Determine number of columns in full grid
                    full_cols = len(set([bx for bx, _, _, _ in boxes])) if boxes else 0
                    if full_cols <= 0:
                        logging.debug('IDC grid: no full columns detected when applying selected_ref_count filter')
                    else:
                        filtered = []
                        for idx, box in enumerate(boxes):
                            row_idx = idx // full_cols
                            col_idx = idx % full_cols
                            # Keep only top-row boxes whose column index is < sel_count
                            if row_idx == 0 and col_idx < sel_count:
                                filtered.append(box)
                        boxes = filtered
                        logging.info(f"Applied selected_ref_count={sel_count}: reduced generated boxes to {len(boxes)} top-row boxes")
            except Exception:
                logging.exception('Failed to apply selected_ref_count filtering to IDC grid')

            # Final safety filter: a generated box must be fully inside the ROI.
            boxes = [box for box in boxes if self._is_box_in_roi(box)]
            if len(boxes) < 1:
                logging.warning("IDC grid: Generated no boxes inside the ROI, skipping draw")
                return

            # Prepare grayscale source for intensity/coverage analysis
            if len(img.shape) == 3:
                measure_gray = cv2.cvtColor(img.copy(), cv2.COLOR_BGR2GRAY)
            else:
                measure_gray = img.copy()

            # Selected intensity range (0=white, 100=black) converted to pixel range
            intensity_min = int(getattr(self, '_range_slider_min', GREYSCALE_INTENSITY_MIN_DEFAULT))
            intensity_max = int(getattr(self, '_range_slider_max', GREYSCALE_INTENSITY_MAX_DEFAULT))
            selected_min_px = max(0, int(255 * (1 - intensity_max / 100.0)))
            selected_max_px = min(255, int(255 * (1 - intensity_min / 100.0)))
            
            # Get greyscale results for Die Count mode (if available)
            greyscale_results = getattr(self, '_die_count_greyscale_results', {})
            inspection_result_states = getattr(self, '_die_count_inspection_result_states', {})
            
            cols = len(set([bx for bx, _, _, _ in boxes]))
            rows = len(set([by for _, by, _, _ in boxes]))
            active_cells = self._load_idc_cmap_active_cells(
                getattr(self, '_idc_cmap_generated_path', None),
                cols,
                rows,
            )
            selected_cell = self._parse_inspection_pos(getattr(self, '_inspection_pos', '') or '')
            # No hide/unhide logic: always show every IDC box.
            hide_cells = set()

            if active_cells is not None:
                logging.debug(
                    f"IDC grid: generated cmap has {len(active_cells)} active cells of {cols * rows}, but full grid will remain visible"
                )

            # Draw the generated boxes with greyscale analysis
            default_color = (255, 0, 0)      # Blue for boxes
            pass_color = (0, 180, 0)         # Green for passing boxes
            # Use BLUE (BGR=(255,0,0)) for low-coverage / missing boxes instead of RED
            fail_color = (255, 0, 0)         # Blue for failing/low-coverage boxes
            ignore_color = (255, 0, 0)       # Blue for ignored boxes (coverage too low)
            highlight_color = (0, 255, 255)  # Yellow highlight for selected POS
            thickness = max(1, int(getattr(self, 'BOX_THICK', 1)))

            pass_count = 0
            fail_count = 0
            ignored_count = 0
            drawn_boxes = 0
            displayed_box_coords = set()  # Track which boxes are actually displayed on video
            displayed_box_states = {}  # Track current video box results for CMAP coloring

            for idx, (ax1, ay1, ax2, ay2) in enumerate(boxes):
                row_idx = idx // cols
                col_idx = idx % cols

                if hide_cells is not None and (col_idx, row_idx) in hide_cells:
                    continue

                # Always draw the full box grid, even after generating the cmap file.
                drawn_boxes += 1
                
                # Track this box's grid coordinate as displayed
                displayed_box_coords.add((col_idx, row_idx))
                cell_color = default_color
                coverage = None
                cell_state = None
                box_state = 'ignore'

                if idx in greyscale_results:
                    cell_state, coverage = greyscale_results[idx]
                    min_thresh = float(getattr(self, '_coverage_range_min', 0.0))
                    max_thresh = float(getattr(self, '_coverage_range_max', 0.0))
                    if coverage is None:
                        coverage = 0.0

                    state = classify_greyscale_coverage_state(coverage, min_thresh, max_thresh)
                    if state == 'missing':
                        # Treat missing as IGNORE (blue)
                        cell_color = ignore_color
                        ignored_count += 1
                        box_state = 'ignore'
                    elif state == 'pass':
                        cell_color = pass_color
                        pass_count += 1
                        box_state = 'pass'
                    else:
                        cell_color = ignore_color
                        ignored_count += 1
                        box_state = 'ignore'
                else:
                    # If no greyscale result exists for this box, fallback to direct ROI coverage.
                    coverage = 0.0
                    try:
                        roi = measure_gray[ay1:ay2, ax1:ax2]
                        if roi.size > 0:
                            matching = np.sum((roi >= selected_min_px) & (roi <= selected_max_px))
                            coverage = (float(matching) / float(roi.size)) * 100.0
                    except Exception:
                        coverage = 0.0

                    min_thresh = float(getattr(self, '_coverage_range_min', 0.0))
                    max_thresh = float(getattr(self, '_coverage_range_max', 0.0))
                    state = classify_greyscale_coverage_state(coverage, min_thresh, max_thresh)
                    if state == 'missing':
                        # Treat missing as IGNORE (blue)
                        cell_color = ignore_color
                        ignored_count += 1
                        box_state = 'ignore'
                    elif state == 'pass':
                        cell_color = pass_color
                        pass_count += 1
                        box_state = 'pass'
                    else:
                        cell_color = ignore_color
                        ignored_count += 1
                        box_state = 'ignore'

                displayed_box_states[(col_idx, row_idx)] = box_state
                cv2.rectangle(img, (ax1, ay1), (ax2 - 1, ay2 - 1), cell_color, thickness, cv2.LINE_AA)

                # Show every box's absolute XY in yellow using the top-left cell origin.
                # Example: X24Y0, X25Y0, X24Y1, etc.
                x_label = f"X{col_idx}Y{row_idx}"
                if self._current_insp_location:
                    insp_pos = self._parse_inspection_pos(self._current_insp_location)
                    if insp_pos:
                        start_col, start_row = insp_pos
                        x_label = f"X{start_col + col_idx}Y{start_row + row_idx}"

                font = cv2.FONT_HERSHEY_SIMPLEX
                font_scale = max(0.24, min(0.42, (ay2 - ay1) / 120.0))
                text_thick = 1
                (text_w, text_h), _ = cv2.getTextSize(x_label, font, font_scale, text_thick)
                text_x = max(ax1 + 2, min(ax2 - text_w - 2, ax1 + 2))
                text_y = max(ay1 + text_h + 2, min(ay2 - 2, ay1 + text_h + 2))
                cv2.rectangle(
                    img,
                    (text_x - 2, max(0, text_y - text_h - 2)),
                    (text_x + text_w + 2, min(img.shape[0] - 1, text_y + 2)),
                    (0, 0, 0),
                    -1,
                )
                cv2.putText(img, x_label, (text_x, text_y), font, font_scale, (0, 255, 255), text_thick, cv2.LINE_AA)

                if selected_cell == (col_idx, row_idx):
                    cv2.rectangle(
                        img,
                        (ax1, ay1),
                        (ax2 - 1, ay2 - 1),
                        highlight_color,
                        max(2, thickness + 1),
                        cv2.LINE_AA,
                    )
                
                # Draw per-box greyscale stats when enabled.
                show_stats = getattr(self, '_show_die_count_cell_stats', False) or draw_stats
                if show_stats:
                    try:
                        roi = measure_gray[ay1:ay2, ax1:ax2]
                        if roi.size > 0:
                            p5, p95 = np.percentile(roi, [5, 95])
                            pct_a = (1.0 - (float(p5) / 255.0)) * 100.0
                            pct_b = (1.0 - (float(p95) / 255.0)) * 100.0
                            rng_min = int(round(min(pct_a, pct_b)))
                            rng_max = int(round(max(pct_a, pct_b)))

                            if coverage is None:
                                matching = np.sum((roi >= selected_min_px) & (roi <= selected_max_px))
                                coverage = (float(matching) / float(roi.size)) * 100.0

                            blue_text = f"{{{rng_min}-{rng_max}}}"
                            red_text = f" {float(coverage):.1f}%"

                            cell_h = max(1, ay2 - ay1)
                            font = cv2.FONT_HERSHEY_SIMPLEX
                            font_scale = max(0.24, min(0.38, cell_h / 140.0))
                            text_thick = 1

                            (bw, bh), _ = cv2.getTextSize(blue_text, font, font_scale, text_thick)
                            (rw, rh), _ = cv2.getTextSize(red_text, font, font_scale, text_thick)
                            tw = bw + rw + 6
                            th = max(bh, rh)

                            tx = ax1 + 4
                            ty = ay1 + th + 6
                            max_tx = ax2 - tw - 3
                            if tx > max_tx:
                                tx = max(ax1 + 1, max_tx)
                            if ty > ay2 - 3:
                                ty = max(ay1 + th + 1, ay2 - 3)

                            cv2.putText(img, blue_text, (tx, ty), font, font_scale, (255, 0, 0), text_thick, cv2.LINE_AA)
                            cv2.putText(img, red_text, (tx + bw + 4, ty), font, font_scale, (255, 0, 0), text_thick, cv2.LINE_AA)
                    except Exception:
                        logging.debug("Failed to draw die-count cell greyscale stats", exc_info=True)

            self._last_displayed_box_states = dict(displayed_box_states)
            self._populate_generated_cmap_box_values(boxes, cols, greyscale_results, measure_gray, selected_min_px, selected_max_px)
            logging.debug(
                f"IDC grid: Drew {drawn_boxes} boxes (pass={pass_count}, fail={fail_count}, ignored={ignored_count})"
            )
            
            # ===== CONVERT DISPLAYED BOX COORDINATES TO CMAP FORMAT FOR 'T' MARKING =====
            # Convert grid coordinates to absolute CMAP coordinates based on inspection location
            displayed_cmap_coords = set()
            if self._current_insp_location and displayed_box_coords:
                try:
                    if not self._should_use_generated_cmap_for_live_overlay():
                        logging.debug('Skipping CMAP-linked box-state sync for live Die Count overlay')
                        self._displayed_boxes_for_cmap = set()
                        self._displayed_box_states_for_cmap.clear()
                        self._accumulated_insp_marks.clear()
                        return

                    insp_pos = self._parse_inspection_pos(self._current_insp_location)
                    if insp_pos:
                        start_col, start_row = insp_pos
                        for grid_col, grid_row in displayed_box_coords:
                            # Convert from grid-relative to absolute CMAP coordinates
                            cmap_col = start_col + grid_col
                            cmap_row = start_row + grid_row
                            displayed_cmap_coords.add((cmap_col, cmap_row))
                        
                        logging.info(f"ðŸ“ Displayed boxes in CMAP coords: {displayed_cmap_coords}")
                        # Store for CMAP visualization (only these boxes get 'T')
                        self._displayed_boxes_for_cmap = displayed_cmap_coords
                        new_displayed_box_states = {
                            (start_col + col, start_row + row): displayed_box_states[(col, row)]
                            for (col, row) in displayed_box_states
                            if self._is_cmap_cell_live(start_col + col, start_row + row)
                        }
                        self._displayed_box_states_for_cmap.update(new_displayed_box_states)
                        logging.info(
                            f"ðŸ“Š Updated IDC result states for CMAP visualization: {len(new_displayed_box_states)} new, total {len(self._displayed_box_states_for_cmap)}"
                        )
                        try:
                            source_cmap = getattr(self, '_idc_cmap_source_path', None)
                            if not source_cmap:
                                source_cmap = getattr(self, '_idc_cmap_generated_path', None)
                            if source_cmap and os.path.exists(source_cmap):
                                pass
                        except Exception as e:
                            logging.debug(f"Could not refresh CMAP visualization state: {e}")
                        if hasattr(self, '_cmap_viz_window') and self._cmap_viz_window is not None and hasattr(self._cmap_viz_window, 'canvas'):
                            try:
                                self._cmap_viz_window.canvas.set_inspection_box_states(new_displayed_box_states)
                            except Exception as e:
                                logging.debug(f"Could not push IDC box states to open CMAP canvas: {e}")
                        
                        # IMPORTANT: Filter to ONLY LIVE cells before accumulating
                        # Dead zones (grey cells) should NOT get marked
                        live_coords = set()
                        for col, row in displayed_cmap_coords:
                            if self._is_cmap_cell_live(col, row):
                                live_coords.add((col, row))
                            else:
                                logging.debug(f"ðŸš« Filtered out mark at ({col},{row}) - grey dead zone")
                        
                        if len(live_coords) < len(displayed_cmap_coords):
                            logging.info(f"ðŸ” Filtered: {len(displayed_cmap_coords)} boxes â†’ {len(live_coords)} live cells")
                        
                        # Accumulate ONLY live marks to persistent storage
                        self._accumulated_insp_marks.update(live_coords)
                        logging.info(f"ðŸ’¾ Accumulated {len(self._accumulated_insp_marks)} total LIVE marks")
                        
                except Exception as e:
                    logging.debug(f"Could not convert displayed boxes to CMAP coords: {e}")
            
            # Save per-frame counts so summaries can match the overlay
            try:
                self._last_die_count_pass_boxes = int(pass_count)
            except Exception:
                self._last_die_count_pass_boxes = 0
            try:
                self._last_die_count_fail_boxes = int(fail_count)
            except Exception:
                self._last_die_count_fail_boxes = 0
            try:
                self._last_die_count_ignored_boxes = int(ignored_count)
            except Exception:
                self._last_die_count_ignored_boxes = 0

            cols = len(set([bx for bx, _, _, _ in boxes]))
            rows = len(set([by for _, by, _, _ in boxes]))
            self._last_idc_die_count_width = int(cols)
            self._last_idc_die_count_height = int(rows)
            self._update_idc_die_count_label(cols=cols, rows=rows)

            # Auto-generate IDC control map once WXH is available
            try:
                current_mode = getattr(self, '_current_inspection_mode', 'IDI')
                control_map_name = getattr(self, '_wafer_control_map_name', None) or getattr(self, '_current_control_map_name', None)
                if current_mode == 'Die Count' and control_map_name and cols > 0 and rows > 0:
                    # Wait for user confirmation before generating the IDC cmap.
                    if not getattr(self, '_idc_cmap_confirmed', False):
                        logging.debug(
                            f'IDC cmap awaiting user confirmation (ready={getattr(self, "_idc_cmap_ready_to_generate", False)}, confirmed={getattr(self, "_idc_cmap_confirmed", False)})'
                        )
                        return
                    logging.info('ðŸŸ¢ IDC cmap user confirmed; starting generation now')
                    # Avoid regenerating for the same control map repeatedly
                    if getattr(self, '_idc_cmap_generated_for', None) != control_map_name:
                        # Use configured UNC path for both input and output control map locations
                        cfg_cm = (self.config or {}).get('control_map', {}) if isinstance((self.config or {}).get('control_map', {}), dict) else {}
                        ori_root = str(cfg_cm.get('ori_cmap') or r"\\myse01ws2016\Setup_CM").strip()
                        new_root = str(cfg_cm.get('new_cmap') or r"\\myse01ws2016\Setup_CM").strip()
                        ori_root = os.path.normpath(os.path.expandvars(os.path.expanduser(ori_root)))
                        new_root = os.path.normpath(os.path.expandvars(os.path.expanduser(new_root)))
                        cm = str(control_map_name).strip()
                        if cm.upper().endswith('_IDC'):
                            cm_lookup = cm[:-4]
                        else:
                            cm_lookup = cm
                        input_path = os.path.join(ori_root, cm_lookup, 'cmap.xml')
                        out_dir = os.path.join(new_root, f"{cm_lookup}_IDC")
                        output_path = os.path.join(out_dir, 'cmap.xml')
                        try:
                            os.makedirs(out_dir, exist_ok=True)
                        except Exception:
                            pass

                        try:
                            gen_w = int(cols)
                            gen_h = int(rows)
                            x_count = None
                            try:
                                with open(input_path, 'r', encoding='utf-8', errors='ignore') as f:
                                    original_text = f.read()
                                import re
                                rows_text = re.findall(r'<row>(.*?)</row>', original_text, flags=re.S)
                                x_count = sum(row.count('X') for row in rows_text)
                            except Exception:
                                x_count = None

                            self._last_idc_key_pattern_count = x_count if x_count is not None else 0
                            self._update_idc_die_count_label(cols=cols, rows=rows)

                            from regenerate_cmap import generate_cmap
                            # For WXH == 1x1 we want a straight per-<row> replace (T/0 -> X)
                            generated_path = None
                            simple_mode_success = False
                            if cols == 1 and rows == 1:
                                # create debug folder
                                try:
                                    debug_dir = Path(output_path).parent / "debug_1x1"
                                    debug_dir.mkdir(parents=True, exist_ok=True)
                                except Exception:
                                    debug_dir = None
                                # dump original input for debugging
                                try:
                                    if debug_dir:
                                        shutil.copy2(input_path, debug_dir / f"input_cmap_{int(time.time())}.xml")
                                except Exception:
                                    logging.exception('Failed to write debug input copy')

                                # perform strict per-<row> replacement; do NOT call pattern generator
                                try:
                                    import xml.etree.ElementTree as ET
                                    tree_src = ET.parse(input_path)
                                    root_src = tree_src.getroot()
                                    data_elem = root_src.find('.//data')
                                    if data_elem is not None:
                                        for row_elem in data_elem.findall('row'):
                                            inner = row_elem.text or ''
                                            row_elem.text = ''.join('X' if (c == '0' or c.upper() == 'T') else c for c in inner)
                                    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
                                    tree_src.write(output_path, encoding='utf-8', xml_declaration=True)
                                    generated_path = output_path
                                    simple_mode_success = True
                                    # dump output for debugging
                                    try:
                                        if debug_dir:
                                            shutil.copy2(generated_path, debug_dir / f"output_cmap_{int(time.time())}.xml")
                                    except Exception:
                                        logging.exception('Failed to write debug output copy')
                                except Exception:
                                    # If strict replacement fails, copy the original file to output (no pattern generator)
                                    logging.exception('1x1 strict replacement failed; copying original input to output')
                                    try:
                                        Path(output_path).parent.mkdir(parents=True, exist_ok=True)
                                        shutil.copy2(input_path, output_path)
                                        generated_path = output_path
                                    except Exception:
                                        logging.exception('Failed to copy input to output for 1x1 fallback')
                            else:
                                generated_path = generate_cmap(
                                    input_path=input_path,
                                    output_path=output_path,
                                    width=gen_w,
                                    height=gen_h,
                                    start_index=1,
                                    marking_char='X',
                                )
                            # Post-process generated cmap: replace '0' with 'T' inside <row>...</row> blocks
                            try:
                                # Skip the heavier post-processing when we already produced the simple 1x1 output
                                if generated_path and os.path.exists(generated_path) and not simple_mode_success:
                                    try:
                                        with open(generated_path, 'r', encoding='utf-8', errors='ignore') as f:
                                            txt = f.read()
                                        import re
                                        def _fix_intermediate_dot_commas(text):
                                            if not text:
                                                return text
                                            chars = list(text)
                                            for i in range(1, len(chars) - 1):
                                                if chars[i] in {'.', ','}:
                                                    if chars[i - 1].upper() == 'T' and chars[i + 1].upper() == 'T':
                                                        chars[i] = 'T'
                                            return ''.join(chars)

                                        def _replace_zeros(m):
                                            inner = m.group(2)
                                            fixed = inner.replace('0', 'T')
                                            return f"{m.group(1)}{_fix_intermediate_dot_commas(fixed)}{m.group(3)}"

                                        has_ref2 = getattr(self, '_saved_ref_box2', None) is not None
                                        has_ref3 = getattr(self, '_saved_ref_box3', None) is not None
                                        only_one_ref_drawn = not has_ref2 and not has_ref3

                                        if cols == 1 and rows == 1 and only_one_ref_drawn:
                                            # Robustly parse the generated XML and replace only inside <row> elements.
                                            try:
                                                import xml.etree.ElementTree as ET
                                                root = ET.fromstring(txt)
                                                data_elem = root.find('.//data')
                                                if data_elem is not None:
                                                    for row_elem in data_elem.findall('row'):
                                                        inner = row_elem.text or ''
                                                        # Replace uppercase/lowercase T and zeros with X
                                                        new_inner = ''.join('X' if (c == '0' or c.upper() == 'T') else c for c in inner)
                                                        row_elem.text = new_inner
                                                # Write back to string (keep xml declaration when writing to file later)
                                                new_txt = ET.tostring(root, encoding='utf-8').decode('utf-8')
                                            except Exception:
                                                # Fallback to regex replacement if XML parsing fails for any reason
                                                def _replace_t_and_zero_with_x(m):
                                                    inner = m.group(2)
                                                    return f"{m.group(1)}{inner.replace('T', 'X').replace('0', 'X')}{m.group(3)}"
                                                new_txt = re.sub(r'(<row>)(.*?)(</row>)', _replace_t_and_zero_with_x, txt, flags=re.S)
                                        else:
                                            new_txt = re.sub(r'(<row>)(.*?)(</row>)', _replace_zeros, txt, flags=re.S)
                                        if new_txt != txt:
                                            try:
                                                with open(generated_path, 'w', encoding='utf-8') as f:
                                                    f.write(new_txt)
                                            except Exception:
                                                # Try writing with latin-1 as fallback
                                                try:
                                                    with open(generated_path, 'w', encoding='latin-1') as f:
                                                        f.write(new_txt)
                                                except Exception:
                                                    logging.exception('Failed to write post-processed cmap.xml')
                                    except Exception:
                                        logging.exception('Failed to post-process generated cmap.xml')
                            except Exception:
                                logging.exception('Unexpected error during cmap post-processing')
                            self._idc_cmap_generated_for = control_map_name
                            self._idc_cmap_generated_path = generated_path
                            self._idc_cmap_confirmed = False
                            message = (
                                "New cmap.xml created successfully.\n\n"
                                f"WXH: {cols} x {rows}\n\n"
                                "Press OK to continue."
                            )
                        except Exception as exc:
                            generated_path = None
                            message = (
                                "Failed to generate new cmap.xml.\n\n"
                                f"WXH attempted: {cols} Ã— {rows}\n"
                                f"Error: {exc}\n\n"
                                "Proceeding without generated cmap."
                            )
                            logging.error(f'âŒ IDC cmap generation failed: {exc}')

                        # Success notification is handled by the explicit user action flow.
                        # Avoid a second popup from the background generation path.
                        logging.info(f'âœ… IDC cmap generated automatically: {generated_path}')
            except Exception:
                logging.exception('Error during automatic IDC cmap generation')
            # Draw PASS/FAIL/IGN overlay only for IDC (Die Count) mode
            current_mode = str(getattr(self, '_current_inspection_mode', 'IDI') or 'IDI').strip()
            if current_mode == 'Die Count':
                self._draw_die_count_totals_overlay(img, pass_count, fail_count, ignored_count, getattr(self, '_inspection_pos', '') or '')
            self._last_grid_cells = boxes

        except Exception as e:
            logging.exception(f"Failed to draw IDC grid from 3 references: {e}")

    def _is_cmap_cell_live(self, col: int, row: int) -> bool:
        """Check if a CMAP cell at (col, row) is a live test area (not grey dead zone).
        
        The live Die Count overlay is intentionally not tied to the generated CMAP file,
        so this returns True for all cells unless a separate CMAP visualization is explicitly enabled.
        """
        try:
            if not self._should_use_generated_cmap_for_live_overlay():
                return True

            # Try to get CMAP grid data from the visualization window if open
            if hasattr(self, '_cmap_viz_window') and self._cmap_viz_window and hasattr(self._cmap_viz_window, 'canvas'):
                canvas = self._cmap_viz_window.canvas
                return canvas.is_cell_live(col, row)
            
            # Fallback: check if we have loaded CMAP data in memory
            cmap_path = getattr(self, '_idc_cmap_generated_path', None)
            if cmap_path and os.path.exists(cmap_path):
                # Load and parse CMAP to check cell
                try:
                    with open(cmap_path, 'r', encoding='utf-8', errors='ignore') as f:
                        lines = f.readlines()
                    
                    # Find the row in CMAP
                    if row < len(lines):
                        line = lines[row].rstrip('\n\r')
                        if col < len(line):
                            char = line[col].upper()
                            # Live if NOT a dot/space
                            is_live = (char not in '.   ')
                            return is_live
                except Exception:
                    pass
            
            # If we can't determine, assume it's live (better to show T than hide it)
            return True
            
        except Exception as e:
            logging.debug(f"Error checking CMAP cell ({col},{row}): {e}")
            return True  # Default to live on error

    def _draw_ref_box(self, img, box, label="", color=(0, 255, 255)):
        """Draw a reference box with optional label (for Ref2, Ref3, etc)."""
        if img is None or box is None:
            return
        try:
            x1, y1, x2, y2 = map(int, box)
            if str(getattr(self, '_current_inspection_mode', 'IDI') or 'IDI').strip() == 'Die Count' and getattr(self, '_idc_refs_force_blue', False):
                color = (255, 0, 0)
            thickness = max(1, int(getattr(self, 'BOX_THICK', 1)))
            cv2.rectangle(img, (x1, y1), (x2, y2), color, thickness, cv2.LINE_AA)
            if label:
                font = cv2.FONT_HERSHEY_SIMPLEX
                font_scale = 0.6
                font_thick = 1
                (tw, th), _ = cv2.getTextSize(label, font, font_scale, font_thick)
                cv2.rectangle(img, (x1, y1 - th - 4), (x1 + tw + 4, y1), color, -1)
                cv2.putText(img, label, (x1 + 2, y1 - 2), font, font_scale, (255, 255, 255), font_thick, cv2.LINE_AA)
        except Exception as e:
            logging.debug(f"Failed to draw ref box: {e}")

    def _on_show_idc_cmap_rows(self):
        """Show a dialog with only the <row>...</row> blocks from the generated IDC cmap.xml.

        If the generated path is known (`_idc_cmap_generated_path`) use it; otherwise
        build path from control map name under the centralized UNC `\\myse01ws2016\Setup_CM`.
        """
        try:
            # Determine path to cmap.xml
            generated = getattr(self, '_idc_cmap_generated_path', None)
            control_map_name = getattr(self, '_wafer_control_map_name', None) or getattr(self, '_current_control_map_name', None)
            if generated and os.path.exists(generated):
                cmap_path = generated
            else:
                if not control_map_name:
                    QtWidgets.QMessageBox.information(self, "No Control Map", "Control map name not set. Draw refs or set Control Map first.")
                    return
                base = r"\\myse01ws2016\Setup_CM"
                cmap_path = os.path.join(base, f"{control_map_name}_IDC", 'cmap.xml')

            if not os.path.exists(cmap_path):
                QtWidgets.QMessageBox.information(self, "Not Found", f"cmap.xml not found:\n{cmap_path}")
                return

            # Read file and extract <row>...</row> blocks
            try:
                with open(cmap_path, 'r', encoding='utf-8', errors='ignore') as f:
                    content = f.read()
            except Exception as e:
                QtWidgets.QMessageBox.critical(self, "Read Error", f"Failed to read cmap.xml:\n{e}")
                return

            import re
            rows = re.findall(r'(<row>.*?</row>)', content, flags=re.S)
            display_text = "\n\n".join(rows) if rows else "(No <row> entries found in cmap.xml)"

            # Build dialog
            dlg = QtWidgets.QDialog(self)
            dlg.setWindowTitle("IDC cmap rows")
            dlg.setModal(False)
            dlg.resize(700, 500)
            v = QtWidgets.QVBoxLayout(dlg)
            te = QtWidgets.QTextEdit()
            te.setReadOnly(True)
            te.setPlainText(display_text)
            v.addWidget(te)

            btn_h = QtWidgets.QHBoxLayout()
            open_btn = QtWidgets.QPushButton("Open full file in Notepad")
            def _open_notepad():
                try:
                    import subprocess
                    subprocess.Popen(['notepad.exe', cmap_path])
                except Exception as e:
                    QtWidgets.QMessageBox.warning(dlg, "Open Failed", f"Failed to open Notepad: {e}")
            open_btn.clicked.connect(_open_notepad)
            btn_h.addWidget(open_btn)

            close_btn = QtWidgets.QPushButton("Close")
            close_btn.clicked.connect(dlg.close)
            btn_h.addWidget(close_btn)

            v.addLayout(btn_h)
            dlg.show()
        except Exception as e:
            logging.exception(f"Failed to show IDC cmap rows: {e}")

    def _draw_die_count_totals_overlay(self, img, pass_count: int, fail_count: int, ignored_count: int = 0, pos_str: str = "", origin=(12, 50)):
        """Hide the PASS/FAIL/IGN overlay from snapped images.

        The underlying Die Count pass/fail logic remains unchanged; this only removes
        the visible text overlay from the displayed snapshot.
        """
        return

    def _count_t_locations_in_cmap(self, cmap_path: str = None) -> int:
        """Count T locations in a CMAP XML file, treating '0' as T for die-count logic."""
        if not cmap_path or not os.path.exists(cmap_path):
            return 0
        try:
            import xml.etree.ElementTree as ET
            tree = ET.parse(cmap_path)
            root = tree.getroot()
            total = 0
            for row_elem in root.findall('.//data/row'):
                row_text = row_elem.text or ''
                normalized = ''.join('T' if char == '0' else char for char in row_text)
                total += sum(1 for ch in normalized if str(ch).upper() == 'T')
            return total
        except Exception:
            logging.exception(f"Failed to count T locations from CMAP: {cmap_path}")
            return 0

    def _update_idc_die_count_label(self, cols=None, rows=None, t_count=None):
        visible = getattr(self, '_current_inspection_mode', None) == 'Die Count'
        if t_count is None:
            t_count = getattr(self, '_last_idc_t_count', 0)

        if cols is None or rows is None or cols <= 0 or rows <= 0:
            wxh_text = "WXH: -"
        else:
            wxh_text = f"WXH: {cols} x {rows}"

        if t_count is None:
            t_count = 0
        self._last_idc_t_count = int(t_count)
        status_text = wxh_text if wxh_text != "WXH: -" else ""

        if hasattr(self, 'idc_die_count_lbl'):
            self.idc_die_count_lbl.setText(status_text)
            self.idc_die_count_lbl.setVisible(bool(status_text) and visible)
        if hasattr(self, 'idc_die_count_status_lbl'):
            self.idc_die_count_status_lbl.setText(status_text)
            self.idc_die_count_status_lbl.setVisible(bool(status_text) and visible)

        if visible and hasattr(self, 'status_bar'):
            try:
                self.status_bar.setToolTip(f"CMAP T locations: {self._last_idc_t_count}")
            except Exception:
                pass

    def _prepare_inspection_save_image(self, frame, overlay=None):
        if overlay is not None:
            save_img = overlay.copy()
        elif frame is not None:
            save_img = frame.copy()
        else:
            return None

        pos_str = getattr(self, '_inspection_pos', '') or ''
        if self._saved_ref_box1 is not None:
            # Grid is only drawn in Die Count mode
            if getattr(self, '_current_inspection_mode', None) == "Die Count":
                self._draw_die_count_grid(save_img, pos_str=pos_str, draw_stats=True)
            # âœ… Pass ETX state info to draw ref box with error color and state text if needed
            # Include last computed grayscale coverage when available so the UI can show it
            self._draw_ref1_box(save_img, self._saved_ref_box1, 
                               etx_code=self._current_etx_code,
                               violation_type=self._current_violation_type,
                               accuracy=self._current_violation_accuracy,
                               size=self._current_violation_size,
                               coverage=getattr(self, '_current_gray_coverage', None))

        # Draw PASS/FAIL/IGN overlay only for IDC (Die Count) mode
        current_mode = str(getattr(self, '_current_inspection_mode', 'IDI') or 'IDI').strip()
        if pos_str and current_mode == 'Die Count':
            self._draw_die_count_totals_overlay(
                save_img,
                getattr(self, '_last_die_count_pass_boxes', 0) or 0,
                getattr(self, '_last_die_count_fail_boxes', 0) or 0,
                getattr(self, '_last_die_count_ignored_boxes', 0) or 0,
                pos_str=pos_str,
            )

        return save_img

    @QtCore.pyqtSlot()
    def refresh_idc_location_overlay(self):
        """Render current IDC location labels immediately for a new INSP command."""
        try:
            if str(getattr(self, '_current_inspection_mode', 'IDI') or 'IDI').strip() != 'Die Count':
                return
            if not getattr(self, '_current_insp_location', None):
                return
            if getattr(self, '_saved_ref_box1', None) is None:
                return

            frame = self.camera.get_frame() if hasattr(self, 'camera') and self.camera else None
            if frame is None:
                return

            overlay = self._prepare_inspection_save_image(frame, None)
            if overlay is not None:
                self._show_frame(overlay)
        except Exception:
            logging.debug('Failed to refresh IDC location overlay', exc_info=True)

    @QtCore.pyqtSlot(str)
    def prepare_idc_insp_overlay(self, pos: str):
        """Set IDC POS/location and immediately render location labels before inspection."""
        try:
            if str(getattr(self, '_current_inspection_mode', 'IDI') or 'IDI').strip() != 'Die Count':
                return
            pos_str = (pos or '').strip()
            self._inspection_pos = pos_str
            self._current_insp_location = pos_str if pos_str else None
            self.refresh_idc_location_overlay()
            try:
                QtWidgets.QApplication.processEvents()
            except Exception:
                pass
        except Exception:
            logging.debug('Failed to prepare IDC INSP overlay', exc_info=True)

    @QtCore.pyqtSlot()
    def refresh_idc_blue_overlay(self):
        """Render IDC grid in cleared (blue/no-location) state."""
        try:
            if str(getattr(self, '_current_inspection_mode', 'IDI') or 'IDI').strip() != 'Die Count':
                return
            if getattr(self, '_saved_ref_box1', None) is None:
                return

            frame = self.camera.get_frame() if hasattr(self, 'camera') and self.camera else None
            if frame is None:
                return

            overlay = self._prepare_inspection_save_image(frame, None)
            if overlay is not None:
                self._show_frame(overlay)
        except Exception:
            logging.debug('Failed to refresh IDC blue overlay', exc_info=True)

    def _draw_die_count_grid(self, img, pos_str: str = "", draw_stats: bool = False):
        if img is None or self._saved_ref_box1 is None:
            return

        if self._saved_ref_box2 is None:
            # Single ref: generate a regular grid using Ref1 dimensions.
            r1x1, r1y1, r1x2, r1y2 = map(float, self._saved_ref_box1)
            box_width = r1x2 - r1x1
            box_height = r1y2 - r1y1
            fake_ref2 = (r1x2 + box_width, r1y1, r1x2 + 2 * box_width, r1y2)
            fake_ref3 = (r1x1, r1y2 + box_height, r1x2, r1y2 + 2 * box_height)
            self._draw_idc_grid(img, self._saved_ref_box1, fake_ref2, fake_ref3, draw_stats=draw_stats)
            return

        if self._saved_ref_box3 is None:
            # Two refs: use horizontal spacing from Ref2 and default vertical spacing equal to one box height.
            r1x1, r1y1, r1x2, r1y2 = map(float, self._saved_ref_box1)
            box_width = r1x2 - r1x1
            box_height = r1y2 - r1y1
            fake_ref3 = (r1x1, r1y2 + box_height, r1x2, r1y2 + 2 * box_height)
            self._draw_idc_grid(img, self._saved_ref_box1, self._saved_ref_box2, fake_ref3, draw_stats=draw_stats)
            return

        self._draw_idc_grid(img, self._saved_ref_box1, self._saved_ref_box2, self._saved_ref_box3, draw_stats=draw_stats)

    def _draw_ref1_box(self, img, ref1_box, etx_code=None, violation_type=None, accuracy=None, size=None, coverage=None):
        if img is None or ref1_box is None:
            return

        # In Die Count mode, while per-cell result colors are active on the grid,
        # suppress Ref1 overlay so blue ref edges do not override green/red results.
        try:
            if str(getattr(self, '_current_inspection_mode', 'IDI') or 'IDI').strip() == 'Die Count':
                active_results = bool(getattr(self, '_die_count_greyscale_results', {}) or {})
                if active_results:
                    return
        except Exception:
            pass

        # If caller doesn't provide coverage, fall back to latest computed value.
        if coverage is None:
            try:
                coverage = getattr(self, '_current_gray_coverage', None)
            except Exception:
                coverage = None
        
        x1, y1, x2, y2 = map(int, ref1_box)
        # Default: draw ref1 in configured color. In IDC mode after Generate
        # cmap is pressed, force it to blue.
        color = self.COLOR_REF1
        if str(getattr(self, '_current_inspection_mode', 'IDI') or 'IDI').strip() == 'Die Count' and getattr(self, '_idc_refs_force_blue', False):
            color = (255, 0, 0)

        # If this frame has a violation type that should highlight the ref box,
        # override to red and draw the violation name at the top-left of Ref1.
        viol_set = {"small", "shape", "intersect", "missing"}
        if violation_type in viol_set:
            color = (255, 0, 0)  # Blue in BGR (highlight violations as blue)

            # Build a compact top label that only contains the requested items
            # Format: small {size}, shape {accuracy%}, offset {accuracy%}, missing {grayscale%}
            display_map = {
                "small": "small",
                "shape": "shape",
                "intersect": "offset",
                "missing": "missing",
            }

            parts = []
            try:
                if violation_type == "small" and size is not None:
                    parts.append(f"small {size:.1f}%")
            except Exception:
                pass
            try:
                if violation_type == "shape" and accuracy is not None:
                    parts.append(f"shape {accuracy:.1f}%")
            except Exception:
                pass
            try:
                if violation_type == "intersect" and accuracy is not None:
                    parts.append(f"offset {accuracy:.1f}%")
            except Exception:
                pass
            try:
                if (violation_type == 'missing' or etx_code == 7) and coverage is not None:
                    # Display only missing coverage percentage (without greyscale range)
                    parts.append(f"missing {coverage:.1f}%")
            except Exception:
                pass

            # Fallback: if no specific metric available, show the short name
            if parts:
                label = ", ".join(parts)
            else:
                label = display_map.get(violation_type, str(violation_type).lower())

            # Draw the ref box in red
            cv2.rectangle(img, (x1, y1), (x2, y2), color, self.BOX_THICK)

            # Draw label background and text OUTSIDE the top-left of the ref box
            # Placement strategy: place ABOVE the ref box at top-left corner with margins
            font = cv2.FONT_HERSHEY_SIMPLEX
            font_scale = 0.6
            thickness = 2
            (text_w, text_h), baseline = cv2.getTextSize(label, font, font_scale, thickness)

            pad_x = 6
            pad_y = 4
            # Read ref1 label margin from config (default 70% of box height)
            try:
                global config
                current_mode = (config.get('current_inspection_mode') or 'IDI').strip().lower()
                mode_key = 'DIE_COUNT_MODE' if current_mode == 'die count' else 'IDI_MODE'
                margin_pct = float((config.get(mode_key) or {}).get('detection', {}).get('ref1_label_margin_pct', 70.0))
            except Exception:
                margin_pct = 70.0
            margin_above = int((margin_pct / 100.0) * (y2 - y1))

            h, w = img.shape[:2]

            # Primary: place ABOVE the ref box, centered horizontally over the ref box
            # Text baseline positioned above y1 with margin
            ty = y1 - margin_above  # text baseline position
            # Center text horizontally over ref box for better visibility
            tx = x1 + (x2 - x1) / 2 - text_w / 2

            # Calculate the rect bounds for the background box
            rect_tl_x = int(tx - pad_x)
            rect_tl_y = int(ty - text_h - pad_y)
            rect_br_x = int(tx + text_w + pad_x)
            rect_br_y = int(ty + baseline + pad_y)

            # Clamp to image bounds
            rect_tl_x = max(rect_tl_x, 0)
            rect_tl_y = max(rect_tl_y, 0)
            rect_br_x = min(rect_br_x, w - 1)
            rect_br_y = min(rect_br_y, h - 1)

            # Ensure rect is actually above y1 (outside the ref box)
            if rect_br_y < y1:
                # Successfully placed above
                cv2.rectangle(img, (rect_tl_x, rect_tl_y), (rect_br_x, rect_br_y), color, cv2.FILLED)
                cv2.putText(img, label, (int(tx), int(ty)), font, font_scale, (255, 255, 255), thickness, cv2.LINE_AA)
                return

            # Fallback: place to the RIGHT of ref box if above doesn't fit
            tx = x2 + margin_above + pad_x
            ty = y1 + text_h
            
            rect_tl_x = int(tx - pad_x)
            rect_tl_y = int(ty - text_h - pad_y)
            rect_br_x = int(tx + text_w + pad_x)
            rect_br_y = int(ty + baseline + pad_y)

            rect_tl_x = max(rect_tl_x, 0)
            rect_tl_y = max(rect_tl_y, 0)
            rect_br_x = min(rect_br_x, w - 1)
            rect_br_y = min(rect_br_y, h - 1)

            if rect_br_x <= w - 1:
                # Successfully placed to the right
                cv2.rectangle(img, (rect_tl_x, rect_tl_y), (rect_br_x, rect_br_y), color, cv2.FILLED)
                cv2.putText(img, label, (int(tx), int(ty)), font, font_scale, (255, 255, 255), thickness, cv2.LINE_AA)
                return

            # Final fallback: place to the LEFT of ref box
            tx = x1 - text_w - pad_x - margin_above
            ty = y1 + text_h

            rect_tl_x = int(tx - pad_x)
            rect_tl_y = int(ty - text_h - pad_y)
            rect_br_x = int(tx + text_w + pad_x)
            rect_br_y = int(ty + baseline + pad_y)

            rect_tl_x = max(rect_tl_x, 0)
            rect_tl_y = max(rect_tl_y, 0)
            rect_br_x = min(rect_br_x, w - 1)
            rect_br_y = min(rect_br_y, h - 1)

            cv2.rectangle(img, (rect_tl_x, rect_tl_y), (rect_br_x, rect_br_y), color, cv2.FILLED)
            cv2.putText(img, label, (int(tx), int(ty)), font, font_scale, (255, 255, 255), thickness, cv2.LINE_AA)
            return

        # No violation override: draw normally
        cv2.rectangle(img, (x1, y1), (x2, y2), color, self.BOX_THICK)

    def _reset_etx_state(self):
        """Reset ETX state and ref box color back to blue after INSP_TEST/INSP_SKIP failure response.
        
        Called after violation frame is handled to clear the red ref box display
        and allow next detection to start fresh.
        """
        try:
            self._current_etx_code = None
            self._current_violation_type = None
            self._current_violation_accuracy = None
            self._current_violation_size = None
            self._current_detected_min_pct = None
            self._current_detected_max_pct = None
            # Clear last computed grayscale coverage
            self._current_gray_coverage = None
            logging.debug("âœ… ETX state reset to None")
        except Exception as e:
            logging.exception(f"Error resetting ETX state: {e}")

    def _draw_edit_handles(self, img, box, color=(0, 255, 255)):
        try:
            if img is None or box is None:
                return
            x1, y1, x2, y2 = map(int, box)
            w = max(1, x2 - x1)
            h = max(1, y2 - y1)
            # handle size relative to box
            hs = max(6, min(12, int(min(w, h) * 0.06)))
            thickness = -1  # filled
            # draw corner handles
            corners = [
                (x1, y1), (x2, y1), (x1, y2), (x2, y2)
            ]
            for (cx, cy) in corners:
                cv2.rectangle(img, (cx - hs, cy - hs), (cx + hs, cy + hs), color, thickness)
            # draw mid-side handles
            mids = [
                (x1 + w // 2, y1), (x1 + w // 2, y2), (x1, y1 + h // 2), (x2, y1 + h // 2)
            ]
            for (mx, my) in mids:
                cv2.rectangle(img, (mx - hs, my - hs), (mx + hs, my + hs), color, thickness)
            # draw box outline
            cv2.rectangle(img, (x1, y1), (x2 - 1, y2 - 1), color, 1)
        except Exception:
            pass

    def _draw_handles_if_needed(self, img):
        """Do not draw small boxes around references.
        
        User can drag edges directly without visible handles - the cursor changes to
        resize cursors when hovering near edges, providing sufficient visual feedback.
        """
        # No small boxes are drawn - edge dragging works via cursor feedback only
        return

    def _draw_hint(self, img):
        # Video hint overlay disabled
        return

    def _begin_roi_selection(self):
        """Prompt the user to draw a blue ROI before reference-box drawing is enabled."""
        try:
            self._roi_box = None
            self._roi_draw_mode = True
            self._ref_dialog_shown = False
            self.ref_draw_mode = False
            self.rubberband.hide()
            self._rb_active = False
            self.video_lbl.setCursor(Qt.CrossCursor)
            if self._last_display_frame is not None:
                self._show_frame(self._last_display_frame)
            QtWidgets.QToolTip.showText(
                self.mapToGlobal(QtCore.QPoint(40, 60)),
                "Draw the blue ROI on the live video. Reference boxes will be accepted only inside it."
            )
        except Exception:
            logging.exception("Failed to begin ROI selection")

    def _finish_roi_selection(self, roi_box):
        """Accept the blue ROI and allow ref drawing only inside it."""
        try:
            self._roi_box = tuple(map(int, roi_box))
            self._roi_draw_mode = False
            self._ref_dialog_shown = True
            self.ref_draw_mode = False
            self.video_lbl.setCursor(Qt.ArrowCursor)
            if self._last_display_frame is not None:
                self._show_frame(self._last_display_frame)
            QtWidgets.QToolTip.showText(
                self.mapToGlobal(QtCore.QPoint(40, 60)),
                "ROI saved. Now draw reference boxes only inside the blue region."
            )
        except Exception:
            logging.exception("Failed to finish ROI selection")

    def _is_box_in_roi(self, box):
        if box is None:
            return True
        roi = getattr(self, '_roi_box', None)
        if roi is None:
            return True
        x1, y1, x2, y2 = map(float, box)
        rx1, ry1, rx2, ry2 = map(float, roi)
        return x1 >= rx1 and y1 >= ry1 and x2 <= rx2 and y2 <= ry2

    def _save_bad_inking_pair(self, raw_img, annotated_img):
        """DEPRECATED: Use save_inspection_image() with active_die folder instead."""
        # This method is kept for backward compatibility but should not be called
        # All violations are now saved to active_die folder via save_inspection_image()
        pass
    
    def capture_and_test_frame(self) -> dict:
        """
        Capture current frame from camera and run YOLO inference immediately.
        Used by INSP_TEST and INSP_SKIP commands for on-demand frame testing.
        
        Returns:
            Dictionary with detection results:
            {
                'detections': [(cls, conf, cls_id, box), ...],
                'violations': {'shapes': [], 'intersect': [], 'small': []},
                'frame': annotated_frame (for potential saving)
            }
        """
        try:
            # Run expensive on-demand inspection only during an active
            # INSP_TEST/INSP_SKIP command window.
            if not getattr(self, '_inspection_in_progress', False):
                return {
                    'detections': getattr(self, '_last_frame_detections', []) or [],
                    'violations': getattr(self, '_last_detection_violations', {}) or {},
                    'frame': getattr(self, '_last_display_frame', None),
                    'missing': False,
                    'gray_coverage': getattr(self, '_current_gray_coverage', None),
                }

            # If an inspection command is actively being processed and a recent
            # violation frame was cached by the worker, return that cached frame
            # so the inspection response uses the exact frame at violation time.
            try:
                window_now = getattr(self, '_inspection_in_progress', False)
                if window_now and getattr(self, '_last_violation_frame', None) is not None:
                    # Only use cache if it is recent (2 seconds window)
                    if (time.time() - getattr(self, '_last_violation_ts', 0.0)) <= 2.0:
                        logging.debug("âœ… Using cached violation frame for inspection command")
                        return {
                            'detections': getattr(self, '_last_frame_detections', []) or [],
                            'violations': getattr(self, '_last_detection_violations', {}) or {},
                            'frame': getattr(self, '_last_violation_frame', None),
                            'missing': bool(getattr(self, '_last_detection_violations', {}).get('missing', False)),
                            'gray_coverage': getattr(self, '_current_gray_coverage', None)
                        }
            except Exception:
                logging.exception("Error while checking cached violation frame")
            # Get current frame from camera
            frame = self.camera.get_frame()
            if frame is None:
                logging.warning("âš ï¸ Cannot capture frame: camera not available")
                return {'detections': [], 'violations': {}, 'frame': None, 'missing': False, 'gray_coverage': None}

            current_mode = getattr(self, '_current_inspection_mode', 'IDI')

            # Die Count mode is allowed to inspect using only the greyscale/grid
            # workflow, so a missing detector is not an error there.
            if self.detector is None and current_mode != "Die Count":
                logging.warning("âš ï¸ Cannot test frame: detector not loaded")
                return {'detections': [], 'violations': {}, 'frame': frame, 'missing': False, 'gray_coverage': None}

            # Run detection on this frame when a detector exists; otherwise keep
            # the original frame for Die Count greyscale inspection.
            if self.detector is not None:
                drawn, detections, ref_box = self.detector.process_frame(frame.copy(), return_results=True)
            else:
                drawn, detections, ref_box = frame.copy(), [], None
            
            # Store raw detections (unfiltered) so missing-check can consult them
            try:
                self._last_raw_detections = detections if detections is not None else []
            except Exception:
                self._last_raw_detections = []
            # Filter detections by confidence
            filtered_detections = filter_detections_by_class_confidence(
                detections if detections is not None else [],
                ink_conf_pct=float(self.conf_spin.value()),
                shape_conf_pct=float(self.shape_conf_spin.value()),
            )
            
            # Apply NMS
            filtered_detections = apply_iou_nms(
                filtered_detections,
                IOU_NMS_THRESHOLD
            )
            
            # Get reference box
            ref1_box = self._saved_ref_box1
            img_shape = frame.shape[:2]
            
            # === ALWAYS CHECK GRAYSCALE COVERAGE FIRST (Independent of violations) ===
            # ETX=7 (missing) is based ONLY on coverage threshold, not on detections
            from utils import is_etx_code_enabled
            # missing_ink check removed - related to disabled missing_ink detection
            # has_missing_violation always False, gray_coverage not used anymore
            
            # Find violations (independent of missing check)
            small_min = float(self._small_range_min) if hasattr(self, '_small_range_min') else SMALL_MIN_DEFAULT
            small_max = float(self._small_range_max) if hasattr(self, '_small_range_max') else SMALL_MAX_DEFAULT
            
            violations = find_bad_inking_pairs(
                filtered_detections,
                ref1_box,
                img_shape,
                small_min_pct=small_min,
                small_max_pct=small_max,
                detect_intersect=self.detect_intersect_check.isChecked(),
                detect_shape=self.detect_shape_check.isChecked(),
                detect_small=self.detect_small_check.isChecked(),
                control_map_name=(getattr(self, '_wafer_control_map_name', None) or (self.session_info.get("mask_set") if self.session_info else None)),
                command_name="INSP_TEST",
                reink_mode_active=bool(getattr(self, '_reink_mode_active', False))
            ) if self.detector is not None else {'shapes': [], 'intersect': [], 'small': []}
            
            # Store for potential inspection responses
            self._last_detection_violations = violations
            self._last_frame_detections = filtered_detections
            
            # âœ… NEW: Check for greyscale/missing ink detection (IDI mode only)
            gray_coverage = None
            greyscale_missing = False
            if (current_mode == "IDI" and 
                hasattr(self, 'detect_missing_check') and 
                self.detect_missing_check.isChecked() and
                ref1_box):
                try:
                    frame_gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if len(frame.shape) == 3 else frame
                    intensity_min = int(self._range_slider_min) if hasattr(self, '_range_slider_min') else int(GREYSCALE_INTENSITY_MIN_DEFAULT)
                    intensity_max = int(self._range_slider_max) if hasattr(self, '_range_slider_max') else int(GREYSCALE_INTENSITY_MAX_DEFAULT)
                    coverage_fail_min = float(self._coverage_range_min) if hasattr(self, '_coverage_range_min') else float(GREYSCALE_COVERAGE_FAIL_MIN_DEFAULT)
                    coverage_fail_max = float(self._coverage_range_max) if hasattr(self, '_coverage_range_max') else float(GREYSCALE_COVERAGE_FAIL_MAX_DEFAULT)
                    
                    # IDI mode: evaluate coverage against the full fail range (min..max)
                    # detect_greyscale_missing returns the measured coverage; use
                    # classify_greyscale_coverage_state to decide missing/pass/ignore
                    try:
                        _, gray_coverage = detect_greyscale_missing(
                            frame_gray,
                            ref1_box,
                            intensity_min=intensity_min,
                            intensity_max=intensity_max,
                            coverage_threshold=coverage_fail_min,
                        )
                        # Import classifier from detection module (robust if moved)
                        state = classify_greyscale_coverage_state(
                            gray_coverage,
                            coverage_fail_min,
                            coverage_fail_max,
                        )
                        greyscale_missing = (state == 'missing')
                        self._current_gray_coverage = gray_coverage
                    except Exception as e:
                        logging.debug(f"Error detecting greyscale missing (IDI): {e}")
                except Exception as e:
                    logging.debug(f"Error detecting greyscale missing: {e}")
            
            # âœ… NEW: Check for greyscale/missing ink detection in Die Count mode (per grid cell)
            die_count_greyscale_results = {}
            if (current_mode == "Die Count" and 
                hasattr(self, 'detect_missing_check') and 
                self.detect_missing_check.isChecked() and
                ref1_box):
                try:
                    grid_cells = list(getattr(self, '_last_grid_cells', []) or [])
                    # Ensure Die Count evaluates ALL generated grid boxes even if
                    # no prior draw happened in this cycle.
                    if not grid_cells:
                        temp_img = frame.copy()
                        if (self._saved_ref_box1 is not None and self._saved_ref_box2 is not None and self._saved_ref_box3 is not None):
                            self._draw_idc_grid(temp_img, self._saved_ref_box1, self._saved_ref_box2, self._saved_ref_box3)
                        else:
                            self._draw_centered_grid(temp_img, ref1_box)
                        grid_cells = list(getattr(self, '_last_grid_cells', []) or [])

                    frame_gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if len(frame.shape) == 3 else frame
                    intensity_min = int(self._range_slider_min) if hasattr(self, '_range_slider_min') else int(GREYSCALE_INTENSITY_MIN_DEFAULT)
                    intensity_max = int(self._range_slider_max) if hasattr(self, '_range_slider_max') else int(GREYSCALE_INTENSITY_MAX_DEFAULT)
                    coverage_fail_min = float(self._coverage_range_min) if hasattr(self, '_coverage_range_min') else float(GREYSCALE_COVERAGE_FAIL_MIN_DEFAULT)
                    coverage_fail_max = float(self._coverage_range_max) if hasattr(self, '_coverage_range_max') else float(GREYSCALE_COVERAGE_FAIL_MAX_DEFAULT)
                    
                    die_count_greyscale_results = detect_greyscale_missing_in_cells(
                        frame_gray,
                        grid_cells,
                        intensity_min=intensity_min,
                        intensity_max=intensity_max,
                        coverage_fail_min=coverage_fail_min,
                        coverage_fail_max=coverage_fail_max
                    )
                    self._die_count_greyscale_results = die_count_greyscale_results
                except Exception as e:
                    logging.debug(f"Error detecting greyscale missing in grid cells: {e}")
            
            # âœ… Determine ETX code and annotate frame if violations detected
            # Start from detector output so ink/shape boxes are always visible.
            annotated_frame = drawn.copy() if drawn is not None else frame.copy()

            # Emphasize violation boxes (especially intersect/offset) in red.
            try:
                annotated_frame = apply_red_override(
                    annotated_frame,
                    violations,
                    self.ink_masks,
                    filtered_detections,
                    box_thick=getattr(self, 'BOX_THICK', 1)
                )
            except Exception:
                logging.debug("Failed to apply red override for inspection frame", exc_info=True)
            die_count_missing = any(m for m, _ in die_count_greyscale_results.values())
            if die_count_missing:
                missing_coverages = [coverage for state, coverage in die_count_greyscale_results.values() if state == 'missing' and coverage is not None]
                if missing_coverages:
                    gray_coverage = min(missing_coverages)
                    self._current_gray_coverage = gray_coverage

                    missing_cells = [idx for idx, (state, _) in die_count_greyscale_results.items() if state == 'missing']
                    if missing_cells and frame_gray is not None:
                        first_missing_idx = missing_cells[0]
                        if first_missing_idx < len(grid_cells):
                            x1_m, y1_m, x2_m, y2_m = map(int, grid_cells[first_missing_idx])
                            roi = frame_gray[y1_m:y2_m, x1_m:x2_m]
                            if roi.size > 0:
                                p5, p95 = np.percentile(roi, [5, 95])
                                self._current_detected_min_pct = int(round((1.0 - (float(p95) / 255.0)) * 100.0))
                                self._current_detected_max_pct = int(round((1.0 - (float(p5) / 255.0)) * 100.0))
            missing_flag = bool(greyscale_missing or die_count_missing)
            has_violation = any(violations.values()) or missing_flag
            
            if has_violation:
                etx_code = None
                violation_type = None
                accuracy = None
                size_val = None
                
                # Determine ETX code based on violation type
                if violations.get("small"):
                    etx_code = 4
                    violation_type = "small"
                    if filtered_detections:
                        for det in filtered_detections:
                            if len(det) > 1:
                                conf = det[1]
                                accuracy = conf * 100.0
                                break
                    # Calculate average size
                    if violations["small"] and ref1_box:
                        x1_ref, y1_ref, x2_ref, y2_ref = ref1_box
                        ref1_area = (x2_ref - x1_ref) * (y2_ref - y1_ref)
                        if ref1_area > 0:
                            total_area = 0
                            for ink_box, _ in violations["small"]:
                                x1, y1, x2, y2 = ink_box
                                area = (x2 - x1) * (y2 - y1)
                                total_area += area
                            avg_ink_area = total_area / len(violations["small"])
                            size_val = (avg_ink_area / ref1_area) * 100.0
                
                elif violations.get("intersect"):
                    etx_code = 5
                    violation_type = "intersect"
                    if filtered_detections:
                        for det in filtered_detections:
                            if len(det) > 1:
                                conf = det[1]
                                accuracy = conf * 100.0
                                break
                
                elif violations.get("shapes"):
                    etx_code = 6
                    violation_type = "shape"
                    if filtered_detections:
                        for det in filtered_detections:
                            if len(det) > 1:
                                conf = det[1]
                                accuracy = conf * 100.0
                                break
                
                elif greyscale_missing:
                    etx_code = 7
                    violation_type = "missing"
                    accuracy = gray_coverage if gray_coverage is not None else 0.0
                    
                    # Get detected greyscale range for display in white text box (not red indicator)
                    if self.detector and ref1_box:
                        detected_min, detected_max = self.detector.get_greyscale_intensity_range(
                            annotated_frame, ref1_box[0], ref1_box[1], ref1_box[2], ref1_box[3]
                        )
                        if detected_min is not None and detected_max is not None:
                            # Store for later use in _draw_ref1_box
                            self._current_detected_min_pct = detected_min
                            self._current_detected_max_pct = detected_max
                
                # Store ETX state for frame annotation
                self._current_etx_code = etx_code
                self._current_violation_type = violation_type
                self._current_violation_accuracy = accuracy
                self._current_violation_size = size_val
                
                # Annotate frame with red ref box and state text
                if ref1_box:
                    self._draw_ref1_box(annotated_frame, ref1_box,
                                       etx_code=etx_code,
                                       violation_type=violation_type,
                                       accuracy=accuracy,
                                       size=size_val)
                
                logging.debug(f"âœ… Frame annotated with ETX={etx_code} ({violation_type})")
            
            logging.debug(
                f"âœ… Frame tested on-demand: {len(filtered_detections)} detections, "
                f"violations={bool(any(violations.values()))}, missing={missing_flag}, "
                f"gray_coverage={gray_coverage}"
            )
            
            # Store frame for display if INSP_TEST needs to show violations
            self._last_inspection_frame = annotated_frame.copy()
            
            return {
                'detections': filtered_detections,
                'violations': violations,
                'frame': annotated_frame,
                'missing': missing_flag,
                'gray_coverage': gray_coverage
            }
            
        except Exception as e:
            logging.exception(f"âŒ Error capturing/testing frame: {e}")
            return {'detections': [], 'violations': {}, 'frame': None, 'missing': False, 'gray_coverage': None}
    
    def _check_ink_inside_ref1(self, detections) -> bool:
        """
        Check if any ink dots are detected inside ref1.
        
        Used by INSP_SKIP to determine PASS/FAIL:
        - PASS: Ink dot IS detected inside ref1 area (fully inside or intersecting)
        - FAIL: NO ink dot detected anywhere (not just outside ref1)
        
        CRITICAL LOGIC:
        - If ANY ink_dot was detected (even outside ref1) -> NOT missing (return False to indicate violation exists)
        - Only return False (MISSING) if NO ink_dots detected AT ALL during the inference_detection_response_delay_sec period
        - If ink dots detected but all outside ref1 -> that's OFFSET/LOCATION violation, not MISSING
        """
        reason = "Ref1 not set - default PASS"
        logging.warning(f"  [REF1_CHECK] {reason}")
        return True

        # Collect ink dot boxes from filtered detections
        ink_dots = []
        try:
            for det in (detections or []):
                cls = det[0] if len(det) > 0 else None
                box = det[3] if len(det) > 3 else None
                if normalize_class(cls) == 'ink_dot' and box is not None:
                    ink_dots.append(box)
        except Exception:
            ink_dots = []

        # If none, consult raw detections
        if not ink_dots:
            raw = getattr(self, '_last_raw_detections', None)
            raw_ink = []
            try:
                for det in (raw or []):
                    cls = det[0] if len(det) > 0 else None
                    box = det[3] if len(det) > 3 else None
                    if normalize_class(cls) == 'ink_dot' and box is not None:
                        raw_ink.append(box)
            except Exception:
                raw_ink = []

            if raw_ink:
                ink_dots = raw_ink
                reason = f"Filtered empty, raw detector found {len(raw_ink)} ink dots"
            else:
                decision = False
                reason = "NO ink dots detected at all during inspection -> MISSING (ETX=7)"

        # If we have ink dots, check inside/intersect
        if ink_dots and decision:
            found = False
            for ink_box in ink_dots:
                if is_fully_inside(ink_box, ref1_box, eps=NEAR_EPS):
                    decision = True
                    found = True
                    reason = "Ink dot found FULLY inside ref1 -> PASS"
                    break
                if intersects_excluding_same_side(ink_box, ref1_box, 1.0, NEAR_EPS):
                    decision = True
                    found = True
                    reason = "Ink dot found INTERSECTING ref1 -> PASS"
                    break

            if not found and decision:
                decision = False
                reason = f"Ink dots detected ({len(ink_dots)} total) but all are OUTSIDE ref1 -> OFFSET/LOCATION (not missing)"

        # Single summary log line that determines ETX/RESULT (DEBUG level to avoid noisy INFO logs)
        if decision:
            logging.debug(f"âœ… {reason}")
        else:
            logging.debug(f"âŒ {reason}")

        return decision
    
    # _calculate_grayscale_coverage_in_ref1 removed - related to disabled missing_ink detection

    def _start_async_image_save_worker(self):
        """Start one background worker for non-blocking inspection image writes."""
        try:
            if self._image_save_worker_thread and self._image_save_worker_thread.is_alive():
                return
            self._image_save_worker_stop.clear()
            self._image_save_worker_thread = threading.Thread(
                target=self._async_image_save_worker,
                name="inspection-image-save-worker",
                daemon=True,
            )
            self._image_save_worker_thread.start()
            logging.info("ðŸ§µ Async inspection image save worker started")
        except Exception as e:
            logging.warning(f"âš ï¸ Failed to start async image save worker: {e}")

    def _async_image_save_worker(self):
        """Background worker that writes queued images to disk."""
        while not self._image_save_worker_stop.is_set():
            try:
                job = self._image_save_queue.get(timeout=0.25)
            except queue.Empty:
                continue

            if job is None:
                self._image_save_queue.task_done()
                break

            frame, full_path, command_type, subfolder_name, is_die_count_mode = job
            try:
                parent_dir = os.path.dirname(full_path)
                if parent_dir:
                    os.makedirs(parent_dir, exist_ok=True)
                ok = cv2.imwrite(full_path, frame)
                if ok:
                    filename = os.path.basename(full_path)
                    if is_die_count_mode:
                        logging.debug(f"âœ… Saved {command_type} image to wafer folder: {filename}")
                    else:
                        logging.debug(f"âœ… Saved {command_type} image in {subfolder_name}: {filename}")
                else:
                    logging.warning(f"âš ï¸ Failed to save inspection image (async): {full_path}")
            except Exception as e:
                logging.warning(f"âš ï¸ Async inspection image save failed for {full_path}: {e}")
            finally:
                self._image_save_queue.task_done()

    def _queue_async_image_write(self, frame, full_path: str, command_type: str, subfolder_name: str, is_die_count_mode: bool):
        """Queue image write for async disk IO; fallback to sync if queue is full."""
        try:
            frame_copy = frame.copy()
            self._image_save_queue.put_nowait((frame_copy, full_path, command_type, subfolder_name, is_die_count_mode))
            return True
        except queue.Full:
            logging.warning("âš ï¸ Async save queue is full; falling back to synchronous image save")
        except Exception as e:
            logging.warning(f"âš ï¸ Could not queue async image save ({full_path}): {e}")

        # Fallback path preserves image persistence in overload/error scenarios.
        try:
            return bool(cv2.imwrite(full_path, frame))
        except Exception:
            return False
    
    def save_inspection_image(self, frame, subfolder_name, pos_str="", reason="", command_type="INSP_TEST", async_save=False):
        """
        Save inspection image for INSP_TEST or INSP_SKIP with POS-based naming.
        
        Filename format: {POS}.png (e.g., X2Y4.png)
        
        Args:
            frame: Image frame to save
            subfolder_name: 'active_die' for INSP_TEST or 'non_active_die' for INSP_SKIP
            pos_str: Position string (e.g., "X2Y4")
            reason: Reason for capture (e.g., "violations_detected", "missing_ink_dot")
            command_type: Command that triggered capture ('INSP_TEST' or 'INSP_SKIP')
        
        Returns:
            Tuple of (success: bool, filename: str, full_path: str)
        """
        try:
            if frame is None:
                logging.warning(f"âš ï¸ Cannot save inspection image: frame is None")
                return False, "", ""
            
            # Get wafer folder from session info
            wafer_folder = self.session_info.get("wafer_folder") if self.session_info else None
            if async_save:
                if not wafer_folder:
                    logging.warning("âš ï¸ Cannot queue inspection image save: wafer_folder is missing")
                    return False, "", ""
            else:
                if not wafer_folder or not os.path.isdir(wafer_folder):
                    logging.warning("âš ï¸ Cannot save inspection image: wafer_folder not available or invalid")
                    return False, "", ""
            
            # Decide save folder based on inspection mode:
            # - Die Count (IDC): save directly into the wafer folder under the lot folder
            # - IDI (inspection commands): save into wafer_folder/<subfolder_name>
            is_die_count_mode = getattr(self, '_current_inspection_mode', None) == "Die Count"
            if is_die_count_mode:
                # Save IDC images into wafer_folder/images
                target_dir = os.path.join(wafer_folder, "images")
            else:
                # For INSP_TEST / INSP_SKIP we keep legacy behavior: active_die / non_active_die
                target_dir = os.path.join(wafer_folder, subfolder_name)
            if not async_save:
                os.makedirs(target_dir, exist_ok=True)
            
            # Use POS-based filename when available, for example X8Y0.png.
            pos_clean = str(pos_str or '').strip().upper()
            if pos_clean:
                filename = f"{pos_clean}.png"
            else:
                timestamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
                filename = f"inspection_{timestamp}.png"

            full_path = os.path.join(target_dir, filename)

            # Write the live box-result sidecar before the actual save so it tracks
            # the visible state immediately, not after the file is already on disk.
            self._write_live_location_count_file(full_path, frame=frame)

            # Save image (optionally async for FPS-sensitive command flow)
            if async_save:
                success = self._queue_async_image_write(frame, full_path, command_type, subfolder_name, is_die_count_mode)
            else:
                success = cv2.imwrite(full_path, frame)
            if success:
                if is_die_count_mode:
                    logging.debug(f"âœ… Saved {command_type} image to wafer folder: {filename}")
                else:
                    logging.debug(f"âœ… Saved {command_type} image in {subfolder_name}: {filename}")

                # Log image capture details to wafer.log with reason
                log_msg = f"[{command_type}] Image captured: {filename} (POS={pos_str}, {reason})"
                logging.debug(log_msg)

                return True, filename, full_path
            else:
                logging.warning(f"âš ï¸ Failed to save inspection image: {full_path}")
                return False, "", ""
        
        except Exception as e:
            logging.exception(f"âŒ Error saving inspection image: {e}")
            return False, "", ""
    
    def _on_worker_result(self, drawn, detections, ref_box_from_model, raw_frame):
        try:
            logging.info(f"[_on_worker_result] ENTRY: drawn shape={drawn.shape if drawn is not None else None}, detections={len(detections) if detections else 0}")
            
            # Track detection capability
            self.frame_since_load += 1
            if detections and len(detections) > 0:
                self.detection_count += len(detections)
                self.can_detect = True
                logging.info(f"[_on_worker_result] Model detected {len(detections)} objects")
                # Update status to show detection is working
                if self.model_status_lbl.text():
                    current_text = self.model_status_lbl.text()
                    if "Testing" in current_text or "No Detections" in current_text:
                        device_type = 'GPU' if 'GPU' in current_text else 'CPU'
                        self.model_status_lbl.setText(
                            f"Model: Loaded âœ… ({device_type})"
                        )

            
            ref1_for_visual = self._saved_ref_box1 or ref_box_from_model
            self.ref_lbl.setText("Reference: Set" if ref1_for_visual else "Reference: Not set")

            img_shape = drawn.shape[:2] if drawn is not None else None
            self._proj_pairs_cache = []

            filtered_detections = filter_detections_by_class_confidence(
                detections or [],
                ink_conf_pct=float(self.conf_spin.value()),
                shape_conf_pct=float(self.shape_conf_spin.value()),
            )

            filtered_detections = apply_iou_nms(
                filtered_detections,
                IOU_NMS_THRESHOLD
            )
            
            small_min = float(self._small_range_min) if hasattr(self, '_small_range_min') else SMALL_MIN_DEFAULT
            small_max = float(self._small_range_max) if hasattr(self, '_small_range_max') else SMALL_MAX_DEFAULT
            
            violations = find_bad_inking_pairs(
                filtered_detections,
                ref1_for_visual,
                img_shape,
                small_min_pct=small_min,
                small_max_pct=small_max,
                detect_intersect=self.detect_intersect_check.isChecked(),
                detect_shape=self.detect_shape_check.isChecked(),
                detect_small=self.detect_small_check.isChecked(),
                control_map_name=(getattr(self, '_wafer_control_map_name', None) or (self.session_info.get("mask_set") if self.session_info else None)),
                command_name="INSP_TEST",
                reink_mode_active=bool(getattr(self, '_reink_mode_active', False))
            )

            # Store detection state for inspection commands (INSP_TEST, INSP_SKIP)
            self._last_detection_violations = violations
            self._last_frame_detections = filtered_detections

            has_violation = any(violations.values())

            drawn_final = drawn.copy()

            # DEBUG: If FORCE_DRAW_RAW=1 in env, draw raw model detections in bright cyan
            try:
                if os.environ.get("FORCE_DRAW_RAW", "0") == "1":
                    for ridx, rdet in enumerate(detections or []):
                        try:
                            rcls, rconf, rarea, rbox = rdet[0], rdet[1], rdet[2], rdet[3]
                        except Exception:
                            continue
                        try:
                            rx1, ry1, rx2, ry2 = map(int, rbox)
                            dbg_col = (255, 255, 0)  # cyan (BGR)
                            cv2.rectangle(drawn_final, (rx1, ry1), (rx2, ry2), dbg_col, getattr(self, 'BOX_THICK', 1))
                            dbg_label = f"RAW {normalize_class(rcls)} {int(float(rconf)*100)}%"
                            txt_x = max(3, rx1)
                            txt_y = max(15, ry1 - 5)
                            cv2.rectangle(drawn_final, (txt_x - 2, txt_y - 14), (txt_x + 220, txt_y + 2), dbg_col, -1)
                            cv2.putText(drawn_final, dbg_label, (txt_x, txt_y), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 0, 0), 1, cv2.LINE_AA)
                        except Exception:
                            continue
                    logging.info("[DRAW_DETECTIONS] FORCE_DRAW_RAW: Drew raw detections")
            except Exception as e:
                logging.exception(f"[DRAW_DETECTIONS] FORCE_DRAW_RAW error: {e}")

            # Debug: log detection state
            logging.info(f"[DRAW_DETECTIONS] Total filtered_detections: {len(filtered_detections) if filtered_detections else 0}")
            
            # Draw EACH detection with its own box
            if filtered_detections and len(filtered_detections) > 0:
                try:
                    for idx, det in enumerate(filtered_detections):
                        try:
                            # Extract detection info
                            if not det or len(det) < 4:
                                logging.debug(f"[DRAW_DETECTIONS] Det {idx}: Invalid format")
                                continue
                            
                            _cls, _conf, _area, box = det[0], det[1], det[2], det[3]
                            ncls = normalize_class(_cls)
                            
                            # Skip non-detection classes
                            if ncls not in ("shape", "ink_dot"):
                                logging.debug(f"[DRAW_DETECTIONS] Det {idx}: Skipping {ncls}")
                                continue

                            # Determine color
                            if ncls == "shape":
                                box_color = (255, 0, 255)  # magenta
                            else:
                                box_color = (0, 255, 0)    # green for ink_dot

                            # Get box coordinates
                            x1, y1, x2, y2 = map(int, box)
                            h_img, w_img = drawn_final.shape[:2]
                            
                            # Clamp to image bounds
                            x1 = max(0, min(w_img - 1, x1))
                            x2 = max(0, min(w_img - 1, x2))
                            y1 = max(0, min(h_img - 1, y1))
                            y2 = max(0, min(h_img - 1, y2))
                            
                            # Ensure valid box
                            if x2 <= x1 or y2 <= y1:
                                logging.debug(f"[DRAW_DETECTIONS] Det {idx}: Invalid coords after clamp")
                                continue
                            
                            # Draw the box
                            cv2.rectangle(drawn_final, (x1, y1), (x2, y2), box_color, getattr(self, 'BOX_THICK', 1))
                            logging.info(f"[DRAW_DETECTIONS] Det {idx}: Drew {ncls} box at ({x1},{y1})-({x2},{y2}) color={box_color}")
                            
                            # Draw label with background
                            try:
                                label = f"{ncls} {int(_conf*100)}%"
                                (lw, lh), baseline = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
                                label_y = max(15, y1 - 5)
                                label_x = max(3, x1)
                                cv2.rectangle(drawn_final, (label_x - 2, label_y - lh - 2), (label_x + lw + 2, label_y + 2), box_color, -1)
                                cv2.putText(drawn_final, label, (label_x, label_y), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 1, cv2.LINE_AA)
                            except Exception as e:
                                logging.debug(f"[DRAW_DETECTIONS] Det {idx}: Label error: {e}")

                            # Record timestamp when an ink dot or shape is detected inside or intersecting ref1
                            try:
                                if ncls in ('ink_dot', 'inkdot', 'shape') and ref1_for_visual:
                                    from Inking_Detection_1 import is_fully_inside, intersects_excluding_same_side, NEAR_EPS
                                    try:
                                        inside = is_fully_inside(box, ref1_for_visual, eps=NEAR_EPS)
                                    except Exception:
                                        inside = False
                                    try:
                                        intersecting = intersects_excluding_same_side(box, ref1_for_visual, 1.0, NEAR_EPS)
                                    except Exception:
                                        intersecting = False

                                    # Record separate timestamps for ink vs shape detections so
                                    # INSP_TEST (ink-only) and INSP_SKIP (ink or shape) can rely
                                    # on the correct event without mixing.
                                    now_ts = time.time()
                                    if ncls in ('ink_dot', 'inkdot'):
                                        if inside:
                                            self._last_inside_ink_ts = now_ts
                                            logging.info(f"[_on_worker_result] ðŸ“Œ Recorded _last_inside_ink_ts={self._last_inside_ink_ts} (inside={inside})")
                                    elif ncls == 'shape':
                                        if inside or intersecting:
                                            self._last_inside_shape_ts = now_ts
                                            logging.info(f"[_on_worker_result] ðŸ“Œ Recorded _last_inside_shape_ts={self._last_inside_shape_ts} (inside={inside}, intersect={intersecting})")
                                    # For backward compatibility, maintain legacy timestamp for any qualifying detection
                                    if inside or intersecting:
                                        self._last_inside_pass_ts = now_ts
                            except Exception:
                                pass
                        
                        except Exception as e:
                            logging.exception(f"[DRAW_DETECTIONS] Det {idx}: Exception: {e}")
                            continue
                    
                    logging.info(f"[DRAW_DETECTIONS] âœ… Completed drawing all detections")
                except Exception as e:
                    logging.exception(f"[DRAW_DETECTIONS] Exception in detection loop: {e}")
            else:
                logging.info(f"[DRAW_DETECTIONS] âš ï¸  No filtered_detections to draw")

            # Now overlay RED violation boxes on top
            drawn_final = apply_red_override(
                drawn_final,
                violations,
                self.ink_masks,
                filtered_detections,
                box_thick=getattr(self, 'BOX_THICK', 1)
            )

            # Debug: log raw and filtered detections to help troubleshoot missing boxes
            try:
                logging.debug("Raw detections: %s", [(normalize_class(c), float(conf)) for c, conf, _, _ in (detections or [])])
                logging.debug("Filtered detections: %s", [(normalize_class(c), float(conf)) for c, conf, _, _ in filtered_detections])
            except Exception:
                pass

            # FALLBACK: If UI drawing produced no boxes but raw detections exist, show detector's original frame
            # This ensures boxes are always visible when model detects them
            if (not filtered_detections or len(filtered_detections) == 0) and (detections and len(detections) > 0):
                logging.warning(f"[DRAW_DETECTIONS] FALLBACK: No filtered boxes but {len(detections)} raw detections exist. Using detector's original drawn frame.")
                drawn_final = drawn.copy()
                # Re-apply red violations on top of detector frame
                drawn_final = apply_red_override(
                    drawn_final,
                    violations,
                    self.ink_masks,
                    detections,
                    box_thick=getattr(self, 'BOX_THICK', 1)
                )

            # FORCE MODE: If env var FORCE_SHOW_ALL_BOXES=1, draw all raw detections in bright yellow
            try:
                if os.environ.get("FORCE_SHOW_ALL_BOXES", "0") == "1" and detections:
                    for det in detections:
                        try:
                            fcls, fconf, farea, fbox = det[0], det[1], det[2], det[3]
                            fx1, fy1, fx2, fy2 = map(int, fbox)
                            # Bright yellow for forced draw
                            cv2.rectangle(drawn_final, (fx1, fy1), (fx2, fy2), (0, 255, 255), getattr(self, 'BOX_THICK', 1))
                            flabel = f"FORCE {normalize_class(fcls)} {int(fconf*100)}%"
                            cv2.putText(drawn_final, flabel, (fx1, max(15, fy1-5)), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 255), getattr(self, 'BOX_THICK', 1), cv2.LINE_AA)
                            logging.info(f"[DRAW_DETECTIONS] FORCE_SHOW_ALL_BOXES: Drew {flabel}")
                        except Exception as e:
                            logging.debug(f"[DRAW_DETECTIONS] FORCE error: {e}")
            except Exception as e:
                logging.exception(f"[DRAW_DETECTIONS] FORCE_SHOW_ALL_BOXES error: {e}")

            # Determine defect type and extract accuracy/size info BEFORE drawing ref box
            defect_type = "unknown"
            etx_code = None
            accuracy = None
            size_val = None
            
            if violations.get("small"):
                defect_type = "small"
                etx_code = 4
                # Extract accuracy from first small violation detection
                if violations["small"] and filtered_detections:
                    for det in filtered_detections:
                        # det is tuple: (cls_name, conf, area_pct, box)
                        if len(det) > 1:
                            conf = det[1]  # confidence value 0-1
                            accuracy = conf * 100.0
                            break
                    # Calculate average size as percentage of ref1 box
                    if violations["small"] and ref1_for_visual:
                        # Calculate ref1 area
                        x1_ref, y1_ref, x2_ref, y2_ref = ref1_for_visual
                        ref1_area = (x2_ref - x1_ref) * (y2_ref - y1_ref)
                        if ref1_area > 0:
                            total_area = 0
                            for ink_box, _ in violations["small"]:
                                x1, y1, x2, y2 = ink_box
                                area = (x2 - x1) * (y2 - y1)
                                total_area += area
                            avg_ink_area = total_area / len(violations["small"])
                            size_val = (avg_ink_area / ref1_area) * 100.0  # percentage of ref1
                        
            elif violations.get("intersect"):
                defect_type = "intersect"
                etx_code = 5
                # Extract accuracy from first intersect violation detection
                if filtered_detections:
                    for det in filtered_detections:
                        # det is tuple: (cls_name, conf, area_pct, box)
                        if len(det) > 1:
                            conf = det[1]  # confidence value 0-1
                            accuracy = conf * 100.0
                            break
                            
            elif violations.get("shapes"):
                defect_type = "shape"
                etx_code = 6
                # Extract accuracy from first shape violation detection
                if filtered_detections:
                    for det in filtered_detections:
                        # det is tuple: (cls_name, conf, area_pct, box)
                        if len(det) > 1:
                            conf = det[1]  # confidence value 0-1
                            accuracy = conf * 100.0
                            break
            
            elif violations.get("missing"):
                # ETX=7: Missing violation
                defect_type = "missing"
                etx_code = 7
                # Get grayscale coverage from stored value if available
                size_val = getattr(self, '_current_violation_size', None)
                
                # Get detected greyscale range for display in white text box (not red indicator)
                if self.detector and ref1_for_visual:
                    gray_coverage = getattr(self, '_current_gray_coverage', None)
                    detected_min, detected_max = self.detector.get_greyscale_intensity_range(
                        drawn_final, ref1_for_visual[0], ref1_for_visual[1], ref1_for_visual[2], ref1_for_visual[3]
                    )
                    if detected_min is not None and detected_max is not None and gray_coverage is not None:
                        # Store for later use in _draw_ref1_box
                        self._current_detected_min_pct = detected_min
                        self._current_detected_max_pct = detected_max
            
            # Only set violation state if violations actually exist
            if has_violation:
                # Store ETX state for display
                self._current_etx_code = etx_code
                self._current_violation_type = defect_type
                self._current_violation_accuracy = accuracy
                self._current_violation_size = size_val
            else:
                # Clear violation state when no violations detected
                self._current_etx_code = None
                self._current_violation_type = None
                self._current_violation_accuracy = None
                self._current_violation_size = None

            # Grid is only drawn in Die Count mode
            if getattr(self, '_current_inspection_mode', None) == "Die Count" and self.grid_check.isChecked() and ref1_for_visual:
                if (self._saved_ref_box2 is not None and self._saved_ref_box3 is not None):
                    self._draw_idc_grid(drawn_final, self._saved_ref_box1, self._saved_ref_box2, self._saved_ref_box3)
                else:
                    self._draw_centered_grid(drawn_final, ref1_for_visual)
            
            if ref1_for_visual:
                # Draw ref box in RED if violations exist, otherwise use default color
                self._draw_ref1_box(drawn_final, ref1_for_visual,
                                   etx_code=self._current_etx_code,
                                   violation_type=self._current_violation_type,
                                   accuracy=self._current_violation_accuracy,
                                   size=self._current_violation_size,
                                   coverage=getattr(self, '_current_gray_coverage', None))

            self._draw_handles_if_needed(drawn_final)

            # Always draw detection counts (shapes / ink dots) on top-left of frame
            try:
                _draw_detection_counts(drawn_final, filtered_detections)
            except Exception:
                logging.exception("Failed to draw detection counts")

            self.last_drawn = drawn_final.copy()
            self.last_results = (detections, self._saved_ref_box1, violations)

            logging.info(f"[_on_worker_result] BEFORE DISPLAY: drawn_final shape={drawn_final.shape}, has_violation={has_violation}, will show_frame")

            if not has_violation:
                self._show_frame(drawn_final)
                return
            
            logging.warning(f"ðŸš¨ Bad inking detected ({defect_type}) ETX={etx_code}")

            self._violation_frame = drawn_final.copy()

            # NOTE: Do NOT save violation images or show popups here for general
            # (non-inspection) violations. Per new behaviour, saving, thumbnail
            # addition and popup display must only occur when an inspection
            # command (`INSP_TEST` / `INSP_SKIP`) has returned FAIL and the
            # inspection handler (`_handle_inspection_failure`) is invoked.
            logging.info("â„¹ï¸ Violation detected â€” deferring popup/save to inspection handlers when applicable")

            # NOTE: previous behavior for "collect only on violation" removed.

            # âœ… Model stays loaded until END_LOT command - do NOT unload on violation
            self.detect_paused = True
            self.detect_frame_snapped = True

            self.warning_lbl.setText(
                "Bad Inking Detected"
            )
            self.continue_btn.setEnabled(False)
            self._update_warning_visibility()

            self._show_frame(self._violation_frame)

            # Cache violation frame and timestamp so inspection commands can reuse exact frame
            try:
                self._last_violation_frame = self._violation_frame.copy()
                self._last_violation_ts = time.time()
            except Exception:
                self._last_violation_frame = self._violation_frame
                self._last_violation_ts = time.time()

            # Emit popup ONLY when INSP_TEST/INSP_SKIP is being processed (inspection_in_progress=True)
            # For normal violations (no command), suppress popup - show only in UI/thumbnail
            # The violation frame is still saved to folder in both cases.
            try:
                # Do not emit worker popup here. Inspection command handling
                # (_handle_inspection_failure) will display popup and save
                # images when the command processing determines a FAIL result.
                if getattr(self, '_inspection_in_progress', False):
                    logging.info("â„¹ï¸ Inspection in progress â€” inspection handler will manage popup/save if result=F")
                else:
                    logging.info("â„¹ï¸ Normal violation â€” popup/save suppressed (no inspection command)")
            except Exception:
                logging.exception("Failed to log violation handling decision")

        except Exception as e:
            logging.exception("_on_worker_result failed: %s", e)

    def _resume_detection(self):
        try:
            logging.info("ðŸ”„ Resuming detection (load model if not already loaded)")

            # Load model only if it isn't already loaded. Violations should not
            # unload the model; END_LOT handling is responsible for unloading.
            if getattr(self, 'detector', None) is None:
                logging.info("Model not loaded - loading model now")
                self._load_model()
            else:
                logging.info("Model already loaded - skipping load")

            if self._saved_ref_box1 and getattr(self, 'detector', None):
                try:
                    self.detector.set_reference_box(self._saved_ref_box1)
                except Exception:
                    logging.warning("Failed to set reference box on detector during resume")

            self.detect_paused = False
            self.detect_frame_snapped = False

            self.warning_lbl.setText("")
            self.continue_btn.setEnabled(False)
            self._update_warning_visibility()

            logging.info("âœ… Detection resumed")

        except Exception as e:
            logging.exception("Resume detection failed: %s", e)

    def _on_worker_idle(self):
        self.worker_busy = False

    def _on_update_frame(self):
        frame = self.camera.get_frame()
        if frame is None:
            if not hasattr(self, '_frame_none_count'):
                self._frame_none_count = 0
                self._frame_none_first_time = time.time()
            self._frame_none_count += 1
            if self._frame_none_count % 300 == 1:  # Log every 5 seconds (assuming 60 fps)
                logging.warning(f"âš ï¸ [Frame Update] get_frame() returned None {self._frame_none_count} times (first seen {time.time() - self._frame_none_first_time:.1f}s ago)")
            return

        if hasattr(self, '_frame_none_count') and self._frame_none_count > 0:
            logging.info(f"âœ… [Frame Update] Frame stream recovered after {self._frame_none_count} None returns")
            self._frame_none_count = 0

        if not isinstance(frame, np.ndarray):
            logging.warning("âš ï¸ [Frame Update] frame is not a numpy array; skipping this frame")
            return

        if frame.size == 0 or frame.ndim not in (2, 3):
            logging.warning(f"âš ï¸ [Frame Update] invalid frame shape {getattr(frame, 'shape', None)}; skipping")
            return

        if frame.size > 8_000_000:
            scale = math.sqrt(8_000_000.0 / float(frame.size))
            new_w = max(1, int(round(frame.shape[1] * scale)))
            new_h = max(1, int(round(frame.shape[0] * scale)))
            logging.warning(
                "âš ï¸ [Frame Update] frame too large (%dx%d, %d pixels); resizing to %dx%d before blur/QImage conversion",
                frame.shape[1], frame.shape[0], frame.size, new_w, new_h,
            )
            frame = cv2.resize(frame, (new_w, new_h), interpolation=cv2.INTER_AREA)

        self.frame_id += 1
        current_frame_id = self.frame_id
        frame_ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]

        self._last_display_frame = frame
        self._last_frame_shape = frame.shape[:2]

        if self.view_cx is None or self.view_cy is None:
            h, w = self._last_frame_shape
            self.view_cx = w / 2.0
            self.view_cy = h / 2.0

        self.frame_count += 1
        now_ts = time.time()
        if now_ts - self.last_fps_time >= 1.0:
            fps = self.frame_count / (now_ts - self.last_fps_time)
            self.fps_lbl.setText(f"FPS:{fps:.2f}")
            self.frame_count = 0
            self.last_fps_time = now_ts

        variance, blur_pct = utils.calculate_blur_percentage(frame)
        self._last_sharpness_pct = float(blur_pct)
        self.blur_lbl.setText(f"Blur Score:{variance:.2f} ({blur_pct:.1f}% sharp)")
        
        # Track blur variance for ETX checking in command responses
        self._last_blur_variance = variance
        if self.detector is None:
            light = frame.copy()

            ref1_for_visual = self._saved_ref_box1
            # Grid only shown in Die Count mode
            is_die_count_mode = getattr(self, '_current_inspection_mode', None) == "Die Count"
            allow_grid_now = is_die_count_mode and self.grid_check.isChecked() and not self._hide_prev_grid
            self._proj_pairs_cache = []

            # Draw grid only in Die Count mode when enabled (FIRST, so ref box draws on top)
            if allow_grid_now:
                if is_die_count_mode and self._saved_ref_box1 is not None:
                    self._draw_die_count_grid(light)
            self._draw_handles_if_needed(light)
            violation_type = 'missing' if self._ref_box_turn_red else None
            self._draw_ref1_box(light, self._saved_ref_box1, violation_type=violation_type)

            show_ref_overlays = True
            if is_die_count_mode:
                show_ref_overlays = not bool(getattr(self, '_die_count_greyscale_results', {}) or {})
            if show_ref_overlays:
                if self._saved_ref_box2 is not None:
                    self._draw_ref_box(light, self._saved_ref_box2, label="")
                if self._saved_ref_box3 is not None:
                    self._draw_ref_box(light, self._saved_ref_box3, label="")

            if self._saved_ref_box1 is None:
                self._draw_hint(light)
                self._try_autoload_model()

            self.ref_lbl.setText("Reference: Set" if self._saved_ref_box1 else "Reference: Not set")
            self._show_frame(light)
            return

        self.detector.set_thresholds(
            conf_threshold=float(self.conf_spin.value()),
            area_threshold=float(self.area_spin.value()),
            blur_threshold=float(self.blur_spin.value())
        )

        # Update GPU/Model status based on functional state
        # (removed GPU/Model Usage labels per user request - too confusing)

        light_frame = frame.copy()

        ref1_for_visual = self._saved_ref_box1 or getattr(self.detector, "ref_box", None)
        # Grid is only drawn in Die Count mode
        is_die_count_mode = getattr(self, '_current_inspection_mode', None) == "Die Count"
        allow_grid_now = is_die_count_mode and self.grid_check.isChecked() and not self._hide_prev_grid
        self._proj_pairs_cache = []

        # Draw grid only in Die Count mode when enabled (FIRST, so ref box draws on top)
        if allow_grid_now:
            if is_die_count_mode and self._saved_ref_box1 is not None:
                self._draw_die_count_grid(light_frame, draw_stats=True)
        self._draw_handles_if_needed(light_frame)

        # Draw reference boxes AFTER grid so they stay on top and visible
        if self._saved_ref_box1 is not None:
            violation_type = 'missing' if self._ref_box_turn_red else None
            self._draw_ref1_box(light_frame, self._saved_ref_box1, violation_type=violation_type)

        show_ref_overlays = True
        if is_die_count_mode:
            show_ref_overlays = not bool(getattr(self, '_die_count_greyscale_results', {}) or {})
        if show_ref_overlays:
            if self._saved_ref_box2 is not None:
                self._draw_ref_box(light_frame, self._saved_ref_box2, label="")
            if self._saved_ref_box3 is not None:
                self._draw_ref_box(light_frame, self._saved_ref_box3, label="")

        self.ref_lbl.setText(
            "Reference: Set" if getattr(self.detector, "ref_locked", False) else "Reference: Not set"
        )

        self._show_frame(light_frame)
    
    def _get_blue_boxes_visibility(self, insp_location_str: str) -> dict:
        """Calculate which blue boxes should be visible based on CMAP colors.

        Args:
            insp_location_str: Location string like "X9Y6" from INSP command

        Returns:
            dict: {'visible': [(col, row), ...], 'hidden': [(col, row), ...]}

        Rules:
        - RED or GREY in CMAP -> HIDE the blue box
        - PURPLE, BLUE, or CYAN -> SHOW the blue box

        Also updates _current_insp_hidden_cells for CMAP visualization marking.
        """
        result = {'visible': [], 'hidden': []}
        
        try:
            # Parse location: X9Y6
            if not insp_location_str or 'X' not in insp_location_str or 'Y' not in insp_location_str:
                logging.debug(f"Invalid location format: {insp_location_str}")
                return result
            
            x_idx = insp_location_str.index('X')
            y_idx = insp_location_str.index('Y')
            start_col = int(insp_location_str[x_idx+1:y_idx])
            start_row = int(insp_location_str[y_idx+1:])
            
            # Get grid WxH from CMAP canvas if available
            cmap_viz_window = getattr(self, '_cmap_viz_window', None)
            if not cmap_viz_window or not cmap_viz_window.canvas:
                logging.debug("CMAP window not available for visibility check")
                return result
            
            canvas = cmap_viz_window.canvas
            
            # Get WxH dimensions from config or calculate from Ref2
            try:
                wxh_str = str(self.config.get('idc', {}).get('wxh', '9x5')).lower()
                w, h = map(int, wxh_str.split('x'))
            except Exception as e:
                logging.debug(f"Could not parse WxH, defaulting to 9x5: {e}")
                w, h = 9, 5
            
            logging.info(f"ðŸ” Checking CMAP visibility for {insp_location_str}: grid WxH={w}x{h}, base=({start_col},{start_row})")
            
            # Check each blue box position
            for row_offset in range(h):
                for col_offset in range(w):
                    box_col = start_col + col_offset
                    box_row = start_row + row_offset
                    
                    # Query CMAP cell color
                    color = canvas.get_cell_color_category(box_col, box_row)
                    
                    if color in ('red', 'yellow', 'grey'):
                        result['hidden'].append((box_col, box_row))
                        logging.debug(f"  X{box_col}Y{box_row}: {color.upper()} -> HIDE")
                    elif color in ('purple', 'cyan', 'blue', 'green'):
                        result['visible'].append((box_col, box_row))
                        logging.debug(f"  X{box_col}Y{box_row}: {color.upper()} -> SHOW")
                    else:
                        result['hidden'].append((box_col, box_row))
                        logging.debug(f"  X{box_col}Y{box_row}: {color} (UNKNOWN) -> HIDE (safe)")
            
            # Store hidden cells for CMAP visualization (mark visible boxes with 'T')
            self._current_insp_hidden_cells = set(result['hidden'])
            logging.info(f"IDC box visibility: {len(result['visible'])} visible, {len(result['hidden'])} hidden | Hidden: {sorted(result['hidden'])}")
            return result
            
        except Exception as e:
            logging.error(f"Error calculating blue box visibility: {e}", exc_info=True)
            self._current_insp_hidden_cells = set()
            return result
    
    def _mark_cmap_position_tested(self, pos_str: str):
        """Mark a position in the CMAP visualization as tested (green).
        
        Position format: "XCOLYRROW" (e.g., "X20Y0" = col=20, row=0)
        Also supports: "ROW,COL" or "ROW-COL"
        
        IMPORTANT: Caches positions for when CMAP window is opened later.
        """
        try:
            # Initialize cache if needed
            if not hasattr(self, '_tested_positions_cache'):
                self._tested_positions_cache = set()
            
            if not pos_str:
                logging.debug("No position provided for CMAP marking")
                return
            
            pos_clean = str(pos_str).strip().upper()
            row = None
            col = None
            
            # Format 1: "XCOLUMNYRROW" (e.g., "X20Y0" = col=20, row=0 â†’ (0, 20))
            if 'X' in pos_clean and 'Y' in pos_clean:
                try:
                    x_idx = pos_clean.index('X')
                    y_idx = pos_clean.index('Y')
                    col_str = pos_clean[x_idx+1:y_idx]
                    row_str = pos_clean[y_idx+1:]
                    col = int(col_str)
                    row = int(row_str)
                    logging.debug(f"Parsed XY format: X{col}Y{row} â†’ ({row}, {col})")
                except (ValueError, IndexError) as e:
                    logging.debug(f"Could not parse XY format: {e}")
            
            # Format 2: "ROW,COL" (e.g., "5,3")
            if row is None or col is None:
                if ',' in pos_clean:
                    parts = pos_clean.split(',')
                    if len(parts) == 2:
                        try:
                            row = int(parts[0].strip())
                            col = int(parts[1].strip())
                            logging.debug(f"Parsed comma format: row={row}, col={col}")
                        except ValueError:
                            pass
            
            # Format 3: "ROW-COL" (e.g., "5-3")
            if row is None or col is None:
                if '-' in pos_clean and not pos_clean.startswith('-'):
                    parts = pos_clean.split('-')
                    if len(parts) == 2:
                        try:
                            row = int(parts[0].strip())
                            col = int(parts[1].strip())
                            logging.debug(f"Parsed dash format: row={row}, col={col}")
                        except ValueError:
                            pass
            
            # If we found row and col, check current CMAP color before marking
            if row is not None and col is not None:
                # Check if CMAP location is RED or GREY - if so, skip marking (keep RED, don't turn green)
                try:
                    viz_window = getattr(self, '_cmap_viz_window', None)
                    if not viz_window:
                        for widget in QtWidgets.QApplication.topLevelWidgets():
                            if isinstance(widget, CMAPVisualizerWindow):
                                viz_window = widget
                                break
                    
                    if viz_window:
                        canvas = getattr(viz_window, 'canvas', None)
                        if canvas:
                            color = canvas.get_cell_color_category(col, row)
                            if color in ('red', 'grey'):
                                logging.info(f"ðŸ›‘ Position ({col}, {row}) is {color.upper()} at CMAP - SKIPPING mark as tested (keep RED)")
                                return  # Don't mark RED/GREY positions as tested
                except Exception as e:
                    logging.debug(f"Could not check CMAP color: {e}")
                
                # **CACHE THE POSITION**
                self._tested_positions_cache.add((col, row))
                logging.info(f"ðŸ’¾ Cached CMAP position ({col}, {row}) - Cache size: {len(self._tested_positions_cache)}")
                
                # Try to get stored CMAP window reference
                viz_window = getattr(self, '_cmap_viz_window', None)
                
                # If no stored reference, search for open CMAPVisualizerWindow instances
                if not viz_window:
                    logging.debug("No stored CMAP window reference, searching for open windows...")
                    try:
                        for widget in QtWidgets.QApplication.topLevelWidgets():
                            if isinstance(widget, CMAPVisualizerWindow):
                                viz_window = widget
                                logging.info(f"Found open CMAP window via widget search")
                                break
                    except Exception as e:
                        logging.debug(f"Could not search for open windows: {e}")
                
                # If window exists NOW, mark immediately
                if viz_window:
                    canvas = getattr(viz_window, 'canvas', None)
                    if canvas:
                        canvas.mark_position_tested(row, col)  # Function expects (row, col), stores as (col, row)
                        viz_window.repaint()
                        logging.info(f"âœ… CMAP position marked tested IMMEDIATELY: ({col}, {row}) from input: {pos_str}")
                    else:
                        logging.debug("Window exists but no canvas")
                else:
                    logging.info(f"â³ CMAP window not open YET - position cached and will be applied when window opens: ({col}, {row})")
            else:
                logging.warning(f"âš ï¸ Could not parse CMAP position from: {pos_str}")
                
        except Exception as e:
            logging.error(f"Error marking CMAP position: {e}")
    
    def _change_bp_markers_to_t_at_insp_location(self, pos_str: str):
        """Change B (Cyan) and P (Purple) color markers to T within INSP location area.
        
        When INSP command arrives at a location (e.g., X5Y3), change all B and P cells
        to T markers within that region (location-related, inside wxh size).
        
        This visually marks which B and P cells were inspected and passed.
        """
        try:
            if not pos_str:
                return
            
            # Parse INSP location (same format as _mark_cmap_position_tested)
            pos_clean = str(pos_str).strip().upper()
            insp_col = None
            insp_row = None
            
            # Format: "XCOLYRROW" (e.g., "X5Y3" = col=5, row=3)
            if 'X' in pos_clean and 'Y' in pos_clean:
                try:
                    x_idx = pos_clean.index('X')
                    y_idx = pos_clean.index('Y')
                    col_str = pos_clean[x_idx+1:y_idx]
                    row_str = pos_clean[y_idx+1:]
                    insp_col = int(col_str)
                    insp_row = int(row_str)
                except (ValueError, IndexError):
                    return
            
            if insp_col is None or insp_row is None:
                return
            
            # Check if CMAP window is open
            viz_window = getattr(self, '_cmap_viz_window', None)
            if not viz_window:
                for widget in QtWidgets.QApplication.topLevelWidgets():
                    if isinstance(widget, CMAPVisualizerWindow):
                        viz_window = widget
                        break
            
            if not viz_window or not hasattr(viz_window, 'canvas'):
                logging.debug(f"CMAP window not open for T marker update at {pos_str}")
                return
            
            canvas = viz_window.canvas
            if not canvas or not hasattr(canvas, 'grid_data'):
                return
            
            # Get grid dimensions
            num_rows = len(canvas.grid_data)
            num_cols = len(canvas.grid_data[0]) if num_rows > 0 else 0
            
            if insp_row < 0 or insp_row >= num_rows or insp_col < 0 or insp_col >= num_cols:
                logging.warning(f"INSP location {pos_str} outside grid bounds ({num_cols}x{num_rows})")
                return
            
            # Mark B and P cells at this location with T overlay
            # Create a new set or update existing to mark these cells as T
            if not hasattr(canvas, 'insp_t_markers'):
                canvas.insp_t_markers = set()
            
            changed_count = 0
            
            # Get original character at INSP location
            orig_char = canvas.grid_data[insp_row][insp_col] if insp_col < len(canvas.grid_data[insp_row]) else '.'
            
            # Only proceed if location is B (Cyan) or P (Purple equivalent) - check original grid
            if canvas.original_grid_data and insp_row < len(canvas.original_grid_data):
                orig_grid_char = canvas.original_grid_data[insp_row][insp_col] if insp_col < len(canvas.original_grid_data[insp_row]) else '.'
                
                # Change to T if:
                # - Current is 'T' (Cyan/B) OR
                # - Original was 'X' or 'T' (P/Purple equivalent)
                if orig_char.upper() == 'T' or orig_grid_char.upper() in ('X', 'T'):
                    canvas.insp_t_markers.add((insp_col, insp_row))
                    changed_count += 1
                    logging.info(f"âœ… Marked {pos_str} as T (was {orig_char.upper()}, orig={orig_grid_char.upper()})")
            
            if changed_count > 0:
                viz_window.repaint()
                logging.info(f"ðŸ“ Changed {changed_count} B/P marker(s) to T at INSP location {pos_str}")
        
        except Exception as e:
            logging.debug(f"Error changing B/P markers to T: {e}")
    
    def _show_frame(self, np_img):
        logging.debug(f"[_show_frame] ENTRY: np_img shape={np_img.shape if np_img is not None else None}")
        if np_img is None:
            logging.warning("[_show_frame] np_img is None, returning")
            return

        if not hasattr(self, '_show_frame_call_count'):
            self._show_frame_call_count = 0
            self._show_frame_first_call = time.time()
        
        self._show_frame_call_count += 1
        if self._show_frame_call_count % 300 == 1:  # Log every 5 seconds
            logging.info(f"ðŸ“º [_show_frame] Display updates: {self._show_frame_call_count}, Last shape: {np_img.shape}")

        def _to_bgr_ndarray(x):
            if isinstance(x, np.ndarray):
                if x.ndim == 2:
                    return cv2.cvtColor(x, cv2.COLOR_GRAY2BGR)
                if x.ndim == 3 and x.shape[2] == 3:
                    return x
                if x.ndim == 3 and x.shape[2] == 4:
                    return cv2.cvtColor(x, cv2.COLOR_BGRA2BGR)

 
            w = int(self.video_lbl.width()) or 640
            h = int(self.video_lbl.height()) or 480
            return np.zeros((h, w, 3), dtype=np.uint8)

        bgr = _to_bgr_ndarray(np_img)

        h, w = bgr.shape[:2]

        if self.view_cx is None or self.view_cy is None:
            self.view_cx = w / 2.0
            self.view_cy = h / 2.0

        z = max(1.0, float(self.view_zoom))
        view_w = int(round(w / z))
        view_h = int(round(h / z))
        view_w = max(1, min(w, view_w))
        view_h = max(1, min(h, view_h))

        cx = float(self.view_cx)
        cy = float(self.view_cy)
        half_w = view_w / 2.0
        half_h = view_h / 2.0
        cx = max(half_w, min(w - half_w, cx))
        cy = max(half_h, min(h - half_h, cy))

        x1 = int(round(cx - half_w))
        y1 = int(round(cy - half_h))
        x1 = max(0, min(w - view_w, x1))
        y1 = max(0, min(h - view_h, y1))

        roi = bgr[y1:y1 + view_h, x1:x1 + view_w]

        display_bgr = roi

        if getattr(self, 'video_grayscale_check', None) is not None and self.video_grayscale_check.isChecked():
            display_bgr = cv2.cvtColor(display_bgr, cv2.COLOR_BGR2GRAY)
            display_bgr = cv2.cvtColor(display_bgr, cv2.COLOR_GRAY2BGR)

        # Draw the selected ROI as a blue rectangle before any ref box overlays.
        roi_box = getattr(self, '_roi_box', None)
        if roi_box is not None:
            try:
                rx1, ry1, rx2, ry2 = map(int, roi_box)
                local_x1 = max(0, rx1 - x1)
                local_y1 = max(0, ry1 - y1)
                local_x2 = min(view_w, rx2 - x1)
                local_y2 = min(view_h, ry2 - y1)
                if local_x2 > local_x1 and local_y2 > local_y1:
                    cv2.rectangle(display_bgr, (local_x1, local_y1), (local_x2, local_y2), (255, 0, 0), 2)
            except Exception:
                logging.debug("Failed to draw ROI overlay", exc_info=True)

        # Overlay Die Count grid / ref box directly on the original color image.
        if self._saved_ref_box1 is not None:
            try:
                # Adjust ref box coordinates relative to ROI
                ref_x1, ref_y1, ref_x2, ref_y2 = map(int, self._saved_ref_box1)
                roi_x1, roi_y1 = x1, y1
                
                # Check if ref box overlaps with ROI
                adj_x1 = max(0, ref_x1 - roi_x1)
                adj_y1 = max(0, ref_y1 - roi_y1)
                adj_x2 = min(view_w, ref_x2 - roi_x1)
                adj_y2 = min(view_h, ref_y2 - roi_y1)
                
                if adj_x2 > adj_x1 and adj_y2 > adj_y1:
                    local_ref_box = (adj_x1, adj_y1, adj_x2, adj_y2)

                    is_die_count_mode = getattr(self, '_current_inspection_mode', None) == "Die Count"
                    allow_grid_now = is_die_count_mode and self.grid_check.isChecked() and not self._hide_prev_grid

                    if allow_grid_now:
                        if (self._saved_ref_box2 is not None and self._saved_ref_box3 is not None):
                            self._draw_idc_grid(display_bgr, self._saved_ref_box1, self._saved_ref_box2, self._saved_ref_box3)
                        else:
                            self._draw_centered_grid(display_bgr, local_ref_box)

                    self._draw_ref1_box(
                        display_bgr,
                        local_ref_box,
                        etx_code=getattr(self, '_current_etx_code', None),
                        violation_type=getattr(self, '_current_violation_type', None),
                        accuracy=getattr(self, '_current_violation_accuracy', None),
                        size=getattr(self, '_current_violation_size', None),
                        coverage=getattr(self, '_current_gray_coverage', None),
                    )
            except Exception as e:
                logging.debug(f"[_show_frame] Error drawing colored overlays: {e}")

        if self._alignment_box is not None:
            try:
                ax1, ay1, ax2, ay2 = map(int, self._alignment_box)
                roi_x1, roi_y1 = x1, y1
                adj_x1 = max(0, ax1 - roi_x1)
                adj_y1 = max(0, ay1 - roi_y1)
                adj_x2 = min(view_w, ax2 - roi_x1)
                adj_y2 = min(view_h, ay2 - roi_y1)
                if adj_x2 > adj_x1 and adj_y2 > adj_y1:
                    cv2.rectangle(display_bgr, (adj_x1, adj_y1), (adj_x2 - 1, adj_y2 - 1), (255, 255, 0), 2)
            except Exception:
                logging.debug("[_show_frame] Error drawing alignment box overlay", exc_info=True)

        # (Removed CMAP/Video small info overlay in IDC mode as requested)
        
        # Convert BGR to RGB for QImage display
        rgb = cv2.cvtColor(display_bgr, cv2.COLOR_BGR2RGB)
        rh, rw = rgb.shape[:2]
        qimg = QtGui.QImage(rgb.data, rw, rh, 3 * rw, QtGui.QImage.Format_RGB888)
        pix = QtGui.QPixmap.fromImage(qimg)

        label_size = self.video_lbl.size()
        lw, lh = label_size.width(), label_size.height()

        if not label_size.isEmpty():
            if FILL_LABEL:
                s_w = lw / rw if rw > 0 else 1.0
                s_h = lh / rh if rh > 0 else 1.0
                s = max(s_w, s_h)
                scaled_w = max(1, int(round(rw * s)))
                scaled_h = max(1, int(round(rh * s)))

                scaled_pixmap = pix.scaled(
                    scaled_w, scaled_h,
                    QtCore.Qt.IgnoreAspectRatio,
                    QtCore.Qt.SmoothTransformation
                )

                crop_x = max(0, (scaled_w - lw) // 2)
                crop_y = max(0, (scaled_h - lh) // 2)
                cropped = scaled_pixmap.copy(crop_x, crop_y, lw, lh)

                self.video_lbl.setPixmap(cropped)

                self._pixmap_rect = QtCore.QRect(
                    self.video_lbl.mapToParent(QtCore.QPoint(0, 0)),
                    QtCore.QSize(lw, lh)
                )

                self._render_map = {
                    "mode": "fill",
                    "s": s,
                    "scaled_w": scaled_w,
                    "scaled_h": scaled_h,
                    "crop_x": crop_x,
                    "crop_y": crop_y,
                    "label_w": lw,
                    "label_h": lh
                }

            else:
                scaled_pixmap = pix.scaled(
                    label_size,
                    QtCore.Qt.KeepAspectRatio,
                    QtCore.Qt.SmoothTransformation
                )
                self.video_lbl.setPixmap(scaled_pixmap)

                pw, ph = scaled_pixmap.width(), scaled_pixmap.height()
                ox = (lw - pw) // 2
                oy = (lh - ph) // 2

                self._pixmap_rect = QtCore.QRect(
                    self.video_lbl.mapToParent(QtCore.QPoint(0, 0)) + QtCore.QPoint(ox, oy),
                    QtCore.QSize(pw, ph)
                )

                self._render_map = {
                    "mode": "fit",
                    "pw": pw,
                    "ph": ph,
                    "ox": ox,
                    "oy": oy,
                    "label_w": lw,
                    "label_h": lh
                }
        else:
            self.video_lbl.setPixmap(pix)
            gp = self.video_lbl.mapToParent(QtCore.QPoint(0, 0))
            self._pixmap_rect = QtCore.QRect(gp, self.video_lbl.size())
            self._render_map = None

        self._view_roi = (x1, y1, view_w, view_h)
        self.view_cx = cx
        self.view_cy = cy
        self._last_frame_shape = (h, w)

        if self._rb_active:
            self.rubberband.raise_()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if getattr(self, "_last_display_frame", None) is not None:
            try:
                self._show_frame(self._last_display_frame)
            except Exception:
                pass

    def _display_pending_frame(self):
        """Display the pending frame stored in _pending_display_frame.
        
        This method is called via QMetaObject.invokeMethod() from ConnectionServer
        to safely display a frame from another thread.
        """
        frame = getattr(self, '_pending_display_frame', None)
        if frame is not None:
            try:
                self._show_frame(frame)
                self._pending_display_frame = None  # Clear after display
                logging.debug("[_display_pending_frame] Successfully displayed pending frame")
            except Exception as e:
                logging.exception(f"[_display_pending_frame] Error displaying frame: {e}")
        else:
            logging.warning("[_display_pending_frame] No pending frame to display")

    def _reset_zoom(self):
        self.view_zoom = 1.0
        if self._last_frame_shape:
            h, w = self._last_frame_shape
            self.view_cx = w / 2.0
            self.view_cy = h / 2.0
        if self._last_display_frame is not None:
            self._show_frame(self._last_display_frame)

    def _bump_zoom(self, factor: float):
        if time.time() < getattr(self, "_wheel_cooldown_until", 0.0):
            return
        old_zoom = self.view_zoom
        new_zoom = float(old_zoom) * float(factor)
        new_zoom = max(1.0, min(20.0, new_zoom))
        self.view_zoom = new_zoom
        if self._last_display_frame is not None:
            self._show_frame(self._last_display_frame)

    def _pan_by_pixels(self, dx_pixels: float, dy_pixels: float):
        if self._last_frame_shape is None:
            return
        h, w = self._last_frame_shape
        z = max(1.0, self.view_zoom)
        view_w = w / z
        view_h = h / z
        half_w = view_w / 2.0
        half_h = view_h / 2.0

        cx = (self.view_cx or (w / 2.0)) - dx_pixels
        cy = (self.view_cy or (h / 2.0)) - dy_pixels

        cx = max(half_w, min(w - half_w, cx))
        cy = max(half_h, min(h - half_h, cy))

        self.view_cx = cx
        self.view_cy = cy

    def _get_ref_box(self, target=1):
        if target == 1:
            return self._saved_ref_box1
        if target == 2:
            return self._saved_ref_box2
        if target == 3:
            return self._saved_ref_box3
        return None

    def _set_ref_box(self, target, box):
        if box is None:
            return
        if target == 1:
            self._saved_ref_box1 = box
        elif target == 2:
            self._saved_ref_box2 = box
        elif target == 3:
            self._saved_ref_box3 = box
        else:
            return

        if getattr(self, "detector", None) and target == 1:
            self.detector.set_reference_box(self._saved_ref_box1)

    def _hit_test_handle(self, box, img_pt):
        if box is None or img_pt is None:
            return None
        x1, y1, x2, y2 = map(int, box)
        px, py = img_pt
        hs = self.HANDLE_SZ
        handles = {
            'nw': (x1, y1),
            'ne': (x2, y1),
            'sw': (x1, y2),
            'se': (x2, y2),
            'n': ((x1 + x2) // 2, y1),
            's': ((x1 + x2) // 2, y2),
            'w': (x1, (y1 + y2) // 2),
            'e': (x2, (y1 + y2) // 2)
        }
        for name, (hx, hy) in handles.items():
            if abs(px - hx) <= hs and abs(py - hy) <= hs:
                return name
        if x1 <= px <= x2 and y1 <= py <= y2:
            return 'move'
        return None

    def _cursor_for_handle(self, handle):
        mapping = {
            'n': Qt.SizeVerCursor, 's': Qt.SizeVerCursor,
            'e': Qt.SizeHorCursor, 'w': Qt.SizeHorCursor,
            'ne': Qt.SizeBDiagCursor, 'sw': Qt.SizeBDiagCursor,
            'nw': Qt.SizeFDiagCursor, 'se': Qt.SizeFDiagCursor,
            'move': Qt.SizeAllCursor
        }
        return mapping.get(handle, Qt.ArrowCursor)

    def _point_in_box(self, pt, box, margin=0):
        if pt is None or box is None:
            return False
        x, y = pt
        x1, y1, x2, y2 = map(int, box)
        return (x1 - margin) <= x <= (x2 + margin) and (y1 - margin) <= y <= (y2 + margin)

    def _build_alignment_sampling_mask(self, box_or_shape, box=None):
        """Return a border-only mask for an alignment box.

        Accepts either of these call signatures for compatibility:
        - _build_alignment_sampling_mask(box, image_shape)
        - _build_alignment_sampling_mask(image_shape, box)

        The background-alignment logic should sample only pixels that lie on the
        box border or overlap the border area. Pixels fully inside the rectangle
        are intentionally excluded.
        """
        if box is None:
            if isinstance(box_or_shape, tuple) and len(box_or_shape) == 2:
                # Old call pattern: (image_shape, box) with missing explicit box arg.
                # This is not a valid standalone box; treat it as a bad input.
                return None
            box = box_or_shape
            image_shape = self._last_frame_shape
        else:
            if isinstance(box_or_shape, (tuple, list, np.ndarray)) and len(box_or_shape) == 2 and isinstance(box, (tuple, list, np.ndarray)) and len(box) == 4:
                image_shape = tuple(box_or_shape)
                box = tuple(box)
            elif isinstance(box_or_shape, (tuple, list, np.ndarray)) and len(box_or_shape) == 4 and isinstance(box, (tuple, list, np.ndarray)) and len(box) == 2:
                image_shape = tuple(box)
                box = tuple(box_or_shape)
            else:
                image_shape = box
                box = box_or_shape

        if box is None:
            return None

        if image_shape is None:
            image_shape = self._last_frame_shape
        if image_shape is None:
            return None

        h, w = map(int, image_shape[:2])
        box = tuple(map(int, box))
        if len(box) != 4:
            return None

        x1, y1, x2, y2 = box
        x1, x2 = sorted((x1, x2))
        y1, y2 = sorted((y1, y2))

        x1 = max(0, min(max(0, w - 1), x1))
        x2 = max(0, min(w, x2))
        y1 = max(0, min(max(0, h - 1), y1))
        y2 = max(0, min(h, y2))

        class _BoolMask(np.ndarray):
            def __new__(cls, input_array):
                obj = np.asarray(input_array, dtype=bool).view(cls)
                return obj

            def __getitem__(self, item):
                value = super().__getitem__(item)
                if isinstance(value, np.bool_):
                    return bool(value)
                return value

        mask = np.zeros((h, w), dtype=bool)
        if x2 <= x1 or y2 <= y1:
            return mask.view(_BoolMask)

        left = max(0, min(w - 1, x1))
        right = max(0, min(w - 1, x2 - 1))
        top = max(0, min(h - 1, y1))
        bottom = max(0, min(h - 1, y2 - 1))

        mask[top:bottom + 1, left] = True
        mask[top:bottom + 1, right] = True
        mask[top, left:right + 1] = True
        mask[bottom, left:right + 1] = True
        return mask.view(_BoolMask)

    def _build_alignment_mask(self, box, image_shape=None):
        """Backward-compatible alias for border-only alignment sampling."""
        if image_shape is not None:
            return self._build_alignment_sampling_mask(box, image_shape)
        return self._build_alignment_sampling_mask(box)

    def _hit_test_roi(self, img_pt):
        if img_pt is None or self._roi_box is None:
            return None
        return self._hit_test_handle(self._roi_box, img_pt)

    def _hit_test_ref_or_projection(self, img_pt):
        if img_pt is None:
            return (None, None, False, None, None)

        for target, ref_box in ((1, self._saved_ref_box1), (2, self._saved_ref_box2), (3, self._saved_ref_box3)):
            if ref_box is not None and self._point_in_box(img_pt, ref_box, margin=0):
                handle = self._hit_test_handle(ref_box, img_pt)
                if handle is not None:
                    return (target, handle, False, None, None)

        return (None, None, False, None, None)

    def _clear_reference1(self):
        self._saved_ref_box1 = None
        self._saved_ref_box2 = None
        self._saved_ref_box3 = None
        self._alignment_box = None
        self._alignment_box_draw_mode = False
        self.ref_draw_target = 1
        # Reset dialog flag when clearing references
        self._ref_dialog_shown = False
        if getattr(self, "detector", None):
            self.detector.clear_reference()
        self.ref_lbl.setText("Reference: Not set")
        self._proj_pairs_cache = []
        self._set_idc_confirm_button_ready(False)

    @QtCore.pyqtSlot()
    def _reset_reference_and_overlay_state(self):
        """Clear all current refs and generated inspection overlays so the user can redraw cleanly."""
        try:
            self._clear_reference1()
            self._alignment_box = None
            self._alignment_box_draw_mode = False
            self._inspection_pos = ""
            self._current_insp_location = None
            self._die_count_greyscale_results = {}
            self._last_displayed_box_states = {}
            self._displayed_box_states_for_cmap.clear()
            self._accumulated_insp_marks.clear()
            self._displayed_boxes_for_cmap = set()
            self._hide_prev_grid = False
            self._roi_box = None
            self._roi_draw_mode = False
            self.ref_draw_mode = False
            self.rubberband.hide()
            self._rb_active = False
            self.video_lbl.setCursor(Qt.ArrowCursor)
            self._ref_dialog_shown = False
            if hasattr(self, '_last_display_frame') and self._last_display_frame is not None:
                self._show_frame(self._last_display_frame)
            self._idc_refs_force_blue = False
            self._idc_use_generated_cmap_for_live_overlay = False
            self._begin_roi_selection()
            logging.info("ðŸ”„ Reference and inspection overlays reset; user may redraw refs")
        except Exception:
            logging.exception("Failed to reset reference and inspection overlay state")

    def _try_autoload_model(self):
        # Only load model if:
        # 1. No model is loaded
        # 2. Ref1 is set
        # 3. Detection is not paused
        
        # If model already loaded, keep it loaded
        if self.detector is not None:
            return
        
        if self._saved_ref_box1 is not None and not self.detect_paused:
            # If Die Count mode, do not load model â€” allow operator to adjust Ref1 first
            if getattr(self, '_current_inspection_mode', None) == "Die Count":
                logging.info("ðŸ“‹ Die Count mode: Ref1 drawn - skipping auto model load; enabling edit handles")
                try:
                    # Allow immediate adjustment of the drawn reference
                    self.ref_edit_mode = True
                    self.ref_edit_target = 1
                    self._hide_prev_grid = False
                except Exception:
                    pass
                return

            logging.debug("âœ… Ref1 drawn - loading model now (background)")

            # Load model in a background thread to avoid blocking the GUI
            def _bg_load():
                try:
                    self._load_model()
                    # After load, ensure reference box is set (use queued call if needed)
                    try:
                        if getattr(self, 'detector', None) is not None:
                            # set_reference_box can be called directly
                            try:
                                self.detector.set_reference_box(self._saved_ref_box1)
                            except Exception:
                                pass
                        # Mode label display removed
                    except Exception:
                        pass
                    logging.debug("âœ… Background model load completed")
                except Exception:
                    logging.exception("Background model load failed")

            try:
                t = threading.Thread(target=_bg_load, daemon=True)
                t.start()
            except Exception:
                logging.exception("Failed to start background model load thread")

    def _project_box_from_cell_and_deltas(self, cell_box, deltas):
        (cx1, cy1, cx2, cy2) = cell_box
        x1 = int(round(cx1 + deltas["left"]))
        y1 = int(round(cy1 + deltas["top"]))
        x2 = int(round(cx2 + deltas["right"]))
        y2 = int(round(cy2 + deltas["bottom"]))
        return (x1, y1, x2, y2)

    def eventFilter(self, obj, event):
        if obj is self.video_lbl:
            et = event.type()

            if et == QtCore.QEvent.KeyPress and event.key() == Qt.Key_Escape:
                self._on_escape()
                return True

            if et == QtCore.QEvent.MouseMove:
                self._hover_label_pos = event.pos()
                self._hover_img_pt = self._label_local_to_image_xy(event.pos())
                
                # Hide X,Y tooltip on main video display (tooltip only in CMAP visualization)
                QtWidgets.QToolTip.hideText()

            if et == QtCore.QEvent.KeyPress and event.key() == Qt.Key_G:
                self.grid_check.toggle()
                return True

            if et == QtCore.QEvent.KeyPress and event.key() in (Qt.Key_Delete, Qt.Key_Backspace):
                img_pt = self._hover_img_pt
                tgt, _h, is_proj, proj_box, cell_box = self._hit_test_ref_or_projection(img_pt)
                if tgt == 1:
                    self._clear_reference1()
                    QtWidgets.QToolTip.showText(self.mapToGlobal(QtCore.QPoint(40, 60)), "Cleared Ref1")
                    if self._last_display_frame is not None:
                        self._show_frame(self._last_display_frame)
                    return True
                return False

            modifiers = getattr(event, 'modifiers', None)
            ctrl_pressed = False
            if callable(modifiers):
                try:
                    ctrl_pressed = bool(modifiers() & QtCore.Qt.ControlModifier)
                except Exception:
                    ctrl_pressed = bool(QtWidgets.QApplication.keyboardModifiers() & QtCore.Qt.ControlModifier)
            if ctrl_pressed and self._roi_box is not None:
                if et == QtCore.QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
                    img_pt = self._label_local_to_image_xy(event.pos())
                    handle = self._hit_test_roi(img_pt) or 'move'
                    self._roi_dragging = {
                        'origin_img': img_pt,
                        'start_roi': tuple(self._roi_box),
                        'handle': handle,
                    }
                    self.video_lbl.setCursor(self._cursor_for_handle(handle))
                    return True

                if et == QtCore.QEvent.MouseMove and getattr(self, '_roi_dragging', None) is not None:
                    drag = self._roi_dragging
                    start_roi = drag['start_roi']
                    origin_img = drag['origin_img']
                    handle = drag.get('handle', 'move')
                    current_img = self._label_local_to_image_xy(event.pos())
                    if current_img and origin_img:
                        dx = current_img[0] - origin_img[0]
                        dy = current_img[1] - origin_img[1]
                        h, w = self._last_frame_shape if self._last_frame_shape is not None else (0, 0)
                        x1, y1, x2, y2 = map(float, start_roi)
                        nx1, ny1, nx2, ny2 = x1, y1, x2, y2

                        if handle == 'move':
                            nx1 = max(0, min(w, x1 + dx))
                            ny1 = max(0, min(h, y1 + dy))
                            nx2 = max(0, min(w, x2 + dx))
                            ny2 = max(0, min(h, y2 + dy))
                        else:
                            if 'n' in handle:
                                ny1 = max(0, min(h, y1 + dy))
                            if 's' in handle:
                                ny2 = max(0, min(h, y2 + dy))
                            if 'w' in handle:
                                nx1 = max(0, min(w, x1 + dx))
                            if 'e' in handle:
                                nx2 = max(0, min(w, x2 + dx))

                        min_w = 8
                        min_h = 8
                        if nx2 - nx1 < min_w:
                            if 'e' in handle:
                                nx2 = nx1 + min_w
                            elif 'w' in handle:
                                nx1 = nx2 - min_w
                        if ny2 - ny1 < min_h:
                            if 's' in handle:
                                ny2 = ny1 + min_h
                            elif 'n' in handle:
                                ny1 = ny2 - min_h

                        if nx2 > nx1 and ny2 > ny1:
                            self._roi_box = (int(nx1), int(ny1), int(nx2), int(ny2))
                            if self._last_display_frame is not None:
                                self._show_frame(self._last_display_frame)
                    return True

                if et == QtCore.QEvent.MouseButtonRelease and event.button() == Qt.LeftButton and getattr(self, '_roi_dragging', None) is not None:
                    self._roi_dragging = None
                    self.video_lbl.setCursor(Qt.ArrowCursor)
                    return True

            if self._roi_draw_mode:
                if et == QtCore.QEvent.MouseButtonPress:
                    if event.button() == Qt.LeftButton:
                        self._rb_origin_local_pos = event.pos()
                        self._rb_active = True
                        self.rubberband.setGeometry(QtCore.QRect(self._rb_origin_local_pos, QtCore.QSize()))
                        self.rubberband.show()
                        return True
                    elif event.button() == Qt.RightButton:
                        self.rubberband.hide()
                        self._rb_active = False
                        self._roi_draw_mode = False
                        self.video_lbl.setCursor(Qt.ArrowCursor)
                        return True

                if et == QtCore.QEvent.MouseMove and self._rb_active and self._rb_origin_local_pos is not None:
                    rect = QtCore.QRect(self._rb_origin_local_pos, event.pos()).normalized()
                    self.rubberband.setGeometry(rect)
                    return True

                if et == QtCore.QEvent.MouseButtonRelease and event.button() == Qt.LeftButton and self._rb_active:
                    rb_rect_local = QtCore.QRect(self._rb_origin_local_pos, event.pos()).normalized()
                    self.rubberband.hide()
                    self._rb_active = False
                    self._roi_draw_mode = False
                    p1_img = self._label_local_to_image_xy(rb_rect_local.topLeft())
                    p2_img = self._label_local_to_image_xy(rb_rect_local.bottomRight())
                    if p1_img and p2_img:
                        x1, y1 = p1_img
                        x2, y2 = p2_img
                        if (abs(x2 - x1) >= 4) and (abs(y2 - y1) >= 4):
                            roi_box = (min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))
                            self._finish_roi_selection(roi_box)
                            return True
                    QtWidgets.QToolTip.showText(
                        self.mapToGlobal(QtCore.QPoint(40, 60)),
                        "ROI too small. Draw a larger blue selection region."
                    )
                    self.video_lbl.setCursor(Qt.ArrowCursor)
                    return True

            if self._alignment_box_draw_mode:
                if et == QtCore.QEvent.MouseButtonPress:
                    if event.button() == Qt.LeftButton:
                        self._rb_origin_local_pos = event.pos()
                        self._rb_active = True
                        self.rubberband.setGeometry(QtCore.QRect(self._rb_origin_local_pos, QtCore.QSize()))
                        self.rubberband.show()
                        return True
                    elif event.button() == Qt.RightButton:
                        self.rubberband.hide()
                        self._rb_active = False
                        self._alignment_box_draw_mode = False
                        self.video_lbl.setCursor(Qt.ArrowCursor)
                        self._hide_prev_grid = False
                        return True

                if et == QtCore.QEvent.MouseMove and self._rb_active and self._rb_origin_local_pos is not None:
                    rect = QtCore.QRect(self._rb_origin_local_pos, event.pos()).normalized()
                    self.rubberband.setGeometry(rect)
                    return True

                if et == QtCore.QEvent.MouseButtonRelease and event.button() == Qt.LeftButton and self._rb_active:
                    rb_rect_local = QtCore.QRect(self._rb_origin_local_pos, event.pos()).normalized()
                    self.rubberband.hide()
                    self._rb_active = False
                    self._alignment_box_draw_mode = False
                    self.video_lbl.setCursor(Qt.ArrowCursor)

                    p1_img = self._label_local_to_image_xy(rb_rect_local.topLeft())
                    p2_img = self._label_local_to_image_xy(rb_rect_local.bottomRight())
                    if p1_img and p2_img:
                        x1, y1 = p1_img
                        x2, y2 = p2_img
                        if (abs(x2 - x1) >= 4) and (abs(y2 - y1) >= 4):
                            box = (min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))
                            if not self._is_box_in_roi(box):
                                QtWidgets.QToolTip.showText(
                                    self.mapToGlobal(QtCore.QPoint(40, 60)),
                                    "âš ï¸ Alignment box must be fully inside the blue ROI."
                                )
                                self._hide_prev_grid = False
                                if self._last_display_frame is not None:
                                    self._show_frame(self._last_display_frame)
                                return True
                            self._alignment_box = box
                            self._hide_prev_grid = False
                            if self._last_display_frame is not None:
                                self._show_frame(self._last_display_frame)
                            return True

                    QtWidgets.QToolTip.showText(
                        self.mapToGlobal(QtCore.QPoint(40, 60)),
                        "âš ï¸ Alignment box too small. Try again."
                    )
                    self._hide_prev_grid = False
                    if self._last_display_frame is not None:
                        self._show_frame(self._last_display_frame)
                    return True

            # Block reference drawing if dialog not shown
            if not self._ref_dialog_shown and self.ref_draw_mode:
                self.ref_draw_mode = False
                self.rubberband.hide()
                self._rb_active = False
                self.video_lbl.setCursor(Qt.ArrowCursor)
                if self._last_display_frame is not None:
                    self._show_frame(self._last_display_frame)
                return True

            if not self.ref_draw_mode:
                if et == QtCore.QEvent.MouseMove:
                    img_pt = self._hover_img_pt
                    if self.ref_edit_mode and self._edit_active:
                        self._apply_edit_at(img_pt)
                        if self._last_display_frame is not None:
                            self._show_frame(self._last_display_frame)
                        return True

                    if self.grid_check.isChecked() or self._saved_ref_box1 or self._saved_ref_box2 or self._saved_ref_box3:
                        tgt, handle, is_proj, proj_box, cell_box = self._hit_test_ref_or_projection(img_pt)
                        self._hover_target, self._hover_handle = tgt, handle
                        self._hover_is_projected = bool(is_proj)
                        self._hover_proj_cell = cell_box if is_proj else None
                        self._hover_proj_box = proj_box if is_proj else None

                        if handle is not None:
                            self.video_lbl.setCursor(self._cursor_for_handle(handle))
                        else:
                            if not self._dragging:
                                self.video_lbl.setCursor(Qt.ArrowCursor)
                    else:
                        if not self._dragging:
                            self.video_lbl.setCursor(Qt.ArrowCursor)

                if et == QtCore.QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
                    img_pt = self._label_local_to_image_xy(event.pos())

                    if not self.grid_check.isChecked():
                        tgt, handle, is_proj, proj_box, cell_box = self._hit_test_ref_or_projection(img_pt)
                        if handle is not None and tgt in (1, 2, 3):
                            self.ref_edit_mode = True
                            self.ref_edit_target = int(tgt)
                            self._hide_prev_grid = False
                            self._edit_active = True
                            self._edit_handle = handle
                            self._edit_last_img_pt = img_pt
                            self._edit_start_box = self._get_ref_box(self.ref_edit_target)
                            self._edit_is_projected = bool(is_proj)
                            if is_proj and proj_box and cell_box and self.ref_edit_target == 2:
                                self._edit_start_proj_box = proj_box
                                self._edit_cell_box = cell_box
                            else:
                                self._edit_start_proj_box = None
                                self._edit_cell_box = None
                            return True

                        self._dragging = True
                        self._last_mouse_pos = event.pos()
                        self.video_lbl.setCursor(Qt.ClosedHandCursor)
                        return True

                    tgt, handle, is_proj, proj_box, cell_box = self._hit_test_ref_or_projection(img_pt)

                    RESIZE_HANDLES = {'n', 's', 'e', 'w', 'ne', 'nw', 'se', 'sw'}

                    if self._saved_ref_box1 is None:
                        # Only allow drawing if dialog was shown
                        if not self._ref_dialog_shown:
                            return True
                        self.ref_draw_mode = True
                        self.ref_draw_target = 1
                        self._rb_origin_local_pos = event.pos()
                        self._rb_active = True
                        self.rubberband.setGeometry(QtCore.QRect(self._rb_origin_local_pos, QtCore.QSize()))
                        self.rubberband.show()
                        self._hide_prev_grid = True
                        return True

                    if handle is not None and tgt in (1, 2, 3):
                        self.ref_edit_mode = True
                        self.ref_edit_target = int(tgt)
                        self._hide_prev_grid = False
                        self._edit_active = True
                        self._edit_handle = handle
                        self._edit_last_img_pt = img_pt
                        self._edit_start_box = self._get_ref_box(self.ref_edit_target)
                        self._edit_is_projected = bool(is_proj)
                        if is_proj and proj_box and cell_box and self.ref_edit_target == 2:
                            self._edit_start_proj_box = proj_box
                            self._edit_cell_box = cell_box
                        else:
                            self._edit_start_proj_box = None
                            self._edit_cell_box = None
                        return True

                    self._dragging = True
                    self._last_mouse_pos = event.pos()
                    self.video_lbl.setCursor(Qt.ClosedHandCursor)
                    return True

                if et == QtCore.QEvent.MouseButtonRelease and event.button() == Qt.LeftButton:
                    if self.ref_edit_mode and self._edit_active:
                        self._edit_active = False
                        self._edit_handle = None
                        self._edit_last_img_pt = None
                        self._edit_start_box = None
                        self._edit_start_proj_box = None
                        self._edit_cell_box = None
                        self._edit_is_projected = False
                        self._hide_prev_grid = False
                        self._wheel_cooldown_until = time.time() + 0.5
                        self._try_autoload_model()
                        return True
                    self._dragging = False
                    self._last_mouse_pos = None
                    if self._hover_handle and self.grid_check.isChecked():
                        self.video_lbl.setCursor(self._cursor_for_handle(self._hover_handle))
                    else:
                        self.video_lbl.setCursor(Qt.ArrowCursor)
                    return True

                if et == QtCore.QEvent.MouseButtonPress and event.button() == Qt.RightButton:
                    if self.ref_edit_mode:
                        self._exit_ref_edit_mode()
                        self._wheel_cooldown_until = time.time() + 0.5
                        return True

            if self.ref_draw_mode:
                if et == QtCore.QEvent.MouseButtonPress:
                    if event.button() == Qt.LeftButton:
                        self._rb_origin_local_pos = event.pos()
                        self._rb_active = True
                        self.rubberband.setGeometry(QtCore.QRect(self._rb_origin_local_pos, QtCore.QSize()))
                        self.rubberband.show()
                        if self.ref_draw_target == 1:
                            self._hide_prev_grid = True
                        return True
                    elif event.button() == Qt.RightButton:
                        self.rubberband.hide()
                        self._rb_active = False
                        self.ref_draw_mode = False
                        self.video_lbl.setCursor(Qt.ArrowCursor)
                        self._wheel_cooldown_until = time.time() + 0.5
                        self._hide_prev_grid = False
                        return True

                if et == QtCore.QEvent.MouseMove and self._rb_active and self._rb_origin_local_pos is not None:
                    rect = QtCore.QRect(self._rb_origin_local_pos, event.pos()).normalized()
                    self.rubberband.setGeometry(rect)
                    return True

                if et == QtCore.QEvent.MouseButtonRelease and event.button() == Qt.LeftButton and self._rb_active:
                    rb_rect_local = QtCore.QRect(self._rb_origin_local_pos, event.pos()).normalized()
                    self.rubberband.hide()
                    self._rb_active = False
                    self.ref_draw_mode = False
                    self.video_lbl.setCursor(Qt.ArrowCursor)

                    p1_img = self._label_local_to_image_xy(rb_rect_local.topLeft())
                    p2_img = self._label_local_to_image_xy(rb_rect_local.bottomRight())

                    if p1_img and p2_img:
                        x1, y1 = p1_img
                        x2, y2 = p2_img
                        if (abs(x2 - x1) >= 4) and (abs(y2 - y1) >= 4):
                            box = (min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))
                            if not self._is_box_in_roi(box):
                                QtWidgets.QToolTip.showText(
                                    self.mapToGlobal(QtCore.QPoint(40, 60)),
                                    "âš ï¸ Reference box must be fully inside the blue ROI."
                                )
                                self._wheel_cooldown_until = time.time() + 0.5
                                self._hide_prev_grid = False
                                if self._last_display_frame is not None:
                                    self._show_frame(self._last_display_frame)
                                return True
                            current_mode = getattr(self, '_current_inspection_mode', None)
                            if current_mode == "Die Count":
                                # Die Count mode: estimate based on Ref1 and store it for subsequent refs
                                if self.ref_draw_target == 1:
                                    # Save Ref1 and compute how many fit in the frame using Ref1 size
                                    self._saved_ref_box1 = box
                                    ref_count = 3
                                    try:
                                        if getattr(self, '_last_frame_shape', None) is not None:
                                            fh, fw = self._last_frame_shape
                                            bw = max(1, int(box[2] - box[0]))
                                            bh = max(1, int(box[3] - box[1]))
                                            fit_x = max(1, int(round(float(fw) / float(bw))))
                                            fit_y = max(1, int(round(float(fh) / float(bh))))
                                            max_fit = max(fit_x, fit_y)
                                            if max_fit <= 1:
                                                ref_count = 1
                                            elif max_fit == 2:
                                                ref_count = 2
                                            else:
                                                ref_count = 3
                                    except Exception:
                                        ref_count = 3
                                    # Allow user selection to override the auto-estimate
                                    try:
                                        user_sel = getattr(self, '_selected_ref_count', None)
                                        if isinstance(user_sel, int) and user_sel in (1, 2, 3):
                                            ref_count = int(user_sel)
                                    except Exception:
                                        pass

                                    # store estimate (or user choice) for use when handling Ref2
                                    try:
                                        self._estimated_die_count_fit = int(ref_count)
                                    except Exception:
                                        self._estimated_die_count_fit = 3

                                    if ref_count <= 1:
                                        self.ref_draw_target = 4
                                        self.ref_draw_mode = False
                                        self._hide_prev_grid = False
                                        self.ref_lbl.setText("Refs: âœ… Set")
                                        QtWidgets.QToolTip.showText(
                                            self.mapToGlobal(QtCore.QPoint(40, 60)),
                                            "Saved Ref1. IDC reference drawing complete."
                                        )
                                        if self._last_display_frame is not None:
                                            self._show_frame(self._last_display_frame)
                                        self._set_idc_confirm_button_ready(True)
                                        return True
                                    # otherwise request Ref2
                                    self.ref_draw_target = 2
                                    self.ref_lbl.setText(f"Refs: 1/{ref_count} set")
                                    QtWidgets.QToolTip.showText(
                                        self.mapToGlobal(QtCore.QPoint(40, 60)),
                                        "Saved Ref1. Now draw Ref2 to the right of Ref1."
                                    )
                                    self._hide_prev_grid = True
                                    self.ref_draw_mode = True
                                    self._rb_active = False
                                    if self._last_display_frame is not None:
                                        self._show_frame(self._last_display_frame)
                                    return True
                                elif self.ref_draw_target == 2:
                                    # Save Ref2 and use the previously stored estimate from Ref1
                                    self._saved_ref_box2 = box
                                    ref_count = getattr(self, '_estimated_die_count_fit', 3)
                                    if ref_count <= 2:
                                        self.ref_draw_target = 4
                                        self.ref_draw_mode = False
                                        self._hide_prev_grid = False
                                        self.ref_lbl.setText("Refs: âœ… Set")
                                        QtWidgets.QToolTip.showText(
                                            self.mapToGlobal(QtCore.QPoint(40, 60)),
                                            "Saved Ref2. IDC reference drawing complete."
                                        )
                                        if self._last_display_frame is not None:
                                            self._show_frame(self._last_display_frame)
                                        self._set_idc_confirm_button_ready(True)
                                        return True
                                    # otherwise consider requesting Ref3 â€” but only if it can fit
                                    try:
                                        # Determine if a Ref3 box (directly below Ref1, same size) would fit in the frame
                                        r1 = getattr(self, '_saved_ref_box1', None)
                                        if r1 and getattr(self, '_last_frame_shape', None) is not None:
                                            fh, fw = self._last_frame_shape
                                            r1x1, r1y1, r1x2, r1y2 = map(int, r1)
                                            box_h = max(1, int(r1y2 - r1y1))
                                            # Ref3 top would be at r1y2, bottom at r1y2 + box_h
                                            if (r1y2 + box_h) <= fh:
                                                # fits vertically â€” request Ref3
                                                self.ref_draw_target = 3
                                                self.ref_lbl.setText(f"Refs: 2/{ref_count} set")
                                                QtWidgets.QToolTip.showText(
                                                    self.mapToGlobal(QtCore.QPoint(40, 60)),
                                                    "Saved Ref2. Now draw Ref3 below Ref1."
                                                )
                                                self._hide_prev_grid = True
                                                self.ref_draw_mode = True
                                                self._rb_active = False
                                                if self._last_display_frame is not None:
                                                    self._show_frame(self._last_display_frame)
                                                return True
                                            else:
                                                # Ref3 cannot fit vertically â€” treat drawing as complete
                                                self.ref_draw_target = 4
                                                self.ref_draw_mode = False
                                                self._hide_prev_grid = False
                                                self.ref_lbl.setText("Refs: âœ… Set")
                                                QtWidgets.QToolTip.showText(
                                                    self.mapToGlobal(QtCore.QPoint(40, 60)),
                                                    "Saved Ref2. IDC reference drawing complete (Ref3 cannot fit)."
                                                )
                                                if self._last_display_frame is not None:
                                                    self._show_frame(self._last_display_frame)
                                                self._set_idc_confirm_button_ready(True)
                                                return True
                                    except Exception:
                                        # Fallback: request Ref3 as before if any error occurs
                                        self.ref_draw_target = 3
                                        self.ref_lbl.setText(f"Refs: 2/{ref_count} set")
                                        QtWidgets.QToolTip.showText(
                                            self.mapToGlobal(QtCore.QPoint(40, 60)),
                                            "Saved Ref2. Now draw Ref3 below Ref1."
                                        )
                                        self._hide_prev_grid = True
                                        self.ref_draw_mode = True
                                        self._rb_active = False
                                        if self._last_display_frame is not None:
                                            self._show_frame(self._last_display_frame)
                                        return True
                                else:
                                    self._saved_ref_box3 = box
                                    self.ref_draw_target = 4
                                    self.ref_draw_mode = False
                                    self._hide_prev_grid = False
                                    self.ref_lbl.setText("Refs: âœ… Set")
                                    QtWidgets.QToolTip.showText(
                                        self.mapToGlobal(QtCore.QPoint(40, 60)),
                                        "Saved Ref3. IDC reference drawing complete."
                                    )
                                    if self._last_display_frame is not None:
                                        self._show_frame(self._last_display_frame)
                                    self._set_idc_confirm_button_ready(True)
                                    return True
                            self._saved_ref_box1 = box
                            if getattr(self, "detector", None):
                                ok = self.detector.set_reference_box(self._saved_ref_box1)
                                if ok:
                                    self.ref_lbl.setText("Reference: Set")
                            else:
                                self.ref_lbl.setText("Reference: Set")
                            # If in Die Count mode, immediately allow editing of the drawn ref
                            if getattr(self, '_current_inspection_mode', None) == "Die Count":
                                try:
                                    self.ref_edit_mode = True
                                    self.ref_edit_target = 1
                                    self._hide_prev_grid = False
                                    # Refresh display to show handles immediately
                                    if self._last_display_frame is not None:
                                        lf = self._last_display_frame.copy()
                                        try:
                                            self._draw_ref1_box(lf, self._saved_ref_box1)
                                        except Exception:
                                            pass
                                        try:
                                            self._draw_handles_if_needed(lf)
                                        except Exception:
                                            pass
                                        try:
                                            self._show_frame(lf)
                                        except Exception:
                                            pass
                                except Exception:
                                    pass
                            else:
                                self._try_autoload_model()
                        else:
                            # Show tooltip warning instead of blocking dialog
                            QtWidgets.QToolTip.showText(
                                self.mapToGlobal(QtCore.QPoint(40, 60)),
                                "âš ï¸ Reference too small. Try again."
                            )
                    else:
                        # Show tooltip warning instead of blocking dialog
                        QtWidgets.QToolTip.showText(
                            self.mapToGlobal(QtCore.QPoint(40, 60)),
                            "âš ï¸ Please draw inside the video area."
                        )

                    self._wheel_cooldown_until = time.time() + 0.5
                    self._hide_prev_grid = False
                    return True

                if et == QtCore.QEvent.Wheel:
                    if time.time() < getattr(self, "_wheel_cooldown_until", 0.0):
                        return True
                    delta = event.angleDelta().y()
                    if delta > 0:
                        self._bump_zoom(1.25)
                    elif delta < 0:
                        self._bump_zoom(1/1.25)
                    return True

            if et == QtCore.QEvent.Wheel:
                if time.time() < getattr(self, "_wheel_cooldown_until", 0.0):
                    return True
                delta = event.angleDelta().y()
                if delta > 0:
                    self._bump_zoom(1.25)
                elif delta < 0:
                    self._bump_zoom(1/1.25)
                return True

            if et == QtCore.QEvent.MouseMove:
                if self._dragging and self._last_mouse_pos is not None and self._last_frame_shape is not None and not (self.ref_edit_mode and self._edit_active):
                    current_pos = event.pos()
                    dx = current_pos.x() - self._last_mouse_pos.x()
                    dy = current_pos.y() - self._last_mouse_pos.y()
                    self._last_mouse_pos = current_pos

                    h, w = self._last_frame_shape
                    z = max(1.0, self.view_zoom)
                    view_w = w / z
                    view_h = h / z

                    label_w = max(1, self.video_lbl.width())
                    label_h = max(1, self.video_lbl.height())
                    s = min(label_w / view_w, label_h / view_h)

                    if s > 0:
                        self._pan_by_pixels(dx / s, dy / s)
                        if self._last_display_frame is not None:
                            self._show_frame(self._last_display_frame)
                    return True

            if et == QtCore.QEvent.MouseButtonRelease:
                if event.button() == Qt.LeftButton:
                    self._dragging = False
                    self._last_mouse_pos = None
                    if self._hover_handle and self.grid_check.isChecked():
                        self.video_lbl.setCursor(self._cursor_for_handle(self._hover_handle))
                    else:
                        self.video_lbl.setCursor(Qt.ArrowCursor)
                    return True

            if et == QtCore.QEvent.Leave:
                self._dragging = False
                self._last_mouse_pos = None
                self.video_lbl.setCursor(Qt.ArrowCursor)

            if et == QtCore.QEvent.KeyPress:
                key = event.key()
                if key in (Qt.Key_Plus, Qt.Key_Equal):
                    self._bump_zoom(1.25)
                    return True
                if key in (Qt.Key_Minus, Qt.Key_Underscore):
                    self._bump_zoom(1/1.25)
                    return True
                if key in (Qt.Key_0, Qt.Key_Insert):
                    self._reset_zoom()
                    return True

        return super().eventFilter(obj, event)

    def _apply_edit_at(self, img_pt):
        if not (self._edit_active and img_pt and self._edit_handle):
            return
        if self._last_frame_shape is None:
            return

        H, W = self._last_frame_shape
        min_size = 4

        if self._edit_is_projected and self.ref_edit_target == 2 and self._edit_cell_box is not None:
            # Projected reference editing is no longer supported when using only Ref1.
            return

        ref_box = self._get_ref_box(self.ref_edit_target)
        if ref_box is None:
            return
        
        x1, y1, x2, y2 = map(int, ref_box)
        px, py = img_pt

        if self._edit_handle == 'move' and self._edit_last_img_pt:
            dx = px - self._edit_last_img_pt[0]
            dy = py - self._edit_last_img_pt[1]
            nx1 = max(0, min(W - 1, x1 + dx))
            ny1 = max(0, min(H - 1, y1 + dy))
            nx2 = max(0, min(W,   x2 + dx))
            ny2 = max(0, min(H,   y2 + dy))
            w = nx2 - nx1; h = ny2 - ny1
            if w < min_size or h < min_size:
                return
            self._set_ref_box(self.ref_edit_target, (nx1, ny1, nx2, ny2))
            self._edit_last_img_pt = img_pt
            return
        else:
            nx1, ny1, nx2, ny2 = x1, y1, x2, y2
            if 'n' in self._edit_handle:
                ny1 = max(0, min(py, ny2 - min_size))
            if 's' in self._edit_handle:
                ny2 = min(H, max(py, ny1 + min_size))
            if 'w' in self._edit_handle:
                nx1 = max(0, min(px, nx2 - min_size))
            if 'e' in self._edit_handle:
                nx2 = min(W, max(px, nx1 + min_size))
            if (nx2 - nx1) >= min_size and (ny2 - ny1) >= min_size:
                self._set_ref_box(self.ref_edit_target, (nx1, ny1, nx2, ny2))
            return

    def _on_ref_button(self):
        try:
            # Only allow drawing if dialog is active or user clicks button to start dialog
            if not self._ref_dialog_shown:
                # Show a prompt to remind user to use the dialog
                msg = "âš ï¸ Please wait for the 'Draw Reference Boxes' dialog to appear, then click OK to start drawing."
                logging.warning(msg)
                QtWidgets.QToolTip.showText(self.mapToGlobal(QtCore.QPoint(40, 30)), msg)
                return
            
            self._unload_model()

            self._clear_reference1()  
            # Mode label display removed

            self.ref_draw_mode = True
            self.ref_draw_target = 1
            self._hide_prev_grid = True
            self.video_lbl.setCursor(Qt.CrossCursor)
            
            # Show tooltip for next step
            msg = "Draw Ref1 (Align) on the live video."
            QtWidgets.QToolTip.showText(self.mapToGlobal(QtCore.QPoint(40, 60)), msg)
        except Exception as e:
            logging.exception("Ref button failed: %s", e)
            # Just log the error, don't show blocking dialog
            tooltip_msg = f"âš ï¸ Error: {str(e)[:60]}"
            QtWidgets.QToolTip.showText(self.mapToGlobal(QtCore.QPoint(40, 60)), tooltip_msg)

    def _update_info_labels(self):
        if self.session_info and isinstance(self.session_info, dict):
            # Support both new (wafer-based) and old (mask/part/lot) session structures
            device_name = self.session_info.get("device_name") or self.session_info.get("mask_set") or "-"
            lot_name = self.session_info.get("lot_name") or self.session_info.get("part_id") or "-"
            wafer_id = self.session_info.get("wafer_id") or self.session_info.get("lot_id") or "-"
            session_folder = self.session_info.get("session_folder") or "-"
            session_name = os.path.basename(session_folder) if isinstance(session_folder, str) else "-"
            self.info_device_lbl.setText(f"Device: {device_name}")
            self.info_lot_lbl.setText(f"Lot: {lot_name}")
            self.info_wafer_lbl.setText(f"Wafer: {wafer_id}")
        else:
            self.info_device_lbl.setText("Device: -")
            self.info_lot_lbl.setText("Lot: -")
            self.info_wafer_lbl.setText("Wafer: -")

    @QtCore.pyqtSlot(str)
    def set_wafer_label(self, wafer_id: str):
        """Thread-safe slot to set the wafer label from worker threads.

        Use `QMetaObject.invokeMethod(main_window, 'set_wafer_label', Qt.QueuedConnection, Q_ARG(str, wafer_id))`
        when calling from non-GUI threads.
        """
        try:
            logging.info(f"Setting wafer label (thread-safe) -> '{wafer_id}'")
            if wafer_id is None:
                wafer_text = "Wafer: -"
            else:
                wafer_text = f"Wafer: {wafer_id}"
            self.info_wafer_lbl.setText(wafer_text)
            logging.debug("Wafer label updated successfully via set_wafer_label")
        except Exception as e:
            logging.error(f"Failed to set wafer label in set_wafer_label: {e}")
    
    @QtCore.pyqtSlot()
    def show_inspection_mode_dialog(self):
        """Thread-safe slot to enforce IDI mode.

        This app no longer shows a mode selection dialog.
        Always keep `_current_inspection_mode` as IDI and update controls.
        """
        try:
            logging.info("ðŸ”¹ Enforcing Die Count mode; mode selection dialog removed")
            self._current_inspection_mode = "Die Count"
            self._update_controls_for_mode("Die Count")
        except Exception as e:
            logging.error(f"âŒ Error enforcing Die Count mode: {e}")
            self._current_inspection_mode = "Die Count"

    def _update_controls_for_mode(self, mode: str):
        """Show/hide detection controls based on inspection mode.
        
        IDI Mode: Show all controls (model-related, detection checks, grid, testing)
        Die Count Mode: Show only Die Count-specific controls (grayscale, missing detection, blur)
                   Hide: model confidence, shape detection, ink dot detection, area
        """
        try:
            is_idi_mode = (mode == "IDI")
            is_die_count = (mode == "Die Count")
            
            # Update greyscale detection label to show current mode
            if hasattr(self, 'greyscale_mode_label'):
                if is_die_count:
                    self.greyscale_mode_label.setText("--- Greyscale Detection (Die Count Mode) ---")
                else:
                    self.greyscale_mode_label.setText("--- Greyscale Detection (IDI Mode) ---")
            
            # CRITICAL: Reload greyscale slider values from the NEW mode's config
            # This ensures IDI and Die Count modes do NOT share slider values
            try:
                mode_name = "Die Count" if is_die_count else "IDI"
                mode_cfg_key = "DIE_COUNT_MODE" if is_die_count else "IDI_MODE"
                mode_cfg = self.config.get(mode_cfg_key, {}).get("detection", {}) if isinstance(self.config.get(mode_cfg_key), dict) else {}
                
                logging.debug(f"[Slider Reload] Mode: {mode_name}, cfg_key: {mode_cfg_key}, mode_cfg keys: {list(mode_cfg.keys())}")
                
                # Reload intensity slider from mode config
                intensity_min = int(mode_cfg.get("greyscale_intensity_min_pct", GREYSCALE_INTENSITY_MIN_DEFAULT))
                intensity_max = int(mode_cfg.get("greyscale_intensity_max_pct", GREYSCALE_INTENSITY_MAX_DEFAULT))
                logging.debug(f"[Slider Reload] Intensity from config: min={mode_cfg.get('greyscale_intensity_min_pct', 'NOT_FOUND')}, max={mode_cfg.get('greyscale_intensity_max_pct', 'NOT_FOUND')}")
                logging.debug(f"[Slider Reload] Intensity final values: {intensity_min}-{intensity_max}%")
                
                if hasattr(self, 'greyscale_intensity_range_slider'):
                    self._range_slider_min = intensity_min
                    self._range_slider_max = intensity_max
                    self.greyscale_intensity_range_slider.set_values(intensity_min, intensity_max)
                    if hasattr(self, 'greyscale_min_value_lbl'):
                        self.greyscale_min_value_lbl.setText(f"{intensity_min}%")
                    if hasattr(self, 'greyscale_max_value_lbl'):
                        self.greyscale_max_value_lbl.setText(f"{intensity_max}%")
                
                # Reload coverage slider from mode config
                coverage_min_raw = mode_cfg.get("greyscale_coverage_fail_min_pct", GREYSCALE_COVERAGE_FAIL_MIN_DEFAULT)
                coverage_max_raw = mode_cfg.get("greyscale_coverage_fail_max_pct", GREYSCALE_COVERAGE_FAIL_MAX_DEFAULT)
                coverage_min = float(coverage_min_raw)
                coverage_max = float(coverage_max_raw)
                logging.debug(f"[Slider Reload] Coverage from config: min={coverage_min_raw}, max={coverage_max_raw}")
                logging.debug(f"[Slider Reload] Coverage final values: {coverage_min}-{coverage_max}%")
                
                if hasattr(self, 'greyscale_coverage_threshold_slider'):
                    self._coverage_threshold = coverage_max
                    self._coverage_range_min = 0.0
                    self._coverage_range_max = coverage_max
                    self.greyscale_coverage_threshold_slider.set_value(int(coverage_max))
                    logging.debug(f"[Slider Reload] Set coverage threshold slider to: {int(coverage_max)}")
                    if hasattr(self, 'greyscale_coverage_value_lbl'):
                        self.greyscale_coverage_value_lbl.setText(f"{int(coverage_max)}%")

                # Reload small ink dot range from mode config
                small_min_raw = mode_cfg.get("small_min_pct", SMALL_MIN_DEFAULT)
                small_max_raw = mode_cfg.get("small_max_pct", SMALL_MAX_DEFAULT)
                small_min = float(small_min_raw)
                small_max = float(small_max_raw)
                logging.debug(f"[Slider Reload] Small from config: min={small_min_raw}, max={small_max_raw}")
                logging.debug(f"[Slider Reload] Small final values: {small_min}-{small_max}%")
                
                if hasattr(self, 'small_range_slider'):
                    self._small_range_min = small_min
                    self._small_range_max = small_max
                    self.small_range_slider.set_values(int(small_min), int(small_max))
                    logging.debug(f"[Slider Reload] Set small slider to: {int(small_min)}-{int(small_max)}")
                    if hasattr(self, 'small_min_value_lbl'):
                        self.small_min_value_lbl.setText(f"{int(small_min)}%")
                    if hasattr(self, 'small_max_value_lbl'):
                        self.small_max_value_lbl.setText(f"{int(small_max)}%")

                # Reload missing-detection response delay from mode config
                missing_delay_fallback = MISSING_DETECTION_RESPONSE_DELAY_DIE_COUNT if is_die_count else MISSING_DETECTION_RESPONSE_DELAY_IDI
                missing_delay = float(mode_cfg.get("missing_detection_response_delay_sec", missing_delay_fallback))
                if hasattr(self, 'missing_timing_spin'):
                    self.missing_timing_spin.blockSignals(True)
                    self.missing_timing_spin.setValue(missing_delay)
                    self.missing_timing_spin.blockSignals(False)
                logging.debug(f"[Slider Reload] Missing response delay final value: {missing_delay:.2f}s")
                
                logging.info(f"âœ… Reloaded greyscale sliders for {mode_name} mode: intensity {intensity_min}-{intensity_max}%, coverage {int(coverage_min)}-{int(coverage_max)}%")
            except Exception as e:
                logging.warning(f"Failed to reload greyscale sliders on mode change: {e}", exc_info=True)
            
            # IDI Mode: Show all model-related detection controls
            if hasattr(self, '_model_related_controls'):
                for control, label_text in self._model_related_controls:
                    if hasattr(control, 'setVisible'):
                        control.setVisible(is_idi_mode)
            
            # Hide the area threshold row completely in all modes
            if hasattr(self, '_area_threshold_row_index') and hasattr(self, 'controls_widget'):
                try:
                    group = self.controls_widget.findChild(QtWidgets.QGroupBox)
                    if group:
                        for layout in group.findChildren(QtWidgets.QFormLayout):
                            label_item = layout.itemAt(self._area_threshold_row_index, QtWidgets.QFormLayout.LabelRole)
                            field_item = layout.itemAt(self._area_threshold_row_index, QtWidgets.QFormLayout.FieldRole)
                            if label_item and label_item.widget():
                                label_item.widget().setVisible(False)
                            if field_item and field_item.widget():
                                field_item.widget().setVisible(False)
                except Exception:
                    pass
            
            # Hide model-related form rows in Die Count mode
            if hasattr(self, '_form_model_rows'):
                form = None
                try:
                    group = self.controls_widget.findChild(QtWidgets.QGroupBox)
                    if group:
                        for layout in group.findChildren(QtWidgets.QFormLayout):
                            form = layout
                            break
                except Exception:
                    pass
                
                if form:
                    for row_idx in self._form_model_rows:
                        try:
                            label_item = form.itemAt(row_idx, QtWidgets.QFormLayout.LabelRole)
                            field_item = form.itemAt(row_idx, QtWidgets.QFormLayout.FieldRole)
                            if label_item and label_item.widget():
                                label_item.widget().setVisible(is_idi_mode)
                            if field_item and field_item.widget():
                                field_item.widget().setVisible(is_idi_mode)
                        except Exception:
                            pass
            
            # Show Die Count specific controls (blur) - keep visible in both modes
            if hasattr(self, 'blur_spin'):
                self.blur_spin.setVisible(True)
            
            # Show/hide model status label (only in IDI mode)
            if hasattr(self, 'model_status_lbl'):
                self.model_status_lbl.setVisible(False)
            
            # Show inkdot position label only in IDI mode (hide for Die Count)
            if hasattr(self, 'info_inkdot_result_lbl'):
                self.info_inkdot_result_lbl.setVisible(False)

            if hasattr(self, 'idc_die_count_lbl'):
                self.idc_die_count_lbl.setVisible(is_die_count)
            if hasattr(self, 'idc_die_count_status_lbl'):
                self.idc_die_count_status_lbl.setVisible(is_die_count)
            if hasattr(self, 'idc_confirm_btn'):
                self.idc_confirm_btn.setVisible(is_die_count)
                if not is_die_count:
                    self.idc_confirm_btn.setEnabled(False)
                    self.idc_confirm_btn.setText('Generate cmap')
            if hasattr(self, 'track_in_btn'):
                self.track_in_btn.setVisible(is_die_count)
            if hasattr(self, 'ref_reset_btn'):
                self.ref_reset_btn.setVisible(is_die_count)
                if not is_die_count:
                    self.ref_reset_btn.setEnabled(False)
            if hasattr(self, 'gpu_group'):
                self.gpu_group.setVisible(False)
            
            # Bad inking cooldown is hidden from UI in all modes
            if hasattr(self, 'badInking_cd'):
                self.badInking_cd.setVisible(False)
                if hasattr(self, 'badInking_cd_lbl'):
                    self.badInking_cd_lbl.setVisible(False)
            
            # Show greyscale detection controls only in Die Count mode and IDI if needed.
            show_greyscale_controls = is_die_count or is_idi_mode
            greyscale_controls = [
                ('greyscale_intensity_range_slider', None),
                ('greyscale_min_value_lbl', None),
                ('greyscale_max_value_lbl', None),
                ('greyscale_coverage_threshold_slider', None),
                ('missing_timing_spin', None),
                ('detect_missing_check', None)
            ]
            
            for control_name, _ in greyscale_controls:
                if hasattr(self, control_name):
                    control = getattr(self, control_name)
                    if hasattr(control, 'setVisible'):
                        control.setVisible(show_greyscale_controls)
            
            # Hide inference_delay in Die Count mode (IDI-specific, model-based only)
            if hasattr(self, 'period_inference_spin'):
                self.period_inference_spin.setVisible(False)
            
            # Hide blur threshold and unrelated controls in Die Count mode
            if hasattr(self, 'blur_spin'):
                self.blur_spin.setVisible(False)
            if hasattr(self, 'blur_lbl'):
                self.blur_lbl.setVisible(False)
            if hasattr(self, 'detect_shape_check'):
                self.detect_shape_check.setVisible(False)
            if hasattr(self, 'detect_small_check'):
                self.detect_small_check.setVisible(False)
            if hasattr(self, 'small_range_slider'):
                self.small_range_slider.setVisible(False)
            if hasattr(self, 'small_min_value_lbl'):
                self.small_min_value_lbl.setVisible(False)
            if hasattr(self, 'small_max_value_lbl'):
                self.small_max_value_lbl.setVisible(False)
            if hasattr(self, 'detect_intersect_check'):
                self.detect_intersect_check.setVisible(False)
            if hasattr(self, 'intersect_accept_spin'):
                self.intersect_accept_spin.setVisible(False)
            if hasattr(self, 'grid_check'):
                self.grid_check.setVisible(False)
            if hasattr(self, 'detect_missing_check'):
                self.detect_missing_check.setVisible(False)
            if hasattr(self, 'force_pass_check'):
                self.force_pass_check.setVisible(False)
            
            # HIDE SMALL INK DOT DETECTION COMPLETELY IN DIE COUNT MODE (not needed for IDC)
            # Hide the checkbox and slider controls
            small_ink_dot_controls = [
                'detect_small_check',
                'small_range_slider',
                'small_min_value_lbl',
                'small_max_value_lbl'
            ]
            for control_name in small_ink_dot_controls:
                if hasattr(self, control_name):
                    control = getattr(self, control_name)
                    if hasattr(control, 'setVisible'):
                        control.setVisible(is_idi_mode)  # Only visible in IDI mode
            
            # Hide the entire form row (label + field) for small ink dot in IDC mode
            if hasattr(self, '_small_ink_dot_row_index') and hasattr(self, 'controls_widget'):
                try:
                    group = self.controls_widget.findChild(QtWidgets.QGroupBox)
                    if group:
                        for layout in group.findChildren(QtWidgets.QFormLayout):
                            row_idx = self._small_ink_dot_row_index
                            try:
                                label_item = layout.itemAt(row_idx, QtWidgets.QFormLayout.LabelRole)
                                field_item = layout.itemAt(row_idx, QtWidgets.QFormLayout.FieldRole)
                                if label_item and label_item.widget():
                                    label_item.widget().setVisible(is_idi_mode)
                                if field_item and field_item.widget():
                                    field_item.widget().setVisible(is_idi_mode)
                            except Exception:
                                pass
                except Exception:
                    pass
            
            # Hide the entire form row (label + field) for intersect accept in Die Count mode
            if hasattr(self, '_intersect_accept_row_index') and hasattr(self, 'controls_widget'):
                try:
                    group = self.controls_widget.findChild(QtWidgets.QGroupBox)
                    if group:
                        for layout in group.findChildren(QtWidgets.QFormLayout):
                            row_idx = self._intersect_accept_row_index
                            try:
                                label_item = layout.itemAt(row_idx, QtWidgets.QFormLayout.LabelRole)
                                field_item = layout.itemAt(row_idx, QtWidgets.QFormLayout.FieldRole)
                                if label_item and label_item.widget():
                                    label_item.widget().setVisible(False)
                                if field_item and field_item.widget():
                                    field_item.widget().setVisible(False)
                            except Exception:
                                pass
                except Exception:
                    pass
            
            # Keep timing labels visible in both modes for consistent UI.
            if hasattr(self, 'inference_delay_label'):
                self.inference_delay_label.setVisible(is_idi_mode)  # Only show in IDI mode (model-based)
            
            # Also hide greyscale form labels in Die Count mode
            if hasattr(self, 'detect_missing_check'):
                try:
                    group = self.controls_widget.findChild(QtWidgets.QGroupBox)
                    if group:
                        for layout in group.findChildren(QtWidgets.QFormLayout):
                            for i in range(layout.rowCount()):
                                field_item = layout.itemAt(i, QtWidgets.QFormLayout.FieldRole)
                                if field_item:
                                    widget = field_item.widget()
                                    greyscale_widgets = []
                                    if hasattr(self, 'greyscale_intensity_range_slider'):
                                        greyscale_widgets.append(self.greyscale_intensity_range_slider)
                                    if hasattr(self, 'greyscale_min_value_lbl'):
                                        greyscale_widgets.append(self.greyscale_min_value_lbl)
                                    if hasattr(self, 'greyscale_max_value_lbl'):
                                        greyscale_widgets.append(self.greyscale_max_value_lbl)
                                    if hasattr(self, 'greyscale_coverage_threshold_slider'):
                                        greyscale_widgets.append(self.greyscale_coverage_threshold_slider)
                                    if hasattr(self, 'missing_timing_spin'):
                                        greyscale_widgets.append(self.missing_timing_spin)
                                    if hasattr(self, 'period_inference_spin'):
                                        greyscale_widgets.append(self.period_inference_spin)
                                    if hasattr(self, 'detect_missing_check'):
                                        greyscale_widgets.append(self.detect_missing_check)
                                    
                                    if widget in greyscale_widgets:
                                        label_item = layout.itemAt(i, QtWidgets.QFormLayout.LabelRole)
                                        if label_item and label_item.widget():
                                            label_item.widget().setVisible(show_greyscale_controls)
                except Exception:
                    pass
                    if hasattr(self, 'badInking_cd'):
                        self.badInking_cd.setVisible(False)
                    if hasattr(self, 'badInking_cd_lbl'):
                        self.badInking_cd_lbl.setVisible(False)
                except Exception:
                    pass
            
            if is_die_count:
                logging.info("ðŸ“‹ Die Count mode: hiding model-related detection controls")
            else:
                logging.info("ðŸ”§ IDI mode: showing all detection controls")
                
        except Exception as e:
            logging.error(f"Error updating controls for mode '{mode}': {e}")

    def _get_camera_config(self, mode: str | None = None) -> dict:
        """Return the camera configuration for the current inspection mode."""
        try:
            selected_mode = mode or str(getattr(self, '_current_inspection_mode', 'IDI') or 'IDI').strip()
            camera_by_mode = self.config.get('camera_by_mode', {}) if isinstance(self.config.get('camera_by_mode'), dict) else {}
            mode_cam_cfg = camera_by_mode.get(selected_mode)
            if not isinstance(mode_cam_cfg, dict):
                # Die Count is the only supported camera profile; keep its
                # resolution settings for any legacy mode lookup as well.
                mode_cam_cfg = camera_by_mode.get('Die Count')
            if isinstance(mode_cam_cfg, dict):
                camera_cfg = dict(mode_cam_cfg)
            else:
                top_level_cam = self.config.get('camera', {})
                camera_cfg = dict(top_level_cam) if isinstance(top_level_cam, dict) else {}
            if selected_mode == 'Die Count':
                camera_cfg['backend'] = 'opencv'
            return camera_cfg
        except Exception:
            return {'backend': 'opencv'}

    def _apply_camera_config_to_ui(self):
        # No backend selector in Die Count mode; camera stays OpenCV only.
        return

    @QtCore.pyqtSlot(int)
    def _on_camera_backend_changed(self, index: int):
        """Handle camera backend selection change (OpenCV or Baumer).
        
        Args:
            index: ComboBox index (0=OpenCV, 1=Baumer)
        """
        try:
            selected_backend = "baumer" if index == 1 else "opencv"
            current_backend = str(self._get_camera_config().get("backend", "opencv")).lower()
            
            if selected_backend == current_backend:
                return  # No change needed
            
            logging.info(f"ðŸ“· Camera backend change requested: {current_backend} -> {selected_backend}")
            
            # Show confirmation dialog
            confirm_msg = QtWidgets.QMessageBox(self)
            confirm_msg.setIcon(QtWidgets.QMessageBox.Warning)
            confirm_msg.setWindowTitle("Switch Camera Backend")
            confirm_msg.setText("Confirm camera backend change")
            
            if selected_backend == "baumer":
                confirm_msg.setInformativeText(
                    "Switch to Baumer camera?\n\n"
                    "The application will need to be restarted for the change to take effect.\n"
                    "Press OK to confirm."
                )
            else:
                confirm_msg.setInformativeText(
                    "Switch to OpenCV (default camera)?\n\n"
                    "The application will need to be restarted for the change to take effect.\n"
                    "Press OK to confirm."
                )
            
            confirm_msg.setStandardButtons(QtWidgets.QMessageBox.Ok | QtWidgets.QMessageBox.Cancel)
            confirm_msg.setDefaultButton(QtWidgets.QMessageBox.Cancel)
            
            if confirm_msg.exec_() != QtWidgets.QMessageBox.Ok:
                logging.info(f"ðŸ“· Camera backend change cancelled")
                try:
                    self.camera_selector.blockSignals(True)
                    self.camera_selector.setCurrentIndex(0 if current_backend == "opencv" else 1)
                except Exception:
                    pass
                finally:
                    try:
                        self.camera_selector.blockSignals(False)
                    except Exception:
                        pass
                return
            
            # Update config
            try:
                current_mode = str(getattr(self, '_current_inspection_mode', 'IDI') or 'IDI').strip()
                if not isinstance(self.config.get('camera_by_mode'), dict):
                    self.config['camera_by_mode'] = {}
                if not isinstance(self.config['camera_by_mode'].get(current_mode), dict):
                    self.config['camera_by_mode'][current_mode] = {}
                self.config['camera_by_mode'][current_mode]['backend'] = selected_backend

                with open(CONFIG_FILE, 'w', encoding='utf-8') as f:
                    json.dump(self.config, f, indent=4)
                logging.info(f"ðŸ”„ Persisted camera backend -> {selected_backend} (config.json)")
                
                # Notify user that restart is required
                restart_msg = QtWidgets.QMessageBox(self)
                restart_msg.setIcon(QtWidgets.QMessageBox.Information)
                restart_msg.setWindowTitle("Restart Required")
                restart_msg.setText("Camera backend updated successfully!")
                restart_msg.setInformativeText(
                    f"Camera backend changed to: {selected_backend.upper()}\n\n"
                    "Please restart the application to use the new camera backend."
                )
                restart_msg.setStandardButtons(QtWidgets.QMessageBox.Ok)
                restart_msg.exec_()
                
            except Exception as e:
                logging.error(f"Failed to persist camera backend change: {e}")
                QtWidgets.QMessageBox.critical(self, "Error", f"Failed to save camera backend: {e}")
                # Reset dropdown
                try:
                    self.camera_selector.blockSignals(True)
                    self.camera_selector.setCurrentIndex(0 if current_backend == "opencv" else 1)
                except Exception:
                    pass
                finally:
                    try:
                        self.camera_selector.blockSignals(False)
                    except Exception:
                        pass
        
        except Exception as e:
            logging.error(f"Error changing camera backend: {e}")

    @QtCore.pyqtSlot()
    def lock_mode_selection(self):
        """Mode toggle is always enabled - no locking applied."""
        logging.debug("Mode toggle remains ENABLED - can be changed anytime")

    def _update_mode_label(self, status_text=""):
        """Update mode label with current inspection mode and optional status.
        
        Args:
            status_text: Optional status (e.g., "Detection", "Draw Ref1 (Align)", "Standby")
        """
        # Mode label display removed - mode controlled by toggle switch only
        pass
    
    def _get_local_ip_address(self) -> str:
        try:
            import socket
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                sock.connect(("8.8.8.8", 80))
                return sock.getsockname()[0]
            except Exception:
                return socket.gethostbyname(socket.gethostname())
            finally:
                sock.close()
        except Exception:
            return "127.0.0.1"

    @QtCore.pyqtSlot()
    def _update_network_status_labels(self):
        import socket
        # Use the configured host from config, not the resolved bind address
        host = getattr(self, "_network_host", "127.0.0.1")
        port = getattr(self, "_network_port", 8888)
        enabled = getattr(self, "_network_enabled", True)
        connected = False

        inactivity_timeout = 900
        last_command_time = None
        if hasattr(self, "connection_server") and self.connection_server:
            # Get port from connection_server if available
            port = self.connection_server.port or port
            connected = bool(self.connection_server.client_connected)
            last_command_time = getattr(self.connection_server, 'last_command_time', None)
            try:
                net_cfg = self.config.get("network", {}) if hasattr(self, 'config') else {}
                inactivity_timeout = float(net_cfg.get("inactivity_disconnect_timeout_seconds", 900))
            except Exception:
                inactivity_timeout = 900

        # Determine if we've exceeded inactivity timeout
        time_since_command = None
        if last_command_time is not None:
            from datetime import datetime as _dt
            time_since_command = (_dt.now() - last_command_time).total_seconds()

        # Display the configured host and port from config file
        host_name = socket.gethostname()
        self.network_info_lbl.setText(f"Connect to: {host}:{port}")

        if not enabled:
            self.network_status_lbl.setText("Server disabled")
            self.network_status_lbl.setStyleSheet(
                "QLabel { color: white; background-color: #6c757d; border-radius: 10px; padding: 4px 10px; font-weight: bold; font-size: 11px; }"
            )
        elif connected:
            self.network_status_lbl.setText("Connected")
            self.network_status_lbl.setStyleSheet(
                "QLabel { color: white; background-color: #28a745; border-radius: 10px; padding: 4px 10px; font-weight: bold; font-size: 11px; }"
            )
        elif time_since_command is not None and time_since_command <= inactivity_timeout:
            # Socket not connected but within inactivity timeout â€” waiting for reconnection
            self.network_status_lbl.setText("Waiting")
            self.network_status_lbl.setStyleSheet(
                "QLabel { color: white; background-color: #fd7e14; border-radius: 10px; padding: 4px 10px; font-weight: bold; font-size: 11px; }"
            )
        else:
            self.network_status_lbl.setText("Disconnected")
            self.network_status_lbl.setStyleSheet(
                "QLabel { color: white; background-color: #dc3545; border-radius: 10px; padding: 4px 10px; font-weight: bold; font-size: 11px; }"
            )

    def ensure_session(self, prompt_if_needed: bool = True) -> bool:
        try:
            if utils.CURRENT_SESSION and isinstance(utils.CURRENT_SESSION, str) and os.path.isdir(utils.CURRENT_SESSION):
                if self.session_info and not self.session_info.get("session_folder"):
                    self.session_info["session_folder"] = utils.CURRENT_SESSION
                self._update_info_labels()
                return True

            if self.session_info and all(k in self.session_info for k in ("mask_set", "part_id", "lot_id", "lot_folder")):
                base_folder = self.session_info["lot_folder"]
                try:
                    session = utils.start_new_session(base_folder=base_folder)
                    self.collect_folder = session
                    self.session_info["session_folder"] = session
                    # Mode label display removed
                    # Info labels removed
                    return True
                except Exception as e:
                    if prompt_if_needed:
                        QtWidgets.QMessageBox.critical(self, "Session Error", f"Failed to start session:\n{e}")
                    return False

            if not prompt_if_needed:
                return False

            dialog = PartLotDialog(self)
            result = dialog.exec_()
            if result != QtWidgets.QDialog.Accepted:
                return False

            mask_set = dialog.mask_set.strip().upper()
            part_id  = dialog.part_id.strip().upper()
            lot_id   = dialog.lot_id.strip().upper()
            if not mask_set or not part_id or not lot_id:
                QtWidgets.QMessageBox.warning(self, "Missing", "Mask Set, Part ID and Lot ID are required.")
                return False

            base_folder = RESOLVED["tink_dir"]
            mask_folder = os.path.join(base_folder, mask_set)
            part_folder = os.path.join(mask_folder, part_id)
            lot_folder  = os.path.join(part_folder, lot_id)

            try:
                os.makedirs(lot_folder, exist_ok=True)
            except Exception as e:
                QtWidgets.QMessageBox.critical(self, "Folder Error", f"Failed to create folders:\n{e}")
                return False

            try:
                session = utils.start_new_session(base_folder=lot_folder)
            except Exception as e:
                QtWidgets.QMessageBox.critical(self, "Session Error", f"Failed to start session:\n{e}")
                return False

            # Remove previous session handler if it exists
            if hasattr(self, '_session_handler') and self._session_handler:
                try:
                    logging.getLogger().removeHandler(self._session_handler)
                    self._session_handler.close()
                    self._session_handler = None
                except Exception as e:
                    logging.warning(f"Failed to cleanup previous session handler: {e}")

            # No separate session.log file is used. Daily log file captures the relevant events.
            self._session_handler = None

            self.collect_folder = session
            self.session_info = {
                "mask_set": mask_set,
                "part_id": part_id,
                "lot_id": lot_id,
                "lot_folder": lot_folder,
                "session_folder": session
            }

            # Mode label display removed
            
            # Log network configuration info
            network_cfg = config.get("network", {})
            enable_server = network_cfg.get("enable_server", True)
            server_host = network_cfg.get("host", "127.0.0.1")
            server_port = network_cfg.get("port", 8888)
            
            ip_status = "YES" if enable_server else "NO"
            
            logging.info(f"ðŸŸ¢ Session ready ({TINK_ID}) Mask: {mask_set}, Part: {part_id}, Lot: {lot_id}, Session: {session}")
            logging.info(f"ðŸ“¡ Network IP Address: {server_host}:{server_port} | Enabled: {ip_status}")
            
            self._update_info_labels()
            self._update_network_status_labels()
            return True
        except Exception as e:
            logging.exception("ensure_session failed: %s", e)
            if prompt_if_needed:
                QtWidgets.QMessageBox.critical(self, "Error", f"Failed to prepare session:\n{e}")
            return False

    @QtCore.pyqtSlot(str, str, str, str)
    def show_insp_result_review_dialog(self, inst_name: str, pos: str, result: str, summary: str) -> bool:
        """Show a blocking review dialog with the processed grid result list before ACK is sent."""
        if QtCore.QThread.currentThread() is not self.thread():
            try:
                # Prepare a place to receive the result from the GUI thread.
                # Use a simple attribute on the main window since
                # BlockingQueuedConnection will block until the slot returns.
                self._last_insp_review_result = False
                QtCore.QMetaObject.invokeMethod(
                    self,
                    '_show_insp_result_review_dialog_on_ui_thread',
                    QtCore.Qt.BlockingQueuedConnection,
                    QtCore.Q_ARG(str, inst_name),
                    QtCore.Q_ARG(str, pos),
                    QtCore.Q_ARG(str, result),
                    QtCore.Q_ARG(str, summary),
                )
                return bool(getattr(self, '_last_insp_review_result', False))
            except Exception:
                logging.exception('Failed to marshal inspection review dialog to GUI thread; falling back to direct dialog creation')

        return self._show_insp_result_review_dialog_on_ui_thread(inst_name, pos, result, summary)

    @QtCore.pyqtSlot(str, str, str, str)
    def _show_insp_result_review_dialog_on_ui_thread(self, inst_name: str, pos: str, result: str, summary: str) -> bool:
        """Create the dialog on the GUI thread without a cross-thread parent."""
        try:
            dialog = QtWidgets.QDialog(None)
            dialog.setAttribute(QtCore.Qt.WA_DeleteOnClose, True)
            dialog.setWindowTitle(f"Inspection Review: {inst_name} @ {pos or 'N/A'}")
            dialog.setModal(True)
            dialog.resize(500, 420)
            dialog.setWindowFlags(dialog.windowFlags() | QtCore.Qt.WindowSystemMenuHint | QtCore.Qt.WindowTitleHint)

            layout = QtWidgets.QVBoxLayout(dialog)
            title = QtWidgets.QLabel(f"{inst_name} result review")
            title.setStyleSheet("font-weight: bold; font-size: 12px;")
            layout.addWidget(title)

            meta = QtWidgets.QLabel(f"POS: {pos or 'N/A'}   RESULT: {str(result or 'P').upper()}")
            layout.addWidget(meta)

            text_edit = QtWidgets.QPlainTextEdit()
            text_edit.setReadOnly(True)
            text_edit.setPlainText(summary or "No processed grid results available.")
            layout.addWidget(text_edit)

            button_box = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
            button_box.accepted.connect(dialog.accept)
            button_box.rejected.connect(dialog.reject)
            layout.addWidget(button_box)

            result_code = dialog.exec_()
            accepted = result_code == QtWidgets.QDialog.Accepted
            # Store the result so callers marshalled via BlockingQueuedConnection
            # can read the outcome after invokeMethod returns.
            try:
                self._last_insp_review_result = bool(accepted)
            except Exception:
                # If the main window has been destroyed or attribute can't be set,
                # ignore and continue returning the dialog result.
                pass
            if accepted:
                logging.info(f"âœ… Inspection review accepted for {inst_name} POS={pos}: Result={result}")
            else:
                logging.warning(f"âš ï¸ Inspection review cancelled for {inst_name} POS={pos}")
            return accepted
        except Exception:
            logging.exception('Failed to show processed-grid inspection review dialog')
            return True

    @QtCore.pyqtSlot()
    def show_ref_dialog(self):
        """Show reference drawing dialog on main thread for INKDOT_DISTANCE.
        
        This method is called via invokeMethod from the ConnectionServer thread
        to ensure the dialog is created and executed on the main Qt thread.
        Creates the ReferenceDrawingDialog and displays it without blocking.
        """
        try:
            pending = getattr(self, '_pending_ref_dialog', None)
            if pending is not None:
                try:
                    # If the pending dialog exists but is no longer visible, clear it and continue
                    if not getattr(pending, 'isVisible', lambda: False)() or not pending.isVisible():
                        try:
                            pending.deleteLater()
                        except Exception:
                            pass
                        try:
                            self._pending_ref_dialog = None
                        except Exception:
                            pass
                    else:
                        # Already visible - bring to front and skip creating another
                        try:
                            pending.raise_()
                            pending.activateWindow()
                        except Exception:
                            pass
                        logging.info('âœ… Reference dialog already pending and visible, skipping duplicate show_ref_dialog')
                        return
                except Exception:
                    # On any issue, clear the pending reference and continue
                    try:
                        self._pending_ref_dialog = None
                    except Exception:
                        pass
            if getattr(self, '_saved_ref_box1', None) is not None:
                logging.info('ðŸ“‹ INKDOT_DISTANCE: clearing previous reference for fresh dialog')
                self._saved_ref_box1 = None
                self._saved_ref_box2 = None
                self._ref_dialog_shown = False
                self.ref_draw_mode = False
                self.ref_draw_target = 1
                self._hide_prev_grid = True

            # Clear prior IDC spacing history so a fresh ref selection does not
            # inherit stale gap values from the previous cycle and trigger false
            # warnings on the next layout redraw.
            self._last_idc_raw_x_gap = None
            self._last_idc_raw_y_gap = None
            # Load model when dialog pops up
            if hasattr(self, "_load_model"):
                try:
                    QtCore.QTimer.singleShot(0, self._load_model)
                    logging.info("ðŸ“‹ Scheduled model load when reference dialog shown")
                except Exception:
                    try:
                        QtCore.QMetaObject.invokeMethod(self, "_load_model", QtCore.Qt.QueuedConnection)
                    except Exception:
                        self._load_model()
            
            dialog = ReferenceDrawingDialog(
                parent=self,
                main_window=self,
                control_map_name=getattr(self, '_wafer_control_map_name', ''),
                device_name=getattr(self, '_wafer_device_name', ''),
                lot_name=getattr(self, '_wafer_lot_name', ''),
                wafer_id=getattr(self, '_wafer_id', '')
            )
            self._pending_ref_dialog = dialog

            def cleanup():
                try:
                    self._pending_ref_dialog = None
                except Exception:
                    pass

            dialog.finished.connect(cleanup)
            dialog.show()
            logging.info('ðŸ“‹ Reference drawing dialog shown for INKDOT_DISTANCE command')

        except Exception as e:
            logging.error(f"âŒ Error in show_ref_dialog: {e}")

    @QtCore.pyqtSlot()
    def show_ref_dialog_die_count(self):
        """Show reference drawing dialog for Die Count mode (INKDOT_DISTANCE command).
        
        Die Count mode simplification:
        - User draws Ref1 and Ref2 (same as IDI mode)
        - No inkdot position selector (POS will default to 0)
        - Used when INKDOT_DISTANCE command is received in Die Count mode
        """
        try:
            logging.info("ðŸ“‹ Die Count mode: Showing reference drawing dialog for INKDOT_DISTANCE")
            
            pending = getattr(self, '_pending_ref_dialog', None)
            if pending is not None:
                try:
                    if not getattr(pending, 'isVisible', lambda: False)() or not pending.isVisible():
                        try:
                            pending.deleteLater()
                        except Exception:
                            pass
                        try:
                            self._pending_ref_dialog = None
                        except Exception:
                            pass
                    else:
                        try:
                            pending.raise_()
                            pending.activateWindow()
                        except Exception:
                            pass
                        logging.info('âœ… Reference die-count dialog already pending and visible, skipping duplicate show_ref_dialog_die_count')
                        return
                except Exception:
                    try:
                        self._pending_ref_dialog = None
                    except Exception:
                        pass
            
            # Clear any previous references to force fresh drawing
            self._saved_ref_box1 = None
            self._saved_ref_box2 = None
            self._saved_ref_box3 = None
            self._alignment_box = None
            self._alignment_box_draw_mode = False
            self._die_count_greyscale_results = {}
            self._last_displayed_box_states = {}
            self._displayed_box_states_for_cmap.clear()
            self._accumulated_insp_marks.clear()
            self._displayed_boxes_for_cmap = set()
            self._proj_pairs_cache = []
            self._roi_box = None
            self._roi_draw_mode = False
            self.ref_edit_mode = False
            self._ref_dialog_shown = False
            self._idc_use_generated_cmap_for_live_overlay = False
            if getattr(self, 'detector', None) is not None:
                try:
                    self.detector.clear_reference()
                except Exception:
                    logging.debug('Could not clear previous detector reference before Track In redraw', exc_info=True)
            self._set_idc_confirm_button_ready(False)
            
            self.ref_draw_mode = True
            self.ref_draw_target = 1
            self._hide_prev_grid = True
            
            # Create and show the reference drawing dialog
            dialog = ReferenceDrawingDialog(
                parent=self,
                main_window=self,
                control_map_name=getattr(self, '_wafer_control_map_name', ''),
                device_name=getattr(self, '_wafer_device_name', ''),
                lot_name=getattr(self, '_wafer_lot_name', ''),
                wafer_id=getattr(self, '_wafer_id', '')
            )
            self._pending_ref_dialog = dialog
            
            def cleanup():
                try:
                    self._pending_ref_dialog = None
                except Exception:
                    pass
            
            dialog.finished.connect(cleanup)
            dialog.show()
            logging.info('ðŸ“‹ Die Count mode reference dialog shown for INKDOT_DISTANCE')
        except Exception as e:
            logging.error(f'âŒ Failed to show Die Count reference dialog: {e}')

    @QtCore.pyqtSlot(str)
    def show_idc_cmap_ready_dialog(self, message: str):
        """Show a blocking confirmation dialog after IDC refs are drawn."""
        try:
            QtWidgets.QMessageBox.information(self, "IDC cmap generated", message, QtWidgets.QMessageBox.Ok)
        except Exception as e:
            logging.error(f'âŒ Failed to show IDC cmap ready dialog: {e}')

    def _prompt_split_wafer_dialog(self, wafer_ids, good_die_count):
        """Disabled: no split-wafer confirmation popup is shown anymore."""
        return ''

    @QtCore.pyqtSlot()
    def _show_split_wafer_prompt_dialog(self):
        """UI-thread wrapper used by END_LOT to ask which wafers should be excluded from the API payload."""
        prompt_state = getattr(self, '_split_wafer_prompt_state', None)
        if prompt_state is None:
            return

        try:
            self.hide_end_lot_loading()
        except Exception:
            pass

        wafer_ids = getattr(self, '_split_wafer_prompt_wafer_ids', [])
        good_die_count = getattr(self, '_split_wafer_prompt_good_die_count', [])
        prompt_state['value'] = self._prompt_split_wafer_dialog(wafer_ids, good_die_count)

    @QtCore.pyqtSlot()
    def _on_track_in_clicked(self):
        """Start a new Die Count control-map entry only when the operator requests it."""
        if getattr(self, '_current_inspection_mode', None) != 'Die Count':
            return
        logging.info('Track In clicked: requesting a new control map from the operator')
        self.prompt_for_control_map_name()

    def _clear_track_in_display(self, control_map_name: str):
        """Clear stale on-screen tracking data without deleting saved lot artifacts."""
        try:
            self.clear_thumbnails_for_end_lot()
            self.info_control_map_lbl.setText(f'ControlMap: {control_map_name}')
            self.info_device_lbl.setText('Device: -')
            self.info_lot_lbl.setText('Lot: -')
            self.info_wafer_lbl.setText('Wafer: -')

            # Reset only the in-memory display summary; saved reports and images stay intact.
            self._wafer_result_summary = {}
            self._wafer_result_history = []
            self._wafer_generation_status = {}
            self._last_lot_json_status = None

            # Hide old lot counts until the next wafer starts under this track-in.
            self._wafer_results_hidden_by_ctrlmap = True
            if getattr(self, 'wafer_results_list', None) is not None:
                self.wafer_results_list.clear()
                self.wafer_results_list.setVisible(False)
            if getattr(self, 'wafer_results_dialog', None) is not None:
                self.wafer_results_dialog.hide()
            logging.info('Track In display reset: cleared status labels and collected-image thumbnails')
        except Exception:
            logging.exception('Failed to clear previous Track In display')

    def _show_reference_drawing_warning(self):
        """Show a red blinking reminder before the operator draws reference boxes."""
        message = (
            'Before drawing the reference, ensure the dies to be scanned fit within the frame '
            'while minimizing the visibility of unscanned dies'
        )
        box = QtWidgets.QMessageBox(self)
        box.setWindowTitle('Warning')
        box.setIcon(QtWidgets.QMessageBox.Warning)
        box.setText(message)
        box.setStandardButtons(QtWidgets.QMessageBox.Ok)

        message_label = box.findChild(QtWidgets.QLabel, 'qt_msgbox_label')
        blink_timer = QtCore.QTimer(box)
        if message_label is not None:
            message_label.setStyleSheet('color: #ff0000; font-weight: bold;')
            blink_state = {'red': True}

            def blink_message_text():
                blink_state['red'] = not blink_state['red']
                color = '#ff0000' if blink_state['red'] else '#8b0000'
                message_label.setStyleSheet(f'color: {color}; font-weight: bold;')

            blink_timer.timeout.connect(blink_message_text)
            blink_timer.start(500)

        try:
            box.exec_()
        finally:
            blink_timer.stop()
            if message_label is not None:
                message_label.setStyleSheet('color: #ff0000; font-weight: bold;')

    @QtCore.pyqtSlot()
    def prompt_for_control_map_name(self):
        """Prompt operator for Control Map name (UI-thread). Stores in `_wafer_control_map_name`.
        After successful entry in IDC mode, immediately prompt to draw 3 reference boxes.
        OK button only enabled when input starts with 'FET_' prefix."""
        try:
            # Show custom input dialog with validation and a grey '_IDC' suffix indicator
            while True:
                class ControlMapDialog(QtWidgets.QDialog):
                    def __init__(self, parent=None):
                        super().__init__(parent)
                        self.setWindowTitle('Control Map')
                        self.setWindowFlags(self.windowFlags() & ~QtCore.Qt.WindowContextHelpButtonHint)
                        self.setModal(True)
                        layout = QtWidgets.QVBoxLayout(self)

                        lbl = QtWidgets.QLabel('Enter control map name (e.g. FET_BH36):')
                        layout.addWidget(lbl)

                        h = QtWidgets.QHBoxLayout()
                        self.text_input = QtWidgets.QLineEdit()
                        self.text_input.setPlaceholderText('FET_BH36')
                        h.addWidget(self.text_input)
                        self.suffix_lbl = QtWidgets.QLabel('_IDC')
                        self.suffix_lbl.setStyleSheet('color: #888;')
                        h.addWidget(self.suffix_lbl)
                        h.addStretch(1)
                        layout.addLayout(h)

                        btns = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
                        btns.button(QtWidgets.QDialogButtonBox.Ok).setText('OK')
                        btns.button(QtWidgets.QDialogButtonBox.Cancel).setText('Cancel')
                        layout.addWidget(btns)

                        btns.accepted.connect(self.accept)
                        btns.rejected.connect(self.reject)

                dlg = ControlMapDialog(self)
                # set IDC icon if available
                try:
                    icon_path = os.path.join(os.path.dirname(__file__), 'image', 'Designer.png')
                    if os.path.exists(icon_path):
                        dlg.setWindowIcon(QtGui.QIcon(icon_path))
                except Exception:
                    pass

                # validation function to control OK enablement
                def validate():
                    txt = dlg.text_input.text().strip().upper()
                    enabled = txt.startswith('FET_') and len(txt) > 4
                    try:
                        bb = dlg.findChild(QtWidgets.QDialogButtonBox)
                        if bb is not None:
                            bb.button(QtWidgets.QDialogButtonBox.Ok).setEnabled(enabled)
                    except Exception:
                        pass

                validate()
                dlg.text_input.textChanged.connect(lambda _: validate())

                # Show dialog
                result = dlg.exec_()

                if result != QtWidgets.QDialog.Accepted:
                    logging.info('âš ï¸ Operator cancelled control map input')
                    break

                text = str(dlg.text_input.text() or '').strip()

                # Validate prefix
                if not text.upper().startswith('FET_'):
                    try:
                        QtWidgets.QMessageBox.warning(self, 'Invalid', 'Control map name must start with "FET_" prefix (e.g., FET_BH36).')
                    except Exception:
                        pass
                    continue

                if len(text) <= 4:  # FET_ is 4 chars
                    try:
                        QtWidgets.QMessageBox.warning(self, 'Invalid', 'Control map name must be longer than "FET_". Enter a name or Cancel.')
                    except Exception:
                        pass
                    continue

                # store and update UI label; ensure _IDC suffix present and uppercase
                base = text.strip().upper()
                if base == 'FET_BB83_AZ':
                    base = 'FET_BB83'
                if not base.endswith('_IDC'):
                    base = f"{base}_IDC"
                self._wafer_control_map_name = base
                self._clear_track_in_display(base)
                self._idc_cmap_generated_path = None
                self._idc_cmap_source_path = None
                self._idc_cmap_ready_to_generate = False
                self._idc_cmap_confirmed = False
                try:
                    self._set_idc_confirm_button_ready(False)
                except Exception:
                    pass
                try:
                    self.info_control_map_lbl.setText(f"ControlMap: {self._wafer_control_map_name}")
                except Exception:
                    try:
                        QtCore.QMetaObject.invokeMethod(
                            self.info_control_map_lbl,
                            'setText',
                            QtCore.Qt.QueuedConnection,
                            QtCore.Q_ARG(str, f"ControlMap: {self._wafer_control_map_name}")
                        )
                    except Exception:
                        pass
                logging.info(f"ðŸ“‹ Control map set by operator: {self._wafer_control_map_name}")
                self._show_reference_drawing_warning()
                # Hide wafer results immediately after operator confirms control map
                try:
                    self._wafer_results_hidden_by_ctrlmap = True
                    if getattr(self, 'wafer_results_dialog', None):
                        try:
                            self.wafer_results_dialog.hide()
                        except Exception:
                            try:
                                QtCore.QMetaObject.invokeMethod(self.wafer_results_dialog, 'hide', QtCore.Qt.QueuedConnection)
                            except Exception:
                                pass
                except Exception:
                    pass

                # âœ… NEW: For IDC mode, immediately show reference drawing dialog after control map name is entered
                if getattr(self, '_current_inspection_mode', None) == 'Die Count':
                    logging.info("ðŸ“‹ IDC mode: Immediately prompting to draw 3 reference boxes...")
                    try:
                        QtCore.QTimer.singleShot(100, self.show_ref_dialog_die_count)
                    except Exception:
                        try:
                            QtCore.QMetaObject.invokeMethod(self, "show_ref_dialog_die_count", QtCore.Qt.QueuedConnection)
                        except Exception:
                            self.show_ref_dialog_die_count()
                
                break
        except Exception:
            logging.exception('Failed to prompt for control map name')

    def _ensure_lot_log_handler(self, control_map_name: str, device_name: str, lot_name: str, client_address=None):
        r"""Create or recreate lot.log handler for the current lot.
        
        Saves lot.log to UNC path: \\myse02nfcifs\ISMF_InkDot\Log\{tink}\{YYYY-MM-DD}\lot.log
        with daily organization by date.
        """
        if not control_map_name or not device_name or not lot_name:
            return

        try:
            import socket
            from datetime import datetime
            
            # Use logs_dir from config (\\myse02nfcifs\ISMF_InkDot\Log\{tink_id})
            # Path: {LOG_DIR}/{YYYYMMDD}.log (direct, no subfolders)
            logs_dir = RESOLVED["logs_dir"]
            os.makedirs(logs_dir, exist_ok=True)
            today_date = datetime.now().strftime("%Y%m%d")
            lot_log_path = os.path.join(logs_dir, f"{today_date}.log")

            # Recreate the lot handler only if the target lot folder changed.
            # If the existing handler already points to the same lot_log_path, keep it open.
            existing_path = getattr(self, '_lot_handler_path', None)
            if existing_path and os.path.abspath(existing_path) == os.path.abspath(lot_log_path):
                # already opened for this lot - keep using it
                logging.debug(f"lot.log already open at {lot_log_path}, skipping recreate")
                # ensure we still remember current lot tuple
                self._current_lot_tuple = (control_map_name, device_name, lot_name)
                return

            if hasattr(self, '_lot_handler') and self._lot_handler:
                try:
                    logging.getLogger().removeHandler(self._lot_handler)
                    self._lot_handler.close()
                except Exception:
                    pass
                self._lot_handler = None
                self._lot_handler_path = None

            current_mode = str(getattr(self, '_current_inspection_mode', 'IDI') or 'IDI').strip()
            logging.info(f"[MODE_STARTUP] Current inspection mode at lot log open: {current_mode}")
            self._lot_handler = None
            self._lot_handler_path = None
            self._current_lot_tuple = (control_map_name, device_name, lot_name)
            logging.info("âœ… Using shared daily log file for lot events")

            server_cfg = getattr(self, 'config', config).get('network', {})
            server_host = server_cfg.get('host', '127.0.0.1')
            server_port = server_cfg.get('port', 8888)
            enable_server = server_cfg.get('enable_server', True)
            server_status = "ENABLED" if enable_server else "DISABLED"

            # Keep a concise, single-line record in lot.log whether an external client is connected.
            # The verbose connection details are filtered from lot.log by LotLogFilter above,
            # so we log only this succinct status that other systems can read easily.
            connected = False
            conn_ip = None
            conn_port = None

            if client_address:
                connected = True
                conn_ip, conn_port = client_address[0], client_address[1]
            elif hasattr(self, 'connection_server') and self.connection_server:
                connected = bool(getattr(self.connection_server, 'client_connected', False))
                ca = getattr(self.connection_server, 'client_address', None)
                if ca:
                    conn_ip, conn_port = ca[0], ca[1]

            if connected:
                if conn_ip and conn_port:
                    logging.info(f"[EXTERNAL_CONNECTION] YES | {conn_ip}:{conn_port}")
                else:
                    logging.info(f"[EXTERNAL_CONNECTION] YES | {server_host}:{server_port}")
            else:
                if enable_server:
                    logging.info(f"[EXTERNAL_CONNECTION] NO | Server listening on {server_host}:{server_port}")
                else:
                    logging.info(f"[EXTERNAL_CONNECTION] NO | Network server disabled in config")
        except Exception as e:
            logging.error(f"âš ï¸ Failed to setup lot.log handler: {e}")

    @QtCore.pyqtSlot()
    def _auto_initialize_wafer_session(self):
        """
        Auto-initialize wafer session after successful START_WAFER command.
        Creates folder structure: TINK_ID -> control_map_name -> device_name -> lot_name -> wafer_id
        Only called after START_WAFER ECD=0 response.
        
        Sequence:
        1. Model load (if references already drawn)
        2. UI update (wafer label update)
        3. Folder creation (active_die, non_active_die, lot.log, wafer.log)
        """
        try:
            if not self._wafer_session_ready or not self._wafer_control_map_name or not self._wafer_device_name or not self._wafer_lot_name or not self._wafer_id:
                logging.warning("âš ï¸ Wafer session not ready - missing required fields")
                return False
            
            # Check if this is a new wafer session (different from previous)
            is_new_wafer = self._wafer_id != self._prev_wafer_id
            
            if is_new_wafer:
                logging.info(f"ðŸ†• New wafer session starting: {self._wafer_id}")
                
                # If previous session had a handler, clean it up
                if hasattr(self, '_session_handler') and self._session_handler:
                    try:
                        logging.getLogger().removeHandler(self._session_handler)
                        self._session_handler.close()
                        self._session_handler = None
                        logging.info("âœ… Previous session handler cleaned up")
                    except Exception as e:
                        logging.warning(f"âš ï¸ Failed to cleanup previous session handler: {e}")
            
            # Offload folder creation and log handler setup to a background thread
            def _init_worker():
                try:
                    # Strip "FET_" prefix from control_map_name for folder creation
                    control_map_for_folder = self._wafer_control_map_name
                    if control_map_for_folder.startswith("FET_"):
                        control_map_for_folder = control_map_for_folder[4:]
                        logging.debug(f"ðŸ“ Folder: {control_map_for_folder} (removed FET_ prefix)")

                    base_folder = RESOLVED["tink_dir"]
                    control_map_folder = os.path.join(base_folder, control_map_for_folder)
                    device_folder = os.path.join(control_map_folder, self._wafer_device_name)
                    lot_folder = os.path.join(device_folder, self._wafer_lot_name)
                    wafer_folder = os.path.join(lot_folder, self._wafer_id)

                    # Determine current inspection mode early (used throughout method)
                    current_mode = str(getattr(self, '_current_inspection_mode', 'IDI') or 'IDI').strip()
                    is_die_count_mode = (current_mode == 'Die Count')

                    # Track successful START_WAFER events per lot so the PNG export runs on the second one.
                    lot_key = (self._wafer_lot_name or '').strip()
                    if lot_key:
                        current_start_wafer_count = int(self._start_wafer_count_by_lot.get(lot_key, 0)) + 1
                        self._start_wafer_count_by_lot[lot_key] = current_start_wafer_count
                    else:
                        current_start_wafer_count = 0

                    # If operator hid wafer results via control map entry, re-show on second START_WAFER
                    try:
                        if getattr(self, '_wafer_results_hidden_by_ctrlmap', False) and lot_key:
                            if int(self._start_wafer_count_by_lot.get(lot_key, 0)) >= 2:
                                # Re-show wafer results in UI thread
                                try:
                                    self._wafer_results_hidden_by_ctrlmap = False
                                    if getattr(self, 'wafer_results_dialog', None):
                                        try:
                                            QtCore.QMetaObject.invokeMethod(self.wafer_results_dialog, 'show', QtCore.Qt.QueuedConnection)
                                        except Exception:
                                            try:
                                                self.wafer_results_dialog.show()
                                            except Exception:
                                                pass
                                except Exception:
                                    pass
                    except Exception:
                        pass

                    # Previous-wafer flush is triggered at the next START_WAFER or END_LOT,
                    # not here. This method initializes the new wafer session without exporting
                    # reports for the current wafer or for a same-wafer repeat.

                    # If lot folder already exists, preserve previous wafer image data by default.
                    # Only clear the existing lot folder when an explicit recreate request is set.
                    # This prevents loss of prior wafer images under the same lot.
                    if os.path.isdir(lot_folder):
                        try:
                            prev_lot = getattr(self, '_prev_lot_name', None)
                            recreate_requested = getattr(self, '_recreate_lot_requested', False)

                            # Only clear when the current lot name matches previous lot and
                            # a recreate was explicitly requested (e.g. user or external command).
                            if recreate_requested and (self._wafer_lot_name and self._wafer_lot_name == prev_lot):
                                import shutil
                                shutil.rmtree(lot_folder)
                                logging.info(f"ðŸ—‘ï¸ Cleared existing lot folder on explicit recreate request: {lot_folder}")
                                # reset the flag after action
                                try:
                                    self._recreate_lot_requested = False
                                except Exception:
                                    pass
                            else:
                                logging.info(f"â„¹ï¸ Preserving existing lot folder (not recreating): {lot_folder}")
                        except Exception as e:
                            logging.warning(f"âš ï¸ Failed to evaluate/clear lot folder: {e}")

                    try:
                        os.makedirs(wafer_folder, exist_ok=True)
                        logging.debug(f"âœ… Created wafer folder: {wafer_folder}")
                    except Exception as e:
                        logging.error(f"âŒ Failed to create wafer folder: {e}")
                        return

                    # Create different folder structures based on inspection mode
                    if is_die_count_mode:
                        # IDC Mode: create an 'images' subfolder under wafer folder and use it for all frame snapshots
                        try:
                            images_folder = os.path.join(wafer_folder, "images")
                            os.makedirs(images_folder, exist_ok=True)
                            logging.debug(f"âœ… IDC mode images folder created: {images_folder}")
                            try:
                                self.collect_folder = images_folder
                            except Exception:
                                pass
                        except Exception as e:
                            logging.error(f"âš ï¸ IDC mode folder setup failed: {e}")
                    else:
                        # IDI Mode: Create active_die and non_active_die folders
                        try:
                            active_die_folder = os.path.join(wafer_folder, "active_die")
                            non_active_die_folder = os.path.join(wafer_folder, "non_active_die")
                            os.makedirs(active_die_folder, exist_ok=True)
                            os.makedirs(non_active_die_folder, exist_ok=True)
                            logging.debug(f"âœ… Created active_die folder (IDI mode): {active_die_folder}")
                            logging.debug(f"âœ… Created non_active_die folder (IDI mode): {non_active_die_folder}")
                            # Set collect_folder to wafer_folder for IDI (will use subfolders based on INSP_TEST/SKIP)
                            try:
                                self.collect_folder = wafer_folder
                            except Exception:
                                pass
                        except Exception as e:
                            logging.error(f"âš ï¸ Failed to create IDI mode folders: {e}")

                    # Daily log file already handles wafer session events.
                    try:
                        from datetime import datetime
                        logs_dir = RESOLVED["logs_dir"]
                        os.makedirs(logs_dir, exist_ok=True)
                        log_date = datetime.now().strftime("%Y%m%d")
                        daily_log_path = os.path.join(logs_dir, f"{log_date}.log")
                        logging.debug(f"âœ… Shared daily log file ensured at: {daily_log_path}")
                    except Exception as e:
                        logging.error(f"âŒ Failed to ensure daily log file: {e}")
                        # don't return; just continue

                    # Update session_info and UI labels via queued calls
                    try:
                        self.session_info = {
                            "device_name": self._wafer_device_name,
                            "lot_name": self._wafer_lot_name,
                            "wafer_id": self._wafer_id,
                            "wafer_folder": wafer_folder,
                            "session_folder": wafer_folder
                        }
                    except Exception:
                        pass

                    try:
                        # Mode label display removed
                        pass
                    except Exception:
                        pass
                    try:
                        # Info labels removed
                        pass
                    except Exception:
                        pass

                except Exception as e:
                    logging.exception(f"âŒ Wafer init worker failed: {e}")

            # Start worker thread and return immediately to avoid blocking UI
            try:
                t = threading.Thread(target=_init_worker, daemon=True)
                t.start()
            except Exception as e:
                logging.error(f"Failed to start wafer init worker: {e}")

            return True
        
        except Exception as e:
            logging.exception(f"âŒ Failed to auto-initialize wafer session: {e}")
            return False

    def _on_snap_now(self):
        frame = self.camera.get_frame()
        if frame is None:
            QtWidgets.QMessageBox.warning(self, "Warning", "No camera frame available!")
            return

        if not self.ensure_session():
            return

        folder_name = self.folder_combo.currentText()

    
        snap = frame.copy()

        ref1_for_visual = self._saved_ref_box1 or getattr(self.detector, "ref_box", None)

        # Grid is only drawn in Die Count mode
        if getattr(self, '_current_inspection_mode', None) == "Die Count" and self.grid_check.isChecked():
            if ref1_for_visual is not None:
                if (self._saved_ref_box2 is not None and self._saved_ref_box3 is not None):
                    self._draw_idc_grid(snap, self._saved_ref_box1, self._saved_ref_box2, self._saved_ref_box3)
                else:
                    self._draw_centered_grid(snap, ref1_for_visual)
                # Draw ref box AFTER grid so it stays on top
                self._draw_ref1_box(snap, ref1_for_visual)

        saved_with_bbox = utils.save_manual_snapshot(
            snap,
            folder_name,
            day_folder=self.collect_folder,
            blur_threshold=0.0
        )

        if saved_with_bbox:
            self._add_thumb(snap, folder_name)
            QtWidgets.QMessageBox.information(
                self,
                "Snapshot Saved",
                f"Annotated image saved in folder:\n{os.path.join(self.collect_folder, folder_name)}"
            )

    def _save_start_wafer_snapshot(self, wafer_folder: str):
        if not wafer_folder:
            logging.warning("âš ï¸ START_WAFER snapshot: wafer folder not specified")
            return None

        if not getattr(self, 'camera', None):
            logging.warning("âš ï¸ START_WAFER snapshot: camera not available")
            return None

        frame = self.camera.get_frame()
        if frame is None:
            logging.warning("âš ï¸ START_WAFER snapshot: no camera frame available")
            return None

        try:
            snap = frame.copy()
            
            # Draw Ref1 if available
            ref1_for_visual = self._saved_ref_box1 or getattr(self.detector, "ref_box", None)
            if ref1_for_visual is not None:
                self._draw_ref1_box(snap, ref1_for_visual)
            
            # Save START_WAFER snapshot into the wafer reference drawing folder.
            ref_root = os.path.join(wafer_folder, "Reference Drawing")
            os.makedirs(ref_root, exist_ok=True)
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
            save_path = os.path.join(ref_root, f"START_WAFER_{self._wafer_id}_{timestamp}.jpg")
            if cv2.imwrite(save_path, snap):
                logging.info(f"âœ… START_WAFER snapshot saved to: {save_path}")
                return save_path
            logging.warning("âš ï¸ Failed to write START_WAFER snapshot image")
        except Exception as e:
            logging.exception(f"âŒ Failed to save START_WAFER snapshot: {e}")
        return None

    def _get_wafer_folder_path(self) -> str | None:
        if getattr(self, "session_info", None) and isinstance(self.session_info, dict):
            wafer_folder = self.session_info.get("wafer_folder") or self.session_info.get("session_folder")
            if wafer_folder:
                return wafer_folder

        if not self._wafer_control_map_name or not self._wafer_device_name or not self._wafer_lot_name or not self._wafer_id:
            return None

        control_map_for_folder = self._wafer_control_map_name
        if control_map_for_folder.startswith("FET_"):
            control_map_for_folder = control_map_for_folder[4:]

        base_folder = RESOLVED.get("tink_dir") if isinstance(RESOLVED, dict) else None
        if not base_folder:
            return None

        return os.path.join(
            base_folder,
            control_map_for_folder,
            self._wafer_device_name,
            self._wafer_lot_name,
            self._wafer_id
        )

    def _maybe_save_start_wafer_snapshot(self):
        if not getattr(self, "_pending_start_wafer_snapshot", False):
            return None

        wafer_folder = self._get_wafer_folder_path()
        if not wafer_folder:
            logging.warning("âš ï¸ START_WAFER snapshot pending but wafer folder path unavailable")
            self._pending_start_wafer_snapshot = False
            return None

        try:
            return self._save_start_wafer_snapshot(wafer_folder)
        finally:
            self._pending_start_wafer_snapshot = False

    def _on_open_folder(self):
        # Prefer the current lot folder, then session folder, then global CURRENT_SESSION
        folder = None
        if getattr(self, "session_info", None) and isinstance(self.session_info, dict):
            folder = self.session_info.get("lot_folder") or self.session_info.get("session_folder")

        if not folder:
            folder = utils.CURRENT_SESSION or os.path.abspath(".")

        if sys.platform.startswith("win"):
            try:
                os.startfile(folder)
            except Exception as e:
                QtWidgets.QMessageBox.warning(self, "Open Folder", f"Failed to open folder:\n{folder}\n{e}")
        elif sys.platform.startswith("darwin"):
            os.system(f"open '{folder}'")
        else:
            os.system(f"xdg-open '{folder}'")

    def _on_grid_toggled(self, checked: bool):
     
        if getattr(self, "detector", None) is not None:
            self.detector.set_show_grid(False)

        if not checked:
            self._exit_ref_edit_mode()

        if self._last_display_frame is not None:
            lf = self._last_display_frame.copy()

            ref1_for_visual = self._saved_ref_box1 or getattr(self.detector, "ref_box", None)
            # Grid is only drawn in Die Count mode
            is_die_count_mode = getattr(self, '_current_inspection_mode', None) == "Die Count"
            allow_grid_now = is_die_count_mode and checked and not self._hide_prev_grid

            if allow_grid_now:
                if ref1_for_visual is not None:
                    if (getattr(self, '_current_inspection_mode', None) == "Die Count" and
                        self._saved_ref_box1 is not None and self._saved_ref_box2 is not None and self._saved_ref_box3 is not None):
                        self._draw_idc_grid(lf, self._saved_ref_box1, self._saved_ref_box2, self._saved_ref_box3)
                    else:
                        self._draw_centered_grid(lf, ref1_for_visual)
                    # Draw ref box AFTER grid so it stays on top
                    self._draw_ref1_box(lf, ref1_for_visual)
                self._draw_handles_if_needed(lf)

            self._show_frame(lf)

    @QtCore.pyqtSlot()
    def _load_model(self):
        def get_model_path():
            if getattr(sys, "frozen", False):
                base_path = sys._MEIPASS
            else:
                base_path = os.path.dirname(__file__)
            return os.path.join(base_path, "models", "my_model.pt")

        # If in Die Count mode, unload any existing model and skip actual loading
        if self._current_inspection_mode == "Die Count":
            logging.info("ðŸ“‹ Die Count mode: unloading existing model and skipping load")
            try:
                self._destroy_worker()
            except Exception:
                pass
            self.detector = None
            # UI updates must be done from main thread only when called from background
            return

        model_path = get_model_path()

        try:
            # Device detection happens in Detector.__init__ via _check_gpu_compatibility()
            # This ensures RTX 5060 compatibility check happens early
            self.detector = Detector(
                model_path=model_path,
                conf_threshold=float(self.conf_spin.value()),
                area_threshold=float(self.area_spin.value()),
                blur_threshold=float(self.blur_spin.value())
            )

            actual_device = self.detector.device
            self.detector.set_show_grid(False)
            
            # Set grid color based on inspection mode
            if self._current_inspection_mode == "Die Count":
                # Blue for Die Count mode
                self.detector.set_grid_color((255, 0, 0))  # BGR: (255, 0, 0) = blue
            else:
                # Gray for IDI mode (default)
                self.detector.set_grid_color((120, 120, 120))  # BGR: gray

            # Reset detection tracking
            self.detection_count = 0
            self.frame_since_load = 0
            self.can_detect = False
            
            # Update model status label
            self.model_status_lbl.setText("Model: Loaded âœ…")
            
            # Skip detailed GPU monitoring updates when loading from background thread
            # to avoid Qt threading issues. These can be updated on next frame.
            logging.info(f"âœ… Model loaded successfully on {actual_device.upper()}")
            
            self._create_worker()

            if self._saved_ref_box1:
                self.detector.set_reference_box(self._saved_ref_box1)

      
            write_detection_state(utils.CURRENT_SESSION, "ON")

        except Exception:
            logger.exception("Detector init failed")
            self.detector = None
            logging.error("Model load failed")

    def _unload_model(self):
        if self._current_inspection_mode == "Die Count":
            logging.info("ðŸ“‹ Die Count mode: unloading model and disabling detection")
            try:
                self._destroy_worker()
            except Exception:
                pass
            self.detector = None
            if hasattr(self, 'model_status_lbl'):
                try:
                    self.model_status_lbl.setText("Model: Not Used (Die Count Mode)")
                except Exception:
                    pass
            if hasattr(self, 'device_status_lbl'):
                try:
                    self.device_status_lbl.setText("Status: Not Loaded")
                except Exception:
                    pass
            if hasattr(self, 'device_type_lbl'):
                try:
                    self.device_type_lbl.setText("Device: -")
                except Exception:
                    pass
            if hasattr(self, 'gpu_model_lbl'):
                try:
                    self.gpu_model_lbl.setText("GPU Model: -")
                except Exception:
                    pass
            if hasattr(self, 'compatible_lbl'):
                try:
                    self.compatible_lbl.setText("Compatible: -")
                except Exception:
                    pass
            self.detection_count = 0
            self.frame_since_load = 0
            return
        
        self._destroy_worker()
        self.detector = None
        self.model_status_lbl.setText("Model: Unloaded âŒ")
        self.device_status_lbl.setText("Status: Not Loaded")
        self.device_type_lbl.setText("Device: -")
        self.gpu_model_lbl.setText("GPU Model: -")
        self.compatible_lbl.setText("Compatible: -")
        
        # Reset detection tracking
        self.detection_count = 0
        self.frame_since_load = 0
        self.can_detect = False

 
        write_detection_state(utils.CURRENT_SESSION, "OFF")


    def _label_local_to_image_xy(self, label_local: QtCore.QPoint):
        if self._view_roi is None or self.video_lbl.pixmap() is None:
            return None

        lw, lh = self.video_lbl.width(), self.video_lbl.height()
        lx = min(max(label_local.x(), 0), lw - 1)
        ly = min(max(label_local.y(), 0), lh - 1)

        vx1, vy1, vw, vh = self._view_roi

        if not self._render_map:
            rx = lx / max(1, lw)
            ry = ly / max(1, lh)
            img_x = int(vx1 + rx * vw)
            img_y = int(vy1 + ry * vh)
            return img_x, img_y

        mode = self._render_map.get("mode")

        if mode == "fit":
            pw = max(1, int(self._render_map.get("pw", lw)))
            ph = max(1, int(self._render_map.get("ph", lh)))
            ox = int(self._render_map.get("ox", 0))
            oy = int(self._render_map.get("oy", 0))

            lx_clamped = min(max(lx, ox), ox + pw - 1)
            ly_clamped = min(max(ly, oy), oy + ph - 1)

            rx = (lx_clamped - ox) / float(pw)
            ry = (ly_clamped - oy) / float(ph)

            img_x = int(vx1 + rx * vw)
            img_y = int(vy1 + ry * vh)
            return img_x, img_y

        if mode == "fill":
            s = float(self._render_map.get("s", 1.0))
            scaled_w = max(1, int(self._render_map.get("scaled_w", lw)))
            scaled_h = max(1, int(self._render_map.get("scaled_h", lh)))
            crop_x = int(self._render_map.get("crop_x", 0))
            crop_y = int(self._render_map.get("crop_y", 0))

            sx = lx + crop_x
            sy = ly + crop_y

            sx = min(max(sx, 0), scaled_w - 1)
            sy = min(max(sy, 0), scaled_h - 1)
            rx = sx / float(scaled_w)
            ry = sy / float(scaled_h)
            img_x = int(vx1 + rx * vw)
            img_y = int(vy1 + ry * vh)
            return img_x, img_y

        rx = lx / max(1, lw)
        ry = ly / max(1, lh)
        img_x = int(vx1 + rx * vw)
        img_y = int(vy1 + ry * vh)
        return img_x, img_y

    def _exit_ref_edit_mode(self):
        self.ref_edit_mode = False
        self._edit_active = False
        self._edit_handle = None
        self._edit_last_img_pt = None
        self._edit_start_box = None
        self._edit_start_proj_box = None
        self._edit_cell_box = None
        self._edit_is_projected = False

    def closeEvent(self, event):
        """Clean up resources when window closes."""
        if getattr(self, '_end_lot_counting_active', False) or (getattr(self, '_wafer_generation_status', {}) or {}):
            event.ignore()
            QtWidgets.QMessageBox.information(
                self,
                'Counting in progress',
                'Wafer counting is still in progress. Please keep the application open until the count is complete.'
            )
            return

        # Remove detection_state handler
        if hasattr(self, '_detection_handler'):
            try:
                logging.getLogger().removeHandler(self._detection_handler)
                self._detection_handler.close()
            except Exception as e:
                logging.warning(f"Failed to close detection_state handler: {e}")
        
        # Stop camera if running
        if hasattr(self, 'camera') and self.camera:
            try:
                self.camera.stop()
            except Exception:
                pass  # Silently handle camera stop errors
        
        event.accept()

if __name__ == "__main__":

    # Log startup info (only when running as main, not on import)
    logger.info(f"ðŸš€ ============================================ APPLICATION LAUNCHED ============================================")
    logger.info(f"ðŸ†” Application started for {TINK_ID}")
    logger.info(f"ðŸ“‹ Using config: {CONFIG_FILE}")
    try:
        logger.info(f"ðŸ“ Data dir (tink_dir): {globals().get('DATA_TINK_ID', DATA_TINK_DIR)}")
    except Exception:
        logger.info("ðŸ“ Data dir (tink_dir): <unknown>")
    current_mode = str(config.get('current_inspection_mode', 'IDI') or 'IDI').strip()
    logger.info(f"ðŸ”€ Startup inspection mode: {current_mode}")
    logger.info(f"ðŸ“ Log root directory: {LOG_DIR}")
    logger.debug(f"ðŸ“‚ LOG_DIR set to: {LOG_DIR}")
    logger.info(f"ðŸ“· Camera diagnostics enabled - check logs for frame capture status")
    logger.info(f"â° Startup timestamp: {datetime.now().strftime('%Y-%m-%d %H:%M:%S.%f')[:-3]}")

    # Start the runtime keyboard/mapper listeners when running as the app
    if keyboard is not None:
        threading.Thread(target=start_instant_mapper_p, daemon=True).start()
        threading.Thread(target=start_enter_listener, daemon=True).start()

    # Monkey-patch QWidget.setStyleSheet to strip any font-size / font-family declarations
    # so the global font remains consistent while color styles are preserved.
    try:
        import re
        _orig_setStyleSheet = QtWidgets.QWidget.setStyleSheet

        def _sanitize_setStyleSheet(self, style):
            try:
                if not style:
                    return _orig_setStyleSheet(self, style)
                # remove font-size and font-family declarations
                s = re.sub(r"font-size\s*:[^;{}]+;?", "", style, flags=re.IGNORECASE)
                s = re.sub(r"font-family\s*:[^;{}]+;?", "", s, flags=re.IGNORECASE)
                return _orig_setStyleSheet(self, s)
            except Exception:
                return _orig_setStyleSheet(self, style)

        QtWidgets.QWidget.setStyleSheet = _sanitize_setStyleSheet
    except Exception:
        pass

    app = QtWidgets.QApplication(sys.argv)
    try:
        # Prefer Designer.ico for taskbar display when running uncompiled
        designer_ico = os.path.join(os.path.dirname(__file__), 'image', 'Designer.ico')
        idc_ico = os.path.join(os.path.dirname(__file__), 'image', 'IDC.ico')
        # Set AppUserModelID so Windows uses our app identity (helps taskbar icon selection)
        try:
            app_id = 'com.syad.idc.detection'
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
            logger.info(f"Set AppUserModelID: {app_id}")
        except Exception:
            pass

        if os.path.exists(designer_ico):
            app.setWindowIcon(QtGui.QIcon(designer_ico))
            logger.info(f"Using app icon (designer ico): {designer_ico}")
            print(f"APP ICON USED: {designer_ico}")
            icon_path = designer_ico
        elif os.path.exists(idc_ico):
            app.setWindowIcon(QtGui.QIcon(idc_ico))
            logger.info(f"Using app icon (idc ico): {idc_ico}")
            print(f"APP ICON USED: {idc_ico}")
            icon_path = idc_ico
        else:
            # fallback to Designer.png if nothing else
            png_fallback = os.path.join(os.path.dirname(__file__), 'image', 'Designer.png')
            if os.path.exists(png_fallback):
                app.setWindowIcon(QtGui.QIcon(png_fallback))
                logger.info(f"Using app icon (png fallback): {png_fallback}")
                print(f"APP ICON USED: {png_fallback}")
                icon_path = png_fallback
            else:
                logger.info("No project icon found; using default app icon")
                print("APP ICON USED: <default>")
                icon_path = None
    except Exception as e:
        logger.warning(f"Failed to set app icon: {e}")
        print(f"APP ICON SET FAILED: {e}")
    try:
        from PyQt5 import QtGui
        font = QtGui.QFont("Segoe UI", 10)
        app.setFont(font)
    except Exception:
        pass
    # Show loading dialog while the main window and resources initialize.
    try:
        splash = LoadingDialog(None)
        splash.show()
        # ensure the splash renders immediately
        app.processEvents()
    except Exception:
        splash = None

    w = MainWindow(splash=splash)
    # Ensure main window also uses the project icon (helps some Windows cases)
    try:
        if 'icon_path' in globals() and os.path.exists(icon_path):
            w.setWindowIcon(QtGui.QIcon(icon_path))
            logger.info(f"Set main window icon to: {icon_path}")
            print(f"MAIN WINDOW ICON SET: {icon_path}")
        else:
            logger.info("No project icon found for main window; using defaults")
            print("MAIN WINDOW ICON SET: <default>")
    except Exception as e:
        logger.warning(f"Failed to set main window icon: {e}")
        print(f"MAIN WINDOW ICON FAILED: {e}")
    w.show()
    try:
        exit_code = app.exec_()
    except KeyboardInterrupt:
        logger.info("Keyboard interrupt received; shutting down application.")
        try:
            w.close()
        except Exception:
            pass
        exit_code = 0
    sys.exit(exit_code)



