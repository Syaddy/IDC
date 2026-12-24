# ETX 4, 5, 6, 7 Implementation - Inspection Logic Update

## Overview
Updated the inspection result determination logic (INSP_TEST and INSP_SKIP) to handle ETX codes 4, 5, 6, 7 with the following behavior:

- **ETX 4, 5, 6** (Violations): Return FAIL **IMMEDIATELY** without waiting
- **ETX 7** (Missing Ink): Use wait mechanism (inspection_inference_wait_sec = 0.7s) to determine if ink appears
- **Early Detection**: If ink is found during the wait period, immediately return PASS (short-circuit)

---

## Implementation Details

### Modified Methods in `inkdot_distance_handler.py`

#### 1. `_get_insp_test_result()` - INSP_TEST Logic
**Behavior:**
- **STEP 1**: Check for immediate violations (ETX 4, 5, 6)
  - Shape violation (ETX=6) → return 'F' immediately
  - Offset/Intersect violation (ETX=5) → return 'F' immediately
  - Small ink dot violation (ETX=4) → return 'F' immediately
  
- **STEP 2**: Check if missing_ink is enabled
  - If disabled → return 'P' (pass)
  
- **STEP 3**: Check if ink dot is fully inside ref1 (quick check)
  - If found → return 'P' immediately
  
- **STEP 4**: Wait for ETX=7 logic (only if no ink found initially)
  - Wait up to `inspection_inference_wait_sec` (0.7s)
  - If ink found inside ref1 during wait → return 'P' (short-circuit)
  - If no ink found after wait → return 'F' (missing ink)

**ETX Codes:**
- **4** = Ink dot too small (immediate)
- **5** = Offset detected (immediate)
- **6** = Bad shape of ink dot (immediate)
- **7** = Missing ink dot (after wait)
- **0** = Pass

#### 2. `_get_insp_skip_result()` - INSP_SKIP Logic
**Behavior:**
- **STEP 1**: Check for immediate violations (ETX 4, 5, 6)
  - Shape violation (ETX=6) → return 'F' immediately
  - Offset/Intersect violation (ETX=5) → return 'F' immediately
  - Small ink dot violation (ETX=4) → return 'F' immediately

- **STEP 2**: Check if missing_ink is enabled
  - If disabled → return 'P' (pass)

- **STEP 3**: Check if ink/shape is inside/intersecting ref1 (quick check)
  - If found → return 'P' immediately

- **STEP 4**: Wait for ETX=7 logic (only if no ink/shape found initially)
  - Wait up to `inspection_inference_wait_sec` (0.7s)
  - If ink/shape found inside/intersecting ref1 during wait → return 'P' (short-circuit)
  - If no ink/shape found after wait → return 'F' (missing)

**ETX Codes:**
- **4** = Ink dot too small (immediate)
- **5** = Offset detected (immediate)
- **6** = Bad shape of ink dot (immediate)
- **7** = Missing ink dot or shape (after wait)
- **0** = Pass

#### 3. `_get_etx_value()` - ETX Determination for INSP_TEST
**Priority Order (return first match):**
1. Model unloaded → **ETX=1**
2. Blurry image → **ETX=2**
3. Ref1 not drawn → **ETX=3**
4. Small defect → **ETX=4** (immediate)
5. Offset detected → **ETX=5** (immediate)
6. Bad shape → **ETX=6** (immediate)
7. Missing ink → **ETX=7** (wait logic)
8. Everything OK → **ETX=0**

#### 4. `_get_etx_value_for_insp_skip()` - ETX Determination for INSP_SKIP
**Priority Order (return first match):**
1. Model unloaded → **ETX=1**
2. Blurry image → **ETX=2**
3. Ref1 not drawn → **ETX=3**
4. Small defect → **ETX=4** (immediate)
5. Offset detected → **ETX=5** (immediate)
6. Bad shape → **ETX=6** (immediate)
7. Missing ink/shape → **ETX=7** (wait logic)
8. Everything OK → **ETX=0**

---

## Key Features

### 1. Immediate Violation Returns (ETX 4, 5, 6)
- **No waiting**: When violations are detected, the system immediately returns FAIL
- **No retries**: The result is final and not retried after the wait period
- **Logging**: Clear log messages indicate which violation was detected

### 2. Wait Logic for Missing Ink (ETX 7)
- **Configurable wait time**: `config.json` key `detection.inspection_inference_wait_sec` (default: 0.7s)
- **Early short-circuit**: If ink is found during the wait, immediately return PASS
- **Polling interval**: 0.1s check intervals during wait period

