from dataclasses import dataclass, field, fields
import dearpygui.dearpygui as dpg
import threading
from core.models import ImageProcessingConfig, PlotterProfile


@dataclass
class AppState:
    """Przechowuje bieżący stan sesji GUI oraz aktywne konfiguracje."""
    image_config: ImageProcessingConfig = field(default_factory=ImageProcessingConfig)
    active_profile: PlotterProfile = field(default_factory=PlotterProfile)

    # Stan pływającego menu bocznego w obu zakładkach
    image_sidebar_open: bool = False
    plotter_sidebar_open: bool = False

    # Mechanizm debouncingu dla suwaków w Zakładce 1
    image_dirty: bool = False
    last_param_change_ts: float = 0.0
    # Wątek przetwarzania obrazu w tle
    active_worker: threading.Thread | None = None 

    hardware_worker: threading.Thread | None = None
    hardware_stop_event: threading.Event = field(default_factory=threading.Event)