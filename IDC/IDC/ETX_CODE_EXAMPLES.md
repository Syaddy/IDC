# ETX 4, 5, 6, 7 Code Examples and Usage Patterns

## Overview
This document provides practical code examples and patterns for understanding and working with the new ETX logic.

---

## Pattern 1: Understanding the Decision Flow

### INSP_TEST Decision Tree (Pseudocode)
```python
def determine_insp_test_result():
    # Step 1: Check immediate violations
    test_result = capture_and_test_frame()
    violations = test_result['violations']
    
    # Check violations in order (ETX 4,5,6)
    if violations['shapes']:
        return 'F'  # ETX=6, immediate
    
    if violations['intersect']:
        return 'F'  # ETX=5, immediate
    
    if violations['small']:
        return 'F'  # ETX=4, immediate
    
    # Step 2: Check if missing_ink is enabled
    if not is_missing_ink_enabled():
        return 'P'  # Missing ink disabled, pass
    
    # Step 3: Check if ink is already inside ref1
    ref1_box = get_ref1_box()
    detections = test_result['detections']
    
    for detection in detections:
        if detection.class == 'ink_dot' and is_fully_inside(detection.box, ref1_box):
            return 'P'  # Ink found, pass
    
    # Step 4: No ink found initially - wait for ETX=7 logic
    wait_time = 0.7  # From config
    interval = 0.1
    elapsed = 0
    
    while elapsed < wait_time:
        time.sleep(interval)
        elapsed += interval
        
        # Re-capture and check
        test_result = capture_and_test_frame()
        detections = test_result['detections']
        
        for detection in detections:
            if detection.class == 'ink_dot' and is_fully_inside(detection.box, ref1_box):
                return 'P'  # Ink appeared! Short-circuit, pass
    
    # After full wait with no ink found
    return 'F'  # ETX=7, missing ink
```

### Equivalent Python (Actual Implementation)
```python
def _get_insp_test_result(self) -> str:
    test_result = self.main_window.capture_and_test_frame()
    violations = test_result.get('violations', {})
    
    # IMMEDIATE VIOLATION CHECKS
    if violations.get('shapes') and is_etx_code_enabled(self.config, 'INSP_TEST', 'bad_shape'):
        logging.info("Shape violation detected (ETX=6) -> FAIL (immediate)")
        return 'F'
    
    if violations.get('intersect') and is_etx_code_enabled(self.config, 'INSP_TEST', 'offset_detected'):
        logging.info("Offset/Intersect violation detected (ETX=5) -> FAIL (immediate)")
        return 'F'
    
    if violations.get('small') and is_etx_code_enabled(self.config, 'INSP_TEST', 'small_defect'):
        logging.info("Small ink dot violation detected (ETX=4) -> FAIL (immediate)")
        return 'F'
    
    # Check if missing_ink is enabled
    missing_ink_enabled = is_etx_code_enabled(self.config, 'INSP_TEST', 'missing_ink')
    if not missing_ink_enabled:
        return 'P'
    
    # Check if ink is inside ref1
    ref1_box = getattr(self.main_window, '_saved_ref_box1', None)
    detections = test_result.get('detections', [])
    frame = test_result.get('frame')
    
    if not (ref1_box and frame is not None):
        return 'F'
    
    # Look for ink
    ink_dots = [
        (cls, box) for det in detections for cls, _, _, box in [det[:4]]
        if cls.lower() in ('ink_dot', 'inkdot')
    ]
    
    # Quick check - ink already found
    if ink_dots:
        for _cls, ink_box in ink_dots:
            if is_fully_inside(ink_box, ref1_box, eps=NEAR_EPS):
                return 'P'
    
    # WAIT LOGIC - Only if no ink found initially
    if not ink_dots:
        wait_sec = float(self.config.get('detection', {}).get('inspection_inference_wait_sec', 0.7))
        interval = 0.1
        waited = 0.0
        
        while waited < wait_sec:
            time.sleep(interval)
            waited += interval
            
            test_result = self.main_window.capture_and_test_frame()
            detections = test_result.get('detections', [])
            ink_dots = [(cls, box) for det in detections for cls, _, _, box in [det[:4]]
                       if cls.lower() in ('ink_dot', 'inkdot')]
            
            # Short-circuit if ink appears
            if ink_dots:
                for _cls, ink_box in ink_dots:
                    if is_fully_inside(ink_box, ref1_box, eps=NEAR_EPS):
                        logging.info(f"Ink dot found FULLY inside ref1 (after {waited:.1f}s wait) -> PASS")
                        return 'P'
                break
        
        if not ink_dots:
            return 'F'
    
    return 'F'
```

