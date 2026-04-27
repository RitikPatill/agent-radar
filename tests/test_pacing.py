"""Pacing logic tests. Critical because these rules decide what the
contribution graph looks like — silent regressions here would manifest
as obviously-fake commit patterns.
"""
from __future__ import annotations

import random
import sys
from datetime import datetime, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


class TestSkipDayDeterminism:
    """Skip-day decision must be stable for a given date.

    If it flipped between ticks within the same day, we'd commit, then
    rest-day, then commit — a bizarre pattern that screams scripted.
    """

    def test_same_date_yields_same_skip_decision(self):
        # Reimplements the orchestrator's skip-day RNG seeding so we can
        # test the property without importing the orchestrator (which loads
        # the world). Match: random.Random(date.iso).random() < 0.18
        date_iso = "2026-04-27"
        results = [random.Random(date_iso).random() for _ in range(100)]
        # All identical → deterministic per date.
        assert len(set(results)) == 1


class TestDailyCapDeterminism:
    """Daily cap must be stable per date — same logic as skip days."""

    def test_cap_stable_for_one_date(self):
        date_iso = "2026-04-27"
        caps = [random.Random(f"{date_iso}-cap").randint(1, 4) for _ in range(50)]
        assert len(set(caps)) == 1

    def test_cap_varies_across_dates(self):
        # Sanity: 30 different dates should produce more than 1 distinct cap.
        caps = set()
        for d in range(1, 31):
            caps.add(random.Random(f"2026-05-{d:02d}-cap").randint(1, 4))
        assert len(caps) > 1, "RNG seems frozen — something's wrong with seeding"


class TestCommitWindow:
    """Verify the weekday-evening / weekend-day windows are sensible."""

    WEEKDAY = (19, 23)
    WEEKEND = (10, 23)

    def _in_window(self, hour: int, weekend: bool) -> bool:
        lo, hi = self.WEEKEND if weekend else self.WEEKDAY
        return lo <= hour < hi

    def test_weekday_excludes_workday(self):
        # 9am-5pm Monday should be NOT in window — Ritik is at his day job.
        for h in range(9, 18):
            assert not self._in_window(h, weekend=False), f"{h}:00 weekday should be excluded"

    def test_weekday_evening_in_window(self):
        for h in range(19, 23):
            assert self._in_window(h, weekend=False)

    def test_weekend_morning_in_window(self):
        # Saturday 11am should be a valid commit time.
        assert self._in_window(11, weekend=True)

    def test_late_night_excluded(self):
        # No 23:00 commits — humans sleep.
        assert not self._in_window(23, weekend=False)
        assert not self._in_window(23, weekend=True)
