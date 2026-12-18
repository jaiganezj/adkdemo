import unittest

from main.step_02_tools.agent import lookup_team_hours
from main.step_03_guarded_tools.agent import lookup_ticket


class LookupTeamHoursTests(unittest.TestCase):
    def test_normalizes_day(self) -> None:
        self.assertEqual(
            lookup_team_hours(" MONDAY "),
            {"day": "monday", "hours": "09:00-17:00"},
        )

    def test_rejects_weekend(self) -> None:
        self.assertEqual(
            lookup_team_hours("Saturday"),
            {"error": "Hours are available for weekdays only."},
        )


class LookupTicketTests(unittest.TestCase):
    def test_returns_known_ticket(self) -> None:
        self.assertEqual(
            lookup_ticket("t-1042"),
            {
                "ticket_id": "T-1042",
                "status": "open",
                "summary": "Laptop replacement request",
            },
        )

    def test_rejects_malformed_id(self) -> None:
        self.assertEqual(
            lookup_ticket("T-1042 OR 1=1"),
            {"error": "Ticket ID must match T- followed by four digits."},
        )

    def test_reports_unknown_ticket(self) -> None:
        self.assertEqual(
            lookup_ticket("T-9999"),
            {"error": "No mock ticket exists with that ID."},
        )


if __name__ == "__main__":
    unittest.main()
