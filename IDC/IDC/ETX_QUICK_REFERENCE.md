# ⚡ Quick Reference: ETX Configuration

## TL;DR - How to Use

### **Change an ETX Value**
1. Open `config.json`
2. Find the command's ETX section (e.g., `START_WAFER`)
3. Change the value
4. Save and restart application
5. Done! ✅

### **Examples**

#### Change START_WAFER model_unloaded from 1 to 99:
```json
"START_WAFER": {
    "etx": {
        "success": 0,
        "model_unloaded": 99,  // ← Changed from 1 to 99
        "blurry_image": 2,
        "refs_not_drawn": 3
    }
}
```

#### Add new ETX code:
```json
"START_WAFER": {
    "etx": {
        "success": 0,
        "model_unloaded": 1,
        "blurry_image": 2,
        "refs_not_drawn": 3,
        "my_custom_error": 50  // ← New code
    }
}
```

#### Remove an ETX code (if not used):
```json
"INKDOT_DISTANCE": {
    "etx": {
        "ok": 0
        // "unused_code": 99 removed
    }
}
```

---

## All Command ETX Codes

### START_LOT
```
success: 0
```

### START_WAFER
```
success: 0
model_unloaded: 1
blurry_image: 2
refs_not_drawn: 3
```

### INSP_TEST
```
ok: 0
model_unloaded: 1
blurry_image: 2
refs_not_drawn: 3
small_defect: 4
offset_detected: 5
bad_shape: 6
missing_ink: 7
```

### INSP_SKIP
```
ok: 0
model_unloaded: 1
blurry_image: 2
refs_not_drawn: 3
```

### END_LOT
```
success: 0
failure_to_clear: 1
```

### INKDOT_DISTANCE
```
ok: 0
```

---

## How It Works

**OLD (Hardcoded):**
```python
# In code:
if model_unloaded:
    return 1  # Always 1, can't change
```

**NEW (Config-Driven):**
```python
# In code:
from utils import get_etx_code
etx = get_etx_code(config, 'START_WAFER', 'model_unloaded')
# Returns value from config.json - you control it!
```

---

## Testing Changes

Run this to verify your config works:
```bash
python test_etx_config_simple.py
```

Expected output:
```
✅ ALL TESTS PASSED - ETX is now config-driven!
```

---

## Troubleshooting

| Issue | Solution |
|-------|----------|
| ETX still returns old value | Restart application after editing config.json |
| ETX returns 0 when you expect something else | Check if the key exists in config.json |
| Application crashes after changing config | Verify JSON syntax is correct |

---

## Key Points

✅ No hardcoded ETX values anywhere  
✅ All ETX in `config.json` under `command_codes`  
✅ Missing codes default to 0  
✅ Changes effective on next run  
✅ Fully backward compatible  

---

**Questions?** Check [ETX_CONFIG_REFACTORING_SUMMARY.md](ETX_CONFIG_REFACTORING_SUMMARY.md) for detailed info.
