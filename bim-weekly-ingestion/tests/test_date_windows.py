"""Tests for date window calculations."""

from datetime import date
from date_windows import (
    get_meta_active_backfill_window,
    get_trial_week_window,
    get_weekly_window,
)


def test_weekly_window_monday_execution():
    # Job executes Monday 17 August 2026 -> window 2026-08-10 to 2026-08-16
    start, end = get_weekly_window(date(2026, 8, 17))
    assert start == date(2026, 8, 10), f"Expected 2026-08-10, got {start}"
    assert end == date(2026, 8, 16), f"Expected 2026-08-16, got {end}"


def test_trial_weekly_window():
    start, end = get_trial_week_window()
    assert start == date(2026, 7, 27), f"Expected 2026-07-27, got {start}"
    assert end == date(2026, 8, 2), f"Expected 2026-08-02, got {end}"


def test_active_backfill_before_july_27():
    # Longest active start: 2026-07-05 -> meta_start = 2026-07-05, meta_end = 2026-08-02
    start, end = get_meta_active_backfill_window(date(2026, 7, 5))
    assert start == date(2026, 7, 5), f"Expected 2026-07-05, got {start}"
    assert end == date(2026, 8, 2), f"Expected 2026-08-02, got {end}"


def test_active_backfill_after_july_27():
    # Longest active start: 2026-07-30 -> meta_start = 2026-07-27, meta_end = 2026-08-02
    start, end = get_meta_active_backfill_window(date(2026, 7, 30))
    assert start == date(2026, 7, 27), f"Expected 2026-07-27, got {start}"
    assert end == date(2026, 8, 2), f"Expected 2026-08-02, got {end}"


def test_active_backfill_no_active_records():
    # Longest active start: None -> meta_start = 2026-07-27, meta_end = 2026-08-02
    start, end = get_meta_active_backfill_window(None)
    assert start == date(2026, 7, 27), f"Expected 2026-07-27, got {start}"
    assert end == date(2026, 8, 2), f"Expected 2026-08-02, got {end}"


if __name__ == "__main__":
    test_weekly_window_monday_execution()
    test_trial_weekly_window()
    test_active_backfill_before_july_27()
    test_active_backfill_after_july_27()
    test_active_backfill_no_active_records()
    print("ALL date window tests PASSED!")
