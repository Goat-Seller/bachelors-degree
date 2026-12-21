from pathlib import Path
import cv2 as cv
import numpy as np




def image_to_dpg(image):
    return cv.cvtColor(image, cv.COLOR_GRAY2RGBA)
    
def normalization(image):
    return image.astype(np.float32) / 255.0

def format_to_dpg(image):
    image = image_to_dpg(image)
    image = normalization(image)
    height, width, _ = image.shape
    return width, height, image.ravel()

def load_cv(path: str | Path) -> np.ndarray | None:
    """Wczytuje obraz BGR z pełną obsługą ścieżek Unicode."""
    file_path = Path(path)
    if not file_path.is_file():
        return None
    raw = np.fromfile(file_path, dtype=np.uint8)
    if raw.size == 0:
        return None
    return cv.imdecode(raw, cv.IMREAD_COLOR)


def cv_bgr_to_dpg_rgba(cv_image: np.ndarray) -> tuple[int, int, np.ndarray]:
    """Konwertuje obraz BGR (uint8) na ciągły jednowymiarowy bufor float32 RGBA."""
    rgba = cv.cvtColor(cv_image, cv.COLOR_BGR2RGBA)
    normalized = np.ascontiguousarray(rgba, dtype=np.float32) / np.float32(255.0)
    height, width = normalized.shape[:2]
    return width, height, normalized.ravel()


def create_image_buffer(width,height):
    "Create RGBA Float32 buffer."
    return np.zeros(width * height * 4, dtype=np.float32)

