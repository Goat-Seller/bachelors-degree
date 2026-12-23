from core.runtime import configure_runtime_streams

configure_runtime_streams()

import dearpygui.dearpygui as dpg

from core.paths import get_user_data_dir
from core.profile_manager import ProfileManager
from gui import font_manager, image_manager, layout_manager
from gui.app_controller import AppController
from gui.state import AppState
from gui.tabs.image_tab import build_image_drawer, build_image_tab
from gui.tabs.plotter_tab import build_plotter_drawer, build_plotter_tab

VIEWPORT_WIDTH = 1440
VIEWPORT_HEIGHT = 860


def main() -> None:
    """Punkt wejścia aplikacji: inicjalizacja DPG, modelu stanu, kontrolera i pętli renderowania."""
    dpg.create_context()
    font_manager.setup_fonts(font_size=20)

    app_state = AppState()
    layout_manager.set_app_state(app_state)

    profile_manager = ProfileManager(profiles_dir=get_user_data_dir("profiles"))
    loaded_profiles = profile_manager.load_all()
    if loaded_profiles:
        app_state.active_profile = next(iter(loaded_profiles.values()))

    controller = AppController(state=app_state, profile_manager=profile_manager)

    plotter_callbacks = {
        "on_profile_selected": controller.on_profile_selected_callback,
        "on_profile_save": controller.on_profile_save_callback,
        "on_profile_delete": controller.on_profile_delete_callback,
        "on_generate_gcode": controller.start_processing_callback,
        "on_export_gcode": controller.open_export_gcode_dialog_callback,
        "on_reset_defaults": controller.reset_plotter_profile_callback,
        "on_comm_interface_changed": controller.on_comm_interface_changed_callback,
        "on_refresh_ports": controller.on_refresh_ports_callback,
        "on_send_gcode": controller.send_gcode_to_plotter_callback,
        "on_stop_gcode": controller.stop_plotter_transmission_callback,
        "on_tx_mode_changed": controller.on_tx_mode_changed_callback,
        "on_simulate_gcode": controller.simulate_gcode_callback,
        "on_run_gcode": controller.run_plotter_gcode_callback,
        "on_home_plotter": controller.home_plotter_callback,
        "on_outdated_confirm": controller.on_outdated_modal_confirm_callback,
        "on_outdated_regenerate": controller.on_outdated_modal_regenerate_callback,
        "on_outdated_cancel": controller.on_outdated_modal_cancel_callback,
    }

    image_manager.setup_image_system(resize_callback=layout_manager.resize_handler)
    controller.setup_export_dialog()

    # --- GŁÓWNE OKNO TŁA (50% / 50%) ---
    with dpg.window(tag="Main Window", no_title_bar=True, no_resize=True, no_move=True):
        with dpg.tab_bar(tag="MainTabBar", callback=layout_manager.on_tab_changed):
            build_image_tab(state=app_state)
            build_plotter_tab(state=app_state)

    # --- MENU BOCZNE ---
    build_image_drawer(
        state=app_state,
        on_load_image_cb=controller.open_file_dialog_callback,
        on_param_change_cb=controller.on_image_param_changed,
        on_run_preview_cb=controller.trigger_image_preview_callback,
        on_reset_defaults_cb=controller.reset_image_config_callback,
    )
    build_plotter_drawer(
        state=app_state,
        profile_manager=profile_manager,
        callbacks=plotter_callbacks,
    )

    dpg.create_viewport(
        title="CNC Plotter Trajectory Generator",
        width=VIEWPORT_WIDTH,
        height=VIEWPORT_HEIGHT,
    )
    dpg.set_viewport_resize_callback(layout_manager.resize_handler)

    dpg.setup_dearpygui()
    dpg.show_viewport()
    dpg.set_primary_window("Main Window", True)
    layout_manager.resize_handler(None, None, None)

    while dpg.is_dearpygui_running():
        controller.process_debounced_image_update()
        controller.process_queues()
        dpg.render_dearpygui_frame()

    dpg.destroy_context()


if __name__ == "__main__":
    main()