import queue
import threading
import time

from core.models import PlotterProfile
from hardware.transports import BaseTransport, create_transport_from_profile

# Kolejka statusów dla GUI: (postęp_0_1: float, komunikat: str, czy_aktywne: bool)
telemetry_queue: queue.Queue[tuple[float, str, bool]] = queue.Queue()


def _wait_for_protocol_line(
    transport: BaseTransport,
    expected_prefixes: tuple[str, ...],
    timeout_s: float = 5.0,
    ignore_unmatched: bool = False,
) -> str:
    """
    Odczytuje kolejne linie ze sterownika, automatycznie pomijając ramki pozycji
    'POS X Y' (wysyłane co 20 ms przez main.cpp) oraz komunikaty powitalne.
    """
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        remaining = max(0.1, deadline - time.monotonic())
        line = transport.read_line(timeout_s=remaining)
        if not line:
            continue

        # Ignorujemy asynchroniczną telemetrię pozycji oraz baner startowy TCP
        if line.startswith("POS ") or line == "TCP CONNECTED":
            continue

        if line.startswith("ERR "):
            raise RuntimeError(f"Błąd sterownika plotera: {line}")

        if any(line.startswith(prefix) for prefix in expected_prefixes):
            return line

        if not ignore_unmatched:
            raise RuntimeError(f"Nieoczekiwana odpowiedź sterownika: '{line}'")

    raise TimeoutError(f"Przekroczono czas oczekiwania na odpowiedź: {expected_prefixes}")


def upload_gcode_worker(
    raw_gcode: str,
    profile: PlotterProfile,
    stop_event: threading.Event,
) -> None:
    """
    Wątek roboczy realizujący protokół komunikacji z ESP32:
    1. Handshake: PING -> PONG
    2. Żądanie zapisu: GCODE_UPLOAD <size> -> GCODE READY <size>
    3. Transfer surowych bajtów -> GCODE STORED
    4. Opcjonalne uruchomienie wykonania programu
    """
    # Normalizacja końców linii do LF (\n) i obliczenie dokładnego rozmiaru w bajtach
    normalized_gcode = "\n".join(line.strip() for line in raw_gcode.splitlines() if line.strip()) + "\n"
    payload = normalized_gcode.encode("utf-8")
    payload_size = len(payload)

    if payload_size <= 1:
        telemetry_queue.put((0.0, "Błąd: Wygenerowany G-code jest pusty.", False))
        return

    transport: BaseTransport | None = None
    try:
        telemetry_queue.put((0.05, f"Łączenie przez {profile.comm_interface.upper()}...", True))
        transport = create_transport_from_profile(profile)
        transport.connect()

        # 1. Handshake PING -> PONG (z odrzuceniem ewentualnych logów startowych UART)
        telemetry_queue.put((0.15, "Handshake ze sterownikiem (PING)...", True))
        transport.write_line("PING")
        _wait_for_protocol_line(
            transport,
            expected_prefixes=("PONG",),
            timeout_s=4.0,
            ignore_unmatched=(profile.comm_interface != "wifi"),
        )

        if stop_event.is_set():
            transport.write_line("stop")
            telemetry_queue.put((0.0, "Przerwano przed wysłaniem pliku.", False))
            return

        # 2. Inicjacja transferu pliku GCODE_UPLOAD <size>
        telemetry_queue.put((0.25, f"Inicjacja transferu ({payload_size} B)...", True))
        transport.write_line(f"GCODE_UPLOAD {payload_size}")
        ready_reply = _wait_for_protocol_line(
            transport,
            expected_prefixes=(f"GCODE READY {payload_size}", "GCODE READY"),
            timeout_s=5.0,
        )
        if not ready_reply.startswith("GCODE READY"):
            raise RuntimeError(f"Sterownik odrzucił żądanie uploadu: {ready_reply}")

        # 3. Wysyłka dokładnej liczby bajtów (processUploadByte w ESP32)
        telemetry_queue.put((0.40, f"Wysyłanie G-code ({payload_size} B)...", True))
        chunk_size = 1024 if profile.comm_interface == "wifi" else 256
        sent = 0
        while sent < payload_size:
            if stop_event.is_set():
                # Zerwanie połączenia podczas uploadu wywołuje abortUpload() w resetConnection()
                telemetry_queue.put((0.0, "Anulowano transfer G-code.", False))
                return
            chunk = payload[sent : sent + chunk_size]
            transport.write_bytes(chunk)
            sent += len(chunk)
            progress = 0.40 + 0.45 * (sent / payload_size)
            telemetry_queue.put((progress, f"Przesyłanie: {sent}/{payload_size} B", True))

        # 4. Oczekiwanie na potwierdzenie zapisu w pamięci flash ESP32
        telemetry_queue.put((0.90, "Zapisywanie programu w pamięci plotera...", True))
        _wait_for_protocol_line(
            transport,
            expected_prefixes=("GCODE STORED",),
            timeout_s=8.0,
        )

        # 5. Opcjonalny start kreślenia
        if profile.auto_start_after_upload and profile.start_command.strip():
            transport.write_line(profile.start_command.strip())
            telemetry_queue.put((1.0, f"Wgrano ({payload_size} B) i uruchomiono kreślenie.", False))
        else:
            telemetry_queue.put((1.0, f"Zapisano w pamięci plotera ({payload_size} B).", False))

    except Exception as exc:
        telemetry_queue.put((0.0, f"Błąd komunikacji: {exc}", False))
    finally:
        if transport is not None:
            transport.disconnect()


def send_emergency_stop(profile: PlotterProfile) -> None:
    """Wysyła priorytetową komendę 'stop' (xQueueSendToFront w ESP32)."""
    transport: BaseTransport | None = None
    try:
        transport = create_transport_from_profile(profile)
        transport.connect()
        transport.write_line("stop")
        telemetry_queue.put((0.0, "Wysłano komendę STOP do plotera.", False))
    except Exception as exc:
        telemetry_queue.put((0.0, f"Błąd wysyłania STOP: {exc}", False))
    finally:
        if transport is not None:
            transport.disconnect()