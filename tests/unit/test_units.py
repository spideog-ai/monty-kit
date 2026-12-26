from pathlib import Path

UNITS = Path(__file__).resolve().parents[2] / "install" / "systemd"


def test_worker_unit_starts_in_a_directory_lgpio_can_write_to() -> None:
    unit = (UNITS / "monty-hw.service").read_text().splitlines()
    assert "StateDirectory=monty" in unit
    assert "WorkingDirectory=/var/lib/monty" in unit
