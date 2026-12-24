# CMAP Generation Example: 15x6

## Configuration
- **Width (W)**: 15
- **Height (H)**: 6
- **Region size**: 15×6 blocks

---

## Example: Simple 30×12 CMAP

### **Input CMAP** (before processing):
```
Position:  1234567890123456789012345678901  (columns 1-30)
Row 1:     . T . . . . . . . . . . . . . . . . . . . . . . . . . . . .
Row 2:     . . . . . . . . . . . . . . . . . . . . . . . . . . . . . .
Row 3:     . . . . . . . . . . . . . . . . . . . . . . . . . . . . . .
Row 4:     . . . . . . . . . . . . . . . . . . . . . . . . . . . . . .
Row 5:     . . . . . . . . . . . . . . . . . . . . . . . . . . . . . .
Row 6:     . . . . . . . . . . . . . . . . . . . . . . . . . . . . . .
Row 7:     . . . . . . . . . . . . . . . . . . . . . . . . . . . . . .
Row 8:     . . . . . . . . . . . . . . . . . . . . . . . . . . . . . .
Row 9:     . . . . . . . . . . . . . . . . . . . . . . . . . . . . . .
Row 10:    . . . . . . . . . . . . . . . . . . . . . . . . . . . . . .
Row 11:    . . . . . . . . . . . . . . . . . . . . . . . . . . . . . .
Row 12:    . . . T . . . . . . . . . . . . . . . . . . . . . . . . . .
```

---

## **Step 1: Replace surrounded characters with T**

Find all `X`, `0`, or `.` that are adjacent to `T` (left or right neighbor).

**Example from Row 1:**
- Position 2 is `T`
- Position 1 is `.` → has `T` on right → becomes `T`
- Position 3 is `.` → has `T` on left → becomes `T`

**After Step 1:**
```
Position:  1234567890123456789012345678901  (columns 1-30)
Row 1:     T T T . . . . . . . . . . . . . . . . . . . . . . . . . . .
Row 2:     . . . . . . . . . . . . . . . . . . . . . . . . . . . . . .
Row 3:     . . . . . . . . . . . . . . . . . . . . . . . . . . . . . .
Row 4:     . . . . . . . . . . . . . . . . . . . . . . . . . . . . . .
Row 5:     . . . . . . . . . . . . . . . . . . . . . . . . . . . . . .
Row 6:     . . . . . . . . . . . . . . . . . . . . . . . . . . . . . .
Row 7:     . . . . . . . . . . . . . . . . . . . . . . . . . . . . . .
Row 8:     . . . . . . . . . . . . . . . . . . . . . . . . . . . . . .
Row 9:     . . . . . . . . . . . . . . . . . . . . . . . . . . . . . .
Row 10:    . . . . . . . . . . . . . . . . . . . . . . . . . . . . . .
Row 11:    . . . . . . . . . . . . . . . . . . . . . . . . . . . . . .
Row 12:    . . . T . . . . . . . . . . . . . . . . . . . . . . . . . .  → Position 3,4,5 unchanged (Row 12)
```

---

## **Step 2a: Mark columns at multiples of WIDTH (15)**

**Column positions to mark:** 15, 30, 45, 60, ...

For 30-column grid: Mark **column 15 and column 30**

For each row, at these column positions:
- Check if the **15×6 region** containing this position has any `T`
- If YES → Mark as `X`
- If NO → Mark as `.`

**Example at Column 15 (Row 1-6 region):**
- Region spans: Columns 1-15, Rows 1-6
- Contains `T` at (Row 1, Col 2)? **YES**
- Mark (Row 1, Col 15) → **X**
- Mark (Row 2, Col 15) → **X** (same region)
- Mark (Row 3, Col 15) → **X** (same region)
- Mark (Row 4, Col 15) → **X** (same region)
- Mark (Row 5, Col 15) → **X** (same region)
- Mark (Row 6, Col 15) → **X** (same region)

---

## **Step 2b: Mark rows at multiples of HEIGHT (6)**

**Row positions to mark:** 6, 12, 18, 24, ...

For 12-row grid: Mark **row 6 and row 12**

For each column, at these row positions:
- Check if the **15×6 region** containing this position has any `T`
- If YES → Mark as `X`
- If NO → Mark as `.`

**Example at Row 6 (all columns):**
- At (Row 6, Col 1): Region spans Cols 1-15, Rows 1-6 → Has `T`? **YES** → `X`
- At (Row 6, Col 15): Region spans Cols 1-15, Rows 1-6 → Has `T`? **YES** → `X` (already marked)
- At (Row 6, Col 16): Region spans Cols 16-30, Rows 1-6 → Has `T`? **NO** → `.`
- At (Row 6, Col 30): Region spans Cols 16-30, Rows 1-6 → Has `T`? **NO** → `.`

---

## **Final Output CMAP (after all steps):**

```
Position:  1234567890123456789012345678901  (columns 1-30)
Row 1:     T T T . . . . . . . . . . . . X . . . . . . . . . . . . . . X
Row 2:     . . . . . . . . . . . . . . . X . . . . . . . . . . . . . . X
Row 3:     . . . . . . . . . . . . . . . X . . . . . . . . . . . . . . X
Row 4:     . . . . . . . . . . . . . . . X . . . . . . . . . . . . . . X
Row 5:     . . . . . . . . . . . . . . . X . . . . . . . . . . . . . . X
Row 6:     X X X . . . . . . . . . . . . X . . . . . . . . . . . . . . .
Row 7:     . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . .
Row 8:     . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . .
Row 9:     . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . .
Row 10:    . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . .
Row 11:    . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . .
Row 12:    . . . T . . . . . . . . . . . . . . . . . . . . . . . . . . .
```

---

## **Explanation:**

1. **Columns 15 & 30** marked as `X` in rows 1-6 because that region contains `T` at (1,2)
2. **Column 15 & 30** are `.` in rows 7-12 because that region has no `T`
3. **Row 6** all positions become `X` or `.` based on their respective 15×6 regions
4. **Row 12** has `T` at column 4, which would affect its region's row 12 marking

---

## **Key Points:**

✅ **Step 1**: Propagate `T` to adjacent positions  
✅ **Step 2a**: Mark column grid lines (every W columns)  
✅ **Step 2b**: Mark row grid lines (every H rows)  
✅ **Region Check**: Only mark `X` if the WxH region contains at least one `T`; otherwise mark `.`
