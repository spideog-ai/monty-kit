import sys
from pathlib import Path

from monty.core.certs import generate_self_signed
from monty.core.tokens import generate_token

STATE_DIR = Path("/var/lib/monty")


def write_token_once(path: Path) -> None:
    if not path.exists():
        path.write_text(generate_token() + "\n", encoding="ascii")
        path.chmod(0o600)


def bootstrap(role: str, name: str, state_dir: Path = STATE_DIR) -> None:
    tls_dir = state_dir / "tls"
    tls_dir.mkdir(parents=True, exist_ok=True)
    cert, key = tls_dir / "cert.pem", tls_dir / "key.pem"
    if not cert.exists() or not key.exists():
        generate_self_signed(cert, key, f"{name}.local")
    if role == "hub":
        (state_dir / "pairing").mkdir(exist_ok=True)
        (state_dir / "fleet").mkdir(exist_ok=True)
        write_token_once(state_dir / "fleet-mcp-token")
        write_token_once(state_dir / "hooks-token")


def main() -> None:
    role, name = sys.argv[1], sys.argv[2]
    bootstrap(role, name)


if __name__ == "__main__":
    main()
