"""Time helpers for the project's naive-UTC database schema."""

from datetime import UTC, datetime


def utcnow() -> datetime:
    """Return a naive UTC timestamp compatible with existing SQLite columns."""
    return datetime.now(UTC).replace(tzinfo=None)
