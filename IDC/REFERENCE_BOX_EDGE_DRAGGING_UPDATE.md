# Reference Box Edge Dragging Update

## Overview
Removed the visual small boxes (handles) around reference boxes and kept the edge-dragging functionality working with cursor feedback only. Users can now drag edges to adjust reference boxes without visual clutter.

---

## Changes Made

### 1. **Removed Small Handle Boxes**
**File**: `Inking_Detection_1.py`

**Old Behavior**:
- When hovering over or editing a reference box, small square boxes appeared at corners and midpoints
- These boxes were drawn by `_draw_edit_handles()` function
- Cluttered the video display

**New Behavior**:
```python
def _draw_handles_if_needed(self, img):
    """Do not draw small boxes around references.
    
    User can drag edges directly without visible handles - the cursor changes to
    resize cursors when hovering near edges, providing sufficient visual feedback.
    """
    # No small boxes are drawn - edge dragging works via cursor feedback only
    return
```

**Result**: No visual boxes; cursor feedback (resize cursors) provides sufficient indication

---

## Reference Box Adjustment Workflow

### Drawing a Reference
1. **INKDOT_DISTANCE command received** → Reference drawing dialog appears
2. **Click OK** → Ready to draw
3. **Click and drag on video** → Draw reference box (red outline)
4. **Release** → Reference locked (box stays visible as outline)

### Adjusting a Reference
1. **Hover near any edge** → Cursor changes to resize cursor (↕️, ↔️, ↗️, etc.)
   - **Top/Bottom edges**: Vertical resize cursor (↕️)
   - **Left/Right edges**: Horizontal resize cursor (↔️)
   - **Corners**: Diagonal resize cursors (↗️, ↙️, etc.)
   - **Inside box**: Move cursor (⬍)

2. **Click and drag edge** → Resize in that direction
   - North (↑), South (↓), East (→), West (←) resizing supported
   - Corner dragging resizes in two directions simultaneously
   - Interior dragging moves entire box

3. **Release** → New box position applied

---

## Edge Dragging Implementation

### Handle Detection (`_hit_test_handle()`)
Detects mouse proximity to edges and corners:
```python
handles = {
    'nw': (x1, y1),       # Top-left corner
    'ne': (x2, y1),       # Top-right corner
    'sw': (x1, y2),       # Bottom-left corner
    'se': (x2, y2),       # Bottom-right corner
    'n': ((x1 + x2) // 2, y1),      # Top center
    's': ((x1 + x2) // 2, y2),      # Bottom center
    'w': (x1, (y1 + y2) // 2),      # Left center
    'e': (x2, (y1 + y2) // 2),      # Right center
    'move': entire box               # Interior = move
}
```

**Detection Tolerance**: `HANDLE_SZ = 8` pixels
- If mouse is within ±8 pixels of a handle, it's considered "on" that handle

### Cursor Feedback (`_cursor_for_handle()`)
Maps each handle to appropriate cursor:
```python
'n' / 's'  → SizeVerCursor (↕️)
'e' / 'w'  → SizeHorCursor (↔️)
'ne' / 'sw' → SizeBDiagCursor (↗️)
'nw' / 'se' → SizeFDiagCursor (↙️)
'move'     → SizeAllCursor (⬍)
```

### Edge Dragging Implementation (`_apply_edit_at()`)
Handles real-time box adjustment:
```python
if 'n' in handle:  # North edge
    ny1 = max(0, min(py, ny2 - min_size))
if 's' in handle:  # South edge
    ny2 = min(H, max(py, ny1 + min_size))
if 'w' in handle:  # West edge
    nx1 = max(0, min(px, nx2 - min_size))
if 'e' in handle:  # East edge
    nx2 = min(W, max(px, nx1 + min_size))
```

**Constraints**:
- Box cannot shrink below minimum size (4 pixels)
- Box stays within image bounds
- Real-time visual feedback as user drags

---

## Reference Box Requirements

### For Detection to Proceed
✅ **Ref1 (Required)**
- Must be drawn before INSP_TEST/INSP_SKIP commands can execute
- Checked via `refs_not_drawn` ETX code (ETX=3)
- Used for:
  - Grayscale coverage calculation (missing ink detection)
  - Grid overlay (optional)
  - Violation detection area

### Detection Validation
```python
# If refs_not_drawn ETX code is ENABLED in config:
if is_etx_code_enabled(config, 'INSP_TEST', 'refs_not_drawn'):
    if main_window._saved_ref_box1 is None:
        return ETX_CODE=3  # refs_not_drawn
```

---

## Visual Feedback Summary

| Action | Before | Now |
|--------|--------|-----|
| Default state | Reference outline (yellow) | Reference outline (yellow) |
| Hover near edge | Edge handles appear + cursor changes | Cursor changes only |
| Hovering inside | Move handles appear + cursor | Cursor changes to move |
| Dragging edge | Handles visible during drag | Cursor feedback only |
| After release | Handles remain if hovering | Nothing special (outline persists) |

---

## User Experience

### Benefits
✅ **Cleaner Display**: No visual clutter from small boxes  
✅ **Intuitive**: Cursor changes indicate what will happen on click  
✅ **Familiar**: Standard resize/move cursor behavior like most drawing apps  
✅ **Fast**: Easier edge targeting with 8-pixel tolerance  
✅ **Responsive**: Real-time feedback as user drags  

### Mouse Behavior
- **Hover 8px from edge** → Appropriate resize cursor appears
- **Click and drag** → Real-time box adjustment with constraints
- **Release** → Box locked at new position
- **Right-click** (in edit mode) → Exit edit mode, cancel changes

---

## Configuration Requirements

Reference box adjustment works in both modes:

### IDI Mode
- Ref1 required before model loads (via refs_not_drawn ETX=3)
- Can adjust ref1 after drawing
- Grid overlay available if enabled

### Die Count Mode
- Ref1 required for grayscale coverage check
- Can immediately adjust ref1 after drawing
- No model loading, just grayscale analysis

---

## Files Modified
- `Inking_Detection_1.py`
  - Modified `_draw_handles_if_needed()` to skip drawing handles
  - All edge-dragging logic unchanged and fully functional
  - Cursor feedback (`_cursor_for_handle()`) unchanged
  - Edge detection (`_hit_test_handle()`) unchanged

---

## Testing Checklist
- [ ] Draw reference box via INKDOT_DISTANCE dialog
- [ ] Hover near each edge → cursor changes appropriately
- [ ] Drag top/bottom edge → vertical resize works
- [ ] Drag left/right edge → horizontal resize works
- [ ] Drag corner → diagonal resize works
- [ ] Drag inside → move entire box works
- [ ] Box stays within image bounds
- [ ] Minimum size (4px) enforced
- [ ] No small boxes visible at any time
- [ ] INSP_TEST/INSP_SKIP requires ref1 (ETX=3 if missing)

---

## Migration Notes
- No configuration changes needed
- Existing reference boxes work as before
- Edge dragging behavior unchanged—only visual appearance removed
- ETX code validation for `refs_not_drawn` unchanged
