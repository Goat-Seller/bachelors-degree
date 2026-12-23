from pathlib import Path
import cv2 as cv
import numpy as np

_INV_255 = np.float32(1.0 / 255.0)

def image_to_dpg(image):
    return cv.cvtColor(image, cv.COLOR_GRAY2RGBA)

    
def normalization(image: np.ndarray) -> np.ndarray:
    """Normalizuje tablicę uint8 do ciągłego bufora float32 w zakresie [0.0, 1.0]."""
    return np.ascontiguousarray(image, dtype=np.float32) * _INV_255

def _rgba_to_dpg_buffer(rgba: np.ndarray) -> tuple[int, int, np.ndarray]:
    """Konwertuje obraz RGBA (uint8) na płaski, ciągły bufor float32 dla tekstur DPG."""
    normalized = normalization(rgba)
    height, width = normalized.shape[:2]
    return width, height, normalized.ravel()

def format_to_dpg(image: np.ndarray) -> tuple[int, int, np.ndarray]:
    """Konwertuje obraz w skali szarości (uint8) do formatu tekstury DPG."""
    return _rgba_to_dpg_buffer(image_to_dpg(image))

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
    """Konwertuje obraz BGR (uint8) do formatu tekstury DPG."""
    return _rgba_to_dpg_buffer(cv.cvtColor(cv_image, cv.COLOR_BGR2RGBA))


def create_image_buffer(width,height):
    "Create RGBA Float32 buffer."
    return np.zeros(width * height * 4, dtype=np.float32)

