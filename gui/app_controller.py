import queue
import threading
import copy
import time
from pathlib import Path
import dearpygui.dearpygui as dpg

from core.models import ImageProcessingConfig, PlotterProfile
from core.profile_manager import ProfileManager
from gui import image_manager, utility
from hardware import communication_worker
from hardware.transports import list_available_serial_ports
from image_processing import processing_worker
from trajectory import drawing_simulator

gcode_queue = queue.Queue()
active_worker_thread = None
_app_state = None
_profile_manager: ProfileManager | None = None

DEBOUNCE_DELAY_S = 0.15 # zwłoka po puszczeniu suwaka [s]

def set_app_state(state) -> None:
    """Rejestruje referencję AppState w kontrolerze."""
    global _app_state
    _app_state = state


def set_profile_manager(manager: ProfileManager) -> None:
    """Rejestruje referencję ProfileManager w kontrolerze."""
    global _profile_manager
    _profile_manager = manager

# --- ZAKŁADKA 1: PODGLĄD OBRAZU ---

def _launch_preview_worker() -> None:
    if _app_state is None:
        return

    cv_img = image_manager.get_cv_image()
    if cv_img is None:
        _app_state.image_dirty = False
        return

    if _app_state.active_worker is not None and _app_state.active_worker.is_alive():
        return

    _app_state.image_dirty = False
    utility.clear_queue(processing_worker.frame_queue)
    config_snapshot = copy.deepcopy(_app_state.image_config)

    _app_state.active_worker = threading.Thread(
        target=processing_worker.preview_image_worker,
        args=(cv_img, config_snapshot),
        daemon=True,
    )
    _app_state.active_worker.start()


def on_image_param_changed(sender=None, app_data=None, user_data=None) -> None:
    if _app_state is None:
        return
    utility.sync_model_from_ui(_app_state.image_config, "cfg_")
    _app_state.image_dirty = True
    _app_state.last_param_change_ts = time.monotonic()


def trigger_image_preview_callback(sender=None, app_data=None, user_data=None) -> None:
    if _app_state is None:
        return
    if image_manager.get_cv_image() is None:
        print("[INFO] Najpierw wczytaj obraz w Zakładce 1.")
        return
    utility.sync_model_from_ui(_app_state.image_config, "cfg_")
    _launch_preview_worker()


def process_debounced_image_update() -> None:
    if _app_state is None or not _app_state.image_dirty:
        return
    if (time.monotonic() - _app_state.last_param_change_ts) < DEBOUNCE_DELAY_S:
        return
    _launch_preview_worker()

def reset_image_config_callback(sender=None, app_data=None, user_data=None) -> None:
    if _app_state is None:
        return
    utility.reset_model_in_ui(_app_state, "image_config", ImageProcessingConfig(), "cfg_")
    _app_state.image_dirty = False
    if image_manager.get_cv_image() is not None:
        _launch_preview_worker()


# --- ZAKŁADKA 2: PROFILE PLOTERÓW I EKSPORT G-CODE ---


def on_profile_selected_callback(sender=None, app_data=None, user_data=None) -> None:
    if _app_state is None or _profile_manager is None:
        return
    selected_name = app_data or dpg.get_value("prof_selector")
    profile = _profile_manager.load_profile(selected_name)
    if profile is None:
        return
    _app_state.active_profile = profile
    utility.apply_model_to_ui(profile, "prof_")
    update_comm_fields_visibility(_app_state.active_profile.comm_interface)


def on_profile_save_callback(sender=None, app_data=None, user_data=None) -> None:
    if _app_state is None or _profile_manager is None:
        return
    utility.sync_model_from_ui(_app_state.active_profile, "prof_")
    if not _app_state.active_profile.name.strip():
        _report_status("Nazwa profilu nie może być pusta.", is_error=True)
        return

    try:
        saved_path = _profile_manager.save_profile(_app_state.active_profile)
    except (OSError, ValueError) as exc:
        _report_status(f"Błąd zapisu profilu '{_app_state.active_profile.name}': {exc}", is_error=True)
        return

    utility.update_combo_items("prof_selector", _profile_manager.list_profiles(), _app_state.active_profile.name)
    utility.apply_model_to_ui(_app_state.active_profile, "prof_")
    _report_status(f"Zapisano profil '{_app_state.active_profile.name}' -> {saved_path}")

