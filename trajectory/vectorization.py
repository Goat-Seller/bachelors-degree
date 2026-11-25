import cv2 as cv
import numpy as np

def extract_contours(image, min_points=5):
    """
    Extracts topological contours from a binary mask (0 and 255) using the Suzuki-Abe algorithm.
    Filters out tiny noise specks with fewer than `min_points` pixels.
    """
    if image is None or image.size == 0:
        raise ValueError("Input binary image is empty.")
    
    contours, _ = cv.findContours(
        image,
        mode=cv.RETR_LIST,
        method=cv.CHAIN_APPROX_NONE
    )
    # Filter out microscopic noise artifacts before simplification
    valid_contours = [cnt for cnt in contours if len(cnt) >= min_points]
    return valid_contours

def simplify_contours(contours, epsilon=50.0, closed=True):
    """
    Applies the Ramer-Douglas-Peucker algorithm to reduce vertex count while preserving geometry.
    Returns a list of 2D NumPy arrays of shape (N, 2) containing (x, y) coordinates.
    """
    simplified_paths = []

    for cnt in contours:
        # OpenCV's compiled C++ implementation of Ramer-Douglas-Peucker
        approx = cv.approxPolyDP(cnt, epsilon=epsilon, closed=closed)

        # Reshape from OpenCV's (N, 1, 2) format into clean (N, 2) coordinate pairs
        points = approx.reshape(-1, 2)

        # If the contour is closed and has enough points, explicitly append the start point
        # at the end so the plotter closes the loop cleanly
        if closed and len(points) >= 3:
            points = np.vstack([points, points[0]])

        if len(points) >= 2:
            simplified_paths.append(points)

    return simplified_paths

def render_vector_preview(image_shape, simplified_paths, draw_vertices=True):
    """
    Renders simplified vector polylines (and optional surviving control vertices) onto a
    grayscale canvas so the compression result can be displayed in DearPyGui.
    """
    h, w = image_shape[:2]
    canvas = np.zeros((h, w), dtype=np.uint8)

    for path in simplified_paths:
        # Draw straight G1 segments connecting surviving vertices
        pts = path.reshape((-1, 1, 2)).astype(np.int32)
        cv.polylines(canvas, [pts], isClosed=False, color=255, thickness=1, lineType=cv.LINE_AA)

        # Optionally highlight the kept Douglas-Peucker vertices as small dots
        if draw_vertices:
            for (x, y) in path:
                cv.circle(canvas, (int(x), int(y)), radius=2, color=255, thickness=-1)

    return canvas


