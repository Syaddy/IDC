import argparse
import importlib.util
import io
import os
import shutil
import sys
import threading
import time
import traceback
import tkinter as tk
from pathlib import Path

import numpy as np

try:
    import tkinter.ttk as ttk
except ImportError:  # pragma: no cover
    ttk = None

try:
    import tkinter.filedialog as filedialog
except ImportError:  # pragma: no cover
    filedialog = None

try:
    from PIL import Image, ImageTk
except ImportError:  # pragma: no cover
    Image = None
    ImageTk = None

try:
    import cv2
except ImportError:  # pragma: no cover
    cv2 = None

try:
    import requests
except ImportError:  # pragma: no cover
    requests = None


AZURE_READ_API_VERSION = "2024-02-01"
DEFAULT_AZURE_ENDPOINT = "https://computer-vision-ue2x1q.cognitiveservices.azure.com"
DEFAULT_AZURE_KEY = "8fdc43f8812c446086432837f001f3e1"
DEFAULT_OCR_ENGINE = "azure"
OCR_ENGINE_OPTIONS = ("azure", "paddle")
_PADDLE_IMPORT_FAILURE = None
_PADDLE_MODEL = None


def _candidate_paddle_model_dirs():
    root = Path(__file__).resolve().parent
    candidates = []

    env_values = [
        os.environ.get("PADDLEOCR_MODEL_DIR"),
        os.environ.get("PADDLEOCR_DET_MODEL_DIR"),
        os.environ.get("PADDLEOCR_REC_MODEL_DIR"),
        os.environ.get("PADDLEOCR_CLS_MODEL_DIR"),
    ]
    for value in env_values:
        if value:
            candidates.append(Path(value).expanduser())

    candidates.extend(
        [
            root / "ch_PP-OCRv3_det_infer",
            root / "ch_PP-OCRv3_rec_infer",
            root / "ch_ppocr_mobile_v2.0_cls_infer",
            root / "PaddleOCR-main",
            root / "PaddleOCR",
            Path.home() / ".paddleocr",
            Path.home() / ".paddleocr" / "models",
        ]
    )

    unique = []
    seen = set()
    for candidate in candidates:
        try:
            resolved = candidate.resolve()
        except Exception:
            resolved = candidate
        if str(resolved) not in seen:
            seen.add(str(resolved))
            unique.append(resolved)
    return unique


def _looks_like_inference_model_dir(path):
    if not path or not path.exists() or not path.is_dir():
        return False
    model_file = path / "inference.pdmodel"
    params_file = path / "inference.pdiparams"
    return model_file.exists() and params_file.exists()


def _find_local_paddle_model_subdir(base_dir, hints):
    if base_dir is None:
        return None

    if _looks_like_inference_model_dir(base_dir):
        lower = base_dir.name.lower()
        if any(hint in lower for hint in hints):
            return str(base_dir)
        return None

    try:
        children = sorted(base_dir.iterdir(), key=lambda p: p.name.lower())
    except Exception:
        return None

    for child in children:
        if not child.is_dir():
            continue
        lower = child.name.lower()
        if any(hint in lower for hint in hints) and _looks_like_inference_model_dir(child):
            return str(child)

    return None


def resolve_local_paddle_model_paths():
    resolved = {"det": None, "rec": None, "cls": None}

    direct = {
        "det": os.environ.get("PADDLEOCR_DET_MODEL_DIR") or os.environ.get("PADDLEOCR_MODEL_DIR"),
        "rec": os.environ.get("PADDLEOCR_REC_MODEL_DIR"),
        "cls": os.environ.get("PADDLEOCR_CLS_MODEL_DIR"),
    }
    for role, value in direct.items():
        if value:
            candidate = Path(value).expanduser()
            if candidate.exists() and candidate.is_dir():
                resolved[role] = str(candidate)

    if all(resolved.values()):
        return resolved

    base_dirs = _candidate_paddle_model_dirs()
    for role, hints in {
        "det": ["det", "detection"],
        "rec": ["rec", "recognition"],
        "cls": ["cls", "classify", "angle"],
    }.items():
        if resolved[role] is not None:
            continue
        for base_dir in base_dirs:
            found = _find_local_paddle_model_subdir(base_dir, hints)
            if found is not None:
                resolved[role] = found
                break

    for role in ("det", "rec", "cls"):
        if resolved[role] is None:
            for base_dir in base_dirs:
                if _looks_like_inference_model_dir(base_dir) and any(
                    token in str(base_dir).lower() for token in (role, "det" if role == "det" else "")
                ):
                    resolved[role] = str(base_dir)
                    break

    return resolved


def normalize_ocr_engine(ocr_engine=None):
    value = str(ocr_engine or DEFAULT_OCR_ENGINE).strip().lower()
    if value in {"azure", "azure_ocr", "azureocr"}:
        return "azure"
    if value in {"paddle", "paddleocr", "paddle_ocr"}:
        return "paddle"
    return DEFAULT_OCR_ENGINE


def get_ui_ocr_engine_name(value):
    if value is None:
        return DEFAULT_OCR_ENGINE
    normalized = str(value).strip()
    return {"Azure OCR": "azure", "Paddle OCR": "paddle"}.get(normalized, normalize_ocr_engine(normalized))


def get_ocr_display_name(ocr_engine=None):
    engine = normalize_ocr_engine(ocr_engine)
    return "Azure OCR" if engine == "azure" else "Paddle OCR"


