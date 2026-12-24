# CMAP Visualization - User Guide

## What You'll See

When you generate a CMAP in IDC mode, a visualization popup will appear showing the grid structure:

```
╔════════════════════════════════════════════════════╗
║ CMAP Visualization                              [_][□][X] ║
╠════════════════════════════════════════════════════╣
║  0     10    20    30    40    50    60           ║  ← Column ruler
║  ↓     ↓     ↓     ↓     ↓     ↓     ↓            ║
║┌─────────────────────────────────────────────────┐║
║│X . . . . . . . . . . X . . . . . . . . . . X │0 ║
║│█ ◐ ◐ . . █ ◐ ◐ . . █ . . . . . . . . . . █ │1 ║
║│█ ◐ ◐ . . █ ◐ ◐ . . █ . . . . . . . . . . █ │2 ║
║│█ ◐ ◐ . . █ ◐ ◐ . . █ . . . . . . . . . . █ │3 ║
║│█ ◐ ◐ . . █ ◐ ◐ . . █ . . . . . . . . . . █ │4 ║
║│. . . . . . . . . . . . . . . . . . . . . . . │5 ║
║│X . . . . . . . . . . X . . . . . . . . . . X │6 ║
║│█ ◐ ◐ . . █ ◐ ◐ . . █ . . . . . . . . . . █ │7 ║
║│█ ◐ ◐ . . █ ◐ ◐ . . █ . . . . . . . . . . █ │8 ║
║│. . . . . . . . . . . . . . . . . . . . . . . │9 ║
║└─────────────────────────────────────────────────┘║
║  ↑                                          ↑      ║
║  Row ruler                                 Row 9  ║
║                                                    ║
║ CMAP Grid: 27 rows × 60 cols              ║
╚════════════════════════════════════════════════════╝
    ↑ Status bar showing grid dimensions
```

## Color Legend

| Color | Symbol | Meaning |
|-------|--------|---------|
| 🔴 Red | █ | **X** - Marking position at cell boundary |
| 🔵 Cyan | ◐ | **T** - Detection region (filled area) |
| ⚫ Gray | . | **Empty** - No mark or region |

## Rulers Explained

### Top Ruler (Columns)
- Shows column numbers: 0, 10, 20, 30, ...
- Tick marks above grid
- Use to trace horizontal position

### Left Ruler (Rows)
- Shows row numbers: 0, 1, 2, 3, ...
- Tick marks beside grid
- Use to trace vertical position

## How to Use

### Finding a Specific Cell
1. Look for the X marker (red cell) nearest your position
2. Count rows down from that X (or use left ruler)
3. Count columns right from that X (or use top ruler)
4. That's your coordinate (row, column)

**Example:**
```
Found X at row 6, column 0
Looking for cell at row 8, column 2?
  → 2 rows down, 2 columns right from that X
  → Will be in the cyan (T) region
```

### Interpreting the Pattern

**Typical 12×9 Grid Layout:**
```
Per cell block (12 width × 9 height):
- 1 X marker at top-left (row 0 of each 9-row block)
- Cyan T region fills ~2-3 rows and 2-3 columns around the X
- Rest is empty gray space

Pattern repeats every 12 columns →
Pattern repeats every 9 rows ↓
```

## Popup Controls

| Action | How |
|--------|-----|
| **Move** | Click title bar, drag |
| **Resize** | Click & drag corner |
| **Minimize** | Click minimize button (underline icon) |
| **Maximize** | Click maximize button (square icon) |
| **Close** | Click X button |

The popup **stays on top** so you can reference it while working.

## Troubleshooting

### Grid appears too large
→ Maximize/resize the popup to see better

### Ruler numbers too small
→ Close popup, regenerate CMAP with smaller grid, or drag to enlarge

### Can't see all cells
→ Resize popup window to full screen, or use window scrolling

## Integration with Workflow

```
IDC Operation Sequence:
1. Draw Ref1 box (alignment mark)
2. Draw Ref2 box (measurement region)
3. Click "Generate cmap" button
4. ✅ CMAP XML generated
5. ✅ Success message shown
6. ✅ VISUALIZATION POPUP APPEARS
   ↓
   View grid structure to verify
   Check X and T positions visually
   Confirm cell layout correct
   ↓
7. Close or minimize popup when done
8. Continue with inspection
```

## Advanced: Reading Cell Coordinates

### For each X mark you see:

The X marks the **top-left corner** of a measurement cell:
- All T's around it = fill region for that cell
- Gray cells = spacing between cells
- Next X = start of next cell

### WXH Interpretation (12×9 example):
- **W (Width) = 12**: Each cell is 12 columns wide
- **H (Height) = 9**: Each cell is 9 rows tall
- **Grid spacing**: X marks appear every 12 columns, every 9 rows

## Examples

### Finding Cell (Row 2, Column 1)
```
Looking at visualization:
1. Find first X (row 0, col 0)
2. Go DOWN 2 rows (see cyan region)
3. Go RIGHT 1 column (see cyan cell at col 1)
4. That's your cell → should have cyan fill if active
```

### Checking Grid Completeness
```
Count total X marks:
If WXH = 12×9 and visible grid is 60×27:
  Expected X marks: (60/12) × (27/9) = 5 × 3 = 15 marks
  See 15 red cells? → Grid is complete ✓
  See fewer? → May have empty cells or grid issues
```

## Tips & Best Practices

✅ **Do:**
- Minimize popup to taskbar, bring back for reference
- Use rulers to verify specific cell locations
- Check visual pattern matches expected WXH geometry
- Screenshot popup for documentation/troubleshooting

❌ **Don't:**
- Close popup immediately - review briefly first
- Ignore blank cells - may indicate mask configuration issue
- Assume left-to-right reading - use rulers for accurate positions

## Questions?

If the visualization looks unexpected:
1. Check the WXH values displayed in the UI (should be ~12×9)
2. Verify Ref1 and Ref2 boxes were drawn correctly
3. Check logs for cmap generation errors
4. Review generated cmap.xml file directly if needed
