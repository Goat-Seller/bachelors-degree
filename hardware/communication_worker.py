import queue
import threading
import time

from core.models import PlotterProfile
from hardware.transports import BaseTransport, create_transport_from_profile

# Kolejka statusów dla GUI: (postęp_0_1: float, komunikat: str, czy_aktywne: bool)
telemetry_queue: queue.Queue[tuple[float, str, bool]] = queue.Queue()

MAX_COMMAND_BYTES = 111

FIRMWARE_ERRORS: dict[str, str] = {
    "ERR COMMAND TOO LONG": "Komenda przekroczyła bufor 111 znaków w ESP32.",
    "ERR GCODE SIZE": "Nieprawidłowy rozmiar pliku w GCODE_UPLOAD.",
    "ERR GCODE BUSY": "Ploter jest zajęty innym transferem G-code.",
    "ERR GCODE OPEN": "Sterownik nie zdołał otworzyć pliku w pamięci GCodeStorage.",
    "ERR GCODE WRITE": "Błąd zapisu bajtu do pamięci plotera.",
    "ERR GCODE STORE": "Błąd finalizacji zapisu pliku w pamięci ESP32.",
    "ERR GCODE HOME": "Ploter nie zakończył bazowania (homingu).",
    "ERR GCODE RUN": "Sterownik odrzucił uruchomienie programu.",
    "ERR HOME BUSY": "Procedura bazowania jest już aktywna.",
}

def _raise_firmware_error(line: str) -> None:
    detail = FIRMWARE_ERRORS.get(line, f"Błąd sterownika plotera: {line}")
    raise RuntimeError(f"{detail} [{line}]")


def _drain_grbl_banner(transport: BaseTransport, stop_event: threading.Event) -> None:
    """Budzi interpreter GRBL i opróżnia baner powitalny ze strumienia wejściowego."""
    transport.write_bytes(b"\r\n\r\n")
    deadline = time.monotonic() + 1.5
    while time.monotonic() < deadline:
        if stop_event.is_set():
            raise InterruptedError("Anulowano łączenie ze sterownikiem.")
        if not transport.read_line(timeout_s=0.3):
            break


def _prepare_stream_lines(raw_gcode: str) -> list[str]:
    """Usuwa komentarze ('; ...') oraz puste wiersze przed strumieniowaniem GRBL."""
    lines: list[str] = []
    for raw_line in raw_gcode.splitlines():
        code = raw_line.split(";", 1)[0].strip()
        if code:
            lines.append(code)
    return lines


def _wait_for_protocol_line(
    transport: BaseTransport,
    expected_prefixes: tuple[str, ...] | None,
    timeout_s: float = 5.0,
    ignore_unmatched: bool = False,
    stop_event: threading.Event | None = None,
) -> str:
    """Odczytuje odpowiedzi ze sterownika, pomijając 'POS ...' i 'TCP CONNECTED'."""
    deadline = time.monotonic() + timeout_s
    last_line = ""
    while time.monotonic() < deadline:
        if stop_event is not None and stop_event.is_set():
            raise InterruptedError("Operacja przerwana przez użytkownika.")

        slice_s = max(0.05, min(0.2, deadline - time.monotonic()))
        line = transport.read_line(timeout_s=slice_s)
        if not line or line.startswith("POS ") or line == "TCP CONNECTED":
            continue
        if line.startswith("ERR "):
            _raise_firmware_error(line)

        last_line = line
        if expected_prefixes is not None:
            if any(line.startswith(prefix) for prefix in expected_prefixes):
                return line
            if not ignore_unmatched:
                raise RuntimeError(f"Nieoczekiwana odpowiedź sterownika: '{line}'")

    if expected_prefixes is None:
        return last_line
    raise TimeoutError(f"Przekroczono czas oczekiwania na odpowiedź: {expected_prefixes}")


def _perform_handshake(
    transport: BaseTransport,
    profile: PlotterProfile,
    stop_event: threading.Event,
) -> None:
    """Handshake PING -> PONG (na USB ponawia przez 15 s z uwagi na reset DTR)."""
    is_usb = profile.comm_interface == "usb"
    total_timeout_s = 15.0 if is_usb else 4.0
    deadline = time.monotonic() + total_timeout_s

    while time.monotonic() < deadline:
        if stop_event.is_set():
            raise InterruptedError("Anulowano łączenie ze sterownikiem.")

        transport.write_line("PING")
        attempt_timeout = min(1.2 if is_usb else 3.5, max(0.2, deadline - time.monotonic()))
        try:
            _wait_for_protocol_line(
                transport,
                expected_prefixes=("PONG",),
                timeout_s=attempt_timeout,
                ignore_unmatched=(profile.comm_interface != "wifi"),
                stop_event=stop_event,
            )
            return
        except TimeoutError:
            continue

    raise TimeoutError(
        f"Brak odpowiedzi PONG w ciągu {total_timeout_s:.0f} s ({profile.comm_interface.upper()})."
    )


