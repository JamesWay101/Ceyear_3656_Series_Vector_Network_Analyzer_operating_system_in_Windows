"""SCPI helpers for a 3656 series vector network analyzer."""

from __future__ import annotations

from dataclasses import dataclass
import math
import struct
from typing import Iterable


VALID_S_PARAMETERS = ("S11", "S21", "S12", "S22")
TRACE_NAME = "CH1_WIN1_LINE1"


class SDataParseError(ValueError):
    def __init__(self, message: str, raw_response: str) -> None:
        super().__init__(message)
        self.raw_response = raw_response


@dataclass(frozen=True)
class SweepConfig:
    start_hz: float
    stop_hz: float
    points: int
    power_dbm: float
    ifbw_hz: float
    s_parameter: str

    def validate(self) -> None:
        if self.start_hz <= 0:
            raise ValueError("Start frequency must be greater than 0 Hz.")
        if self.stop_hz <= self.start_hz:
            raise ValueError("Stop frequency must be greater than start frequency.")
        if self.points < 2:
            raise ValueError("Sweep points must be at least 2.")
        if self.ifbw_hz <= 0:
            raise ValueError("IFBW must be greater than 0 Hz.")
        if self.s_parameter.upper() not in VALID_S_PARAMETERS:
            raise ValueError(f"S parameter must be one of {', '.join(VALID_S_PARAMETERS)}.")


@dataclass
class MeasurementData:
    frequencies_hz: list[float]
    real: list[float]
    imag: list[float]
    s_parameter: str
    formatted_magnitude_db: list[float] | None = None

    @property
    def magnitude_db(self) -> list[float]:
        if self.formatted_magnitude_db is not None:
            return self.formatted_magnitude_db
        values: list[float] = []
        for re_value, im_value in zip(self.real, self.imag):
            magnitude = math.hypot(re_value, im_value)
            if magnitude <= 0:
                values.append(-300.0)
            else:
                values.append(20.0 * math.log10(magnitude))
        return values

    @property
    def is_empty(self) -> bool:
        return not self.frequencies_hz or not self.real or not self.imag


def format_frequency(value_hz: float) -> str:
    return f"{value_hz:.12g}"


def build_setup_commands(config: SweepConfig) -> list[str]:
    config.validate()
    parameter = config.s_parameter.upper()
    return [
        "*CLS",
        f":CALC:PAR:DEF '{TRACE_NAME}',{parameter}",
        ":DISP:WIND1:STATE ON",
        f":DISP:WIND1:TRAC2:FEED '{TRACE_NAME}'",
        f":CALC:PAR:SEL '{TRACE_NAME}'",
        ":SENSe1:SWEep:TYPE LIN",
        f":SENS:FREQ:STAR {format_frequency(config.start_hz)}",
        f":SENS:FREQ:STOP {format_frequency(config.stop_hz)}",
        f":SENSe1:SWEep:POINts {config.points}",
        f":SENSe1:BANDwidth {format_frequency(config.ifbw_hz)}",
        ":SENSe1:SWEep:TIME:AUTO ON",
        f":SOUR:POW {config.power_dbm:.6g}dBm",
        f":CALC:PAR:SEL '{TRACE_NAME}'",
        ":CALCulate1:FORMat MLOG",
        ":DISPlay:WINDow1:TRACe2:Y:SCALe:AUTO",
    ]


def build_single_sweep_commands() -> list[str]:
    return [
        f":CALC:PAR:SEL '{TRACE_NAME}'",
        ":TRIGger:SEQuence:SOURce MANual",
        ":TRIGger:SEQuence:SINGle",
    ]


def build_sdata_query_commands() -> list[str]:
    return [
        ":CALCulate:DATA? SDATA",
        ":CALCulate1:DATA? SDATA",
    ]


def build_fdata_query_commands() -> list[str]:
    return [
        ":CALCulate:DATA? FDATA",
        ":CALCulate1:DATA? FDATA",
    ]


def linear_frequencies(start_hz: float, stop_hz: float, points: int) -> list[float]:
    if points <= 1:
        return [start_hz]
    step = (stop_hz - start_hz) / (points - 1)
    return [start_hz + (step * index) for index in range(points)]


def parse_sdata(response: str | bytes, config: SweepConfig) -> MeasurementData:
    raw_response = _to_text(response)
    payload = _strip_ieee_block_text(response)
    values = _parse_ascii_numbers(payload)
    if len(values) < 2:
        values = _parse_binary_numbers(response, config.points * 2)
    if len(values) < 2:
        preview = _preview_text(raw_response)
        raise SDataParseError(f"仪器未返回可解析的 SDATA 数值。原始返回：{preview}", raw_response)
    if len(values) % 2 != 0:
        values = values[:-1]

    real = values[0::2]
    imag = values[1::2]
    expected_points = min(config.points, len(real), len(imag))
    real = real[:expected_points]
    imag = imag[:expected_points]
    frequencies = linear_frequencies(config.start_hz, config.stop_hz, expected_points)
    return MeasurementData(frequencies, real, imag, config.s_parameter.upper())