def on_profile_delete_callback(sender=None, app_data=None, user_data=None) -> None:
    if _app_state is None or _profile_manager is None:
        return
    target_name = dpg.get_value("prof_selector") if dpg.does_item_exist("prof_selector") else _app_state.active_profile.name
    if not _profile_manager.delete_profile(target_name):
        print("[INFO] Nie można usunąć ostatniego pozostałego profilu.")
        return

    remaining = _profile_manager.load_all()
    if remaining:
        _app_state.active_profile = next(iter(remaining.values()))
        utility.update_combo_items("prof_selector", _profile_manager.list_profiles(), _app_state.active_profile.name)
        utility.apply_model_to_ui(_app_state.active_profile, "prof_")
    print(f"[INFO] Usunięto profil '{target_name}'.")


def reset_plotter_profile_callback(sender=None, app_data=None, user_data=None) -> None:
    if _app_state is None:
        return
    current_name = _app_state.active_profile.name
    utility.reset_model_in_ui(_app_state, "active_profile", PlotterProfile(name=current_name), "prof_")
    update_comm_fields_visibility(_app_state.active_profile.comm_interface) 

def _report_status(message: str, is_error: bool = False) -> None:
    """Zapisuje komunikat do konsoli/crash.log i aktualizuje HardwareStatusText w Zakładce 2."""
    prefix = "[BŁĄD]" if is_error else "[INFO]"
    print(f"{prefix} {message}")
    if dpg.does_item_exist("HardwareStatusText"):
        dpg.set_value("HardwareStatusText", f"Status: {message}")


def _on_export_gcode_selected(sender, app_data, user_data) -> None:
    """Zapisuje zawartość GCodeOutput w UTF-8 (końce linii LF) z obsługą błędów ścieżki."""
    if not isinstance(app_data, dict) or not dpg.does_item_exist("GCodeOutput"):
        return

    raw_path = (app_data.get("file_path_name") or "").strip()
    if not raw_path:
        _report_status("Nie wskazano ścieżki zapisu pliku G-code.", is_error=True)
        return

    gcode_text = dpg.get_value("GCodeOutput")
    out_path = Path(raw_path)

    try:
        if out_path.is_dir():
            _report_status(f"Wskazana ścieżka jest katalogiem: {out_path}", is_error=True)
            return

        # with_name zachowuje kropki w nazwie pliku (np. 'rysunek.v1.2' -> 'rysunek.v1.2.gcode')
        if out_path.suffix.lower() != ".gcode":
            out_path = out_path.with_name(f"{out_path.name}.gcode")

        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(gcode_text, encoding="utf-8", newline="\n")
    except (OSError, ValueError) as exc:
        _report_status(f"Nie udało się zapisać pliku '{out_path.name}': {exc}", is_error=True)
        return

    _report_status(f"Wyeksportowano G-code do: {out_path}")

def setup_export_dialog() -> None:
    if dpg.does_item_exist("ExportGCodeDialog"):
        return
    with dpg.file_dialog(
        show=False,
        callback=_on_export_gcode_selected,
        tag="ExportGCodeDialog",
        default_filename="trajectory",
        width=750,
        height=450,
    ):
        dpg.add_file_extension(".gcode", color=(150, 255, 150, 255))
        dpg.add_file_extension(".*", color=(255, 255, 255, 255))

def open_export_gcode_dialog_callback(sender=None, app_data=None, user_data=None) -> None:
    if not dpg.does_item_exist("GCodeOutput"):
        return
    content = dpg.get_value("GCodeOutput").strip()
    if not content or content.startswith("; Wczytaj obraz"):
        print("[INFO] Najpierw wygeneruj G-code przed eksportem do pliku.")
        return
    if dpg.does_item_exist("ExportGCodeDialog"):
        dpg.show_item("ExportGCodeDialog")


# --- KOLEJKI I URUCHOMIENIE PEŁNEGO POTOKU ---

