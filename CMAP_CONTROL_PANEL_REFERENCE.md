# CMAP Visualization - Control Panel Reference

## Window Layout

```
┌─────────────────────────────────────────────────────────────┐
│  CMAP Visualization                                  −  □  × │
│  [Window Title Bar]                          [Control Buttons]│
├─────────────────────────────────────────────────────────────┤
│ 🔍−   Zoom: 100%   🔍+   [Reset]   [Fit]                 │
│ └─────────────────────────────┬──────────────────────────┘   │
│                             [ZOOM TOOLBAR]                    │
├─────────────────────────────────────────────────────────────┤
│                                                               │
│   0      7     14     21     28     35     42               │
│  ┌──┬──┬──┬──┬──┬──┬──┬──┬──┬──┬──┬──┬──┬──┬──┬──┬──┐    │
│  │█ │. │. │█ │. │. │█ │. │. │█ │. │. │█ │ (grid) │0   │
│  │█◐│█◐│█ │█◐│█◐│█ │█◐│█◐│█ │█◐│█◐│█ │█◐│       │    │
│  ├──┼──┼──┼──┼──┼──┼──┼──┼──┼──┼──┼──┼──┼──┼──┬──┬┤ ▲   │
│  │█ │. │. │█ │. │. │█ │. │. │█ │. │. │█ │ │ ║ │ │    │
│  │█◐│█◐│█ │█◐│█◐│█ │█◐│█◐│█ │█◐│█◐│█ │█◐│ │ ║ │7   │
│  ├──┼──┼──┼──┼──┼──┼──┼──┼──┼──┼──┼──┼──┼──┼──┼──┤ │    │
│  │█ │. │. │█ │. │. │█ │. │. │█ │ │ │ │[SCROLL]    │14  │
│  │█◐│█◐│█ │█◐│█◐│█ │█◐│█◐│█ │█◐│ │ │ │   AREA    │    │
│  ├──┼──┼──┼──┼──┼──┼──┼──┼──┼──┼──┼──┼──┼──┼──┼──┤ │    │
│  │█ │. │. │█ │. │. │█ │. │. │█ │. │. │█ │ │ ║ │21  │
│  │█◐│█◐│█ │█◐│█◐│█ │█◐│█◐│█ │█◐│█◐│█ │█◐│ │ ║ │    │
│  │. │. │. │. │. │. │. │. │. │. │. │. │. │ │ ║ │    │
│  ├──┼──┼──┼──┼──┼──┼──┼──┼──┼──┼──┼──┼──┼──┼──┼──┤ │    │
│  │█ │. │. │█ │. │. │█ │. │. │█ │. │. │█ │ │ ║ │28  │
│  │█◐│█◐│█ │█◐│█◐│█ │█◐│█◐│█ │█◐│█◐│█ │█◐│ │ ║ │    │
│  │. │. │. │. │. │. │. │. │. │. │. │. │. │ │ ║ │    │
│  └──┴──┴──┴──┴──┴──┴──┴──┴──┴──┴──┴──┴──┴──┴──┴──┘ ▼   │
│  ◄──────────────────────────────────────────────────────►   │
│              [HORIZONTAL SCROLLBAR]                          │
├─────────────────────────────────────────────────────────────┤
│ CMAP Grid: 75 rows × 78 cols                                │
│ [STATUS BAR]                                                 │
└─────────────────────────────────────────────────────────────┘

Legend:
█ = X marker (red) - Marking position
◐ = T marker (cyan) - Detection region
. = Empty (light gray) - No mark
```

---

## Toolbar Buttons (Left to Right)

### 1. Zoom Out Button
```
┌─────────┐
│  🔍−   │
└─────────┘
```
- **Label**: Magnifying glass with minus sign
- **Function**: Decrease cell size by 2 pixels
- **Tooltip**: "Zoom out (smaller cells)"
- **Effect**: Cells shrink, more visible, zoom % decreases
- **Range**: Down to 5px per cell

