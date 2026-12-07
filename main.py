import faulthandler
faulthandler.enable()

import dearpygui.dearpygui as dpg
from core.profile_manager import ProfileManager
from gui.state import AppState
from gui import font_manager, image_manager, layout_manager, app_controller
from gui.tabs.image_tab import build_image_tab, build_image_drawer
from gui.tabs.plotter_tab import build_plotter_tab, build_plotter_drawer

VIEWPORT_WIDTH = 1440
VIEWPORT_HEIGHT = 860


def _placeholder_cb(sender=None, app_data=None, user_data=None) -> None:
    pass


def main() -> None:
    dpg.create_context()
    font_manager.setup_fonts(font_size=16)

    app_state = AppState()
    layout_manager.set_app_state(app_state)

    profile_manager = ProfileManager(profiles_dir="profiles")
    loaded_profiles = profile_manager.load_all()
    if loaded_profiles:
        app_state.active_profile = next(iter(loaded_profiles.values()))

    plotter_callbacks = {
        "on_profile_selected": _placeholder_cb,
        "on_profile_save": _placeholder_cb,
        "on_profile_delete": _placeholder_cb,
        "on_generate_gcode": app_controller.start_processing_callback,
        "on_export_gcode": _placeholder_cb,
    }

    image_manager.setup_image_system(resize_callback=layout_manager.resize_handler)

    # --- GŁÓWNE OKNO TŁA (50% / 50%) ---
    with dpg.window(tag="Main Window", no_title_bar=True, no_resize=True, no_move=True):
        with dpg.tab_bar(tag="MainTabBar", callback=layout_manager.on_tab_changed):
            build_image_tab(state=app_state)
            build_plotter_tab(state=app_state)

    # --- MENU BOCZNE ---
    build_image_drawer(
        state=app_state,
        on_load_image_cb=app_controller.open_file_dialog_callback,
        on_param_change_cb=_placeholder_cb,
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
        app_controller.process_queues()
        dpg.render_dearpygui_frame()

    dpg.destroy_context()


if __name__ == "__main__":
    main()