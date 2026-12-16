"""Fixed Tokyo scheduling, independent of Home Assistant's configured timezone."""

from datetime import datetime

from .parser import TOKYO, expected_month, shift_month


def next_monthly_update(now: datetime) -> datetime:
    if now.tzinfo is None:
        raise ValueError("An aware timestamp is required")
    local = now.astimezone(TOKYO)
    due = local.replace(day=10, hour=0, minute=5, second=0, microsecond=0)
    if due <= local:
        year, month = shift_month(local.year, local.month, 1)
        due = due.replace(year=year, month=month)
    return due


def startup_refresh_due(price_month: str | None, now: datetime) -> bool:
    local = now.astimezone(TOKYO)
    # On day 10, wait until the user's requested 00:05 even after a restart.
    if local.day == 10 and local.hour == 0 and local.minute < 5:
        return False
    return price_month != expected_month(now)
