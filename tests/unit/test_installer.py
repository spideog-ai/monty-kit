import hashlib
import os
import shutil
import stat
import subprocess
import sys
import tarfile
import tomllib
from pathlib import Path

import pytest

INSTALL = Path(__file__).resolve().parents[2] / "install"

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")

UV_SHIM = """#!/bin/sh
echo "uv $*" >> "$SHIM_LOG"
if [ "$1" = venv ]; then
  for last; do :; done
  mkdir -p "$last/bin"
  printf '#!/bin/sh\nexec "%s" "$@"\n' "$SHIM_PYTHON" > "$last/bin/python"
  chmod +x "$last/bin/python"
fi
"""

CREDS_SHIM = """#!/bin/sh
echo "systemd-creds $*" >> "$SHIM_LOG"
for last; do :; done
for argument; do
  case "$argument" in --name=* | encrypt) ;; *) source=${source:-$argument} ;; esac
done
cp "$source" "$last"
"""


def run(
    script: str, *arguments: str, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(INSTALL / script), *arguments],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )


@pytest.fixture
def shims(tmp_path: Path) -> dict[str, str]:
    bin_dir = tmp_path / "shims"
    bin_dir.mkdir()
    for name, text in (("uv", UV_SHIM), ("systemd-creds", CREDS_SHIM)):
        shim = bin_dir / name
        shim.write_text(text)
        shim.chmod(0o755)
    return {
        **os.environ,
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "SHIM_LOG": str(tmp_path / "shim.log"),
        "SHIM_PYTHON": sys.executable,
    }


def make_release(directory: Path, sums_digest: str | None = None) -> Path:
    content = directory / "content"
    (content / "systemd").mkdir(parents=True, exist_ok=True)
    (content / "monty_kit-0.0.0-py3-none-any.whl").write_bytes(b"wheel")
    (content / "requirements.txt").write_text("pkg==1 \\\n    --hash=sha256:00\n")
    for service in ("monty-hw", "monty-fleet"):
        (content / "systemd" / f"{service}.service").write_text(
            f"# from the tarball: {service}\n"
        )
    tarball = directory / "monty-kit-0.0.0.tar.gz"
    with tarfile.open(tarball, "w:gz") as archive:
        for item in sorted(content.iterdir()):
            archive.add(item, arcname=item.name)
    digest = sums_digest or hashlib.sha256(tarball.read_bytes()).hexdigest()
    (directory / "SHA256SUMS").write_text(f"{digest}  {tarball.name}\n")
    return tarball


def stage_install(
    tmp_path: Path, shims: dict[str, str], role: str
) -> tuple[subprocess.CompletedProcess[str], Path]:
    root = tmp_path / "root"
    tarball = make_release(tmp_path)
    result = run(
        "install.sh",
        "--role",
        role,
        "--tarball",
        str(tarball),
        "--root",
        str(root),
        "--hostname",
        "test.local",
        env=shims,
    )
    return result, root


def tree(root: Path) -> list[str]:
    return sorted(str(path.relative_to(root)) for path in root.rglob("*"))


@pytest.mark.parametrize(
    ("role", "service", "credential", "venv_flag"),
    [
        ("worker", "monty-hw", None, "--system-site-packages"),
        ("hub", "monty-fleet", "monty-fleet-token", None),
    ],
)
def test_install_dry_run_lists_actions_and_writes_nothing(
    tmp_path: Path,
    role: str,
    service: str,
    credential: str | None,
    venv_flag: str | None,
) -> None:
    root = tmp_path / "root"
    result = run("install.sh", "--role", role, "--dry-run", "--root", str(root))
    assert result.returncode == 0, result.stderr
    assert not root.exists()
    out = result.stdout
    assert f"systemctl enable {service}.service" in out
    assert "would write /etc/monty/monty.toml" in out
    assert "token_file" in out or "mcp_token_file" in out
    assert ("with systemd-creds" in out) is (credential is not None)
    venv_line = next(line for line in out.splitlines() if " uv venv " in line)
    assert "--allow-existing" in venv_line
    assert ("--system-site-packages" in venv_line) is (venv_flag is not None)
    assert "--require-hashes" in out
    assert "--reinstall-package monty-kit" in out


def test_install_requires_a_role() -> None:
    result = run("install.sh", "--dry-run")
    assert result.returncode != 0
    assert "--role must be hub or worker" in result.stderr


def test_worker_config_has_token_file_and_no_shadowing_credential(
    tmp_path: Path, shims: dict[str, str]
) -> None:
    result, root = stage_install(tmp_path, shims, "worker")
    assert result.returncode == 0, result.stderr
    config = tomllib.loads((root / "etc/monty/monty.toml").read_text())
    token_file = config["hw"]["server"]["token_file"]
    assert token_file == "/var/lib/monty/hw/token"
    token = root / token_file.lstrip("/")
    assert token.read_text().strip()
    assert stat.S_IMODE(token.stat().st_mode) == 0o600
    assert list((root / "etc/monty/creds").iterdir()) == []
    assert (
        "LoadCredential"
        not in (root / "etc/systemd/system/monty-hw.service").read_text()
    )
    assert "systemd-creds" not in Path(shims["SHIM_LOG"]).read_text()


