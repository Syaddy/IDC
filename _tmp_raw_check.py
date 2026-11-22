from pathlib import Path
from types import SimpleNamespace
import tempfile
import cv2
import numpy as np
from inkdot_distance_handler import EndLotCommand

tmp = Path(tempfile.mkdtemp())
img_path = tmp / 'X20Y0.png'
img = np.zeros((200, 220, 3), dtype=np.uint8)
for r in range(5):
    for c in range(5):
        x1 = 10 + c * 40
        y1 = 10 + r * 40
        x2 = x1 + 24
        y2 = y1 + 24
        color = (255, 0, 0)
        if (c, r) in {(1, 2), (1, 4), (2, 4), (3, 4), (4, 4)}:
            color = (0, 255, 0)
        if (c, r) in {(0, 2), (2, 2), (2, 3), (3, 3)}:
            color = (0, 0, 255)
        cv2.rectangle(img, (x1, y1), (x2, y2), color, -1)
cv2.imwrite(str(img_path), img)
handler = EndLotCommand(main_window=SimpleNamespace(_wafer_control_map_name='FET_TEST'))
handler._current_insp_location = 'X20Y0'
handler._last_grid_cells = [(10 + c * 40, 10 + r * 40, 10 + c * 40 + 24, 10 + r * 40 + 24) for r in range(5) for c in range(5)]
handler._last_displayed_box_states = {
    (1, 2): 'pass',
    (1, 4): 'pass',
    (2, 4): 'pass',
    (3, 4): 'pass',
    (4, 4): 'pass',
    (0, 2): 'fail',
    (2, 2): 'fail',
    (2, 3): 'fail',
    (3, 3): 'fail',
}
handler._resolve_current_wafer_folder = lambda: None
handler._write_live_location_count_file(str(img_path))
sidecar = img_path.with_suffix('.location_count.file')
print(sidecar.read_text(encoding='utf-8'))
