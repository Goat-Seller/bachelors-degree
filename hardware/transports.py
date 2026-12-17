from abc import ABC, abstractmethod
import socket
import time
from typing import List
import serial
import serial.tools.list_ports

from core.models import PlotterProfile


class BaseTransport(ABC):
    """Wspólny interfejs kanału transportowego (USB, Bluetooth SPP, Wi-Fi TCP)."""

    @abstractmethod
    def connect(self) -> None:
        """Nawiązuje połączenie ze sterownikiem."""

    @abstractmethod
    def disconnect(self) -> None:
        """Zamyka połączenie."""

    @abstractmethod
    def write_bytes(self, data: bytes) -> None:
        """Wysyła surowy ciąg bajtów (komendy oraz binarny ładunek GCODE_UPLOAD)."""

    def write_line(self, line: str) -> None:
        """Wysyła pojedynczą linię zakończoną znakiem '\\n'."""
        self.write_bytes(f"{line.strip()}\n".encode("utf-8"))

    @abstractmethod
    def read_line(self, timeout_s: float = 2.0) -> str:
        """Odczytuje pojedynczą linię odpowiedzi zakończoną '\\n'."""


class SerialTransport(BaseTransport):
    """Obsługa połączeń USB UART (115200) oraz wirtualnych portów Bluetooth SPP."""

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
            timeout=0.1,
            write_timeout=5.0,
        )
        # Otwarcie USB-UART resetuje ESP32 przez linię DTR; BT SPP nie resetuje układu
        if not self.is_bluetooth:
            time.sleep(1.5)
        self._conn.reset_input_buffer()

    def disconnect(self) -> None:
        if self._conn is not None and self._conn.is_open:
            try:
                self._conn.close()
            finally:
                self._conn = None

    def write_bytes(self, data: bytes) -> None:
        if self._conn is None or not self._conn.is_open:
            raise ConnectionError("Port szeregowy jest zamknięty.")
        # Wysyłanie porcjami 256 B (zgodnie z budget = 256 w readUsbCommands)
        chunk_size = 256
        for offset in range(0, len(data), chunk_size):
            self._conn.write(data[offset : offset + chunk_size])
            self._conn.flush()
            if len(data) > chunk_size:
                time.sleep(0.005)

    def read_line(self, timeout_s: float = 2.0) -> str:
        if self._conn is None or not self._conn.is_open:
            raise ConnectionError("Port szeregowy jest zamknięty.")
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            raw = self._conn.readline()
            if raw:
                return raw.decode("utf-8", errors="ignore").strip()
        return ""


class WifiSocketTransport(BaseTransport):
    """Obsługa połączeń Wi-Fi TCP z serwerem CommunicationManager (port 5000)."""

    def __init__(self, host: str, port: int = 5000, connect_timeout_s: float = 4.0) -> None:
        if not host:
            raise ValueError("Nie podano adresu IP sterownika ESP32.")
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
        sock.settimeout(0.1)
        self._sock = sock
        self._rx_buffer.clear()

    def disconnect(self) -> None:
        if self._sock is not None:
            try:
                self._sock.close()
            finally:
                self._sock = None
                self._rx_buffer.clear()

    def write_bytes(self, data: bytes) -> None:
        if self._sock is None:
            raise ConnectionError("Gniazdo TCP/IP jest zamknięte.")
        # Porcjowanie po 1024 B dopasowane do budget = 128 B / 2 ms w tcpTask
        chunk_size = 1024
        for offset in range(0, len(data), chunk_size):
            self._sock.sendall(data[offset : offset + chunk_size])
            if len(data) > chunk_size:
                time.sleep(0.015)

    def read_line(self, timeout_s: float = 2.0) -> str:
        if self._sock is None:
            raise ConnectionError("Gniazdo TCP/IP jest zamknięte.")
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            nl_idx = self._rx_buffer.find(b"\n")
            if nl_idx != -1:
                line_bytes = bytes(self._rx_buffer[:nl_idx])
                del self._rx_buffer[: nl_idx + 1]
                return line_bytes.decode("utf-8", errors="ignore").strip()
            try:
                chunk = self._sock.recv(512)
                if not chunk:
                    raise ConnectionError("Sterownik ESP32 zamknął połączenie TCP.")
                self._rx_buffer.extend(chunk)
            except socket.timeout:
                continue
        return ""


def list_available_serial_ports() -> List[str]:
    """Zwraca listę wykrytych portów COM / tty (USB oraz sparowane Bluetooth SPP)."""
    ports = serial.tools.list_ports.comports()
    return [p.device for p in sorted(ports, key=lambda item: item.device)]


def create_transport_from_profile(profile: PlotterProfile) -> BaseTransport:
    """Fabryka instancji transportu na podstawie aktywnego profilu maszyny."""
    match profile.comm_interface:
        case "usb":
            return SerialTransport(port=profile.serial_port, baud_rate=profile.baud_rate, is_bluetooth=False)
        case "bluetooth":
            return SerialTransport(port=profile.serial_port, baud_rate=profile.baud_rate, is_bluetooth=True)
        case "wifi":
            return WifiSocketTransport(host=profile.wifi_host, port=profile.wifi_port)
        case _:
            raise ValueError(f"Nieznany interfejs komunikacji: {profile.comm_interface}")