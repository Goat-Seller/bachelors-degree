import queue
import threading
from typing import List

from core.models import PlotterProfile
from hardware.transports import BaseTransport, create_transport_from_profile

# Bezpieczna kolejka telemetrii przekazywana do pętli renderującej DearPyGui:
# krotka: (wysłane_linie: int, wszystkie_linie: int, komunikat_statusu: str, czy_aktywne: bool)
telemetry_queue: queue.Queue[tuple[int, int, str, bool]] = queue.Queue()


def _sanitize_gcode_lines(raw_gcode: str) -> List[str]:
    """Usuwa komentarze ('; ...') oraz puste wiersze przed wysłaniem do sterownika."""
    cleaned: List[str] = []
    for raw_line in raw_gcode.splitlines():
        code_part = raw_line.split(";", 1)[0].strip()
        if code_part:
            cleaned.append(code_part)
    return cleaned


def _wake_up_controller(transport: BaseTransport) -> None:
    """Budzi interpreter GRBL i czyści powitalny baner ze strumienia wejściowego."""
    transport.write_realtime(b"\r\n\r\n")
    for _ in range(5):
        banner = transport.read_line(timeout_s=0.35)
        if not banner:
            break


def stream_gcode_worker(
    raw_gcode: str,
    profile: PlotterProfile,
    stop_event: threading.Event,
) -> None:
    """
    Wątek roboczy realizujący transmisję G-code z potwierdzaniem wykonania każdej linii ('ok').
    """
    commands = _sanitize_gcode_lines(raw_gcode)
    total = len(commands)
    if total == 0:
        telemetry_queue.put((0, 0, "Błąd: Brak poprawnych instrukcji G-code do wysłania.", False))
        return

    transport: BaseTransport | None = None
    try:
        telemetry_queue.put((0, total, f"Łączenie ({profile.comm_interface.upper()})...", True))
        transport = create_transport_from_profile(profile)
        transport.connect()
        _wake_up_controller(transport)

        for idx, cmd in enumerate(commands, start=1):
            if stop_event.is_set():
                # Natychmiastowe zatrzymanie posuwu (!) oraz miękki reset GRBL (0x18)
                transport.write_realtime(b"!")
                transport.write_realtime(b"\x18")
                telemetry_queue.put((idx - 1, total, "ZATRZYMANO AWARYJNIE przez użytkownika.", False))
                return

            transport.write_line(cmd)

            # Oczekiwanie na potwierdzenie 'ok' (dłuższy timeout dla długich ruchów G1 / G4)
            ack_received = False
            while not ack_received:
                if stop_event.is_set():
                    transport.write_realtime(b"!")
                    transport.write_realtime(b"\x18")
                    telemetry_queue.put((idx - 1, total, "ZATRZYMANO AWARYJNIE przez użytkownika.", False))
                    return

                reply = transport.read_line(timeout_s=15.0)
                if not reply:
                    raise TimeoutError(f"Brak odpowiedzi ze sterownika dla linii {idx}: '{cmd}'")

                lower_reply = reply.lower()
                if lower_reply == "ok":
                    ack_received = True
                elif lower_reply.startswith("error:") or lower_reply.startswith("alarm:"):
                    raise RuntimeError(f"Błąd sterownika CNC ({reply}) przy instrukcji: '{cmd}'")
                # Komunikaty statusu '<Idle|...>' lub banery są ignorowane do czasu otrzymania 'ok'

            if idx == 1 or idx % 5 == 0 or idx == total:
                telemetry_queue.put((idx, total, f"Wysyłanie: {idx}/{total} ({cmd})", True))

        telemetry_queue.put((total, total, f"Zakończono kreślenie ({total} instrukcji).", False))

    except Exception as exc:
        telemetry_queue.put((0, total, f"Błąd transmisji: {exc}", False))
    finally:
        if transport is not None:
            transport.disconnect()