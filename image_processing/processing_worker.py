import time
import queue
from image_processing import pipeline
from image_processing import utility
from trajectory import vectorization, optimization, gcode_generator, drawing_simulator

frame_queue = queue.Queue()


def background_processing_worker(image, gcode_queue=None):
    """Runs image processing, vectorization, TSP routing, G-code generation, and drawing simulation."""

    if image is None:
        print("Worker error: No image provided.")
        return

    stages = [
        pipeline.grayscale,
        pipeline.gaussian_blur,
        pipeline.canny,
        pipeline.morph_close,
    ]

    current_image = image.copy()

    for stage_func in stages:
        current_image = stage_func(current_image)
        width, height, flat_float32_rgba = utility.format_to_dpg(current_image)
        frame_queue.put((width, height, flat_float32_rgba))
        time.sleep(1)

    # 1. Extract and simplify contours (Ramer-Douglas-Peucker)
    h, w = current_image.shape[:2]
    center_px = (w / 2.0, h / 2.0)

    raw_contours = vectorization.extract_contours(current_image, min_points=5)
    simplified_paths = vectorization.simplify_contours(raw_contours, epsilon=2.0, closed=True)

    # 2. Optimize drawing order starting from the workspace center
    unoptimized_g0 = optimization.calculate_pen_up_distance(simplified_paths, start_pos=center_px)
    optimized_px_paths = optimization.optimize_trajectory(simplified_paths, start_pos=center_px)
    optimized_g0 = optimization.calculate_pen_up_distance(optimized_px_paths, start_pos=center_px)

    reduction = (1.0 - optimized_g0 / unoptimized_g0) * 100.0 if unoptimized_g0 > 0 else 0.0
    print(f"G0 Pen-Up Distance: {unoptimized_g0:.1f} px -> {optimized_g0:.1f} px ({reduction:.1f}% reduction)")

    # 3. Push final RDP vector preview to TopRight
    vector_preview = vectorization.render_vector_preview(current_image.shape, optimized_px_paths)
    width, height, flat_float32_rgba = utility.format_to_dpg(vector_preview)
    frame_queue.put((width, height, flat_float32_rgba))

    # 4. Convert ordered paths to centered millimeter space and generate G-code
    optimized_mm_paths = gcode_generator.pixels_to_plotter_mm(
        optimized_px_paths,
        current_image.shape,
        workspace_mm=(200.0, 200.0),
    )
    gcode_text, stats = gcode_generator.generate_gcode(optimized_mm_paths)
    print(
        f"G-code ready: {stats['strokes']} strokes | "
        f"Draw: {stats['draw_distance_mm']:.1f} mm | "
        f"Travel: {stats['travel_distance_mm']:.1f} mm | "
        f"Est. time: {stats['estimated_time_sec']:.1f} s"
    )

    if gcode_queue is not None:
        gcode_queue.put(gcode_text)

    # 5. Stream progressive G0/G1 drawing animation into BottomLeft
    # Runs on this same background thread so `active_worker_thread.is_alive()` stays True until finished
    drawing_simulator.simulate_drawing_worker(
        optimized_px_paths,
        current_image.shape,
        fps=30,
    )