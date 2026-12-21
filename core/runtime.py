from __future__ import annotations

import faulthandler
import sys
from pathlib import Path
from typing import TextIO

_crash_log_file: TextIO | None = None

def configure_runtime_streams() -> None:
    """Wymusza UTF-8 na konsoli lub przekierowuje logi do pliku w trybie --noconsole."""
    global _crash_log_file

    if sys.stderr is not None:
        for stream in (sys.stdout, sys.stderr):
            if stream is not None and hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8", errors="replace")
        faulthandler.enable()
        return

    base_dir = (
        Path(sys.executable).resolve().parent
        if getattr(sys, "frozen", False)
        else Path(__file__).resolve().parent.parent
    )
    log_path = base_dir / "crash.log"

    try:
        _crash_log_file = open(
            log_path,
            mode="w",
            encoding="utf-8",
            errors="replace",
            buffering=1,
        )
        sys.stdout = _crash_log_file
        sys.stderr = _crash_log_file
        faulthandler.enable(file=_crash_log_file)
    except OSError:
        _crash_log_file = None