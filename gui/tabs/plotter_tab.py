import dearpygui.dearpygui as dpg
from gui.state import AppState
from gui import layout_manager
from core.profile_manager import ProfileManager
from hardware.transports import list_available_serial_ports

OUTDATED_MODAL_SIZE: tuple[int, int] = (470, 225)

def build_plotter_tab(state: AppState) -> None:
    """Buduje Zakładkę 2: dwa pełnowymiarowe okna (G-code + symulacja) z ikoną menu w nagłówku."""
    with dpg.tab(label="2. Profile ploterów i symulacja G-code", tag="TabPlotter"):
        with dpg.group(horizontal=True):
            # --- OKNO LEWE: WYGENEROWANY G-CODE ---
            with dpg.child_window(tag="GCodePanel", border=True):
                with dpg.group(horizontal=True):
                    btn = dpg.add_button(
                        label="=",
                        width=30,
                        height=24,
                        callback=layout_manager.toggle_drawer,
                        user_data="TabPlotter",
                    )
                    with dpg.tooltip(btn):
                        dpg.add_text("Rozwiń / zwiń menu profili i parametrów plotera")
                    dpg.add_text("Wygenerowany G-code", color=(150, 255, 255))
                    dpg.add_text(
                        "  |  Statystyki: oczekuje...",
                        tag="GCodeStatsText",
                        color=(200, 220, 150),
                    )
                dpg.add_separator()
                dpg.add_input_text(
                    tag="GCodeOutput",
                    multiline=True,
                    readonly=True,
                    default_value="; Wczytaj obraz w Zakładce 1, a następnie kliknij 'Generuj G-code'.",
                    width=-1,
                    height=-1,
                )

            # --- OKNO PRAWE: SYMULACJA RUCHU PLOTERA ---
            with dpg.child_window(tag="SimulationPanel", border=True):
                dpg.add_text("Symulacja rzeczywistych ruchów plotera", color=(150, 255, 255))
                dpg.add_separator()