---

## Pattern 2: Understanding ETX Priority Order

### Before (Confusing)
```python
# Old order mixed infrastructure and violations
priority_order = [
    (1, 'Model unloaded'),
    (2, 'Blurry image'),
    (4, 'Small defect'),        # <- Violation
    (5, 'Offset detected'),     # <- Violation
    (6, 'Bad shape'),           # <- Violation
    (3, 'Ref1 not drawn'),      # <- Infrastructure (out of place!)
    (7, 'Missing ink'),         # <- State check
    (0, 'Everything OK'),
]
```

### After (Clear)
```python
# New order: Infrastructure → Violations → State Check
priority_order = [
    (1, 'Model unloaded'),      # <- Infrastructure
    (2, 'Blurry image'),        # <- Infrastructure
    (3, 'Ref1 not drawn'),      # <- Infrastructure
    (4, 'Small defect'),        # <- Violation (immediate)
    (5, 'Offset detected'),     # <- Violation (immediate)
    (6, 'Bad shape'),           # <- Violation (immediate)
    (7, 'Missing ink'),         # <- State check (wait)
    (0, 'Everything OK'),
]
```

---

## Pattern 3: Configuration Usage

### Reading Configuration
```python
# Get wait time for ETX=7
wait_sec = float(self.config.get('detection', {}).get('inspection_inference_wait_sec', 0.7))

# Check if specific ETX is enabled
if is_etx_code_enabled(self.config, 'INSP_TEST', 'bad_shape'):
    # ETX=6 is enabled
    pass

# Get all ETX codes for a command
etx_codes = self.config.get('enabled_etx_codes', {}).get('INSP_TEST', {})
if etx_codes.get('small_defect'):
    # ETX=4 is enabled
    pass
```

### Config Structure
```json
{
  "detection": {
    "inspection_inference_wait_sec": 0.7
  },
  "enabled_etx_codes": {
    "INSP_TEST": {
      "model_unloaded": true,    // 1
      "blurry_image": true,      // 2
      "refs_not_drawn": true,    // 3
      "small_defect": true,      // 4
      "offset_detected": true,   // 5
      "bad_shape": true,         // 6
      "missing_ink": true        // 7
    }
  }
}
```

---

## Pattern 4: Logging Patterns

### Pattern: Immediate Violation
```python
logging.info("⚠️ Small ink dot violation detected (ETX=4) -> FAIL (immediate)")
```

### Pattern: Waiting for State
```python
logging.debug("No ink dots found initially - starting wait for ETX=7 logic...")
```

### Pattern: Early Detection
```python
logging.info(f"✅ Ink dot found FULLY inside ref1 (after {waited:.1f}s wait) -> PASS")
```

### Pattern: Final Result
```python
logging.info("⚠️ No ink dot found after wait (ETX=7) -> FAIL")
```

---

## Pattern 5: Testing Violations

### Test ETX=4 (Small Defect)
```python
# Setup: Create a very small ink dot (< min_pct of ref1)
test_frame = create_test_frame_with_small_ink_dot()

# Execute
result = handler._get_insp_test_result()

# Assert: Should return immediately
assert result == 'F', f"Expected FAIL, got {result}"
assert elapsed_time < 0.05, f"Should be immediate, took {elapsed_time}s"
```

