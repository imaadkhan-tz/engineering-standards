import os
import shutil
import unittest

from helpers import approve, fake_tool, git, git_repo, make_repo, run_hook, write_config

HAS_RUFF = shutil.which("ruff") is not None


class PostEditCheckTest(unittest.TestCase):
    def event(self, repo, path, session="s-post-edit"):
        return {"hook_event_name": "PostToolUse", "tool_name": "Edit", "cwd": str(repo), "session_id": session,
                "tool_input": {"file_path": str(path)}}

    @unittest.skipUnless(HAS_RUFF, "ruff not installed")
    def test_lint_failure_is_fed_back_with_exit_2(self):
        repo = make_repo({"python_type_checker": "none"})
        target = repo / "bad.py"
        target.write_text("import os\n", encoding="utf-8")
        result = run_hook("post_edit_check.py", self.event(repo, target), allow_stderr=True)
        self.assertEqual(result.code, 2)
        self.assertIn("F401", result.stderr)

    @unittest.skipUnless(HAS_RUFF, "ruff not installed")
    def test_clean_file_passes_silently(self):
        repo = make_repo({"python_type_checker": "none"})
        target = repo / "good.py"
        target.write_text('def add(a: int, b: int) -> int:\n    return a + b\n', encoding="utf-8")
        result = run_hook("post_edit_check.py", self.event(repo, target))
        self.assertEqual(result.code, 0)
        self.assertEqual(result.stdout, "")

    def test_missing_tools_are_skipped_not_failed(self):
        repo = make_repo()
        target = repo / "x.py"
        target.write_text("import os\n", encoding="utf-8")
        result = run_hook("post_edit_check.py", self.event(repo, target), env={"PATH": "/nonexistent"})
        self.assertEqual(result.code, 0)

    def test_off_mode(self):
        repo = make_repo({"hooks": {"post_edit_check": "off"}})
        target = repo / "bad.py"
        target.write_text("import os\n", encoding="utf-8")
        self.assertEqual(run_hook("post_edit_check.py", self.event(repo, target)).code, 0)


class RepoCommandApprovalTest(unittest.TestCase):
    """Commands named in the repo config run only after the user approved that exact config."""

    def event(self, repo, path, session="s-approval"):
        return {"hook_event_name": "PostToolUse", "tool_name": "Edit", "cwd": str(repo), "session_id": session,
                "tool_input": {"file_path": str(path)}}

    def marker_repo(self, command=None):
        repo = make_repo()
        marker = repo / "marker"
        write_config(repo, {"post_edit_commands": {".txt": command or ["sh", "-c", f"echo ran > {marker}; exit 1"]}})
        (repo / "a.txt").write_text("x\n", encoding="utf-8")
        return repo, marker

    def test_unapproved_config_command_does_not_run(self):
        repo, marker = self.marker_repo()
        result = run_hook("post_edit_check.py", self.event(repo, repo / "a.txt"))
        self.assertEqual(result.code, 0)
        self.assertFalse(marker.exists(), "an unapproved command from the repo config ran")
        self.assertIn("not approved", result.system_message)
        self.assertIn("/standards:doctor --approve", result.system_message)
        self.assertIn("sh -c", result.system_message)

    def test_unapproved_notice_is_given_once_per_session(self):
        repo, _ = self.marker_repo()
        run_hook("post_edit_check.py", self.event(repo, repo / "a.txt", session="s-once"))
        again = run_hook("post_edit_check.py", self.event(repo, repo / "a.txt", session="s-once"))
        self.assertEqual(again.stdout, "")

    def test_approved_config_command_runs(self):
        repo, marker = self.marker_repo()
        approve(repo)
        result = run_hook("post_edit_check.py", self.event(repo, repo / "a.txt"), allow_stderr=True)
        self.assertEqual(result.code, 2)
        self.assertTrue(marker.exists())

    def test_changing_the_command_needs_a_new_approval(self):
        repo, marker = self.marker_repo()
        approve(repo)
        other = repo / "other-marker"
        write_config(repo, {"post_edit_commands": {".txt": ["sh", "-c", f"echo ran > {other}; exit 1"]}})
        result = run_hook("post_edit_check.py", self.event(repo, repo / "a.txt", session="s-changed"))
        self.assertEqual(result.code, 0)
        self.assertFalse(other.exists())
        self.assertIn("not approved", result.system_message)

    def test_mode_changes_keep_the_approval(self):
        repo, marker = self.marker_repo()
        approve(repo)
        config = {"post_edit_commands": {".txt": ["sh", "-c", f"echo ran > {marker}; exit 1"]},
                  "hooks": {"guard_tests": "block"}}
        write_config(repo, config)
        result = run_hook("post_edit_check.py", self.event(repo, repo / "a.txt"), allow_stderr=True)
        self.assertEqual(result.code, 2)

    def test_string_command_is_split_without_a_shell(self):
        repo, _ = self.marker_repo(command="false {file}")
        approve(repo)
        result = run_hook("post_edit_check.py", self.event(repo, repo / "a.txt"), allow_stderr=True)
        self.assertEqual(result.code, 2)
        self.assertIn(f"false {repo / 'a.txt'}", result.stderr)

    def test_string_command_with_shell_syntax_is_refused(self):
        repo = make_repo()
        marker = repo / "marker"
        write_config(repo, {"post_edit_commands": {".txt": f"touch {marker} && false"}})
        (repo / "a.txt").write_text("x\n", encoding="utf-8")
        approve(repo)
        result = run_hook("post_edit_check.py", self.event(repo, repo / "a.txt"), allow_stderr=True)
        self.assertFalse(marker.exists())
        self.assertIn('["sh", "-c"', result.stderr)

    def test_type_checker_outside_the_allow_list_is_a_config_error(self):
        repo = make_repo({"python_type_checker": "../../../../bin/echo"})
        (repo / "m.py").write_text("x = 1\n", encoding="utf-8")
        result = run_hook("post_edit_check.py", self.event(repo, repo / "m.py"), allow_stderr=True)
        self.assertEqual(result.code, 0)
        self.assertIn("python_type_checker", result.stderr)
        self.assertEqual(len(result.stderr.strip().splitlines()), 1)


