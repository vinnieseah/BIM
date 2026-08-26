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


def get_meta_refresh_datetime_window(
    exec_date: date | str | None = None,
    earliest_active_date: date | None = None,
) -> tuple[datetime, datetime]:
    """Return SGT timezone-aware datetime window for Meta active ad refresh.

    meta_start = earlier of 2026-07-27 (or earliest_active_date) and reporting_start
    meta_end   = reporting_end (exclusive)
    """
    start_dt, end_dt = get_weekly_datetime_window(exec_date)
    from datetime import time

    fixed_base_start = date(2026, 7, 27)
    if earliest_active_date is not None and earliest_active_date < fixed_base_start:
        meta_start_date = earliest_active_date
    else:
        meta_start_date = fixed_base_start

    # Use the earlier date between meta_start_date and reporting_start_date
    reporting_start_date = start_dt.date()
    if meta_start_date > reporting_start_date:
        meta_start_date = reporting_start_date

    meta_start_dt = datetime.combine(meta_start_date, time.min, tzinfo=SGT_TZ)
    return meta_start_dt, end_dt


def get_trial_week_window() -> tuple[date, date]:
    """Return fixed trial-week reporting window: 2026-07-27 -> 2026-08-02."""
    return date(2026, 7, 27), date(2026, 8, 2)


def get_meta_active_backfill_window(longest_active_start: date | None) -> tuple[date, date]:
    """Calculate Meta active backfill date range."""
    fixed_start = date(2026, 7, 27)
    fixed_end = date(2026, 8, 2)

    if longest_active_start is None:
        meta_start = fixed_start
    elif longest_active_start < fixed_start:
        meta_start = longest_active_start
    else:
        meta_start = fixed_start

    return meta_start, fixed_end

