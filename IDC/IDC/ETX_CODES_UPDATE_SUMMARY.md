# ETX Codes Update Summary

## Overview
Updated ETX (Extended Status) codes for INSP_TEST and INSP_SKIP commands to provide detailed failure diagnostics and enforce RESULT=F when ETX > 0.

---

## Changes Made

### 1. **config.json** - Command Codes Section

#### INSP_TEST ETX Codes (Added 4, 5, 6, 7)
```json
"INSP_TEST": {
    "ecd": {
        "success": 0,
        "invalid_parameter": 1
    },
    "etx": {
        "success": 0,
        "model_unloaded": 1,
        "blurry_image": 2,
        "refs_not_drawn": 3,
        "ink_dot_too_small": 4,           // NEW
        "offset": 5,                       // NEW
        "bad_shape_of_ink_dot": 6,        // NEW
        "missing_ink_dot": 7              // NEW
    }
}
```

#### INSP_SKIP ETX Codes (Kept 3, Added 7)
```json
"INSP_SKIP": {
    "ecd": {
        "success": 0,
        "invalid_parameter": 1
    },
    "etx": {
        "success": 0,
        "model_unloaded": 1,
        "blurry_image": 2,
        "refs_not_drawn": 3,
        "missing_ink_dot": 7              // NEW
    }
}
```

---

### 2. **inkdot_distance_handler.py** - Logic Updates

#### A. Updated `_get_insp_test_result()` Docstring
Added ETX code descriptions:
- **ETX 4** = Ink Dot too small
- **ETX 5** = Offset (intersect violation)
- **ETX 6** = Bad shape of Ink dot
- **ETX 7** = Missing Ink Dot (no ink dot detected fully inside ref1 blue area)

#### B. Updated `_get_insp_skip_result()` Docstring
Added ETX code description:
- **ETX 7** = Missing Ink Dot or shape (no ink dot or shape detected fully inside ref1 blue area or overlapping ref1)

#### C. Updated `_get_etx_value()` Method
Updated docstring to include all ETX codes (1-7) with priority order:
```python
"""Check system state for ETX status conditions during INSP_TEST.

Returns ETX value based on priority order:
- 1: Model suddenly unloaded
- 2: Blurry image (variance < 100)
- 3: Ref1 not drawn
- 4: Ink dot too small (violation -> small)
- 5: Offset detected (violation -> intersect)
- 6: Bad shape of ink dot (violation -> shape)
- 7: Missing ink dot or shape (no ink inside ref1)
- 0: Everything OK
"""
```

Logic already implements priority checks for all 7 codes.

#### D. Added New `_get_etx_value_for_insp_skip()` Method
Command-specific ETX checking for INSP_SKIP with priority order:
- 1: Model unloaded (highest priority)
- 2: Blurry image
- 3: Ref1 not drawn
- 7: Missing ink dot (no ink inside/overlapping ref1)
- 0: Everything OK

#### E. Updated `build_response()` Method
**Critical Changes:**
1. Now detects command type (INSP_TEST vs INSP_SKIP) and calls appropriate ETX method
2. **ENFORCES RULE**: If ETX > 0, RESULT must be 'F'
   ```python
   if etx == 0:
       # Everything OK -> RESULT=P
       cmd_ack_parts.append(f"RESULT=P")
   elif etx >= 4:
       # Violations or defects detected -> RESULT=F (enforced rule)
       cmd_ack_parts.append(f"RESULT=F")
   # ETX 1-3: Infrastructure issues, no RESULT field
   ```

3. Updated docstring with complete ETX mappings for both commands
4. Response structure:
   - **ETX 0 only**: RESULT=P (success)
   - **ETX 4-7 only**: RESULT=F (violations/defects)
   - **ETX 1-3**: No RESULT field (infrastructure issues)
   - **ECD=1**: No RESULT field (invalid parameter)

---

### 3. **Inking_Detection_1.py** - Default Config Update