def parse_fdata(response: str | bytes, config: SweepConfig) -> MeasurementData:
    raw_response = _to_text(response)
    payload = _strip_ieee_block_text(response)
    values = _parse_ascii_numbers(payload)
    if not values:
        values = _parse_binary_numbers(response, config.points)
    if not values:
        preview = _preview_text(raw_response)
        raise SDataParseError(f"仪器未返回可解析的 FDATA 数值。原始返回：{preview}", raw_response)

    expected_points = min(config.points, len(values))
    magnitude_db = values[:expected_points]
    real: list[float] = []
    imag: list[float] = []
    for value_db in magnitude_db:
        if value_db <= -300:
            real.append(0.0)
        else:
            real.append(10.0 ** (value_db / 20.0))
        imag.append(0.0)
    frequencies = linear_frequencies(config.start_hz, config.stop_hz, expected_points)
    return MeasurementData(frequencies, real, imag, config.s_parameter.upper(), magnitude_db)


def make_mock_measurement(config: SweepConfig) -> MeasurementData:
    frequencies = linear_frequencies(config.start_hz, config.stop_hz, config.points)
    center = (config.start_hz + config.stop_hz) / 2.0
    span = max(config.stop_hz - config.start_hz, 1.0)
    real: list[float] = []
    imag: list[float] = []
    for frequency in frequencies:
        normalized = (frequency - center) / span
        notch = 1.0 - 0.85 * math.exp(-((normalized * 9.0) ** 2))
        phase = normalized * math.pi * 4.0
        real.append(notch * math.cos(phase))
        imag.append(notch * math.sin(phase))
    return MeasurementData(frequencies, real, imag, config.s_parameter.upper())


def serialize_sdata(data: MeasurementData) -> str:
    values: list[str] = []
    for re_value, im_value in zip(data.real, data.imag):
        values.append(f"{re_value:.12g}")
        values.append(f"{im_value:.12g}")
    return ",".join(values)


def _strip_ieee_block_text(response: str | bytes) -> str:
    text = _to_text(response)
    text = text.strip()
    if not text.startswith("#") or len(text) < 3:
        return text

    digit_count = int(text[1:2]) if text[1:2].isdigit() else 0
    if digit_count <= 0:
        return text[2:]
    length_start = 2
    length_end = length_start + digit_count
    if len(text) < length_end:
        return text
    if not text[length_start:length_end].isdigit():
        return text
    data_length = int(text[length_start:length_end])
    data_start = length_end
    data_end = data_start + data_length
    return text[data_start:data_end]


def _to_text(response: str | bytes) -> str:
    if isinstance(response, bytes):
        for encoding in ("ascii", "gbk", "utf-8"):
            try:
                return response.decode(encoding)
            except UnicodeDecodeError:
                continue
        return response.decode("ascii", errors="replace")
    return response


def _preview_text(value: str, max_length: int = 500) -> str:
    text = value.replace("\r", "\\r").replace("\n", "\\n").strip()
    if not text:
        return "<空响应>"
    if len(text) <= max_length:
        return text
    return text[:max_length] + "...<已截断>"


def _parse_ascii_numbers(payload: str) -> list[float]:
    values: list[float] = []
    for token in _split_number_tokens(payload):
        try:
            values.append(float(token))
        except ValueError:
            continue
    return values


def _parse_binary_numbers(response: str | bytes, expected_count: int) -> list[float]:
    if not isinstance(response, bytes):
        return []
    payload = _strip_ieee_block_bytes(response)
    if payload is None:
        return []
    for width in (8, 4):
        if len(payload) < width:
            continue
        count = len(payload) // width
        if count < expected_count:
            continue
        payload_slice = payload[: count * width]
        for endian in (">", "<"):
            fmt = f"{endian}{count}{'d' if width == 8 else 'f'}"
            try:
                values = list(struct.unpack(fmt, payload_slice))
            except struct.error:
                continue
            if _looks_like_measurement_values(values[:expected_count]):
                return values
    return []


def _strip_ieee_block_bytes(response: bytes) -> bytes | None:
    data = response.strip()
    if not data:
        return None
    if not data.startswith(b"#"):
        return data
    if len(data) < 3 or not data[1:2].isdigit():
        return None
    digit_count = int(data[1:2])
    if digit_count <= 0:
        return data[2:]
    length_start = 2
    length_end = length_start + digit_count
    if len(data) < length_end:
        return None
    length_bytes = data[length_start:length_end]
    if not length_bytes.isdigit():
        return None
    payload_length = int(length_bytes)
    data_start = length_end
    data_end = data_start + payload_length
    if len(data) < data_end:
        return None
    return data[data_start:data_end]


def _looks_like_measurement_values(values: list[float]) -> bool:
    if not values:
        return False
    finite_values = [value for value in values if math.isfinite(value)]
    if len(finite_values) != len(values):
        return False
    huge_count = sum(1 for value in values if abs(value) > 1e12)
    return huge_count <= max(1, len(values) // 20)


def _split_number_tokens(payload: str) -> Iterable[str]:
    normalized = payload.replace("\r", ",").replace("\n", ",").replace(";", ",")
    for token in normalized.split(","):
        token = token.strip()
        if token:
            yield token