### 2. Zoom Display Label
```
┌──────────────┐
│ Zoom: 100%   │
└──────────────┘
```
- **Function**: Shows current zoom percentage
- **Updates**: Automatically when any zoom button clicked
- **Examples**: 50%, 75%, 100%, 150%, 200%, 250%
- **Width**: ~100 pixels
- **Alignment**: Center

### 3. Zoom In Button
```
┌─────────┐
│  🔍+   │
└─────────┘
```
- **Label**: Magnifying glass with plus sign
- **Function**: Increase cell size by 2 pixels
- **Tooltip**: "Zoom in (larger cells)"
- **Effect**: Cells grow, more detail, zoom % increases
- **Range**: Up to 50px per cell

### 4. Reset Button
```
┌──────────┐
│  Reset   │
└──────────┘
```
- **Function**: Return zoom to 100% (default)
- **Tooltip**: "Reset to default zoom (20px/cell)"
- **Effect**: Zoom % → 100%, cell size → 20px
- **Width**: ~70 pixels
- **When to use**: After zooming in/out, back to standard view

### 5. Fit Button
```
┌──────────┐
│   Fit    │
└──────────┘
```
- **Function**: Auto-scale grid to fit window
- **Tooltip**: "Fit grid to window size"
- **Effect**: Automatically calculates optimal cell size
- **Width**: ~70 pixels
- **When to use**: 
  - First thing after popup opens
  - To see entire grid overview
  - For 75×78 grids

---

## Zoom Controls - Quick Reference

### Zoom Out (🔍−)
```
Click:     Cell Size 20 → 18 → 16 → 14 → ... → 5px
Zoom:      100% → 90% → 80% → 70% → ... → 25%
Result:    More cells visible, smaller details
Use for:   Seeing overview of large grids
```

### Zoom In (🔍+)
```
Click:     Cell Size 20 → 22 → 24 → 26 → ... → 50px
Zoom:      100% → 110% → 120% → 130% → ... → 250%
Result:    Fewer cells visible, larger details
Use for:   Inspecting specific cells/regions
```

### Reset
```
Before:  Zoom at any % (e.g., 50% or 200%)
Click:   Cell Size → 20px, Zoom → 100%
After:   Back to default view
```

### Fit
```
Before:  Grid too large or too small for window
Click:   Auto-calculate optimal cell size
After:   Grid perfectly fits window
Example: 75×78 grid @ 50% zoom (10px cells)
```

---

## Window Control Buttons (Top Right)

### Minimize Button (−)
```
Position: Top right corner
Symbol: −  (minus/hyphen)
Function: Hide window to taskbar
Result: CMAP button appears in taskbar
Restore: Click CMAP in taskbar
```

### Maximize Button (□)
```
Position: Top right corner (middle button)
Symbol: □  (square)
Function: Expand window to fullscreen
Result: Window covers entire screen
Restore: Click again to return to previous size
```

### Close Button (×)
```
Position: Top right corner (far right)
Symbol: ×  (multiplication sign)
Function: Close the popup window
Result: CMAP visualization window disappears
Warning: Will need to regenerate CMAP to see again
```

---

## Scrollbars

### Horizontal Scrollbar (Bottom)
```
Appearance: Gray bar at bottom when grid wider than window
Use: Drag to pan left/right
When: Appears when grid zoomed in or grid very wide
```

### Vertical Scrollbar (Right)
```
Appearance: Gray bar at right when grid taller than window
Use: Drag to pan up/down
When: Appears when grid zoomed in or grid very tall
```

---

## Status Bar (Bottom)

### Information Display
```
Text: "CMAP Grid: 75 rows × 78 cols"
Updates: When popup first opens, shows grid dimensions
Use: Verify grid size loaded correctly
```

---

## Mouse & Keyboard Controls

### Mouse Controls
```
Scroll Wheel Up      → Zoom in (like clicking 🔍+)
Scroll Wheel Down    → Zoom out (like clicking 🔍−)
Drag Scrollbars      → Pan around grid
Drag Title Bar       → Move window
Drag Window Edge     → Resize window
Right-Click Titlebar → Window menu
```

