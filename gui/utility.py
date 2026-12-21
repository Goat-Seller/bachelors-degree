from dataclasses import fields
import queue
import dearpygui.dearpygui as dpg
from gui import image_manager

def sync_model_from_ui(model_obj, prefix: str) -> None:
    """Odczytuje wartości wszystkich widżetów `<prefix><pole>` do obiektu dataclass."""
    for f in fields(model_obj):
        tag = f"{prefix}{f.name}"
        if dpg.does_item_exist(tag):
            setattr(model_obj, f.name, dpg.get_value(tag))
    if hasattr(model_obj, "__post_init__"):
        model_obj.__post_init__()


def apply_model_to_ui(model_obj, prefix: str) -> None:
    """Wpisuje wartości z obiektu dataclass do widżetów DPG (np. po zmianie profilu)."""
    for f in fields(model_obj):
        tag = f"{prefix}{f.name}"
        if dpg.does_item_exist(tag):
            value = getattr(model_obj, f.name)
            if isinstance(dpg.get_value(tag), str) and not isinstance(value, str):
                value = str(value)
            dpg.set_value(tag, value)


def reset_model_in_ui(state_obj, attr_name: str, default_instance, prefix: str) -> None:
    """Podmienia obiekt konfiguracji w stanie i aktualizuje wszystkie widżety `<prefix>*`."""
    setattr(state_obj, attr_name, default_instance)
    apply_model_to_ui(default_instance, prefix)


def update_combo_items(combo_tag: str, items: list[str], selected_value: str | None = None) -> None:
    """Aktualizuje listę opcji widżetu `dpg.add_combo` oraz opcjonalnie ustawia aktywną pozycję."""
    if not dpg.does_item_exist(combo_tag):
        return
    dpg.configure_item(combo_tag, items=items)
    if selected_value is not None and selected_value in items:
        dpg.set_value(combo_tag, selected_value)


def clear_queue(target_queue: queue.Queue) -> None:
    """Nieblokująco usuwa wszystkie zaległe elementy z kolejki międzywątkowej."""
    while not target_queue.empty():
        try:
            target_queue.get_nowait()
        except queue.Empty:
            break


def drain_queue_to_texture(target_queue: queue.Queue, texture_tag: str) -> None:
    """Opróżnia kolejkę i przesyła wyłącznie najnowszą klatkę do tekstury DPG."""
    latest_data = None
    while not target_queue.empty():
        try:
            _, _, latest_data = target_queue.get_nowait()
        except queue.Empty:
            break

    if latest_data is not None:
        image_manager.update_texture(texture_tag, latest_data)