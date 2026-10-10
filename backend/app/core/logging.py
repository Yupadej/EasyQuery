"""Logging setup with credential redaction.

Rule 3 of the spec says credentials are never logged. Callers should not log secrets in
the first place; this filter is the safety net for connection strings that slip through.
"""

import logging
import logging.config
import re

_URL_PASSWORD = re.compile(r"(?P<prefix>[a-zA-Z][a-zA-Z0-9+.\-]*://[^:/@\s]+:)[^@\s]+@")
_KEY_VALUE_SECRET = re.compile(
    r"(?P<key>\b(?:password|passwd|pwd|api_key|apikey|secret|token)\b\s*[=:]\s*)\S+",
    re.IGNORECASE,
)

REDACTED = "***"


def redact(text: str) -> str:
    """Mask passwords in URLs and ``key=value`` pairs.

    Args:
        text: Any log message.

    Returns:
        The message with secrets replaced by ``***``.
    """
    text = _URL_PASSWORD.sub(rf"\g<prefix>{REDACTED}@", text)
    return _KEY_VALUE_SECRET.sub(rf"\g<key>{REDACTED}", text)


class RedactingFilter(logging.Filter):
    """Logging filter that redacts secrets from the fully formatted message."""

    def filter(self, record: logging.LogRecord) -> bool:
        """Rewrite the record's message in place and always keep the record."""
        message = record.getMessage()
        cleaned = redact(message)
        if cleaned != message:
            record.msg = cleaned
            record.args = None
        return True


def configure_logging(level: str = "INFO") -> None:
    """Configure root logging once for the whole process.

    Args:
        level: Standard level name such as ``INFO`` or ``DEBUG``.
    """
    logging.config.dictConfig(
        {
            "version": 1,
            "disable_existing_loggers": False,
            "filters": {"redact": {"()": RedactingFilter}},
            "formatters": {
                "default": {
                    "format": "%(asctime)s %(levelname)-8s %(name)s: %(message)s",
                },
            },
            "handlers": {
                "console": {
                    "class": "logging.StreamHandler",
                    "formatter": "default",
                    "filters": ["redact"],
                },
            },
            "root": {"handlers": ["console"], "level": level.upper()},
        }
    )
