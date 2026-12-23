import copy
import hashlib
from pathlib import Path
import queue
import threading
import time
import dearpygui.dearpygui as dpg

from core.models import ImageProcessingConfig, PlotterProfile
from core.profile_manager import ProfileManager
from gui import image_manager, utility
from gui.state import AppState, OutdatedGCodeAction, StatusLevel
from gui.tabs.plotter_tab import OUTDATED_MODAL_SIZE
from hardware import communication_worker
from hardware.transports import list_available_serial_ports
from image_processing import processing_worker
from trajectory import drawing_simulator

DEBOUNCE_DELAY_S = 0.15  # zwłoka po puszczeniu suwaka [s]

_COMM_ONLY_FIELDS = frozenset({
    "name",
    "comm_interface",
    "serial_port",
    "baud_rate",
    "wifi_host",
    "wifi_port",
    "auto_start_after_upload",
    "start_command",
})
_HARDWARE_ACTION_BUTTONS = ("BtnSendGCode", "BtnRunGCode", "BtnHomePlotter")
_GCODE_PLACEHOLDER_PREFIX = "; Wczytaj obraz"
_OUTDATED_TAG = "  |  [NIEAKTUALNY G-CODE]"
_STATUS_COLORS: dict[StatusLevel, tuple[int, int, int]] = {
    StatusLevel.INFO: (180, 200, 220),
    StatusLevel.WARN: (255, 190, 70),
    StatusLevel.ERROR: (255, 100, 100),
}


def _fingerprint_image(cv_img) -> tuple | None:
    """Tworzy deterministyczny skrót obrazu (unikając kolizji po adresie id())."""
    if cv_img is None or cv_img.size == 0:
        return None
    flat = cv_img.ravel()
    digest = hashlib.blake2b(memoryview(flat), digest_size=16).digest()
    return (cv_img.shape, str(cv_img.dtype), digest)


def compute_gcode_signature(cv_img, cfg: ImageProcessingConfig, prof: PlotterProfile) -> tuple:
    """Buduje odcisk parametrów wpływających na wynikowy G-code (w tym tx_mode)."""
    cfg_items = tuple(
        sorted(
            (k, round(v, 5) if isinstance(v, float) else v)
            for k, v in vars(cfg).items()
            if k != "preview_mode"
        )
    )
    prof_items = tuple(
        sorted(
            (k, round(v, 5) if isinstance(v, float) else v)
            for k, v in vars(prof).items()
            if k not in _COMM_ONLY_FIELDS
        )
    )
    return (_fingerprint_image(cv_img), cfg_items, prof_items)


def _is_placeholder_or_empty(gcode_text: str) -> bool:
    """Sprawdza, czy bufor G-code jest pusty lub zawiera tekst zastępczy."""
    return not gcode_text or gcode_text.startswith(_GCODE_PLACEHOLDER_PREFIX)