def _ensure_paddle_runtime_is_valid():
    if "paddleocr" in sys.modules and sys.modules["paddleocr"] is not None:
        return True

    paddle_spec = importlib.util.find_spec("paddle")
    if paddle_spec is None:
        raise RuntimeError("Paddle runtime is not installed. Install paddlepaddle*.whl first.")

    paddle_origin = (getattr(paddle_spec, "origin", "") or "").lower()
    if "site-packages" not in paddle_origin and "dist-packages" not in paddle_origin:
        raise RuntimeError(
            "Paddle was resolved from a local/source directory. Install paddlepaddle*.whl first."
        )

    return True


def build_paddle_ocr_model():
    global _PADDLE_MODEL, _PADDLE_IMPORT_FAILURE

    if _PADDLE_MODEL is not None:
        return _PADDLE_MODEL

    if _PADDLE_IMPORT_FAILURE is not None:
        raise _PADDLE_IMPORT_FAILURE

    try:
        _ensure_paddle_runtime_is_valid()

        from paddleocr import PaddleOCR

        local_paths = resolve_local_paddle_model_paths()
        kwargs = {
            "lang": "ch",
            "use_angle_cls": True,
            "show_log": False,
        }

        det_path = os.environ.get("PADDLEOCR_DET_MODEL_DIR") or os.environ.get("PADDLEOCR_MODEL_DIR")
        rec_path = os.environ.get("PADDLEOCR_REC_MODEL_DIR")
        cls_path = os.environ.get("PADDLEOCR_CLS_MODEL_DIR")

        if det_path:
            det_path = str(Path(det_path).expanduser())
        else:
            det_path = local_paths.get("det")

        if rec_path:
            rec_path = str(Path(rec_path).expanduser())
        else:
            rec_path = local_paths.get("rec")

        if cls_path:
            cls_path = str(Path(cls_path).expanduser())
        else:
            cls_path = local_paths.get("cls")

        if det_path and _looks_like_inference_model_dir(Path(det_path)):
            kwargs["det_model_dir"] = det_path
        if rec_path and _looks_like_inference_model_dir(Path(rec_path)):
            kwargs["rec_model_dir"] = rec_path
        if cls_path and _looks_like_inference_model_dir(Path(cls_path)):
            kwargs["cls_model_dir"] = cls_path

        model = PaddleOCR(**kwargs)

        _PADDLE_MODEL = model
        return model

    except Exception as exc:
        _PADDLE_IMPORT_FAILURE = exc
        raise RuntimeError(
            f"Failed to initialize PaddleOCR: {exc}"
        ) from exc


def get_paddle_ocr_failure_detail(exc):
    message = str(exc or "")
    lowered = message.lower()
    if "model hosting" in lowered or "network connection" in lowered or "hoster" in lowered:
        return (
            "Paddle model download is blocked by the company network or proxy. "
            "Allow outbound HTTPS access to huggingface.co, modelscope.cn, aistudio.baidu.com, "
            "and paddle-model-ecology.bj.bcebos.com, or set HTTP_PROXY / HTTPS_PROXY before launching the app."
        )
    return f"Paddle OCR failed: {exc}"


def get_ocr_ready_status(ocr_engine=None):
    engine = normalize_ocr_engine(ocr_engine)

    if engine == "azure":
        if requests is None:
            return "Not ready", "requests package missing"
        endpoint, api_key = get_azure_vision_config()
        if not endpoint or not api_key:
            return "Not ready", "Azure endpoint/key missing"
        return "Ready", "Azure OCR configured"

    try:
        _ = build_paddle_ocr_model()
    except Exception as exc:
        return "Not ready", get_paddle_ocr_failure_detail(exc)

    return "Ready", "Paddle OCR initialized"


def get_paddle_ocr_model():
    try:
        return build_paddle_ocr_model()
    except Exception:
        return None


def paddle_read_image_bytes(image_bytes):
    if image_bytes is None or not image_bytes:
        return "", 0.0

    if Image is None:
        return "", 0.0

    model = get_paddle_ocr_model()
    if model is None:
        return "", 0.0

    try:
        image = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        result = model.ocr(np.asarray(image), cls=True)
    except Exception:
        return "", 0.0

    texts = []
    confs = []

    for page in result or []:
        if not isinstance(page, list):
            continue
        for item in page:
            if not isinstance(item, (list, tuple)) or len(item) < 2:
                continue
            details = item[1]
            if not isinstance(details, (list, tuple)) or len(details) < 2:
                continue
            if not isinstance(details[0], str):
                continue

            text = str(details[0]).strip()
            try:
                conf = float(details[1])
            except (TypeError, ValueError):
                conf = 0.0

            if text:
                texts.append(text)
                confs.append(conf)

    if not texts:
        return "", 0.0

    avg_conf = float(sum(confs) / len(confs)) if confs else 0.0
    return " ".join(texts), avg_conf


def get_azure_vision_config(endpoint=None, api_key=None):
    resolved_endpoint = (endpoint or os.environ.get("AZURE_VISION_ENDPOINT") or DEFAULT_AZURE_ENDPOINT).strip().rstrip("/")
    resolved_key = (api_key or os.environ.get("AZURE_VISION_KEY") or DEFAULT_AZURE_KEY).strip()
    return resolved_endpoint, resolved_key