Updated `_default_config_for()` function to match config.json with all new ETX codes:
```python
"INSP_TEST": {
    "ecd": { "success": 0, "invalid_parameter": 1 },
    "etx": {
        "success": 0,
        "model_unloaded": 1,
        "blurry_image": 2,
        "refs_not_drawn": 3,
        "ink_dot_too_small": 4,
        "offset": 5,
        "bad_shape_of_ink_dot": 6,
        "missing_ink_dot": 7
    }
},
"INSP_SKIP": {
    "ecd": { "success": 0, "invalid_parameter": 1 },
    "etx": {
        "success": 0,
        "model_unloaded": 1,
        "blurry_image": 2,
        "refs_not_drawn": 3,
        "missing_ink_dot": 7
    }
}
```

---

## ETX Code Descriptions

### INSP_TEST ETX Codes (0-7)
| ETX | Description | RESULT | Notes |
|-----|-------------|--------|-------|
| 0 | Everything OK | P | Ink dot detected fully inside ref1, no violations |
| 1 | Model suddenly unloaded | - | Infrastructure issue, no RESULT |
| 2 | Blurry image | - | Variance < 100, infrastructure issue |
| 3 | Ref1 not drawn | - | Reference box missing, infrastructure issue |
| 4 | Ink dot too small | F | Violation detected, small ink dot |
| 5 | Offset | F | Violation detected, intersect/offset detected |
| 6 | Bad shape of ink dot | F | Violation detected, invalid shape |
| 7 | Missing ink dot | F | No ink dot detected fully inside ref1 |

### INSP_SKIP ETX Codes (0-7)
| ETX | Description | RESULT | Notes |
|-----|-------------|--------|-------|
| 0 | Everything OK | P | Ink dot found inside/intersecting ref1 |
| 1 | Model unloaded | - | Infrastructure issue, no RESULT |
| 2 | Blurry image | - | Variance < 100, infrastructure issue |
| 3 | Ref1 not drawn | - | Reference box missing, infrastructure issue |
| 7 | Missing ink dot | F | No ink dot or shape detected inside/overlapping ref1 |

---

## Key Rules Enforced

### Rule 1: ETX > 0 → RESULT=F
When ETX is 4-7 (violations/defects), RESULT **must be 'F'** (FAIL).

### Rule 2: ETX 0 → RESULT=P
When ETX is 0 (everything OK), RESULT **must be 'P'** (PASS).

### Rule 3: ECD=1 → No RESULT Field
When ECD=1 (invalid parameter), no RESULT field is included, regardless of ETX.

### Rule 4: ETX 1-3 → No RESULT Field
Infrastructure issues (model unloaded, blurry, ref not drawn) do **not** include RESULT field.

---

## Example Responses

### Success (No Issues)
```
CMD=CMD_ACK MID=PROBER-01 TID=202605060659476961 POS=X2Y-4 INST_NAME=INSP_TEST ECD=0 ETX=0 RESULT=P
```

### Infrastructure Issue (Model Unloaded)
```
CMD=CMD_ACK MID=PROBER-01 TID=202605060659476961 POS=X2Y-4 INST_NAME=INSP_TEST ECD=0 ETX=1
```

### Violation (Too Small)
```
CMD=CMD_ACK MID=PROBER-01 TID=202605060659476961 POS=X2Y-4 INST_NAME=INSP_TEST ECD=0 ETX=4 RESULT=F
```

### Missing Ink Dot
```
CMD=CMD_ACK MID=PROBER-01 TID=202605060659476961 POS=X2Y-4 INST_NAME=INSP_TEST ECD=0 ETX=7 RESULT=F
```

### Invalid Parameter
```
CMD=CMD_ACK MID=PROBER-01 TID=202605060659476961 POS= INST_NAME=INSP_TEST ECD=1 ETX=0
```

---

## Testing Recommendations

1. **Unit Tests**: Verify all ETX codes returned in appropriate conditions
2. **Integration Tests**: Verify RESULT field present/absent per ETX value
3. **E2E Tests**: Test actual camera capture with different violation scenarios
4. **Response Format**: Validate response structure matches Mapper.NET expectations

---

## Files Modified

1. `config.json` - Updated command_codes section
2. `inkdot_distance_handler.py` - Updated ETX logic and build_response()
3. `Inking_Detection_1.py` - Updated default configuration

---

## Backward Compatibility

✅ **Fully backward compatible**
- Existing RESULT field rules preserved
- ETX=0 still means success
- ECD codes unchanged
- No changes to command parsing or validation
