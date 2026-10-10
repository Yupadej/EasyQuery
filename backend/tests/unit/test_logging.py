import logging

import pytest

from app.core.logging import RedactingFilter, redact


@pytest.mark.parametrize(
    ("message", "secret"),
    [
        ("connecting to postgresql+psycopg://reader:hunter2@db:5432/x", "hunter2"),
        ("password=hunter2 user=bob", "hunter2"),
        ("api_key: sk-abc123", "sk-abc123"),
    ],
)
def test_redact_masks_secrets(message: str, secret: str) -> None:
    cleaned = redact(message)
    assert secret not in cleaned
    assert "***" in cleaned


def test_redact_leaves_plain_text_alone() -> None:
    assert redact("SELECT 1 FROM brands") == "SELECT 1 FROM brands"


def test_filter_redacts_formatted_args() -> None:
    record = logging.LogRecord(
        "t", logging.INFO, __file__, 1, "url=%s", ("postgresql://u:secret@h/db",), None
    )
    RedactingFilter().filter(record)
    assert "secret" not in record.getMessage()
