from abc import ABC, abstractmethod
import socket
import time
from typing import List
import serial
import serial.tools.list_ports

from core.models import PlotterProfile


class BaseTransport(ABC):
    """Abstrakcyjny interfejs kanału komunikacyjnego ze sterownikiem plotera."""

    @abstractmethod
    def connect(self) -> None:
        """Nawiązuje połączenie ze sterownikiem."""

    @abstractmethod
    def disconnect(self) -> None:
        """Bezpiecznie zamyka połączenie."""

    @abstractmethod
    def write_line(self, line: str) -> None:
        """Wysyła pojedynczą linię G-code zakończoną znakiem nowej linii."""

    @abstractmethod
    def write_realtime(self, command_bytes: bytes) -> None:
        """Wysyła natychmiastowy bajt sterujący GRBL (np. '!' lub 0x18)."""

    @abstractmethod
    def read_line(self, timeout_s: float = 2.0) -> str:
        """Odczytuje pojedynczą linię odpowiedzi zakończoną '\\n'."""


class SerialTransport(BaseTransport):
    """Obsługa połączeń przewodowych USB oraz bezprzewodowych Bluetooth Classic (SPP)."""

    def __init__(self, port: str, baud_rate: int = 115200, is_bluetooth: bool = False) -> None:
        if not port:
            raise ValueError("Nie wybrano portu szeregowego (COM / tty).")
        self.port = port
        self.baud_rate = baud_rate
        self.is_bluetooth = is_bluetooth
        self._conn: serial.Serial | None = None

    def connect(self) -> None:
        self._conn = serial.Serial(
            port=self.port,
            baudrate=self.baud_rate,
            bytesize=serial.EIGHTBITS,
            parity=serial.PARITY_NONE,
            stopbits=serial.STOPBITS_ONE,
            timeout=0.2,
            write_timeout=2.0,
        )
        # USB-UART (CH340/FTDI) resetuje Arduino przez linię DTR przy otwarciu portu;
        # Bluetooth SPP nie posiada linii DTR i jest gotowy natychmiast.
        if not self.is_bluetooth:
            time.sleep(1.8)
        self._conn.reset_input_buffer()

    def disconnect(self) -> None:
        if self._conn is not None and self._conn.is_open:
            try:
                self._conn.close()
            finally:
                self._conn = None

    def write_line(self, line: str) -> None:
        if self._conn is None or not self._conn.is_open:
            raise ConnectionError("Port szeregowy jest zamknięty.")
        payload = f"{line.strip()}\n".encode("ascii", errors="ignore")
        self._conn.write(payload)
        self._conn.flush()

    def write_realtime(self, command_bytes: bytes) -> None:
        if self._conn is not None and self._conn.is_open:
            self._conn.write(command_bytes)
            self._conn.flush()

    def read_line(self, timeout_s: float = 2.0) -> str:
        if self._conn is None or not self._conn.is_open:
            raise ConnectionError("Port szeregowy jest zamknięty.")
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            raw = self._conn.readline()
            if raw:
                return raw.decode("ascii", errors="ignore").strip()
        return ""


class WifiSocketTransport(BaseTransport):
    """Obsługa połączeń sieciowych Wi-Fi poprzez gniazdo strumieniowe TCP/IP."""

    def __init__(self, host: str, port: int = 23, connect_timeout_s: float = 4.0) -> None:
        if not host:
            raise ValueError("Nie podano adresu IP sterownika Wi-Fi.")
        self.host = host.strip()
        self.port = int(port)
        self.connect_timeout_s = connect_timeout_s
        self._sock: socket.socket | None = None
        self._rx_buffer = bytearray()

    def connect(self) -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(self.connect_timeout_s)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        sock.connect((self.host, self.port))
        sock.settimeout(0.2)
        self._sock = sock
        self._rx_buffer.clear()

    def disconnect(self) -> None:
        if self._sock is not None:
            try:
                self._sock.close()
            finally:
                self._sock = None
                self._rx_buffer.clear()

    def write_line(self, line: str) -> None:
        if self._sock is None:
            raise ConnectionError("Gniazdo TCP/IP jest zamknięte.")
        payload = f"{line.strip()}\n".encode("ascii", errors="ignore")
        self._sock.sendall(payload)

    def write_realtime(self, command_bytes: bytes) -> None:
        if self._sock is not None:
            try:
                self._sock.sendall(command_bytes)
            except OSError:
                pass

    def read_line(self, timeout_s: float = 2.0) -> str:
        if self._sock is None:
            raise ConnectionError("Gniazdo TCP/IP jest zamknięte.")
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            nl_idx = self._rx_buffer.find(b"\n")
            if nl_idx != -1:
                line_bytes = bytes(self._rx_buffer[:nl_idx])
                del self._rx_buffer[: nl_idx + 1]
                return line_bytes.decode("ascii", errors="ignore").strip()
            try:
                chunk = self._sock.recv(256)
                if not chunk:
                    raise ConnectionError("Sterownik Wi-Fi zamknął połączenie.")
                self._rx_buffer.extend(chunk)
            except socket.timeout:
                continue
        return ""


def list_available_serial_ports() -> List[str]:
    """Zwraca listę wykrytych portów szeregowych (USB oraz sparowane Bluetooth SPP)."""
    ports = serial.tools.list_ports.comports()
    return [p.device for p in sorted(ports, key=lambda item: item.device)]


def create_transport_from_profile(profile: PlotterProfile) -> BaseTransport:
    """Fabryka tworząca odpowiedni obiekt transportowy na podstawie profilu maszyny."""
    mode = profile.comm_interface.lower().strip()
    if mode == "usb":
        return SerialTransport(port=profile.serial_port, baud_rate=profile.baud_rate, is_bluetooth=False)
    if mode == "bluetooth":
        return SerialTransport(port=profile.serial_port, baud_rate=profile.baud_rate, is_bluetooth=True)
    if mode == "wifi":
        return WifiSocketTransport(host=profile.wifi_host, port=profile.wifi_port)
    raise ValueError(f"Nieobsługiwany tryb komunikacji: {profile.comm_interface}")