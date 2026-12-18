import pytest

from monty.hw.server import build_server


@pytest.mark.anyio
async def test_build_server_exposes_gpio_tools() -> None:
    names = {tool.name for tool in await build_server().list_tools()}
    assert {"set_output", "read_input", "pulse"} <= names
