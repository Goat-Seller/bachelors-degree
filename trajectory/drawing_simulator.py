import time
import threading
import queue
import cv2 as cv
import numpy as np

from core.models import PlotterProfile, resolve_origin_anchor
from image_processing import utility

simulation_queue = queue.Queue()


def _draw_dashed_rect(
    img: np.ndarray,
    pt1: tuple[int, int],
    pt2: tuple[int, int],
    color: tuple[int, int, int],
    dash_len: int = 8,
) -> None:
    """Rysuje przerywany prostokąt (strefa marginesu bezpieczeństwa)."""
    x1, y1 = pt1
    x2, y2 = pt2
    edges = [((x1, y1), (x2, y1)), ((x2, y1), (x2, y2)), ((x2, y2), (x1, y2)), ((x1, y2), (x1, y1))]
    for a, b in edges:
        dist = float(np.hypot(b[0] - a[0], b[1] - a[1]))
        if dist < 1.0:
            continue
        steps = max(1, int(dist // dash_len))
        for s in range(0, steps, 2):
            t0 = s / steps
            t1 = min(1.0, (s + 1) / steps)
            p_start = (int(round(a[0] + t0 * (b[0] - a[0]))), int(round(a[1] + t0 * (b[1] - a[1]))))
            p_end = (int(round(a[0] + t1 * (b[0] - a[0]))), int(round(a[1] + t1 * (b[1] - a[1]))))
            cv.line(img, p_start, p_end, color, thickness=1, lineType=cv.LINE_AA)


def _prepare_workspace_canvas(
    w: int,
    h: int,
    profile: PlotterProfile,
) -> tuple[np.ndarray, tuple[int, int], float, float, float]:
    """
    Tworzy tło symulacji (w, h, 3) z obrysem obszaru roboczego, marginesem i punktem (0, 0).
    Zwraca: (canvas, start_pt_px, img_scale, img_offset_x, img_offset_y).
    """
    canvas = np.full((h, w, 3), (18, 20, 24), dtype=np.uint8)

    work_w = profile.workspace_width_mm
    work_h = profile.workspace_height_mm
    margin = profile.margin_mm

    # Dopasowanie arkusza [work_w x work_h] do bufora tekstury [w x h]
    pad_px = min(20, max(4, min(w, h) // 16))
    px_per_mm = min((w - 2 * pad_px) / work_w, (h - 2 * pad_px) / work_h)

    sheet_w_px = work_w * px_per_mm
    sheet_h_px = work_h * px_per_mm
    sheet_left = (w - sheet_w_px) / 2.0
    sheet_top = (h - sheet_h_px) / 2.0
    sheet_right = sheet_left + sheet_w_px
    sheet_bottom = sheet_top + sheet_h_px

    tl = (int(round(sheet_left)), int(round(sheet_top)))
    br = (int(round(sheet_right)), int(round(sheet_bottom)))

    # 1. Obszar roboczy (arkusz)
    cv.rectangle(canvas, tl, br, color=(30, 34, 42), thickness=-1)
    cv.rectangle(canvas, tl, br, color=(150, 165, 185), thickness=1, lineType=cv.LINE_AA)

    # 2. Ustalone marginesy wewnętrzne
    margin_px = margin * px_per_mm
    if margin > 0.0:
        m_tl = (int(round(sheet_left + margin_px)), int(round(sheet_top + margin_px)))
        m_br = (int(round(sheet_right - margin_px)), int(round(sheet_bottom - margin_px)))
        if m_tl[0] < m_br[0] and m_tl[1] < m_br[1]:
            _draw_dashed_rect(canvas, m_tl, m_br, color=(90, 130, 165), dash_len=7)

    # 3. Punkt bazowy (0, 0) zgodny z profilem
    nx, ny = resolve_origin_anchor(profile.origin_mode, width=work_w, height=work_h)
    origin_x = int(round(sheet_left + nx * sheet_w_px))
    origin_y = int(round(sheet_bottom - ny * sheet_h_px))
    origin_color = (70, 195, 255)
    cv.line(canvas, (origin_x - 8, origin_y), (origin_x + 8, origin_y), origin_color, 1, cv.LINE_AA)
    cv.line(canvas, (origin_x, origin_y - 8), (origin_x, origin_y + 8), origin_color, 1, cv.LINE_AA)
    cv.circle(canvas, (origin_x, origin_y), radius=3, color=origin_color, thickness=-1, lineType=cv.LINE_AA)

    # 4. Etykieta wymiarów nad górną krawędzią arkusza
    label = f"{work_w:.0f}x{work_h:.0f} mm | margines: {margin:.0f} mm"
    cv.putText(
        canvas,
        label,
        (max(4, tl[0]), max(13, tl[1] - 5)),
        cv.FONT_HERSHEY_SIMPLEX,
        0.38,
        (165, 180, 195),
        1,
        cv.LINE_AA,
    )

    # 5. Skala i przesunięcie ścieżek obrazowych wewnątrz strefy użytecznej
    usable_w_mm = max(1.0, work_w - 2.0 * margin)
    usable_h_mm = max(1.0, work_h - 2.0 * margin)
    mm_per_img_px = min(usable_w_mm / w, usable_h_mm / h)
    img_scale = mm_per_img_px * px_per_mm

    img_offset_x = (w - w * img_scale) / 2.0
    img_offset_y = (h - h * img_scale) / 2.0

    return canvas, (origin_x, origin_y), img_scale, img_offset_x, img_offset_y


def simulate_drawing_worker(
    ordered_px_paths,
    image_shape,
    fps: int = 30,
    profile: PlotterProfile | None = None,
    stop_event: threading.Event | None = None,
) -> None:
    """
    Progressively renders ordered pen-up (G0) and pen-down (G1) paths onto a BGR
    canvas showing the workspace and margins, pushing frames into `simulation_queue`.
    """
    if not ordered_px_paths:
        return

    h, w = image_shape[:2]
    prof = profile or PlotterProfile()
    canvas, current_pt, img_scale, offset_x, offset_y = _prepare_workspace_canvas(w, h, prof)

    total_strokes = len(ordered_px_paths)
    batch_size = max(1, total_strokes // 320)
    frame_delay = 1.0 / max(1, fps)

    for idx, path in enumerate(ordered_px_paths):
        if stop_event is not None and stop_event.is_set():
            return
        if len(path) < 2:
            continue

        scaled_pts = np.empty_like(path, dtype=np.float64)
        scaled_pts[:, 0] = offset_x + path[:, 0] * img_scale
        scaled_pts[:, 1] = offset_y + path[:, 1] * img_scale
        pts = np.round(scaled_pts).astype(np.int32)

        entry_pt = tuple(pts[0])
        cv.line(canvas, current_pt, entry_pt, color=(50, 50, 190), thickness=1, lineType=cv.LINE_AA)
        cv.polylines(
            canvas,
            [pts.reshape((-1, 1, 2))],
            isClosed=False,
            color=(140, 255, 140),
            thickness=1,
            lineType=cv.LINE_AA,
        )
        current_pt = tuple(pts[-1])

        if (idx + 1) % batch_size == 0 or (idx + 1) == total_strokes:
            frame = canvas.copy()
            if (idx + 1) < total_strokes:
                cv.circle(frame, current_pt, radius=4, color=(255, 255, 0), thickness=-1)

            _, _, flat_rgba = utility.cv_bgr_to_dpg_rgba(frame)
            simulation_queue.put((w, h, flat_rgba))
            time.sleep(frame_delay)