### 3. Early Detection Optimization
- **Worker memory**: Recent worker detection results are checked first
- **Raw detection check**: If raw detector found ink, use that (don't wait)
- **Frame capture**: On-demand frame capture ensures fresh data

---

## Logging Output Examples

### Immediate Violation (ETX 4 - Small Defect)
```
[INSP_TEST] ⚠️ Small ink dot violation detected (ETX=4) -> FAIL (immediate)
```

### Immediate Violation (ETX 5 - Offset)
```
[INSP_TEST] ⚠️ Offset/Intersect violation detected (ETX=5) -> FAIL (immediate)
```

### Immediate Violation (ETX 6 - Bad Shape)
```
[INSP_TEST] ⚠️ Shape violation detected (ETX=6) -> FAIL (immediate)
```

### Missing Ink with Wait (ETX 7)
```
[INSP_TEST] No ink dots found initially - starting wait for ETX=7 logic...
[INSP_TEST] ✅ Ink dot found FULLY inside ref1 (after 0.3s wait) -> PASS
```

### Missing Ink After Wait (ETX 7 - FAIL)
```
[INSP_TEST] No ink dots found initially - starting wait for ETX=7 logic...
[INSP_TEST] ⚠️ No ink dot found after wait (ETX=7) -> FAIL
```

---

## Configuration

### Relevant Config Keys

#### `inspection_inference_wait_sec`
- **Location**: `config.json` → `detection` section
- **Type**: Float
- **Default**: 0.7 (seconds)
- **Purpose**: Wait time to determine if ink is missing (ETX=7)
- **Example**:
  ```json
  {
    "detection": {
      "inspection_inference_wait_sec": 0.7
    }
  }
  ```

#### ETX Code Enabling
- **Location**: `config.json` → `enabled_etx_codes` section
- **Purpose**: Control which ETX codes are active
- **Example**:
  ```json
  {
    "enabled_etx_codes": {
      "INSP_TEST": {
        "small_defect": true,      // ETX=4
        "offset_detected": true,   // ETX=5
        "bad_shape": true,         // ETX=6
        "missing_ink": true        // ETX=7
      }
    }
  }
  ```

---

## Testing Scenarios

### Test 1: Immediate Violation (ETX 4)
- **Condition**: Ink dot size < min_pct of ref1
- **Expected**: Immediate FAIL response
- **Wait Time**: 0s (immediate)

### Test 2: Immediate Violation (ETX 5)
- **Condition**: Ink dot intersects ref1 but not fully inside
- **Expected**: Immediate FAIL response
- **Wait Time**: 0s (immediate)

### Test 3: Immediate Violation (ETX 6)
- **Condition**: Shape detected and overlaps/intersects ref1
- **Expected**: Immediate FAIL response
- **Wait Time**: 0s (immediate)

### Test 4: Missing Ink Then Appears (ETX 7)
- **Condition**: No ink initially, but ink appears during 0.7s wait
- **Expected**: PASS response after short wait (~0.1-0.4s)
- **Wait Time**: < 0.7s (short-circuited when ink found)

### Test 5: Missing Ink (ETX 7)
- **Condition**: No ink found at all
- **Expected**: FAIL response after 0.7s wait
- **Wait Time**: ~0.7s (full wait period)

---

## Changes Summary

| Method | Change | Impact |
|--------|--------|--------|
| `_get_insp_test_result()` | Added immediate violation checks (4,5,6); wait logic only for ETX=7 | INSP_TEST now returns violations immediately |
| `_get_insp_skip_result()` | Added immediate violation checks (4,5,6); wait logic only for ETX=7 | INSP_SKIP now returns violations immediately |
| `_get_etx_value()` | Reordered priority: violations (4,5,6) before ETX=7 | Ensures correct ETX selection |
| `_get_etx_value_for_insp_skip()` | Reordered priority: violations (4,5,6) before ETX=7 | Ensures correct ETX selection for SKIP |

---

## Verification

The implementation ensures:
✅ ETX 4, 5, 6 violations are detected and return FAIL immediately
✅ ETX 7 (missing ink) uses wait logic to allow ink to appear
✅ Early ink detection short-circuits the wait period
✅ Logging provides clear visibility into the detection flow
✅ Configuration controls which ETX codes are enabled
✅ Compatible with existing UI and external systems (Mapper.NET)
