from pathlib import Path

import pytest

from monty.core.config import (
    DEFAULT_MAX_ON_SECONDS,
    MAX_CAMERA_DIMENSION,
    MAX_ON_SECONDS_CEILING,
    MIN_CAMERA_DIMENSION,
    Bme280Config,
    CameraConfig,
    ConfigError,
    HwConfig,
    InputPin,
    MontyConfig,
    OutputPin,
    load_config,
)


def load(tmp_path: Path, text: str) -> MontyConfig:
    path = tmp_path / "monty.toml"
    path.write_text(text)
    return load_config(path)


def output_toml(pin: str = "17", body: str = 'name = "lamp"') -> str:
    return f"[hw.outputs.{pin}]\n{body}\n"


def input_toml(pin: str = "27", body: str = 'name = "pir"') -> str:
    return f"[hw.inputs.{pin}]\n{body}\n"


def test_constants() -> None:
    assert DEFAULT_MAX_ON_SECONDS == 60
    assert MAX_ON_SECONDS_CEILING == 3600


def test_full_example(tmp_path: Path) -> None:
    config = load(
        tmp_path,
        '[hw.outputs.17]\nname = "lamp"\nmax_on_seconds = 30\n'
        '[hw.inputs.27]\nname = "pir"\npull_up = false\n',
    )
    assert config.hw.outputs == (OutputPin(pin=17, name="lamp", max_on_seconds=30),)
    assert config.hw.inputs == (InputPin(pin=27, name="pir", pull_up=False),)


def test_empty_file_allows_nothing(tmp_path: Path) -> None:
    config = load(tmp_path, "")
    assert config == MontyConfig()
    assert config.hw == HwConfig()
    assert config.hw.outputs == ()
    assert config.hw.inputs == ()


def test_empty_hw_table_allows_nothing(tmp_path: Path) -> None:
    assert load(tmp_path, "[hw]\n").hw == HwConfig()


def test_accepts_str_path(tmp_path: Path) -> None:
    path = tmp_path / "monty.toml"
    path.write_text(output_toml())
    assert load_config(str(path)).hw.outputs[0].pin == 17


def test_defaults(tmp_path: Path) -> None:
    config = load(tmp_path, output_toml() + input_toml())
    assert config.hw.outputs[0].max_on_seconds == 60
    assert config.hw.inputs[0].pull_up is False


def test_pull_up_true(tmp_path: Path) -> None:
    config = load(tmp_path, input_toml(body='name = "pir"\npull_up = true'))
    assert config.hw.inputs[0].pull_up is True


@pytest.mark.parametrize("pin", [0, 27])
def test_boundary_pins_accepted(tmp_path: Path, pin: int) -> None:
    config = load(tmp_path, output_toml(str(pin)))
    assert config.hw.outputs[0].pin == pin
    config = load(tmp_path, input_toml(str(pin)))
    assert config.hw.inputs[0].pin == pin


@pytest.mark.parametrize(
    "pin", ["28", "-1", "99", "abc", "1.5", "017", "+17", "", "1_7"]
)
def test_bad_pins_rejected(tmp_path: Path, pin: str) -> None:
    key = f'"{pin}"'
    with pytest.raises(ConfigError, match="pin"):
        load(tmp_path, output_toml(key))
    with pytest.raises(ConfigError, match="pin"):
        load(tmp_path, input_toml(key))


def test_pin_error_names_the_pin(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match=r"pin 28 .*0 to 27"):
        load(tmp_path, output_toml("28"))


@pytest.mark.parametrize("seconds", ["1", "60", "3599", "3600", "0.5"])
def test_max_on_seconds_accepted(tmp_path: Path, seconds: str) -> None:
    config = load(
        tmp_path, output_toml(body=f'name = "lamp"\nmax_on_seconds = {seconds}')
    )
    assert config.hw.outputs[0].max_on_seconds == float(seconds)


@pytest.mark.parametrize("seconds", ["0", "-1", "3601", "3600.5", "nan", "inf", "-inf"])
def test_max_on_seconds_out_of_range(tmp_path: Path, seconds: str) -> None:
    with pytest.raises(ConfigError, match="max_on_seconds"):
        load(tmp_path, output_toml(body=f'name = "lamp"\nmax_on_seconds = {seconds}'))


@pytest.mark.parametrize("value", ['"30"', "true", "[30]", "{ a = 1 }"])
def test_max_on_seconds_wrong_type(tmp_path: Path, value: str) -> None:
    with pytest.raises(ConfigError, match="max_on_seconds"):
        load(tmp_path, output_toml(body=f'name = "lamp"\nmax_on_seconds = {value}'))


