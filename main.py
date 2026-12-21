from core.runtime import configure_runtime_streams

configure_runtime_streams()


import dearpygui.dearpygui as dpg
from core.profile_manager import ProfileManager
from core.paths import get_user_data_dir
from gui.state import AppState
from gui import font_manager, image_manager, layout_manager, app_controller
from gui.tabs.image_tab import build_image_tab, build_image_drawer
from gui.tabs.plotter_tab import build_plotter_tab, build_plotter_drawer

VIEWPORT_WIDTH = 1440
VIEWPORT_HEIGHT = 860

profiles_dir = get_user_data_dir("profiles")
profile_manager = ProfileManager(profiles_dir=profiles_dir)


def _placeholder_cb(sender=None, app_data=None, user_data=None) -> None:
    pass


def main() -> None:
    dpg.create_context()
    font_manager.setup_fonts(font_size=20)

    app_state = AppState()
    layout_manager.set_app_state(app_state)
    app_controller.set_app_state(app_state)

    profile_manager = ProfileManager(profiles_dir=get_user_data_dir("profiles"))
    app_controller.set_profile_manager(profile_manager)
    loaded_profiles = profile_manager.load_all()
    if loaded_profiles:
        app_state.active_profile = next(iter(loaded_profiles.values()))

    plotter_callbacks = {
        "on_profile_selected": app_controller.on_profile_selected_callback,
        "on_profile_save": app_controller.on_profile_save_callback,
        "on_profile_delete": app_controller.on_profile_delete_callback,
        "on_generate_gcode": app_controller.start_processing_callback,
        "on_export_gcode": app_controller.open_export_gcode_dialog_callback,
        "on_reset_defaults": app_controller.reset_plotter_profile_callback,
        "on_comm_interface_changed": app_controller.on_comm_interface_changed_callback,
        "on_refresh_ports": app_controller.on_refresh_ports_callback,
        "on_send_gcode": app_controller.send_gcode_to_plotter_callback,
        "on_stop_gcode": app_controller.stop_plotter_transmission_callback,
        "on_tx_mode_changed": app_controller.on_tx_mode_changed_callback,
    }

    image_manager.setup_image_system(resize_callback=layout_manager.resize_handler)
    app_controller.setup_export_dialog()

    # --- GŁÓWNE OKNO TŁA (50% / 50%) ---
    with dpg.window(tag="Main Window", no_title_bar=True, no_resize=True, no_move=True):
        with dpg.tab_bar(tag="MainTabBar", callback=layout_manager.on_tab_changed):
            build_image_tab(state=app_state)
            build_plotter_tab(state=app_state)

    # --- MENU BOCZNE ---
    build_image_drawer(
        state=app_state,
        on_load_image_cb=app_controller.open_file_dialog_callback,
        on_param_change_cb=app_controller.on_image_param_changed,
        on_run_preview_cb=app_controller.trigger_image_preview_callback,
        on_reset_defaults_cb=app_controller.reset_image_config_callback,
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
        app_controller.process_debounced_image_update()
        app_controller.process_queues()
        dpg.render_dearpygui_frame()

    dpg.destroy_context


if __name__ == "__main__":
    main()