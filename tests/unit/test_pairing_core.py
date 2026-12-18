import hashlib
import hmac
import json
import os
import stat
from importlib import resources
from pathlib import Path

import pytest

from monty.core import pairing

WORDLIST_SHA256 = "2f5eed53a4727b4bf8880d8f3f199efc90e58503646d9ff8eff3a2ed3b24dbda"
CODE = "abandon ability able about above absent absorb abstract"
SIX_WORDS = "abandon ability able about above absent"


def reference_hkdf(ikm: bytes, salt: bytes, info: bytes) -> bytes:
    pseudo_random_key = hmac.new(salt, ikm, hashlib.sha256).digest()
    return hmac.new(pseudo_random_key, info + b"\x01", hashlib.sha256).digest()


def prefixed(*fields: bytes) -> bytes:
    return b"".join(len(field).to_bytes(4, "big") + field for field in fields)


def test_packaged_word_list_is_the_verified_bip39_file() -> None:
    data = resources.files("monty.core").joinpath("bip39_english.txt").read_bytes()
    assert hashlib.sha256(data).hexdigest() == WORDLIST_SHA256
    assert len(data.decode("ascii").splitlines()) == 2048


def test_word_list_has_2048_distinct_words() -> None:
    words = pairing.wordlist()
    assert len(words) == 2048
    assert len(set(words)) == 2048
    assert words[0] == "abandon"
    assert words[-1] == "zoo"


def test_generated_code_is_six_listed_words() -> None:
    words = set(pairing.wordlist())
    for _ in range(50):
        code = pairing.generate_code()
        parts = code.split(" ")
        assert len(parts) == 6
        assert set(parts) <= words


def test_generated_codes_differ() -> None:
    assert len({pairing.generate_code() for _ in range(20)}) > 1


def test_code_normalisation_lowercases_and_collapses_spaces() -> None:
    assert (
        pairing.normalise_code("  Abandon\tABILITY  able\nabout above   absent ")
        == SIX_WORDS
    )


def test_check_code_returns_the_normalised_code() -> None:
    assert pairing.check_code(" ABANDON ability able about above absent") == SIX_WORDS


@pytest.mark.parametrize(
    "bad",
    [
        "abandon ability able about above abxent",
        "abandon ability able about above",
        "abandon ability able about above absent absorb",
        "",
    ],
)
def test_check_code_rejects_typos_and_wrong_length(bad: str) -> None:
    with pytest.raises(pairing.CodeError):
        pairing.check_code(bad)


def test_key_matches_reference_hkdf() -> None:
    expected = reference_hkdf(SIX_WORDS.encode(), b"monty-pair-v1", b"pair-key")
    assert pairing.derive_key(SIX_WORDS) == expected
    assert len(expected) == 32


def test_key_normalises_the_code_first() -> None:
    assert pairing.derive_key(" ABANDON ability able about above absent") == (
        pairing.derive_key(SIX_WORDS)
    )


def test_replace_key_uses_the_name_in_info() -> None:
    expected = reference_hkdf(
        SIX_WORDS.encode(), b"monty-pair-v1", b"pair-key/worker-1"
    )
    assert pairing.derive_key(SIX_WORDS, "worker-1") == expected
    assert pairing.derive_key(SIX_WORDS, "worker-2") != expected
    assert pairing.derive_key(SIX_WORDS, "worker-1") != pairing.derive_key(SIX_WORDS)


def test_length_prefix_is_four_byte_big_endian() -> None:
    assert pairing.length_prefixed(b"ab", b"") == b"\x00\x00\x00\x02ab\x00\x00\x00\x00"


def test_length_prefix_keeps_field_boundaries() -> None:
    assert pairing.length_prefixed(b"ab", b"c") != pairing.length_prefixed(b"a", b"bc")


def test_worker_mac_matches_the_adr_formula() -> None:
    key = pairing.derive_key(SIX_WORDS)
    nonce = bytes(range(32))
    expected = hmac.new(
        key,
        prefixed(
            b"monty-pair-v1/worker",
            b"worker-1",
            b"https://worker-1.local:8765",
            b"aa" * 32,
            b"bb" * 32,
            nonce,
        ),
        hashlib.sha256,
    ).digest()
    actual = pairing.worker_mac(
        key,
        name="worker-1",
        url="https://worker-1.local:8765",
        worker_fp="aa" * 32,
        hub_fp_seen="bb" * 32,
        nonce_w=nonce,
    )
    assert actual == expected


def test_worker_mac_depends_on_every_field() -> None:
    key = pairing.derive_key(SIX_WORDS)
    fields = {
        "name": "worker-1",
        "url": "https://worker-1.local:8765",
        "worker_fp": "aa" * 32,
        "hub_fp_seen": "bb" * 32,
        "nonce_w": bytes(32),
    }
    base = pairing.worker_mac(key, **fields)
    changes = {
        "name": "worker-2",
        "url": "https://worker-2.local:8765",
        "worker_fp": "ab" * 32,
        "hub_fp_seen": "bc" * 32,
        "nonce_w": b"\x01" + bytes(31),
    }
    for field, value in changes.items():
        assert pairing.worker_mac(key, **{**fields, field: value}) != base
    assert pairing.worker_mac(pairing.derive_key(CODE), **fields) != base


