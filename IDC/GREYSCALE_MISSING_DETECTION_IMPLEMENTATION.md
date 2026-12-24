# Greyscale Missing Ink Detection Implementation

## Overview
This document describes the comprehensive greyscale-based missing ink detection system implemented for both IDI and Die Count modes.

---

## Part A: IDI Mode - Greyscale Detection Controls

### UI Controls Added (Detection Control Panel)
Located in the Detection Control panel under "--- Greyscale Detection (IDI Mode) ---"

1. **Greyscale Intensity Range Slider** (0% to 100%)
   - **0%** = White (brightest areas)
   - **100%** = Black (darkest areas)  
   - **50%** = Mid-grey (default)
   - Label updates dynamically to show selected intensity
   - Handler: `_on_greyscale_intensity_changed()`

2. **Greyscale Coverage Threshold** (Spinner: 0-100%)
   - Default: 30%
   - If coverage ≤ this %, the cell/ref box is marked as **FAIL**
   - Represents minimum acceptable ink coverage

3. **"Detect 'Missing' (Greyscale)" Checkbox**
   - Enable/disable greyscale-based missing ink detection
   - Only visible in IDI mode
   - When checked: Greyscale analysis runs on INSP_TEST/INSP_SKIP commands

### Detection Logic

**Function:** `detect_greyscale_missing(frame_gray, ref1_box, target_intensity, coverage_threshold)`

- Analyzes the reference box area for pixels matching target greyscale intensity
- Applies ±20 pixel tolerance around target value for robustness
- Calculates coverage percentage: (matching_pixels / total_pixels) × 100%
- Returns: (is_missing: bool, coverage_percentage: float)

**Processing Flow:**
1. Capture frame from camera or cache
2. Convert to grayscale
3. Extract region-of-interest (ROI) within Ref1 box
4. Count pixels within tolerance range around target intensity
5. Compare coverage against threshold
6. If coverage ≤ threshold → **is_missing = True** → **ETX=7** (FAIL)

### Response to INSP_TEST / INSP_SKIP

When missing ink is detected (ETX=7):

1. **Response to Mapper.NET:**
   ```
   CMD=CMD_ACK MID=<machine_id> TID=<transaction_id> POS=<pos> 
   INST_NAME=INSP_TEST ECD=0 ETX=7 RESULT=F
   ```
   - **ETX=7**: Missing ink detected
   - **RESULT=F**: FAIL (inspection failed)

2. **Visual Feedback:**
   - **Ref box turns RED** with state text: `{missing and coverage%}`
   - Example: `Missing, 15%` (15% coverage with 30% threshold)

3. **Image Saving & Display:**
   - Save violation frame to session folder: `session_folder/bad_inking/`
   - Show popup with annotated image
   - Display thumbnail in inspection results
   - Thumbnail label: `{Missing, coverage%}`

4. **Detection Pause:**
   - Model unloaded to free GPU memory
   - Show "Continue" button with 2-second countdown
   - User clicks Continue → restart detection

---

## Part B: Die Count Mode - Per-Grid-Cell Greyscale Detection

### Mode-Specific Behavior

In Die Count mode, greyscale detection is applied to **each grid cell independently** instead of a single ref box.

### Detection Logic

**Function:** `detect_greyscale_missing_in_cells(frame_gray, grid_cells, target_intensity, coverage_threshold)`

- Analyzes each grid cell separately
- Returns dictionary: `{cell_index: (is_missing: bool, coverage: float)}`
- Same intensity matching and tolerance logic as IDI mode

### Visual Feedback - Grid Cell Coloring

**Grid Drawing with Failure Highlighting:**
- **PASS cells** (coverage > threshold): Blue outline (standard color)
- **FAIL cells** (coverage ≤ threshold): **RED outline** (thicker, 2px)
- Red cells indicate missing ink detection failure in that grid area

### Response Behavior

Unlike IDI mode:
- **No popup image** displayed
- **No pause/cooldown** (no Continue button)
- Grid continues to update in real-time
- Failed cells highlighted in red

