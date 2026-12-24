# ETX Codes Implementation - Updated May 28, 2026

## Overview
Complete implementation of ETX codes 3-7 for INSP_TEST and ETX 7 for INSP_SKIP, with enforced RESULT=F rule when ETX > 0.

---

## INSP_TEST ETX Codes (0-7)

| ETX | Code Name | Description | RESULT | Infrastructure Issue |
|-----|-----------|-------------|--------|----------------------|
| 0 | success | Everything OK, ink fully inside ref1 | P | No |
| 1 | model_unloaded | Model detector suddenly unloaded | - | Yes |
| 2 | blurry_image | Image blur < 100 variance threshold | - | Yes |
| 3 | refs_not_drawn | Reference box not drawn | - | Yes |
| 4 | ink_dot_too_small | **Ink dot too small** violation | F | No |
| 5 | offset | **Offset** / intersect violation | F | No |
| 6 | bad_shape_of_ink_dot | **Bad shape** of ink dot violation | F | No |
| 7 | missing_ink_dot | **Missing ink dot** - no ink fully inside ref1 | F | No |

---

## INSP_SKIP ETX Codes (0-7)

| ETX | Code Name | Description | RESULT | Infrastructure Issue |
|-----|-----------|-------------|--------|----------------------|
| 0 | success | Everything OK, ink found in/overlapping ref1 | P | No |
| 1 | model_unloaded | Model detector suddenly unloaded | - | Yes |
| 2 | blurry_image | Image blur < 100 variance threshold | - | Yes |
| 3 | refs_not_drawn | Reference box not drawn | - | Yes |
| 7 | missing_ink_dot | **Missing ink dot** - no ink in/overlapping ref1 | F | No |

---

## Critical Rules

### ✅ Rule 1: ETX > 0 → RESULT=F
When ETX code indicates a violation or defect (4, 5, 6, 7), the RESULT field **MUST** be 'F' (FAIL).

**Code Implementation:**
```python
if etx == 0:
    cmd_ack_parts.append(f"RESULT=P")
elif etx >= 4:
    cmd_ack_parts.append(f"RESULT=F")  # ENFORCED
# ETX 1-3: No RESULT field
```

### ✅ Rule 2: ETX 1-3 → No RESULT Field
Infrastructure issues do **not** include RESULT field in response.

**Code Implementation:**
```python
# ETX 1-3: Infrastructure issues, no RESULT field
# Only ETX=0 (success) or ETX>=4 (violations) include RESULT
```

### ✅ Rule 3: ECD=1 → No RESULT Field
When ECD=1 (invalid parameter), no RESULT field regardless of ETX.

**Code Implementation:**
```python
elif error_code == self.ECD_INVALID_PARAMETER:
    # For ECD=1, ETX must be 0, no RESULT field
    cmd_ack_parts.extend([
        f"ECD={error_code}",
        f"ETX={etx}"
    ])
```

---

## Priority Order for ETX Determination

### INSP_TEST Priority (Highest to Lowest)
1. **Priority 1**: Model unloaded → ETX=1
2. **Priority 2**: Blurry image → ETX=2
3. **Priority 3**: Ref1 not drawn → ETX=3
4. **Priority 4**: Ink too small → ETX=4
5. **Priority 5**: Offset detected → ETX=5
6. **Priority 6**: Bad shape → ETX=6
7. **Priority 7**: Missing ink dot → ETX=7
8. **Default**: Everything OK → ETX=0

### INSP_SKIP Priority (Highest to Lowest)
1. **Priority 1**: Model unloaded → ETX=1
2. **Priority 2**: Blurry image → ETX=2
3. **Priority 3**: Ref1 not drawn → ETX=3
4. **Priority 4**: Missing ink → ETX=7
5. **Default**: Everything OK → ETX=0

---

## Response Examples

### INSP_TEST Success (ETX=0, RESULT=P)
```
CMD=CMD_ACK MID=PROBER-01 TID=202605060659476961 POS=X2Y-4 INST_NAME=INSP_TEST ECD=0 ETX=0 RESULT=P
```

### INSP_TEST Too Small (ETX=4, RESULT=F)
```
CMD=CMD_ACK MID=PROBER-01 TID=202605060659476961 POS=X2Y-4 INST_NAME=INSP_TEST ECD=0 ETX=4 RESULT=F
```

### INSP_TEST Offset (ETX=5, RESULT=F)
```
CMD=CMD_ACK MID=PROBER-01 TID=202605060659476961 POS=X2Y-4 INST_NAME=INSP_TEST ECD=0 ETX=5 RESULT=F
```

### INSP_TEST Bad Shape (ETX=6, RESULT=F)
```
CMD=CMD_ACK MID=PROBER-01 TID=202605060659476961 POS=X2Y-4 INST_NAME=INSP_TEST ECD=0 ETX=6 RESULT=F
```

### INSP_TEST Missing Ink (ETX=7, RESULT=F)
```
CMD=CMD_ACK MID=PROBER-01 TID=202605060659476961 POS=X2Y-4 INST_NAME=INSP_TEST ECD=0 ETX=7 RESULT=F
```