def test_hub_config_has_mcp_token_file_and_matching_credential(
    tmp_path: Path, shims: dict[str, str]
) -> None:
    result, root = stage_install(tmp_path, shims, "hub")
    assert result.returncode == 0, result.stderr
    config = tomllib.loads((root / "etc/monty/monty.toml").read_text())
    token_file = config["fleet"]["mcp_token_file"]
    token = root / token_file.lstrip("/")
    credential = root / "etc/monty/creds/monty-fleet-token.cred"
    assert token.read_text() == credential.read_text()
    assert (root / "var/lib/monty/pairing").is_dir()


@pytest.mark.parametrize("role", ["worker", "hub"])
def test_units_come_from_the_tarball(
    tmp_path: Path, shims: dict[str, str], role: str
) -> None:
    result, root = stage_install(tmp_path, shims, role)
    assert result.returncode == 0, result.stderr
    service = "monty-hw" if role == "worker" else "monty-fleet"
    unit = (root / f"etc/systemd/system/{service}.service").read_text()
    assert unit == f"# from the tarball: {service}\n"


def test_rerun_keeps_state_and_succeeds(tmp_path: Path, shims: dict[str, str]) -> None:
    first, root = stage_install(tmp_path, shims, "hub")
    assert first.returncode == 0, first.stderr
    token = root / "var/lib/monty/fleet/mcp-token"
    before = token.read_text()
    second, _ = stage_install(tmp_path, shims, "hub")
    assert second.returncode == 0, second.stderr
    assert token.read_text() == before
    assert "keeping existing token file" in second.stdout


def test_service_units_do_not_hard_code_groups() -> None:
    unit = (INSTALL / "systemd/monty-hw.service").read_text()
    assert "SupplementaryGroups" not in unit


def test_requirements_file_has_hashes() -> None:
    text = (INSTALL / "requirements.txt").read_text()
    assert "--hash=sha256:" in text


def test_uninstall_dry_run_names_what_each_mode_removes(tmp_path: Path) -> None:
    root = tmp_path / "root"
    default = run("uninstall.sh", "--dry-run", "--root", str(root))
    assert default.returncode == 0, default.stderr
    assert f"rm -rf {root}/opt/monty" in default.stdout
    assert not any(
        line.startswith("DRY-RUN") and "rm -rf" in line and "/etc/monty" in line
        for line in default.stdout.splitlines()
    )
    assert "userdel" not in default.stdout
    purge = run("uninstall.sh", "--dry-run", "--purge", "--root", str(root))
    assert f"rm -rf {root}/etc/monty {root}/var/lib/monty" in purge.stdout
    assert "userdel monty" in purge.stdout


def test_uninstall_without_purge_keeps_state(
    tmp_path: Path, shims: dict[str, str]
) -> None:
    result, root = stage_install(tmp_path, shims, "worker")
    assert result.returncode == 0, result.stderr
    kept = run("uninstall.sh", "--root", str(root))
    assert kept.returncode == 0, kept.stderr
    assert not (root / "opt/monty").exists()
    assert not (root / "usr/local/bin/monty").exists()
    assert not (root / "etc/systemd/system/monty-hw.service").exists()
    assert (root / "etc/monty/monty.toml").is_file()
    assert (root / "var/lib/monty/hw/token").is_file()
    purged = run("uninstall.sh", "--purge", "--root", str(root))
    assert purged.returncode == 0, purged.stderr
    assert not (root / "etc/monty").exists()
    assert not (root / "var/lib/monty").exists()


def test_good_checksum_is_accepted(tmp_path: Path) -> None:
    tarball = make_release(tmp_path)
    result = run(
        "install.sh", "--role", "worker", "--dry-run", "--tarball", str(tarball)
    )
    assert result.returncode == 0, result.stderr
    assert "checksum OK: monty-kit-0.0.0.tar.gz" in result.stdout


def test_bad_checksum_stops_before_any_action(tmp_path: Path) -> None:
    tarball = make_release(tmp_path, "0" * 64)
    result = run(
        "install.sh", "--role", "worker", "--dry-run", "--tarball", str(tarball)
    )
    assert result.returncode != 0
    assert "checksum mismatch" in result.stderr
    assert "DRY-RUN would run" not in result.stdout


WRAPPER_SHIMS = {
    "id": "#!/bin/sh\necho 0\n",
    "setpriv": '#!/bin/sh\necho "setpriv $*" >> "$SHIM_LOG"\nshift 3\n"$@"\n',
    "systemctl": '#!/bin/sh\necho "systemctl $*" >> "$SHIM_LOG"\n',
    "getent": "#!/bin/sh\necho 'someone:x:1000:1000::/home/someone:/bin/sh'\n",
}


