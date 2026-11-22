# Practical CMAP Generation Example: 15×6

## Example Input XML (Before Processing)

**File: `cmap.xml` (input)**

```xml
<?xml version="1.0" encoding="utf-8"?>
<root>
  <data>
    <row>. T . . . . . . . . . . . . . . . . . . . . . . . . . . . .</row>
    <row>. . . . . . . . . . . . . . . . . . . . . . . . . . . . . .</row>
    <row>. . . . . . . . . . . . . . . . . . . . . . . . . . . . . .</row>
    <row>. . . . . . . . . . . . . . . . . . . . . . . . . . . . . .</row>
    <row>. . . . . . . . . . . . . . . . . . . . . . . . . . . . . .</row>
    <row>. . . . . . . . . . . . . . . . . . . . . . . . . . . . . .</row>
    <row>. . . . . . . . . . . . . . . . . . . . . . . . . . . . . .</row>
    <row>. . . . . . . . . . . . . . . . . . . . . . . . . . . . . .</row>
    <row>. . . . . . . . . . . . . . . . . . . . . . . . . . . . . .</row>
    <row>. . . . . . . . . . . . . . . . . . . . . . . . . . . . . .</row>
    <row>. . . . . . . . . . . . . . . . . . . . . . . . . . . . . .</row>
    <row>. . . T . . . . . . . . . . . . . . . . . . . . . . . . . .</row>
  </data>
</root>
```

**Dimensions:**
- Total columns: 30
- Total rows: 12
- WXH: 15×6 (width=15, height=6)
- Regions: 2×2 (2 columns of regions, 2 rows of regions)

---

## Command to Generate CMAP

```bash
python regenerate_cmap.py --input-file cmap.xml --wxh 15x6 --output-file cmap_output.xml
```

---

## Processing Steps

### **Step 1: Replace surrounded characters with T**

Check each position: if it's X/0/. and has T as neighbor (left or right), replace with T.

**Row 1 before:** `. T . . . . . . . . . . . . . . . . . . . . . . . . . . . .`
- Pos 1 (`.`): Right neighbor is `T` → becomes `T`
- Pos 2 (`T`): Keep as `T`
- Pos 3 (`.`): Left neighbor is `T` → becomes `T`
- Pos 4+ (`.`): No T neighbors → stay `.`

**Row 1 after:** `T T T . . . . . . . . . . . . . . . . . . . . . . . . . . .`

**Row 12 before:** `. . . T . . . . . . . . . . . . . . . . . . . . . . . . . .`
- Pos 3 (`.`): Right neighbor is `T` → becomes `T`
- Pos 4 (`T`): Keep as `T`
- Pos 5 (`.`): Left neighbor is `T` → becomes `T`

**Row 12 after:** `. . T T T . . . . . . . . . . . . . . . . . . . . . . . . .`

---

### **Step 2a: Mark columns at multiples of WIDTH (every 15 columns)**

**Column positions to mark:** 15, 30

**For Column 15:**
- Region: Columns 1-15, Rows 1-6
- Check if region has T: Row 1, Col 1-3 have T → **YES**
- Mark all positions in column 15 (rows 1-6) as **X**

**For Column 30:**
- Region: Columns 16-30, Rows 1-6
- Check if region has T: No T found → **NO**
- Mark all positions in column 30 (rows 1-6) as **.**

---

### **Step 2b: Mark rows at multiples of HEIGHT (every 6 rows)**

**Row positions to mark:** 6, 12

**For Row 6 (Region rows 1-6):**
- Each column gets marked based on its 15×6 region
- Columns 1-15: Region has T → **X**
- Columns 16-30: Region has no T → **.**

**For Row 12 (Region rows 7-12):**
- Each column gets marked based on its 15×6 region
- Columns 1-15: Row 12 has T at pos 3-5 → **X** (entire row 12, cols 1-15)
- Columns 16-30: No T in that region → **.**

---

## Example Output XML (After Processing)

