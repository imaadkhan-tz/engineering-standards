import os
import shutil
import unittest

from helpers import make_repo, run_hook

HAS_RUFF = shutil.which("ruff") is not None


class PostEditCheckTest(unittest.TestCase):
    def event(self, repo, path):
        return {"hook_event_name": "PostToolUse", "tool_name": "Edit", "cwd": str(repo),
                "tool_input": {"file_path": str(path)}}

    @unittest.skipUnless(HAS_RUFF, "ruff not installed")
    def test_lint_failure_is_fed_back_with_exit_2(self):
        repo = make_repo({"python_type_checker": "none"})
        target = repo / "bad.py"
        target.write_text("import os\n", encoding="utf-8")
        result = run_hook("post_edit_check.py", self.event(repo, target))
        self.assertEqual(result.code, 2)
        self.assertIn("F401", result.stderr)

    @unittest.skipUnless(HAS_RUFF, "ruff not installed")
    def test_clean_file_passes_silently(self):
        repo = make_repo({"python_type_checker": "none"})
        target = repo / "good.py"
        target.write_text('def add(a: int, b: int) -> int:\n    return a + b\n', encoding="utf-8")
        result = run_hook("post_edit_check.py", self.event(repo, target))
        self.assertEqual(result.code, 0, result.stderr)

    def test_missing_tools_are_skipped_not_failed(self):
        repo = make_repo()
        target = repo / "x.py"
        target.write_text("import os\n", encoding="utf-8")
        env_path = os.environ.get("PATH", "")
        try:
            os.environ["PATH"] = "/nonexistent"
            result = run_hook("post_edit_check.py", self.event(repo, target))
        finally:
            os.environ["PATH"] = env_path
        self.assertEqual(result.code, 0)

    def test_configured_command_for_other_extensions(self):
        repo = make_repo({"post_edit_commands": {".cs": ["false"]}})
        target = repo / "A.cs"
        target.write_text("class A {}\n", encoding="utf-8")
        result = run_hook("post_edit_check.py", self.event(repo, target))
        self.assertEqual(result.code, 2)

    def test_off_mode(self):
        repo = make_repo({"hooks": {"post_edit_check": "off"}})
        target = repo / "bad.py"
        target.write_text("import os\n", encoding="utf-8")
        self.assertEqual(run_hook("post_edit_check.py", self.event(repo, target)).code, 0)


if __name__ == "__main__":
    unittest.main()
