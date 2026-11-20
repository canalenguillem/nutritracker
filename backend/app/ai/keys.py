"""API keys at rest: encrypted, and never handed back whole."""

import base64
import logging

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.core.config import Settings

logger = logging.getLogger(__name__)

_CONTEXT = b"nutritrack ai provider keys v1"


class KeyBox:
    def __init__(self, settings: Settings) -> None:
        secret = (
            settings.ai_keys_secret.get_secret_value() or settings.jwt_secret_key.get_secret_value()
        )
        if not secret:
            raise RuntimeError("Set AI_KEYS_SECRET or JWT_SECRET_KEY to store API keys.")
        # A key of its own, so the token secret is never used directly for this.
        derived = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=_CONTEXT).derive(
            secret.encode()
        )
        self._fernet = Fernet(base64.urlsafe_b64encode(derived))

    def seal(self, api_key: str) -> str:
        return self._fernet.encrypt(api_key.encode()).decode("ascii")

    def open(self, sealed: str | None) -> str | None:
        """The key, or nothing when there is none or the secret has changed since."""
        if not sealed:
            return None
        try:
            return self._fernet.decrypt(sealed.encode("ascii")).decode()
        except InvalidToken:
            logger.warning("ai_key_unreadable")
            return None


def hint_of(api_key: str) -> str:
    """Enough to recognise a key by, without giving it away."""
    return f"…{api_key[-4:]}" if len(api_key) > 8 else "…"