**File: `cmap.xml` (output)**

```xml
<?xml version="1.0" encoding="utf-8"?>
<root>
  <data>
    <row>T T T . . . . . . . . . . . . X . . . . . . . . . . . . . . .</row>
    <row>. . . . . . . . . . . . . . . X . . . . . . . . . . . . . . .</row>
    <row>. . . . . . . . . . . . . . . X . . . . . . . . . . . . . . .</row>
    <row>. . . . . . . . . . . . . . . X . . . . . . . . . . . . . . .</row>
    <row>. . . . . . . . . . . . . . . X . . . . . . . . . . . . . . .</row>
    <row>X X X . . . . . . . . . . . . X . . . . . . . . . . . . . . .</row>
    <row>. . . . . . . . . . . . . . . . . . . . . . . . . . . . . . .</row>
    <row>. . . . . . . . . . . . . . . . . . . . . . . . . . . . . . .</row>
    <row>. . . . . . . . . . . . . . . . . . . . . . . . . . . . . . .</row>
    <row>. . . . . . . . . . . . . . . . . . . . . . . . . . . . . . .</row>
    <row>. . . . . . . . . . . . . . . . . . . . . . . . . . . . . . .</row>
    <row>X X X . . . . . . . . . . . . . . . . . . . . . . . . . . . .</row>
  </data>
</root>
```

---

## Analysis

| Feature | Details |
|---------|---------|
| **Row 1, Col 15** | Marked `X` because region (1-15, 1-6) contains T at (1,1-3) |
| **Row 1, Col 30** | Marked `.` because region (16-30, 1-6) has no T |
| **Row 6, Col 1-15** | All marked `X` because this is row marking + region has T |
| **Row 6, Col 16-30** | All marked `.` because region (16-30, 1-6) has no T |
| **Row 12, Col 1-15** | Marked `X` because region (1-15, 7-12) contains T at (12,3-5) |
| **Row 12, Col 16-30** | Marked `.` because region (16-30, 7-12) has no T |

---

## Visual Grid Representation

```
Region Grid (2×2 regions of 15×6 each):

        Col 1-15         Col 16-30
Row 1-6:   [Has T]  |    [No T]
           ---------|--------
Row 7-12:  [Has T]  |    [No T]

Grid lines appear at:
- Column 15, 30 (marked with X or . based on region)
- Row 6, 12 (marked with X or . based on region)
```

---

## Code Example (How regenerate_cmap.py Works)

```python
# Input: 15×6, 30 columns × 12 rows
width = 15
height = 6

# After Step 1 (surroundings replaced with T):
# Rows are now updated with T propagation

# Step 2: For each row and column
for row_idx in range(num_rows):           # 0-11
    for col_idx in range(num_cols):       # 0-29
        row_1based = row_idx + 1          # 1-12
        col_1based = col_idx + 1          # 1-30
        
        # Check if this is a marking row or column
        is_marking_row = (row_1based % height == 0)  # rows 6, 12
        is_marking_col = (col_1based % width == 0)   # cols 15, 30
        
        if is_marking_row or is_marking_col:
            # Calculate region boundaries
            region_row_start = (row_idx // height) * height
            region_col_start = (col_idx // width) * width
            region_row_end = min(region_row_start + height, num_rows)
            region_col_end = min(region_col_start + width, num_cols)
            
            # Check if this region has T
            has_t = False
            for r in range(region_row_start, region_row_end):
                for c in range(region_col_start, region_col_end):
                    if rows[r][c] == 'T':
                        has_t = True
                        break
            
            # Mark character
            char = 'X' if has_t else '.'
            rows[row_idx][col_idx] = char
```

---

## Summary

✅ **W=15, H=6** creates a 2×2 grid of regions  
✅ **Column 15 & 30** act as vertical dividers  
✅ **Row 6 & 12** act as horizontal dividers  
✅ **Each divider is marked X or .** based on whether its region contains T  
✅ **Perfect grid alignment** for industrial inspection