def build_plotter_drawer(
    state: AppState,
    profile_manager: ProfileManager,
    callbacks: dict,
) -> None:
    """Tworzy pływającą nakładkę menu profili i parametrów maszyny."""
    prof = state.active_profile
    available_profiles = profile_manager.list_profiles()

    with dpg.window(
        tag="PlotterSidebarWindow",
        pos=(layout_manager.DRAWER_POS_X, layout_manager.DRAWER_POS_Y),
        width=layout_manager.DRAWER_WIDTH,
        height=600,
        no_title_bar=True,
        no_move=True,
        no_resize=True,
        no_collapse=True,
        show=state.plotter_sidebar_open,
    ):
        with dpg.group(horizontal=True):
            dpg.add_text("KONFIGURACJA PLOTERA", color=(150, 255, 255))
            dpg.add_button(
                label="✕",
                width=26,
                height=22,
                pos=(layout_manager.DRAWER_WIDTH - 36, 8),
                callback=layout_manager.toggle_drawer,
                user_data="TabPlotter",
            )
        dpg.add_separator()

        with dpg.collapsing_header(label="1. Profile maszyn", default_open=True):
            dpg.add_combo(
                label="Profil",
                tag="prof_selector",
                items=available_profiles,
                default_value=prof.name if prof.name in available_profiles else (available_profiles[0] if available_profiles else ""),
                width=190,
                callback=callbacks["on_profile_selected"],
            )
            dpg.add_input_text(
                label="Nazwa",
                tag="prof_name",
                default_value=prof.name,
                width=190,
            )
            with dpg.group(horizontal=True):
                dpg.add_button(
                    label="Zapisz profil",
                    width=155,
                    callback=callbacks["on_profile_save"],
                )
                dpg.add_button(
                    label="Usuń",
                    width=155,
                    callback=callbacks["on_profile_delete"],
                )

        with dpg.collapsing_header(label="2. Obszar roboczy i prędkości", default_open=True):
            dpg.add_input_float(
                label="Szerokość X [mm]",
                tag="prof_workspace_width_mm",
                default_value=prof.workspace_width_mm,
                min_value=10.0,
                max_value=2000.0,
                step=5.0,
                width=130,
            )
            dpg.add_input_float(
                label="Wysokość Y [mm]",
                tag="prof_workspace_height_mm",
                default_value=prof.workspace_height_mm,
                min_value=10.0,
                max_value=2000.0,
                step=5.0,
                width=130,
            )
            dpg.add_combo(
                label="Punkt bazowy (0,0)",
                tag="prof_origin_mode",
                items=["center", "bottom_left", "bottom_right", "top_left", "top_right"],
                default_value=prof.origin_mode,
                width=130,
            )
            dpg.add_input_float(
                label="Margines [mm]",
                tag="prof_margin_mm",
                default_value=prof.margin_mm,
                min_value=0.0,
                max_value=100.0,
                step=1.0,
                width=130,
            )
            dpg.add_input_float(
                label="Grubość pisaka [mm]",
                tag="prof_nib_width_mm",
                default_value=prof.nib_width_mm,
                min_value=0.05,
                max_value=5.0,
                step=0.05,
                format="%.2f",
                width=130,
            )
            dpg.add_input_int(
                label="Posuw G0 [mm/min]",
                tag="prof_travel_feed_rate",
                default_value=prof.travel_feed_rate,
                min_value=100,
                max_value=20000,
                step=100,
                width=130,
            )
            dpg.add_input_int(
                label="Posuw G1 [mm/min]",
                tag="prof_draw_feed_rate",
                default_value=prof.draw_feed_rate,
                min_value=60,
                max_value=10000,
                step=100,
                width=130,
            )

        with dpg.collapsing_header(label="3. Sterowanie pisakiem", default_open=True):
            dpg.add_combo(
                label="Typ głowicy",
                tag="prof_pen_mode",
                items=["servo", "z_axis"],
                default_value=prof.pen_mode,
                width=130,
            )
            dpg.add_input_text(
                label="Serwo GÓRA",
                tag="prof_servo_up_cmd",
                default_value=prof.servo_up_cmd,
                width=130,
            )
            dpg.add_input_text(
                label="Serwo DÓŁ",
                tag="prof_servo_down_cmd",
                default_value=prof.servo_down_cmd,
                width=130,
            )
            dpg.add_input_float(
                label="Zwłoka G4 [s]",
                tag="prof_pen_dwell_s",
                default_value=prof.pen_dwell_s,
                min_value=0.0,
                max_value=2.0,
                step=0.05,
                format="%.2f",
                width=130,
            )
            dpg.add_input_float(
                label="Oś Z GÓRA [mm]",
                tag="prof_z_up_mm",
                default_value=prof.z_up_mm,
                step=0.5,
                width=130,
            )
            dpg.add_input_float(
                label="Oś Z DÓŁ [mm]",
                tag="prof_z_down_mm",
                default_value=prof.z_down_mm,
                step=0.5,
                width=130,
            )

        with dpg.collapsing_header(label="4. Trajektoria i eksport", default_open=True):
            dpg.add_checkbox(
                label="Optymalizacja ATSP (2-Opt)",
                tag="prof_use_two_opt",
                default_value=prof.use_two_opt,
            )
            dpg.add_checkbox(
                label="Scalaj mikroszczeliny",
                tag="prof_merge_micro_gaps",
                default_value=prof.merge_micro_gaps,
            )
            dpg.add_spacer(height=5)
            with dpg.group(horizontal=True):
                dpg.add_button(
                    label="Generuj G-code",
                    tag="BtnGenerateGCode",
                    width=150,
                    callback=callbacks.get("on_generate_gcode"),
                )
                dpg.add_button(
                    label="Symuluj",
                    tag="BtnSimulateGCode",
                    width=150,
                    callback=callbacks.get("on_simulate_gcode"),
                )
            dpg.add_button(
                label="Zapisz plik .gcode",
                width=-1,
                callback=callbacks["on_export_gcode"],
            )
            dpg.add_spacer(height=5)
            dpg.add_button(
                label="Przywróć domyślne",
                width=-1,
                callback=callbacks.get("on_reset_defaults"),
            )
        with dpg.collapsing_header(label="5. Komunikacja sprzętowa", default_open=True):
            is_wifi = prof.comm_interface == "wifi"
            detected_ports = list_available_serial_ports()
            default_port = prof.serial_port if prof.serial_port in detected_ports else (detected_ports[0] if detected_ports else "")
            is_buffer = prof.tx_mode == "buffer"

            dpg.add_combo(
                label="Tryb transmisji",
                tag="prof_tx_mode",
                items=["buffer", "stream"],
                default_value=prof.tx_mode,
                width=130,
                callback=callbacks.get("on_tx_mode_changed"),
            )

            dpg.add_combo(
                label="Medium",
                tag="prof_comm_interface",
                items=["usb", "bluetooth", "wifi"],
                default_value=prof.comm_interface,
                width=130,
                callback=callbacks.get("on_comm_interface_changed"),
            )

            with dpg.group(tag="PlotterSerialGroup", show=not is_wifi):
                with dpg.group(horizontal=True):
                    dpg.add_combo(
                        label="Port",
                        tag="prof_serial_port",
                        items=detected_ports,
                        default_value=default_port,
                        width=95,
                    )
                    dpg.add_button(
                        label="Odśwież",
                        width=65,
                        callback=callbacks.get("on_refresh_ports"),
                    )
                dpg.add_combo(
                    label="Baud rate",
                    tag="prof_baud_rate",
                    items=["9600", "19200", "38400", "57600", "115200", "250000"],
                    default_value=str(prof.baud_rate),
                    width=130,
                )

            with dpg.group(tag="PlotterWifiGroup", show=is_wifi):
                dpg.add_input_text(
                    label="Adres IP",
                    tag="prof_wifi_host",
                    default_value=prof.wifi_host,
                    width=130,
                )
                dpg.add_input_int(
                    label="Port TCP",
                    tag="prof_wifi_port",
                    default_value=prof.wifi_port,
                    min_value=1,
                    max_value=65535,
                    step=0,
                    width=130,
                )

            with dpg.group(tag="PlotterBufferGroup", show=is_buffer):
                    dpg.add_input_text(
                        label="Komenda startu",
                        tag="prof_start_command",
                        default_value=prof.start_command,
                        width=130,
                    )
            build_outdated_gcode_modal(callbacks)

            dpg.add_spacer(height=5)
            dpg.add_progress_bar(
                tag="HardwareProgressBar",
                default_value=0.0,
                width=-1,
                overlay="0%",
            )
            dpg.add_text(
                "Status: Gotowy",
                tag="HardwareStatusText",
                wrap=290,
                color=(180, 200, 220),
            )
            dpg.add_spacer(height=4)
            with dpg.group(horizontal=True):
                dpg.add_button(
                    label="Wyślij",
                    tag="BtnSendGCode",
                    width=98,
                    callback=callbacks.get("on_send_gcode"),
                )
                dpg.add_button(
                    label="Uruchom",
                    tag="BtnRunGCode",
                    width=98,
                    callback=callbacks.get("on_run_gcode"),
                )
                dpg.add_button(
                    label="STOP",
                    tag="BtnStopGCode",
                    width=98,
                    callback=callbacks.get("on_stop_gcode"),
                )
            dpg.add_button(
                label="Home (Bazowanie)",
                tag="BtnHomePlotter",
                width=-1,
                callback=callbacks.get("on_home_plotter"),
            )

