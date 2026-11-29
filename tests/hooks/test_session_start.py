import json
import unittest

from helpers import HOME, SCRIPTS, approve, git_repo, make_repo, run_hook


class SessionStartTest(unittest.TestCase):
    def test_injects_core_rules_as_additional_context(self):
        repo = make_repo()
        result = run_hook("session_start.py", {"hook_event_name": "SessionStart", "cwd": str(repo)})
        self.assertEqual(result.code, 0)
        core = (SCRIPTS.parents[1] / "core" / "CORE.md").read_text(encoding="utf-8")
        self.assertEqual(result.json["hookSpecificOutput"]["hookEventName"], "SessionStart")
        self.assertEqual(result.context, core)
        self.assertNotIn("systemMessage", result.json)

    def test_respects_off_mode(self):
        repo = make_repo({"hooks": {"session_start": "off"}})
        result = run_hook("session_start.py", {"cwd": str(repo)})
        self.assertEqual(result.code, 0)
        self.assertEqual(result.stdout, "")

    def test_resume_does_not_inject_the_rules_twice(self):
        repo = make_repo()
        result = run_hook("session_start.py", {"cwd": str(repo), "source": "resume", "session_id": "s-resume"})
        self.assertEqual(result.stdout, "")

    def test_invalid_config_fails_open_with_one_line(self):
        repo = make_repo({"hooks": {"session_start": "sometimes"}})
        result = run_hook("session_start.py", {"cwd": str(repo)}, allow_stderr=True)
        self.assertEqual(result.code, 0)
        self.assertIn("expected one of", result.stderr)
        self.assertEqual(len(result.stderr.strip().splitlines()), 1)

    def test_core_is_within_its_line_budget(self):
        core = (SCRIPTS.parents[1] / "core" / "CORE.md").read_text(encoding="utf-8")
        self.assertLessEqual(len(core.splitlines()), 60)


class ApprovalNoticeTest(unittest.TestCase):
    CONFIG = {"post_edit_commands": {".cs": ["dotnet", "build", "--no-restore"]}}

    def test_unapproved_commands_are_shown_to_the_user(self):
        repo = make_repo(self.CONFIG)
        result = run_hook("session_start.py", {"cwd": str(repo), "session_id": "s-notice"})
        self.assertIn("dotnet build --no-restore", result.system_message)
        self.assertIn("/standards:doctor --approve", result.system_message)
        self.assertTrue(result.context, "the rules are still injected")

    def test_approved_commands_are_not_mentioned(self):
        repo = make_repo(self.CONFIG)
        approve(repo)
        result = run_hook("session_start.py", {"cwd": str(repo), "session_id": "s-approved"})
        self.assertNotIn("systemMessage", result.json)

    def test_default_type_checker_and_off_stop_gate_need_no_approval(self):
        repo = make_repo({"python_type_checker": "pyright", "check": "make check", "hooks": {"stop_gate": "off"}})
        result = run_hook("session_start.py", {"cwd": str(repo), "session_id": "s-template"})
        self.assertNotIn("systemMessage", result.json)


class BaselineTest(unittest.TestCase):
    def session_file(self, session):
        return HOME / ".claude" / "engineering-standards" / "sessions" / f"{session}.json"

    def test_records_the_starting_state_when_the_stop_gate_is_on(self):
        repo = git_repo({"hooks": {"stop_gate": "on"}, "check": ["true"]})
        approve(repo)
        run_hook("session_start.py", {"cwd": str(repo), "session_id": "s-base", "source": "startup"})
        state = json.loads(self.session_file("s-base").read_text(encoding="utf-8"))
        (baseline,) = state["baselines"].values()
        self.assertEqual(set(baseline), {"head", "tree"})
        self.assertEqual(len(baseline["head"]), 40)

    def test_a_later_start_keeps_the_first_baseline(self):
        repo = git_repo({"hooks": {"stop_gate": "on"}, "check": ["true"]})
        run_hook("session_start.py", {"cwd": str(repo), "session_id": "s-keep", "source": "startup"}, allow_stderr=False)
        first = self.session_file("s-keep").read_text(encoding="utf-8")
        (repo / "new.txt").write_text("x\n", encoding="utf-8")
        run_hook("session_start.py", {"cwd": str(repo), "session_id": "s-keep", "source": "compact"})
        self.assertEqual(json.loads(self.session_file("s-keep").read_text(encoding="utf-8"))["baselines"],
                         json.loads(first)["baselines"])

    def test_session_ids_cannot_escape_the_state_directory(self):
        repo = git_repo({"hooks": {"stop_gate": "on"}, "check": ["true"]})
        run_hook("session_start.py", {"cwd": str(repo), "session_id": "../../evil", "source": "startup"})
        self.assertFalse((HOME / ".claude" / "evil.json").exists())
        self.assertTrue(self.session_file("evil").exists())


if __name__ == "__main__":
    unittest.main()
