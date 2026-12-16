"""ISO-8601 UTC zaman damgası yardımcıları."""
from __future__ import annotations

from datetime import datetime, timezone


def utc_now() -> str:
    """ISO-8601 UTC zaman damgası (`2026-12-16T01:00:00Z`)."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def iso_utc(value: datetime | None) -> str | None:
    """`datetime` → ISO-8601 UTC (`Z`); `None` → `None`."""
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso_utc(value: str | None) -> datetime | None:
    """`2026-12-16T01:00:00Z` → UTC `datetime`; çözülemezse `None`."""
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None
