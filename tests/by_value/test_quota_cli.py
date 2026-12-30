"""The `quota` command, run as a caller runs it: from a copy that holds only `tally/`, with no site packages.

On the commit before the command, argparse refuses `quota`, so every test fails by assertion.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tally.core import environment

ROOT = Path(__file__).resolve().parents[2]
NOW = "1797793981"
LIMIT = 33554432
RESET = 1797973200
CLAUDE = {"used_percent": 52, "window_minutes": 10080, "resets_at": RESET,
          "history": [[1797757200, 40, RESET + 1800], [1797793200, 50, RESET]]}
CODEX = {"used_percent": 90, "window_minutes": 10080, "resets_at": RESET, "history": None}
REQUEST = json.dumps({"version": 1, "reset_seconds": 3600, "vendors": {"claude": CLAUDE, "codex": CODEX}}).encode()


class Command(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        work = Path(folder.name)
        self.copy = work / "copy"
        shutil.copytree(ROOT / "tally", self.copy / "tally", ignore=shutil.ignore_patterns("__pycache__"))
        self.home, self.cwd = work / "home", work / "cwd"
        self.home.mkdir()
        self.cwd.mkdir()

    def run_quota(self, data, *arguments):
        env = environment.git_environment(os.environ, os.devnull)
        env["PYTHONPATH"] = str(self.copy)
        env["HOME"] = str(self.home)
        return subprocess.run(
            [sys.executable, "-S", "-P", "-B", "-m", "tally.shell.cli", "quota", *arguments],
            input=data, capture_output=True, env=env, cwd=self.cwd, timeout=60,
        )

    def assert_answered(self, data):
        result = self.run_quota(data, "--now", NOW)
        self.assertEqual((result.returncode, result.stderr), (0, b""))
        self.assertEqual(result.stdout.count(b"\n"), 1)
        return json.loads(result.stdout)

    def test_a_request_is_answered_on_one_line(self):
        got = self.assert_answered(REQUEST)
        claude, codex = got["vendors"]["claude"], got["vendors"]["codex"]
        self.assertEqual((claude["verdict"], claude["recent"]["points"]), ("under pace", 10))
        self.assertEqual((codex["verdict"], codex["recent"]), ("runs out before reset", None))

    def test_a_request_of_exactly_the_limit_is_answered(self):
        self.assert_answered(REQUEST + b" " * (LIMIT - len(REQUEST)))

    def test_each_refusal_is_one_line_and_no_reply(self):
        cases = [
            ("INVALID_REQUEST", b"{"),
            ("UNKNOWN_VERSION", REQUEST.replace(b'"version": 1', b'"version": 2')),
            ("LIMIT", REQUEST + b" " * (LIMIT + 1 - len(REQUEST))),
        ]
        for word, data in cases:
            with self.subTest(word):
                result = self.run_quota(data, "--now", NOW)
                self.assertEqual((result.returncode, result.stdout), (1, b""))
                self.assertEqual(result.stderr.count(b"\n"), 1)
                self.assertTrue(result.stderr.startswith(f"quota refused: {word}: ".encode()), result.stderr)

    def test_usage_errors_exit_2(self):
        cases = [
            (), ("--now", "nan"), ("--now", "inf"), ("--now", "soon"), ("--now", NOW, "--now", NOW),
            ("--no", NOW), ("--now", NOW, "--db", "x"),
        ]
        for arguments in cases:
            with self.subTest(arguments=arguments):
                result = self.run_quota(REQUEST, *arguments)
                self.assertEqual((result.returncode, result.stdout), (2, b""))
                self.assertNotIn(b"invalid choice", result.stderr)  # the command itself is known

    def test_nothing_is_written_to_the_working_folder_or_home(self):
        self.assert_answered(REQUEST)
        self.assertEqual((list(self.cwd.iterdir()), list(self.home.iterdir())), ([], []))


if __name__ == "__main__":
    unittest.main()
