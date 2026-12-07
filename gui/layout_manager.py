import dearpygui.dearpygui as dpg
from gui.state import AppState

DRAWER_WIDTH = 340
DRAWER_POS_X = 12
DRAWER_POS_Y = 74       # Pozycja tuż poniżej paska zakładek i nagłówka z ikoną ≡
TAB_BAR_HEIGHT = 38
PANEL_CHROME_HEIGHT = 52
PADDING_X = 24
PADDING_Y = 24

DRAWER_CONFIG = {
    "TabImage": ("ImageSidebarWindow", "image_sidebar_open"),
    "TabPlotter": ("PlotterSidebarWindow", "plotter_sidebar_open"),
}

_app_state: AppState | None = None


def set_app_state(state: AppState) -> None:
    global _app_state
    _app_state = state


def _get_active_tab_alias() -> str:
    if not dpg.does_item_exist("MainTabBar"):
        return "TabImage"
    active_id = dpg.get_value("MainTabBar")
    alias = dpg.get_item_alias(active_id) if active_id else None
    return alias or "TabImage"

def toggle_drawer(sender=None, app_data=None, user_data=None) -> None:
    """Otwiera lub zamyka pływającą nakładkę przypisaną do zakładki przekazanej w user_data."""
    tab_tag = user_data
    if _app_state is None or tab_tag not in DRAWER_CONFIG:
        return
    _, state_attr = DRAWER_CONFIG[tab_tag]
    setattr(_app_state, state_attr, not getattr(_app_state, state_attr))
    _sync_drawers_visibility()

def _sync_drawers_visibility() -> None:
    active_tab = _get_active_tab_alias()
    for tab_tag, (win_tag, state_attr) in DRAWER_CONFIG.items():
        if dpg.does_item_exist(win_tag):
            visible = bool(_app_state and getattr(_app_state, state_attr) and active_tab == tab_tag)
            dpg.configure_item(win_tag, show=visible)
            if visible:
                dpg.focus_item(win_tag)


def on_tab_changed(sender=None, app_data=None, user_data=None) -> None:
    """Reaguje na przełączenie zakładki: dopasowuje widoczność menu i skalę obrazów."""
    _sync_drawers_visibility()
    resize_handler(None, None, None)


def _scale_image_to_panel(img_tag: str, panel_width: int, panel_height: int) -> None:
    if not dpg.does_item_exist(img_tag):
        return

    orig_dims = dpg.get_item_user_data(img_tag)
    if not orig_dims:
        return

    orig_w, orig_h = orig_dims
    if orig_w <= 0 or orig_h <= 0:
        return

    max_img_w = max(50, panel_width - 20)
    max_img_h = max(50, panel_height - PANEL_CHROME_HEIGHT)
    scale = min(max_img_w / orig_w, max_img_h / orig_h)

    dpg.configure_item(
        img_tag,
        width=max(1, int(orig_w * scale)),
        height=max(1, int(orig_h * scale)),
    )


def resize_handler(sender, app_data, user_data) -> None:
    """Utrzymuje stały podział 50%/50% obu okien roboczych niezależnie od stanu menu."""
    if not dpg.does_item_exist("Main Window"):
        return

    vp_width = dpg.get_viewport_client_width()
    vp_height = dpg.get_viewport_client_height()
    if vp_width <= 100 or vp_height <= 100:
        return

    panel_height = max(150, vp_height - TAB_BAR_HEIGHT - PADDING_Y)
    half_width = max(200, (vp_width - PADDING_X) // 2)

    for panel_tag in ("OriginalImagePanel", "TransformedImagePanel", "GCodePanel", "SimulationPanel"):
        if dpg.does_item_exist(panel_tag):
            dpg.configure_item(panel_tag, width=half_width, height=panel_height)

    # Dopasowanie wysokości pływających nakładek menu do wysokości okna
    drawer_height = max(180, vp_height - DRAWER_POS_Y - 16)
    for drawer_tag in ("ImageSidebarWindow", "PlotterSidebarWindow"):
        if dpg.does_item_exist(drawer_tag):
            dpg.configure_item(
                drawer_tag,
                pos=(DRAWER_POS_X, DRAWER_POS_Y),
                width=DRAWER_WIDTH,
                height=drawer_height,
            )

    _scale_image_to_panel("OriginalImage", half_width, panel_height)
    _scale_image_to_panel("TransformedImage", half_width, panel_height)
    _scale_image_to_panel("FinalGCodeImage", half_width, panel_height)