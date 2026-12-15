"""Encryption for stored credentials (spec rule 3).

Connection URLs, which contain passwords, are encrypted with Fernet (AES-128-CBC plus
HMAC-SHA256) before they are written to disk. The key comes from ``SECRET_KEY``; if that
is empty, a key is generated once and kept in ``DATA_DIR/secret.key``.

Losing the key means saved connections can no longer be decrypted and have to be added
again. Nothing else is affected.
"""

import contextlib
import logging
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from app.core.errors import AppError

logger = logging.getLogger(__name__)

KEY_FILE_NAME = "secret.key"


class CredentialError(AppError):
    """Stored credentials could not be decrypted (wrong or changed key)."""

    status_code = 500
    code = "credential_error"


class SecretBox:
    """Encrypts and decrypts short strings with one Fernet key."""

    def __init__(self, key: bytes) -> None:
        """Create the box.

        Raises:
            CredentialError: If the key is not a valid Fernet key.
        """
        try:
            self._fernet = Fernet(key)
        except (ValueError, TypeError) as exc:
            msg = "SECRET_KEY is not a valid key. Generate one with: python -m app.cli secret-key"
            raise CredentialError(msg) from exc

    def encrypt(self, plaintext: str) -> str:
        """Encrypt text; the result is ASCII and safe to store anywhere."""
        return self._fernet.encrypt(plaintext.encode()).decode()

    def decrypt(self, token: str) -> str:
        """Decrypt text produced by :meth:`encrypt`.

        Raises:
            CredentialError: If the token was made with a different key or was altered.
        """
        try:
            return self._fernet.decrypt(token.encode()).decode()
        except InvalidToken as exc:
            msg = (
                "Could not decrypt a saved connection. SECRET_KEY (or data/secret.key) "
                "changed since it was saved; add the connection again."
            )
            raise CredentialError(msg) from exc


def generate_key() -> str:
    """Return a new random key, suitable for ``SECRET_KEY``."""
    return Fernet.generate_key().decode()


def load_key(secret_key: str, data_dir: Path) -> bytes:
    """Return the encryption key, creating a key file on first use if none is configured.

    Args:
        secret_key: Value of ``SECRET_KEY``; takes precedence when set.
        data_dir: Folder for the generated key file.
    """
    if secret_key.strip():
        return secret_key.strip().encode()
    path = data_dir / KEY_FILE_NAME
    if path.is_file():
        return path.read_text(encoding="ascii").strip().encode()
    data_dir.mkdir(parents=True, exist_ok=True)
    key = generate_key()
    path.write_text(key + "\n", encoding="ascii")
    with contextlib.suppress(OSError):  # Windows ignores POSIX modes
        path.chmod(0o600)
    logger.warning(
        "Generated a new encryption key at %s. Back it up, or set SECRET_KEY in .env.",
        path.name,
    )
    return key.encode()