@pytest.mark.parametrize("value", ['"no"', "0", "1", "[true]"])
def test_pull_up_wrong_type(tmp_path: Path, value: str) -> None:
    with pytest.raises(ConfigError, match="pull_up"):
        load(tmp_path, input_toml(body=f'name = "pir"\npull_up = {value}'))


@pytest.mark.parametrize(
    "body", ["", 'name = ""', "name = 5", "name = true", 'name = ["a"]']
)
def test_bad_names(tmp_path: Path, body: str) -> None:
    with pytest.raises(ConfigError, match="name"):
        load(tmp_path, output_toml(body=body))
    with pytest.raises(ConfigError, match="name"):
        load(tmp_path, input_toml(body=body))


def test_duplicate_names_across_outputs(tmp_path: Path) -> None:
    text = output_toml("17", 'name = "lamp"') + output_toml("18", 'name = "lamp"')
    with pytest.raises(ConfigError, match="lamp"):
        load(tmp_path, text)


def test_duplicate_names_across_inputs(tmp_path: Path) -> None:
    text = input_toml("26", 'name = "pir"') + input_toml("27", 'name = "pir"')
    with pytest.raises(ConfigError, match="pir"):
        load(tmp_path, text)


def test_duplicate_names_between_input_and_output(tmp_path: Path) -> None:
    text = output_toml("17", 'name = "x"') + input_toml("27", 'name = "x"')
    with pytest.raises(ConfigError, match="x"):
        load(tmp_path, text)


def test_pin_cannot_be_input_and_output(tmp_path: Path) -> None:
    text = output_toml("17", 'name = "lamp"') + input_toml("17", 'name = "pir"')
    with pytest.raises(ConfigError, match="pin 17"):
        load(tmp_path, text)


def test_distinct_names_and_pins_accepted(tmp_path: Path) -> None:
    text = output_toml("17", 'name = "lamp"') + output_toml("18", 'name = "fan"')
    config = load(tmp_path, text + input_toml("27"))
    assert [pin.pin for pin in config.hw.outputs] == [17, 18]
    assert [pin.name for pin in config.hw.outputs] == ["lamp", "fan"]


@pytest.mark.parametrize(
    "text",
    [
        "[nope]\n",
        "[hw.nope]\n",
        output_toml(body='name = "lamp"\ncolour = "red"'),
        input_toml(body='name = "pir"\nmax_on_seconds = 5'),
        output_toml(body='name = "lamp"\npull_up = true'),
        'extra = "x"\n',
    ],
)
def test_unknown_keys_rejected(tmp_path: Path, text: str) -> None:
    with pytest.raises(ConfigError, match="unknown"):
        load(tmp_path, text)


@pytest.mark.parametrize(
    "text",
    [
        "hw = 5\n",
        'hw.outputs = "x"\n',
        "hw.inputs = [1]\n",
        '[hw.outputs]\n17 = "lamp"\n',
        "[hw.inputs]\n27 = 3\n",
    ],
)
def test_wrong_table_types(tmp_path: Path, text: str) -> None:
    with pytest.raises(ConfigError):
        load(tmp_path, text)


def test_invalid_toml(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="TOML"):
        load(tmp_path, "[hw.outputs.17\nname = ")


def test_missing_file(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match=r"monty\.toml"):
        load_config(tmp_path / "monty.toml")


