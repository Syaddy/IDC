import sys, os, types
sys.path.insert(0, r'C:\Syad\IDC')
# Inject a minimal dummy PyQt5 to allow importing inkdot_distance_handler in headless script
if 'PyQt5' not in sys.modules:
    pyqt = types.ModuleType('PyQt5')
    qtcore = types.ModuleType('PyQt5.QtCore')
    setattr(pyqt, 'QtCore', qtcore)
    sys.modules['PyQt5'] = pyqt
    sys.modules['PyQt5.QtCore'] = qtcore

import re
import cv2
import numpy as np

# Standalone extractor adapted from inkdot_distance_handler._extract_colored_boxes_with_location
def _parse_pos_from_filename(image_path: str):
    name = os.path.splitext(os.path.basename(image_path))[0]
    m = re.search(r'X(-?\d+)Y(-?\d+)', name, flags=re.IGNORECASE)
    if not m:
        return None
    try:
        return int(m.group(1)), int(m.group(2))
    except Exception:
        return None

def extract_colored_boxes_with_location(image_path: str, allowed_locations: set = None, return_locations: bool = False):
    img = cv2.imread(image_path)
    if img is None:
        return (0, 0, [], []) if return_locations else (0, 0)

    base = _parse_pos_from_filename(image_path)
    if base is None:
        return (0, 0, [], []) if return_locations else (0, 0)
    base_x, base_y = base

    b, g, r = cv2.split(img)
    green_mask = (
        (g > 120) & (r < 120) & (b < 120) & (g > (r + 45)) & (g > (b + 45))
    ).astype(np.uint8) * 255
    red_mask = (
        (r > 150) & (g < 115) & (b < 115) & (r > (g + 60)) & (r > (b + 60))
    ).astype(np.uint8) * 255

    kernel = np.ones((3, 3), np.uint8)
    green_mask = cv2.morphologyEx(green_mask, cv2.MORPH_CLOSE, kernel, iterations=1)
    green_mask = cv2.dilate(green_mask, kernel, iterations=1)
    red_mask = cv2.morphologyEx(red_mask, cv2.MORPH_CLOSE, kernel, iterations=1)
    red_mask = cv2.dilate(red_mask, kernel, iterations=1)

    union_mask = cv2.bitwise_or(green_mask, red_mask)
    contours, _ = cv2.findContours(union_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    boxes = []
    for cnt in contours:
        area = cv2.contourArea(cnt)
        if area < 250:
            continue
        x, y, w, h = cv2.boundingRect(cnt)
        if w < 8 or h < 8:
            continue
        aspect = float(w) / float(h) if h > 0 else 0.0
        if aspect < 0.2 or aspect > 5.0:
            continue
        peri = cv2.arcLength(cnt, True)
        if peri < 30:
            continue
        approx = cv2.approxPolyDP(cnt, 0.03 * peri, True)
        if len(approx) < 4 or len(approx) > 10:
            continue

        roi_g = green_mask[y:y + h, x:x + w]
        roi_r = red_mask[y:y + h, x:x + w]
        g_px = int(cv2.countNonZero(roi_g))
        r_px = int(cv2.countNonZero(roi_r))
        color = 'red' if r_px > g_px else 'green'
        cx = x + (w / 2.0)
        cy = y + (h / 2.0)
        boxes.append((cx, cy, color, w, h))

    if not boxes:
        return (0, 0, [], []) if return_locations else (0, 0)

    def _cluster_axis(values, tolerance: int):
        if not values:
            return []
        vals = sorted(float(v) for v in values)
        clusters = [[vals[0]]]
        for v in vals[1:]:
            if abs(v - clusters[-1][-1]) <= tolerance:
                clusters[-1].append(v)
            else:
                clusters.append([v])
        centers = [sum(c) / float(len(c)) for c in clusters]
        return centers

    tol_x = max(8, int(np.median([b[3] for b in boxes]) * 0.5))
    tol_y = max(8, int(np.median([b[4] for b in boxes]) * 0.5))

    x_centers = _cluster_axis([b[0] for b in boxes], tol_x)
    y_centers = _cluster_axis([b[1] for b in boxes], tol_y)
    if not x_centers or not y_centers:
        return (0, 0, [], []) if return_locations else (0, 0)

    green_count = 0
    red_count = 0
    green_locations = []
    red_locations = []
    for cx, cy, color, _, _ in boxes:
        col_idx = min(range(len(x_centers)), key=lambda i: abs(x_centers[i] - cx))
        row_idx = min(range(len(y_centers)), key=lambda i: abs(y_centers[i] - cy))
        loc = f"X{base_x + col_idx}Y{base_y + row_idx}"
        if allowed_locations is not None and loc not in allowed_locations:
            continue

        if color == 'red':
            red_count += 1
            red_locations.append(loc)
        else:
            green_count += 1
            green_locations.append(loc)

    green_locations = sorted(dict.fromkeys(green_locations))
    red_locations = sorted(dict.fromkeys(red_locations))
    if return_locations:
        return int(green_count), int(red_count), green_locations, red_locations
    return int(green_count), int(red_count)

img = r'\\myse02nfcifs\ISMF_InkDot\IDC\Data\TINK30\AJ63_IDC\WMCFN41W\DQ76243.3L\1\images\X0Y60.png'
try:
    res = extract_colored_boxes_with_location(img, None, True)
    print('RESULT:', res)
except Exception as e:
    import traceback
    traceback.print_exc()
    print('ERROR', e)
