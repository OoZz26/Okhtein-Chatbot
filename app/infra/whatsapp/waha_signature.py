"""WAHA's webhook signature scheme: HMAC-SHA512 of the raw body, hex, in the X-Webhook-Hmac header."""

import hashlib
import hmac

WAHA_SIGNATURE_HEADER = "X-Webhook-Hmac"


class WahaSignatureVerifier:
    """Checks that a webhook body was signed with our shared key. Fails closed without a key."""

    header_name: str = WAHA_SIGNATURE_HEADER

    def __init__(self, key: str) -> None:
        self._key = key

    def verify(self, body: bytes, signature: str | None) -> bool:
        if not self._key or not signature:
            return False
        expected = hmac.new(self._key.encode(), body, hashlib.sha512).hexdigest()
        return hmac.compare_digest(expected, signature)