def test_directory_instead_of_file(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        load_config(tmp_path)


def test_non_utf8_file(tmp_path: Path) -> None:
    path = tmp_path / "monty.toml"
    path.write_bytes(b"\xff\xfe\x00")
    with pytest.raises(ConfigError):
        load_config(path)


def test_config_error_is_value_error() -> None:
    assert issubclass(ConfigError, ValueError)


def test_frozen() -> None:
    pin = OutputPin(pin=1, name="a", max_on_seconds=1)
    with pytest.raises(AttributeError):
        pin.pin = 2  # pyright: ignore[reportAttributeAccessIssue]
    with pytest.raises(AttributeError):
        MontyConfig().hw = HwConfig()  # pyright: ignore[reportAttributeAccessIssue]


def test_bme280_defaults_to_absent(tmp_path: Path) -> None:
    assert load(tmp_path, "[hw]\n").hw.bme280 is None


def test_bme280_parses_bus_and_address(tmp_path: Path) -> None:
    config = load(tmp_path, "[hw.bme280]\nbus = 3\naddress = 0x77\n")
    assert config.hw.bme280 == Bme280Config(bus=3, address=0x77)


def test_bme280_table_alone_uses_defaults(tmp_path: Path) -> None:
    config = load(tmp_path, "[hw.bme280]\n")
    assert config.hw.bme280 == Bme280Config(bus=1, address=0x76)


@pytest.mark.parametrize("address", [118, 119])
def test_bme280_accepts_both_addresses(tmp_path: Path, address: int) -> None:
    config = load(tmp_path, f"[hw.bme280]\naddress = {address}\n")
    assert config.hw.bme280 == Bme280Config(bus=1, address=address)


@pytest.mark.parametrize("address", ["0x75", "0x78", "0", "-118", "0x1000"])
def test_bme280_address_limited_to_two_values(tmp_path: Path, address: str) -> None:
    with pytest.raises(ConfigError, match="address"):
        load(tmp_path, f"[hw.bme280]\naddress = {address}\n")


@pytest.mark.parametrize("value", ['"0x76"', "true", "118.0", "[118]"])
def test_bme280_address_wrong_type(tmp_path: Path, value: str) -> None:
    with pytest.raises(ConfigError, match="address"):
        load(tmp_path, f"[hw.bme280]\naddress = {value}\n")


@pytest.mark.parametrize("value", ['"1"', "true", "1.0", "-1", "[1]"])
def test_bme280_bus_rejected(tmp_path: Path, value: str) -> None:
    with pytest.raises(ConfigError, match="bus"):
        load(tmp_path, f"[hw.bme280]\nbus = {value}\n")


def test_bme280_unknown_key_rejected(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="unknown key 'speed'"):
        load(tmp_path, "[hw.bme280]\nspeed = 1\n")


def test_bme280_must_be_a_table(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match=r"hw\.bme280"):
        load(tmp_path, "[hw]\nbme280 = 1\n")


def test_camera_defaults_to_absent(tmp_path: Path) -> None:
    assert load(tmp_path, "[hw]\n").hw.camera is None


def test_camera_table_alone_uses_defaults(tmp_path: Path) -> None:
    assert load(tmp_path, "[hw.camera]\n").hw.camera == CameraConfig(
        width=1280, height=720
    )


def test_camera_parses_size(tmp_path: Path) -> None:
    config = load(tmp_path, "[hw.camera]\nwidth = 640\nheight = 480\n")
    assert config.hw.camera == CameraConfig(width=640, height=480)


def test_camera_accepts_bounds(tmp_path: Path) -> None:
    config = load(
        tmp_path,
        f"[hw.camera]\nwidth = {MIN_CAMERA_DIMENSION}\n"
        f"height = {MAX_CAMERA_DIMENSION}\n",
    )
    assert config.hw.camera == CameraConfig(
        width=MIN_CAMERA_DIMENSION, height=MAX_CAMERA_DIMENSION
    )


@pytest.mark.parametrize("key", ["width", "height"])
@pytest.mark.parametrize(
    "value", ["0", "63", "1281", "-5", "1000000", "true", "1.5", '"640"', "[640]"]
)
def test_camera_size_rejected(tmp_path: Path, key: str, value: str) -> None:
    with pytest.raises(ConfigError, match=key):
        load(tmp_path, f"[hw.camera]\n{key} = {value}\n")


def test_camera_unknown_key_rejected(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="unknown key 'fps'"):
        load(tmp_path, "[hw.camera]\nfps = 30\n")


def test_camera_must_be_a_table(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match=r"hw\.camera"):
        load(tmp_path, "[hw]\ncamera = 1\n")


def test_server_section_defaults() -> None:
    server = HwConfig().server
    assert (server.host, server.port) == ("0.0.0.0", 8765)
    assert server.cert_file is None
    assert server.key_file is None
    assert server.token_file is None


def test_server_section_is_parsed(tmp_path: Path) -> None:
    config = load(
        tmp_path,
        '[hw.server]\nhost = "192.0.2.5"\nport = 9000\n'
        'cert_file = "/c.pem"\nkey_file = "/k.pem"\ntoken_file = "/t"\n',
    )
    server = config.hw.server
    assert server.host == "192.0.2.5"
    assert server.port == 9000
    assert server.cert_file == "/c.pem"
    assert server.key_file == "/k.pem"
    assert server.token_file == "/t"


@pytest.mark.parametrize(
    "body",
    [
        "port = 0",
        "port = 70000",
        "port = true",
        'port = "80"',
        "host = 5",
        'host = ""',
        "cert_file = 5",
        'key_file = ""',
        "token_file = false",
        "bogus = 1",
    ],
)
def test_bad_server_section_is_rejected(tmp_path: Path, body: str) -> None:
    with pytest.raises(ConfigError):
        load(tmp_path, f"[hw.server]\n{body}\n")
