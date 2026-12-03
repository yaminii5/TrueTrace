"""Structured JSON logging with sensitive field scrubbing."""

import json
import logging
from datetime import UTC, datetime
from typing import Any

REDACTED_KEYS = frozenset(
    {
        "password",
        "new_password",
        "password_hash",
        "otp",
        "token",
        "refresh_token",
        "access_token",
        "secret",
        "authorization",
        "cookie",
        "pe_refresh",
        "pe_device",
        "qr_code",
        "qr_codes",
        "raw_ip",
    }
)


def scrub_mapping(data: dict[str, Any]) -> dict[str, Any]:
    """Recursively mask sensitive keys before structured logging."""
    cleaned: dict[str, Any] = {}
    for key, value in data.items():
        if key.lower() in REDACTED_KEYS:
            cleaned[key] = "[REDACTED]"
        elif isinstance(value, dict):
            cleaned[key] = scrub_mapping(value)
        elif isinstance(value, list):
            cleaned[key] = [
                scrub_mapping(item) if isinstance(item, dict) else item for item in value
            ]
        else:
            cleaned[key] = value
    return cleaned


class JsonFormatter(logging.Formatter):
    """Emit newline-delimited JSON logs with safe extra fields."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        extra = getattr(record, "extra_data", None)
        if isinstance(extra, dict):
            payload.update(scrub_mapping(extra))
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def configure_logging(level: str = "INFO") -> None:
    """Configure root logger for structured JSON output."""
    root = logging.getLogger()
    root.setLevel(getattr(logging, level.upper(), logging.INFO))
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    root.handlers = [handler]
