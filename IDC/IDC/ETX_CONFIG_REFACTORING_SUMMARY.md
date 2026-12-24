# ETX Configuration Update - Complete Refactoring

**Date**: May 26, 2026  
**Status**: ✅ COMPLETE

## Summary

ETX values are **NO LONGER HARDCODED**. All ETX codes are now **dynamically read from `config.json`**. 

You can now:
- ✅ **Add** new ETX codes to config anytime
- ✅ **Remove** ETX codes from config anytime  
- ✅ **Change** any ETX value in config anytime
- ✅ Changes take **immediate effect** when config is reloaded

---

## What Changed

### 1. **New Helper Function in `utils.py`**
Added a new function to read ETX codes from config:

```python
def get_etx_code(config, command_name: str, etx_key: str) -> int:
    """
    Get ETX code from config dynamically.
    
    Args:
        config: Configuration dictionary (from config.json)
        command_name: Command name (e.g., 'START_LOT', 'START_WAFER', 'INSP_TEST', 'INKDOT_DISTANCE')
        etx_key: ETX key name (e.g., 'success', 'model_unloaded', 'blurry_image')
    
    Returns:
        ETX code value from config, or 0 if not found
    """
```

**Benefits:**
- Fallback to 0 if ETX code is missing from config
- No hardcoded values anywhere
- Flexible and reusable across all handlers

---

### 2. **Updated Files**

#### **start_lot_handler.py**
- Modified `__init__()` to accept `config` parameter
- Updated `build_response()` to use `get_etx_code(config, 'START_LOT', 'success')`
- Now reads ETX from config instead of hardcoding `ETX=0`

#### **inkdot_distance_handler.py**
- **StartLotCommand class**: Updated `build_response()` to use config-based ETX
- **InkdotDistanceCommand class**: Updated `_get_etx_value()` to read from config
  - Changed from: `return 0` (hardcoded)
  - Changed to: `return get_etx_code(self.config, 'INKDOT_DISTANCE', 'ok')`

#### **Inking_Detection_1.py (ConnectionServer)**
- Updated `_build_response()` to use `get_etx_code()` for all commands
- Updated `_check_etx_value()` to read ETX codes from config
- Updated `_check_etx_value_for_wafer()` to read ETX codes from config
- Updated `_check_etx_for_start_wafer_after_model_load()` to read ETX codes from config
- Updated `_check_etx_value_for_ref_box()` to read ETX codes from config

---

## How It Works

### **Before (Hardcoded)**
```python
# ❌ BAD: Hardcoded values
if model_unloaded:
    return 1  # Hardcoded
if blurry_image:
    return 2  # Hardcoded
```

### **After (Config-Driven)**
```python
# ✅ GOOD: Read from config
from utils import get_etx_code

etx = get_etx_code(self.config, 'START_WAFER', 'model_unloaded')  # Returns 1 from config
etx = get_etx_code(self.config, 'START_WAFER', 'blurry_image')    # Returns 2 from config
```

---

## Usage Examples

### **Example 1: Change ETX Value**

**Edit `config.json`:**
```json
{
    "command_codes": {
        "START_WAFER": {
            "etx": {
                "success": 0,
                "model_unloaded": 99,  // Changed from 1 to 99
                "blurry_image": 2,
                "refs_not_drawn": 3
            }
        }
    }
}
```

**Result:** Immediately on next run, `model_unloaded` error returns ETX=99 instead of 1.

---

### **Example 2: Add New ETX Code**

**Edit `config.json`:**
```json
{
    "command_codes": {
        "START_WAFER": {
            "etx": {
                "success": 0,
                "model_unloaded": 1,
                "blurry_image": 2,
                "refs_not_drawn": 3,
                "custom_error": 50  // New code
            }
        }
    }
}
```

**Use in code:**
```python
etx = get_etx_code(config, 'START_WAFER', 'custom_error')  # Returns 50
```

---

### **Example 3: Remove ETX Code**

**Edit `config.json` - Delete the blurry_image entry:**
```json
{
    "command_codes": {
        "START_WAFER": {
            "etx": {
                "success": 0,
                "model_unloaded": 1,
                // "blurry_image": 2 removed
                "refs_not_drawn": 3
            }
        }
    }
}
```

**Result:**
```python
etx = get_etx_code(config, 'START_WAFER', 'blurry_image')  # Returns 0 (fallback)
```

---

## Testing

A comprehensive test file was created: `test_etx_config_simple.py`

**Run test:**
```bash
python test_etx_config_simple.py
```

**Test Coverage:**
- ✅ START_LOT ETX lookup
- ✅ START_WAFER ETX codes (success, model_unloaded, blurry_image, refs_not_drawn)
- ✅ INSP_TEST ETX codes (all 8 variants)
- ✅ INKDOT_DISTANCE ETX lookup
- ✅ Modified config values
- ✅ Removed ETX codes (fallback behavior)
- ✅ Non-existent commands (fallback behavior)

**Result**: ✅ ALL TESTS PASSED

---

## Configuration Reference

Your `config.json` structure for ETX:

```json
{
    "command_codes": {
        "START_LOT": {
            "etx": {
                "success": 0
            }
        },
        "START_WAFER": {
            "etx": {
                "success": 0,
                "model_unloaded": 1,
                "blurry_image": 2,
                "refs_not_drawn": 3
            }
        },
        "INSP_TEST": {
            "etx": {
                "ok": 0,
                "model_unloaded": 1,
                "blurry_image": 2,
                "refs_not_drawn": 3,
                "small_defect": 4,
                "offset_detected": 5,
                "bad_shape": 6,
                "missing_ink": 7
            }
        },
        "INSP_SKIP": {
            "etx": {
                "ok": 0,
                "model_unloaded": 1,
                "blurry_image": 2,
                "refs_not_drawn": 3
            }
        },
        "END_LOT": {
            "etx": {
                "success": 0,
                "failure_to_clear": 1
            }
        },
        "INKDOT_DISTANCE": {
            "etx": {
                "ok": 0
            }
        }
    }
}
```

---

## Key Benefits

✅ **Configuration Flexibility**
- No code recompilation needed to change ETX codes
- Edit config.json and restart application

✅ **No More Hardcoding**
- Single source of truth: `config.json`
- All ETX values in one place

✅ **Fallback Safety**
- Missing ETX codes default to 0
- Invalid config doesn't crash the app

✅ **Easy to Extend**
- Add new commands with their own ETX codes
- No code changes needed

✅ **Tested**
- Comprehensive test suite validates behavior
- All 7 test cases pass

---

## Backward Compatibility

✅ **Fully compatible** with existing `config.json`  
✅ Default values work correctly if codes are missing  
✅ No breaking changes to API or command protocols

---

## Files Modified

1. ✅ `utils.py` - Added `get_etx_code()` helper
2. ✅ `start_lot_handler.py` - Updated to use config
3. ✅ `inkdot_distance_handler.py` - Updated to use config
4. ✅ `Inking_Detection_1.py` - Updated all ETX checking methods

## Files Created

1. ✅ `test_etx_config_simple.py` - Validation test suite

---

## Next Steps

1. **Restart the application** to load the changes
2. **Edit `config.json`** to customize ETX codes as needed
3. **Test** by modifying values and observing the response codes

No additional configuration needed - it just works!

---

## Support

If you need to:
- Add more ETX codes: Just add them to `config.json`
- Change existing codes: Edit the values in `config.json`
- Remove codes: Delete from `config.json` (falls back to 0)

All changes take effect immediately on next run.

---

**Status**: ✅ Ready to use - ETX is 100% config-driven!