### Keyboard (Future Enhancement)
```
Ctrl + Plus (+)      → Zoom in
Ctrl + Minus (-)     → Zoom out
Ctrl + 0             → Reset zoom
Ctrl + F             → Fit to window
Ctrl + L             → Minimize to taskbar
Alt + F4             → Close window
Arrow Keys           → Scroll grid
```

---

## Typical Workflow

```
1. Open IDC mode, set references, generate CMAP
   ↓
2. Popup appears (100% zoom, may not fit)
   [🔍−] [Zoom: 100%] [🔍+] [Reset] [Fit]
   ↓
3. Click "Fit" button
   ↓
4. Grid auto-scales (now at ~50% zoom)
   ✓ Entire 75×78 grid visible
   ✓ Can see all X and T markers
   ✓ Status: "CMAP Grid: 75 rows × 78 cols"
   ↓
5. Need to inspect detail?
   • Scroll wheel up (or click 🔍+) multiple times
   • Zoom increases: 50% → 75% → 100% → 150%
   • Scrollbars appear, can pan around
   ↓
6. Back to overview?
   • Scroll wheel down (or click 🔍−)
   • Or click "Reset" to return to 100%
   ↓
7. Done with CMAP?
   • Click minimize (−) to hide to taskbar
   • Or click × to close completely
   ↓
8. Need CMAP again?
   • Click CMAP in taskbar to restore
   • Window reappears in same position/zoom
```

---

## Button Availability

| Button | Always Available | Note |
|--------|-----------------|------|
| 🔍− | Yes | Minimum 5px (won't go smaller) |
| Zoom % | Always visible | Updates in real-time |
| 🔍+ | Yes | Maximum 50px (won't go larger) |
| Reset | Yes | Always returns to 100% |
| Fit | Yes | Works for any grid size |
| Minimize | Yes | Standard window control |
| Maximize | Yes | Standard window control |
| Close | Yes | Closes popup |

---

## Tips & Tricks

### Tip 1: See Full Grid Fast
```
1. Popup opens
2. Click "Fit" immediately
3. Entire grid fits on screen in <1 second
```

### Tip 2: Zoom Smoothly
```
1. Want to go from 100% to 25%?
2. Hold scroll wheel down (press down, hold)
3. Zoom decreases smoothly: 100% → 50% → 25%
```

### Tip 3: Inspect Specific Cell
```
1. At overview (50% zoom)
2. Scroll wheel up 5-6 times (→ 150-200%)
3. Drag scrollbars to find cell
4. Inspect X vs T vs . pattern
5. Scroll wheel down to return
```

### Tip 4: Minimize for Workspace
```
1. View CMAP
2. Click minimize (−)
3. Work on main application
4. Click CMAP in taskbar when needed again
```

---

## Color Reference

### Grid Colors
```
🔴 Red (RGB: 255, 0, 0)    = X marker
🔵 Cyan (RGB: 0, 200, 255) = T marker
⚫ Gray (RGB: 220, 220, 220) = Empty space
```

### Ruler Colors
```
Ruler background: Light gray (RGB: 240, 240, 240)
Ruler text: Black
Ruler ticks: Black
Scroll area: White background
```

---

## Default Settings

```
Window Size:        1200 × 800 pixels
Cell Size:          20 pixels (100% zoom)
Zoom Range:         5px - 50px (25% - 250%)
Min Zoom:           25% (5px per cell)
Max Zoom:           250%+ (50+px per cell)
Default Zoom:       100% (20px per cell)
Ruler Width:        40 pixels
Ruler Height:       40 pixels
Auto-Fit:           Calculates optimal cell size
```

---

## Perfect Setup for 75×78 Grid

```
Initial:    100% zoom (20px cells) = 1560×1540 pixels → Too large
Solution:   Click "Fit" button
Result:     Auto-scales to ~50% (10px cells)
Display:    1200×800 window shows entire 75×78 grid
Status:     "CMAP Grid: 75 rows × 78 cols"
Visibility: All X markers, all T regions, complete pattern
```

---

**Quick Start: Click "Fit" → View entire grid → Use zoom as needed**
