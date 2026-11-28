import subprocess
import unittest

from helpers import make_repo, run_hook


def git_repo(config):
    repo = make_repo(config)
    (repo / ".git").rmdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    (repo / "f.txt").write_text("x\n", encoding="utf-8")
    return repo


class StopGateTest(unittest.TestCase):
    def test_off_by_default(self):
        repo = git_repo(None)
        self.assertEqual(run_hook("stop_gate.py", {"cwd": str(repo)}).stdout, "")

    def test_failing_check_blocks_stop(self):
        repo = git_repo({"hooks": {"stop_gate": "on"}, "check": "echo 3 failed && exit 1"})
        result = run_hook("stop_gate.py", {"cwd": str(repo)})
        self.assertEqual(result.json.get("decision"), "block")
        self.assertIn("3 failed", result.json["reason"])

    def test_check_may_be_an_argument_list(self):
        repo = git_repo({"hooks": {"stop_gate": "on"}, "check": ["sh", "-c", "echo boom; exit 3"]})
        result = run_hook("stop_gate.py", {"cwd": str(repo)})
        self.assertEqual(result.json.get("decision"), "block")
        self.assertIn("sh -c", result.json["reason"])

    def test_passing_check_allows_stop(self):
        repo = git_repo({"hooks": {"stop_gate": "on"}, "check": "true"})
        self.assertEqual(run_hook("stop_gate.py", {"cwd": str(repo)}).stdout, "")

    def test_loop_guard(self):
        repo = git_repo({"hooks": {"stop_gate": "on"}, "check": "exit 1"})
        self.assertEqual(run_hook("stop_gate.py", {"cwd": str(repo), "stop_hook_active": True}).stdout, "")

    def test_clean_tree_skips_check(self):
        repo = git_repo({"hooks": {"stop_gate": "on"}, "check": "exit 1"})
        subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init"], cwd=repo, check=True)
        self.assertEqual(run_hook("stop_gate.py", {"cwd": str(repo)}).stdout, "")


if __name__ == "__main__":
    unittest.main()
