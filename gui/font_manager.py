from pathlib import Path
import dearpygui.dearpygui as dpg

FONT_CANDIDATES = [
    #lokalne
    Path("assets/fonts/Inter-Regular.ttf"),
    Path("assets/fonts/DejaVuSans.ttf"),
    #Windows
    Path("C:/Windows/Fonts/segoeui.ttf"),
    Path("C:/Windows/Fonts/arial.ttf"),
    Path("C:/Windows/Fonts/tahoma.ttf"),
    #Linux
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
    Path("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"),
    #macOS
    Path("/System/Library/Fonts/Supplemental/Arial.ttf"),
    Path("/System/Library/Fonts/Helvetica.ttc"),
]


def setup_fonts(font_size: int = 16) -> None:
    """Ładuje czcionkę TrueType (DPG 2.1+ automatycznie obsługuje polskie znaki Unicode)."""
    font_path = next((p for p in FONT_CANDIDATES if p.exists()), None)
    if font_path is None:
        print("[OSTRZEŻENIE] Nie znaleziono czcionki TTF.")
        return

    try:
        with dpg.font_registry():
            default_font = dpg.add_font(str(font_path), font_size)
        dpg.bind_font(default_font)
    except Exception as exc:
        print(f"[OSTRZEŻENIE] Błąd inicjalizacji czcionki {font_path}: {exc}")