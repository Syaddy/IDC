# IDC Box Visibility Tracking & CMAP Visualization Update

## Overview
After INSP command is processed, the system now tracks which IDC boxes are hidden vs. visible, and marks visible boxes in the CMAP visualization with a "T" indicator for easy tracing.

## Changes Made

### 1. **Main Window State Tracking** (`Inking_Detection_1.py`)
**Location**: Line ~4871

Added field to track hidden cells after INSP command:
```python
self._current_insp_hidden_cells = set()  # Track which IDC boxes are hidden after INSP cmd
```

### 2. **Enhanced Box Visibility Calculation** (`Inking_Detection_1.py`)
**Method**: `_get_blue_boxes_visibility()` (Line ~9571)

Updated to store hidden cells for CMAP visualization:
```python
# Store hidden cells for CMAP visualization (mark visible boxes with 'T')
self._current_insp_hidden_cells = set(result['hidden'])
logging.info(f"📍 IDC box visibility: {len(result['visible'])} visible, {len(result['hidden'])} hidden")
```

### 3. **CMAP Canvas Enhancement** (`Inking_Detection_1.py`)
**Class**: `CMAPCanvas`

#### Added Fields:
- `hidden_cells_from_insp`: Tracks which cells are hidden for current INSP command
- `current_insp_location`: Current inspection location (e.g., "X9Y6")

#### Added Method: `set_inspection_hidden_cells()`
```python
def set_inspection_hidden_cells(self, hidden_cells: set, insp_location: str):
    """Set which cells are hidden for current inspection (for 'T' marking)."""
```

#### Enhanced `_draw_grid()` Method:
Now includes logic to draw 'T' markers inside visible (non-hidden) cells:
```python
# ===== DRAW 'T' MARKERS FOR VISIBLE (NOT HIDDEN) CELLS AFTER INSP COMMAND =====
# This shows which boxes are visible/active for the current inspection location
if self.hidden_cells_from_insp:
    # Draw 'T' text overlay for visible cells (NOT in hidden_cells_from_insp)
    ...
```

### 4. **CMAP Visualization Display** (`Inking_Detection_1.py`)
**Method**: `_on_show_cmap_visualization()` (Line ~8206)

Updated to pass hidden cells to canvas when showing CMAP:
```python
# Update CMAP canvas with current inspection visibility state
if hasattr(viz_window, 'canvas'):
    current_insp = getattr(self, '_current_insp_location', None)
    hidden_cells = getattr(self, '_current_insp_hidden_cells', set())
    if current_insp and hidden_cells:
        viz_window.canvas.set_inspection_hidden_cells(hidden_cells, current_insp)
```

### 5. **INSP Command Response Handler** (`inkdot_distance_handler.py`)
**Location**: Line ~1068

After processing INSP command, now triggers CMAP canvas update:
```python
# After INSP command response, trigger CMAP visualization update to show box visibility
try:
    if hasattr(self.main_window, '_cmap_viz_window') and self.main_window._cmap_viz_window:
        hidden_cells = getattr(self.main_window, '_current_insp_hidden_cells', set())
        current_insp = getattr(self.main_window, '_current_insp_location', None)
        if current_insp and hidden_cells:
            QtCore.QMetaObject.invokeMethod(
                self.main_window._cmap_viz_window.canvas,
                "set_inspection_hidden_cells",
                QtCore.Qt.QueuedConnection,
                QtCore.Q_ARG(set, hidden_cells),
                QtCore.Q_ARG(str, current_insp)
            )
```

## Workflow

### 1. **After Reflect to Video Display**
- IDC references (Ref1, Ref2, Ref3) are set
- Video display shows grid with boxes
- System is ready for INSP commands

### 2. **INSP Command Processing**
- External system sends INSP_TEST or INSP_SKIP command with POS (location)
- `_current_insp_location` is set (e.g., "X9Y6")
- `_get_blue_boxes_visibility()` is called to determine which boxes are hidden
- `_current_insp_hidden_cells` is populated with hidden cell coordinates

### 3. **CMAP Visualization Display**
- User opens CMAP visualization (toolbar button or after cmap generation)
- Canvas receives the hidden cells set via `set_inspection_hidden_cells()`
- During paint event, 'T' markers are drawn inside visible (non-hidden) cells
- This provides visual trace of which boxes are active for inspection

### 4. **Visual Markers in CMAP**
- **'T' Text Inside Cells**: Marks boxes that are NOT hidden (visible/active)
- **No 'T' Marker**: Boxes are hidden per CMAP rules
- **Color Codes** (unchanged):
  - RED: X positions from original dot (blinking)
  - PURPLE: X positions from original X/T (blinking)
  - GREEN: Tested/passed positions
  - CYAN: T positions
  - GREY: Dot positions

## Example Usage

```python
# After INSP command receives POS=X5Y3
# System determines which 9x5 grid of boxes should be hidden based on CMAP colors

# Show CMAP visualization
window._on_show_cmap_visualization()

# Result in CMAP canvas:
# - All cells that are NOT in _current_insp_hidden_cells get 'T' marker
# - User can visually trace which boxes are active/visible for X5Y3 location
# - Helps troubleshoot visibility rules and box hiding logic
```

## Logging Output Examples

```
📍 IDC box visibility: 32 visible, 13 hidden
🎯 CMAP canvas: Marked 13 hidden cells for X5Y3
✅ Marked 32 visible cells with 'T' at X5Y3
📍 Scheduled CMAP canvas update: 13 hidden cells at X5Y3
```

## Summary

This enhancement enables complete visibility tracing for IDC box hiding/showing:
1. ✅ Tracks which boxes are hidden after INSP command
2. ✅ Reflects status to video display (through _current_insp_hidden_cells)
3. ✅ Updates CMAP visualization with 'T' markers for visible boxes
4. ✅ Provides clear visual trace for debugging box visibility logic
