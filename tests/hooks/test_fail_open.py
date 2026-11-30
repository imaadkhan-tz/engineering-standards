"""Every hook fails open the same way: exit 0, nothing on stdout, exactly one line on stderr."""

import json
import re
import unittest

from helpers import SCRIPTS, make_repo, run_script

HOOKS = sorted(set(re.findall(r"hooks/scripts/(\w+\.py)", (SCRIPTS.parent / "hooks.json").read_text(encoding="utf-8"))))


class FailOpenTest(unittest.TestCase):
    def assert_fails_open(self, script, stdin, expected):
        result = run_script(script, stdin=stdin, allow_stderr=True)
        self.assertEqual(result.code, 0)
        self.assertEqual(result.stdout, "")
        self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(len(result.stderr.strip().splitlines()), 1, result.stderr)
        self.assertIn(expected, result.stderr)

    def test_every_hook_is_covered(self):
        self.assertEqual(len(HOOKS), 9)

    def test_malformed_stdin(self):
        for script in HOOKS:
            for stdin in ("not json", "[]", "42", json.dumps({"tool_input": "rm -rf /"})):
                with self.subTest(script=script, stdin=stdin):
                    self.assert_fails_open(script, stdin, f"{script} skipped: malformed hook input")

    def test_unexpected_error_is_one_line(self):
        # agent_type gets guard_agents past its early return to the bad cwd.
        event = {"tool_name": "Bash", "agent_type": "standards:test-auditor", "cwd": ["not", "a", "path"]}
        for script in HOOKS:
            with self.subTest(script=script):
                self.assert_fails_open(script, json.dumps(event), f"{script} skipped after an error")

    def test_debug_mode_prints_the_traceback(self):
        result = run_script("guard_tests.py", stdin=json.dumps({"cwd": ["x"]}), allow_stderr=True,
                            env={"ENGINEERING_STANDARDS_DEBUG": "1"})
        self.assertEqual(result.code, 0)
        self.assertIn("Traceback", result.stderr)

    def test_empty_stdin_is_an_empty_event(self):
        repo = make_repo({"hooks": {"session_start": "off"}})
        for script in HOOKS:
            with self.subTest(script=script):
                result = run_script(script, stdin="", cwd=repo)
                self.assertEqual(result.code, 0)


if __name__ == "__main__":
    unittest.main()