def process_queues() -> None:
    """Wywoływane w każdej klatce pętli głównej w main.py."""
    utility.drain_queue_to_texture(processing_worker.frame_queue, "Transformed_Image_Texture")
    utility.drain_queue_to_texture(drawing_simulator.simulation_queue, "Final_GCode_Texture")

    while not gcode_queue.empty():
        try:
            payload = gcode_queue.get_nowait()
            if isinstance(payload, tuple):
                gcode_text, stats = payload
                if dpg.does_item_exist("GCodeStatsText"):
                    dpg.set_value(
                        "GCodeStatsText",
                        f"  |  Ścieżki: {stats['strokes']} | "
                        f"G1: {stats['draw_distance_mm']:.1f} mm | "
                        f"G0: {stats['travel_distance_mm']:.1f} mm | "
                        f"Czas: ~{stats['estimated_time_sec']:.1f} s",
                    )
            else:
                gcode_text = payload

            if dpg.does_item_exist("GCodeOutput"):
                dpg.set_value("GCodeOutput", gcode_text)
        except queue.Empty:
            break
    while not communication_worker.telemetry_queue.empty():
        try:
            progress, status_msg, is_running = communication_worker.telemetry_queue.get_nowait()
            clamped = max(0.0, min(1.0, progress))
            if dpg.does_item_exist("HardwareProgressBar"):
                dpg.set_value("HardwareProgressBar", clamped)
                dpg.configure_item("HardwareProgressBar", overlay=f"{clamped * 100.0:.0f}%")
            if dpg.does_item_exist("HardwareStatusText"):
                dpg.set_value("HardwareStatusText", f"Status: {status_msg}")
            if dpg.does_item_exist("BtnSendGCode"):
                dpg.configure_item("BtnSendGCode", enabled=not is_running)
        except queue.Empty:
            break 


def open_file_dialog_callback(sender=None, app_data=None, user_data=None) -> None:
    if dpg.does_item_exist("FileDialog"):
        dpg.show_item("FileDialog")


def start_processing_callback(sender=None, app_data=None, user_data=None) -> None:
    """Uruchamia pełne przetwarzanie obrazu, optymalizację ATSP i symulację G-code."""
    global active_worker_thread

    cv_img = image_manager.get_cv_image()
    if cv_img is None:
        print("[INFO] Najpierw wczytaj obraz w Zakładce 1.")
        return

    if active_worker_thread is not None and active_worker_thread.is_alive():
        print("[INFO] Przetwarzanie jest już w toku.")
        return

    cfg_snapshot = None
    prof_snapshot = None
    if _app_state is not None:
        utility.sync_model_from_ui(_app_state.image_config, "cfg_")
        utility.sync_model_from_ui(_app_state.active_profile, "prof_")
        cfg_snapshot = copy.deepcopy(_app_state.image_config)
        prof_snapshot = copy.deepcopy(_app_state.active_profile)

    utility.clear_queue(processing_worker.frame_queue)
    utility.clear_queue(drawing_simulator.simulation_queue)
    utility.clear_queue(gcode_queue)

    active_worker_thread = threading.Thread(
        target=processing_worker.background_processing_worker,
        args=(cv_img, gcode_queue, cfg_snapshot, prof_snapshot),
        daemon=True,
    )
    active_worker_thread.start()

# --- KOMUNIKACJA ZE SPRZĘTEM PLOTERA ---

def _is_hardware_busy() -> bool:
    """Sprawdza, czy wątek komunikacji zajmuje obecnie port COM lub gniazdo TCP."""
    return (
        _app_state is not None
        and _app_state.hardware_worker is not None
        and _app_state.hardware_worker.is_alive()
    )


def _snapshot_active_profile() -> PlotterProfile:
    """Synchronizuje pola `prof_*` z UI (z walidacją w `__post_init__`) i zwraca kopię profilu."""
    assert _app_state is not None
    utility.sync_model_from_ui(_app_state.active_profile, "prof_")
    return copy.deepcopy(_app_state.active_profile)


def update_comm_fields_visibility(interface: str, tx_mode: str) -> None:
    """Przełącza widoczność pól Serial/Wi-Fi oraz opcji specyficznych dla trybu buffer."""
    is_wifi = (interface or "").strip().lower() == "wifi"
    is_buffer = (tx_mode or "buffer").strip().lower() == "buffer"
    if dpg.does_item_exist("PlotterSerialGroup"):
        dpg.configure_item("PlotterSerialGroup", show=not is_wifi)
    if dpg.does_item_exist("PlotterWifiGroup"):
        dpg.configure_item("PlotterWifiGroup", show=is_wifi)
    if dpg.does_item_exist("PlotterBufferGroup"):
        dpg.configure_item("PlotterBufferGroup", show=is_buffer)


