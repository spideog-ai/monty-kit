import hmac

import pytest

from monty.core import pairing
from monty.hw.join import JoinError, verify_hub_reply

CODE = "abandon ability able about above absent"
HUB_FP = "cc" * 32
WORKER_FP = "aa" * 32
NONCE_W = bytes(range(32))
NONCE_H = bytes(range(32, 64))
TOKEN = "token-value"


def good_reply() -> dict[str, object]:
    key = pairing.derive_key(CODE)
    mac = pairing.hub_mac(
        key,
        name="worker-1",
        worker_fp=WORKER_FP,
        hub_fp=HUB_FP,
        nonce_w=NONCE_W,
        nonce_h=NONCE_H,
        token=TOKEN,
    )
    return {
        "v": 1,
        "hub_fp": HUB_FP,
        "token": TOKEN,
        "nonce_h": pairing.encode_bytes(NONCE_H),
        "mac_h": pairing.encode_bytes(mac),
    }


def verify(reply: dict[str, object], hub_fp_seen: str = HUB_FP) -> str:
    return verify_hub_reply(
        reply,
        key=pairing.derive_key(CODE),
        name="worker-1",
        worker_fp=WORKER_FP,
        hub_fp_seen=hub_fp_seen,
        nonce_w=NONCE_W,
    )


def test_good_reply_returns_the_token() -> None:
    assert verify(good_reply()) == TOKEN


def test_reply_naming_another_hub_fingerprint_is_refused() -> None:
    reply = good_reply()
    with pytest.raises(JoinError):
        verify(reply, hub_fp_seen="dd" * 32)


def test_reply_with_a_forged_hub_fp_is_refused_even_if_the_mac_matches_it() -> None:
    key = pairing.derive_key(CODE)
    reply = good_reply()
    reply["hub_fp"] = "dd" * 32
    reply["mac_h"] = pairing.encode_bytes(
        pairing.hub_mac(
            key,
            name="worker-1",
            worker_fp=WORKER_FP,
            hub_fp="dd" * 32,
            nonce_w=NONCE_W,
            nonce_h=NONCE_H,
            token=TOKEN,
        )
    )
    with pytest.raises(JoinError):
        verify(reply)


@pytest.mark.parametrize("position", [0, 15, 31])
def test_a_flipped_mac_byte_anywhere_is_refused(position: int) -> None:
    reply = good_reply()
    mac = bytearray(pairing.decode_bytes(str(reply["mac_h"])))
    mac[position] ^= 0x01
    reply["mac_h"] = pairing.encode_bytes(bytes(mac))
    with pytest.raises(JoinError):
        verify(reply)


def test_a_truncated_mac_is_refused() -> None:
    reply = good_reply()
    mac = pairing.decode_bytes(str(reply["mac_h"]))
    reply["mac_h"] = pairing.encode_bytes(mac[:16])
    with pytest.raises(JoinError):
        verify(reply)


def test_a_swapped_token_is_refused() -> None:
    reply = good_reply()
    reply["token"] = "attacker-token"
    with pytest.raises(JoinError):
        verify(reply)


def test_a_swapped_nonce_is_refused() -> None:
    reply = good_reply()
    reply["nonce_h"] = pairing.encode_bytes(bytes(32))
    with pytest.raises(JoinError):
        verify(reply)


@pytest.mark.parametrize(
    "broken",
    [
        {"v": 2},
        {"token": ""},
        {"token": 5},
        {"mac_h": None},
        {"nonce_h": "AAAA"},
        {"hub_fp": 7},
    ],
)
def test_malformed_replies_are_refused(broken: dict[str, object]) -> None:
    with pytest.raises(JoinError):
        verify({**good_reply(), **broken})


def test_missing_fields_are_refused() -> None:
    reply = good_reply()
    del reply["token"]
    with pytest.raises(JoinError):
        verify(reply)


def test_macs_and_fingerprints_are_compared_with_compare_digest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    compared: list[tuple[bytes, bytes]] = []
    real = hmac.compare_digest

    def spy(left: bytes, right: bytes) -> bool:
        compared.append((left, right))
        return real(left, right)

    monkeypatch.setattr(hmac, "compare_digest", spy)
    verify(good_reply())
    lengths = sorted(len(left) for left, _ in compared)
    assert lengths == [32, 64]
