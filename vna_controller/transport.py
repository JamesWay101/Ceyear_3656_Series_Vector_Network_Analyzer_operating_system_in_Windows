"""Transport backends for LAN controlled instruments."""

from __future__ import annotations

from dataclasses import dataclass
import socket
import time
from typing import Protocol

from .scpi import SweepConfig, make_mock_measurement, serialize_sdata


class TransportError(RuntimeError):
    """Raised when an instrument transport fails."""


class InstrumentTransport(Protocol):
    def open(self) -> None:
        ...

    def close(self) -> None:
        ...

    def write(self, command: str) -> None:
        ...

    def query(self, command: str) -> str | bytes:
        ...


@dataclass
class SocketTransport:
    host: str
    port: int = 1024
    timeout_s: float = 5.0
    terminator: bytes = b"\n"

    def __post_init__(self) -> None:
        self._socket: socket.socket | None = None

    def open(self) -> None:
        try:
            sock = socket.create_connection((self.host, self.port), timeout=self.timeout_s)
            sock.settimeout(self.timeout_s)
        except OSError as exc:
            raise TransportError(f"Socket connection failed: {exc}") from exc
        self._socket = sock

    def close(self) -> None:
        if self._socket is not None:
            try:
                self._socket.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            self._socket.close()
            self._socket = None

    def write(self, command: str) -> None:
        sock = self._require_socket()
        payload = command.encode("ascii") + self.terminator
        try:
            sock.sendall(payload)
        except OSError as exc:
            raise TransportError(f"Socket write failed: {exc}") from exc

    def query(self, command: str) -> bytes:
        self.write(command)
        return self._read_response()

    def _read_response(self) -> bytes:
        sock = self._require_socket()
        chunks: list[bytes] = []
        deadline = time.monotonic() + self.timeout_s
        while True:
            if time.monotonic() > deadline:
                if chunks:
                    break
                raise TransportError("Socket read timed out.")
            try:
                chunk = sock.recv(65536)
            except socket.timeout:
                if chunks:
                    break
                raise TransportError("Socket read timed out.") from None
            except OSError as exc:
                raise TransportError(f"Socket read failed: {exc}") from exc
            if not chunk:
                break
            chunks.append(chunk)
            response = b"".join(chunks)
            block_length = _ieee_block_total_length(response)
            if block_length is not None:
                if len(response) >= block_length:
                    break
                continue
            if response.endswith(self.terminator) or b"\n" in chunk:
                break
        return b"".join(chunks).strip()

    def _require_socket(self) -> socket.socket:
        if self._socket is None:
            raise TransportError("Socket is not connected.")
        return self._socket


@dataclass
class VisaTransport:
    resource: str
    timeout_s: float = 5.0
    terminator: str = "\n"

    def __post_init__(self) -> None:
        self._resource_manager = None
        self._instrument = None

    def open(self) -> None:
        try:
            import pyvisa  # type: ignore
        except ImportError as exc:
            raise TransportError("pyvisa is not installed. Use Socket mode or install VISA support.") from exc

        try:
            self._resource_manager = pyvisa.ResourceManager()
            instrument = self._resource_manager.open_resource(self.resource)
            instrument.timeout = int(self.timeout_s * 1000)
            instrument.read_termination = self.terminator
            instrument.write_termination = self.terminator
            self._instrument = instrument
        except Exception as exc:  # pyvisa raises backend specific exceptions
            raise TransportError(f"VISA connection failed: {exc}") from exc

    def close(self) -> None:
        if self._instrument is not None:
            self._instrument.close()
            self._instrument = None
        if self._resource_manager is not None:
            self._resource_manager.close()
            self._resource_manager = None

    def write(self, command: str) -> None:
        instrument = self._require_instrument()
        try:
            instrument.write(command)
        except Exception as exc:
            raise TransportError(f"VISA write failed: {exc}") from exc

    def query(self, command: str) -> str:
        instrument = self._require_instrument()
        try:
            return str(instrument.query(command)).strip()
        except Exception as exc:
            raise TransportError(f"VISA query failed: {exc}") from exc

    def _require_instrument(self):
        if self._instrument is None:
            raise TransportError("VISA instrument is not connected.")
        return self._instrument


class MockTransport:
    def __init__(self) -> None:
        self.is_open = False
        self.config = SweepConfig(
            start_hz=1_000_000.0,
            stop_hz=100_000_000.0,
            points=201,
            power_dbm=-10.0,
            ifbw_hz=3000.0,
            s_parameter="S21",
        )

    def open(self) -> None:
        self.is_open = True

    def close(self) -> None:
        self.is_open = False

    def write(self, command: str) -> None:
        self._require_open()
        self._update_config_from_command(command)

    def query(self, command: str) -> str:
        self._require_open()
        normalized = command.strip().upper()
        if normalized == "*IDN?":
            return "MOCK,3656,VNA,0.1"
        if normalized in {"SYST:ERR?", "SYSTEM:ERROR?", "SYST:ERRor?".upper()}:
            return "0,No error"
        if normalized == "*OPC?":
            return "1"
        if "CALC" in normalized and "DATA?" in normalized:
            return serialize_sdata(make_mock_measurement(self.config))
        return "0"

    def _require_open(self) -> None:
        if not self.is_open:
            raise TransportError("Mock transport is not connected.")

    def _update_config_from_command(self, command: str) -> None:
        normalized = command.strip().upper()
        try:
            value = command.strip().split()[-1].replace("dBm", "").replace("DBM", "")
            if "FREQ" in normalized and "STAR" in normalized:
                self.config = _replace_config(self.config, start_hz=float(value))
            elif "FREQ" in normalized and "STOP" in normalized:
                self.config = _replace_config(self.config, stop_hz=float(value))
            elif "SWE" in normalized and "POIN" in normalized:
                self.config = _replace_config(self.config, points=int(float(value)))
            elif "BAND" in normalized:
                self.config = _replace_config(self.config, ifbw_hz=float(value))
            elif "POW" in normalized:
                self.config = _replace_config(self.config, power_dbm=float(value))
            elif "PAR" in normalized and "DEF" in normalized:
                parameter = normalized.rsplit(",", 1)[-1].strip().strip("'\"")
                self.config = _replace_config(self.config, s_parameter=parameter)
        except (IndexError, ValueError):
            return


def build_visa_resource(host_or_resource: str, port: int | None = None) -> str:
    value = host_or_resource.strip()
    if value.upper().startswith("TCPIP::"):
        return value
    if port:
        return f"TCPIP::{value}::{port}::SOCKET"
    return f"TCPIP::{value}::INSTR"


def _replace_config(config: SweepConfig, **changes) -> SweepConfig:
    values = {
        "start_hz": config.start_hz,
        "stop_hz": config.stop_hz,
        "points": config.points,
        "power_dbm": config.power_dbm,
        "ifbw_hz": config.ifbw_hz,
        "s_parameter": config.s_parameter,
    }
    values.update(changes)
    return SweepConfig(**values)


def _ieee_block_total_length(response: bytes) -> int | None:
    data = response.lstrip()
    if not data.startswith(b"#") or len(data) < 3:
        return None
    digit_byte = data[1:2]
    if not digit_byte.isdigit():
        return None
    digit_count = int(digit_byte)
    if digit_count <= 0:
        return None
    length_start = 2
    length_end = length_start + digit_count
    if len(data) < length_end:
        return None
    length_bytes = data[length_start:length_end]
    if not length_bytes.isdigit():
        return None
    payload_length = int(length_bytes)
    prefix_length = len(response) - len(data)
    return prefix_length + length_end + payload_length