def test_hub_mac_matches_the_adr_formula() -> None:
    key = pairing.derive_key(SIX_WORDS)
    nonce_w = bytes(range(32))
    nonce_h = bytes(range(32, 64))
    expected = hmac.new(
        key,
        prefixed(
            b"monty-pair-v1/hub",
            b"worker-1",
            b"aa" * 32,
            b"cc" * 32,
            nonce_w,
            nonce_h,
            b"token-value",
        ),
        hashlib.sha256,
    ).digest()
    actual = pairing.hub_mac(
        key,
        name="worker-1",
        worker_fp="aa" * 32,
        hub_fp="cc" * 32,
        nonce_w=nonce_w,
        nonce_h=nonce_h,
        token="token-value",
    )
    assert actual == expected


def test_hub_mac_depends_on_every_field() -> None:
    key = pairing.derive_key(SIX_WORDS)
    fields = {
        "name": "worker-1",
        "worker_fp": "aa" * 32,
        "hub_fp": "cc" * 32,
        "nonce_w": bytes(32),
        "nonce_h": bytes(32),
        "token": "token-value",
    }
    base = pairing.hub_mac(key, **fields)
    changes = {
        "name": "worker-2",
        "worker_fp": "ab" * 32,
        "hub_fp": "cd" * 32,
        "nonce_w": b"\x01" + bytes(31),
        "nonce_h": b"\x01" + bytes(31),
        "token": "token-other",
    }
    for field, value in changes.items():
        assert pairing.hub_mac(key, **{**fields, field: value}) != base


def test_worker_and_hub_macs_are_domain_separated() -> None:
    key = pairing.derive_key(SIX_WORDS)
    worker = pairing.worker_mac(
        key,
        name="n",
        url="u",
        worker_fp="a",
        hub_fp_seen="b",
        nonce_w=bytes(32),
    )
    hub = pairing.hub_mac(
        key,
        name="n",
        worker_fp="a",
        hub_fp="b",
        nonce_w=bytes(32),
        nonce_h=bytes(32),
        token="t",
    )
    assert worker != hub


def test_base64url_round_trip_without_padding() -> None:
    raw = bytes(range(32))
    encoded = pairing.encode_bytes(raw)
    assert "=" not in encoded
    assert pairing.decode_bytes(encoded) == raw


def test_decode_rejects_garbage() -> None:
    with pytest.raises(pairing.CodeError):
        pairing.decode_bytes("not base64 !!")


def test_issue_writes_a_private_file_without_the_code(tmp_path: Path) -> None:
    store = pairing.ActiveCodeStore(tmp_path / "pairing" / "active.json")
    active = store.issue(SIX_WORDS, None, now=1000.0)
    path = tmp_path / "pairing" / "active.json"
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    text = path.read_text()
    assert "abandon" not in text
    assert "ability" not in text
    document = json.loads(text)
    assert document["key"] == pairing.derive_key(SIX_WORDS).hex()
    assert document["expires_at"] == 1000.0 + 600
    assert document["attempts"] == 0
    assert document["replace_name"] is None
    assert active == store.load()


def test_issue_with_replace_name_derives_the_replace_key(tmp_path: Path) -> None:
    store = pairing.ActiveCodeStore(tmp_path / "active.json")
    active = store.issue(SIX_WORDS, "worker-1", now=0.0)
    assert active.replace_name == "worker-1"
    assert active.key == pairing.derive_key(SIX_WORDS, "worker-1")
    assert store.load() == active


def test_a_new_code_replaces_the_active_one(tmp_path: Path) -> None:
    store = pairing.ActiveCodeStore(tmp_path / "active.json")
    store.issue(SIX_WORDS, None, now=0.0)
    second = store.issue("zoo zone zero youth young yellow", None, now=5.0)
    assert store.load() == second


def test_load_without_a_file_is_none(tmp_path: Path) -> None:
    assert pairing.ActiveCodeStore(tmp_path / "active.json").load() is None


def test_record_failure_counts_and_burns_on_the_fifth(tmp_path: Path) -> None:
    store = pairing.ActiveCodeStore(tmp_path / "active.json")
    active = store.issue(SIX_WORDS, None, now=0.0)
    for expected in range(1, 5):
        active = store.record_failure(active)
        assert active is not None
        assert active.attempts == expected
        loaded = store.load()
        assert loaded is not None
        assert loaded.attempts == expected
    assert store.record_failure(active) is None
    assert store.load() is None
    assert not (tmp_path / "active.json").exists()


def test_active_code_expiry_is_ten_minutes() -> None:
    active = pairing.ActiveCode(
        key=bytes(32), expires_at=100.0, attempts=0, replace_name=None
    )
    assert not active.expired(99.9)
    assert active.expired(100.0)


def test_delete_removes_the_file_and_is_idempotent(tmp_path: Path) -> None:
    store = pairing.ActiveCodeStore(tmp_path / "active.json")
    store.issue(SIX_WORDS, None, now=0.0)
    store.delete()
    store.delete()
    assert store.load() is None


def test_corrupt_file_reads_as_no_active_code(tmp_path: Path) -> None:
    path = tmp_path / "active.json"
    path.write_text("{not json")
    assert pairing.ActiveCodeStore(path).load() is None


def test_valid_name_pattern() -> None:
    assert pairing.valid_name("worker-1")
    assert pairing.valid_name("a" * 32)
    for bad in ["", "a" * 33, "Worker", "wor ker", "worker_1", "w.1", "wörker", "a\n"]:
        assert not pairing.valid_name(bad)


def test_active_code_repr_hides_the_key() -> None:
    key = bytes.fromhex("ab" * 32)
    active = pairing.ActiveCode(key=key, expires_at=1.0, attempts=0, replace_name=None)
    assert key.hex() not in repr(active)
    assert repr(key) not in repr(active)
