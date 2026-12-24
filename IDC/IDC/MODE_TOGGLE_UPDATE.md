# Mode Toggle Update Summary

## Overview
Replaced the modal dialog for inspection mode selection with a **persistent top-bar toggle button** that allows the operator to select between **IDI Mode** and **Die Count Mode** at any time, but becomes **locked (disabled)** once a **START_LOT command** is received.

---

## Changes Made

### 1. **Top-Bar Mode Toggle Button**
- **Location**: Top bar, next to network status labels
- **Default**: IDI Mode (unchecked)
- **Behavior**:
  - **Unchecked (OFF)** → IDI Mode
  - **Checked (ON)** → Die Count Mode
- **Styling**: Blue button by default; turns gray when locked
- **Interaction**: Click to toggle between modes before START_LOT; button becomes disabled after START_LOT

### 2. **New UI Elements in `_setup_ui()`**
```python
# Mode toggle placed next to connect/disconnect status
self.mode_toggle_btn = QtWidgets.QPushButton()
self.mode_toggle_btn.setCheckable(True)
self.mode_toggle_btn.setText("IDI Mode")
self.mode_toggle_btn.setFixedHeight(36)
self.mode_toggle_btn.setStyleSheet("background-color: #007bff; color: white; border-radius: 8px; padding: 6px 12px; font-weight: bold;")
self.mode_toggle_btn.clicked.connect(self._on_mode_toggle)
top_row.addWidget(self.mode_toggle_btn)
```

### 3. **Initial State Setup**
After `_setup_ui()` completes, the toggle is initialized to match `_current_inspection_mode` from config:
```python
if hasattr(self, 'mode_toggle_btn'):
    is_die_count = (self._current_inspection_mode == 'Die Count')
    self.mode_toggle_btn.blockSignals(True)
    self.mode_toggle_btn.setChecked(is_die_count)
    self.mode_toggle_btn.setText('Die Count Mode' if is_die_count else 'IDI Mode')
    self.mode_toggle_btn.blockSignals(False)
```

### 4. **New Handlers in MainWindow**

#### `_on_mode_toggle(self, checked: bool)`
- Handles toggle clicks
- Updates `_current_inspection_mode` to 'Die Count' (if checked) or 'IDI' (if unchecked)
- Updates button text and taskbar mode label
- Persists mode selection to `config.json`
- Calls `_update_controls_for_mode()` to show/hide model-related controls
- **Respects disabled state**: If toggle is locked, clicks are ignored

#### `lock_mode_selection(self)`
- Disables the mode toggle button
- Changes button styling to gray (disabled appearance)
- Logs the lock action
- Called after successful START_LOT command

### 5. **START_LOT Integration**
Previously, after START_LOT succeeded, a modal dialog was shown:
```python
# OLD: Dialog-based mode selection
QtCore.QMetaObject.invokeMethod(
    self.main_window,
    'show_inspection_mode_dialog',
    QtCore.Qt.QueuedConnection
)
```

**Now**: The toggle is locked to prevent further changes:
```python
# NEW: Lock the toggle
QtCore.QMetaObject.invokeMethod(
    self.main_window,
    'lock_mode_selection',
    QtCore.Qt.QueuedConnection
)
```

---

## Workflow

### Before START_LOT
1. **Application starts** → Mode toggle is **enabled** and shows current mode (default: IDI)
2. **Operator clicks toggle** → Mode switches between IDI and Die Count
3. **Config is persisted** → Selection saved to `config.json`
4. **UI updates** → Model-related controls shown/hidden based on selection

### After START_LOT
1. **START_LOT command received** → Lock mode toggle
2. **Toggle becomes disabled** → Button grayed out, clicks ignored
3. **Mode is fixed** → Operator cannot change mode until END_LOT or next session
4. **Label updates** → Taskbar shows "Mode: [IDI|Die Count] Mode"

### On END_LOT
- Mode selection remains locked (no unlock on END_LOT)
- The locked state persists until application restart or next session

---

## Configuration
Mode selection is persisted in `config.json`:
```json
{
  "current_inspection_mode": "IDI"  // or "Die Count"
}
```

---

## UI Styling

### Enabled State (Blue)
```
background-color: #007bff;
color: white;
border-radius: 8px;
padding: 6px 12px;
font-weight: bold;
```

### Disabled/Locked State (Gray)
```
background-color: #6c757d;  // Gray
color: #ffffff;
border-radius: 8px;
padding: 6px 12px;
font-weight: bold;
```

---

## Logging
All mode changes and lock events are logged:
```
🔄 Persisted current_inspection_mode -> IDI (config.json)
🔒 Mode selection locked after START_LOT
```

---

## Key Benefits
✅ **Simpler UX**: No modal dialogs; always-visible toggle on top bar  
✅ **Flexible**: Operator can change mode before START_LOT  
✅ **Safe**: Mode locked after START_LOT prevents accidental switches mid-session  
✅ **Persistent**: Mode selection saved to config.json  
✅ **Visual Feedback**: Button styling changes when locked  

---

## Files Modified
- `Inking_Detection_1.py`
  - Added `mode_toggle_btn` to UI
  - Added `_on_mode_toggle()` handler
  - Added `lock_mode_selection()` method
  - Replaced dialog prompt with lock call after START_LOT
  - Initialized toggle state during window construction
