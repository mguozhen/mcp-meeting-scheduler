"""Free-slot finder.

Given busy intervals + a date range + preferred working window, return free slots
of the requested duration. Pure function — no side effects.
"""
from __future__ import annotations

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo


def find_slots(
    busy: list[tuple[datetime, datetime]],
    start_date: datetime,
    end_date: datetime,
    duration_min: int = 60,
    preferred_start_hour: int = 14,
    preferred_end_hour: int = 18,
    preferred_tz: str = "America/Los_Angeles",
    max_slots: int = 5,
) -> list[tuple[datetime, datetime]]:
    """Find free slots in [start_date, end_date], honoring a daily preferred window
    expressed in `preferred_tz`. Skips weekends. Returns slots in `preferred_tz`."""
    pref = ZoneInfo(preferred_tz)
    duration = timedelta(minutes=duration_min)

    # Convert busy to (start_pref, end_pref) for set-arithmetic in the user's TZ
    busy_local = sorted(
        [(s.astimezone(pref), e.astimezone(pref)) for s, e in busy],
        key=lambda x: x[0],
    )

    out: list[tuple[datetime, datetime]] = []
    cursor_date = start_date.astimezone(pref).date()
    end_d = end_date.astimezone(pref).date()
    while cursor_date <= end_d and len(out) < max_slots:
        # Skip Sat (5) / Sun (6) by default — caller can post-filter if they want them
        if cursor_date.weekday() >= 5:
            cursor_date += timedelta(days=1)
            continue
        win_start = datetime.combine(cursor_date, time(preferred_start_hour, 0), tzinfo=pref)
        win_end = datetime.combine(cursor_date, time(preferred_end_hour, 0), tzinfo=pref)

        # Ensure cursor isn't in the past for "today"
        now_pref = datetime.now(pref)
        if win_start < now_pref:
            win_start = max(win_start, now_pref + timedelta(minutes=15))

        # Subtract busy from window
        cur = win_start
        for bs, be in busy_local:
            if be <= cur or bs >= win_end:
                continue
            if bs > cur and (bs - cur) >= duration:
                out.append((cur, cur + duration))
                if len(out) >= max_slots:
                    return out
            cur = max(cur, be)
        if cur < win_end and (win_end - cur) >= duration:
            out.append((cur, cur + duration))
        cursor_date += timedelta(days=1)
    return out
