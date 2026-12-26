import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")


def run(*command: str, cwd: Path = ROOT) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, cwd=cwd, capture_output=True, text=True, check=False)


@pytest.mark.parametrize(
    ("tag", "version", "accepted"),
    [
        ("v0.1.0-rc1", "0.1.0rc1", True),
        ("v0.1.0", "0.1.0", True),
        ("v0.1.0", "0.1.0rc1", False),
        ("v0.1.0-rc2", "0.1.0rc1", False),
        ("0.1.0", "0.1.0", False),
        ("v0.1.0-beta", "0.1.0", False),
        ("", "0.1.0", False),
    ],
)
def test_release_tag_must_match_the_version(
    tmp_path: Path, tag: str, version: str, accepted: bool
) -> None:
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text(f'[project]\nversion = "{version}"\n')
    result = run(
        "bash", str(ROOT / "scripts/check-release-tag.sh"), tag, str(pyproject)
    )
    assert (result.returncode == 0) is accepted, result.stderr


@pytest.mark.skipif(shutil.which("uv") is None, reason="needs uv")
def test_release_assets_verify_and_install(tmp_path: Path) -> None:
    built = run("bash", str(ROOT / "scripts/build-installer-tarball.sh"), str(tmp_path))
    assert built.returncode == 0, built.stderr
    listed = {
        line.split()[1].lstrip("*")
        for line in (tmp_path / "SHA256SUMS").read_text().splitlines()
    }
    assets = {p.name for p in tmp_path.iterdir() if not p.name.startswith(".")}
    assert listed == assets - {"SHA256SUMS"}
    assert {"install.sh", "uninstall.sh"} <= listed
    checked = run("sha256sum", "-c", "SHA256SUMS", cwd=tmp_path)
    assert checked.returncode == 0, checked.stdout
    (tarball,) = tmp_path.glob("*.tar.gz")
    for role in ("hub", "worker"):
        dry = run(
            "bash",
            "install.sh",
            "--role",
            role,
            "--tarball",
            tarball.name,
            "--dry-run",
            cwd=tmp_path,
        )
        assert dry.returncode == 0, dry.stderr
        assert f"checksum OK: {tarball.name}" in dry.stdout
