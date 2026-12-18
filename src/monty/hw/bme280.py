"""Bosch BME280 driver: forced-mode readings with the datasheet double formulas."""

import struct
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

CHIP_ID = 0x60
CHIP_ID_REGISTER = 0xD0
CTRL_HUM_REGISTER = 0xF2
STATUS_REGISTER = 0xF3
CTRL_MEAS_REGISTER = 0xF4
DATA_REGISTER = 0xF7
DATA_LENGTH = 8
CALIBRATION_REGISTER = 0x88
CALIBRATION_LENGTH = 26
HUMIDITY_CALIBRATION_REGISTER = 0xE1
HUMIDITY_CALIBRATION_LENGTH = 7
HUMIDITY_OVERSAMPLING_X1 = 0x01
FORCED_X1_CONTROL = 0x25
MEASURING_BIT = 0x08
POLL_INTERVAL_SECONDS = 0.002
MAX_POLLS = 50


class Bme280Error(Exception):
    pass


class I2cBus(Protocol):
    def read_byte_data(self, i2c_addr: int, register: int) -> int: ...
    def read_i2c_block_data(
        self, i2c_addr: int, register: int, length: int
    ) -> list[int]: ...
    def write_byte_data(self, i2c_addr: int, register: int, value: int) -> None: ...


@dataclass(frozen=True)
class Bme280Reading:
    temperature_c: float
    pressure_pa: float
    humidity_percent: float


@dataclass(frozen=True)
class _Calibration:
    t1: int
    t2: int
    t3: int
    p: tuple[int, int, int, int, int, int, int, int, int]
    h1: int
    h2: int
    h3: int
    h4: int
    h5: int
    h6: int


def open_smbus(bus_number: int) -> I2cBus:
    from smbus2 import SMBus

    return SMBus(bus_number)


def _signed_byte(value: int) -> int:
    return value - 256 if value > 127 else value


def _parse_calibration(main: list[int], humidity: list[int]) -> _Calibration:
    t1, t2, t3, *p = struct.unpack("<HhhHhhhhhhhh", bytes(main[:24]))
    h2 = struct.unpack("<h", bytes(humidity[0:2]))[0]
    return _Calibration(
        t1=t1,
        t2=t2,
        t3=t3,
        p=(p[0], p[1], p[2], p[3], p[4], p[5], p[6], p[7], p[8]),
        h1=main[25],
        h2=h2,
        h3=humidity[2],
        h4=(_signed_byte(humidity[3]) << 4) | (humidity[4] & 0x0F),
        h5=(_signed_byte(humidity[5]) << 4) | (humidity[4] >> 4),
        h6=_signed_byte(humidity[6]),
    )


def _compensate_temperature(calibration: _Calibration, adc_t: int) -> float:
    first = (adc_t / 16384.0 - calibration.t1 / 1024.0) * calibration.t2
    second = (
        (adc_t / 131072.0 - calibration.t1 / 8192.0)
        * (adc_t / 131072.0 - calibration.t1 / 8192.0)
        * calibration.t3
    )
    return first + second


def _compensate_pressure(calibration: _Calibration, adc_p: int, t_fine: float) -> float:
    p1, p2, p3, p4, p5, p6, p7, p8, p9 = calibration.p
    first = t_fine / 2.0 - 64000.0
    second = first * first * p6 / 32768.0
    second = second + first * p5 * 2.0
    second = second / 4.0 + p4 * 65536.0
    first = (p3 * first * first / 524288.0 + p2 * first) / 524288.0
    first = (1.0 + first / 32768.0) * p1
    if first == 0.0:
        raise Bme280Error("pressure calibration is invalid")
    pressure = 1048576.0 - adc_p
    pressure = (pressure - second / 4096.0) * 6250.0 / first
    first = p9 * pressure * pressure / 2147483648.0
    second = pressure * p8 / 32768.0
    return pressure + (first + second + p7) / 16.0


def _compensate_humidity(calibration: _Calibration, adc_h: int, t_fine: float) -> float:
    offset = t_fine - 76800.0
    humidity = adc_h - (calibration.h4 * 64.0 + calibration.h5 / 16384.0 * offset)
    humidity *= (
        calibration.h2
        / 65536.0
        * (
            1.0
            + calibration.h6
            / 67108864.0
            * offset
            * (1.0 + calibration.h3 / 67108864.0 * offset)
        )
    )
    humidity *= 1.0 - calibration.h1 * humidity / 524288.0
    return min(100.0, max(0.0, humidity))


class Bme280:
    def __init__(
        self,
        bus: I2cBus,
        address: int,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._bus = bus
        self._address = address
        self._sleep = sleep

    def read(self) -> Bme280Reading:
        chip_id = self._bus.read_byte_data(self._address, CHIP_ID_REGISTER)
        if chip_id != CHIP_ID:
            raise Bme280Error(
                f"chip id {chip_id:#04x} at {self._address:#04x} is not a BME280 "
                f"({CHIP_ID:#04x})"
            )
        calibration = _parse_calibration(
            self._bus.read_i2c_block_data(
                self._address, CALIBRATION_REGISTER, CALIBRATION_LENGTH
            ),
            self._bus.read_i2c_block_data(
                self._address,
                HUMIDITY_CALIBRATION_REGISTER,
                HUMIDITY_CALIBRATION_LENGTH,
            ),
        )
        self._trigger_forced_measurement()
        data = self._bus.read_i2c_block_data(self._address, DATA_REGISTER, DATA_LENGTH)
        adc_p = (data[0] << 12) | (data[1] << 4) | (data[2] >> 4)
        adc_t = (data[3] << 12) | (data[4] << 4) | (data[5] >> 4)
        adc_h = (data[6] << 8) | data[7]
        t_fine = _compensate_temperature(calibration, adc_t)
        return Bme280Reading(
            temperature_c=t_fine / 5120.0,
            pressure_pa=_compensate_pressure(calibration, adc_p, t_fine),
            humidity_percent=_compensate_humidity(calibration, adc_h, t_fine),
        )

    def _trigger_forced_measurement(self) -> None:
        self._bus.write_byte_data(
            self._address, CTRL_HUM_REGISTER, HUMIDITY_OVERSAMPLING_X1
        )
        self._bus.write_byte_data(self._address, CTRL_MEAS_REGISTER, FORCED_X1_CONTROL)
        for _ in range(MAX_POLLS):
            status = self._bus.read_byte_data(self._address, STATUS_REGISTER)
            if not status & MEASURING_BIT:
                return
            self._sleep(POLL_INTERVAL_SECONDS)
        raise Bme280Error("measurement did not finish in time")