def send_control_command(
    profile: PlotterProfile,
    command: str,
    expected_prefix: str | None = None,
    verify_window_s: float = 1.0,
    ignore_unmatched: bool = False,
    stop_event: threading.Event | None = None,
) -> None:
    """Wysyła pojedynczą komendę sterującą ('GCODE_RUN', 'home', 'stop', '$H')."""
    cmd = command.strip()
    if not cmd or len(cmd.encode("utf-8")) > MAX_COMMAND_BYTES:
        telemetry_queue.put((0.0, f"Nieprawidłowa komenda: '{cmd}'.", False))
        return

    transport: BaseTransport | None = None
    final_msg = f"Wysłano komendę: {cmd}"
    try:
        telemetry_queue.put((0.0, f"Wysyłanie '{cmd}' ({profile.comm_interface.upper()})...", True))
        transport = create_transport_from_profile(profile)
        transport.connect()

        if profile.tx_mode == "stream":
            _drain_grbl_banner(transport, stop_event or threading.Event())
            transport.write_line(cmd)
            deadline = time.monotonic() + max(verify_window_s, 10.0)
            while time.monotonic() < deadline:
                if stop_event is not None and stop_event.is_set():
                    transport.write_bytes(b"!\x18")
                    raise InterruptedError("Przerwano komendę (GRBL ! + Ctrl-X).")
                reply = transport.read_line(timeout_s=0.2)
                if not reply:
                    continue
                low = reply.lower()
                if low == "ok":
                    final_msg = f"Wykonano: {cmd}"
                    return
                if low.startswith(("error:", "alarm:")):
                    raise RuntimeError(f"Błąd GRBL: {reply}")
            raise TimeoutError(f"Brak odpowiedzi 'ok' dla '{cmd}'.")

        transport.write_line(cmd)
        expected = (expected_prefix,) if expected_prefix else None
        reply = _wait_for_protocol_line(
            transport,
            expected_prefixes=expected,
            timeout_s=verify_window_s,
            ignore_unmatched=ignore_unmatched,
            stop_event=stop_event,
        )
        if reply:
            final_msg = f"Sterownik ({cmd}): {reply}"

    except InterruptedError as exc:
        final_msg = str(exc)
    except Exception as exc:
        final_msg = f"Błąd komendy '{cmd}': {exc}"
    finally:
        if transport is not None:
            transport.disconnect()
        telemetry_queue.put((0.0, final_msg, False))


def upload_gcode_worker(
    raw_gcode: str,
    profile: PlotterProfile,
    stop_event: threading.Event,
) -> None:
    """Wysyła G-code do pamięci ESP32 (GCODE_UPLOAD) bez automatycznego uruchamiania."""
    commands = _prepare_stream_lines(raw_gcode)
    if not commands:
        telemetry_queue.put((0.0, "Błąd: Wygenerowany G-code jest pusty.", False))
        return

    payload = ("\n".join(commands) + "\n").encode("utf-8")
    payload_size = len(payload)
    upload_cmd = f"GCODE_UPLOAD {payload_size}"
    if len(upload_cmd.encode("utf-8")) > MAX_COMMAND_BYTES:
        telemetry_queue.put((0.0, "Błąd: Komenda GCODE_UPLOAD przekracza limit 111 bajtów.", False))
        return

    transport: BaseTransport | None = None
    final_msg = "Zakończono operację."
    try:
        telemetry_queue.put((0.05, f"Łączenie przez {profile.comm_interface.upper()}...", True))
        transport = create_transport_from_profile(profile)
        transport.connect()

        telemetry_queue.put((0.15, "Handshake ze sterownikiem (PING)...", True))
        _perform_handshake(transport, profile, stop_event)

        expected_ready = f"GCODE READY {payload_size}"
        telemetry_queue.put((0.25, f"Rezerwacja pamięci ({payload_size} B)...", True))
        transport.write_line(upload_cmd)
        ready_reply = _wait_for_protocol_line(
            transport,
            expected_prefixes=(expected_ready,),
            timeout_s=5.0,
            stop_event=stop_event,
        )
        if ready_reply != expected_ready:
            raise RuntimeError(f"Niezgodna odpowiedź uploadu: '{ready_reply}'.")

        is_wifi = profile.comm_interface == "wifi"
        chunk_size = 1024 if is_wifi else 256
        pace_s = 0.015 if is_wifi else 0.005
        sent = 0
        last_report_ts = 0.0

        while sent < payload_size:
            if stop_event.is_set():
                final_msg = "Anulowano transfer pliku G-code."
                return

            chunk = payload[sent : sent + chunk_size]
            transport.write_bytes(chunk)
            sent += len(chunk)

            now = time.monotonic()
            if sent == payload_size or (now - last_report_ts) >= 0.05:
                last_report_ts = now
                progress = 0.25 + 0.60 * (sent / payload_size)
                telemetry_queue.put((progress, f"Przesyłanie: {sent}/{payload_size} B", True))

            if sent < payload_size:
                time.sleep(pace_s)

        telemetry_queue.put((0.90, "Zapisywanie programu w pamięci ESP32...", True))
        _wait_for_protocol_line(
            transport,
            expected_prefixes=("GCODE STORED",),
            timeout_s=10.0,
            stop_event=stop_event,
        )
        final_msg = f"Zapisano ({payload_size} B) w pamięci plotera. Gotowy do uruchomienia."

    except InterruptedError as exc:
        final_msg = str(exc)
    except Exception as exc:
        final_msg = f"Błąd komunikacji: {exc}"
    finally:
        if transport is not None:
            transport.disconnect()
        telemetry_queue.put((0.0, final_msg, False))


