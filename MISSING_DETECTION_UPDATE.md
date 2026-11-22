# Missing Ink Detection Visual Enhancement

## Summary
Updated the inking detection system to clearly display missing ink violations in **RED** with explicit **grayscale coverage percentage** displayed on the ref1 box.

## Changes Made

### 1. Enhanced `_draw_ref1_box()` Method
**File**: `Inking_Detection_1.py` (Lines 4458-4535)

**Key Improvements**:

- **Red Color Box**: When `violation_type == "missing"`, the ref1 box is drawn in **RED (BGR: 0,0,255)**
- **"MISSING" Label**: Clearly displays "MISSING" text at the top of the ref1 box
- **Grayscale Coverage Priority**: For missing violations, coverage percentage is displayed first and prioritized
- **Improved Formatting**: Coverage information formatted as `"MISSING (Coverage XX.X% | ...)"` for clarity

**Behavior**:
```
Before:
  - MISSING (cov 35.2%)

After:
  - MISSING (Coverage 35.2%)
  - Coverage displayed first (priority info)
  - Separator changed from '/' to '|' for readability
  - Conditional display of accuracy (hidden for missing violations to reduce clutter)
```

### 2. Enhanced Logging
**File**: `Inking_Detection_1.py` (Line 4753)

Changed logging level from `debug` to `warning` for missing ink detection:
```
Before:
  logging.debug(f"✅ Frame annotated with ETX=7 (missing - grayscale coverage {gray_coverage:.1f}% < {min_coverage:.1f}%)")

After:
  logging.warning(f"🚨 MISSING INK DETECTED - ETX=7 | Grayscale Coverage: {gray_coverage:.1f}% (BELOW minimum {min_coverage:.1f}%)")
```

### 3. Violation Type Handling

**Missing Ink Detection Flow**:
1. When no violations detected in ref1 box
2. System calculates grayscale coverage inside ref1 box
3. If coverage **below** configured minimum threshold → **ETX=7 (missing_ink)**
4. ref1 box drawn in RED with label: **"MISSING (Coverage XX.X%)"`**

**Coverage Display Rules**:
- For `violation_type == "missing"`: Coverage percentage shown as primary info
- For other violations: Accuracy and size metrics shown instead
- Prevents information overload by contextual display

### 4. Configuration Reference

**Config Settings** (in `config.json`):
```json
{
  "detection": {
    "grayscale_coverage_min_percent": 50.0,
    "grayscale_intensity_min": 0,
    "grayscale_intensity_max": 255
  },
  "etx_codes": {
    "missing_ink": true
  }
}
```

## User Visible Changes

### Video Display
When missing ink is detected:
- **Ref1 box border**: Changes from BLUE → **RED**
- **Label overlay**: Shows **"MISSING (Coverage 35.2%)"** in white text on red background
- **Logging**: Console displays warning with 🚨 emoji
- **Frame annotation**: Shows real-time grayscale coverage percentage

### Example Scenarios

**Scenario 1: Insufficient Coverage (Below 50%)**
```
REF1 Box: RED border
Label: "MISSING (Coverage 35.2%)"
Action: Frame paused, violation logged
```

**Scenario 2: Adequate Coverage (Above 50%)**
```
REF1 Box: BLUE border (normal)
Label: None (no violation)
Action: Detection continues
```

**Scenario 3: Multiple Violations**
```
REF1 Box: RED border
Label: "MISSING (Coverage 28.5%)"  ← Missing ink with coverage
Note: Other violation types display differently
```

## Testing Recommendations

1. **Manual Test**: Run application with low grayscale coverage image
   - Verify ref1 box turns RED
   - Confirm "MISSING" label appears
   - Check coverage percentage displays correctly

2. **Threshold Test**: Adjust `grayscale_coverage_min_percent` in UI
   - Test above/below threshold transitions
   - Verify frame pauses on missing detection

3. **ETX Code Disable Test**: Disable `missing_ink` in config
   - Verify missing violations are ignored
   - Ensure detection continues despite low coverage

## Technical Details

### Violation Type Priority
1. Detection violations: `small`, `shape`, `intersect`
2. Coverage violations: `missing` (ETX=7)

### Display Priority
For missing violations:
1. **Coverage %** (inserted at index 0)
2. **Size %** (if small detection)
3. **Accuracy %** (hidden for missing to reduce clutter)

### Color Scheme
- **Blue (BGR: 255,0,0)**: Normal ref1 box
- **Red (BGR: 0,0,255)**: Violation detected (all types including missing)
- **White (BGR: 255,255,255)**: Label text on red background

## Files Modified
- `Inking_Detection_1.py`
  - Method: `_draw_ref1_box()` (Enhanced)
  - Logging: ETX=7 detection (Enhanced)

## Backward Compatibility
✅ All changes are backward compatible:
- Existing violation types unaffected
- New formatting only applies when coverage data present
- Graceful fallback if coverage not available