### Image Saving & Thumbnails

When missing detected in Die Count:
- Save frames showing failed grid cells
- Thumbnail label shows: `{Missing, coverage%}` for each failed cell
- No ETX=7 response sent (Die Count doesn't use inspection commands)

### UI Control Visibility

**IDI Mode:** All greyscale controls shown
- Intensity slider
- Coverage threshold spinner
- Missing detection checkbox

**Die Count Mode:** Greyscale controls shown BUT not used for inspection commands
- Controls visible to allow operator configuration
- When grid cells checked: Failed cells highlighted in red
- No INSP_TEST/INSP_SKIP integration (Die Count is visual-only)

---

## Control Visibility Management

Function: `_update_controls_for_mode(mode: str)`

**IDI Mode:**
- Show greyscale detection controls
- Show all model-related controls
- Show bad inking cooldown

**Die Count Mode:**
- Show greyscale detection controls (for visual grid analysis)
- Hide model-related controls (confidence, shape detection, etc.)
- Hide bad inking cooldown
- Hide inkdot position selector

---

## Configuration Storage

Greyscale parameters are set via UI controls and NOT persisted to config.json by default:
- Intensity slider: Stored in UI state only
- Coverage threshold: Stored in UI state only
- Missing detection: Stored in UI state only

These can be added to persistent config if needed for future enhancement.

---

## Event Handlers

1. **`_on_greyscale_intensity_changed(value)`**
   - Updates label with human-readable intensity description
   - Called when user drags intensity slider

2. **`_on_duplicate_insp_changed()` REMOVED**
   - Previous duplicate suppression logic removed
   - Duplicate suppression feature disabled

---

## Return Data Structure

Detection worker returns:
```python
{
    'detections': [...],      # YOLO detections
    'violations': {...},      # Shape/intersect/small violations
    'frame': frame,           # Annotated frame
    'missing': bool,          # IDI: Is greyscale missing detected
    'gray_coverage': float,   # IDI: Coverage percentage
    'die_count_greyscale': {} # Die Count: Per-cell results
}
```

---

## ETX Codes

**IDI Mode with Greyscale:**
- **ETX=4**: Small ink dot violation
- **ETX=5**: Intersect/offset violation
- **ETX=6**: Shape violation
- **ETX=7**: Missing ink (greyscale coverage below threshold) ← NEW

**Die Count Mode:**
- Visual only (no ETX codes)
- Failed grid cells highlighted in red

---

## Testing Checklist

- [ ] Greyscale intensity slider updates label correctly
- [ ] Coverage threshold accepts 0-100% range
- [ ] Missing detection checkbox enables/disables feature
- [ ] IDI mode shows greyscale controls
- [ ] Die Count mode shows greyscale controls but doesn't use for commands
- [ ] Ref box turns red when ETX=7 triggered
- [ ] Popup shows with coverage % label
- [ ] Die Count grid cells turn red for failures
- [ ] Images saved to session folder
- [ ] Thumbnails show coverage % labels
- [ ] Mapper.NET receives ETX=7, RESULT=F correctly

---

## Files Modified

1. **Inking_Detection_1.py**
   - Added UI controls for greyscale detection
   - Added `detect_greyscale_missing()` function
   - Added `detect_greyscale_missing_in_cells()` function  
   - Integrated greyscale detection into worker thread
   - Modified grid drawing to highlight failed cells
   - Updated `_update_controls_for_mode()` for control visibility
   - Added `_on_greyscale_intensity_changed()` handler

2. **inkdot_distance_handler.py**
   - (Integration pending) Need to handle ETX=7 in INSP_TEST/INSP_SKIP responses
   - (Integration pending) Forward greyscale coverage to Mapper.NET response

---

## Future Enhancements

1. Persist greyscale settings to config.json
2. Add separate thresholds per mask set
3. Integrate with statistical analysis for adaptive thresholds
4. Add visualization of greyscale intensity heatmap overlay
5. Export greyscale statistics to log files for analysis
