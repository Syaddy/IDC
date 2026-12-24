import argparse
import os
import sys
import time
import traceback
import tkinter as tk
from pathlib import Path

import numpy as np

try:
    import tkinter.ttk as ttk
except ImportError:
    ttk = None

try:
    from PIL import Image, ImageTk
except ImportError:
    Image = None
    ImageTk = None

try:
    import cv2
except ImportError:
    cv2 = None

try:
    import tkinter.filedialog as filedialog
except ImportError:
    filedialog = None


def parse_args():
    parser = argparse.ArgumentParser(
        description="Display image, video, or camera capture from VGA or camera sources."
    )
    parser.add_argument(
        "--source",
        default="0",
        help="Video source index or file path. Example: 0, C:/videos/input.mp4, or C:/images/sample.png",
    )
    parser.add_argument(
        "--seconds",
        type=float,
        default=0.0,
        help="How long to display the capture before exiting. Set to 0 for no time limit.",
    )
    parser.add_argument("--width", type=int, default=1920, help="Desired capture width.")
    parser.add_argument("--height", type=int, default=1080, help="Desired capture height.")
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Display processed frames in a local image window.",
    )
    parser.add_argument(
        "--no-gui",
        action="store_true",
        help="Disable the GUI window and keep the console-only preview.",
    )
    return parser.parse_args()


IMAGE_FILE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".tif", ".tiff", ".webp"}


def is_image_file_path(source):
    if source is None:
        return False

    candidate = Path(str(source)).expanduser()
    if not candidate.exists() or not candidate.is_file():
        return False

    return candidate.suffix.lower() in IMAGE_FILE_EXTENSIONS


def discover_camera_devices(max_devices=10):
    if cv2 is None:
        return []

    devices = []
    backends = []
    for backend in (
        getattr(cv2, "CAP_DSHOW", None),
        getattr(cv2, "CAP_MSMF", None),
        getattr(cv2, "CAP_ANY", None),
    ):
        if backend is not None and backend not in backends:
            backends.append(backend)

    for index in range(max_devices):
        for backend in backends + [None]:
            try:
                if backend is None:
                    cap = cv2.VideoCapture(index)
                else:
                    cap = cv2.VideoCapture(index, backend)
            except Exception:
                continue

            if cap.isOpened():
                devices.append(index)
                cap.release()
                break

    return devices


def open_capture(source):
    if cv2 is None:
        raise RuntimeError("OpenCV is not installed. Run: python -m pip install -r requirements.txt")

    source_value = str(source).strip()
    if not source_value or source_value.lower() == "auto":
        cameras = discover_camera_devices()
        if not cameras:
            raise RuntimeError("No camera devices were detected. Connect a camera and try again.")
        source_value = str(cameras[0])

    if is_image_file_path(source_value):
        image = cv2.imread(source_value, cv2.IMREAD_COLOR)
        if image is None:
            raise RuntimeError(f"Unable to read image source: {source}")
        return image

    try:
        source_index = int(source_value)
    except ValueError:
        cap = cv2.VideoCapture(source_value)
    else:
        cap = None
        for backend in (
            getattr(cv2, "CAP_DSHOW", None),
            getattr(cv2, "CAP_MSMF", None),
            getattr(cv2, "CAP_ANY", None),
            None,
        ):
            if backend is None:
                cap = cv2.VideoCapture(source_index)
            else:
                cap = cv2.VideoCapture(source_index, backend)
            if cap.isOpened():
                break
            cap.release()
            cap = None

    if cap is None or not cap.isOpened():
        raise RuntimeError(f"Unable to open capture source: {source}")

    return cap


def prepare_capture(cap, width, height):
    if isinstance(cap, np.ndarray):
        return

    if width and height:
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
        cap.set(cv2.CAP_PROP_FPS, 30)


def camera_in_use_warning(source):
    """Return a user-friendly warning when the camera is already busy."""
    return (
        f"Status: camera {source} may be in use by another app. "
        "Close any camera or video app, then retry."
    )


def is_blank_frame(frame, darkness_threshold=15, variation_threshold=8, min_non_black_ratio=0.002):
    """Return True only when the frame is effectively black/no signal."""
    if frame is None:
        return True

    try:
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    except cv2.error:
        return True

    mean_value = float(gray.mean())
    std_value = float(gray.std())
    max_value = float(gray.max())
    non_black_mask = gray > 20
    non_black_pixels = int(cv2.countNonZero(non_black_mask.astype(np.uint8)))
    non_black_ratio = float(non_black_pixels / gray.size)

    if max_value > 40 and std_value > variation_threshold:
        return False

    if non_black_ratio >= min_non_black_ratio:
        return False

    return mean_value < darkness_threshold


def preprocess_frame(frame):
    if frame is None:
        return None

    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    gray = cv2.GaussianBlur(gray, (3, 3), 0)
    _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return binary


def crop_frame_to_roi(frame, roi):
    """Return the selected ROI from a frame using (x1, y1, x2, y2) coordinates."""
    if frame is None or roi is None:
        return frame

    x1, y1, x2, y2 = roi
    x1, x2 = sorted((int(x1), int(x2)))
    y1, y2 = sorted((int(y1), int(y2)))

    height, width = frame.shape[:2]
    x1 = max(0, min(x1, width - 1))
    x2 = max(0, min(x2, width))
    y1 = max(0, min(y1, height - 1))
    y2 = max(0, min(y2, height))

    if x2 <= x1 or y2 <= y1:
        return frame.copy()

    return frame[y1:y2, x1:x2].copy()