def azure_read_image_bytes(image_bytes, endpoint=None, api_key=None):
    if requests is None:
        return "", 0.0

    resolved_endpoint, resolved_key = get_azure_vision_config(endpoint, api_key)
    if not resolved_endpoint or not resolved_key:
        return "", 0.0

    url = (
        f"{resolved_endpoint}/computervision/imageanalysis:analyze"
        f"?features=read&model-version=latest&api-version={AZURE_READ_API_VERSION}"
    )
    headers = {
        "Ocp-Apim-Subscription-Key": resolved_key,
        "Content-Type": "application/octet-stream",
    }

    try:
        response = requests.post(url, headers=headers, data=image_bytes, timeout=30)
        response.raise_for_status()
        payload = response.json()
    except Exception:
        return "", 0.0

    blocks = payload.get("readResult", {}).get("blocks", [])
    lines = []
    confs = []

    for block in blocks:
        for line in block.get("lines", []):
            text = str(line.get("text") or "").strip()
            if not text:
                continue

            words = line.get("words") or []
            word_confs = []
            for word in words:
                value = word.get("confidence")
                if isinstance(value, (int, float)):
                    word_confs.append(float(value))

            lines.append(text)
            if word_confs:
                confs.append(sum(word_confs) / len(word_confs))
            else:
                confs.append(0.0)

    if not lines:
        return "", 0.0

    text = " ".join(lines).strip()
    avg_conf = float(sum(confs) / len(confs)) if confs else 0.0
    return text, avg_conf


