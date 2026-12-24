# Contamination Size (% of reference) - Corrected Explanation

## What It Actually Does

The **"Contamination size (% of reference)"** threshold compares two ink dots when checking for intersecting defects:

### Two Scenarios

#### **SCENARIO A: NO Ink Dot Inside Ref1 Box**
- If there is **NO fully-contained ink dot** inside your Ref1 measurement box
- And there IS an ink dot that **intersects** the Ref1 box boundary
- → **AUTO VIOLATION** ⚠️ (counts as bad inking immediately)

#### **SCENARIO B: YES Ink Dot Inside Ref1 Box**
- If there IS a fully-contained ink dot (Ink Dot A) inside Ref1
- And there is ANOTHER ink dot (Ink Dot B) that intersects the Ref1 box boundary
- → **COMPARE SIZES** using the contamination threshold:

```
Contamination % = (Ink Dot B Area / Ink Dot A Area) × 100%

If Contamination % ≥ Threshold (50%) → VIOLATION ❌
If Contamination % <  Threshold (50%) → ACCEPT ✅ (ignore small contamination)
```

---

## Example

**Threshold set to: 50%**

| Scenario | Ink Dot A | Ink Dot B | Calculation | Result |
|----------|-----------|-----------|-------------|--------|
| Example 1 | 1000 px² (inside) | 600 px² (intersecting) | 600/1000 = 60% | ❌ VIOLATION (60% ≥ 50%) |
| Example 2 | 1000 px² (inside) | 400 px² (intersecting) | 400/1000 = 40% | ✅ ACCEPT (40% < 50%) |
| Example 3 | none | 200 px² (intersecting) | N/A | ❌ AUTO VIOLATION (no inside dot) |

---

## How to Adjust

**In config.json:**
```json
"detection": {
    "contamination_size_pct": 50.0    // <- Change this value
}
```

**Sensitivity:**
- **Lower % (e.g., 30%)** = Stricter; catches smaller contaminating defects
- **Higher % (e.g., 70%)** = More lenient; only flags major contamination

---

## Parameter Names

The system recognizes both names for backward compatibility:
- **Primary (new):** `contamination_size_pct`
- **Legacy:** `intersect_size_acceptance_pct`

Both work; the new name is clearer about what it measures.

---

## Implementation Details

**File:** [Inking_Detection_1.py](Inking_Detection_1.py#L2048-L2095)  
**Function:** `find_bad_inking_pairs()` (lines 2048-2095)  
**ETX Code:** `offset_detected` (must be enabled for this check to run)

Updated: July 27, 2026
