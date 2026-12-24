# IDC (Die Count) Mode - Three-Box Reference Grid System

## Overview
Implemented a new reference-drawing workflow for **IDC (In-Die Count) mode only** that allows operators to draw 3 reference boxes instead of the traditional single reference box. The three boxes define the spatial layout and distances used to generate measurement grid cells.

## Key Features

### IDC-Specific Implementation
- **Limited to IDC Mode Only**: All three-box logic is gated behind `if current_mode == "Die Count"`
- **Sequential Drawing**: User draws references in order: Ref1 (top-left) → Ref2 (right of Ref1) → Ref3 (below Ref1)
- **Distance-Based Grid**: Generated grid cells use distances between boxes, not the reference size itself
- **Flexible Box Sizing**: Generated boxes do NOT follow Ref1 dimensions

### State Management
- Added three new state variables:
  ```python
  self._saved_ref_box1 = None  # Alignment/top-left reference
  self._saved_ref_box2 = None  # Right reference (defines horizontal spacing)
  self._saved_ref_box3 = None  # Bottom reference (defines vertical spacing)
  self.ref_draw_target = 1     # Track which reference (1, 2, or 3) to draw next
  ```

- Reference clear state resets all three boxes together
- `_get_ref_box()` and `_set_ref_box()` methods updated to handle all three targets

## UI Changes

### Reference Drawing Dialog
- **IDI Mode**: Shows single "Draw Ref on the video." instruction (unchanged)
- **IDC Mode**: Shows multi-line instructions:
  ```
  Draw 3 reference boxes for IDC mode:
  1) Top-left
  2) To the right of the first
  3) Below the first
  ```

### Status Label Updates
- After Ref1: `Refs: 1/3 set`
- After Ref2: `Refs: 2/3 set`
- After Ref3: `Refs: ✅ Set`
- User feedback via tooltips guides drawing sequence

### Reference Box Display
- **Ref1**: Yellow (default, `COLOR_REF1`)
- **Ref2**: Magenta (`255, 0, 255` in BGR)
- **Ref3**: Cyan (`0, 255, 255` in BGR)
- Each labeled with text overlay (Ref1, Ref2, Ref3)

## New Methods

### `_draw_idc_grid(img, ref1_box, ref2_box, ref3_box)`
Generates and draws grid cells based on 3 reference boxes:
- Calculates **horizontal distance**: from Ref1 right edge to Ref2 left edge
- Calculates **vertical distance**: from Ref1 bottom edge to Ref3 top edge
- Uses Ref1 dimensions as **cell template** (width and height)
- Tiles cells across the image using calculated distances
- **Important**: Cells DO NOT scale; they follow calculated distances, not Ref1 size

### `_draw_ref_box(img, box, label="", color=(0, 255, 255))`
Helper to draw secondary reference boxes (Ref2, Ref3) with:
- Configurable color and thickness
- Optional text label overlay
- Consistent styling with the main reference box

## Drawing Sequence (IDC Mode)

1. **User Draws Ref1** (top-left):
   - Box stored in `_saved_ref_box1`
   - UI updates: `Refs: 1/3 set`
   - Drawing mode continues
   - Tooltip: "Now draw Ref2 to the right of Ref1"

2. **User Draws Ref2** (to the right):
   - Box stored in `_saved_ref_box2`
   - UI updates: `Refs: 2/3 set`
   - Drawing mode continues
   - Tooltip: "Now draw Ref3 below Ref1"

3. **User Draws Ref3** (below):
   - Box stored in `_saved_ref_box3`
   - UI updates: `Refs: ✅ Set`
   - Drawing mode exits
   - Grid generates automatically on next frame render

4. **Grid Display**:
   - On frame update, if all 3 boxes are set and IDC mode active:
     - `_draw_idc_grid()` calculates distances
     - Generates measurement cells
     - Draws all cells and reference boxes on overlay

## Frame Rendering Updates

Both rendering paths updated to support IDC grid:

### Main Frame Path (Model Loaded)
```python
if is_die_count_mode and ref_box1 and ref_box2 and ref_box3:
    self._draw_idc_grid(light_frame, ref1, ref2, ref3)
elif ref1_for_visual:
    self._draw_centered_grid(light_frame, ref1_for_visual)
```

### Model Unloaded Path (No Detector)
```python
if allow_grid_now:
    if is_die_count_mode and all three boxes:
        self._draw_idc_grid(light, ref1, ref2, ref3)
    elif ref1:
        self._draw_centered_grid(light, ref1)
```

## IDI Mode (Unchanged)
- Still uses single Ref1 drawing
- Grid continues to use Ref1 as cell template (centered grid)
- No impact from IDC three-box changes

## References Clearing
When user clears references (Delete/Backspace):
- All three boxes cleared (`Ref1, Ref2, Ref3 = None`)
- `ref_draw_target` reset to 1
- Dialog flag reset (`_ref_dialog_shown = False`)
- Status label reset to "Ref: Not set"

## Testing Checklist
- [ ] IDC mode: Draw Ref1, verify `1/3` label
- [ ] IDC mode: Draw Ref2 after Ref1, verify `2/3` label
- [ ] IDC mode: Draw Ref3 after Ref2, verify `✅ Set` and grid appearance
- [ ] IDC mode: Verify grid cells display with calculated spacing (not Ref1-sized)
- [ ] IDC mode: Verify Ref1 (yellow), Ref2 (magenta), Ref3 (cyan) colors
- [ ] IDC mode: Clear references (Delete) and verify all three cleared
- [ ] IDI mode: Unchanged single-reference workflow still works
- [ ] Switch between modes: Verify references clear and proper instructions show

## Backward Compatibility
- **IDI Mode**: No changes; works exactly as before
- **Die Count (IDC) Mode**: New three-box system only activates when all 3 boxes drawn
- **Fallback**: If user in IDC mode but draws single box (doesn't continue), single-box behavior preserved