def build_outdated_gcode_modal(callbacks: dict) -> None:
    """Buduje okno modalne wymagające potwierdzenia przed zapisem/wysłaniem nieaktualnego G-code."""
    with dpg.window(
        label="Uwaga: nieaktualny G-code",
        tag="OutdatedGCodeModal",
        modal=True,
        show=False,
        no_resize=True,
        no_collapse=True,
        width=OUTDATED_MODAL_SIZE[0],
        height=OUTDATED_MODAL_SIZE[1],
        on_close=callbacks.get("on_outdated_cancel"),
    ):
        dpg.add_text(
            "",
            tag="OutdatedGCodeModalText",
            wrap=440,
            color=(255, 205, 95),
        )
        dpg.add_spacer(height=14)
        dpg.add_separator()
        dpg.add_spacer(height=8)
        with dpg.group(horizontal=True):
            dpg.add_button(
                label="Generuj ponownie",
                tag="BtnOutdatedRegenerate",
                width=165,
                callback=callbacks.get("on_outdated_regenerate"),
            )
            dpg.add_button(
                label="Zapisz mimo to",
                tag="BtnOutdatedConfirm",
                width=145,
                callback=callbacks.get("on_outdated_confirm"),
            )
            dpg.add_button(
                label="Anuluj",
                tag="BtnOutdatedCancel",
                width=105,
                callback=callbacks.get("on_outdated_cancel"),
            )