def stream_gcode_worker(
    raw_gcode: str,
    profile: PlotterProfile,
    stop_event: threading.Event,
) -> None:
    """Strumieniuje G-code linia-po-linii z potwierdzaniem 'ok' (Simple Call-Response)."""
    commands = _prepare_stream_lines(raw_gcode)
    total = len(commands)
    if total == 0:
        telemetry_queue.put((0.0, "Błąd: Brak instrukcji G-code do wysłania.", False))
        return

    transport: BaseTransport | None = None
    try:
        telemetry_queue.put((0.0, f"Łączenie ({profile.comm_interface.upper()} / STREAM)...", True))
        transport = create_transport_from_profile(profile)
        transport.connect()
        _drain_grbl_banner(transport, stop_event)

        for idx, cmd in enumerate(commands, start=1):
            if stop_event.is_set():
                transport.write_bytes(b"!\x18")
                telemetry_queue.put((0.0, "ZATRZYMANO AWARYJNIE (GRBL ! + Ctrl-X).", False))
                return

            transport.write_line(cmd)
            reply_deadline = time.monotonic() + 15.0
            ack_received = False

            while not ack_received:
                if stop_event.is_set():
                    transport.write_bytes(b"!\x18")
                    telemetry_queue.put((0.0, "ZATRZYMANO AWARYJNIE (GRBL ! + Ctrl-X).", False))
                    return
                if time.monotonic() >= reply_deadline:
                    raise TimeoutError(f"Brak potwierdzenia 'ok' dla linii {idx}: '{cmd}'")

                reply = transport.read_line(timeout_s=0.25)
                if not reply:
                    continue
                lower = reply.lower()
                if lower == "ok":
                    ack_received = True
                elif lower.startswith(("error:", "alarm:")):
                    raise RuntimeError(f"Błąd sterownika GRBL ({reply}) przy linii {idx}: '{cmd}'")

            if idx == 1 or idx % 5 == 0 or idx == total:
                telemetry_queue.put((idx / total, f"Strumieniowanie: {idx}/{total} ({cmd})", True))

        telemetry_queue.put((1.0, f"Zakończono kreślenie ({total} instrukcji).", False))

    except InterruptedError as exc:
        telemetry_queue.put((0.0, str(exc), False))
    except Exception as exc:
        telemetry_queue.put((0.0, f"Błąd strumieniowania: {exc}", False))
    finally:
        if transport is not None:
            transport.disconnect()


def send_gcode_worker(
    raw_gcode: str,
    profile: PlotterProfile,
    stop_event: threading.Event,
) -> None:
    """Dyspozytor wybierający strategię transmisji na podstawie profilu maszyny."""
    match profile.tx_mode:
        case "stream":
            stream_gcode_worker(raw_gcode, profile, stop_event)
        case "buffer":
            upload_gcode_worker(raw_gcode, profile, stop_event)
        case _:
            telemetry_queue.put((0.0, f"Nieobsługiwany tryb transmisji: '{profile.tx_mode}'.", False))


def send_emergency_stop(profile: PlotterProfile) -> None:
    """Wysyła zatrzymanie awaryjne właściwe dla aktywnego trybu transmisji."""
    if profile.tx_mode == "stream":
        transport: BaseTransport | None = None
        final_msg = "Wysłano zatrzymanie awaryjne GRBL (! + Ctrl-X)."
        try:
            transport = create_transport_from_profile(profile)
            transport.connect()
            transport.write_bytes(b"!\x18")
        except Exception as exc:
            final_msg = f"Błąd wysyłania STOP (GRBL): {exc}"
        finally:
            if transport is not None:
                transport.disconnect()
            telemetry_queue.put((0.0, final_msg, False))
        return

    # PlotterController::stop() wysyła najpierw 'GCODE RUN STOPPED', potem 'ALL STOPPED'
    send_control_command(
        profile,
        "stop",
        expected_prefix="ALL STOPPED",
        verify_window_s=1.5,
        ignore_unmatched=True,
    )