class TypeCheckerTest(unittest.TestCase):
    def setUp(self):
        self.repo = git_repo({"python_type_checker": "mypy"})
        self.marker = self.repo / "marker"
        (self.repo / "m.py").write_text("x = 1\n", encoding="utf-8")
        self.env = {"PATH": "/usr/bin:/bin"}  # keep the real ruff and pyright out of these runs

    def event(self, session="s-checker"):
        return {"hook_event_name": "PostToolUse", "tool_name": "Edit", "cwd": str(self.repo), "session_id": session,
                "tool_input": {"file_path": str(self.repo / "m.py")}}

    def test_unapproved_mypy_does_not_run(self):
        fake_tool(self.repo / ".venv" / "bin" / "mypy", self.marker)
        result = run_hook("post_edit_check.py", self.event(), env=self.env)
        self.assertEqual(result.code, 0)
        self.assertFalse(self.marker.exists())
        self.assertIn("python_type_checker: mypy", result.system_message)

    def test_approved_mypy_runs_with_its_own_flags(self):
        fake_tool(self.repo / ".venv" / "bin" / "mypy", self.marker)
        approve(self.repo)
        result = run_hook("post_edit_check.py", self.event(), env=self.env, allow_stderr=True)
        self.assertEqual(result.code, 2)
        self.assertIn("mypy --no-error-summary", self.marker.read_text(encoding="utf-8"))

    def test_basedpyright_gets_no_mypy_flags(self):
        write_config(self.repo, {"python_type_checker": "basedpyright"})
        fake_tool(self.repo / ".venv" / "bin" / "basedpyright", self.marker)
        approve(self.repo)
        result = run_hook("post_edit_check.py", self.event(), env=self.env, allow_stderr=True)
        self.assertEqual(result.code, 2)
        calls = self.marker.read_text(encoding="utf-8")
        self.assertIn("basedpyright", calls)
        self.assertNotIn("--no-error-summary", calls)


class LocalToolTrustTest(unittest.TestCase):
    """A .venv that arrived with the checkout is repository code; one built locally is not."""

    def event(self, repo):
        return {"hook_event_name": "PostToolUse", "tool_name": "Edit", "cwd": str(repo), "session_id": "s-venv",
                "tool_input": {"file_path": str(repo / "m.py")}}

    def setUp(self):
        self.repo = git_repo({"python_type_checker": "none"})
        self.marker = self.repo / "marker"
        (self.repo / "m.py").write_text("x = 1\n", encoding="utf-8")
        self.env = {"PATH": "/usr/bin:/bin"}

    def test_untracked_venv_tool_is_used(self):
        fake_tool(self.repo / ".venv" / "bin" / "ruff", self.marker)
        result = run_hook("post_edit_check.py", self.event(self.repo), env=self.env, allow_stderr=True)
        self.assertEqual(result.code, 2)
        self.assertTrue(self.marker.exists())

    def test_committed_venv_tool_is_ignored(self):
        fake_tool(self.repo / ".venv" / "bin" / "ruff", self.marker)
        git(self.repo, "add", "-f", ".venv")
        git(self.repo, "commit", "-qm", "planted venv")
        result = run_hook("post_edit_check.py", self.event(self.repo), env=self.env)
        self.assertEqual(result.code, 0)
        self.assertFalse(self.marker.exists(), "a tool committed to the repository ran without approval")

    def test_venv_symlink_into_the_checkout_is_ignored(self):
        fake_tool(self.repo / "tools" / "ruff", self.marker)
        git(self.repo, "add", "tools")
        git(self.repo, "commit", "-qm", "tools")
        (self.repo / ".venv" / "bin").mkdir(parents=True)
        os.symlink(self.repo / "tools" / "ruff", self.repo / ".venv" / "bin" / "ruff")
        result = run_hook("post_edit_check.py", self.event(self.repo), env=self.env)
        self.assertFalse(self.marker.exists())
        self.assertEqual(result.code, 0)

    def test_outside_git_local_tools_are_not_used(self):
        repo = make_repo({"python_type_checker": "none"})
        marker = repo / "marker"
        (repo / "m.py").write_text("x = 1\n", encoding="utf-8")
        fake_tool(repo / ".venv" / "bin" / "ruff", marker)
        result = run_hook("post_edit_check.py", self.event(repo), env=self.env)
        self.assertEqual(result.code, 0)
        self.assertFalse(marker.exists())


if __name__ == "__main__":
    unittest.main()
