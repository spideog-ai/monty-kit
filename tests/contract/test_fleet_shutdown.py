import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

from monty.core.certs import generate_self_signed
from tls_support import free_port

START_DEADLINE = 15.0
EXIT_DEADLINE = 8.0
ENTRY = "from monty.fleet.service import main; main()"


def accepts(port: int) -> bool:
    with socket.socket() as probe:
        probe.settimeout(0.2)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def test_sigterm_stops_the_service_cleanly(tmp_path: Path) -> None:
    cert, key = tmp_path / "hub.pem", tmp_path / "hub.key"
    generate_self_signed(cert, key, "127.0.0.1")
    token = tmp_path / "token"
    token.write_text("fleet-token-0123456789\n")
    pairing_port, mcp_port = free_port(), free_port()
    config = tmp_path / "monty.toml"
    config.write_text(
        "[fleet]\n"
        'host = "127.0.0.1"\n'
        f"port = {pairing_port}\n"
        f"mcp_port = {mcp_port}\n"
        f'cert_file = "{cert}"\n'
        f'key_file = "{key}"\n'
        f'mcp_token_file = "{token}"\n'
        f'pairing_dir = "{tmp_path / "pairing"}"\n'
        f'registry_file = "{tmp_path / "workers.json"}"\n'
    )
    process = subprocess.Popen(
        [sys.executable, "-c", ENTRY, "--config", str(config)],
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        deadline = time.monotonic() + START_DEADLINE
        while not (accepts(pairing_port) and accepts(mcp_port)):
            assert process.poll() is None
            assert time.monotonic() < deadline
            time.sleep(0.05)
        process.send_signal(signal.SIGTERM)
        _, stderr = process.communicate(timeout=EXIT_DEADLINE)
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
    assert process.returncode == 0
    assert "Traceback" not in stderr
    assert "ERROR" not in stderr
