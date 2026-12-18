import hashlib
import os
import re
import stat
from datetime import timedelta
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from monty.core.certs import fingerprint_sha256, generate_self_signed


@pytest.fixture
def pair(tmp_path: Path) -> tuple[Path, Path]:
    cert_path = tmp_path / "cert.pem"
    key_path = tmp_path / "key.pem"
    generate_self_signed(cert_path, key_path, "worker-1.local")
    return cert_path, key_path


def test_key_is_ec_p256(pair: tuple[Path, Path]) -> None:
    key = serialization.load_pem_private_key(pair[1].read_bytes(), password=None)
    assert isinstance(key, ec.EllipticCurvePrivateKey)
    assert isinstance(key.curve, ec.SECP256R1)


def test_cert_is_valid_for_ten_years_from_now(pair: tuple[Path, Path]) -> None:
    cert = x509.load_pem_x509_certificate(pair[0].read_bytes())
    lifetime = cert.not_valid_after_utc - cert.not_valid_before_utc
    assert timedelta(days=3650) <= lifetime <= timedelta(days=3652)


def test_cert_is_self_signed_and_matches_key(pair: tuple[Path, Path]) -> None:
    cert = x509.load_pem_x509_certificate(pair[0].read_bytes())
    key = serialization.load_pem_private_key(pair[1].read_bytes(), password=None)
    assert cert.issuer == cert.subject
    assert isinstance(key, ec.EllipticCurvePrivateKey)
    assert cert.public_key() == key.public_key()


def test_cert_san_is_the_hostname(pair: tuple[Path, Path]) -> None:
    cert = x509.load_pem_x509_certificate(pair[0].read_bytes())
    san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert san.get_values_for_type(x509.DNSName) == ["worker-1.local"]


def test_ip_hostname_becomes_an_ip_san(tmp_path: Path) -> None:
    generate_self_signed(tmp_path / "c.pem", tmp_path / "k.pem", "192.0.2.10")
    cert = x509.load_pem_x509_certificate((tmp_path / "c.pem").read_bytes())
    san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert [str(ip) for ip in san.get_values_for_type(x509.IPAddress)] == ["192.0.2.10"]
    assert san.get_values_for_type(x509.DNSName) == []


def test_key_file_mode_is_0600(pair: tuple[Path, Path]) -> None:
    assert stat.S_IMODE(pair[1].stat().st_mode) == 0o600


def test_key_is_created_0600_without_a_later_chmod(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    previous_umask = os.umask(0)
    monkeypatch.setattr(os, "fchmod", lambda *_: None)
    monkeypatch.setattr(os, "chmod", lambda *_: None)
    try:
        generate_self_signed(tmp_path / "c.pem", tmp_path / "k.pem", "worker-1.local")
    finally:
        os.umask(previous_umask)
    assert stat.S_IMODE((tmp_path / "k.pem").stat().st_mode) == 0o600


def test_existing_loose_key_file_is_tightened(tmp_path: Path) -> None:
    key_path = tmp_path / "key.pem"
    key_path.write_text("old")
    key_path.chmod(0o644)
    generate_self_signed(tmp_path / "cert.pem", key_path, "worker-1.local")
    assert stat.S_IMODE(key_path.stat().st_mode) == 0o600
    assert b"old" not in key_path.read_bytes()


def test_fingerprint_is_lowercase_hex_sha256_of_the_der(
    pair: tuple[Path, Path],
) -> None:
    pem = pair[0].read_bytes()
    fingerprint = fingerprint_sha256(pem)
    assert re.fullmatch(r"[0-9a-f]{64}", fingerprint)
    der = x509.load_pem_x509_certificate(pem).public_bytes(serialization.Encoding.DER)
    assert fingerprint == hashlib.sha256(der).hexdigest()


def test_fingerprint_differs_between_certs(tmp_path: Path) -> None:
    generate_self_signed(tmp_path / "a.pem", tmp_path / "ak.pem", "worker-1.local")
    generate_self_signed(tmp_path / "b.pem", tmp_path / "bk.pem", "worker-1.local")
    assert fingerprint_sha256((tmp_path / "a.pem").read_bytes()) != fingerprint_sha256(
        (tmp_path / "b.pem").read_bytes()
    )
