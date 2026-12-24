# INSP Location T Marking Update

## Overview
When an INSP command is received at a location (e.g., X5Y3), the system now automatically changes B (Blue/Cyan) and P (Purple) color-marked cells to T markers at that location within the CMAP visualization.

## Changes Made

### 1. New Method: `_change_bp_markers_to_t_at_insp_location()`
**Location**: `Inking_Detection_1.py` ~line 10111

**Purpose**: 
- Parses INSP location from command (e.g., "X5Y3")
- Finds B and P marked cells at that location
- Adds them to `insp_t_markers` set for visual display

**Behavior**:
- Only applies to cells that are B (Cyan) or P (Purple)
- Operates on location-related cells (within wxh grid size)
- Called when INSP command result is received

### 2. CMAPCanvas Initialization
**Location**: `Inking_Detection_1.py` line 345

**New Field**:
```python
self.insp_t_markers = set()  # Set of (col, row) tuples marked as T from INSP location
```

### 3. _draw_grid() Enhancement
**Location**: `Inking_Detection_1.py` lines 659-677

**New Drawing Section**:
```python
# ===== DRAW 'T' MARKERS FROM INSP LOCATION CHANGES (B/P → T) =====
# Mark cells that were B (Cyan) or P (Purple) at INSP location and changed to T
if hasattr(self, 'insp_t_markers') and self.insp_t_markers:
    # Draw 'T' in YELLOW to distinguish from other T markers
```

**Visual Distinction**:
- INSP location T markers drawn in **yellow** color
- Different from white T markers (visible boxes after INSP)

### 4. Integration Point
**Location**: `Inking_Detection_1.py` line 4868 in `_handle_inspection_result()`

**Call**:
```python
if pos:
    self._change_bp_markers_to_t_at_insp_location(pos)
```

## Workflow

1. **INSP Command Arrives**
   - Example: `INSP_TEST POS=X5Y3`

2. **Inspection Result Processing**
   - `_handle_inspection_result()` is invoked
   - Calls `_change_bp_markers_to_t_at_insp_location(pos)`

3. **B/P to T Conversion**
   - Parses location X5Y3 → col=5, row=3
   - Checks grid character at (5, 3)
   - If original was 'T' (Cyan) or original CMAP was 'X'/'T' (Purple)
   - Adds to `insp_t_markers` set

4. **CMAP Visualization Update**
   - When CMAP window is open or refreshed
   - `_draw_grid()` draws 'T' markers in yellow at these locations
   - Visually marks which B/P cells were inspected

## Color Reference

After GENERATE CMAP button:
- **G** = Grey (empty cells)
- **B** = Blue/Cyan (T positions)
- **R** = Red (dot positions)
- **P** = Purple (X/T original positions)
- **GR** = Green (tested positions)

After INSP Command:
- **T** (white) = Visible boxes (not hidden from IDC view)
- **T** (yellow) = B/P cells that changed to T at INSP location

## Location-Related Scope

"Location-related" means cells are:
- Within the grid dimensions (wxh size)
- At the exact INSP location parsed from command
- Limited to B and P color markers only

## Logging

New log messages:
```
✅ Marked X5Y3 as T (was B, orig=T)
📍 Changed 1 B/P marker(s) to T at INSP location X5Y3
```

## Testing

To verify functionality:
1. Generate CMAP with mixed B/P/G cells
2. Send INSP_TEST command with position (e.g., X5Y3)
3. Open CMAP visualization
4. Check if B/P cells at location show yellow 'T' marker
