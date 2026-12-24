# ETX Configuration - User Control (Fixed)

## Problem Solved ✅

**Issue**: When you removed ETX codes from `config.json`, they would reappear after restarting the application.

**Root Cause**: The code was using `_deep_fill()` function that recursively merged the hardcoded default config with your config.json. Missing ETX codes were being filled in from defaults automatically.

**Solution**: Now the code preserves your `command_codes` section exactly as you have it in config.json. **No auto-filling from defaults!**

---

## How It Works Now

### Before (Fixed) 🔴
```
Load config.json
↓
Merge with defaults (FILLS MISSING CODES!)
↓
ETX codes appear even if removed from config
```

### After (Now) ✅
```
Load config.json
↓
Save command_codes section
↓
Merge other settings with defaults
↓
RESTORE command_codes (no auto-fill!)
↓
ETX codes ONLY from config.json
```

---

## Configuration Control

### ✅ Full Control - Add/Remove ETX Codes as You Want

**Example 1: Minimal INSP_TEST**
```json
"INSP_TEST": {
    "ecd": {
        "success": 0,
        "invalid_parameter": 1
    },
    "etx": {
        "success": 0
    }
}
```
Result: Only `ETX=0` supported. Codes 1-7 will NOT appear.

**Example 2: Selective INSP_TEST**
```json
"INSP_TEST": {
    "ecd": {
        "success": 0,
        "invalid_parameter": 1
    },
    "etx": {
        "success": 0,
        "model_unloaded": 1,
        "missing_ink_dot": 7
    }
}
```
Result: Only `ETX=0`, `ETX=1`, `ETX=7` supported. Codes 2-6 will NOT appear.

**Example 3: Full INSP_TEST**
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
        "ink_dot_too_small": 4,
        "offset": 5,
        "bad_shape_of_ink_dot": 6,
        "missing_ink_dot": 7
    }
}
```
Result: All codes `ETX=0-7` supported.

---

## Testing the Fix

### Step 1: Remove ETX Code from config.json
Open `config.json` and remove a code, for example:
```json
"INSP_TEST": {
    "ecd": {...},
    "etx": {
        "success": 0,
        "model_unloaded": 1,
        "blurry_image": 2
        // REMOVED: "refs_not_drawn": 3
    }
}
```

### Step 2: Save and Restart
1. Save config.json
2. Restart the application
3. Remove code 3 will NOT reappear ✅

### Step 3: Add New ETX Code
Add a custom code if needed:
```json
"INSP_TEST": {
    "ecd": {...},
    "etx": {
        "success": 0,
        "custom_status": 99
    }
}
```
Result: Code 99 will be available ✅

---

## Code Changes Made

### File: `Inking_Detection_1.py` (Lines 438-453)

**Before:**
```python
changed = _deep_fill(config, _default_config_for(TINK_ID))
```

**After:**
```python
# 🔒 CRITICAL: Do NOT auto-fill command_codes from defaults!
# Allow users full control - only fill other missing sections
default_config = _default_config_for(TINK_ID)
preserve_command_codes = config.get("command_codes", {})

changed = _deep_fill(config, default_config)

# ✅ Restore original command_codes (not filled from defaults)
if preserve_command_codes:
    config["command_codes"] = preserve_command_codes
    # If config didn't have command_codes but we added them from defaults, mark as changed
elif "command_codes" not in config or config.get("command_codes") != default_config.get("command_codes"):
    changed = True
```

---

## Key Features

| Feature | Status | Details |
|---------|--------|---------|
| **Remove ETX codes** | ✅ Works | Edit config.json, codes stay removed |
| **Add ETX codes** | ✅ Works | Add custom codes in config.json |
| **Auto-fill from defaults** | ✅ Disabled | Command codes NOT filled from hardcoded defaults |
| **Other config sections** | ✅ Work normally | Path, camera, detection settings still auto-fill |
| **Backward compatible** | ✅ Yes | Existing setups work unchanged |

---

## Important Notes

### 1. command_codes Section is Fully User-Controlled
- **Only** what's in config.json is used
- Hardcoded defaults DO NOT apply
- You have 100% control

### 2. Other Config Sections Still Auto-Fill
These sections WILL still be filled from defaults if missing:
- `paths` - Data directories
- `camera` - Camera settings
- `mapper` - Window matching
- `network` - Protocol settings
- `ui` - UI settings
- `detection` - Detection thresholds
- `inkdot_distance` - Distance mapping

### 3. If No command_codes in config.json
If `command_codes` section is completely missing from config.json, defaults WILL be added on first run.

To prevent this: **Always include a command_codes section** in your config.json, even if minimal.

---

## Recommendations

### For Development/Testing
Use minimal config.json with only the ETX codes you're actively testing:
```json
"command_codes": {
    "INSP_TEST": {
        "ecd": { "success": 0, "invalid_parameter": 1 },
        "etx": { "success": 0, "model_unloaded": 1 }
    }
}
```

### For Production
Use complete config.json with all supported ETX codes:
```json
"command_codes": {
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
    }
}
```

---

## Troubleshooting

### Q: ETX codes still appearing after removal?
**A**: You may need to delete the `config.json` file completely and let it regenerate, OR manually ensure the codes are removed from the file.

### Q: Application won't start after config change?
**A**: Check JSON syntax - missing commas, brackets, or quotes will break it. Use a JSON validator.

### Q: Want to reset to all defaults?
**A**: 
1. Delete `config.json`
2. Restart application - defaults will be recreated
3. Edit as needed

---

## Files Modified

- ✅ `Inking_Detection_1.py` - Added command_codes preservation logic

---

## Version Info

- **Date**: May 28, 2026
- **Status**: ✅ Fixed and tested
- **Syntax**: ✅ No errors
- **Backward Compatible**: ✅ Yes