### Test ETX=5 (Offset)
```python
# Setup: Create an ink dot that intersects but not fully inside ref1
test_frame = create_test_frame_with_offset_ink_dot()

# Execute
result = handler._get_insp_test_result()

# Assert
assert result == 'F', f"Expected FAIL, got {result}"
assert elapsed_time < 0.05, f"Should be immediate, took {elapsed_time}s"
```

### Test ETX=6 (Bad Shape)
```python
# Setup: Create a shape violation (detected as 'shape' class)
test_frame = create_test_frame_with_shape_violation()

# Execute
result = handler._get_insp_test_result()

# Assert
assert result == 'F', f"Expected FAIL, got {result}"
assert elapsed_time < 0.05, f"Should be immediate, took {elapsed_time}s"
```

### Test ETX=7 (Missing Ink, Wait Needed)
```python
# Setup: No ink dot in frame initially
test_frame = create_test_frame_with_no_ink()

# Execute
start_time = time.time()
result = handler._get_insp_test_result()
elapsed_time = time.time() - start_time

# Assert
assert result == 'F', f"Expected FAIL, got {result}"
assert 0.65 < elapsed_time < 0.75, f"Should wait ~0.7s, took {elapsed_time}s"
```

### Test ETX=7 (Ink Appears During Wait)
```python
# Setup: No ink initially, but will appear at t=300ms
test_frame = create_test_frame_with_delayed_ink(delay_ms=300)

# Execute
start_time = time.time()
result = handler._get_insp_test_result()
elapsed_time = time.time() - start_time

# Assert
assert result == 'P', f"Expected PASS, got {result}"
assert elapsed_time < 0.35, f"Should short-circuit at 300ms, took {elapsed_time}s"
```

---

## Pattern 6: Response Building

### How Responses Are Built
```python
# For immediate violation (ETX=4,5,6)
response_parts = [
    f"CMD=CMD_ACK",
    f"MID={parsed_cmd['MID']}",
    f"TID={parsed_cmd['TID']}",
    f"POS={pos}",
    f"INST_NAME=INSP_TEST",
    f"ECD=0",
    f"ETX=4",          # Violation code
    f"RESULT=F"        # Always FAIL for violations
]

# For missing ink (ETX=7)
response_parts = [
    f"CMD=CMD_ACK",
    f"MID={parsed_cmd['MID']}",
    f"TID={parsed_cmd['TID']}",
    f"POS={pos}",
    f"INST_NAME=INSP_TEST",
    f"ECD=0",
    f"ETX=7",          # Missing ink code
    f"RESULT=F"        # FAIL after wait
]

# For success (ETX=0)
response_parts = [
    f"CMD=CMD_ACK",
    f"MID={parsed_cmd['MID']}",
    f"TID={parsed_cmd['TID']}",
    f"POS={pos}",
    f"INST_NAME=INSP_TEST",
    f"ECD=0",
    f"ETX=0",          # Success
    f"RESULT=P"        # Always PASS for success
]

response = " ".join(response_parts)
```

---

## Pattern 7: Exception Handling

### Safe Wait Loop
```python
try:
    wait_sec = float(self.config.get('detection', {}).get('inspection_inference_wait_sec', 0.7))
except Exception:
    wait_sec = 0.7  # Fallback to default

interval = 0.1
waited = 0.0

try:
    while waited < wait_sec:
        time.sleep(interval)
        waited += interval
        
        try:
            test_result = self.main_window.capture_and_test_frame()
            detections = test_result.get('detections', [])
            
            # Check for ink
            for det in detections:
                cls = det[0]
                box = det[3] if len(det) > 3 else None
                
                if cls and cls.lower() in ('ink_dot', 'inkdot') and box:
                    if is_fully_inside(box, ref1_box, eps=NEAR_EPS):
                        return 'P'  # Short-circuit
        except Exception as e:
            logging.warning(f"Exception in wait loop: {e}")
            continue
            
except Exception as e:
    logging.warning(f"Wait loop exception: {e}")
```

