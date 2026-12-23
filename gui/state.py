from dataclasses import dataclass, field
from enum import Enum
import threading

from core.models import ImageProcessingConfig, PlotterProfile


class StatusLevel(str, Enum):
    """Poziom komunikatu wyświetlanego na pasku statusu plotera."""
    INFO = "info"
    WARN = "warn"
    ERROR = "error"


class OutdatedGCodeAction(str, Enum):
    """Akcja zablokowana oknem potwierdzenia przy nieaktualnym G-code."""
    EXPORT = "export"
    SEND = "send"


@dataclass
class AppState:
    """Centralny stan sesji GUI, uchwytów wątków roboczych oraz aktywnych konfiguracji."""
    image_config: ImageProcessingConfig = field(default_factory=ImageProcessingConfig)
    active_profile: PlotterProfile = field(default_factory=PlotterProfile)

    # Stan pływających nakładek bocznych (kontrakt z DRAWER_CONFIG w layout_manager.py)
    image_sidebar_open: bool = False
    plotter_sidebar_open: bool = False

    # Mechanizm debouncingu podglądu obrazu (Zakładka 1)
    image_dirty: bool = False
    last_param_change_ts: float = 0.0

    # Jawne uchwyty wątków roboczych
    preview_worker: threading.Thread | None = None
    gcode_worker: threading.Thread | None = None
    sim_worker: threading.Thread | None = None
    sim_stop_event: threading.Event = field(default_factory=threading.Event)
    hardware_worker: threading.Thread | None = None
    hardware_stop_event: threading.Event = field(default_factory=threading.Event)

    # Stan wygenerowanej trajektorii, walidacji G-code i modala potwierdzenia
    last_paths_px: list | None = None
    last_image_shape: tuple | None = None
    last_gcode_signature: tuple | None = None
    status_is_gcode_notice: bool = False
    pending_outdated_action: OutdatedGCodeAction | None = None