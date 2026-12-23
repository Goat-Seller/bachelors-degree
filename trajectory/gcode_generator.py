import numpy as np
from core.models import PlotterProfile, resolve_origin_anchor

def _strip_gcode_comment(cmd: str, fallback: str) -> str:
    """Usuwa komentarz G-code (od znaku ';') oraz zbędne białe znaki."""
    cleaned = cmd.split(";", 1)[0].strip()
    return cleaned or fallback


def _resolve_pen_actuation(profile: PlotterProfile | None) -> tuple[str, str, float, int, int]:
    """Zwraca (pen_up_cmd, pen_down_cmd, dwell_s, travel_feed, draw_feed) na podstawie profilu."""
    if profile is None:
        return "M5", "M3 S90", 0.15, 3000, 1500

    if profile.pen_mode == "z_axis":
        pen_up = f"G1 Z{profile.z_up_mm:.3f} F{profile.z_feed_rate}"
        pen_down = f"G1 Z{profile.z_down_mm:.3f} F{profile.z_feed_rate}"
        dwell = 0.0
    else:
        pen_up = _strip_gcode_comment(profile.servo_up_cmd, "M5")
        pen_down = _strip_gcode_comment(profile.servo_down_cmd, "M3 S90")
        dwell = max(0.0, float(profile.pen_dwell_s))

    return pen_up, pen_down, dwell, profile.travel_feed_rate, profile.draw_feed_rate




def pixels_to_plotter_mm(
    paths,
    image_shape,
    workspace_mm: tuple[float, float] = (200.0, 200.0),
    profile: PlotterProfile | None = None,
) -> list[np.ndarray]:
    """
    Mapuje polilinie z przestrzeni pikselowej OpenCV (lewy górny róg, +Y w dół)
    na przestrzeń roboczą plotera w milimetrach (+Y w górę) z uwzględnieniem
    marginesów oraz punktu bazowego obsługiwanego przez resolve_origin_anchor.
    """
    if not paths:
        return []

    img_h, img_w = image_shape[:2]
    if img_h <= 0 or img_w <= 0:
        return []

    if profile is not None:
        work_w = profile.workspace_width_mm
        work_h = profile.workspace_height_mm
        margin = profile.margin_mm
        origin_mode = profile.origin_mode
    else:
        work_w, work_h = workspace_mm
        margin = 0.0
        origin_mode = "center"

    usable_w = max(1.0, work_w - 2.0 * margin)
    usable_h = max(1.0, work_h - 2.0 * margin)
    scale = min(usable_w / img_w, usable_h / img_h)

    draw_w = img_w * scale
    draw_h = img_h * scale


    nx, ny = resolve_origin_anchor(origin_mode, width=work_w, height=work_h)
    offset_x = (work_w - draw_w) / 2.0 - nx * work_w
    offset_y = (work_h - draw_h) / 2.0 - ny * work_h

    mm_paths = []
    for path in paths:
        if len(path) < 2:
            continue
        pts = np.asarray(path, dtype=np.float64)
        x_mm = offset_x + pts[:, 0] * scale
        y_mm = offset_y + (img_h - pts[:, 1]) * scale
        mm_paths.append(np.column_stack((x_mm, y_mm)))

    return mm_paths


def generate_gcode(
    paths_mm,
    profile: PlotterProfile | None = None,
    return_to_origin: bool = True,
) -> tuple[str, dict[str, int | float]]:
    """
    Formatuje uporządkowane ścieżki w milimetrach do czystego kodu G-code
    (bez komentarzy i pustych wierszy) zgodnie z parametrami profilu maszyny.
    """
    pen_up_cmd, pen_down_cmd, servo_dwell, travel_feed, draw_feed = _resolve_pen_actuation(profile)
    is_buffer_mode = profile is not None and profile.tx_mode == "buffer"

    lines = [
        "G21",
        "G90",
        pen_up_cmd,
        f"G0 X0.000 Y0.000 F{travel_feed}",
    ]

    draw_dist = 0.0
    travel_dist = 0.0
    current_pos = np.array([0.0, 0.0], dtype=np.float64)
    valid_strokes = 0

    for path in paths_mm:
        if len(path) < 2:
            continue

        pts = np.asarray(path, dtype=np.float64)
        valid_strokes += 1
        start_pt = pts[0]
        travel_dist += float(np.linalg.norm(start_pt - current_pos))

        lines.append(f"G0 X{start_pt[0]:.3f} Y{start_pt[1]:.3f} F{travel_feed}")
        lines.append(pen_down_cmd)
        if servo_dwell > 0.0:
            if is_buffer_mode:
                dwell_ms = int(round(servo_dwell * 1000.0))
                if dwell_ms > 0:
                    lines.append(f"G4 P{dwell_ms}")
            else:
                lines.append(f"G4 P{servo_dwell:.2f}")

        lines.append(f"G1 X{pts[1][0]:.3f} Y{pts[1][1]:.3f} F{draw_feed}")
        draw_dist += float(np.linalg.norm(pts[1] - start_pt))
        prev_pt = pts[1]

        for pt in pts[2:]:
            lines.append(f"G1 X{pt[0]:.3f} Y{pt[1]:.3f}")
            draw_dist += float(np.linalg.norm(pt - prev_pt))
            prev_pt = pt

        lines.append(pen_up_cmd)
        current_pos = pts[-1]

    if return_to_origin and valid_strokes > 0:
        travel_dist += float(np.linalg.norm(current_pos))
        lines.append(f"G0 X0.000 Y0.000 F{travel_feed}")

    if not is_buffer_mode:
        lines.append("M2")

    safe_draw_speed = max(1e-3, float(draw_feed) / 60.0)
    safe_travel_speed = max(1e-3, float(travel_feed) / 60.0)
    if profile is not None and profile.pen_mode == "z_axis":
        z_speed_mm_s = max(1e-3, float(profile.z_feed_rate) / 60.0)
        actuation_per_stroke_s = 2.0 * abs(profile.z_up_mm - profile.z_down_mm) / z_speed_mm_s
    else:
        actuation_per_stroke_s = servo_dwell

    est_time_sec = (
        (draw_dist / safe_draw_speed)
        + (travel_dist / safe_travel_speed)
        + (valid_strokes * actuation_per_stroke_s)
    )

    stats = {
        "strokes": valid_strokes,
        "gcode_lines": len(lines),
        "draw_distance_mm": draw_dist,
        "travel_distance_mm": travel_dist,
        "estimated_time_sec": est_time_sec,
    }

    return "\n".join(lines), stats