"""Environment sensor tool for the hardware worker."""

from collections.abc import Callable

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel

from monty.core.config import Bme280Config
from monty.hw.bme280 import Bme280, Bme280Error, I2cBus, open_smbus

PASCALS_PER_HECTOPASCAL = 100.0


class EnvReading(BaseModel):
    temperature_c: float
    pressure_hpa: float
    humidity_percent: float


class EnvTools:
    def __init__(self, open_bus: Callable[[], I2cBus], config: Bme280Config) -> None:
        self._open_bus = open_bus
        self._config = config
        self._sensor: Bme280 | None = None

    def read_env(self) -> EnvReading:
        try:
            if self._sensor is None:
                self._sensor = Bme280(self._open_bus(), self._config.address)
            reading = self._sensor.read()
        except Bme280Error as error:
            raise ToolError(str(error)) from error
        except OSError as error:
            raise ToolError(f"i2c bus {self._config.bus} failed: {error}") from error
        return EnvReading(
            temperature_c=reading.temperature_c,
            pressure_hpa=reading.pressure_pa / PASCALS_PER_HECTOPASCAL,
            humidity_percent=reading.humidity_percent,
        )


def register(
    server: MCPServer,
    config: Bme280Config,
    open_bus: Callable[[], I2cBus] | None = None,
) -> None:
    tools = EnvTools(open_bus or (lambda: open_smbus(config.bus)), config)

    def read_env() -> EnvReading:
        """Read temperature, pressure and humidity from the BME280 sensor."""
        return tools.read_env()

    server.add_tool(read_env)