def run_text_capture(cap, args):
    if isinstance(cap, np.ndarray):
        if args.debug:
            cv2.imshow("Capture Preview", cap)
            cv2.waitKey(0)
            cv2.destroyAllWindows()
        else:
            print("Image source loaded.")
        return 0

    print(f"Previewing source: {args.source}")
    start_time = time.time()

    try:
        while not has_time_limit(args.seconds) or time.time() - start_time < args.seconds:
            ok, frame = cap.read()
            if not ok:
                print("No frame received from source. Check the capture device and source index.")
                break

            cv2.imshow("Capture Preview", frame)
            if cv2.waitKey(1) & 0xFF == 27:
                break
    finally:
        cv2.destroyAllWindows()

    return 0


def run_gui_capture(cap, args):
    if tk is None:
        raise RuntimeError("tkinter is unavailable in this Python build.")

    root = tk.Tk()
    root.title("Capture Preview")
    root.geometry("1000x650")
    root.configure(bg="#111827")

    preview_canvas = tk.Canvas(root, width=960, height=540, bg="black", highlightthickness=1, highlightbackground="#60a5fa")
    preview_canvas.pack(padx=12, pady=12, expand=True, fill="both")

    controls = tk.Frame(root, bg="#111827")
    controls.pack(fill="x", padx=12, pady=(0, 12))

    source_var = tk.StringVar(value=str(args.source))
    source_entry = tk.Entry(controls, textvariable=source_var, width=30)
    source_entry.pack(side="left", padx=(0, 8))

    status_var = tk.StringVar(value="Status: waiting for source selection")
    status_label = tk.Label(root, textvariable=status_var, bg="#111827", fg="#dbeafe", anchor="w")
    status_label.pack(fill="x", padx=12, pady=(0, 12))

    active_capture = [cap]
    stop_requested = [False]

    def select_source():
        selected = source_var.get().strip()
        if not selected:
            status_var.set("Status: no source selected")
            return
        try:
            if active_capture[0] is not None and hasattr(active_capture[0], "release"):
                active_capture[0].release()
            active_capture[0] = open_capture(selected)
            prepare_capture(active_capture[0], args.width, args.height)
            status_var.set(f"Status: source opened: {selected}")
        except RuntimeError as exc:
            status_var.set(f"Status: unable to open source: {exc}")

    def upload_file():
        if filedialog is None:
            status_var.set("Status: file picker unavailable")
            return
        file_path = filedialog.askopenfilename(
            title="Select image or video",
            filetypes=[
                ("Media files", "*.png *.jpg *.jpeg *.bmp *.gif *.mp4 *.avi *.mov *.mkv *.wmv *.webm"),
                ("All files", "*.*"),
            ],
        )
        if file_path:
            source_var.set(file_path)
            select_source()

    upload_button = tk.Button(controls, text="Upload", command=upload_file, bg="#14b8a6", fg="white", padx=10)
    upload_button.pack(side="left", padx=(0, 8))

    select_button = tk.Button(controls, text="Select", command=select_source, bg="#2563eb", fg="white", padx=12)
    select_button.pack(side="left")

    def close_window():
        stop_requested[0] = True
        if active_capture[0] is not None and hasattr(active_capture[0], "release"):
            active_capture[0].release()
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", close_window)

    def update_preview():
        if stop_requested[0]:
            return

        capture = active_capture[0]
        if isinstance(capture, np.ndarray):
            frame = capture
        elif capture is not None:
            ok, frame = capture.read()
            if not ok:
                root.after(100, update_preview)
                return
        else:
            root.after(100, update_preview)
            return

        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        pil_image = Image.fromarray(rgb)
        canvas_width = preview_canvas.winfo_width()
        canvas_height = preview_canvas.winfo_height()
        if canvas_width > 1 and canvas_height > 1:
            pil_image.thumbnail((canvas_width, canvas_height))
        photo = ImageTk.PhotoImage(pil_image)
        preview_canvas.delete("all")
        preview_canvas.create_image(canvas_width // 2, canvas_height // 2, image=photo, anchor="center")
        preview_canvas.image = photo

        root.after(100, update_preview)

    update_preview()
    root.mainloop()
    return 0


def has_time_limit(seconds):
    if seconds is None:
        return False
    try:
        return float(seconds) > 0.0
    except (TypeError, ValueError):
        return False


def main():
    args = parse_args()

    try:
        if cv2 is None:
            print(
                "OpenCV missing. Install dependencies with: python -m pip install -r requirements.txt",
                file=sys.stderr,
            )
            return 1

        if args.no_gui:
            try:
                cap = open_capture(args.source)
            except RuntimeError as exc:
                print(f"Capture setup failed: {exc}", file=sys.stderr)
                return 1
            prepare_capture(cap, args.width, args.height)
            try:
                return run_text_capture(cap, args)
            finally:
                if hasattr(cap, "release"):
                    cap.release()
                if args.debug:
                    cv2.destroyAllWindows()

        return run_gui_capture(None, args)
    except Exception as exc:
        print(f"Launch failed: {exc}", file=sys.stderr)
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