def on_comm_interface_changed_callback(sender=None, app_data=None, user_data=None) -> None:
    """Obsługuje zmianę medium transmisji (usb / bluetooth / wifi) w menu Zakładki 2."""
    selected = (
        app_data
        if app_data is not None
        else (dpg.get_value("prof_comm_interface") if dpg.does_item_exist("prof_comm_interface") else "wifi")
    )
    if _app_state is not None:
        _app_state.active_profile.comm_interface = selected
    update_comm_fields_visibility(selected)
    if selected != "wifi":
        on_refresh_ports_callback()


def on_tx_mode_changed_callback(sender=None, app_data=None, user_data=None) -> None:
    """Obsługuje przełączenie trybu transmisji ('buffer' / 'stream')."""
    selected = (
        app_data
        if app_data is not None
        else (dpg.get_value("prof_tx_mode") if dpg.does_item_exist("prof_tx_mode") else "buffer")
    )
    if _app_state is not None:
        _app_state.active_profile.tx_mode = selected
        update_comm_fields_visibility(_app_state.active_profile.comm_interface, selected)


def on_refresh_ports_callback(sender=None, app_data=None, user_data=None) -> None:
    """Skanuje dostępne porty COM / tty i aktualizuje listę `prof_serial_port`."""
    ports = list_available_serial_ports()
    current = dpg.get_value("prof_serial_port") if dpg.does_item_exist("prof_serial_port") else ""
    selected = current if current in ports else (ports[0] if ports else "")

    utility.update_combo_items("prof_serial_port", ports, selected if ports else None)
    # update_combo_items pomija set_value, gdy lista `ports` jest pusta — czyścimy stary tekst jawnie
    if not ports and dpg.does_item_exist("prof_serial_port"):
        dpg.set_value("prof_serial_port", "")

    if _app_state is not None:
        _app_state.active_profile.serial_port = selected


def send_gcode_to_plotter_callback(sender=None, app_data=None, user_data=None) -> None:
    """Uruchamia wątek wysyłający wygenerowany G-code protokołem GCODE_UPLOAD."""
    if _app_state is None or not dpg.does_item_exist("GCodeOutput"):
        return

    if _is_hardware_busy():
        if dpg.does_item_exist("HardwareStatusText"):
            dpg.set_value("HardwareStatusText", "Status: Połączenie ze sterownikiem jest już zajęte.")
        return

    gcode_text = dpg.get_value("GCodeOutput").strip()
    if not gcode_text or gcode_text.startswith("; Wczytaj obraz"):
        if dpg.does_item_exist("HardwareStatusText"):
            dpg.set_value("HardwareStatusText", "Status: Najpierw wygeneruj G-code!")
        return

    prof_snapshot = _snapshot_active_profile()
    utility.clear_queue(communication_worker.telemetry_queue)
    _app_state.hardware_stop_event.clear()

    if dpg.does_item_exist("BtnSendGCode"):
        dpg.configure_item("BtnSendGCode", enabled=False)

    _app_state.hardware_worker = threading.Thread(
        target=communication_worker.send_gcode_worker,
        args=(gcode_text, prof_snapshot, _app_state.hardware_stop_event),
        daemon=True,
    )
    _app_state.hardware_worker.start()


def stop_plotter_transmission_callback(sender=None, app_data=None, user_data=None) -> None:
    """
    Przerywa trwający transfer (hardware_stop_event) lub wysyła priorytetową komendę
    'stop' do plotera, gdy gniazdo TCP / port COM nie jest zajęte.
    """
    if _app_state is None:
        return

    if _is_hardware_busy():
        # WiFiServer w ESP32 obsługuje 1 klienta naraz, a COM jest wyłączny — nie otwieramy drugiego połączenia
        _app_state.hardware_stop_event.set()
        if dpg.does_item_exist("HardwareStatusText"):
            dpg.set_value("HardwareStatusText", "Status: Przerywanie bieżącej operacji...")
        return

    prof_snapshot = _snapshot_active_profile()
    utility.clear_queue(communication_worker.telemetry_queue)

    if dpg.does_item_exist("BtnSendGCode"):
        dpg.configure_item("BtnSendGCode", enabled=False)

    _app_state.hardware_worker = threading.Thread(
        target=communication_worker.send_emergency_stop,
        args=(prof_snapshot,),
        daemon=True,
    )
    _app_state.hardware_worker.start()