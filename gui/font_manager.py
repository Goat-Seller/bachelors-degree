import sys
from pathlib import Path
import dearpygui.dearpygui as dpg
from core.paths import get_resource_path, to_ascii_safe_path

RELATIVE_FONTS = (
    "assets/fonts/Oswald-VariableFont_wght.ttf",
    "assets/fonts/NotoSansSymbols2-Regular.ttf",
    "assets/fonts/DejaVuSans.ttf",
)
SYSTEM_FONTS = (
    "C:/Windows/Fonts/segoeui.ttf",
    "C:/Windows/Fonts/arial.ttf",
    "C:/Windows/Fonts/tahoma.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
)

def _resolve_safe_font_path() -> str | None:
    is_frozen = getattr(sys, "frozen", False)
    for rel in RELATIVE_FONTS:
        if not is_frozen and rel.isascii() and Path(rel).is_file():
            return rel
        safe = to_ascii_safe_path(get_resource_path(rel))
        if safe is not None:
            return safe

    for candidate in SYSTEM_FONTS:
        path = Path(candidate)
        if path.is_file():
            safe = to_ascii_safe_path(path)
            if safe is not None:
                return safe
    return None


def setup_fonts(font_size: int = 16) -> None:
    """Ładuje czcionkę TrueType (DPG 2.1+ automatycznie obsługuje polskie znaki Unicode)."""
    font_path = _resolve_safe_font_path()
    if font_path is None:
        print("[OSTRZEŻENIE] Nie znaleziono czcionki TTF.")
        return

    try:
        with dpg.font_registry():
            default_font = dpg.add_font(str(font_path), font_size)
        dpg.bind_font(default_font)
    except Exception as exc:
        print(f"[OSTRZEŻENIE] Błąd inicjalizacji czcionki {font_path}: {exc}")