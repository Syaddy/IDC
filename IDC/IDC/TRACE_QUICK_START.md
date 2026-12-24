# IDC Visibility Tracing - Quick Start Guide

## What's New

After INSP command processing, you can now **trace which boxes are hidden vs. visible** in the CMAP visualization.

### The Flow

```
Reflect Refs on Video
        ↓
INSP Command (POS=X5Y3)
        ↓
System Calculates Hidden Boxes
        ↓
CMAP Shows 'T' for Visible Boxes
        ↓
You See Exactly Which Boxes Are Active
```

---

## Key Changes

### 1. **State Tracking**
```python
# Automatically maintained by system
_current_insp_hidden_cells  # Which boxes are hidden
_current_insp_location      # Current location (e.g., "X5Y3")
```

### 2. **Automatic Updates**
```
When INSP command arrives:
  → Calculate visible/hidden boxes
  → Update _current_insp_hidden_cells
  → Log: "📍 IDC box visibility: 32 visible, 13 hidden"
```

### 3. **CMAP Visualization**
```
When you open CMAP:
  → Canvas receives hidden cells
  → Draws 'T' inside visible boxes
  → Leaves hidden boxes unmarked
  → Log: "✅ Marked 32 visible cells with 'T'"
```

---

## How to Use

### For Tracing During Inspection

1. **Send INSP Command**:
   ```
   INSP_TEST POS=X5Y3
   ```

2. **Check Logs**:
   ```
   📍 IDC box visibility: 32 visible, 13 hidden
   ```

3. **Open CMAP Visualization**:
   - Click toolbar button or auto-opens after CMAP generation
   
4. **Read the Display**:
   - **'T' inside box** = Visible/Active
   - **Empty cell** = Hidden
   - **Blinking colored cells** = Test results (as before)

### For Debugging Box Hiding

1. **Wrong boxes hidden?**
   - Open CMAP after INSP command
   - Check which cells are missing 'T'
   - Cross-reference with CMAP hiding rules

2. **Unexpected visibility?**
   - Check `_current_insp_hidden_cells` in debugger
   - See what locations return different patterns
   - Verify CMAP colors match expected results

---

## Visual Example

### CMAP Display After INSP POS=X5Y3

```
Original CMAP with colors:
R X X T X
X X T X X
T X X X X
X T X X T
X X X T X

After INSP shows 'T' for visible:
R T T T T  ← Visible boxes marked with T
T T T T T
T T T T T  ← Hidden boxes shown empty
T T T T T
T T T T T
```

---

## Log Output Guide

### Normal Operation
```
✅ _handle_inspection_result invoked for INSP_TEST POS=X5Y3 RESULT=P
📍 IDC box visibility: 32 visible, 13 hidden
📍 CMAP canvas: marking 13 hidden cells at X5Y3
✅ Marked 32 visible cells with 'T' at X5Y3
```

### Debugging
```
If 'T' count seems wrong:
  1. Check log: "# visible, # hidden" 
  2. Count T's in CMAP (should match "visible" count)
  3. If mismatch: Check hidden_cells_from_insp set contents
```

---

## Commands for Testing

### Test 1: Basic Visibility
```bash
# Send INSP at top-left
INSP_TEST POS=X0Y0

# Expected in logs
📍 IDC box visibility: 45 visible, 0 hidden
# All cells should have 'T' in CMAP
```

### Test 2: Partial Hide
```bash
# Send INSP at center
INSP_TEST POS=X5Y3

# Expected in logs
📍 IDC box visibility: 32 visible, 13 hidden
# Some cells have 'T', some are empty
```

### Test 3: Compare Locations
```bash
# Location A
INSP_TEST POS=X2Y2 
# → Shows N visible

# Location B  
INSP_TEST POS=X7Y4
# → Shows different N visible
# Each has unique pattern in CMAP
```

---

## Troubleshooting

| Problem | Check |
|---------|-------|
| No 'T' in CMAP | Is INSP command being processed? Check logs for `📍 IDC box visibility` |
| All cells have 'T' | If hidden_cells=0, that's correct (all visible). Check CMAP rules. |
| 'T' count wrong | Compare log `# visible` with number of 'T' markers in CMAP |
| CMAP not updating | Open CMAP AFTER sending INSP command, not before |

---

## Technical Details

### Fields Involved
- `MainWindow._current_insp_hidden_cells`: Set of (col, row) coordinates
- `MainWindow._current_insp_location`: String like "X5Y3"
- `CMAPCanvas.hidden_cells_from_insp`: Same hidden cells set
- `CMAPCanvas.current_insp_location`: Copy of location

### Method Flow
1. INSP command → `InspectionCommand.process_command()`
2. → `_get_blue_boxes_visibility()` calculates hiding
3. → Updates `_current_insp_hidden_cells`
4. → Invokes `_handle_inspection_result()` on UI thread
5. → Optionally updates `CMAPCanvas` if window is open

### Automatic Updates
- **On INSP Response**: Fields updated automatically
- **On CMAP Show**: Canvas receives current hidden cells
- **On Draw**: 'T' markers rendered for visible cells

---

## One-Minute Summary

✅ **What**: Track which IDC boxes are hidden vs. visible per INSP location
✅ **How**: System calculates after INSP command, marks with 'T' in CMAP
✅ **Why**: Easy tracing of box visibility rules
✅ **When**: Automatic after each INSP command
✅ **Where**: _current_insp_hidden_cells field + CMAP 'T' markers

**Use Case**: Verify which boxes are active for each inspection location without guessing!
