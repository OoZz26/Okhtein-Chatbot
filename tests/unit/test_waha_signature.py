import hashlib
import hmac

import pytest

from app.infra.whatsapp.waha_signature import WahaSignatureVerifier

KEY = "secret"
BODY = b'{"event": "message"}'


def sign(body: bytes, key: str = KEY) -> str:
    return hmac.new(key.encode(), body, hashlib.sha512).hexdigest()


def test_good_signature_is_accepted() -> None:
    assert WahaSignatureVerifier(KEY).verify(BODY, sign(BODY)) is True


def test_tampered_body_is_rejected() -> None:
    assert WahaSignatureVerifier(KEY).verify(BODY + b" ", sign(BODY)) is False


def test_signature_made_with_another_key_is_rejected() -> None:
    assert WahaSignatureVerifier(KEY).verify(BODY, sign(BODY, key="other")) is False


@pytest.mark.parametrize("signature", [None, ""])
def test_missing_signature_is_rejected(signature: str | None) -> None:
    assert WahaSignatureVerifier(KEY).verify(BODY, signature) is False


def test_no_configured_key_rejects_even_a_matching_empty_key_signature() -> None:
    assert WahaSignatureVerifier("").verify(BODY, sign(BODY, key="")) is False
