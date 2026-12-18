import struct

import pytest
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import CallToolResult

from monty.core.config import Bme280Config, HwConfig
from monty.hw.bme280 import Bme280, Bme280Error
from monty.hw.server import build_server
from monty.hw.tools import env
from monty.hw.tools.env import EnvTools

ADDRESS = 0x76
CHIP_ID_REGISTER = 0xD0
STATUS_REGISTER = 0xF3
CTRL_HUM_REGISTER = 0xF2
CTRL_MEAS_REGISTER = 0xF4
DATA_REGISTER = 0xF7

TEMPERATURE_CALIBRATION = (27504, 26435, -1000)
PRESSURE_CALIBRATION = (36477, -10685, 3024, 2855, 140, -7, 15500, -14600, 6000)
ADC_T = 519888
ADC_P = 415148
EXPECTED_CELSIUS = 25.08247793081682
EXPECTED_PASCAL = 100653.27


def calibration_registers(
    h1: int, h2: int, h3: int, e4: int, e5: int, e6: int, e7: int
) -> dict[int, int]:
    block = struct.pack(
        "<HhhHhhhhhhhh", *TEMPERATURE_CALIBRATION, *PRESSURE_CALIBRATION
    )
    registers = {0x88 + offset: value for offset, value in enumerate(block)}
    registers[0xA0] = 0
    registers[0xA1] = h1
    low_h2, high_h2 = struct.pack("<h", h2)
    registers.update(
        {0xE1: low_h2, 0xE2: high_h2, 0xE3: h3, 0xE4: e4, 0xE5: e5, 0xE6: e6, 0xE7: e7}
    )
    return registers


def data_registers(adc_p: int, adc_t: int, adc_h: int) -> dict[int, int]:
    frame = [
        adc_p >> 12,
        (adc_p >> 4) & 0xFF,
        (adc_p & 0xF) << 4,
        adc_t >> 12,
        (adc_t >> 4) & 0xFF,
        (adc_t & 0xF) << 4,
        adc_h >> 8,
        adc_h & 0xFF,
    ]
    return {DATA_REGISTER + offset: value for offset, value in enumerate(frame)}


H_POSITIVE = calibration_registers(
    h1=75, h2=360, h3=0, e4=0x13, e5=0x28, e6=0x03, e7=30
)
H_SIGNED = calibration_registers(
    h1=75, h2=360, h3=40, e4=0x13, e5=0xE8, e6=0xFC, e7=0xE2
)


class FakeBus:
    def __init__(
        self,
        registers: dict[int, int],
        busy_polls: int = 0,
        chip_id: int = 0x60,
    ) -> None:
        self.registers = {CHIP_ID_REGISTER: chip_id, **registers}
        self.busy_polls = busy_polls
        self.measured = False
        self.writes: list[tuple[int, int, int]] = []
        self.byte_reads: list[tuple[int, int]] = []
        self.block_reads: list[tuple[int, int, int]] = []

    def read_byte_data(self, i2c_addr: int, register: int) -> int:
        self.byte_reads.append((i2c_addr, register))
        if register == STATUS_REGISTER:
            if self.measured and self.busy_polls > 0:
                self.busy_polls -= 1
                return 0x08
            return 0x00
        return self._read(i2c_addr, register)

    def read_i2c_block_data(
        self, i2c_addr: int, register: int, length: int
    ) -> list[int]:
        self.block_reads.append((i2c_addr, register, length))
        return [self._read(i2c_addr, register + offset) for offset in range(length)]

    def write_byte_data(self, i2c_addr: int, register: int, value: int) -> None:
        self.writes.append((i2c_addr, register, value))
        if register == CTRL_MEAS_REGISTER and value & 0b11 == 0b01:
            self.measured = True

    def _read(self, i2c_addr: int, register: int) -> int:
        assert i2c_addr == ADDRESS
        if register not in self.registers:
            raise OSError(f"no register {register:#x}")
        return self.registers[register]


def sensor(bus: FakeBus, sleeps: list[float] | None = None) -> Bme280:
    record = sleeps if sleeps is not None else []
    return Bme280(bus, ADDRESS, sleep=record.append)


def datasheet_bus(
    humidity: dict[int, int] = H_POSITIVE, adc_h: int = 30000, busy_polls: int = 0
) -> FakeBus:
    return FakeBus(
        {**humidity, **data_registers(ADC_P, ADC_T, adc_h)}, busy_polls=busy_polls
    )


def test_temperature_matches_datasheet_worked_example() -> None:
    reading = sensor(datasheet_bus()).read()
    assert reading.temperature_c == pytest.approx(25.08, abs=0.01)
    assert reading.temperature_c == pytest.approx(EXPECTED_CELSIUS, abs=1e-9)


def test_pressure_matches_datasheet_worked_example() -> None:
    reading = sensor(datasheet_bus()).read()
    assert reading.pressure_pa == pytest.approx(EXPECTED_PASCAL, abs=0.5)


def test_humidity_with_unsigned_terms_matches_hand_computation() -> None:
    reading = sensor(datasheet_bus(H_POSITIVE, 30000)).read()
    assert reading.humidity_percent == pytest.approx(55.05324268436715, abs=1e-6)


