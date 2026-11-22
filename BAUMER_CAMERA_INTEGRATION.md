# Baumer Camera Integration Guide

## Overview

The Inking Detection application now supports **dual camera backends**:
- **OpenCV** (default): Standard USB webcams and video capture devices
- **Baumer**: Professional industrial cameras via GenTL/Harvester

Users can switch between camera backends at runtime using the new **Camera dropdown selector** in the top toolbar.

---

## Installation & Setup

### 1. Install Baumer SDK

The SDK is located at:
```
C:\Users\zbtc3y\OneDrive - onsemi\Documents\Baumer_GAPI_SDK_2.16.1_win_x86_64_cs\Baumer_GAPI_SDK_2.16.1_win_x86_64_cs
```

### 2. Install Required Python Package

Install the Harvester library for GenTL/GeniCam camera access:

```powershell
pip install harvesters
```

**Note**: This package is optional at startup. The application will work fine with OpenCV if Harvester is not installed.

### 3. Configuration

The `config.json` file includes Baumer settings:

```json
"camera": {
    "backend": "opencv",              // Current backend: "opencv" or "baumer"
    "index": 0,                        // Camera device index
    "width": 854,                      // Frame width
    "height": 480,                     // Frame height
    "fps": 0,                          // Target FPS (0 = automatic)
    "timeout_ms": 1000,                // Baumer read timeout
    "cti_path": "C:\\Users\\...\\GeniCam.cti"  // Path to Baumer CTI file
}
```

**Important**: The `cti_path` is pre-configured to the Baumer SDK location. If you move the SDK, update this path in `config.json`.

---

## Using the Camera Selector

### UI Layout

The top toolbar now includes:
```
┌─────────────────────────────────────────┐
│ [IDI] ◯──● [Die Count]  |  Camera: [Dropdown ▼] │
└─────────────────────────────────────────┘
```

### Switching Cameras

1. **Click the Camera dropdown** in the toolbar
2. **Select your camera**:
   - `OpenCV (Default)` - Standard USB cameras
   - `Baumer Camera` - Baumer industrial camera
3. **Confirmation dialog** will appear requesting restart
4. **Click OK** to confirm
5. **Restart the application** for the change to take effect

### What Happens During Switch

- Application stops the current camera thread
- Configuration is saved to `config.json`
- Application shows "Restart Required" message
- User must manually restart for the new backend to initialize

---

## Baumer Camera Features

### Auto-Discovery

When Baumer backend is selected:
1. The CTI file from `config.json` is loaded
2. Harvester auto-discovers all connected Baumer cameras
3. The first available camera is selected by default
4. Device information is logged to the application console

### Device Listing

To programmatically list available Baumer cameras:

```python
from utils import list_baumer_cameras

# List cameras with auto-discovery
devices = list_baumer_cameras(cti_path=None)

# Or with explicit CTI path
cti_path = r"C:\Users\...\GeniCam.cti"
devices = list_baumer_cameras(cti_path=cti_path)

for dev in devices:
    print(f"Camera {dev['index']}: {dev['name']} ({dev['model']})")
    # Output: Camera 0: Baumer Camera (BXD-XXXX) 
```

### Frame Format

Baumer frames are automatically converted to:
- **Color Space**: BGR (OpenCV compatible)
- **Shape**: (height, width, 3)
- **Format**: NumPy uint8 array

This ensures compatibility with the rest of the detection pipeline.

---

## Code Implementation Details

### Files Modified

| File | Change |
|------|--------|
| `config.json` | Added `backend`, `timeout_ms`, `cti_path` settings |
| `Inking_Detection_1.py` | Added camera dropdown UI + handler method |
| `utils.py` | Added `list_baumer_cameras()` function |
| `camera.py` | Already had Baumer support (no changes) |
| `baumer_camera.py` | Baumer camera wrapper (no changes) |

### UI Addition

In `Inking_Detection_1.py` `_setup_ui()` method (line ~4250):

```python
# Camera dropdown selector
camera_lbl = QtWidgets.QLabel("Camera:")
self.camera_selector = QtWidgets.QComboBox()
self.camera_selector.addItem("OpenCV (Default)")
self.camera_selector.addItem("Baumer Camera")
self.camera_selector.currentIndexChanged.connect(self._on_camera_backend_changed)

# Added to mode_layout with spacing separator
mode_layout.addSpacing(20)
mode_layout.addWidget(camera_lbl)
mode_layout.addWidget(self.camera_selector)
```

