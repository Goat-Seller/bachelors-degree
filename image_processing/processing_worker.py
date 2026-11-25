import time
import queue
from image_processing import pipeline
from image_processing import utility
from trajectory import vectorization

frame_queue = queue.Queue()

def background_processing_worker(image):
    """Runs pipeline stages in the background and sends each stage to the UI."""

    if image is None:
        print("Worker error: No image provided.")
        return

    # Define the sequence of pure functions from pipeline.py
    stages = [
        # Best so far
        pipeline.grayscale,
        pipeline.gaussian_blur,
        pipeline.canny,
        pipeline.morph_close

        # pipeline.grayscale,
        # pipeline.gaussian_blur,
        # pipeline.adaptive_threshold,
        # pipeline.morph_open
    ]

    current_image = image.copy()

    for stage_func in stages:
        # 1. pipeline.py handles all OpenCV math
        current_image = stage_func(current_image)

        # 2. Covert image to dpg format
        width, height, flat_float32_rgba = utility.format_to_dpg(current_image)

        # 3. Push the ready-to-render frame into the thread-safe queue
        frame_queue.put((width, height, flat_float32_rgba))

        # 4. Pace the visualization so the user can watch each stage in TopRight
        time.sleep(1)

    raw_contours = vectorization.extract_contours(current_image, min_points=5)
    simplified_paths = vectorization.simplify_contours(raw_contours, epsilon=2.0, closed=True)

    vector_preview = vectorization.render_vector_preview(current_image.shape, simplified_paths)
    width, height, flat_float32_rgba = utility.format_to_dpg(vector_preview)
    frame_queue.put((width, height, flat_float32_rgba))