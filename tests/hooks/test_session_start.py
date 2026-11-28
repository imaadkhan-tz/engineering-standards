import unittest

from helpers import SCRIPTS, make_repo, run_hook


class SessionStartTest(unittest.TestCase):
    def test_injects_core_rules_as_additional_context(self):
        repo = make_repo()
        result = run_hook("session_start.py", {"hook_event_name": "SessionStart", "cwd": str(repo)})
        self.assertEqual(result.code, 0, result.stderr)
        core = (SCRIPTS.parents[1] / "core" / "CORE.md").read_text(encoding="utf-8")
        self.assertEqual(result.json["hookSpecificOutput"]["hookEventName"], "SessionStart")
        self.assertEqual(result.context, core)

    def test_respects_off_mode(self):
        repo = make_repo({"hooks": {"session_start": "off"}})
        result = run_hook("session_start.py", {"cwd": str(repo)})
        self.assertEqual(result.code, 0)
        self.assertEqual(result.stdout, "")

    def test_invalid_config_fails_open_with_a_notice(self):
        repo = make_repo({"hooks": {"session_start": "sometimes"}})
        result = run_hook("session_start.py", {"cwd": str(repo)})
        self.assertEqual(result.code, 0)
        self.assertIn("expected one of", result.stderr)

    def test_core_is_within_its_line_budget(self):
        core = (SCRIPTS.parents[1] / "core" / "CORE.md").read_text(encoding="utf-8")
        self.assertLessEqual(len(core.splitlines()), 60)


if __name__ == "__main__":
    unittest.main()
