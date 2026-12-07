from dataclasses import fields
import dearpygui.dearpygui as dpg

def sync_model_from_ui(model_obj, prefix: str) -> None:
    """Odczytuje wartości wszystkich widżetów `<prefix><pole>` do obiektu dataclass."""
    for f in fields(model_obj):
        tag = f"{prefix}{f.name}"
        if dpg.does_item_exist(tag):
            setattr(model_obj, f.name, dpg.get_value(tag))
    if hasattr(model_obj, "__post_init__"):
        model_obj.__post_init__()  # Wymusza walidację (np. nieparzyste jądra)

def apply_model_to_ui(model_obj, prefix: str) -> None:
    """Wpisuje wartości z obiektu dataclass do widżetów DPG (np. po zmianie profilu)."""
    for f in fields(model_obj):
        tag = f"{prefix}{f.name}"
        if dpg.does_item_exist(tag):
            dpg.set_value(tag, getattr(model_obj, f.name))