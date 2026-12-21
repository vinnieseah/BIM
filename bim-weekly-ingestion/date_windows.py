"""Date window calculations for BIM Ingestion Pipeline in Asia/Singapore timezone."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

SGT_TZ = timezone(timedelta(hours=8))


def get_sgt_today() -> date:
    """Return today's date in Asia/Singapore timezone."""
    return datetime.now(SGT_TZ).date()


def get_weekly_window(exec_date: date | str | None = None) -> tuple[date, date]:
    """Calculate completed Monday -> Sunday calendar week for a given execution date.

    If execution date is Monday 10 August 2026:
      previous_monday = 2026-08-03
      current_monday  = 2026-08-10
    """
    if exec_date is None:
        ref_date = get_sgt_today()
    elif isinstance(exec_date, str):
        ref_date = date.fromisoformat(exec_date)
    else:
        ref_date = exec_date

    # weekday(): Monday=0, ..., Sunday=6
    days_since_monday = ref_date.weekday()
    current_monday = ref_date - timedelta(days=days_since_monday)
    previous_sunday = current_monday - timedelta(days=1)
    previous_monday = previous_sunday - timedelta(days=6)

    return previous_monday, previous_sunday


def get_weekly_datetime_window(exec_date: date | str | None = None) -> tuple[datetime, datetime]:
    """Return SGT timezone-aware datetime window for reporting week.

    For exec-date 2026-08-10:
      start: 2026-08-03 00:00:00 SGT (inclusive)
      end:   2026-08-10 00:00:00 SGT (exclusive)
    """
    prev_monday, _ = get_weekly_window(exec_date)
    current_monday = prev_monday + timedelta(days=7)

    from datetime import time
    start_dt = datetime.combine(prev_monday, time.min, tzinfo=SGT_TZ)
    end_dt = datetime.combine(current_monday, time.min, tzinfo=SGT_TZ)

    return start_dt, end_dt


def get_trial_week_window() -> tuple[date, date]:
    """Return fixed trial-week reporting window: 2026-07-27 -> 2026-08-02."""
    return date(2026, 7, 27), date(2026, 8, 2)

