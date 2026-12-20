from pathlib import Path

import pytest

from monty.core.config import AlertsConfig, ConfigError, FleetConfig, load_config


def parse(tmp_path: Path, body: str) -> FleetConfig:
    path = tmp_path / "monty.toml"
    path.write_text(f"[fleet]\n{body}\n")
    return load_config(path).fleet


def test_defaults_match_the_brief() -> None:
    config = FleetConfig()
    assert config.mcp_host == "127.0.0.1"
    assert config.mcp_port == 8766
    assert config.heartbeat_seconds == 15
    assert config.offline_after_seconds == 60
    assert config.call_timeout_seconds == 30
    assert config.mcp_token_file is None


def test_loaded_config_without_a_fleet_table_has_the_same_defaults(
    tmp_path: Path,
) -> None:
    path = tmp_path / "monty.toml"
    path.write_text("")
    assert load_config(path).fleet == FleetConfig()


def test_settings_are_read(tmp_path: Path) -> None:
    config = parse(
        tmp_path,
        'mcp_host = "::1"\nmcp_port = 9000\nmcp_token_file = "/t"\n'
        "heartbeat_seconds = 5\noffline_after_seconds = 15\n"
        "call_timeout_seconds = 2.5",
    )
    assert (config.mcp_host, config.mcp_port, config.mcp_token_file) == (
        "::1",
        9000,
        "/t",
    )
    assert (config.heartbeat_seconds, config.offline_after_seconds) == (5, 15)
    assert config.call_timeout_seconds == 2.5


@pytest.mark.parametrize(
    "host", ["0.0.0.0", "192.0.2.7", "hub.local", "::", "127.0.0.1.evil.example"]
)
def test_non_loopback_mcp_host_is_refused(tmp_path: Path, host: str) -> None:
    with pytest.raises(ConfigError, match="mcp_host"):
        parse(tmp_path, f'mcp_host = "{host}"')


@pytest.mark.parametrize("host", ["127.0.0.1", "127.0.0.2", "::1", "localhost"])
def test_loopback_mcp_hosts_are_accepted(tmp_path: Path, host: str) -> None:
    assert parse(tmp_path, f'mcp_host = "{host}"').mcp_host == host


def test_timings_may_sum_to_exactly_two_minutes(tmp_path: Path) -> None:
    config = parse(tmp_path, "heartbeat_seconds = 30\noffline_after_seconds = 90")
    assert config.heartbeat_seconds + config.offline_after_seconds == 120


@pytest.mark.parametrize(
    "body",
    [
        "heartbeat_seconds = 31\noffline_after_seconds = 90",
        "heartbeat_seconds = 30\noffline_after_seconds = 91",
        "offline_after_seconds = 150",
        "heartbeat_seconds = 121",
    ],
)
def test_timings_over_two_minutes_are_refused(tmp_path: Path, body: str) -> None:
    with pytest.raises(ConfigError, match="120"):
        parse(tmp_path, body)


def test_heartbeat_plus_call_timeout_must_stay_below_the_offline_threshold(
    tmp_path: Path,
) -> None:
    ok = parse(
        tmp_path,
        "heartbeat_seconds = 30\ncall_timeout_seconds = 59\noffline_after_seconds = 90",
    )
    assert ok.call_timeout_seconds == 59
    for body in (
        "heartbeat_seconds = 30\ncall_timeout_seconds = 60\noffline_after_seconds = 90",
        "heartbeat_seconds = 10\ncall_timeout_seconds = 30\noffline_after_seconds = 20",
    ):
        with pytest.raises(ConfigError, match="call_timeout_seconds"):
            parse(tmp_path, body)


@pytest.mark.parametrize(
    "body",
    [
        "heartbeat_seconds = 0",
        "heartbeat_seconds = -1",
        "offline_after_seconds = 0",
        'heartbeat_seconds = "30"',
        "heartbeat_seconds = true",
        "call_timeout_seconds = 0",
        "call_timeout_seconds = nan",
        "mcp_port = 0",
        "mcp_port = 70000",
    ],
)
def test_bad_numbers_are_refused(tmp_path: Path, body: str) -> None:
    with pytest.raises(ConfigError):
        parse(tmp_path, body)


def alerts_config(tmp_path: Path, body: str) -> AlertsConfig:
    path = tmp_path / "monty.toml"
    path.write_text(f"[fleet.alerts]\n{body}\n")
    return load_config(path).fleet.alerts


def test_alert_defaults() -> None:
    assert FleetConfig().alerts == AlertsConfig(hot_celsius=80, cool_margin_celsius=5)


def test_alert_settings_are_read_at_the_edges(tmp_path: Path) -> None:
    low = alerts_config(tmp_path, "hot_celsius = 50\ncool_margin_celsius = 1")
    high = alerts_config(tmp_path, "hot_celsius = 100.0\ncool_margin_celsius = 20")
    assert (low.hot_celsius, low.cool_margin_celsius) == (50, 1)
    assert (high.hot_celsius, high.cool_margin_celsius) == (100, 20)


@pytest.mark.parametrize(
    "body",
    [
        "hot_celsius = 49.9",
        "hot_celsius = 100.1",
        "cool_margin_celsius = 0.5",
        "cool_margin_celsius = 21",
        "hot_celsius = nan",
        "hot_celsius = inf",
        "hot_celsius = true",
        'hot_celsius = "80"',
        'cool_margin_celsius = "5"',
        "unknown = 1",
    ],
)
def test_bad_alert_settings_are_refused(tmp_path: Path, body: str) -> None:
    with pytest.raises(ConfigError, match=r"fleet\.alerts"):
        alerts_config(tmp_path, body)
