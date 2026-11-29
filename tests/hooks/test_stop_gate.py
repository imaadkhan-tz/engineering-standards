import itertools
import tempfile
import unittest
from pathlib import Path

from helpers import approve, git, git_repo, make_repo, run_hook, write_config

SESSIONS = itertools.count()


def gated_repo(check, approved=True):
    repo = git_repo({"hooks": {"stop_gate": "on"}, "check": check})
    if approved:
        approve(repo)
    return repo


def counter():
    """A file outside the repository that a check command appends to on every run."""
    return Path(tempfile.mkdtemp(prefix="es-check-runs-")) / "runs"


def counting_check(runs_file, exit_code=0):
    return ["sh", "-c", f"echo run >> '{runs_file}'; exit {exit_code}"]


def runs(runs_file):
    return len(runs_file.read_text(encoding="utf-8").splitlines()) if runs_file.exists() else 0


class StopGateTest(unittest.TestCase):
    def test_off_by_default(self):
        repo = git_repo(None)
        self.assertEqual(run_hook("stop_gate.py", {"cwd": str(repo)}).stdout, "")

    def test_failing_check_blocks_stop(self):
        repo = gated_repo(["sh", "-c", "echo 3 failed; exit 1"])
        (repo / "new.py").write_text("x = 1\n", encoding="utf-8")
        result = run_hook("stop_gate.py", {"cwd": str(repo)})
        self.assertEqual(result.json.get("decision"), "block")
        self.assertIn("3 failed", result.json["reason"])
        self.assertIn("sh -c", result.json["reason"])

    def test_string_check_runs_without_a_shell(self):
        repo = gated_repo("false")
        result = run_hook("stop_gate.py", {"cwd": str(repo)})
        self.assertEqual(result.json.get("decision"), "block")
        self.assertIn("`false` failed (exit 1)", result.json["reason"])

    def test_string_check_with_shell_syntax_is_not_run(self):
        probe = make_repo()
        repo = gated_repo(f"touch '{probe}/ran' && exit 1")
        result = run_hook("stop_gate.py", {"cwd": str(repo)})
        self.assertNotIn("decision", result.json)
        self.assertIn('["sh", "-c"', result.system_message)
        self.assertFalse((probe / "ran").exists())

    def test_passing_check_allows_stop(self):
        repo = gated_repo("true")
        self.assertEqual(run_hook("stop_gate.py", {"cwd": str(repo)}).stdout, "")

    def test_unapproved_check_is_not_run(self):
        probe = make_repo()
        repo = gated_repo(["sh", "-c", f"touch '{probe}/ran'; exit 1"], approved=False)
        result = run_hook("stop_gate.py", {"cwd": str(repo)})
        self.assertFalse((probe / "ran").exists(), "an unapproved check command ran")
        self.assertNotIn("decision", result.json)
        self.assertIn("/standards:doctor --approve", result.system_message)

    def test_missing_check_command_is_reported(self):
        repo = git_repo({"hooks": {"stop_gate": "on"}})
        self.assertIn("no 'check' command", run_hook("stop_gate.py", {"cwd": str(repo)}).system_message)

    def test_outside_git_the_check_always_runs(self):
        repo = make_repo({"hooks": {"stop_gate": "on"}, "check": ["false"]})
        approve(repo)
        self.assertEqual(run_hook("stop_gate.py", {"cwd": str(repo)}).json.get("decision"), "block")


class RetryTest(unittest.TestCase):
    def test_retry_reruns_the_check_and_allows_stop_when_it_still_fails(self):
        runs_file = counter()
        repo = gated_repo(["sh", "-c", f"echo run >> '{runs_file}'; echo still broken; exit 1"])
        result = run_hook("stop_gate.py", {"cwd": str(repo), "stop_hook_active": True})
        self.assertEqual(runs(runs_file), 1)
        self.assertNotIn("decision", result.json)
        self.assertIn("still failed (exit 1)", result.system_message)
        self.assertIn("still broken", result.system_message)

    def test_retry_that_passes_is_silent(self):
        repo = gated_repo(["sh", "-c", "test -f fixed"])
        first = run_hook("stop_gate.py", {"cwd": str(repo)})
        self.assertEqual(first.json.get("decision"), "block")
        (repo / "fixed").write_text("", encoding="utf-8")
        retry = run_hook("stop_gate.py", {"cwd": str(repo), "stop_hook_active": True})
        self.assertEqual(retry.stdout, "")


