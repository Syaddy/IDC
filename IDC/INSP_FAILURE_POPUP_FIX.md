## ✅ FIX: INSP_TEST/INSP_SKIP Failure Popup & Save - Even Without START_WAFER

### Problem
When INSP_TEST or INSP_SKIP returned `RESULT=F` (e.g., ETX=7 missing ink), the failure handler would **skip** showing popup and saving the image because:
- `session_info` was `None` (no START_WAFER was sent)
- Check failed: `if not self.session_info or not self.session_info.get("wafer_folder"): return`

### Solution
Modified `_handle_inspection_failure()` in [Inking_Detection_1.py](Inking_Detection_1.py#L3025) to:
1. **Detect** when `session_info` is missing
2. **Auto-create** a default inspection session folder: `YOLO_snapshots/INSP_{timestamp}/`
3. **Initialize** `session_info` with temporary values
4. **Proceed** with popup display and image save (as normal)

### Code Changes

**File:** [Inking_Detection_1.py](Inking_Detection_1.py#L3025-L3075)

**Before:**
```python
if not self.session_info or not self.session_info.get("wafer_folder"):
    logging.warning(f"⚠️ Cannot handle {inst_name} failure: session wafer folder unavailable")
    return  # ← EXIT: NO POPUP, NO SAVE
```

**After:**
```python
# ✅ NEW: Auto-initialize session if missing
if not self.session_info or not self.session_info.get("wafer_folder"):
    logging.info(f"⚠️ No active wafer session. Creating default inspection session for {inst_name}...")
    
    # Create temporary inspection folder
    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    default_folder = os.path.join(utils.YOLO_SNAPSHOTS_ROOT, f"INSP_{timestamp}")
    
    try:
        os.makedirs(default_folder, exist_ok=True)
        logging.info(f"✅ Created default inspection folder: {default_folder}")
    except Exception as e:
        logging.warning(f"⚠️ Failed to create default folder: {e}")
        return
    
    # Initialize session_info with default structure
    self.session_info = {
        "wafer_folder": default_folder,
        "device_name": "INSP_TEMP",
        "lot_name": f"INSP_{timestamp}",
        "wafer_id": f"INSP_{timestamp}",
    }
    logging.info(f"✅ Initialized temporary session_info: {self.session_info}")

# ✅ NOW PROCEED WITH POPUP & SAVE (as normal)
```

### Results

| Scenario | Before Fix | After Fix |
|----------|-----------|-----------|
| **No START_WAFER + INSP_TEST RESULT=F** | ❌ No popup, no save | ✅ Popup shown, image saved |
| **No START_WAFER + INSP_SKIP RESULT=F** | ❌ No popup, no save | ✅ Popup shown, image saved |
| **With START_WAFER + INSP_TEST RESULT=F** | ✅ Works (unchanged) | ✅ Works (unchanged) |
| **With START_WAFER + INSP_SKIP RESULT=F** | ✅ Works (unchanged) | ✅ Works (unchanged) |

### Folder Structure

Images are now saved to:
```
YOLO_snapshots/
├── INSP_20260610_104647/          ← Temp session (auto-created if no START_WAFER)
│   ├── active_die/
│   │   ├── X2Y-4.png              ← INSP_TEST failures
│   │   └── X3Y5.png
│   └── non_active_die/
│       ├── X2Y-4.png              ← INSP_SKIP failures
│       └── X3Y5.png
│
├── DEVICE_NAME/LOT_NAME/WAFER_ID/   ← Normal session (if START_WAFER sent)
│   ├── active_die/
│   └── non_active_die/
```

### Testing

Test script created: [test_insp_failure_popup_fix.py](test_insp_failure_popup_fix.py)
```bash
py test_insp_failure_popup_fix.py
```
Result: ✅ PASSED

### Next Steps

1. **Restart** Inking_Detection_1.py
2. **Send INSP_TEST or INSP_SKIP** command (no START_WAFER needed)
3. **Verify:**
   - ✅ Popup window appears with violation label (e.g., "MISSING ETX=7")
   - ✅ Image saved to `YOLO_snapshots/INSP_{timestamp}/active_die/` or `non_active_die/`
   - ✅ Log shows: "Created default inspection session"

### Impact

- ✅ **User Experience**: Failures are now always visible (popup + saved image)
- ✅ **No Behavior Change**: Works WITH START_WAFER exactly as before
- ✅ **Graceful Fallback**: When no session active, creates temp folder automatically
- ✅ **Debugging**: Easier to diagnose failures without complex session setup
