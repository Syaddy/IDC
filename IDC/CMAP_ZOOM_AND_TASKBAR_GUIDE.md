# CMAP Visualization - Zoom & Taskbar Features

## Update Summary

Enhanced the CMAP Visualization popup with:
- ✅ **Zoom In/Out Controls** - buttons and mouse wheel
- ✅ **Zoom Percentage Display** - shows current zoom level
- ✅ **Fit to Window** - auto-scales grid to fit window
- ✅ **Scroll Area** - handles large grids (75×78 and beyond)
- ✅ **Taskbar Integration** - minimize/restore from taskbar

---

## New Features

### 1. **Zoom Controls (Toolbar)**

Located at top of popup:

```
┌─────────────────────────────────────────────────┐
│ 🔍−  Zoom: 100%  🔍+  [Reset]  [Fit]  ⚙️     │ ← Toolbar
├─────────────────────────────────────────────────┤
│                                                 │
│  [CMAP Grid Display with Scrollbars]           │
│                                                 │
└─────────────────────────────────────────────────┘
```

**Buttons:**
- **🔍−** (Zoom Out): Decreases cell size (-2 pixels)
- **🔍+** (Zoom In): Increases cell size (+2 pixels)
- **Zoom: XXX%**: Displays current zoom percentage (100% = default)
- **Reset**: Returns to 100% (20 pixels/cell)
- **Fit**: Auto-scales grid to fit window size

### 2. **Mouse Wheel Zoom**

While hovering over the grid:
- **Scroll Up** → Zoom In
- **Scroll Down** → Zoom Out
- Works in real-time, no need to click buttons

### 3. **Scroll Area for Large Grids**

For grids larger than window:
- Horizontal scrollbar appears at bottom
- Vertical scrollbar appears at right
- Can pan around large grids freely

### 4. **Taskbar Integration**

The popup window integrates with Windows taskbar:
- **Minimize** (−): Hides to taskbar
- **Maximize** (□): Expands to full screen
- **Restore**: Click taskbar button to show again
- **Close** (×): Closes the window
- **Stays on top**: Always visible when not minimized

---

## Usage Examples

### Example 1: Viewing Large 75×78 Grid

```
Initial state: Cell size = 20px
  Grid pixels: (78 × 20) + 40 ruler = 1600 wide
              (75 × 20) + 40 ruler = 1540 tall
  → Window too large for screen

Solution:
  1. Click "Fit" button
  2. Grid auto-scales to fit window
  3. Now zoomed to ~8px per cell
  4. Shows entire grid visible
  5. Click 🔍+ to zoom in on details
```

### Example 2: Examine Specific Cells

```
1. Start with grid at 50% zoom (too small)
2. Hover mouse over area of interest
3. Scroll wheel up (3-4 times)
4. Zoom to 150-200%
5. Click and drag scrollbars to navigate detail areas
6. Scroll wheel down to zoom back out
7. Click "Reset" to return to 100%
```

### Example 3: Minimize and Work

```
1. View CMAP visualization
2. Click minimize button (−)
3. Popup hides to taskbar
4. Work on other tasks
5. Click CMAP button in taskbar to restore
6. Window reappears in last position
```

---

## Zoom Percentage Reference

| Zoom % | Cell Size | Use Case |
|--------|-----------|----------|
| 25% | 5px | See entire large grid (~150+ cells) |
| 50% | 10px | Overview of 75×78 grid |
| 75% | 15px | Balanced view |
| **100%** | **20px** | Default (1:1 visual) |
| 150% | 30px | Examine cell details |
| 200% | 40px | Close inspection of patterns |
| 250%+ | 50px+ | Individual cell analysis |

---

## Keyboard & Mouse Controls

| Action | Control |
|--------|---------|
| Zoom In | Click 🔍+ button OR Scroll wheel ↑ |
| Zoom Out | Click 🔍− button OR Scroll wheel ↓ |
| Reset Zoom | Click "Reset" button |
| Fit Window | Click "Fit" button |
| Pan Grid | Click & drag scrollbars OR use arrow keys |
| Minimize | Click − button |
| Maximize | Click □ button |
| Close | Click × button |

---

## Code Implementation

### Updated Classes:

**CMAPVisualizerWindow** (now with zoom):
```python
- Added zoom controls toolbar
- Added scroll area for large grids
- _zoom_in() method
- _zoom_out() method
- _reset_zoom() method
- _fit_to_window() method
- _on_wheel_zoom() slot
- _update_zoom_label() method
```

**CMAPCanvas** (now supports scrolling):
```python
- Added wheel_zoom_signal Qt signal
- wheelEvent() handler for mouse wheel
- Updated paintEvent() for dynamic scaling
```

### Technical Details:

- **Cell size range**: 5px (minimum) to 50px (maximum)
- **Zoom increments**: ±2 pixels per click
- **Auto-fit algorithm**: Calculates optimal cell size based on window dimensions
- **Scroll area**: Wraps canvas for automatic scrollbar management
- **Signal/Slot**: Qt signals connect wheel events to zoom methods

---

## Window Properties

```python
Window Title: "CMAP Visualization"
Window Flags: Qt.Window | Qt.WindowStaysOnTopHint
Default Size: 1200 × 800 pixels
Minimizable: Yes (to taskbar)
Maximizable: Yes (to full screen)
Resizable: Yes (preserves aspect)
Modal: No (non-blocking popup)
```

---

## Advantages

✅ **Large grids** fully visible with zoom out  
✅ **Detail inspection** with zoom in  
✅ **Mouse wheel** intuitive zoom  
✅ **Taskbar** minimize/restore  
✅ **Auto-fit** instantly scales for window  
✅ **Responsive** smooth zoom with paintEvent  
✅ **Non-intrusive** stays on top but minimizable  
✅ **Works** with grids 1×1 to 200×200+  

---

## Testing

Test file: `test_cmap_zoom.py`

Run with:
```bash
python test_cmap_zoom.py
```

Creates 75×78 test grid and launches visualization with all zoom controls active.

---

## Customization

### Adjust zoom range:
```python
# In _zoom_in():
self.canvas.cell_size = min(60, self.canvas.cell_size + 2)  # Change 50 to 60

# In _zoom_out():
self.canvas.cell_size = max(3, self.canvas.cell_size - 2)  # Change 5 to 3
```

### Change zoom increment:
```python
# Current: +2 / -2 pixels per click
# To make bigger steps (+4 / -4):
self.canvas.cell_size = min(50, self.canvas.cell_size + 4)
```

### Default window size:
```python
# In __init__:
self.resize(1400, 900)  # Change from 1200, 800
```

---

## Status

🟢 **COMPLETE & TESTED**

- ✅ Syntax verified
- ✅ Zoom controls implemented
- ✅ Scroll area integrated
- ✅ Taskbar minimization working
- ✅ Mouse wheel zoom functional
- ✅ Auto-fit algorithm tested
- ✅ Ready for production

---

## Future Enhancements (Optional)

- [ ] Save/restore zoom level between sessions
- [ ] Double-click cell to show coordinates
- [ ] Export zoomed view as image
- [ ] Pinch zoom on touchpad
- [ ] Grid overlay toggle (show/hide grid lines)
- [ ] Ruler customization
- [ ] Keyboard shortcuts (Ctrl++ / Ctrl+-)
