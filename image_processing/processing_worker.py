import time
import queue
from image_processing import pipeline
from image_processing import utility
from trajectory import vectorization, optimization, gcode_generator, drawing_simulator
from core.models import ImageProcessingConfig, PlotterProfile, resolve_origin_anchor

frame_queue = queue.Queue()

def generate_gcode_only_worker(
    image,
    result_queue,
    image_config: ImageProcessingConfig | None = None,
    plotter_profile: PlotterProfile | None = None,
    gcode_signature: tuple | None = None,
) -> None:
    """Generuje G-code i zwraca ścieżki pikselowe bez uruchamiania animacji symulatora."""
    if image is None or result_queue is None:
        return

    cfg = image_config or ImageProcessingConfig()
    prof = plotter_profile or PlotterProfile()

    binary_mask, simplified_paths = _vectorize_configured_image(image, cfg)
    if not simplified_paths:
        result_queue.put({
            "gcode": "",
            "stats": {
                "strokes": 0,
                "gcode_lines": 0,
                "draw_distance_mm": 0.0,
                "travel_distance_mm": 0.0,
                "estimated_time_sec": 0.0,
            },
            "paths_px": [],
            "image_shape": binary_mask.shape,
            "signature": gcode_signature,
        })
        return

    h, w = binary_mask.shape[:2]
    nx, ny = resolve_origin_anchor(
        prof.origin_mode,
        width=prof.workspace_width_mm,
        height=prof.workspace_height_mm,
    )
    start_pos_px = (nx * w, (1.0 - ny) * h)

    optimized_px_paths = optimization.optimize_trajectory(
        simplified_paths,
        start_pos=start_pos_px,
        use_two_opt=prof.use_two_opt,
    )
    optimized_mm_paths = gcode_generator.pixels_to_plotter_mm(
        optimized_px_paths, binary_mask.shape, profile=prof
    )
    if prof.merge_micro_gaps:
        optimized_mm_paths = optimization.merge_adjacent_paths(
            optimized_mm_paths, max_gap=prof.nib_width_mm
        )

    gcode_text, stats = gcode_generator.generate_gcode(optimized_mm_paths, profile=prof)
    result_queue.put({
        "gcode": gcode_text,
        "stats": stats,
        "paths_px": optimized_px_paths,
        "image_shape": binary_mask.shape,
        "signature": gcode_signature,
    })


def _push_frame(gray_image) -> None:
    width, height, flat_float32_rgba = utility.format_to_dpg(gray_image)
    frame_queue.put((width, height, flat_float32_rgba))

def _vectorize_configured_image(image, config: ImageProcessingConfig, on_stage_cb=None):
    """Wspólny etap wizyjny i wektoryzacji RDP dla Zakładki 1 oraz Zakładki 2."""
    binary_mask = pipeline.run_configured_pipeline(image.copy(), config, on_stage_cb=on_stage_cb)
    raw_contours = vectorization.extract_contours(binary_mask, min_points=config.min_contour_points)
    simplified_paths = vectorization.simplify_contours(raw_contours, epsilon=config.rdp_epsilon, closed=True)
    return binary_mask, simplified_paths



def preview_image_worker(image, config: ImageProcessingConfig) -> None:
    """Szybki wątek podglądu dla Zakładki 1 (bez optymalizacji ATSP i symulacji G-code)."""
    if image is None:
        return

    def stage_callback(stage_img):
        _push_frame(stage_img)
        time.sleep(0.35)

    cb = stage_callback if config.preview_mode == "step_animation" else None
    binary_mask, simplified_paths = _vectorize_configured_image(image, config, on_stage_cb=cb)

    if config.preview_mode == "binary_mask":
        _push_frame(binary_mask)
        return

    vector_preview = vectorization.render_vector_preview(binary_mask.shape, simplified_paths)
    _push_frame(vector_preview)