### Camera Switch Handler

New method `_on_camera_backend_changed()` (line ~8327):

```python
@QtCore.pyqtSlot(int)
def _on_camera_backend_changed(self, index: int):
    """Handle camera backend selection change."""
    # 1. Get selected backend (index 0=opencv, 1=baumer)
    # 2. Show confirmation dialog
    # 3. Update config.json
    # 4. Request application restart
```

---

## Troubleshooting

### Baumer Camera Not Detected

**Problem**: "No devices found via CTI"

**Solution**:
1. Verify CTI file exists at the configured path
2. Ensure Baumer drivers are installed via the SDK
3. Connect the Baumer camera via USB/GigE
4. Check Windows Device Manager for unrecognized devices
5. Update the `cti_path` in `config.json` if SDK was moved

### "Harvesters not installed" Error

**Problem**: Application starts but Baumer camera not available

**Solution**:
```powershell
pip install harvesters
```

Restart the application after installation.

### Frame Corruption or Freezing

**Problem**: Video stream freezes or shows corrupted frames

**Solution**:
1. Check camera USB cable connection (or GigE network)
2. Reduce frame resolution in `config.json`
3. Increase `timeout_ms` (default 1000ms)
4. Switch back to OpenCV to confirm it's camera-specific

### Camera Switching Not Taking Effect

**Problem**: Changed camera in dropdown but still using old camera

**Solution**:
1. Confirm the restart dialog appeared and was accepted
2. Check `config.json` for the updated `backend` value
3. **Completely restart the application** (close and reopen)
4. Do not just stop/start the camera; the camera backend must be initialized at app startup

---

## Advanced: Manual Camera Device Selection

To select a specific Baumer camera device (if multiple are connected):

1. Edit `config.json`
2. Set `camera.index` to the desired device number (0, 1, 2, etc.)
3. Restart the application

Example:
```json
"camera": {
    "backend": "baumer",
    "index": 1,        // Use second camera (0-indexed)
    "cti_path": "..."
}
```

---

## API Reference

### BaumerCapture Class

Located in `baumer_camera.py`:

```python
from baumer_camera import BaumerCapture

# Initialize
camera = BaumerCapture(
    device_index=0,
    cti_path="path/to/GeniCam.cti",
    timeout_ms=1000
)

# Start acquisition
success = camera.start_acquisition()

# Read frame
ret, frame = camera.read()  # Returns (bool, np.ndarray) or (False, None)

# Stop and cleanup
camera.release()
```

### utils.list_baumer_cameras()

```python
devices = list_baumer_cameras(cti_path=None)
# Returns: [
#     {'index': 0, 'name': 'Baumer Camera', 'model': 'BXD-XXXX', 'serial': 'SN-123'},
#     ...
# ]
```

---

## Performance Notes

- **OpenCV**: Typically 15-30 FPS on USB cameras
- **Baumer GigE**: 30-60 FPS on GigE cameras (network dependent)
- **Baumer USB3**: 60+ FPS on USB3 cameras

---

## Support & Logs

Check the application logs for camera-related messages:

```
📷 [Camera] Initializing camera: backend=baumer, index=0, resolution=854x480, fps=0
📷 Loaded Baumer CTI: C:\Users\...
📷 Baumer device 0: Baumer Camera (BXD-XXXX)
📷 Camera backend change requested: opencv -> baumer
🔄 Persisted camera backend -> baumer (config.json)
```

Look in the application log files (default: YOLO_snapshots/ or UNC path) for detailed diagnostics.

---

## FAQ

**Q: Can I hot-swap cameras without restarting?**  
A: No. Camera backend changes require a full application restart to reinitialize the camera thread and Harvester library.

**Q: What if both cameras are connected?**  
A: The application supports one camera backend at a time. Use the dropdown to switch which one is active.

**Q: Can I use OpenCV camera and Baumer simultaneously?**  
A: Not with the current design. The app uses a single camera thread. You could modify `camera.py` to support simultaneous acquisition if needed.

**Q: How do I update the SDK path?**  
A: Edit the `cti_path` value in `config.json` and restart the application.

---

## Next Steps

1. **Install Harvester**: `pip install harvesters`
2. **Connect Baumer Camera**: Via USB or GigE network
3. **Test**: Use the dropdown to switch to "Baumer Camera"
4. **Monitor Logs**: Check console for initialization messages
5. **Adjust Settings**: Modify `config.json` as needed for your camera

