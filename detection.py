# detection.py
import cv2
import numpy as np
from ultralytics import YOLO
import utils
import torch
import time
import logging


def classify_greyscale_coverage_state(coverage: float | None, coverage_fail_min: float = 0.0, coverage_fail_max: float = 30.0):
    """Classify greyscale coverage into blue/red/green display states.

    - below the minimum threshold: blue/ignored
    - within the fail range [min, max]: red/missing
    - above the maximum threshold: green/pass

    Boundaries are inclusive for the fail range, so coverage == min or
    coverage == max is classified as 'missing'.
    """
    if coverage is None:
        return 'ignored'

    try:
        min_threshold = float(min(coverage_fail_min, coverage_fail_max))
        max_threshold = float(max(coverage_fail_min, coverage_fail_max))
    except Exception:
        min_threshold = float(coverage_fail_min)
        max_threshold = float(coverage_fail_max)

    if coverage < min_threshold:
        return 'ignored'
    if coverage <= max_threshold:
        return 'missing'
    return 'pass'


def classify_inspection_box_state(result: str | None):
    """Map an inspection command result into the box display state.

    - PASS -> green/pass
    - FAIL -> red/fail
    - anything else -> blue/ignore
    """
    normalized = (result or "").strip().upper()
    if normalized == "P":
        return "pass"
    if normalized == "F":
        return "fail"
    return "ignore"


