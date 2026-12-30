"""The quota arithmetic, by value. Every time is passed in.

Most of these pin behaviour carried over unchanged from an earlier copy of the module; on the commit before
it was added here they fail only because it does not exist.
"""
import datetime
import math
import unittest

from tally.core import quota


def epoch(text):
    return datetime.datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()


NOW = epoch("2026-12-20T19:13:01Z")
RESET = epoch("2026-12-22T21:00:00Z")
WEEK = 10080
START = RESET - WEEK * 60
TOLERANCE = 3600


def at_percent(gone):
    """The time `gone` percent of the week is gone."""
    return START + WEEK * 60 * gone / 100


def rate(readings, resets_at=RESET, now=NOW, **keywords):
    return quota.recent(readings, resets_at, now, reset_seconds=TOLERANCE, **keywords)


class HelperTests(unittest.TestCase):
    def test_number_gives_a_finite_int_or_float_back_and_nothing_else(self):
        for held in (0, 2.5, -3):
            with self.subTest(held=held):
                self.assertEqual(quota.number(held), held)
        for held in (True, "1", None, math.nan, math.inf):
            with self.subTest(held=held):
                self.assertIsNone(quota.number(held))

    def test_percent_of_keeps_0_to_100(self):
        for held in (0, 100):
            with self.subTest(held=held):
                self.assertEqual(quota.percent_of(held), held)
        for held in (-0.1, 100.1, True):
            with self.subTest(held=held):
                self.assertIsNone(quota.percent_of(held))

    def test_cannot_tell_names_the_reason_and_leaves_every_computed_key_none(self):
        got = quota.cannot_tell("x")
        self.assertEqual(got["cannot_tell"], "x")
        for key in quota.COMPUTED_KEYS:
            self.assertIsNone(got[key])


class BurnTests(unittest.TestCase):
    def test_ac2_under_pace_by_value(self):
        got = quota.burn(52, WEEK, RESET, NOW)
        self.assertIsNone(got["cannot_tell"])
        self.assertAlmostEqual(got["elapsed_percent"], 70.367, places=3)
        self.assertAlmostEqual(got["pace"], 0.739, places=3)
        self.assertAlmostEqual(got["projected_percent"], 73.9, places=1)
        self.assertEqual(got["verdict"], "under pace")
        self.assertIsNone(got["runs_out_at"])

    def test_ac3_runs_out_to_the_minute(self):
        got = quota.burn(60, WEEK, RESET, at_percent(50))
        self.assertEqual(got["verdict"], "runs out before reset")
        self.assertAlmostEqual(got["pace"], 1.2, places=6)
        self.assertAlmostEqual(got["projected_percent"], 120, places=6)
        # 60% in half a week: 100% after 5/6 of a week, 5 days 20 hours after the start
        self.assertLess(abs(got["runs_out_at"] - (START + (5 * 24 + 20) * 3600)), 60)
        self.assertLess(got["runs_out_at"], RESET)

    def test_ac3_a_pace_of_095_is_on_pace_with_no_run_out(self):
        got = quota.burn(47.5, WEEK, RESET, at_percent(50))
        self.assertEqual(got["verdict"], "on pace")
        self.assertAlmostEqual(got["pace"], 0.95, places=6)
        self.assertIsNone(got["runs_out_at"])

    def test_the_edges_of_the_three_verdicts(self):
        cases = [(50, "on pace"), (45, "on pace"), (44.9, "under pace"), (50.1, "runs out before reset"),
                 (0, "under pace"), (100, "runs out before reset")]
        for used, verdict in cases:
            with self.subTest(used=used):
                self.assertEqual(quota.burn(used, WEEK, RESET, at_percent(50))["verdict"], verdict)

    def test_the_first_one_percent_of_a_window_cannot_be_told(self):
        got = quota.burn(5, WEEK, RESET, at_percent(0.99))
        self.assertEqual(got["cannot_tell"], "less than 1% of the window has gone")
        self.assertIsNone(got["pace"])
        self.assertIsNone(quota.burn(5, WEEK, RESET, at_percent(1.0))["cannot_tell"])

    def test_ac4_each_cannot_tell_case_names_its_reason_and_none_raises(self):
        cases = [
            ("used below 0", (-1, WEEK, RESET, NOW), "used percent"),
            ("used above 100", (101, WEEK, RESET, NOW), "used percent"),
            ("used missing", (None, WEEK, RESET, NOW), "used percent"),
            ("used a bool", (True, WEEK, RESET, NOW), "used percent"),
            ("used not a number", ("52", WEEK, RESET, NOW), "used percent"),
            ("used nan", (math.nan, WEEK, RESET, NOW), "used percent"),
            ("window missing", (52, None, RESET, NOW), "window length"),
            ("window under a minute", (52, 0.5, RESET, NOW), "window length"),
            ("window over a year", (52, 366 * 24 * 60 + 1, RESET, NOW), "window length"),
            ("window a string", (52, "10080", RESET, NOW), "window length"),
            ("reset missing", (52, WEEK, None, NOW), "reset time is missing"),
            ("now missing", (52, WEEK, RESET, None), "present time is missing"),
            ("now at the reset", (52, WEEK, RESET, RESET), "already reset"),
            ("now after the reset", (52, WEEK, RESET, RESET + 5), "already reset"),
            ("now before the start", (52, WEEK, RESET, START - 1), "before the window's start"),
            ("now infinite", (52, WEEK, RESET, math.inf), "present time is missing"),
        ]
        for name, args, reason in cases:
            with self.subTest(name):
                got = quota.burn(*args)
                self.assertIn(reason, got["cannot_tell"])
                for key in quota.COMPUTED_KEYS:
                    self.assertIsNone(got[key])

    def test_a_window_of_one_minute_and_of_a_year_are_accepted(self):
        for window in (1, 366 * 24 * 60):
            reset = 10**9
            got = quota.burn(10, window, reset, reset - window * 60 * 0.5)
            self.assertIsNone(got["cannot_tell"], window)

    def test_the_constants_are_named(self):
        self.assertEqual(quota.ON_PACE_FLOOR, 0.9)
        self.assertEqual(quota.MIN_ELAPSED_PERCENT, 1.0)
        self.assertEqual(set(quota.VERDICTS), {"runs out before reset", "on pace", "under pace"})