def test_humidity_with_signed_terms_matches_hand_computation() -> None:
    reading = sensor(datasheet_bus(H_SIGNED, 32000)).read()
    assert reading.humidity_percent == pytest.approx(64.75515388018759, abs=1e-6)


def test_humidity_above_range_clamps_to_100() -> None:
    assert sensor(datasheet_bus(H_POSITIVE, 60000)).read().humidity_percent == 100.0


def test_humidity_below_range_clamps_to_0() -> None:
    assert sensor(datasheet_bus(H_POSITIVE, 5000)).read().humidity_percent == 0.0


def test_forced_measurement_writes_humidity_oversampling_before_control() -> None:
    bus = datasheet_bus()
    sensor(bus).read()
    assert bus.writes == [
        (ADDRESS, CTRL_HUM_REGISTER, 0x01),
        (ADDRESS, CTRL_MEAS_REGISTER, 0x25),
    ]


def test_registers_are_read_from_the_datasheet_addresses() -> None:
    bus = datasheet_bus()
    sensor(bus).read()
    assert (ADDRESS, CHIP_ID_REGISTER) in bus.byte_reads
    assert (ADDRESS, 0x88, 26) in bus.block_reads
    assert (ADDRESS, 0xE1, 7) in bus.block_reads
    assert (ADDRESS, DATA_REGISTER, 8) in bus.block_reads


def test_waits_while_the_chip_reports_measuring() -> None:
    bus = datasheet_bus(busy_polls=3)
    sleeps: list[float] = []
    reading = sensor(bus, sleeps).read()
    assert len(sleeps) == 3
    assert reading.temperature_c == pytest.approx(EXPECTED_CELSIUS, abs=1e-9)


def test_gives_up_when_the_chip_never_finishes() -> None:
    with pytest.raises(Bme280Error, match="measurement"):
        sensor(datasheet_bus(busy_polls=10_000)).read()


@pytest.mark.parametrize("chip_id", [0x00, 0x56, 0x58, 0x61, 0xFF])
def test_wrong_chip_id_is_rejected_before_any_write(chip_id: int) -> None:
    bus = FakeBus({}, chip_id=chip_id)
    with pytest.raises(Bme280Error, match=f"{chip_id:#04x}"):
        sensor(bus).read()
    assert bus.writes == []
    assert bus.block_reads == []


class Rig:
    def __init__(self, bus: FakeBus) -> None:
        self.bus = bus
        self.tools = EnvTools(lambda: bus, Bme280Config(bus=1, address=ADDRESS))


def test_read_env_returns_all_three_fields() -> None:
    reading = Rig(datasheet_bus()).tools.read_env()
    assert reading.temperature_c == pytest.approx(EXPECTED_CELSIUS, abs=1e-9)
    assert reading.pressure_hpa == pytest.approx(EXPECTED_PASCAL / 100, abs=0.005)
    assert reading.humidity_percent == pytest.approx(55.05324268436715, abs=1e-6)


def test_read_env_turns_wrong_chip_id_into_tool_error() -> None:
    with pytest.raises(ToolError, match="0x58"):
        Rig(FakeBus({}, chip_id=0x58)).tools.read_env()


def test_read_env_turns_bus_errors_into_tool_error() -> None:
    with pytest.raises(ToolError, match="i2c"):
        Rig(FakeBus({}, chip_id=0x60)).tools.read_env()


def test_read_env_turns_a_failing_bus_open_into_tool_error() -> None:
    def broken() -> FakeBus:
        raise OSError("no such device")

    tools = EnvTools(broken, Bme280Config(bus=1, address=ADDRESS))
    with pytest.raises(ToolError, match="no such device"):
        tools.read_env()


def test_read_env_opens_the_bus_once() -> None:
    opened: list[int] = []

    def factory() -> FakeBus:
        opened.append(1)
        return datasheet_bus()

    tools = EnvTools(factory, Bme280Config(bus=1, address=ADDRESS))
    tools.read_env()
    tools.read_env()
    assert opened == [1]


@pytest.mark.anyio
async def test_server_lists_read_env_when_configured() -> None:
    server = build_server(HwConfig(bme280=Bme280Config(bus=1, address=0x77)))
    assert "read_env" in {tool.name for tool in await server.list_tools()}


@pytest.mark.anyio
async def test_server_omits_read_env_when_not_configured() -> None:
    names = {tool.name for tool in await build_server(HwConfig()).list_tools()}
    assert "read_env" not in names
    assert "ping" in names


@pytest.mark.anyio
async def test_registered_tool_reads_through_the_injected_bus() -> None:
    server = MCPServer("test")
    env.register(server, Bme280Config(bus=1, address=ADDRESS), lambda: datasheet_bus())
    result = await server.call_tool("read_env", {})
    assert isinstance(result, CallToolResult)
    assert result.structured_content is not None
    assert result.structured_content["temperature_c"] == pytest.approx(
        EXPECTED_CELSIUS, abs=1e-9
    )