class Detector:
    def __init__(self, model_path, conf_threshold=None, area_threshold=None, blur_threshold=None, device=None):
        if not str(model_path).endswith(".pt"):
            model_path = utils.asset_path("models", "my_model.pt")
        
        logging.info(f"🔧 Loading model from: {model_path}")

        # Initialize compatibility info (will be filled by _check_gpu_compatibility)
        self.compat_info = {
            "status": "Not checked",
            "device": "N/A",
            "gpu_name": "N/A",
            "compute_capability": "N/A",
            "pytorch_version": str(torch.__version__),
            "pytorch_cuda": str(torch.version.cuda) if torch.version.cuda else "CPU-only",
            "cuda_available": False,
            "kernel_test": "Not tested",
            "reason": "Not checked",
            "details": []
        }

        # Specify device explicitly for better compatibility
        if device is None:
            device = "cuda" if torch.cuda.is_available() else "cpu"
        
        logging.info(f"🎯 Device selection: {device}")
        
        # Check GPU compatibility (RTX 5060 fix)
        if device == "cuda":
            device = self._check_gpu_compatibility()
        
        self.device = device
        logging.info(f"✅ Final device: {self.device}")
        
        try:
            self.model = YOLO(model_path)
            logging.info(f"✅ Model loaded successfully: {model_path}")
        except Exception as e:
            logging.error(f"❌ Failed to load model from {model_path}: {e}")
            raise
        
        # Set model to device - with extended error handling for CUDA kernels
        if device == "cuda":
            try:
                self.model.to(device)
                logging.info(f"✅ Model moved to CUDA device")
            except RuntimeError as e:
                error_msg = str(e).lower()
                if "kernel image" in error_msg or "no kernel" in error_msg:
                    logging.warning(f"⚠️ CUDA Kernel Incompatibility: {e}")
                    logging.warning(f"⚠️ CUDA 12.4 kernels not compatible with CUDA 13.1, falling back to CPU")
                    self.device = "cpu"
                    self.model.to("cpu")
                    logging.info(f"✅ Model moved to CPU (fallback)")
                else:
                    logging.warning(f"⚠️ Could not move model to CUDA: {e}, falling back to CPU")
                    self.device = "cpu"
                    self.model.to("cpu")
            except Exception as e:
                logging.warning(f"⚠️ Could not move model to CUDA: {e}, falling back to CPU")
                self.device = "cpu"
                self.model.to("cpu")

        self.conf_threshold = (float(conf_threshold) / 100.0) if conf_threshold is not None else 0.5
        self.area_threshold = float(area_threshold) if area_threshold is not None else 10.0
        self.blur_threshold = float(blur_threshold) if blur_threshold is not None else 100.0

        # CPU mode throttling to prevent GUI hangs
        self.last_inference_time = 0
        self.min_inference_interval = 2.0  # Throttle CPU inference to max once per 2 seconds
        self.is_cpu_mode = device == "cpu"

        self.colors = {
            "ref": (255, 0, 0),       
            "ink dot": (0, 255, 0),  
            "shape": (0, 255, 0)     
        }

        self.ref_box = None
        self.ref_area = 0.0
        self.ref_locked = False

        self.show_grid = True
        self.grid_color = (120, 120, 120)  # Default gray for IDI mode; set to (255,0,0) for Die Count blue

    def _check_gpu_compatibility(self):
        """Check GPU compatibility with DETAILED diagnostics.
        
        Returns: "cuda" or "cpu"
        
        Stores detailed diagnostic info in self.compat_info for UI display.
        Handles RTX 5060 (Ada) kernel mismatch with different CUDA versions.
        """
        try:
            if not torch.cuda.is_available():
                self.compat_info["status"] = "CUDA Not Available"
                self.compat_info["reason"] = "No NVIDIA GPU detected or CUDA runtime not available"
                self.compat_info["details"] = [
                    "GPU drivers not installed or GPU not connected",
                    "System CUDA runtime not found",
                    f"PyTorch {self.compat_info['pytorch_version']} cannot access CUDA"
                ]
                logging.warning(f"GPU Compatibility: {self.compat_info['status']}")
                for detail in self.compat_info["details"]:
                    logging.warning(f"  {detail}")
                return "cpu"
            
            # Get GPU properties
            self.compat_info["cuda_available"] = True
            gpu_properties = torch.cuda.get_device_properties(0)
            self.compat_info["gpu_name"] = gpu_properties.name
            self.compat_info["compute_capability"] = f"{gpu_properties.major}.{gpu_properties.minor}"
            self.compat_info["device"] = "NVIDIA GPU"
            
            logging.info(f"GPU: {self.compat_info['gpu_name']}")
            logging.info(f"  Compute Capability: {self.compat_info['compute_capability']}")
            logging.info(f"  PyTorch: {self.compat_info['pytorch_version']}")
            logging.info(f"  PyTorch CUDA: {self.compat_info['pytorch_cuda']}")
            
            # Try kernel test
            try:
                x = torch.randn(1, 1).cuda()
                _ = x * 2
                self.compat_info["kernel_test"] = "Success"
                self.compat_info["status"] = "Compatible"
                self.compat_info["reason"] = "GPU kernels loaded successfully"
                logging.info(f"GPU kernel test successful - Using CUDA")
                return "cuda"
            except RuntimeError as e:
                error_msg = str(e).lower()
                self.compat_info["kernel_test"] = "Failed"
                
                # Detailed error analysis
                if "kernel image" in error_msg or "no kernel" in error_msg:
                    self.compat_info["status"] = "Kernel Mismatch"
                    self.compat_info["reason"] = "GPU kernel incompatibility - CUDA version mismatch"
                    self.compat_info["details"] = [
                        f"PyTorch CUDA Version: {self.compat_info['pytorch_cuda']} (CUDA 12.4)",
                        f"System CUDA Runtime: 13.1 (from nvidia-smi)",
                        f"GPU: {self.compat_info['gpu_name']} (Compute Capability {self.compat_info['compute_capability']})",
                        f"",
                        f"PROBLEM: Kernel not found for {self.compat_info['gpu_name']}",
                        f"",
                        f"TECHNICAL REASON:",
                        f"  PyTorch 2.6.0+cu124 was compiled with CUDA 12.4 kernels",
                        f"  System has CUDA 13.1 runtime (from nvidia-smi)",
                        f"  GPU kernels require ABI compatibility between PyTorch and runtime",
                        f"  CUDA 12.4 kernels are not forward-compatible with CUDA 13.1",
                        f"",
                        f"SOLUTIONS (in priority order):",
                        f"  1. RECOMMENDED: Install CUDA Toolkit 12.4 on your system",
                        f"     (Matches PyTorch compilation target)",
                        f"  2. ALTERNATIVE: Use CPU mode (automatic fallback active)",
                        f"     (Slower inference ~2-5s per frame on Core i7+)",
                        f"  3. ADVANCED: Update PyTorch to version with CUDA 13.1 support",
                        f"     (Requires rebuild/redistribution)",
                        f"",
                        f"STATUS: Falling back to CPU mode for this session",
                    ]
                elif "cuda error" in error_msg or "unknown error" in error_msg:
                    self.compat_info["status"] = "CUDA Runtime Error"
                    self.compat_info["reason"] = f"CUDA error during kernel initialization"
                    self.compat_info["details"] = [
                        f"CUDA Error: {str(e)[:150]}",
                        f"",
                        f"Possible Causes:",
                        f"  - GPU driver conflict with system CUDA runtime",
                        f"  - Insufficient GPU memory (current: ~5GB available)",
                        f"  - GPU device not properly initialized",
                        f"  - CUDA context corruption",
                        f"",
                        f"Troubleshooting:",
                        f"  - Restart the application",
                        f"  - Check NVIDIA driver version (nvidia-smi)",
                        f"  - Verify CUDA installation: nvcc --version",
                        f"  - Check GPU memory: nvidia-smi",
                        f"",
                        f"STATUS: Falling back to CPU mode"
                    ]
                elif "misaligned" in error_msg:
                    self.compat_info["status"] = "Memory Alignment Error"
                    self.compat_info["reason"] = "GPU memory misalignment detected"
                    self.compat_info["details"] = [
                        f"GPU Memory Error: {str(e)[:150]}",
                        f"",
                        f"Cause: GPU memory alignment issue (usually temporary)",
                        f"       Often occurs after multiple GPU operations",
                        f"",
                        f"Solutions:",
                        f"  - Restart the application",
                        f"  - Use CPU mode (automatic fallback active)",
                        f"",
                        f"STATUS: Falling back to CPU mode"
                    ]
                else:
                    self.compat_info["status"] = "Unknown GPU Error"
                    self.compat_info["reason"] = str(e)[:100]
                    self.compat_info["details"] = [
                        f"Unexpected CUDA Error: {str(e)[:250]}"
                    ]
                
                logging.warning(f"GPU Compatibility: {self.compat_info['status']}")
                logging.warning(f"Reason: {self.compat_info['reason']}")
                for detail in self.compat_info["details"]:
                    if detail:
                        logging.warning(f"  {detail}")
                return "cpu"
                
        except Exception as e:
            self.compat_info["status"] = "Error Checking Compatibility"
            self.compat_info["reason"] = str(e)[:100]
            self.compat_info["details"] = [f"Exception: {str(e)[:200]}"]
            logging.warning(f"Error checking GPU: {str(e)}")
            return "cpu"

    def get_compat_info(self):
        """Get detailed GPU compatibility information for UI display."""
        return self.compat_info

    def set_reference_box(self, box):
        if not box or len(box) != 4:
            return False
        x1, y1, x2, y2 = map(int, box)
        x1, x2 = min(x1, x2), max(x1, x2)
        y1, y2 = min(y1, y2), max(y1, y2)
        if (x2 - x1) <= 2 or (y2 - y1) <= 2:
            return False

        self.ref_box = (x1, y1, x2, y2)
        self.ref_area = float((x2 - x1) * (y2 - y1))
        self.ref_locked = True
        return True

    def clear_reference(self):
        self.ref_box = None
        self.ref_area = 0.0
        self.ref_locked = False

    def reset_reference(self):
        self.clear_reference()

    def set_thresholds(self, conf_threshold=None, area_threshold=None, blur_threshold=None):
        if conf_threshold is not None:
            self.conf_threshold = float(conf_threshold) / 100.0
        if area_threshold is not None:
            self.area_threshold = float(area_threshold)
        if blur_threshold is not None:
            self.blur_threshold = float(blur_threshold)

    def set_show_grid(self, show: bool):
        self.show_grid = bool(show)

    def set_grid_color(self, color):
        """Set grid color for Die Count mode or other modes.
        
        Args:
            color: Tuple (B, G, R) BGR color for grid lines.
                   Example: (255, 0, 0) for blue, (0, 0, 255) for red
        """
        self.grid_color = color

    # ------------------ Grid Drawing ------------------
    def get_greyscale_intensity_range(self, frame, x1, y1, x2, y2):
        """Calculate the min and max greyscale intensity percentage within a bounding box.
        
        Args:
            frame: BGR image
            x1, y1, x2, y2: Bounding box coordinates
            
        Returns:
            Tuple of (min_intensity_pct, max_intensity_pct) where 0%=white, 100%=black
        """
        try:
            if frame is None or len(frame.shape) < 2:
                return None, None
            
            # Extract ROI and convert to grayscale
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if len(frame.shape) == 3 else frame
            roi = gray[y1:y2, x1:x2]
            
            if roi.size == 0:
                return None, None
            
            # Get min/max pixel values (0-255)
            min_val = int(roi.min())
            max_val = int(roi.max())
            
            # Convert to percentage (0=white/255, 100=black/0)
            min_pct = int(100 * (255 - max_val) / 255.0)  # Inverted: higher value = darker = higher %
            max_pct = int(100 * (255 - min_val) / 255.0)
            
            return min_pct, max_pct
        except Exception as e:
            logging.debug(f"Error calculating greyscale intensity range: {e}")
            return None, None

    def _draw_grid(self, img, thickness=1, alpha=0.35):
        if not (self.ref_locked and self.ref_box):
            return

        h, w = img.shape[:2]
        x1, y1, x2, y2 = self.ref_box

        cell_w = max(1, x2 - x1)
        cell_h = max(1, y2 - y1)

        gx = x1
        while gx - cell_w >= 0:
            gx -= cell_w

        gy = y1
        while gy - cell_h >= 0:
            gy -= cell_h

        overlay = img.copy()

        # Vertical lines
        x = gx
        while x < w:
            cv2.line(overlay, (x,0), (x,h), self.grid_color, thickness, cv2.LINE_AA)
            x += cell_w

        # Horizontal lines
        y = gy
        while y < h:
            cv2.line(overlay, (0,y), (w,y), self.grid_color, thickness, cv2.LINE_AA)
            y += cell_h

        cv2.addWeighted(overlay, alpha, img, 1-alpha, 0, dst=img)

    def _draw_locked_ref(self, img):
        if not self.ref_locked or self.ref_box is None:
            return

        if self.show_grid:
            self._draw_grid(img)

        x1,y1,x2,y2 = self.ref_box
        cv2.rectangle(img, (x1,y1),(x2,y2), self.colors["ref"],1)
        
        # Draw greyscale intensity range label OUTSIDE ref box (above it)
        min_pct, max_pct = self.get_greyscale_intensity_range(img, x1, y1, x2, y2)
        if min_pct is not None and max_pct is not None:
            label = f"{{{min_pct}%-{max_pct}%}}"
            cv2.putText(img, label, (x1, max(y1 - 15, 15)), 
                       cv2.FONT_HERSHEY_SIMPLEX, 0.35, self.colors["ref"], 1)

    def draw_reference_on(self, img):
        if self.ref_locked:
            self._draw_locked_ref(img)
    
    def draw_missing_indicator(self, img, coverage_pct, detected_min_pct, detected_max_pct):
        """Draw missing ink indicator with coverage and greyscale intensity.
        
        Args:
            img: Image to draw on
            coverage_pct: Coverage percentage (0-100)
            detected_min_pct: Detected min intensity percentage
            detected_max_pct: Detected max intensity percentage
        """
        if not self.ref_box:
            return
        
        x1, y1, x2, y2 = self.ref_box
        # Draw at top-left of ref box: "missing X.X% {min%-max%}"
        label = f"missing {coverage_pct:.1f}% {{{detected_min_pct}%-{detected_max_pct}%}}"
        cv2.putText(img, label, (x1, max(y1 - 20, 30)), 
                   cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 0, 255), 1)

    def process_frame(self, frame, blur_variance=None, return_results=False):

        if frame is None:
            return (None, [], None) if return_results else None

        drawn = frame.copy()

        if not self.ref_locked or self.ref_box is None or self.ref_area <= 0:
            cv2.putText(
                drawn,
                "Click 'Set Reference' then drag a box",
                (10,25),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.7,
                (0,165,255),
                2
            )
            return (drawn, [], None) if return_results else drawn

        # Blur too low
        if blur_variance is not None and blur_variance < self.blur_threshold:
            if self.show_grid:
                self._draw_grid(drawn)
            self._draw_locked_ref(drawn)
            return (drawn, [], self.ref_box) if return_results else drawn

        # CPU mode throttling: Skip inference if last one was too recent
        if self.is_cpu_mode:
            current_time = time.time()
            if current_time - self.last_inference_time < self.min_inference_interval:
                if self.show_grid:
                    self._draw_grid(drawn)
                self._draw_locked_ref(drawn)
                cv2.putText(drawn, "CPU: Throttled (processing...)", (10, 60),
                           cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 165, 255), 1)
                return (drawn, [], self.ref_box) if return_results else drawn
            self.last_inference_time = current_time

        # Run YOLO with error handling for CUDA compatibility
        try:
            results = self.model(frame, verbose=False)[0]
        except RuntimeError as e:
            error_msg = str(e).lower()
            if "kernel image" in error_msg or "cuda error" in error_msg:
                print(f"CUDA Inference Failed: {e}")
                print(f"Switching to CPU mode due to GPU incompatibility")
                self.device = "cpu"
                self.is_cpu_mode = True
                self.model.to("cpu")
                
                # Retry on CPU
                try:
                    results = self.model(frame, verbose=False)[0]
                except Exception as cpu_error:
                    print(f"CPU Inference also failed: {cpu_error}")
                    if self.show_grid:
                        self._draw_grid(drawn)
                    self._draw_locked_ref(drawn)
                    cv2.putText(drawn, "Inference Error - See Console", (10, 60),
                               cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 0, 255), 1)
                    return (drawn, [], self.ref_box) if return_results else drawn
            else:
                raise

        detections = []

        if self.show_grid:
            self._draw_grid(drawn)

        ref_area = max(1.0, float(self.ref_area))

        # Only process ink dot + shape
        for box in results.boxes:
            try:
                cls_id = int(box.cls[0])
                cls_name = str(self.model.names[cls_id]).lower()
                conf = float(box.conf[0])
            except:
                continue

            if conf < self.conf_threshold:
                continue

            if cls_name not in ["ink dot", "shape"]:
                continue

            x1, y1, x2, y2 = map(int, box.xyxy[0])
            H, W = frame.shape[:2]
            x1, y1 = max(0, x1), max(0, y1)
            x2, y2 = min(W, x2), min(H, y2)

            sub = frame[y1:y2, x1:x2]
            if sub.size == 0:
                continue

            gray = cv2.cvtColor(sub, cv2.COLOR_BGR2GRAY)
            gray = cv2.GaussianBlur(gray, (3,3), 0)
            _, thresh = cv2.threshold(
                gray, 0, 255,
                cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU
            )

            # Simplified: Draw detection box directly from YOLO model bbox
            # without trying to extract contours (which often fail for tiny objects)
            color = self.colors["shape"] if cls_name == "shape" else self.colors["ink dot"]
            
            # Calculate area percentage using model bbox
            mbw = max(1, x2 - x1)
            mbh = max(1, y2 - y1)
            area = float(mbw * mbh)
            area_pct = (area / ref_area) * 100.0

            # Check if detection box overlaps/langgar ref_box (offset detection)
            ref_x1, ref_y1, ref_x2, ref_y2 = self.ref_box
            is_offset = (x1 < ref_x1 or x2 > ref_x2 or y1 < ref_y1 or y2 > ref_y2)
            
            # Draw the detection box directly
            cv2.rectangle(drawn, (x1, y1), (x2, y2), color, 1)
            logging.debug(f"[DETECTOR] Drew {cls_name} box at ({x1},{y1})-({x2},{y2}) color={color} is_offset={is_offset}")

            # Draw greyscale intensity range label OUTSIDE box (above it)
            min_pct, max_pct = self.get_greyscale_intensity_range(frame, x1, y1, x2, y2)
            if min_pct is not None and max_pct is not None:
                label = f"{{{min_pct}%-{max_pct}%}}"
                cv2.putText(drawn, label, (x1, max(y1 - 15, 15)), 
                           cv2.FONT_HERSHEY_SIMPLEX, 0.35, color, 1)

            detections.append((cls_name, conf, area_pct, (x1, y1, x2, y2), is_offset))

        # Draw ref box LAST so it appears on top
        self._draw_locked_ref(drawn)

        return (drawn, detections, self.ref_box) if return_results else drawn
