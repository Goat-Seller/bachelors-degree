import time
import queue
import cv2 as cv
import numpy as np
from image_processing import utility
from core.models import resolve_origin_anchor

simulation_queue = queue.Queue()


def simulate_drawing_worker(ordered_px_paths, image_shape, fps=30, origin_mode: str = "center"):
    """
    Progressively renders ordered pen-up (G0) and pen-down (G1) paths onto a BGR
    canvas and pushes normalized RGBA frames into `simulation_queue` for BottomLeft.
    """
    if not ordered_px_paths:
        return

    h, w = image_shape[:2]
    # Persistent canvas accumulating all completed G0 and G1 segments

    canvas = np.zeros((h, w, 3), dtype=np.uint8)

    # Start virtual pen at the center of the image (matching starting point of the plotter origin)
    nx, ny = resolve_origin_anchor(origin_mode, width=float(w), height=float(h))
    # W OpenCV oś Y jest skierowana w dół (ny=0 -> dół obrazu h-1, ny=1 -> góra obrazu 0)
    start_x = int(round(nx * max(0, w - 1)))
    start_y = int(round((1.0 - ny) * max(0, h - 1)))
    current_pt = (start_x, start_y)

    total_strokes = len(ordered_px_paths)
    # Batch strokes so complex images animate in ~2.5 seconds regardless of stroke count
    batch_size = max(1, total_strokes // 320) # changed 80 -> 320
    frame_delay = 1.0 / fps

    for idx, path in enumerate(ordered_px_paths):
        pts = np.round(path).astype(np.int32)
        entry_pt = tuple(pts[0])

        # 1. Draw G0 pen-up travel line in dim red
        cv.line(canvas, current_pt, entry_pt, color=(50, 50, 190), thickness=1, lineType=cv.LINE_AA)

        # 2. Draw G1 pen-down stroke segments in bright green
        cv.polylines(
            canvas,
            [pts.reshape((-1, 1, 2))],
            isClosed=False,
            color=(140, 255, 140),
            thickness=1,
            lineType=cv.LINE_AA
        )

        current_pt = tuple(pts[-1])

        # 3. Push an animation frame every `batch_size` strokes (and on the final stroke)
        if (idx + 1) % batch_size == 0 or (idx + 1) == total_strokes:
            frame = canvas.copy()
            # Draw temporary pen-head indicator on the current frame only
            if (idx + 1) < total_strokes:
                cv.circle(frame, current_pt, radius=4, color=(255, 255, 0), thickness=-1)

            # Convert BGR -> RGBA float32 normalized for DearPyGui
            rgba = cv.cvtColor(frame, cv.COLOR_BGR2RGBA)
            normalized = utility.normalization(rgba)
            simulation_queue.put((w, h, normalized.ravel()))
            time.sleep(frame_delay)