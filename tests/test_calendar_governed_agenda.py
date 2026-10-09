"""Calendar window validation and native agenda spoken formatting."""

from __future__ import annotations

import unittest
from datetime import datetime, timezone

from api.biggy_gpt_governed_plan import GovernedPlanValidationError, validate_governed_read_plan
from api.core_trip_tools import conflict_calendar_spoken, format_calendar_agenda_spoken


class CalendarGovernedAgendaTests(unittest.TestCase):
    def test_calendar_read_requires_calendar_window(self) -> None:
        raw = {
            "read_objective": "Read calendar",
            "structured_intent": {"kind": "calendar_daily_agenda", "needs_evidence": True, "write_requested": False},
            "allowed_read_tools": ["calendar_read"],
        }
        with self.assertRaises(GovernedPlanValidationError) as ctx:
            validate_governed_read_plan(raw)
        self.assertEqual(ctx.exception.args[0], "calendar_window_missing")

    def test_calendar_window_accepts_owner_timezone_bounds(self) -> None:
        raw = {
            "read_objective": "Read calendar",
            "structured_intent": {"kind": "calendar_daily_agenda", "needs_evidence": True, "write_requested": False},
            "allowed_read_tools": ["calendar_read"],
            "calendar_window": {
                "time_min": "2026-10-08T05:00:00-05:00",
                "time_max": "2026-10-09T05:00:00-05:00",
                "timezone": "America/Chicago",
                "expression": "today",
            },
        }
        plan = validate_governed_read_plan(raw)
        self.assertEqual(plan["calendar_window"]["timezone"], "America/Chicago")

    def test_agenda_lists_active_events_in_owner_timezone(self) -> None:
        spoken = format_calendar_agenda_spoken(
            [
                {
                    "summary": "Morning block",
                    "start": "2026-10-08T14:00:00Z",
                    "end": "2026-10-08T15:00:00Z",
                    "status": "confirmed",
                }
            ],
            timezone_name="America/Chicago",
            expression="today",
            coverage_complete=True,
        )
        self.assertIn("Morning block", spoken)
        self.assertIn("9:00 AM", spoken)
        self.assertNotIn("busy calendar event", spoken.lower())

    def test_agenda_ignores_cancelled_and_honest_on_incomplete_coverage(self) -> None:
        cancelled = format_calendar_agenda_spoken(
            [{"summary": "Skip me", "start": "2026-10-08T14:00:00Z", "end": "2026-10-08T15:00:00Z", "status": "cancelled"}],
            timezone_name="America/Chicago",
            expression="today",
            coverage_complete=True,
        )
        self.assertIn("Nothing scheduled", cancelled)
        incomplete = format_calendar_agenda_spoken([], timezone_name="America/Chicago", expression="today", coverage_complete=False)
        self.assertIn("not claiming your schedule is clear", incomplete)

    def test_conflict_spoken_unchanged_for_trip_merge(self) -> None:
        self.assertIn("busy calendar event", conflict_calendar_spoken(2))


if __name__ == "__main__":
    unittest.main()
