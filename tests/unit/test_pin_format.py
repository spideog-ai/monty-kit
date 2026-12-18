import ssl

import pytest

from monty.core.pinning import PinError, pinned_ssl_context

VALID_PIN = "ab" * 32


@pytest.mark.parametrize(
    "pin",
    ["", "ab", "ab" * 31, "ab" * 33, "zz" * 32, "ab:" * 31 + "ab", " " + "ab" * 32],
)
def test_malformed_pin_raises(pin: str) -> None:
    with pytest.raises(PinError):
        pinned_ssl_context(pin)


def test_uppercase_pin_is_accepted() -> None:
    assert isinstance(pinned_ssl_context(VALID_PIN.upper()), ssl.SSLContext)