### INSP_TEST Model Unloaded (ETX=1, No RESULT)
```
CMD=CMD_ACK MID=PROBER-01 TID=202605060659476961 POS=X2Y-4 INST_NAME=INSP_TEST ECD=0 ETX=1
```

### INSP_TEST Blurry (ETX=2, No RESULT)
```
CMD=CMD_ACK MID=PROBER-01 TID=202605060659476961 POS=X2Y-4 INST_NAME=INSP_TEST ECD=0 ETX=2
```

### INSP_TEST Ref1 Not Drawn (ETX=3, No RESULT)
```
CMD=CMD_ACK MID=PROBER-01 TID=202605060659476961 POS=X2Y-4 INST_NAME=INSP_TEST ECD=0 ETX=3
```

### INSP_SKIP Success (ETX=0, RESULT=P)
```
CMD=CMD_ACK MID=PROBER-01 TID=202605060659476961 POS=X2Y-4 INST_NAME=INSP_SKIP ECD=0 ETX=0 RESULT=P
```

### INSP_SKIP Missing Ink (ETX=7, RESULT=F)
```
CMD=CMD_ACK MID=PROBER-01 TID=202605060659476961 POS=X2Y-4 INST_NAME=INSP_SKIP ECD=0 ETX=7 RESULT=F
```

### Invalid POS (ECD=1, ETX=0, No RESULT)
```
CMD=CMD_ACK MID=PROBER-01 TID=202605060659476961 POS= INST_NAME=INSP_TEST ECD=1 ETX=0
```

---

## Files Modified

### 1. config.json
**Section**: `command_codes`

**INSP_TEST Changes:**
- Added: `"ink_dot_too_small": 4`
- Added: `"offset": 5`
- Added: `"bad_shape_of_ink_dot": 6`
- Added: `"missing_ink_dot": 7`

**INSP_SKIP Changes:**
- Added: `"missing_ink_dot": 7`

### 2. inkdot_distance_handler.py
**Functions Updated:**
- `_get_insp_test_result()` - Added ETX descriptions in docstring
- `_get_insp_skip_result()` - Added ETX description in docstring
- `_get_etx_value()` - Updated to handle all 7 ETX codes with priority
- `_get_etx_value_for_insp_skip()` - **NEW** method for INSP_SKIP-specific ETX logic
- `build_response()` - **UPDATED** to:
  - Detect command type and call appropriate ETX method
  - Enforce RESULT=F when ETX ≥ 4
  - Enforce RESULT=P when ETX = 0
  - Omit RESULT field for ETX ∈ [1,2,3]
  - Omit RESULT field for ECD=1

### 3. Inking_Detection_1.py
**Function**: `_default_config_for()`

**Changes:**
- Updated INSP_TEST etx mapping with codes 4, 5, 6, 7
- Updated INSP_SKIP etx mapping with code 7

---

## How ETX is Determined

### _get_etx_value() - INSP_TEST Flow

```
1. Is detector unloaded?
   ✓ YES → Return ETX=1
   
2. Is image blurry?
   ✓ YES → Return ETX=2
   
3. Is Ref1 not drawn?
   ✓ YES → Return ETX=3
   
4. Capture frame and check violations:
   
   a. Is there a "small" violation?
      ✓ YES → Return ETX=4
      
   b. Is there an "intersect" violation?
      ✓ YES → Return ETX=5
      
   c. Is there a "shapes" violation?
      ✓ YES → Return ETX=6
   
5. Are there ink dots?
   ✓ NO → Return ETX=7
   
6. Is any ink dot fully inside ref1?
   ✓ NO → Return ETX=7
   
7. Everything OK
   ✓ Return ETX=0
```

### _get_etx_value_for_insp_skip() - INSP_SKIP Flow

```
1. Is detector unloaded?
   ✓ YES → Return ETX=1
   
2. Is image blurry?
   ✓ YES → Return ETX=2
   
3. Is Ref1 not drawn?
   ✓ YES → Return ETX=3
   
4. Capture frame and check for ink:
   
   a. Are there ink dots?
      ✓ NO → Return ETX=7
      
   b. Is any ink dot fully inside ref1?
      ✓ YES → Return ETX=0
      
   c. Is any ink dot intersecting ref1?
      ✓ YES → Return ETX=0
      
5. No ink in/overlapping ref1
   ✓ Return ETX=7
```

---

## Testing Verification

All files compile without syntax errors:
- ✅ `inkdot_distance_handler.py` - No syntax errors
- ✅ `Inking_Detection_1.py` - No syntax errors
- ✅ `config.json` - Valid JSON structure

---

## Deployment Notes

1. **No database changes required**
2. **No API breaking changes** - Response fields remain backward compatible
3. **Config file must be present** or default config from Inking_Detection_1.py will be used
4. **Test with Mapper.NET** to verify response parsing
5. **Verify RESULT field** presence/absence in all scenarios

---

## Support

For questions about ETX codes or implementation:
1. Check this document first
2. Refer to config.json for current mappings
3. Review inkdot_distance_handler.py methods for logic flow
4. Check test files (test_insp_test_etx.py, test_etx_codes.py) for examples
