# Grayscale Coverage Update Summary

**Date**: June 16, 2026  
**Changes**: Removed period_of_inspection logic, implemented grayscale coverage detection for ETX=7

---

## Overview
This update replaces the **period_of_inspection** time-based logic with **grayscale coverage percentage** detection. When no ink violations are detected, ETX=7 is now triggered based on grayscale coverage levels inside the reference box (Ref1) rather than time.

---

## Changes Made

### 1. Removed Period of Inspection Logic

#### Configuration Changes
- **Removed** from default config (line ~389): `"period_of_inspection": 2.0`
- **Added** to default config: 
  - `"grayscale_coverage_min_percent": 50.0`
  - `"grayscale_coverage_max_percent": 100.0`

#### UI Control Changes  
- **Removed** from Detection Control panel:
  - `self.period_spin` widget (QDoubleSpinBox)
  - Form row: `"Period of inspection (s)"`
  - Signal connection to `_on_period_changed()`

- **Replaced with** Grayscale Coverage controls:
  - `self.gray_coverage_min_spin` (0-100%, default 50%)
  - `self.gray_coverage_max_spin` (0-100%, default 100%)
  - Form rows for both controls
  - Signal connections to `_on_gray_coverage_changed()`

#### Method Changes
- **Removed**: `_on_period_changed()` method (lines ~3752-3768)
- **Added**: `_on_gray_coverage_changed()` method
  - Updates `config['detection']['grayscale_coverage_min_percent']`
  - Updates `config['detection']['grayscale_coverage_max_percent']`
  - Persists changes to `config.json`
  - Logs updates at INFO level

---

### 2. Added Grayscale Coverage Detection

#### New Method: `_calculate_grayscale_coverage_in_ref1()`
Location: Lines ~4754-4803 (before `save_inspection_image()`)

**Purpose**: Calculate percentage of grayscale (non-white) pixels inside Ref1 box

**Algorithm**:
1. Extracts the region inside Ref1 box
2. Converts to grayscale if image is BGR
3. Counts pixels with value < 255 (non-white)
4. Returns percentage: `(non_white_pixels / total_pixels) * 100`

**Parameters**:
- `frame`: Input image (BGR or grayscale)

**Returns**:
- `float`: Percentage (0-100) of grayscale coverage, or 0 if Ref1 not set

**Example**:
```
- If Ref1 area has 1000 pixels
- 600 pixels are non-white (grayscale/black)
- Coverage = (600/1000) * 100 = 60%
```

---

### 3. Updated ETX=7 Logic

#### Previous Logic (Period-Based)
```
IF (missing_ink_enabled) AND (no ink dots detected inside ref1):
    ETX = 7 (Missing)
```

#### New Logic (Grayscale Coverage-Based)
```
IF (missing_ink_enabled) AND (ref1_box is set):
    grayscale_coverage = _calculate_grayscale_coverage_in_ref1(frame)
    min_threshold = config['detection']['grayscale_coverage_min_percent']
    
    IF (grayscale_coverage < min_threshold):
        ETX = 7 (Missing / Insufficient Coverage)
    ELSE:
        ETX = 0 (Pass)
```

**Location**: Lines ~4645-4682

**Key Changes**:
- Replaced `_check_ink_inside_ref1()` call with `_calculate_grayscale_coverage_in_ref1()`
- ETX=7 now triggered when coverage % is **BELOW** minimum threshold
- Includes both min and max thresholds in config (max reserved for future use)
- Updated debug logging to show actual coverage percentages

**Example Scenarios**:
```
Scenario 1: Min Threshold = 50%
- Grayscale coverage = 45% → ETX=7 (FAIL) ✓
- Grayscale coverage = 50% → ETX=0 (PASS) ✓
- Grayscale coverage = 75% → ETX=0 (PASS) ✓

Scenario 2: Min Threshold = 30%
- Grayscale coverage = 20% → ETX=7 (FAIL) ✓
- Grayscale coverage = 30% → ETX=0 (PASS) ✓
```

---

## Configuration Update (config.json)

### Before
```json
{
  "detection": {
    "iou_nms_threshold": 0.10,
    "blur_variance_threshold": 0,
    "period_of_inspection": 2.0,
    "ignore_shape_violations_by_control_map": {...}
  }
}
```

### After
```json
{
  "detection": {
    "iou_nms_threshold": 0.10,
    "blur_variance_threshold": 0,
    "grayscale_coverage_min_percent": 50.0,
    "grayscale_coverage_max_percent": 100.0,
    "ignore_shape_violations_by_control_map": {...}
  }
}
```

---

## UI Changes

### Detection Control Panel
**Removed Section**:
- Period of inspection (s) [spinner: 0.1-30.0s]

**Added Section** (after Blur controls):
- Grayscale Coverage Min (%) [spinner: 0-100%, default 50%]
- Grayscale Coverage Max (%) [spinner: 0-100%, default 100%]

**Both controls**:
- Real-time update to config.json
- Connected to `_on_gray_coverage_changed()` handler
- Support mouse/keyboard input for precision adjustments

---

## Backward Compatibility

- Existing `config.json` files will auto-populate new grayscale settings with defaults
- Period of inspection is completely removed (no fallback needed)
- Missing/old config values default to: min=50%, max=100%

---

## Testing Checklist

- [ ] UI loads with Grayscale Coverage Min/Max controls visible
- [ ] Controls accept values 0-100 with 0.1 precision
- [ ] Changing values persists to config.json immediately
- [ ] Frame capture calculates grayscale coverage correctly
- [ ] ETX=7 triggers when coverage < min_threshold
- [ ] ETX=0 triggers when coverage >= min_threshold
- [ ] Log messages show actual coverage percentages
- [ ] Ref1 not set → no grayscale check performed (ETX=0)
- [ ] Missing ink checkbox enable/disable still works

---

## Known Behaviors

1. **Ref1 Must Be Drawn**: Grayscale coverage check requires Ref1 box. If not set, detection skips grayscale check and returns PASS (ETX=0).

2. **White vs Grayscale**: Algorithm considers ANY pixel with value < 255 as "grayscale coverage". Pure white areas contribute 0% to coverage.

3. **Dynamic Adjustment**: Users can adjust min/max thresholds on-the-fly; changes take effect immediately on next frame analysis.

4. **Logging**: Debug logs include coverage percentages for each inspection frame for troubleshooting.

---

## Response Format

With these changes, when grayscale coverage is insufficient:
- **ETX**: 7
- **RESULT**: F (Fail)
- **Reason**: Grayscale coverage {coverage_percent}% is below minimum threshold {min_threshold}%

