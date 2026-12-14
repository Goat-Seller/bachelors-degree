import cv2 as cv
import numpy as np
from image_processing import utility
from core.models import ImageProcessingConfig
def grayscale(image):
    return cv.cvtColor(image, cv.COLOR_BGR2GRAY) 
    
def gaussian_blur(image):
    return cv.GaussianBlur(image, (5, 5), 0)

def bilateral_filter(image): 
    """
    Smooths flat textures while preserving sharp object edges
    """
    return cv.bilateralFilter(image, d=9, sigmaColor=100, sigmaSpace=100)

def otsu_threshold(image):
    _, thresh = cv.threshold(image,0,255,cv.THRESH_BINARY+cv.THRESH_OTSU)
    return thresh

def adaptive_threshold(image):
    return cv.adaptiveThreshold(
        image, 255,
        cv.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv.THRESH_BINARY_INV,
        blockSize=15,
        C=5
    )

def canny(image):
    v = np.median(image)
    sigma = 0.33  # Standard sensitivity parameter

    # Calculate dynamic thresholds
    lower = int(max(0, (1.0 - sigma) * v))
    upper = int(min(255, (1.0 + sigma) * v))
    return cv.Canny(image, lower, upper)

def morph_close(image):
    kernel = cv.getStructuringElement(cv.MORPH_ELLIPSE, (3, 3))
    return cv.morphologyEx(image, cv.MORPH_CLOSE, kernel)

def morph_open(image):
    kernel = cv.getStructuringElement(cv.MORPH_ELLIPSE, (3, 3))
    return cv.morphologyEx(image, cv.MORPH_OPEN, kernel)

def sobel(image):
    sobel_x = cv.Sobel(image, cv.CV_64F, 1, 0, ksize=3)
    sobel_y = cv.Sobel(image, cv.CV_64F, 0, 1, ksize=3)
    gradient_magnitude = np.sqrt(sobel_x**2 + sobel_y**2)
    return cv.convertScaleAbs(gradient_magnitude)

def process_image_pipeline(image):

    if image is None or image.size == 0:
        raise  ValueError("Wejściowa macierz obrazu jest niepoprawna.")

    # 1. Przekształcenie do skali szarości metodą luminancji
    gray = grayscale(image)

    # 2. Wygładzanie (filtr Gaussa) w celu redukcji szumów wysokoczęstotliwościowych - maska = 5x5 std dev. = 0
    blurred = gaussian_blur(gray)

    # 3. Detekcja krawędzi z użyciem algorytmu Canny'ego (100 - min threshold, 200 - max -threshold) - standardowa heurestyka
    edges = canny(blurred)

    # 4. Konwersja z powrotem do formatu RGBA wymaganego przez dpg
    edges_rgba = utility.image_to_dpg(edges)

    # 5. Normalizacja wartości do zakresu [0.0, 1.0] i zmiana typu na float32
    normalized_data = utility.normalization(edges_rgba)
    height, width, _ = normalized_data.shape
    
    # Zwracamy wymiary oraz spłaszczoną tablicę 1D
    return width, height, normalized_data.ravel()

def run_configured_pipeline(image: np.ndarray, config: ImageProcessingConfig, on_stage_cb=None) -> np.ndarray:
    """Wykonuje potok OpenCV (Gray -> Blur -> Edge/Thresh -> Morph) zgodnie z ImageProcessingConfig."""
    if image is None or image.size == 0:
        raise ValueError("Wejściowa macierz obrazu jest pusta.")

    gray = grayscale(image)
    if on_stage_cb:
        on_stage_cb(gray)

    # 1. Filtracja wstępna
    if config.blur_method == "gaussian":
        k = config.gaussian_kernel
        blurred = cv.GaussianBlur(gray, (k, k), 0)
    elif config.blur_method == "bilateral":
        blurred = cv.bilateralFilter(
            gray,
            d=config.bilateral_d,
            sigmaColor=config.bilateral_sigma_color,
            sigmaSpace=config.bilateral_sigma_space,
        )
    else:
        blurred = gray

    if on_stage_cb and config.blur_method != "none":
        on_stage_cb(blurred)

    # 2. Detekcja krawędzi / binaryzacja
    if config.edge_method == "auto_canny":
        v = np.median(blurred)
        lower = int(max(0, (1.0 - config.auto_canny_sigma) * v))
        upper = int(min(255, (1.0 + config.auto_canny_sigma) * v))
        edges = cv.Canny(blurred, lower, upper)
    elif config.edge_method == "canny":
        edges = cv.Canny(blurred, config.canny_low, config.canny_high)
    elif config.edge_method == "adaptive_thresh":
        edges = cv.adaptiveThreshold(
            blurred,
            255,
            cv.ADAPTIVE_THRESH_GAUSSIAN_C,
            cv.THRESH_BINARY_INV,
            blockSize=config.adaptive_block_size,
            C=config.adaptive_c,
        )
    else:  # "otsu"
        edges = otsu_threshold(blurred)

    if on_stage_cb:
        on_stage_cb(edges)

    # 3. Zamykanie morfologiczne
    if config.use_morph_close:
        mk = config.morph_kernel_size
        kernel = cv.getStructuringElement(cv.MORPH_ELLIPSE, (mk, mk))
        edges = cv.morphologyEx(edges, cv.MORPH_CLOSE, kernel)
        if on_stage_cb:
            on_stage_cb(edges)

    return edges