class SessionBaselineTest(unittest.TestCase):
    """The gate runs when the repository changed since the session started, commits included."""

    def setUp(self):
        self.session = f"s-baseline-{next(SESSIONS)}"
        self.runs = counter()
        self.repo = gated_repo(counting_check(self.runs))

    def start(self):
        result = run_hook("session_start.py", {"cwd": str(self.repo), "session_id": self.session, "source": "startup"})
        self.assertEqual(result.code, 0)

    def stop(self, **extra):
        return run_hook("stop_gate.py", {"cwd": str(self.repo), "session_id": self.session, **extra})

    def test_no_change_since_start_skips_the_check(self):
        self.start()
        self.assertEqual(self.stop().stdout, "")
        self.assertEqual(runs(self.runs), 0)

    def test_pre_existing_dirty_file_does_not_trigger_the_check(self):
        (self.repo / "scratch.txt").write_text("mine\n", encoding="utf-8")
        self.start()
        self.stop()
        self.assertEqual(runs(self.runs), 0)

    def test_a_commit_triggers_the_check_even_with_a_clean_tree(self):
        self.start()
        (self.repo / "f.txt").write_text("changed\n", encoding="utf-8")
        git(self.repo, "commit", "-qam", "change")
        self.assertEqual(git(self.repo, "status", "--porcelain").strip(), "")
        self.stop()
        self.assertEqual(runs(self.runs), 1)

    def test_editing_an_already_dirty_file_triggers_the_check(self):
        (self.repo / "f.txt").write_text("dirty before the session\n", encoding="utf-8")
        self.start()
        (self.repo / "f.txt").write_text("dirty before the session, edited during it\n", encoding="utf-8")
        self.stop()
        self.assertEqual(runs(self.runs), 1)

    def test_a_passing_state_is_not_checked_twice(self):
        self.start()
        (self.repo / "new.py").write_text("x = 1\n", encoding="utf-8")
        self.stop()
        self.stop()
        self.assertEqual(runs(self.runs), 1)
        (self.repo / "new.py").write_text("x = 22\n", encoding="utf-8")
        self.stop()
        self.assertEqual(runs(self.runs), 2)

    def test_artifacts_the_check_writes_do_not_retrigger_it(self):
        write_config(self.repo, {"hooks": {"stop_gate": "on"}, "check": ["sh", "-c", f"echo run >> '{self.runs}'; touch .coverage"]})
        git(self.repo, "commit", "-qam", "check writes coverage")
        approve(self.repo)
        self.start()
        (self.repo / "new.py").write_text("x = 1\n", encoding="utf-8")
        self.stop()
        self.stop()
        self.assertEqual(runs(self.runs), 1)

    def test_a_failure_is_checked_again_on_the_next_stop(self):
        write_config(self.repo, {"hooks": {"stop_gate": "on"}, "check": counting_check(self.runs, exit_code=1)})
        git(self.repo, "commit", "-qam", "failing check")
        approve(self.repo)
        self.start()
        (self.repo / "new.py").write_text("x = 1\n", encoding="utf-8")
        self.assertEqual(self.stop().json.get("decision"), "block")
        self.assertIn("still failed", self.stop(stop_hook_active=True).system_message)
        self.assertEqual(runs(self.runs), 2)

    def test_without_a_session_baseline_the_check_runs(self):
        self.stop()
        self.assertEqual(runs(self.runs), 1)


if __name__ == "__main__":
    unittest.main()
