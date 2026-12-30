"""The quota request, by value: its bytes and `now` in, the reply or a refusal word out.

The module is new, so on the commit before it every test here fails only because it does not exist.
"""

import json
import unittest

from tally.core import quota_request
from tally.core.records import Error

NOW = 1797793981
RESET = 1797973200  # 2026-12-22T21:00:00Z
HISTORY = [[1797757200, 40, RESET + 1800], [1797793200, 50, RESET]]  # 10 hours apart, one window
CLAUDE = {"used_percent": 52, "window_minutes": 10080, "resets_at": RESET, "history": HISTORY}
CODEX = {"used_percent": 90, "window_minutes": 10080, "resets_at": RESET, "history": None}
NOTHING = {"used_percent": None, "window_minutes": None, "resets_at": None, "history": None}


def request(vendors=None, **changes):
    made = {"version": 1, "reset_seconds": 3600, "vendors": {"claude": CLAUDE, "codex": CODEX}}
    if vendors is not None:
        made["vendors"] = vendors
    made.update(changes)
    return json.dumps(made).encode()


def with_claude(**changes):
    return request({"claude": {**CLAUDE, **changes}})


def answer(data, now=NOW):
    return quota_request.reply(data, now)


class Replies(unittest.TestCase):
    def test_the_two_vendors(self):
        got = answer(request())
        self.assertEqual(got["version"], 1)
        self.assertEqual(sorted(got["vendors"]), ["claude", "codex"])
        claude, codex = got["vendors"]["claude"], got["vendors"]["codex"]
        keys = {"elapsed_percent", "pace", "projected_percent", "runs_out_at", "verdict", "cannot_tell", "recent"}
        self.assertEqual(set(claude), keys)
        self.assertEqual(set(codex), keys)
        self.assertEqual(claude["verdict"], "under pace")
        self.assertEqual((claude["recent"]["points"], claude["recent"]["span_hours"]), (10, 10.0))
        self.assertEqual(codex["verdict"], "runs out before reset")
        self.assertIsNone(codex["recent"])

    def test_a_reading_that_cannot_be_told_has_no_recent(self):
        got = answer(with_claude(used_percent=None))["vendors"]["claude"]
        self.assertIsNotNone(got["cannot_tell"])
        self.assertIsNone(got["recent"])

    def test_no_vendors(self):
        self.assertEqual(answer(request({})), {"version": 1, "vendors": {}})

    def test_every_reading_may_be_null_and_a_row_may_hold_a_null_reset(self):
        self.assertIsNotNone(answer(request({"codex": NOTHING}))["vendors"]["codex"]["cannot_tell"])
        got = answer(with_claude(history=HISTORY + [[1797793900, 51, None]]))
        self.assertEqual(got["vendors"]["claude"]["recent"]["points"], 10)


class Refusals(unittest.TestCase):
    def assert_refused(self, word, data, now=NOW):
        self.assertEqual(answer(data, now), Error(word))
        self.assertIsInstance(answer(data, now), Error)

    def test_a_version_that_is_not_the_integer_1(self):
        for version in (2, "1", True, 1.0, None):
            with self.subTest(version=version):
                self.assert_refused("UNKNOWN_VERSION", request(version=version))
                self.assert_refused("UNKNOWN_VERSION", request(version=version, reset_seconds="x", vendors=[]))

    def test_each_invalid_request(self):
        good = request()
        cases = [
            ("not JSON", b"{"),
            ("not UTF-8", b"\xff"),
            ("empty", b""),
            ("not an object", b"[1]"),
            ("a duplicate key", good.replace(b'"version": 1', b'"version": 1, "version": 1')),
            ("a NaN literal", with_claude(used_percent=float("nan"))),
            ("an Infinity literal", with_claude(used_percent=float("inf"))),
            ("a missing key", json.dumps({"version": 1, "vendors": {}}).encode()),
            ("an extra key", request(extra=1)),
            ("an extra key beside a wrong version", request(version=2, extra=1)),
            ("reset_seconds null", request(reset_seconds=None)),
            ("reset_seconds a bool", request(reset_seconds=True)),
            ("vendors a list", request([])),
            ("another vendor", request({"other": CODEX})),
            ("a vendor that is not an object", request({"claude": None})),
            ("a vendor with a key missing", request({"claude": {"used_percent": 1}})),
            ("a vendor with an extra key", with_claude(extra=1)),
            ("used a string", with_claude(used_percent="52")),
            ("window a bool", with_claude(window_minutes=True)),
            ("resets_at a list", with_claude(resets_at=[])),
            ("history an object", with_claude(history={})),
            ("a row of two values", with_claude(history=[[1, 2]])),
            ("a row of four values", with_claude(history=[[1, 2, 3, 4]])),
            ("a row that is not a list", with_claude(history=[1])),
            ("a row value a string", with_claude(history=[[1, "2", 3]])),
        ]
        for name, data in cases:
            with self.subTest(name):
                self.assert_refused("INVALID_REQUEST", data)

    def test_a_number_no_float_can_hold_or_that_is_infinite_is_refused_wherever_it_is(self):
        unused = {**NOTHING, "history": None}
        for text in ("1e999", "-1e999", str(10**400)):
            places = [
                request({"codex": unused}, reset_seconds="@"),
                with_claude(used_percent="@"),
                with_claude(history=[[1, 2, "@"]]),
                request({"codex": {**unused, "resets_at": "@"}}),
            ]
            for data in places:
                with self.subTest(text=text[:8], data=data[:60]):
                    self.assert_refused("INVALID_REQUEST", data.replace(b'"@"', text.encode()))

    def test_a_result_that_is_not_finite_is_refused(self):
        vendor = {"used_percent": 50, "window_minutes": 1, "resets_at": 30, "history": [[0, 0, 30], [5e-324, 100, 30]]}
        self.assert_refused("INVALID_REQUEST", request({"claude": vendor}), now=1e-300)

    def test_more_than_the_limit_is_refused_first_and_the_limit_itself_is_read(self):
        data = request({})
        full = data + b" " * (quota_request.MAX_REQUEST_BYTES - len(data))
        self.assertEqual(quota_request.MAX_REQUEST_BYTES, 33554432)
        self.assertEqual(answer(full), {"version": 1, "vendors": {}})
        self.assert_refused("LIMIT", full + b" ")

    def test_the_fixed_sentence_of_each_word(self):
        self.assertEqual(
            {word: quota_request.refusal_line(word) for word in ("INVALID_REQUEST", "UNKNOWN_VERSION", "LIMIT")},
            {
                "INVALID_REQUEST": "quota refused: INVALID_REQUEST: no quota was answered; the request is not of "
                "the version 1 shape, or a number computed from it is not finite.",
                "UNKNOWN_VERSION": "quota refused: UNKNOWN_VERSION: no quota was answered; send a version 1 "
                "request, with version the integer 1.",
                "LIMIT": "quota refused: LIMIT: no quota was answered; send a request of at most 33554432 bytes.",
            },
        )


if __name__ == "__main__":
    unittest.main()
