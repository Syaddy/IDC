# IDC Box Visibility Tracking - Quick Reference

## What Was Updated

### Problem
- After INSP command processes, user couldn't see which boxes are hidden vs. visible
- CMAP visualization didn't reflect box visibility state from video display

### Solution
- **Track visibility state** after INSP command processes (`_current_insp_hidden_cells`)
- **Mark visible boxes** with 'T' in CMAP visualization for easy tracing
- **Reflect status** between video display and CMAP visualization

---

## Key Components Updated

### 1. State Tracking
```python
# In MainWindow.__init__
self._current_insp_hidden_cells = set()  # Boxes hidden after INSP cmd
self._current_insp_location = None  # Current inspection location (e.g., "X9Y6")
```

### 2. Visibility Calculation
```python
# In _get_blue_boxes_visibility()
self._current_insp_hidden_cells = set(result['hidden'])
```

### 3. CMAP Canvas Display
```python
# In CMAPCanvas._draw_grid()
# Draws 'T' markers for visible (NOT hidden) cells
if self.hidden_cells_from_insp:
    for row_idx, row_text in enumerate(self.grid_data):
        for col_idx, char in enumerate(row_text):
            if (col_idx, row_idx) not in self.hidden_cells_from_insp:
                # Draw 'T' marker in center of cell
```

### 4. Command Response Handler
```python
# In inkdot_distance_handler.process_command()
# After INSP command, update CMAP canvas
QtCore.QMetaObject.invokeMethod(
    self.main_window._cmap_viz_window.canvas,
    "set_inspection_hidden_cells",
    QtCore.Qt.QueuedConnection,
    QtCore.Q_ARG(set, hidden_cells),
    QtCore.Q_ARG(str, current_insp)
)
```

---

## Workflow Example

### Step 1: Reflect References to Video
```
User draws Ref1, Ref2, Ref3 on video
↓
IDC grid boxes appear on video display
↓
_current_insp_location initialized
_current_insp_hidden_cells initialized as empty set
```

### Step 2: External INSP Command Arrives
```
INSP_TEST POS=X5Y3
↓
inkdot_distance_handler processes command
↓
_get_blue_boxes_visibility("X5Y3") called
↓
_current_insp_hidden_cells = {(2,1), (3,1), ...}  # 13 boxes hidden
```

### Step 3: CMAP Visualization Shows Visibility
```
User opens CMAP visualization (toolbar button)
↓
CMAPCanvas receives hidden_cells_from_insp
↓
_draw_grid() marks visible boxes with 'T'
↓
User sees: All boxes NOT in hidden set have 'T' marker
```

---

## Visual Result in CMAP

### Before Update
```
CMAP showed: X X X X X
             X T X X X
             X X X X X
(Only showed pass/fail/blinking states)
```

### After Update with POS=X5Y3
```
CMAP shows:  X T X X X     ← 'T' marks visible boxes
             T X T T T     ← 'T' marks visible boxes
             X X T X X     ← 'T' marks visible boxes
             
All 32 visible boxes marked with 'T'
All 13 hidden boxes have NO 'T' marker
```

---

## How to Trace Box Visibility

1. **During Inspection**:
   - External system sends INSP command with location
   - Video display shows which boxes are hidden (not drawn)
   - `_current_insp_hidden_cells` tracks hidden state internally

2. **After Inspection** (Debugging):
   - Click "Show CMAP" button in toolbar
   - CMAP visualization displays with 'T' markers
   - **'T' = Visible/Active box** for current inspection location
   - **No 'T' = Hidden box** per CMAP rules
   
3. **Log Output for Tracing**:
   ```
   📍 IDC box visibility: 32 visible, 13 hidden
   🎯 CMAP canvas: Marked 13 hidden cells for X5Y3
   ✅ Marked 32 visible cells with 'T' at X5Y3
   ```

---

## Files Modified

| File | Changes | Lines |
|------|---------|-------|
| `Inking_Detection_1.py` | Added `_current_insp_hidden_cells` field | ~4871 |
| `Inking_Detection_1.py` | Enhanced `_get_blue_boxes_visibility()` to track hidden cells | ~9571 |
| `Inking_Detection_1.py` | Added `set_inspection_hidden_cells()` to CMAPCanvas | ~350 |
| `Inking_Detection_1.py` | Added 'T' marker drawing in `_draw_grid()` | ~560-590 |
| `Inking_Detection_1.py` | Updated `_on_show_cmap_visualization()` to pass hidden cells | ~8206 |
| `inkdot_distance_handler.py` | Added CMAP canvas update after INSP response | ~1068 |

---

## Testing the Feature

### Quick Test
1. Draw IDC references (Ref1, Ref2, Ref3)
2. Send INSP_TEST POS=X5Y3 command
3. Check logs for: `📍 IDC box visibility: # visible, # hidden`
4. Open CMAP visualization
5. Verify 'T' markers appear inside non-hidden boxes

### Full Test
1. Send multiple INSP commands with different POS locations
2. Each should update `_current_insp_hidden_cells` differently
3. CMAP visualization should reflect current location's visibility
4. Trace logs should show different box counts for different locations

---

## Benefits

✅ **Clear visibility tracing** - See exactly which boxes are active vs. hidden
✅ **Easy debugging** - Use CMAP markers to verify hiding logic
✅ **Bidirectional sync** - Video display and CMAP stay in sync
✅ **Non-invasive** - Doesn't affect core detection logic
✅ **Automatic** - Works automatically when INSP commands are processed
