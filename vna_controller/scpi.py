"""SCPI helpers for a 3656 series vector network analyzer."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Iterable


VALID_S_PARAMETERS = ("S11", "S21", "S12", "S22")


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

    @property
    def magnitude_db(self) -> list[float]:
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
    trace_name = "CH1_WIN1_LINE1"
    return [
        "*CLS",
        ":SENSe1:SWEep:TYPE LIN",
        f":SENSe1:FREQuency:STARt {format_frequency(config.start_hz)}",
        f":SENSe1:FREQuency:STOP {format_frequency(config.stop_hz)}",
        f":SENSe1:SWEep:POINts {config.points}",
        f":SENSe1:BANDwidth {format_frequency(config.ifbw_hz)}",
        f":SOURce1:POWer {config.power_dbm:.6g}dBm",
        f":CALCulate1:PARameter:DEFine '{trace_name}',{parameter}",
        f":CALCulate1:PARameter:SELect '{trace_name}'",
        ":CALCulate1:FORMat MLOG",
        ":DISPlay:WINDow1:STATe ON",
        f":DISPlay:WINDow1:TRACe1:FEED '{trace_name}'",
    ]


def build_single_sweep_commands() -> list[str]:
    return [
        ":TRIGger:SEQuence:SOURce MANual",
        ":TRIGger:SEQuence:SINGle",
    ]


def linear_frequencies(start_hz: float, stop_hz: float, points: int) -> list[float]:
    if points <= 1:
        return [start_hz]
    step = (stop_hz - start_hz) / (points - 1)
    return [start_hz + (step * index) for index in range(points)]


def parse_sdata(response: str | bytes, config: SweepConfig) -> MeasurementData:
    payload = _strip_ieee_block(response)
    values = _parse_ascii_numbers(payload)
    if len(values) < 2:
        raise ValueError("Instrument returned no SDATA values.")
    if len(values) % 2 != 0:
        values = values[:-1]

    real = values[0::2]
    imag = values[1::2]
    expected_points = min(config.points, len(real), len(imag))
    real = real[:expected_points]
    imag = imag[:expected_points]
    frequencies = linear_frequencies(config.start_hz, config.stop_hz, expected_points)
    return MeasurementData(frequencies, real, imag, config.s_parameter.upper())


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


def _strip_ieee_block(response: str | bytes) -> str:
    if isinstance(response, bytes):
        text = response.decode("ascii", errors="ignore")
    else:
        text = response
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


def _parse_ascii_numbers(payload: str) -> list[float]:
    values: list[float] = []
    for token in _split_number_tokens(payload):
        try:
            values.append(float(token))
        except ValueError:
            continue
    return values


def _split_number_tokens(payload: str) -> Iterable[str]:
    normalized = payload.replace("\r", ",").replace("\n", ",").replace(";", ",")
    for token in normalized.split(","):
        token = token.strip()
        if token:
            yield token