def parse_args():
    parser = argparse.ArgumentParser(
        description=(
            "Read image/video data from a VGA capture card, uploaded media, or camera source at HD 1080 and "
            "extract text from the incoming frames with Azure OCR or Paddle OCR."
        )
    )
    parser.add_argument(
        "--source",
        default="0",
        help="Video source index or file path. Example: 0, C:/videos/input.mp4, or C:/images/sample.png",
    )
    parser.add_argument(
        "--ocr-engine",
        choices=["azure", "paddle"],
        default=DEFAULT_OCR_ENGINE,
        help="OCR engine to use. Azure OCR is the default; Paddle OCR is also available.",
    )
    parser.add_argument(
        "--seconds",
        type=float,
        default=0.0,
        help="How long to capture text before exiting. Set to 0 for no time limit.",
    )
    parser.add_argument(
        "--output",
        default="output.txt",
        help="Where to save recognized words.",
    )
    parser.add_argument(
        "--width",
        type=int,
        default=1920,
        help="Desired capture width for HD 1080 source.",
    )
    parser.add_argument(
        "--height",
        type=int,
        default=1080,
        help="Desired capture height for HD 1080 source.",
    )
    parser.add_argument(
        "--azure-endpoint",
        "--azure-url",
        dest="azure_endpoint",
        default=os.environ.get("AZURE_VISION_ENDPOINT", DEFAULT_AZURE_ENDPOINT),
        help="Azure Computer Vision endpoint URL, for example: https://<resource>.cognitiveservices.azure.com",
    )
    parser.add_argument(
        "--azure-key",
        default=os.environ.get("AZURE_VISION_KEY", DEFAULT_AZURE_KEY),
        help="Azure Computer Vision subscription key.",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Display processed frames in a local image window.",
    )
    parser.add_argument(
        "--paddle-model-dir",
        default=os.environ.get("PADDLEOCR_MODEL_DIR"),
        help="Optional local PaddleOCR model directory to use offline. Example: C:/models/PP-OCRv3/ or C:/models/inference/PP-OCRv3_mobile_det_infer/",
    )
    parser.add_argument(
        "--paddle-det-model-dir",
        default=os.environ.get("PADDLEOCR_DET_MODEL_DIR"),
        help="Optional local PaddleOCR detection model directory.",
    )
    parser.add_argument(
        "--paddle-rec-model-dir",
        default=os.environ.get("PADDLEOCR_REC_MODEL_DIR"),
        help="Optional local PaddleOCR recognition model directory.",
    )
    parser.add_argument(
        "--paddle-cls-model-dir",
        default=os.environ.get("PADDLEOCR_CLS_MODEL_DIR"),
        help="Optional local PaddleOCR classification model directory.",
    )
    parser.add_argument(
        "--no-gui",
        action="store_true",
        help="Disable the GUI window and keep the original console-only output.",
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


def extract_text(frame, endpoint=None, api_key=None, ocr_engine=None):
    if frame is None:
        return "", 0.0

    try:
        ok, encoded = cv2.imencode(".png", np.asarray(frame))
    except Exception:
        return "", 0.0

    if not ok:
        return "", 0.0

    engine = normalize_ocr_engine(ocr_engine)
    image_bytes = encoded.tobytes()

    if engine == "paddle":
        return paddle_read_image_bytes(image_bytes)

    return azure_read_image_bytes(image_bytes, endpoint=endpoint, api_key=api_key)


def save_text(output_path, lines):
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as file:
        file.write("\n".join(lines))
        if lines:
            file.write("\n")


def collect_detected_line(collected_lines, text):
    if not text:
        return collected_lines
    if not collected_lines or collected_lines[-1] != text:
        collected_lines.append(text)
    return collected_lines


def normalize_result(result):
    if isinstance(result, tuple):
        return result[0], result[1]
    return result, 0.0


def should_send_live_roi(last_sent_at, min_interval_seconds=1.0):
    if last_sent_at is None:
        return True
    return (time.monotonic() - last_sent_at) >= min_interval_seconds


def has_time_limit(seconds):
    if seconds is None:
        return False
    try:
        return float(seconds) > 0.0
    except (TypeError, ValueError):
        return False


def run_text_capture(cap, args):
    args.ocr_engine = normalize_ocr_engine(getattr(args, "ocr_engine", DEFAULT_OCR_ENGINE))

    if isinstance(cap, np.ndarray):
        processed = preprocess_frame(cap)
        result = extract_text(
            processed,
            endpoint=args.azure_endpoint,
            api_key=args.azure_key,
            ocr_engine=args.ocr_engine,
        )
        text, conf = normalize_result(result)
        if text:
            print("Detected text:")
            if conf:
                print(f"{text} (avg_conf={conf:.1f})")
            else:
                print(text)
            save_text(args.output, [text])
            print(f"Saved extracted text to {args.output}")
        else:
            print("No text was recognized in the image.")
        return 0

    if has_time_limit(args.seconds):
        print(f"Listening to source: {args.source} for {args.seconds} seconds using {get_ocr_display_name(args.ocr_engine)}...")
    else:
        print(f"Listening to source: {args.source} without a time limit using {get_ocr_display_name(args.ocr_engine)}. Close the window or stop the process to end capture.")
    start_time = time.time()
    collected_lines = []

    try:
        while not has_time_limit(args.seconds) or time.time() - start_time < args.seconds:
            ok, frame = cap.read()
            if not ok:
                print("No frame received from source. Check the capture device and source index.")
                break

            processed = preprocess_frame(frame)
            result = extract_text(
                processed,
                endpoint=args.azure_endpoint,
                api_key=args.azure_key,
                ocr_engine=args.ocr_engine,
            )
            text, conf = normalize_result(result)

            if text:
                collect_detected_line(collected_lines, text)
                print("Detected text:")
                if conf:
                    print(f"{text} (avg_conf={conf:.1f})")
                else:
                    print(text)

            if args.debug:
                cv2.imshow("Prober Offset", frame)
                if cv2.waitKey(1) & 0xFF == 27:
                    break

        if collected_lines:
            save_text(args.output, collected_lines)
            print(f"Saved extracted text to {args.output}")
        else:
            print("No text was recognized in the captured frames.")

    finally:
        if args.debug:
            cv2.destroyAllWindows()

    return 0


def run_gui_capture(cap, args):
    if tk is None:
        raise RuntimeError("tkinter is unavailable in this Python build.")

    if cap is None:
        cap = None

    root = tk.Tk()
    root.title("Prober Offset OCR")
    root.geometry("1200x720")
    root.configure(bg="#111827")
    args.ocr_engine = normalize_ocr_engine(getattr(args, "ocr_engine", DEFAULT_OCR_ENGINE))

    form = tk.Frame(root, bg="#111827")
    form.pack(fill="both", expand=True, padx=12, pady=12)

    preview_canvas = tk.Canvas(form, width=820, height=560, bg="black", borderwidth=2, relief="solid", highlightthickness=2, highlightbackground="#60a5fa")
    preview_canvas.grid(row=0, column=0, padx=8, pady=8, sticky="nsew")

    text_panel = tk.Text(form, wrap="word", height=22, width=50, bg="#0f172a", fg="#e2e8f0", padx=12, pady=12)
    text_panel.grid(row=0, column=1, padx=8, pady=8, sticky="nsew")

    camera_options = discover_camera_devices()
    if not camera_options:
        camera_options = [int(str(args.source).strip() or 0)] if str(args.source).strip().isdigit() else [0]

    engine_var = tk.StringVar(value=get_ocr_display_name(args.ocr_engine))
    ocr_frame = tk.Frame(form, bg="#111827")
    ocr_frame.grid(row=1, column=0, columnspan=2, sticky="ew", padx=8, pady=(0, 10))

    ocr_label = tk.Label(ocr_frame, text="OCR engine:", bg="#111827", fg="#e2e8f0")
    ocr_label.pack(side="left", padx=(0, 8))
    ocr_selector = ttk.Combobox(
        ocr_frame,
        textvariable=engine_var,
        values=["Azure OCR", "Paddle OCR"],
        width=18,
        state="readonly",
    ) if ttk is not None else tk.OptionMenu(ocr_frame, engine_var, "Azure OCR", "Paddle OCR")
    ocr_selector.pack(side="left")

    ocr_status_var = tk.StringVar(value="")
    ocr_status_label = tk.Label(ocr_frame, textvariable=ocr_status_var, bg="#111827", fg="#86efac", anchor="w", justify="left")
    ocr_status_label.pack(side="left", padx=(12, 0))

    def refresh_ocr_status():
        args.ocr_engine = get_ui_ocr_engine_name(engine_var.get())
        engine = normalize_ocr_engine(args.ocr_engine)
        ready, message = get_ocr_ready_status(engine)
        color = "#86efac" if ready == "Ready" else "#fca5a5"
        ocr_status_var.set(f"{ready}: {message}")
        ocr_status_label.configure(fg=color)
        return ready

    def on_engine_changed(*_):
        refresh_ocr_status()

    if ttk is not None:
        ocr_selector.bind("<<ComboboxSelected>>", on_engine_changed)
    else:
        engine_var.trace_add("write", on_engine_changed)

    refresh_ocr_status()

    camera_var = tk.StringVar(value=str(args.source if str(args.source).isdigit() else camera_options[0]))
    camera_frame = tk.Frame(form, bg="#111827")
    camera_frame.grid(row=2, column=0, columnspan=2, sticky="ew", padx=8, pady=(0, 10))

    camera_label = tk.Label(camera_frame, text="Source:", bg="#111827", fg="#e2e8f0")
    camera_label.pack(side="left", padx=(0, 8))

    if ttk is not None:
        camera_selector = ttk.Combobox(
            camera_frame,
            textvariable=camera_var,
            values=[str(index) for index in camera_options],
            width=18,
            state="readonly",
        )
    else:
        camera_selector = tk.OptionMenu(camera_frame, camera_var, *[str(index) for index in camera_options])

    camera_selector.pack(side="left")

    upload_selected_path = ""
    upload_row = tk.Frame(form, bg="#111827")
    upload_row.grid(row=3, column=0, columnspan=2, sticky="ew", padx=8, pady=(0, 10))

    def refresh_camera_list():
        nonlocal camera_options
        discovered = discover_camera_devices()
        if discovered:
            camera_options = discovered
        elif str(args.source).strip().isdigit():
            camera_options = [int(str(args.source).strip())]
        else:
            camera_options = [0]

        choices = [str(index) for index in camera_options]
        if ttk is not None:
            camera_selector.configure(values=choices)
        else:
            menu = camera_selector["menu"]
            menu.delete(0, "end")
            for choice in choices:
                menu.add_command(label=choice, command=lambda value=choice: camera_var.set(value))

        if camera_var.get() not in choices:
            camera_var.set(choices[0])

    def upload_media_file():
        nonlocal upload_selected_path

        if filedialog is None:
            status_var.set("Status: file picker unavailable")
            detail_var.set("Detail: tkinter file dialog is not available in this Python build.")
            return

        file_path = filedialog.askopenfilename(
            title="Select image or video to OCR",
            filetypes=[
                ("Media files", "*.png *.jpg *.jpeg *.bmp *.gif *.mp4 *.avi *.mov *.mkv *.wmv *.webm"),
                ("All files", "*.*"),
            ],
        )
        if not file_path:
            return

        upload_selected_path = file_path
        camera_var.set(file_path)
        status_var.set(f"Status: upload selected: {Path(file_path).name}")
        detail_var.set("Detail: source file is ready. Press Select to open it, then draw an ROI and press Send.")

    refresh_button = tk.Button(camera_frame, text="Refresh", command=refresh_camera_list, bg="#1d4ed8", fg="white", padx=8)
    refresh_button.pack(side="left", padx=(8, 0))

    upload_button = tk.Button(upload_row, text="Upload", command=upload_media_file, bg="#14b8a6", fg="white", padx=10)
    upload_button.pack(side="left", padx=(0, 8))

    roi_box = None
    roi_selection_active = False
    temp_roi_box = None
    current_frame = None
    roi_drag_origin = None
    roi_mouse_origin = None
    roi_resize_mode = None
    api_in_progress = False
    continuous_read_enabled = False
    last_live_send_at = None

    def normalize_roi(roi):
        if roi is None:
            return None
        x1, y1, x2, y2 = roi
        return (min(int(x1), int(x2)), min(int(y1), int(y2)), max(int(x1), int(x2)), max(int(y1), int(y2)))

    def canvas_to_frame_coords(x, y):
        if current_frame is None:
            return x, y
        display_w = max(1, preview_canvas.winfo_width())
        display_h = max(1, preview_canvas.winfo_height())
        frame_x = int(x * current_frame.shape[1] / display_w)
        frame_y = int(y * current_frame.shape[0] / display_h)
        return frame_x, frame_y

    def frame_to_canvas_coords(x, y):
        if current_frame is None:
            return x, y
        display_w = max(1, preview_canvas.winfo_width())
        display_h = max(1, preview_canvas.winfo_height())
        canvas_x = int(x * display_w / current_frame.shape[1])
        canvas_y = int(y * display_h / current_frame.shape[0])
        return canvas_x, canvas_y

    def roi_to_canvas_box(roi):
        if roi is None:
            return None
        x1, y1, x2, y2 = normalize_roi(roi)
        return (*frame_to_canvas_coords(x1, y1), *frame_to_canvas_coords(x2, y2))

    def redraw_preview(frame):
        nonlocal temp_roi_box
        preview_canvas.delete("all")
        if frame is not None and Image is not None:
            rgb_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            image = Image.fromarray(rgb_frame)
            image.thumbnail((820, 560))
            photo = ImageTk.PhotoImage(image)
            preview_canvas.config(width=image.width, height=image.height)
            preview_canvas.create_image(0, 0, image=photo, anchor="nw")
            preview_canvas.image = photo

        box_to_draw = temp_roi_box if temp_roi_box is not None else roi_box
        if box_to_draw is not None:
            canvas_box = roi_to_canvas_box(box_to_draw)
            if canvas_box is not None:
                preview_canvas.create_rectangle(*canvas_box, outline="#60a5fa", width=3)

    def start_roi_selection(event):
        nonlocal roi_drag_origin, roi_mouse_origin, roi_resize_mode, temp_roi_box, roi_selection_active
        if current_frame is None:
            return
        x, y = canvas_to_frame_coords(event.x, event.y)

        if roi_box is not None:
            x1, y1, x2, y2 = normalize_roi(roi_box)
            margin = 12
            if x1 <= x <= x2 and y1 <= y <= y2:
                if abs(x - x1) <= margin and abs(y - y1) <= margin:
                    roi_resize_mode = "tl"
                elif abs(x - x2) <= margin and abs(y - y1) <= margin:
                    roi_resize_mode = "tr"
                elif abs(x - x1) <= margin and abs(y - y2) <= margin:
                    roi_resize_mode = "bl"
                elif abs(x - x2) <= margin and abs(y - y2) <= margin:
                    roi_resize_mode = "br"
                elif abs(x - x1) <= margin and y1 <= y <= y2:
                    roi_resize_mode = "left"
                elif abs(x - x2) <= margin and y1 <= y <= y2:
                    roi_resize_mode = "right"
                elif x1 <= x <= x2 and abs(y - y1) <= margin:
                    roi_resize_mode = "top"
                elif x1 <= x <= x2 and abs(y - y2) <= margin:
                    roi_resize_mode = "bottom"
                else:
                    roi_resize_mode = "move"
                roi_mouse_origin = (x, y)
                roi_drag_origin = normalize_roi(roi_box)
                return

        if roi_selection_active:
            temp_roi_box = (x, y, x, y)
            roi_resize_mode = "draw"
            roi_drag_origin = None
            roi_mouse_origin = (x, y)
            return

        if roi_box is not None:
            roi_selection_active = True
            temp_roi_box = (x, y, x, y)
            roi_resize_mode = "draw"
            roi_drag_origin = None
            roi_mouse_origin = (x, y)

    def drag_roi_selection(event):
        nonlocal roi_box, temp_roi_box, roi_drag_origin, roi_mouse_origin
        if current_frame is None:
            return
        x, y = canvas_to_frame_coords(event.x, event.y)

        if roi_resize_mode == "draw" and temp_roi_box is not None:
            x0, y0, _, _ = temp_roi_box
            temp_roi_box = (x0, y0, x, y)
            redraw_preview(current_frame)
            return

        if roi_resize_mode in {"move", "tl", "tr", "bl", "br", "left", "right", "top", "bottom"}:
            if roi_drag_origin is None:
                roi_drag_origin = normalize_roi(roi_box)
            if roi_mouse_origin is None:
                roi_mouse_origin = (x, y)

            original = normalize_roi(roi_drag_origin)
            x1, y1, x2, y2 = original
            start_x, start_y = roi_mouse_origin
            dx = x - start_x
            dy = y - start_y

            if roi_resize_mode == "move":
                roi_box = (x1 + dx, y1 + dy, x2 + dx, y2 + dy)
            elif roi_resize_mode == "tl":
                roi_box = (x, y, x2, y2)
            elif roi_resize_mode == "tr":
                roi_box = (x1, y, x, y2)
            elif roi_resize_mode == "bl":
                roi_box = (x, y1, x2, y)
            elif roi_resize_mode == "br":
                roi_box = (x1, y1, x, y)
            elif roi_resize_mode == "left":
                roi_box = (x, y1, x2, y2)
            elif roi_resize_mode == "right":
                roi_box = (x1, y1, x, y2)
            elif roi_resize_mode == "top":
                roi_box = (x1, y, x2, y2)
            elif roi_resize_mode == "bottom":
                roi_box = (x1, y1, x2, y)

            roi_box = normalize_roi(roi_box)

    def finish_roi_selection(event):
        nonlocal roi_box, roi_selection_active, temp_roi_box, roi_drag_origin, roi_mouse_origin, roi_resize_mode
        if roi_resize_mode == "draw" and temp_roi_box is not None:
            x1, y1, x2, y2 = temp_roi_box
            roi_box = normalize_roi((x1, y1, x2, y2))
            temp_roi_box = None
            roi_selection_active = False
            roi_drag_origin = None
            roi_mouse_origin = None
            roi_resize_mode = None
            redraw_preview(current_frame)
            status_var.set("Status: ROI ready for send")
            detail_var.set(f"Detail: ROI has been drawn. Press Send to upload the selected region to {get_ocr_display_name(args.ocr_engine)}.")
            send_button.configure(state="normal")
            return

        if roi_resize_mode in {"move", "tl", "tr", "bl", "br", "left", "right", "top", "bottom"}:
            if roi_box is not None:
                roi_box = normalize_roi(roi_box)
            roi_drag_origin = None
            roi_mouse_origin = None
            roi_resize_mode = None
            status_var.set("Status: ROI updated")
            detail_var.set("Detail: the blue ROI box can be moved or resized by dragging it again before Send.")
            return

        roi_selection_active = False
        roi_resize_mode = None
        roi_drag_origin = None
        roi_mouse_origin = None
        temp_roi_box = None

    preview_canvas.bind("<ButtonPress-1>", start_roi_selection)
    preview_canvas.bind("<B1-Motion>", drag_roi_selection)
    preview_canvas.bind("<ButtonRelease-1>", finish_roi_selection)

    def select_source():
        nonlocal cap, roi_box, roi_selection_active, temp_roi_box, upload_selected_path, continuous_read_enabled
        args.ocr_engine = get_ui_ocr_engine_name(engine_var.get())
        refresh_ocr_status()
        selected = str(camera_var.get()).strip()
        if selected.isdigit():
            upload_selected_path = ""

        if upload_selected_path and selected == upload_selected_path:
            source_to_open = upload_selected_path
        elif not selected:
            status_var.set("Status: no source selected")
            detail_var.set("Detail: choose a camera index, upload a file, or select a media source first.")
            return
        else:
            source_to_open = selected

        try:
            if cap is not None:
                cap.release()

            if source_to_open and not str(source_to_open).isdigit():
                cap = open_capture(source_to_open)
                args.source = source_to_open
                status_label_text = f"Status: media loaded: {Path(source_to_open).name}"
                detail_label_text = (
                    f"Detail: source is open. Draw a blue ROI box, then press Send to submit it to {get_ocr_display_name(args.ocr_engine)}."
                )
            else:
                new_source = int(source_to_open)
                cap = open_capture(new_source)
                args.source = new_source
                status_label_text = f"Status: camera {new_source} connected"
                detail_label_text = (
                    f"Detail: source is open. Draw a blue ROI box, then press Send to submit it to {get_ocr_display_name(args.ocr_engine)}."
                )

            prepare_capture(cap, args.width, args.height)
            roi_box = None
            temp_roi_box = None
            roi_selection_active = True
            continuous_read_enabled = True
            status_var.set(status_label_text)
            detail_var.set(detail_label_text)
            send_button.configure(state="disabled")
            if current_frame is not None:
                redraw_preview(current_frame)
        except RuntimeError as exc:
            continuous_read_enabled = False
            if str(source_to_open).isdigit():
                status_var.set(f"Status: camera {source_to_open} error - {exc}")
                detail_var.set("Detail: another app may still be using this camera, or the device is not available. Close all camera/video apps and retry.")
            else:
                status_var.set(f"Status: media error - {exc}")
                detail_var.set("Detail: the selected file could not be opened. Try another image or video file.")

    def send_roi_to_api():
        nonlocal api_in_progress, collected_lines, last_live_send_at
        if current_frame is None:
            status_var.set("Status: no frame available")
            detail_var.set("Detail: source is not ready yet. Select a source first, then draw an ROI and press Send.")
            return

        args.ocr_engine = get_ui_ocr_engine_name(engine_var.get())
        ready, _ = get_ocr_ready_status(args.ocr_engine)
        if ready != "Ready":
            status_var.set(f"Status: {get_ocr_display_name(args.ocr_engine)} not ready")
            detail_var.set(f"Detail: OCR engine is unavailable. {get_ocr_ready_status(args.ocr_engine)[1]}")
            refresh_ocr_status()
            return

        if roi_box is None:
            status_var.set("Status: no ROI selected")
            detail_var.set(f"Detail: draw a blue ROI first, then press Send to submit it to {get_ocr_display_name(args.ocr_engine)}.")
            return

        if api_in_progress:
            return

        if not should_send_live_roi(last_live_send_at):
            return

        roi_snapshot = normalize_roi(roi_box)
        frame_snapshot = current_frame.copy()
        api_in_progress = True
        send_button.configure(state="disabled")
        status_var.set(f"Status: sending ROI to {get_ocr_display_name(args.ocr_engine)}...")
        detail_var.set(f"Detail: uploading selected region to {get_ocr_display_name(args.ocr_engine)}; this may take a few seconds depending on the image size.")

        def do_ocr_work():
            nonlocal collected_lines, last_live_send_at, api_in_progress
            try:
                frame_for_ocr = crop_frame_to_roi(frame_snapshot, roi_snapshot)
                processed = preprocess_frame(frame_for_ocr)
                text, conf = normalize_result(
                    extract_text(
                        processed,
                        endpoint=args.azure_endpoint,
                        api_key=args.azure_key,
                        ocr_engine=args.ocr_engine,
                    )
                )

                def ui_update():
                    nonlocal collected_lines
                    if text:
                        collected_lines = collect_detected_line(collected_lines, text)
                        text_panel.configure(state="normal")
                        text_panel.delete("1.0", "end")
                        text_panel.insert("end", "\n".join(collected_lines[-25:]))
                        text_panel.configure(state="disabled")
                        status_var.set(f"Status: {get_ocr_display_name(args.ocr_engine)} response received • success avg_conf={conf:.1f}" if conf else f"Status: {get_ocr_display_name(args.ocr_engine)} response received • success")
                        detail_var.set("Detail: OCR finished successfully for the selected ROI and the text was updated in the output panel.")
                    else:
                        status_var.set(f"Status: {get_ocr_display_name(args.ocr_engine)} request completed • no text returned")
                        detail_var.set(f"Detail: the selected ROI was submitted successfully, but {get_ocr_display_name(args.ocr_engine)} returned no readable text in that region.")

                    send_button.configure(state="normal" if roi_box is not None else "disabled")

                root.after(0, ui_update)
            except Exception as exc:
                def ui_error():
                    status_var.set(f"Status: {get_ocr_display_name(args.ocr_engine)} send failed")
                    detail_var.set(f"Detail: exception while sending ROI to {get_ocr_display_name(args.ocr_engine)}: {exc}")
                    send_button.configure(state="normal" if roi_box is not None else "disabled")
                root.after(0, ui_error)
            finally:
                last_live_send_at = time.monotonic()
                api_in_progress = False
                root.after(0, lambda: send_button.configure(state="normal" if roi_box is not None else "disabled"))

        threading.Thread(target=do_ocr_work, daemon=True).start()

    select_button = tk.Button(upload_row, text="Select", command=select_source, bg="#2563eb", fg="white", padx=12)
    select_button.pack(side="left")

    send_button = tk.Button(upload_row, text="Send", command=send_roi_to_api, bg="#2563eb", fg="white", padx=12, state="disabled")
    send_button.pack(side="left", padx=(8, 0))

    status_var = tk.StringVar(value="Status: waiting for source selection")
    status_label = tk.Label(form, textvariable=status_var, bg="#111827", fg="#dbeafe", anchor="w", justify="left")
    status_label.grid(row=4, column=0, columnspan=2, sticky="ew", padx=8, pady=(0, 10))

    detail_var = tk.StringVar(value="Detail: choose a camera or upload a file, then press Select to open it")
    detail_label = tk.Label(form, textvariable=detail_var, bg="#111827", fg="#cbd5e1", anchor="w", justify="left")
    detail_label.grid(row=5, column=0, columnspan=2, sticky="ew", padx=8, pady=(0, 10))

    root.after(200, refresh_ocr_status)

    form.grid_columnconfigure(0, weight=3)
    form.grid_columnconfigure(1, weight=2)
    form.grid_rowconfigure(0, weight=1)

    collected_lines = []
    last_seen = ""
    start_time = time.time()
    stop_requested = False

    def close_window():
        nonlocal stop_requested
        stop_requested = True
        if cap is not None and hasattr(cap, "release"):
            cap.release()
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", close_window)

    def update_window():
        nonlocal collected_lines, last_seen, current_frame

        if stop_requested or (has_time_limit(args.seconds) and time.time() - start_time >= args.seconds):
            if collected_lines:
                save_text(args.output, collected_lines)
                print(f"Saved extracted text to {args.output}")
            else:
                print("No text was recognized in the captured frames.")
            root.destroy()
            return

        if cap is None:
            status_var.set("Status: no source selected")
            detail_var.set("Detail: choose a camera or upload a file, then press Select to open it.")
            root.after(100, update_window)
            return

        if isinstance(cap, np.ndarray):
            frame = cap.copy()
            current_frame = frame
            if roi_box is not None:
                frame_for_ocr = crop_frame_to_roi(frame, roi_box)
            else:
                frame_for_ocr = frame

            blank_frame = is_blank_frame(frame)
            if roi_box is not None and not roi_selection_active:
                if continuous_read_enabled and not api_in_progress and not blank_frame:
                    send_roi_to_api()
                elif api_in_progress:
                    status_var.set(f"Status: {get_ocr_display_name(args.ocr_engine)} still processing ROI")
                    detail_var.set(f"Detail: image is currently being submitted to {get_ocr_display_name(args.ocr_engine)} and waiting for the response.")
                else:
                    status_var.set("Status: ROI ready for send")
                    detail_var.set("Detail: ROI is available and waiting for the next Send action.")
            elif roi_selection_active:
                status_var.set(f"Status: image loaded: {Path(str(args.source)).name}")
                detail_var.set(f"Detail: draw a blue ROI box on the preview, then press Send to submit that region to {get_ocr_display_name(args.ocr_engine)}.")
            elif blank_frame:
                status_var.set(f"Status: image loaded: {Path(str(args.source)).name} but frame is blank")
                detail_var.set("Detail: the selected image is empty or unreadable.")
            else:
                status_var.set(f"Status: image loaded: {Path(str(args.source)).name}")
                detail_var.set(f"Detail: draw a blue ROI box before pressing Send with {get_ocr_display_name(args.ocr_engine)}.")

            redraw_preview(frame)
            root.after(100, update_window)
            return

        ok, frame = cap.read()
        if ok:
            current_frame = frame
            if roi_box is not None:
                frame_for_ocr = crop_frame_to_roi(frame, roi_box)
            else:
                frame_for_ocr = frame

            blank_frame = is_blank_frame(frame)
            if roi_box is not None and not roi_selection_active:
                if continuous_read_enabled and not api_in_progress and not blank_frame:
                    send_roi_to_api()
                elif api_in_progress:
                    status_var.set(f"Status: {get_ocr_display_name(args.ocr_engine)} still processing ROI")
                    detail_var.set(f"Detail: image is currently being submitted to {get_ocr_display_name(args.ocr_engine)} and waiting for the response.")
                else:
                    status_var.set("Status: ROI ready for send")
                    detail_var.set("Detail: ROI is available and waiting for the next Send action.")
            elif roi_selection_active:
                status_var.set(f"Status: source {args.source} connected")
                detail_var.set(f"Detail: draw a blue ROI box on the preview, then press Send to submit that region to {get_ocr_display_name(args.ocr_engine)}.")
            elif blank_frame:
                status_var.set(f"Status: source {args.source} connected but no signal / black frame")
                detail_var.set(
                    "Detail: the device is open, but the frame is empty or black. "
                    "Another app may still be using the camera, or the source is not giving a live signal."
                )
            else:
                status_var.set(f"Status: source {args.source} connected")
                detail_var.set(f"Detail: choose a source and then draw a blue ROI box before pressing Send with {get_ocr_display_name(args.ocr_engine)}.")

            redraw_preview(frame)

            if args.debug:
                cv2.imshow("Prober Offset", frame)
                if cv2.waitKey(1) & 0xFF == 27:
                    close_window()
                    return

        root.after(100, update_window)

    update_window()
    root.mainloop()
    return 0


def main():
    args = parse_args()
    args.ocr_engine = normalize_ocr_engine(getattr(args, "ocr_engine", DEFAULT_OCR_ENGINE))

    try:
        if cv2 is None:
            print(
                "OpenCV missing. Install dependencies with: python -m pip install -r requirements.txt",
                file=sys.stderr,
            )
            return 1

        if requests is None and normalize_ocr_engine(args.ocr_engine) == "azure":
            print(
                "The requests library is missing. Install dependencies with: python -m pip install -r requirements.txt",
                file=sys.stderr,
            )
            return 1

        if normalize_ocr_engine(args.ocr_engine) == "azure" and (not args.azure_endpoint or not args.azure_key):
            print(
                "Azure Computer Vision credentials are missing.\n"
                "Use the full endpoint URL from your Azure resource, like:\n"
                "https://computer-vision-ue2x1q.cognitiveservices.azure.com\n"
                "and pass the same key used in Postman as --azure-key or AZURE_VISION_KEY.\n"
                "Example:\n"
                'py app.py --azure-endpoint "https://computer-vision-ue2x1q.cognitiveservices.azure.com" --azure-key "<your-key>"',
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