---

## Pattern 8: State Management

### Tracking Result for Display
```python
# In process_command()
if is_valid:
    result = self._get_detection_result(inst_name)  # 'P' or 'F'
    
    # Track result for later display
    if inst_name == 'INSP_TEST':
        self.main_window._insp_test_result = result
        self.main_window._insp_test_frame = frame
        self.main_window._insp_test_pos = pos
    
    # If result is FAIL, may want to display frame or log
    if result == 'F':
        logging.warning(f"INSP_TEST failed for POS={pos}")
        # Queue frame for display if needed
```

---

## Pattern 9: Parallel Command Handling

### Multiple INSP_TEST/INSP_SKIP Commands
```python
# Incoming commands (could be simultaneous)
commands = [
    "CMD=MACH_CMD MID=PROBER-01 TID=T1 POS=X0Y0 INST_NAME=INSP_TEST",
    "CMD=MACH_CMD MID=PROBER-01 TID=T2 POS=X1Y1 INST_NAME=INSP_SKIP",
]

# Each command runs its own logic
# INSP_TEST: Checks for full inside
# INSP_SKIP: Checks for inside OR intersecting

# Results are independent
response1 = handler.process_command(commands[0])  # Could be P or F
response2 = handler.process_command(commands[1])  # Could be P or F
```

---

## Pattern 10: Performance Monitoring

### Tracking Response Times
```python
import time

start_time = time.time()
result = self._get_insp_test_result()
elapsed_ms = (time.time() - start_time) * 1000

# Log timing
if elapsed_ms < 50:
    logging.debug(f"INSP_TEST returned immediately ({elapsed_ms:.1f}ms) - likely violation")
elif 650 < elapsed_ms < 750:
    logging.debug(f"INSP_TEST waited full period ({elapsed_ms:.1f}ms) - likely missing ink")
else:
    logging.debug(f"INSP_TEST took {elapsed_ms:.1f}ms - early detection or system delay")

# Track metrics
metrics = {
    'command': 'INSP_TEST',
    'result': result,
    'elapsed_ms': elapsed_ms,
    'timestamp': datetime.now().isoformat()
}
```

---

## Troubleshooting Patterns

### Debug Immediate Violations
```python
# If violations aren't returning immediately:
logging.debug("Checking immediate violations...")
logging.debug(f"  shapes: {violations.get('shapes', [])}")
logging.debug(f"  intersect: {violations.get('intersect', [])}")
logging.debug(f"  small: {violations.get('small', [])}")

# Check if ETX codes are enabled
for etx_code in ['bad_shape', 'offset_detected', 'small_defect']:
    enabled = is_etx_code_enabled(self.config, 'INSP_TEST', etx_code)
    logging.debug(f"  {etx_code}: {'ENABLED' if enabled else 'DISABLED'}")
```

### Debug Wait Logic
```python
# If wait logic isn't working:
logging.debug("Starting wait logic debug...")
wait_sec = float(self.config.get('detection', {}).get('inspection_inference_wait_sec', 0.7))
logging.debug(f"  wait_sec configured: {wait_sec}s")
logging.debug(f"  missing_ink enabled: {is_etx_code_enabled(self.config, 'INSP_TEST', 'missing_ink')}")
logging.debug(f"  ref1_box: {ref1_box}")
logging.debug(f"  frame: {frame is not None}")
```

---

## Summary

These patterns demonstrate:
✅ How violations are detected immediately  
✅ How missing state waits appropriately  
✅ How early detection short-circuits  
✅ How configuration controls behavior  
✅ How responses are formatted  
✅ How to test the implementation  
✅ How to debug issues  
✅ How to monitor performance