def reading(hours_ago, used, resets=RESET, now=NOW):
    return (now - hours_ago * 3600, used, resets)


class RecentTests(unittest.TestCase):
    def test_the_rate_and_the_projection(self):
        got = rate([reading(10, 40), reading(5, 42), reading(0, 44)])
        self.assertIsNone(got["cannot_tell"])
        self.assertEqual(got["points"], 4)
        self.assertEqual(got["span_hours"], 10)
        # 0.4 points an hour for the 50 hours 46 minutes 59 seconds left
        self.assertAlmostEqual(got["projected_percent"], 44 + 0.4 * (RESET - NOW) / 3600, places=6)

    def test_ac5_a_history_from_two_windows_keeps_only_the_current_one(self):
        old = epoch("2026-12-15T21:00:00Z")
        readings = [reading(20, 90, resets=old), reading(15, 95, resets=old), reading(10, 3), reading(0, 5)]
        got = rate(readings)
        self.assertEqual(got["points"], 2)
        self.assertEqual(got["span_hours"], 10)

    def test_a_reset_time_within_an_hour_is_the_same_window(self):
        readings = [reading(10, 3, resets=RESET + 3600), reading(0, 5, resets=RESET - 3600)]
        self.assertIsNone(rate(readings)["cannot_tell"])
        readings = [reading(10, 3, resets=RESET + 3601), reading(0, 5)]
        self.assertIn("fewer than two", rate(readings)["cannot_tell"])

    def test_ac5_a_drop_inside_one_window_cannot_be_told(self):
        got = rate([reading(10, 40), reading(0, 38)])
        self.assertEqual(got["cannot_tell"], "the percentage fell inside the window")

    def test_ac4_each_cannot_tell_case_of_recent(self):
        cases = [
            ("no readings", [], "fewer than two"),
            ("one reading", [reading(1, 4)], "fewer than two"),
            ("the second is older than the window of hours", [reading(30, 4), reading(0, 5)], "fewer than two"),
            ("a reading without a reset time", [(NOW - 100, 4, None), reading(0, 5)], "fewer than two"),
            ("a reading from the future", [reading(1, 4), (NOW + 60, 5, RESET)], "fewer than two"),
            ("two at one time", [reading(1, 4), reading(1, 5)], "at one time"),
            ("a bad percentage", [reading(2, 101), reading(1, 5), reading(0, True)], "fewer than two"),
        ]
        for name, readings, reason in cases:
            with self.subTest(name):
                self.assertIn(reason, rate(readings)["cannot_tell"])

    def test_no_reset_or_no_now_cannot_be_told_and_does_not_raise(self):
        self.assertIsNotNone(rate([reading(1, 4), reading(0, 5)], resets_at=None)["cannot_tell"])
        self.assertIsNotNone(rate([reading(1, 4), reading(0, 5)], now=None)["cannot_tell"])

    def test_the_hours_argument_widens_the_look_back(self):
        readings = [reading(30, 4), reading(0, 5)]
        self.assertIsNotNone(rate(readings)["cannot_tell"])
        self.assertIsNone(rate(readings, hours=48)["cannot_tell"])

    def test_the_tolerance_is_the_one_passed_in(self):
        readings = [reading(10, 3, resets=RESET + 60), reading(0, 5)]
        self.assertIsNone(quota.recent(readings, RESET, NOW, reset_seconds=60)["cannot_tell"])
        self.assertIn("fewer than two", quota.recent(readings, RESET, NOW, reset_seconds=59)["cannot_tell"])

    def test_the_tolerance_must_be_named(self):
        with self.assertRaises(TypeError):
            quota.recent([], RESET, NOW)


if __name__ == "__main__":
    unittest.main()
