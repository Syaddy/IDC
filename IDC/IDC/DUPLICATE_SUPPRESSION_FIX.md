# Duplicate INSP Command Suppression Fix

## Problem
When the "Suppress duplicate INSP (auto PASS second)" option was enabled, duplicate INSP_TEST commands were being auto-passed (returning RESULT=P) correctly. However, violation warnings (e.g., "🚨 MISSING INK DETECTED") were still being logged for duplicate commands because:

1. The duplicate suppression check in `inkdot_distance_handler.py` correctly returns auto-PASS before running detection
2. BUT the video processing thread in `Inking_Detection_1.py` continues to run `capture_and_test_frame()` independently
3. This causes violation logs to appear even though the inspection result was already suppressed

### Example Log Issue:
```
17:16:41 - First INSP_TEST command → MISSING INK detected → RESULT=F ✅
17:16:42 - Second INSP_TEST command (same signature) → suppressed, auto-PASS ✅
17:16:42,186 - ⚠️ MISSING INK warning logged (from video thread) ❌
17:16:42,200 - Response sent: RESULT=P ✅
```

## Solution
Added a flag `_is_duplicate_inspection` to suppress violation warning logs when processing duplicate commands:

### Changes Made:

#### 1. **Inking_Detection_1.py** - Add tracking flag to MainWindow.__init__
- Line ~3318: Added `self._is_duplicate_inspection = False` flag
- Purpose: Track when current inspection is a duplicate (suppressed) command

#### 2. **inkdot_distance_handler.py** - Set flag when suppressing duplicates
- Line ~1087: When suppressing duplicate, set `self.main_window._is_duplicate_inspection = True`
- Line ~1094: When processing new (non-duplicate) command, reset flag to `False`
- Purpose: Signal to video thread that violation logs should be suppressed

#### 3. **Inking_Detection_1.py** - Suppress violation logs for duplicates
- Line ~5086: Check `self._is_duplicate_inspection` flag before logging MISSING INK warning
- If flag is True, downgrade log to DEBUG level only (not WARNING)
- Purpose: Prevent violation warnings from appearing in logs for duplicate inspections

## Expected Behavior After Fix

**First INSP_TEST command (X2Y-4, TID=...)**:
```
✅ MISSING INK DETECTED - ETX=7 | Grayscale Coverage: 0.0%  [WARNING - logged]
✅ Response: CMD_ACK ... RESULT=F
```

**Second INSP_TEST command (same signature - SUPPRESSED)**:
```
✅ 🔄 SUPPRESS DUPLICATE: Same INSP_TEST command detected → auto-PASS
✅ [DUPLICATE] MISSING INK (suppressed log): 0.0% < 50.0%  [DEBUG - not shown in logs]
✅ Response: CMD_ACK ... RESULT=P
```

**Third INSP_TEST command (if same signature - SUPPRESSED)**:
```
✅ 🔄 SUPPRESS DUPLICATE: Same INSP_TEST command detected → auto-PASS
✅ [DUPLICATE] MISSING INK (suppressed log): 0.0% < 50.0%  [DEBUG - not shown in logs]
✅ Response: CMD_ACK ... RESULT=P
```

## Key Implementation Details

1. **Flag Initialization**: `_is_duplicate_inspection = False` at MainWindow startup
2. **Set on Duplicate**: Set to `True` immediately when suppressing duplicate in `handle_command()`
3. **Reset on New Command**: Set to `False` when processing a new (non-duplicate) command
4. **Violation Logging Check**: Before logging violation warning, check `if not self._is_duplicate_inspection`
5. **Thread Safety**: Both threads access same flag; uses simple boolean which is atomic in Python

## Testing Verification
- Send first INSP_TEST command → violation warning logged ✅
- Send second INSP_TEST command (duplicate) → auto-PASS, no violation warning ✅
- Send third INSP_TEST command (duplicate) → auto-PASS, no violation warning ✅
- Send different INSP_TEST command (new) → violation warning logged ✅

## Files Modified
- `Inking_Detection_1.py` - Added flag initialization and violation log suppression
- `inkdot_distance_handler.py` - Flag management on duplicate/new command detection