def run_wrapper(
    tmp_path: Path, shims: dict[str, str], *arguments: str
) -> tuple[list[str], str]:
    result, root = stage_install(tmp_path, shims, "worker")
    assert result.returncode == 0, result.stderr
    fake_real = tmp_path / "real-monty"
    fake_real.write_text('#!/bin/sh\necho "real $* HOME=$HOME" >> "$SHIM_LOG"\n')
    fake_real.chmod(0o755)
    wrapper = tmp_path / "wrapper"
    wrapper.write_text(
        (root / "usr/local/bin/monty")
        .read_text()
        .replace("/opt/monty/venv/bin/monty", str(fake_real))
    )
    wrapper.chmod(0o755)
    bin_dir = Path(shims["PATH"].split(":")[0])
    for name, text in WRAPPER_SHIMS.items():
        shim = bin_dir / name
        shim.write_text(text)
        shim.chmod(0o755)
    log = Path(shims["SHIM_LOG"])
    log.write_text("")
    environment = {**shims, "SUDO_USER": "someone"}
    result = subprocess.run(
        [str(wrapper), *arguments],
        capture_output=True,
        text=True,
        check=False,
        env=environment,
    )
    assert result.returncode == 0, result.stderr
    return log.read_text().splitlines(), result.stderr


def test_wrapper_restarts_only_after_the_join_subcommand(
    tmp_path: Path, shims: dict[str, str]
) -> None:
    lines, _ = run_wrapper(tmp_path, shims, "--config", "x.toml", "join", "hub", "a")
    assert any(line.startswith("systemctl restart monty-hw") for line in lines)
    assert any(line.startswith("setpriv") for line in lines)


@pytest.mark.parametrize(
    "arguments",
    [("revoke", "join"), ("pair", "--replace", "join"), ("--config", "join", "nodes")],
)
def test_wrapper_does_not_restart_when_join_is_not_the_subcommand(
    tmp_path: Path, shims: dict[str, str], arguments: tuple[str, ...]
) -> None:
    lines, _ = run_wrapper(tmp_path, shims, *arguments)
    assert not any(line.startswith("systemctl") for line in lines)
    assert any(line.startswith("setpriv") for line in lines)


@pytest.mark.parametrize("command", ["doctor", "eval"])
def test_wrapper_runs_read_only_commands_as_the_invoking_user(
    tmp_path: Path, shims: dict[str, str], command: str
) -> None:
    lines, _ = run_wrapper(tmp_path, shims, command)
    assert not any(line.startswith("setpriv") for line in lines)
    assert "real doctor HOME=/home/someone" in lines or command == "eval"
    assert any(line.startswith(f"real {command}") for line in lines)


@pytest.mark.parametrize(
    "arguments",
    [
        ("--conf", "x.toml", "nodes"),
        ("--co", "x.toml", "join", "hub", "a"),
        ("--config=x.toml", "pair"),
        ("somethingnew",),
    ],
)
def test_wrapper_drops_privilege_for_abbreviated_options_and_unknown_commands(
    tmp_path: Path, shims: dict[str, str], arguments: tuple[str, ...]
) -> None:
    lines, _ = run_wrapper(tmp_path, shims, *arguments)
    assert any(line.startswith("setpriv") for line in lines)
    assert not any(
        line.startswith("real") and "HOME=/home/someone" in line for line in lines
    )


def path_without_uv(tmp_path: Path, curl_body: str) -> str:
    bin_dir = tmp_path / "bare"
    bin_dir.mkdir()
    tools = "bash uname mktemp install sha256sum rm tar gzip dirname basename"
    tools += " awk hostname getent"
    for tool in tools.split():
        found = shutil.which(tool)
        if found:
            (bin_dir / tool).symlink_to(found)
    curl = bin_dir / "curl"
    curl.write_text(f"#!/bin/sh\n{curl_body}\n")
    curl.chmod(0o755)
    return str(bin_dir)


def test_uv_download_with_a_wrong_checksum_installs_nothing(tmp_path: Path) -> None:
    fake = 'while [ "$1" != -o ]; do shift; done; echo tampered > "$2"'
    root = tmp_path / "root"
    result = run(
        "install.sh",
        "--role",
        "hub",
        "--tarball",
        str(make_release(tmp_path)),
        "--root",
        str(root),
        env={**os.environ, "PATH": path_without_uv(tmp_path, fake)},
    )
    assert result.returncode != 0
    assert "checksum mismatch for uv-" in result.stderr
    assert not (root / "opt/monty/bin/uv").exists()


def test_installer_uses_the_uv_version_that_ci_pins() -> None:
    workflow = (INSTALL.parent / ".github/workflows/ci.yml").read_text()
    script = (INSTALL / "install.sh").read_text()
    (pinned,) = {
        line.split()[1] for line in workflow.splitlines() if "version: 0." in line
    }
    assert f"UV_VERSION={pinned}\n" in script