class AppController:
    """Koordynuje zdarzenia DearPyGui, walidację G-code, profile i wątki robocze."""

    def __init__(self, state: AppState, profile_manager: ProfileManager) -> None:
        self.state = state
        self.profile_manager = profile_manager
        self.gcode_queue: queue.Queue = queue.Queue()

    # --- INICJALIZACJA UI I STATUS ---

    def setup_export_dialog(self) -> None:
        """Tworzy okno dialogowe eksportu pliku .gcode, jeśli jeszcze nie istnieje."""
        if dpg.does_item_exist("ExportGCodeDialog"):
            return
        with dpg.file_dialog(
            show=False,
            callback=self._on_export_gcode_selected,
            tag="ExportGCodeDialog",
            default_filename="trajectory",
            width=750,
            height=450,
        ):
            dpg.add_file_extension(".gcode", color=(150, 255, 150, 255))
            dpg.add_file_extension(".*", color=(255, 255, 255, 255))

    def _report_status(
        self,
        message: str,
        level: StatusLevel = StatusLevel.INFO,
        *,
        is_gcode_notice: bool = False,
    ) -> None:
        """Aktualizuje pasek statusu w panelu plotera oraz wypisuje wpis do konsoli."""
        self.state.status_is_gcode_notice = is_gcode_notice
        print(f"[{level.value.upper()}] {message}")
        if dpg.does_item_exist("HardwareStatusText"):
            dpg.set_value("HardwareStatusText", f"Status: {message}")
            dpg.configure_item("HardwareStatusText", color=_STATUS_COLORS[level])

    def _set_hardware_buttons_enabled(self, enabled: bool) -> None:
        for tag in _HARDWARE_ACTION_BUTTONS:
            if dpg.does_item_exist(tag):
                dpg.configure_item(tag, enabled=enabled)

    def open_file_dialog_callback(self, sender=None, app_data=None, user_data=None) -> None:
        """Otwiera okno wyboru obrazu wejściowego."""
        if dpg.does_item_exist("FileDialog"):
            dpg.show_item("FileDialog")

    # --- ZAKŁADKA 1: PODGLĄD OBRAZU I DEBOUNCING ---

    def _launch_preview_worker(self) -> None:
        cv_img = image_manager.get_cv_image()
        if cv_img is None:
            self.state.image_dirty = False
            return
        if self.state.preview_worker is not None and self.state.preview_worker.is_alive():
            return

        self.state.image_dirty = False
        utility.clear_queue(processing_worker.frame_queue)
        config_snapshot = copy.deepcopy(self.state.image_config)

        self.state.preview_worker = threading.Thread(
            target=processing_worker.preview_image_worker,
            args=(cv_img, config_snapshot),
            daemon=True,
        )
        self.state.preview_worker.start()

    def on_image_param_changed(self, sender=None, app_data=None, user_data=None) -> None:
        """Rejestruje zmianę parametru przetwarzania obrazu do odświeżenia z opóźnieniem."""
        utility.sync_model_from_ui(self.state.image_config, "cfg_")
        self.state.image_dirty = True
        self.state.last_param_change_ts = time.monotonic()

    def trigger_image_preview_callback(self, sender=None, app_data=None, user_data=None) -> None:
        """Natychmiast uruchamia podgląd potoku przetwarzania obrazu w Zakładce 1."""
        if image_manager.get_cv_image() is None:
            print("[INFO] Najpierw wczytaj obraz w Zakładce 1.")
            return
        utility.sync_model_from_ui(self.state.image_config, "cfg_")
        self._launch_preview_worker()

    def process_debounced_image_update(self) -> None:
        """Uruchamia wątek podglądu po upływie zwłoki DEBOUNCE_DELAY_S od ostatniej zmiany."""
        if not self.state.image_dirty:
            return
        if (time.monotonic() - self.state.last_param_change_ts) < DEBOUNCE_DELAY_S:
            return
        self._launch_preview_worker()

    def reset_image_config_callback(self, sender=None, app_data=None, user_data=None) -> None:
        """Przywraca domyślne parametry potoku przetwarzania obrazu."""
        utility.reset_model_in_ui(self.state, "image_config", ImageProcessingConfig(), "cfg_")
        self.state.image_dirty = False
        if image_manager.get_cv_image() is not None:
            self._launch_preview_worker()

    # --- ZAKŁADKA 2: PROFILE PLOTERÓW I INTERFEJS KOMUNIKACJI ---

    def _snapshot_active_profile(self) -> PlotterProfile:
        """Synchronizuje pola `prof_*` z UI (z walidacją) i zwraca głęboką kopię profilu."""
        utility.sync_model_from_ui(self.state.active_profile, "prof_")
        return copy.deepcopy(self.state.active_profile)

    def _apply_profile_to_ui(self, profile: PlotterProfile) -> None:
        """Ustawia aktywny profil w stanie aplikacji oraz odświeża widżety i sekcje UI."""
        self.state.active_profile = profile
        utility.apply_model_to_ui(profile, "prof_")
        self.update_comm_fields_visibility(profile.comm_interface, profile.tx_mode)

    def update_comm_fields_visibility(self, interface: str, tx_mode: str | None = None) -> None:
        """Przełącza widoczność grup kontrolek USB/Wi-Fi oraz opcji trybu buforowego."""
        mode = tx_mode if tx_mode is not None else self.state.active_profile.tx_mode
        is_wifi = (interface or "").strip().lower() == "wifi"
        is_buffer = (mode or "buffer").strip().lower() == "buffer"

        if dpg.does_item_exist("PlotterSerialGroup"):
            dpg.configure_item("PlotterSerialGroup", show=not is_wifi)
        if dpg.does_item_exist("PlotterWifiGroup"):
            dpg.configure_item("PlotterWifiGroup", show=is_wifi)
        if dpg.does_item_exist("PlotterBufferGroup"):
            dpg.configure_item("PlotterBufferGroup", show=is_buffer)

    def on_profile_selected_callback(self, sender=None, app_data=None, user_data=None) -> None:
        """Wczytuje profil wskazany na liście wyboru w panelu plotera."""
        selected_name = app_data or (
            dpg.get_value("prof_selector") if dpg.does_item_exist("prof_selector") else None
        )
        if not selected_name:
            return
        profile = self.profile_manager.load_profile(selected_name)
        if profile is not None:
            self._apply_profile_to_ui(profile)

    def on_profile_save_callback(self, sender=None, app_data=None, user_data=None) -> None:
        """Waliduje i zapisuje bieżący profil plotera do pliku JSON."""
        utility.sync_model_from_ui(self.state.active_profile, "prof_")
        if not self.state.active_profile.name.strip():
            self._report_status("Nazwa profilu nie może być pusta.", level=StatusLevel.ERROR)
            return

        try:
            saved_path = self.profile_manager.save_profile(self.state.active_profile)
        except (OSError, ValueError) as exc:
            self._report_status(
                f"Błąd zapisu profilu '{self.state.active_profile.name}': {exc}",
                level=StatusLevel.ERROR,
            )
            return

        utility.update_combo_items(
            "prof_selector",
            self.profile_manager.list_profiles(),
            self.state.active_profile.name,
        )
        utility.apply_model_to_ui(self.state.active_profile, "prof_")
        self._report_status(f"Zapisano profil '{self.state.active_profile.name}' -> {saved_path}")

    def on_profile_delete_callback(self, sender=None, app_data=None, user_data=None) -> None:
        """Usuwa wskazany profil (chroniąc ostatni dostępny w katalogu)."""
        target_name = (
            dpg.get_value("prof_selector")
            if dpg.does_item_exist("prof_selector")
            else self.state.active_profile.name
        )
        try:
            deleted = self.profile_manager.delete_profile(target_name)
        except OSError as exc:
            self._report_status(
                f"Nie udało się usunąć profilu '{target_name}': {exc}",
                level=StatusLevel.ERROR,
            )
            return

        if not deleted:
            self._report_status(
                "Nie można usunąć ostatniego lub nieistniejącego profilu.",
                level=StatusLevel.WARN,
            )
            return

        remaining = self.profile_manager.load_all()
        if remaining:
            next_profile = next(iter(remaining.values()))
            utility.update_combo_items(
                "prof_selector",
                sorted(remaining.keys()),
                next_profile.name,
            )
            self._apply_profile_to_ui(next_profile)
        self._report_status(f"Usunięto profil '{target_name}'.")

    def reset_plotter_profile_callback(self, sender=None, app_data=None, user_data=None) -> None:
        """Przywraca domyślne parametry bieżącego profilu z zachowaniem jego nazwy."""
        current_name = self.state.active_profile.name
        utility.reset_model_in_ui(
            self.state,
            "active_profile",
            PlotterProfile(name=current_name),
            "prof_",
        )
        self.update_comm_fields_visibility(
            self.state.active_profile.comm_interface,
            self.state.active_profile.tx_mode,
        )

    def on_comm_interface_changed_callback(self, sender=None, app_data=None, user_data=None) -> None:
        """Obsługuje zmianę medium transmisji (usb / bluetooth / wifi)."""
        selected = (
            app_data
            if app_data is not None
            else (
                dpg.get_value("prof_comm_interface")
                if dpg.does_item_exist("prof_comm_interface")
                else "wifi"
            )
        )
        self.state.active_profile.comm_interface = selected
        self.update_comm_fields_visibility(selected)
        if selected != "wifi":
            self.on_refresh_ports_callback()

    def on_tx_mode_changed_callback(self, sender=None, app_data=None, user_data=None) -> None:
        """Obsługuje przełączenie trybu transmisji ('buffer' / 'stream')."""
        selected = (
            app_data
            if app_data is not None
            else (
                dpg.get_value("prof_tx_mode")
                if dpg.does_item_exist("prof_tx_mode")
                else "buffer"
            )
        )
        self.state.active_profile.tx_mode = selected
        self.update_comm_fields_visibility(self.state.active_profile.comm_interface, selected)

    def on_refresh_ports_callback(self, sender=None, app_data=None, user_data=None) -> None:
        """Skanuje dostępne porty COM / tty i aktualizuje listę `prof_serial_port`."""
        ports = list_available_serial_ports()
        current = dpg.get_value("prof_serial_port") if dpg.does_item_exist("prof_serial_port") else ""
        selected = current if current in ports else (ports[0] if ports else "")

        utility.update_combo_items("prof_serial_port", ports, selected if ports else None)
        if not ports and dpg.does_item_exist("prof_serial_port"):
            dpg.set_value("prof_serial_port", "")

        self.state.active_profile.serial_port = selected

    # --- ZAKŁADKA 2: GENEROWANIE, WALIDACJA AKTUALNOŚCI, MODAL I EKSPORT G-CODE ---

    def _is_gcode_outdated(self) -> bool:
        """Porównuje bieżące parametry z sygnaturą ostatnio wygenerowanego G-code."""
        if self.state.last_gcode_signature is None:
            return False
        cfg_copy = copy.deepcopy(self.state.image_config)
        prof_copy = copy.deepcopy(self.state.active_profile)
        utility.sync_model_from_ui(cfg_copy, "cfg_")
        utility.sync_model_from_ui(prof_copy, "prof_")
        current = compute_gcode_signature(image_manager.get_cv_image(), cfg_copy, prof_copy)
        return current != self.state.last_gcode_signature

    def _mark_stats_outdated(self) -> None:
        if not dpg.does_item_exist("GCodeStatsText"):
            return
        current = dpg.get_value("GCodeStatsText")
        if _OUTDATED_TAG not in current:
            dpg.set_value("GCodeStatsText", current + _OUTDATED_TAG)

    def _strip_outdated_tag(self) -> None:
        if not dpg.does_item_exist("GCodeStatsText"):
            return
        current = dpg.get_value("GCodeStatsText")
        if _OUTDATED_TAG in current:
            dpg.set_value("GCodeStatsText", current.replace(_OUTDATED_TAG, ""))

    def _set_gcode_outdated_warning(self, message: str) -> None:
        self._mark_stats_outdated()
        if not self._is_hardware_busy():
            self._report_status(message, level=StatusLevel.WARN, is_gcode_notice=True)

    def _clear_gcode_outdated_warning(self, status_msg: str | None = None) -> None:
        self._strip_outdated_tag()
        if self.state.status_is_gcode_notice and not self._is_hardware_busy() and status_msg is not None:
            self._report_status(status_msg, level=StatusLevel.INFO, is_gcode_notice=True)

    def _show_outdated_gcode_modal(self, action: OutdatedGCodeAction) -> None:
        """Blokuje zapis lub wysyłkę oknem modalnym wymagającym jawnej decyzji użytkownika."""
        self.state.pending_outdated_action = action

        if not dpg.does_item_exist("OutdatedGCodeModal"):
            self._report_status(
                "Błąd UI: brak okna potwierdzenia 'OutdatedGCodeModal'.",
                level=StatusLevel.ERROR,
            )
            return

        if action is OutdatedGCodeAction.SEND:
            body = (
                "Parametry obrazu, profilu plotera lub trybu transmisji zmieniły się "
                "od ostatniego generowania G-code.\n\n"
                "Wysłanie nieaktualnego kodu może spowodować błąd na ploterze "
                "(np. niezgodne G4 P, komendę M2 lub wyjazd poza obszar roboczy).\n"
                "Czy na pewno chcesz wysłać obecny G-code?"
            )
            confirm_label = "Wyślij mimo to"
        else:
            body = (
                "Parametry obrazu, profilu plotera lub trybu transmisji zmieniły się "
                "od ostatniego generowania G-code.\n\n"
                "Zapisanie nieaktualnego pliku może skutkować kodem niezgodnym "
                "z bieżącym profilem maszyny.\n"
                "Czy na pewno chcesz zapisać obecny plik?"
            )
            confirm_label = "Zapisz mimo to"

        dpg.set_value("OutdatedGCodeModalText", body)
        dpg.configure_item("BtnOutdatedConfirm", label=confirm_label)

        modal_w, modal_h = OUTDATED_MODAL_SIZE
        vp_w = dpg.get_viewport_client_width()
        vp_h = dpg.get_viewport_client_height()
        dpg.configure_item(
            "OutdatedGCodeModal",
            pos=(max(20, (vp_w - modal_w) // 2), max(20, (vp_h - modal_h) // 2)),
            show=True,
        )
        dpg.focus_item("OutdatedGCodeModal")

    def on_outdated_modal_confirm_callback(self, sender=None, app_data=None, user_data=None) -> None:
        """Kontynuuje zapis lub wysyłkę po potwierdzeniu użycia nieaktualnego kodu."""
        action = self.state.pending_outdated_action
        self.state.pending_outdated_action = None
        if dpg.does_item_exist("OutdatedGCodeModal"):
            dpg.hide_item("OutdatedGCodeModal")

        if action is OutdatedGCodeAction.EXPORT:
            if dpg.does_item_exist("ExportGCodeDialog"):
                dpg.show_item("ExportGCodeDialog")
        elif action is OutdatedGCodeAction.SEND and dpg.does_item_exist("GCodeOutput"):
            self._execute_send_gcode(dpg.get_value("GCodeOutput").strip())

    def on_outdated_modal_regenerate_callback(self, sender=None, app_data=None, user_data=None) -> None:
        """Zamyka modal i natychmiast uruchamia ponowne generowanie G-code."""
        self.state.pending_outdated_action = None
        if dpg.does_item_exist("OutdatedGCodeModal"):
            dpg.hide_item("OutdatedGCodeModal")
        self.start_processing_callback()

    def on_outdated_modal_cancel_callback(self, sender=None, app_data=None, user_data=None) -> None:
        """Anuluje akcję i zamyka modal, pozostawiając ostrzeżenie aktywne."""
        self.state.pending_outdated_action = None
        if dpg.does_item_exist("OutdatedGCodeModal"):
            dpg.hide_item("OutdatedGCodeModal")

    def start_processing_callback(self, sender=None, app_data=None, user_data=None) -> None:
        """Generuje G-code i ścieżki pikselowe bez automatycznego uruchamiania symulacji."""
        cv_img = image_manager.get_cv_image()
        if cv_img is None:
            self._report_status("Najpierw wczytaj obraz w Zakładce 1.", level=StatusLevel.WARN)
            return
        if self.state.gcode_worker is not None and self.state.gcode_worker.is_alive():
            return

        utility.sync_model_from_ui(self.state.image_config, "cfg_")
        prof_snapshot = self._snapshot_active_profile()
        cfg_snapshot = copy.deepcopy(self.state.image_config)
        sig = compute_gcode_signature(cv_img, cfg_snapshot, prof_snapshot)

        self._clear_gcode_outdated_warning("Generowanie aktualnego G-code...")
        utility.clear_queue(self.gcode_queue)
        self.state.gcode_worker = threading.Thread(
            target=processing_worker.generate_gcode_only_worker,
            args=(cv_img, self.gcode_queue, cfg_snapshot, prof_snapshot, sig),
            daemon=True,
        )
        self.state.gcode_worker.start()

    def open_export_gcode_dialog_callback(self, sender=None, app_data=None, user_data=None) -> None:
        """Otwiera okno zapisu G-code lub modal ostrzegawczy przy nieaktualnych parametrach."""
        if not dpg.does_item_exist("GCodeOutput"):
            return
        content = dpg.get_value("GCodeOutput").strip()
        if _is_placeholder_or_empty(content):
            self._report_status(
                "Najpierw wygeneruj G-code przed eksportem do pliku.",
                level=StatusLevel.WARN,
            )
            return
        if self._is_gcode_outdated():
            self._set_gcode_outdated_warning(
                "Uwaga: Zmieniono parametry. Wygeneruj G-code ponownie przed zapisem!"
            )
            self._show_outdated_gcode_modal(OutdatedGCodeAction.EXPORT)
            return
        if dpg.does_item_exist("ExportGCodeDialog"):
            dpg.show_item("ExportGCodeDialog")

    def _on_export_gcode_selected(self, sender=None, app_data=None, user_data=None) -> None:
        """Zapisuje zawartość GCodeOutput w UTF-8 (końce linii LF)."""
        if not isinstance(app_data, dict) or not dpg.does_item_exist("GCodeOutput"):
            return

        raw_path = (app_data.get("file_path_name") or "").strip()
        if not raw_path:
            self._report_status(
                "Nie wskazano ścieżki zapisu pliku G-code.",
                level=StatusLevel.ERROR,
            )
            return

        gcode_text = dpg.get_value("GCodeOutput")
        out_path = Path(raw_path)

        try:
            if out_path.is_dir():
                self._report_status(
                    f"Wskazana ścieżka jest katalogiem: {out_path}",
                    level=StatusLevel.ERROR,
                )
                return
            # with_name zachowuje kropki w nazwie (np. 'rysunek.v1.2' -> 'rysunek.v1.2.gcode')
            if out_path.suffix.lower() != ".gcode":
                out_path = out_path.with_name(f"{out_path.name}.gcode")

            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(gcode_text, encoding="utf-8", newline="\n")
        except (OSError, ValueError) as exc:
            self._report_status(
                f"Nie udało się zapisać pliku '{out_path.name}': {exc}",
                level=StatusLevel.ERROR,
            )
            return

        self._report_status(f"Wyeksportowano G-code do: {out_path}")

    # --- ZAKŁADKA 2: SYMULACJA I KOMUNIKACJA SPRZĘTOWA ---

    def _is_hardware_busy(self) -> bool:
        """Sprawdza, czy wątek komunikacji zajmuje port COM lub gniazdo TCP."""
        return self.state.hardware_worker is not None and self.state.hardware_worker.is_alive()

    def _launch_hardware_thread(self, target, args: tuple) -> None:
        if self._is_hardware_busy():
            self._report_status("Połączenie ze sterownikiem jest już zajęte.", level=StatusLevel.WARN)
            return
        utility.clear_queue(communication_worker.telemetry_queue)
        self.state.hardware_stop_event.clear()
        self._set_hardware_buttons_enabled(False)
        self.state.hardware_worker = threading.Thread(target=target, args=args, daemon=True)
        self.state.hardware_worker.start()

    def _execute_send_gcode(self, gcode_text: str) -> None:
        if _is_placeholder_or_empty(gcode_text):
            self._report_status("Najpierw wygeneruj G-code!", level=StatusLevel.WARN)
            return
        prof_snapshot = self._snapshot_active_profile()
        prof_snapshot.auto_start_after_upload = False
        self._launch_hardware_thread(
            communication_worker.send_gcode_worker,
            (gcode_text, prof_snapshot, self.state.hardware_stop_event),
        )

    def simulate_gcode_callback(self, sender=None, app_data=None, user_data=None) -> None:
        """Uruchamia lub restartuje animację symulatora na wygenerowanych ścieżkach."""
        if not self.state.last_paths_px or self.state.last_image_shape is None:
            self._report_status("Najpierw kliknij 'Generuj G-code'.", level=StatusLevel.WARN)
            return

        if self.state.sim_worker is not None and self.state.sim_worker.is_alive():
            self.state.sim_stop_event.set()
            self.state.sim_worker.join(timeout=0.3)

        self.state.sim_stop_event.clear()
        prof_snapshot = self._snapshot_active_profile()
        utility.clear_queue(drawing_simulator.simulation_queue)
        self.state.sim_worker = threading.Thread(
            target=drawing_simulator.simulate_drawing_worker,
            args=(
                self.state.last_paths_px,
                self.state.last_image_shape,
                30,
                prof_snapshot,
                self.state.sim_stop_event,
            ),
            daemon=True,
        )
        self.state.sim_worker.start()

    def send_gcode_to_plotter_callback(self, sender=None, app_data=None, user_data=None) -> None:
        """Wysyła G-code do plotera; przy nieaktualnym kodzie wymaga potwierdzenia w modalu."""
        if not dpg.does_item_exist("GCodeOutput"):
            return
        if self._is_hardware_busy():
            self._report_status("Połączenie ze sterownikiem jest już zajęte.", level=StatusLevel.WARN)
            return
        gcode_text = dpg.get_value("GCodeOutput").strip()
        if _is_placeholder_or_empty(gcode_text):
            self._report_status("Najpierw wygeneruj G-code!", level=StatusLevel.WARN)
            return
        if self._is_gcode_outdated():
            self._set_gcode_outdated_warning(
                "Uwaga: Zmieniono parametry. Wygeneruj G-code ponownie przed wysłaniem!"
            )
            self._show_outdated_gcode_modal(OutdatedGCodeAction.SEND)
            return
        self._execute_send_gcode(gcode_text)

    def home_plotter_callback(self, sender=None, app_data=None, user_data=None) -> None:
        """Wysyła komendę bazowania ('home' w trybie buffer, '$H' w trybie stream)."""
        prof_snapshot = self._snapshot_active_profile()
        is_stream = prof_snapshot.tx_mode == "stream"
        home_cmd = "$H" if is_stream else "home"
        expected = None if is_stream else "HOME ACCEPTED"
        timeout_s = 30.0 if is_stream else 2.0
        self._launch_hardware_thread(
            communication_worker.send_control_command,
            (
                prof_snapshot,
                home_cmd,
                expected,
                timeout_s,
                prof_snapshot.comm_interface != "wifi",
                self.state.hardware_stop_event,
            ),
        )

    def run_plotter_gcode_callback(self, sender=None, app_data=None, user_data=None) -> None:
        """Wysyła komendę uruchomienia programu wgranego do pamięci ESP32 (GCODE_RUN)."""
        prof_snapshot = self._snapshot_active_profile()
        if prof_snapshot.tx_mode == "stream":
            self._report_status(
                "Przycisk 'Uruchom' dotyczy wyłącznie trybu 'buffer' (ESP32).",
                level=StatusLevel.WARN,
            )
            return
        cmd = prof_snapshot.start_command.strip() or "GCODE_RUN"
        expected = "GCODE RUN STARTED" if cmd == "GCODE_RUN" else None
        self._launch_hardware_thread(
            communication_worker.send_control_command,
            (
                prof_snapshot,
                cmd,
                expected,
                2.0,
                prof_snapshot.comm_interface != "wifi",
                self.state.hardware_stop_event,
            ),
        )

    def stop_plotter_transmission_callback(self, sender=None, app_data=None, user_data=None) -> None:
        """Przerywa trwający transfer lub wysyła zatrzymanie awaryjne, gdy kanał jest wolny."""
        if self._is_hardware_busy():
            self.state.hardware_stop_event.set()
            self._report_status("Przerywanie bieżącej operacji...", level=StatusLevel.WARN)
            return
        prof_snapshot = self._snapshot_active_profile()
        self._launch_hardware_thread(communication_worker.send_emergency_stop, (prof_snapshot,))

    # --- PĘTLA GŁÓWNA: OPRÓŻNIANIE KOLEJEK MIĘDZYWĄTKOWYCH ---

    def _handle_gcode_payload(self, payload: object) -> None:
        if isinstance(payload, dict):
            gcode_text = payload["gcode"]
            stats = payload.get("stats")
            self.state.last_paths_px = payload.get("paths_px")
            self.state.last_image_shape = payload.get("image_shape")
            self.state.last_gcode_signature = payload.get("signature")
        elif isinstance(payload, tuple):
            gcode_text, stats = payload
        else:
            gcode_text, stats = str(payload), None

        if stats and dpg.does_item_exist("GCodeStatsText"):
            dpg.set_value(
                "GCodeStatsText",
                f"  |  Ścieżki: {stats['strokes']} | "
                f"G1: {stats['draw_distance_mm']:.1f} mm | "
                f"G0: {stats['travel_distance_mm']:.1f} mm | "
                f"Czas: ~{stats['estimated_time_sec']:.1f} s",
            )
        if dpg.does_item_exist("GCodeOutput"):
            dpg.set_value("GCodeOutput", gcode_text)

        if self._is_gcode_outdated():
            self._set_gcode_outdated_warning(
                "Uwaga: Zmieniono parametry w trakcie generowania. Wygeneruj G-code ponownie!"
            )
        elif self.state.status_is_gcode_notice and not self._is_hardware_busy():
            self._report_status(
                "Gotowy (wygenerowano aktualny G-code).",
                level=StatusLevel.INFO,
                is_gcode_notice=False,
            )
        else:
            self._strip_outdated_tag()

    def _handle_telemetry_event(self, progress: float, status_msg: str, is_running: bool) -> None:
        self.state.status_is_gcode_notice = False
        clamped = max(0.0, min(1.0, progress))
        if dpg.does_item_exist("HardwareProgressBar"):
            dpg.set_value("HardwareProgressBar", clamped)
            dpg.configure_item("HardwareProgressBar", overlay=f"{clamped * 100.0:.0f}%")
        if dpg.does_item_exist("HardwareStatusText"):
            dpg.set_value("HardwareStatusText", f"Status: {status_msg}")
            dpg.configure_item("HardwareStatusText", color=_STATUS_COLORS[StatusLevel.INFO])
        self._set_hardware_buttons_enabled(not is_running)

    def process_queues(self) -> None:
        """Odbiera klatki podglądu, wygenerowany G-code oraz telemetrię transmisji."""
        utility.drain_queue_to_texture(processing_worker.frame_queue, "Transformed_Image_Texture")
        utility.drain_queue_to_texture(drawing_simulator.simulation_queue, "Final_GCode_Texture")

        while True:
            try:
                payload = self.gcode_queue.get_nowait()
            except queue.Empty:
                break
            self._handle_gcode_payload(payload)

        while True:
            try:
                progress, status_msg, is_running = communication_worker.telemetry_queue.get_nowait()
            except queue.Empty:
                break
            self._handle_telemetry_event(progress, status_msg, is_running)