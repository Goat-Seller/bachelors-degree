from dataclasses import dataclass, field, asdict
from typing import Literal, Dict, Any


@dataclass
class ImageProcessingConfig:
    """Parametry potoku wizyjnego i wektoryzacji."""

    # 1. Wstępne przetwarzanie (odszumianie)
    blur_method: Literal["gaussian", "bilateral", "none"] = "gaussian"
    gaussian_kernel: int = 5          # Musi być nieparzyste >= 3
    bilateral_d: int = 9
    bilateral_sigma_color: float = 75.0
    bilateral_sigma_space: float = 75.0

    # 2. Detekcja krawędzi / binaryzacja
    edge_method: Literal["auto_canny", "canny", "adaptive_thresh", "otsu"] = "auto_canny"
    auto_canny_sigma: float = 0.33
    canny_low: int = 100
    canny_high: int = 200
    adaptive_block_size: int = 11     # Musi być nieparzyste >= 3
    adaptive_c: float = 2.0

    # 3. Operacje morfologiczne (spajanie przerw w konturach)
    use_morph_close: bool = True
    morph_kernel_size: int = 3        # Musi być nieparzyste >= 3

    # 4. Wektoryzacja Suzuki-Abe + Ramer-Douglas-Peucker (RDP)
    rdp_epsilon: float = 1.5          # Tolerancja uproszczenia w pikselach [px]
    min_contour_points: int = 5       # Odrzucanie mikroszumu poniżej N wierzchołków

    # 5. Tryb wizualizacji w Zakładce 1
    preview_mode: Literal["final_vectors", "binary_mask", "step_animation"] = "final_vectors"

    def __post_init__(self) -> None:
        # Wymuszenie nieparzystych wymiarów masek OpenCV
        self.gaussian_kernel = self._ensure_odd(self.gaussian_kernel, minimum=3)
        self.adaptive_block_size = self._ensure_odd(self.adaptive_block_size, minimum=3)
        self.morph_kernel_size = self._ensure_odd(self.morph_kernel_size, minimum=3)

        # Ograniczenie progów Canny'ego do zakresu 8-bitowego [0, 255]
        self.canny_low = max(0, min(255, int(self.canny_low)))
        self.canny_high = max(self.canny_low, min(255, int(self.canny_high)))
        self.rdp_epsilon = max(0.1, float(self.rdp_epsilon))
        self.min_contour_points = max(2, int(self.min_contour_points))

    @staticmethod
    def _ensure_odd(value: int, minimum: int = 3) -> int:
        val = max(minimum, int(value))
        return val if val % 2 == 1 else val + 1

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class PlotterProfile:
    """Konfiguracja fizyczna plotera i generatora G-code."""

    name: str = "Ploter A4 (Serwo PWM)"

    # 1. Obszar roboczy i układ współrzędnych [mm]
    workspace_width_mm: float = 210.0
    workspace_height_mm: float = 297.0
    origin_mode: Literal["center", "bottom_left"] = "center"
    margin_mm: float = 10.0
    nib_width_mm: float = 0.4         # Grubość stalówki/pisaka (próg scalania mikroszczelin)

    # 2. Kinematyka i prędkości posuwu [mm/min]
    travel_feed_rate: int = 3000      # Prędkość ruchów jałowych G0
    draw_feed_rate: int = 1200        # Prędkość kreślenia G1

    # 3. Sterowanie mechanizmem podnoszenia pisaka
    pen_mode: Literal["servo", "z_axis"] = "servo"
    servo_up_cmd: str = "M5"
    servo_down_cmd: str = "M3 S90"
    pen_dwell_s: float = 0.15         # Zwłoka G4 [s] na fizyczne opadnięcie pisaka
    z_up_mm: float = 5.0
    z_down_mm: float = 0.0
    z_feed_rate: int = 600

    # 4. Optymalizacja trajektorii ATSP
    use_two_opt: bool = True
    merge_micro_gaps: bool = True

    # 5. Komunikacja sprzętowa (Zakładka 2)
    comm_interface: str = "wifi"        # "usb", "bluetooth", "wifi"
    serial_port: str = ""               # np. "COM3" lub "/dev/ttyUSB0"
    baud_rate: int = 115200             # Zgodne z DEBUG_BAUD_RATE = 115200 w ESP32
    wifi_host: str = "192.168.1.100"    # Adres IP wypisywany przez NetworkManager
    wifi_port: int = 5000               # Stały TCP_PORT = 5000 w CommunicationManager.cpp
    start_command: str = "GCODE_RUN"
    auto_start_after_upload: bool = True
    tx_mode: str = "buffer"

    def __post_init__(self) -> None:
        self.name = self.name.strip() or "Bez nazwy"
        self.workspace_width_mm = max(10.0, float(self.workspace_width_mm))
        self.workspace_height_mm = max(10.0, float(self.workspace_height_mm))
        max_margin = min(self.workspace_width_mm, self.workspace_height_mm) * 0.4
        self.margin_mm = max(0.0, min(max_margin, float(self.margin_mm)))
        self.nib_width_mm = max(0.05, float(self.nib_width_mm))
        self.travel_feed_rate = max(60, int(self.travel_feed_rate))
        self.draw_feed_rate = max(60, int(self.draw_feed_rate))
        self.pen_dwell_s = max(0.0, float(self.pen_dwell_s))
        self.comm_interface = (self.comm_interface or "wifi").strip().lower()
        self.baud_rate = int(self.baud_rate)
        self.wifi_port = max(1, min(65535, int(self.wifi_port)))
        self.tx_mode = (self.tx_mode or "buffer").strip().lower()
        if self.tx_mode not in ("buffer", "stream"):
            self.tx_mode = "buffer"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "PlotterProfile":
        """Bezpieczne odtworzenie profilu z JSON."""
        valid_fields = cls.__dataclass_fields__.keys()
        filtered = {k: v for k, v in data.items() if k in valid_fields}
        return cls(**filtered)


def resolve_origin_anchor(
    origin_mode: str | tuple[float, float] | list[float],
    width: float = 1.0,
    height: float = 1.0,
) -> tuple[float, float]:
    """
    Zwraca znormalizowany punkt bazowy (nx, ny) w układzie kartezjańskim [0.0..1.0],
    gdzie (0.0, 0.0) to lewy dolny róg (bottom_left), a (1.0, 1.0) to prawy górny (top_right).
    Obsługiwane formaty `origin_mode`:
    - presety: 'center', 'bottom_left', 'bottom_right', 'top_left', 'top_right'
    - krotka/lista znormalizowana: (0.25, 0.5)
    - tekst znormalizowany: '0.25, 0.5'
    - tekst w milimetrach: 'mm: 50, 100' (przeliczany względem width/height)
    """
    mode = origin_mode.strip().lower() if isinstance(origin_mode, str) else origin_mode
    match mode:
        case "center":
            return (0.5, 0.5)
        case "bottom_left":
            return (0.0, 0.0)
        case "bottom_right":
            return (1.0, 0.0)
        case "top_left":
            return (0.0, 1.0)
        case "top_right":
            return (1.0, 1.0)
        case (nx, ny):
            return (float(nx), float(ny))
        case str() as s if s.startswith("mm:") and "," in s:
            x_str, y_str = s.removeprefix("mm:").split(",", maxsplit=1)
            return (float(x_str) / max(1e-6, width), float(y_str) / max(1e-6, height))
        case str() as s if "," in s:
            x_str, y_str = s.split(",", maxsplit=1)
            return (float(x_str), float(y_str))
        case _:
            return (0.5, 0.5)