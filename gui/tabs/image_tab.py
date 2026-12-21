import dearpygui.dearpygui as dpg
from gui.state import AppState
from gui import layout_manager


def build_image_tab(state: AppState) -> None:
    """Buduje Zakładkę 1: dwa pełnowymiarowe okna podglądu z przyciskiem menu w nagłówku."""
    with dpg.tab(label="1. Obróbka obrazu i wektoryzacja", tag="TabImage"):
        with dpg.group(horizontal=True):
            # --- OKNO LEWE: OBRAZ ORYGINALNY ---
            with dpg.child_window(tag="OriginalImagePanel", border=True):
                with dpg.group(horizontal=True):
                    btn = dpg.add_button(
                        label="=",
                        width=30,
                        height=24,
                        callback=layout_manager.toggle_drawer,
                        user_data="TabImage",
                    )
                    with dpg.tooltip(btn):
                        dpg.add_text("Rozwiń / zwiń menu obróbki obrazu")
                    dpg.add_text("Obraz oryginalny", color=(150, 255, 255))
                dpg.add_separator()

            # --- OKNO PRAWE: PRZETWARZANIE OBRAZU ---
            with dpg.child_window(tag="TransformedImagePanel", border=True):
                dpg.add_text("Przetwarzanie i wektoryzacja (RDP)", color=(150, 255, 255))
                dpg.add_separator()


def build_image_drawer(state: AppState, on_load_image_cb, on_param_change_cb, on_run_preview_cb=None, on_reset_defaults_cb=None) -> None:
    """Tworzy pływającą nakładkę menu parametrów obrazu (nie ściska okien pod spodem)."""
    cfg = state.image_config

    with dpg.window(
        tag="ImageSidebarWindow",
        pos=(layout_manager.DRAWER_POS_X, layout_manager.DRAWER_POS_Y),
        width=layout_manager.DRAWER_WIDTH,
        height=600,
        no_title_bar=True,
        no_move=True,
        no_resize=True,
        no_collapse=True,
        show=state.image_sidebar_open,
    ):
        with dpg.group(horizontal=True):
            dpg.add_text("POTOK WIZYJNY", color=(150, 255, 255))
            dpg.add_button(
                label="X",
                width=26,
                height=22,
                pos=(layout_manager.DRAWER_WIDTH - 36, 8),
                callback=layout_manager.toggle_drawer,
                user_data="TabImage",
            )
        dpg.add_separator()

        dpg.add_button(
            label="Wczytaj obraz...",
            width=-1,
            callback=on_load_image_cb,
        )
        if on_run_preview_cb is not None:
            dpg.add_button(
                label="Przetwórz obraz",
                width=-1,
                callback=on_run_preview_cb,
            )
        dpg.add_text("Rozdzielczość: brak pliku", tag="ImageResolutionText", color=(180, 180, 180))
        dpg.add_spacer(height=5)

        with dpg.collapsing_header(label="1. Filtracja wstępna", default_open=True):
            dpg.add_combo(
                label="Metoda",
                tag="cfg_blur_method",
                items=["gaussian", "bilateral", "none"],
                default_value=cfg.blur_method,
                width=155,
                callback=on_param_change_cb,
            )
            dpg.add_slider_int(
                label="Jądro Gaussa",
                tag="cfg_gaussian_kernel",
                default_value=cfg.gaussian_kernel,
                min_value=3,
                max_value=15,
                width=155,
                callback=on_param_change_cb,
            )
            dpg.add_slider_int(
                label="Bilateral d",
                tag="cfg_bilateral_d",
                default_value=cfg.bilateral_d,
                min_value=3,
                max_value=15,
                width=155,
                callback=on_param_change_cb,
            )
            dpg.add_slider_float(
                label="Sigma Color",
                tag="cfg_bilateral_sigma_color",
                default_value=cfg.bilateral_sigma_color,
                min_value=10.0,
                max_value=150.0,
                format="%.1f",
                width=155,
                callback=on_param_change_cb,
            )

        with dpg.collapsing_header(label="2. Detekcja krawędzi", default_open=True):
            dpg.add_combo(
                label="Algorytm",
                tag="cfg_edge_method",
                items=["auto_canny", "canny", "adaptive_thresh", "otsu"],
                default_value=cfg.edge_method,
                width=155,
                callback=on_param_change_cb,
            )
            dpg.add_slider_float(
                label="Auto-Canny sigma",
                tag="cfg_auto_canny_sigma",
                default_value=cfg.auto_canny_sigma,
                min_value=0.05,
                max_value=0.95,
                format="%.2f",
                width=155,
                callback=on_param_change_cb,
            )
            dpg.add_slider_int(
                label="Canny Low",
                tag="cfg_canny_low",
                default_value=cfg.canny_low,
                min_value=0,
                max_value=255,
                width=155,
                callback=on_param_change_cb,
            )
            dpg.add_slider_int(
                label="Canny High",
                tag="cfg_canny_high",
                default_value=cfg.canny_high,
                min_value=0,
                max_value=255,
                width=155,
                callback=on_param_change_cb,
            )
            dpg.add_checkbox(
                label="Zamykanie morfologiczne",
                tag="cfg_use_morph_close",
                default_value=cfg.use_morph_close,
                callback=on_param_change_cb,
            )
            dpg.add_slider_int(
                label="Jądro morfologii",
                tag="cfg_morph_kernel_size",
                default_value=cfg.morph_kernel_size,
                min_value=3,
                max_value=9,
                width=155,
                callback=on_param_change_cb,
            )

        with dpg.collapsing_header(label="3. Wektoryzacja (RDP)", default_open=True):
            dpg.add_slider_float(
                label="Tolerancja eps [px]",
                tag="cfg_rdp_epsilon",
                default_value=cfg.rdp_epsilon,
                min_value=0.2,
                max_value=6.0,
                format="%.2f",
                width=155,
                callback=on_param_change_cb,
            )
            dpg.add_slider_int(
                label="Min. punktów",
                tag="cfg_min_contour_points",
                default_value=cfg.min_contour_points,
                min_value=2,
                max_value=30,
                width=155,
                callback=on_param_change_cb,
            )

        with dpg.collapsing_header(label="4. Tryb podglądu", default_open=True):
            dpg.add_radio_button(
                tag="cfg_preview_mode",
                items=["final_vectors", "binary_mask", "step_animation"],
                default_value=cfg.preview_mode,
                callback=on_param_change_cb,
            )
        if on_reset_defaults_cb is not None:
            dpg.add_spacer(height=8)
            dpg.add_separator()
            dpg.add_button(
                label="Przywróć domyślne",
                width=-1,
                callback=on_reset_defaults_cb,
            )