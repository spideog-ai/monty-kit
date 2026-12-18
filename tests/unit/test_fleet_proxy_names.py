import pytest

from monty.fleet.proxy import exposed_name, split_tool_name


@pytest.mark.parametrize(
    "name", ["ping", "Take_Photo", "a-b", "x" * 64, "A1_b-2", "a_b"]
)
def test_clean_worker_tool_names_are_exposed_with_the_worker_prefix(name: str) -> None:
    assert exposed_name("worker-1", name) == f"worker-1__{name}"


@pytest.mark.parametrize(
    "name", ["", "x__y", "__", "a__", "__a", "bad name", "a.b", "a/b", "é", "x" * 65]
)
def test_unsafe_worker_tool_names_are_dropped(name: str) -> None:
    assert exposed_name("worker-1", name) is None


def test_names_split_on_the_first_double_underscore() -> None:
    assert split_tool_name("worker-1__ping") == ("worker-1", "ping")
    assert split_tool_name("worker-1__a__b") == ("worker-1", "a__b")
    assert split_tool_name("fleet_status") is None
    assert split_tool_name("__ping") is None
