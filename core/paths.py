from __future__ import annotations

import ctypes
import re
import sys
import unicodedata
from ctypes import wintypes
from pathlib import Path

_POLISH_TRANSLATION = str.maketrans({"ł": "l", "Ł": "L"})


def get_resource_path(relative_path: str | Path) -> Path:
    """Zwraca ścieżkę do zasobu tylko do odczytu (źródła lub paczka PyInstaller)."""
    base_dir = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base_dir / relative_path


def get_user_data_dir(subdir: str) -> Path:
    """Zwraca zapisywalny katalog obok pliku .exe lub w katalogu głównym projektu."""
    base_dir = (
        Path(sys.executable).resolve().parent
        if getattr(sys, "frozen", False)
        else Path(__file__).resolve().parent.parent
    )
    target = base_dir / subdir
    target.mkdir(parents=True, exist_ok=True)
    return target


def to_ascii_safe_path(path: Path) -> str | None:
    """
    Zwraca ścieżkę złożoną wyłącznie ze znaków ASCII dla bibliotek C/C++.
    Na Windows próbuje krótkiej nazwy 8.3 (GetShortPathNameW).
    Zwraca None, jeśli wolumen nie generuje nazw 8.3 i ścieżka zawiera znaki spoza ASCII.
    """
    text = str(path)
    if text.isascii():
        return text

    if sys.platform != "win32" or not path.exists():
        return None

    get_short = ctypes.windll.kernel32.GetShortPathNameW
    get_short.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
    get_short.restype = wintypes.DWORD

    buf_size = 260
    for _ in range(3):
        buf = ctypes.create_unicode_buffer(buf_size)
        length = get_short(text, buf, buf_size)
        if length == 0:
            return None
        if length < buf_size:
            short = buf.value
            return short if short.isascii() else None
        buf_size = length + 1
    return None


def slugify_filename(name: str, fallback: str = "profile") -> str:
    """Tworzy bezpieczną nazwę pliku ASCII z dowolnego napisu Unicode (w tym 'ł'/'Ł')."""
    normalized = name.translate(_POLISH_TRANSLATION)
    normalized = unicodedata.normalize("NFKD", normalized)
    ascii_only = normalized.encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", ascii_only).strip("_").lower()
    return slug or fallback