# Reference Drawing Dialog Fix Summary

## Date: June 17, 2026

### Issues Fixed

#### 1. **Thread-Safety Error**: "Cannot create children for a parent that is in a different thread"
   - **Root Cause**: Nested `show_ref_dialog()` function was creating `ReferenceDrawingDialog` inside the connection server's processing thread instead of the main GUI thread.
   - **Symptoms**: QObject thread safety warnings during INKDOT_DISTANCE command processing
   - **Fix**: Removed the nested function entirely; now uses only the `@QtCore.pyqtSlot()` method `show_ref_dialog()` which is guaranteed to run on the main thread when invoked via `QMetaObject.invokeMethod(..., Qt.QueuedConnection)`

#### 2. **Dialog Disappearing After Drawing**
   - **Root Cause**: Dialog was being destroyed (via `.accept()`, `.hide()`, `.close()`, `.deleteLater()`) immediately after the user clicked OK
   - **Fix**: Changed `on_accept()` to keep the dialog persistent and visible until END_LOT command is received
   - **Behavior**: 
     - OK button disabled and renamed to "Reference Active"
     - Status label added: "Reference drawing active — will persist until END_LOT"
     - Dialog remains on screen for operator reference

#### 3. **Dialog Cleanup on END_LOT**
   - **Fix**: `EndLotCommand._clear_session()` now properly closes and destroys any pending reference-drawing dialog
   - **Behavior**: When END_LOT is received, the persistent dialog is finally closed

### Code Changes

#### File: `Inking_Detection_1.py`

**Change 1: Removed nested function in `_process_start_inkdot_distance()`**
- Deleted local `show_ref_dialog()` function (lines 2185–2200)
- Now directly calls the slot method via `QMetaObject.invokeMethod()`
- Ensures dialog is created on main thread only

**Change 2: Updated `ReferenceDrawingDialog.on_accept()`**
- Keeps dialog visible instead of closing it
- Updates OK button state to "Reference Active" (disabled)
- Adds status label informing operator of persistence
- Sets `_persistent = True` flag

**Change 3: Enhanced `show_ref_dialog()` slot method**
- Improved logging with thread confirmation
- Better exception handling with `exc_info=True`
- Docstring updated to explain thread-safety guarantees

#### File: `inkdot_distance_handler.py`

**Change: Updated `EndLotCommand._clear_session()`**
- Added code to close and cleanup pending reference-drawing dialog
- Properly destroys dialog when END_LOT is processed
- Prevents orphaned QObjects

### IDI Mode Workflow (INKDOT_DISTANCE)

```
1. INKDOT_DISTANCE command received
   ↓
2. show_ref_dialog() slot invoked on main thread (via QMetaObject.invokeMethod)
   ↓
3. ReferenceDrawingDialog appears with:
   - Instructions: "Draw Ref1 on the video for detection"
   - Inkdot Position Result: Dropdown (0, 1, 2) [IDI mode only, not Die Count]
   - OK button (enabled)
   ↓
4. User draws Ref1 on video, clicks OK
   ↓
5. Dialog persists with:
   - OK button disabled, label changed to "Reference Active"
   - Status: "Reference drawing active — will persist until END_LOT"
   ↓
6. Model loads, INKDOT_DISTANCE response sent (ECD=0)
   ↓
7. Dialog remains visible for reference
   ↓
8. END_LOT command received → Dialog finally closed and destroyed
```

### Testing Checklist

- [x] Syntax verification (Python compilation)
- [ ] Run INKDOT_DISTANCE command → verify dialog appears on main thread (no QObject errors)
- [ ] Draw Ref1 → click OK → verify dialog persists with status label
- [ ] Verify Inkdot Position dropdown visible in IDI mode
- [ ] Run END_LOT → verify dialog properly cleaned up
- [ ] Verify no leftover QObject threads or orphaned dialogs

### Related Configuration

- `config.json`: Inspection mode settings control whether Die Count mode is active
- IDI mode shows Inkdot Position selector; Die Count mode hides it (uses default 0)

### Future Improvements

- Consider adding a "Close" button option for operator-initiated dialog closure (optional override)
- Add persistent state logging (timestamp, user action, dialog lifecycle)
- Enhance logging for operator debugging (when did ref persist, when was END_LOT received)
