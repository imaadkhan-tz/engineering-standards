import json
import unittest

from helpers import HOME, approve, make_repo, run_script

CONFIG = {"post_edit_commands": {".cs": ["dotnet", "build", "--no-restore"]}, "python_type_checker": "mypy",
          "hooks": {"stop_gate": "on"}, "check": "make check"}


def store():
    path = HOME / ".claude" / "engineering-standards" / "approved.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


class ApproveTest(unittest.TestCase):
    def test_status_lists_every_command_and_changes_nothing(self):
        repo = make_repo(CONFIG)
        result = run_script("approve.py", [str(repo)])
        self.assertEqual(result.code, 0)
        for expected in ("post_edit_commands[.cs]: dotnet build --no-restore", "python_type_checker: mypy",
                         "check (stop_gate): make check", "not approved"):
            self.assertIn(expected, result.stdout)
        self.assertNotIn(str((repo / ".claude" / "engineering-standards.json").resolve()), store())

    def test_approve_records_a_hash_outside_the_repository(self):
        repo = make_repo(CONFIG)
        approve(repo)
        record = store()[str((repo / ".claude" / "engineering-standards.json").resolve())]
        self.assertEqual(len(record["sha256"]), 64)
        self.assertIn("Status: approved.", run_script("approve.py", [str(repo)]).stdout)
        self.assertEqual(sorted(p.name for p in (repo / ".claude").iterdir()), ["engineering-standards.json"])

    def test_revoke(self):
        repo = make_repo(CONFIG)
        approve(repo)
        self.assertIn("Revoked", run_script("approve.py", ["--revoke", str(repo)]).stdout)
        self.assertIn("not approved", run_script("approve.py", [str(repo)]).stdout)

    def test_nothing_to_approve_for_built_in_checks(self):
        repo = make_repo({"python_type_checker": "pyright", "check": "make check"})
        self.assertIn("no commands to approve", run_script("approve.py", [str(repo)]).stdout)

    def test_invalid_config_is_not_approved(self):
        repo = make_repo({"python_type_checker": "/bin/sh"})
        result = run_script("approve.py", ["--approve", str(repo)], allow_stderr=True)
        self.assertEqual(result.code, 1)
        self.assertEqual(store().get(str((repo / ".claude" / "engineering-standards.json").resolve())), None)


class DoctorTest(unittest.TestCase):
    def doctor(self, repo, *args):
        return run_script("doctor.py", [*args, str(repo)], env={"PATH": "/usr/bin:/bin"})

    def row(self, output, item):
        return [line for line in output.splitlines() if f"] {item}" in line]

    def test_doctor_approve_records_the_same_approval_the_hooks_read(self):
        repo = make_repo(CONFIG)
        result = self.doctor(repo, "--approve")
        self.assertEqual(result.code, 0)
        self.assertIn("Approved.", result.stdout)
        self.assertIn("Status: approved.", run_script("approve.py", [str(repo)]).stdout)

    def test_doctor_reports_unapproved_commands(self):
        repo = make_repo(CONFIG)
        output = self.doctor(repo).stdout
        self.assertTrue(self.row(output, "unapproved command"))
        self.assertIn("/standards:doctor --approve", output)
        approve(repo)
        output = self.doctor(repo).stdout
        self.assertFalse(self.row(output, "unapproved command"))
        self.assertTrue(self.row(output, "approved command"))

    def test_steering_file_thresholds_match_the_skill(self):
        repo = make_repo({})
        for lines, status in ((60, "ok"), (61, "warn"), (100, "warn"), (101, "fail")):
            with self.subTest(lines=lines):
                (repo / "CLAUDE.md").write_text("line\n" * lines, encoding="utf-8")
                (row,) = self.row(self.doctor(repo).stdout, "CLAUDE.md")
                self.assertIn(f"[{status:4}]", row)

    def test_shell_syntax_in_check_is_a_fail(self):
        repo = make_repo({"hooks": {"stop_gate": "on"}, "check": "make lint && make test"})
        (row,) = self.row(self.doctor(repo).stdout, "check")
        self.assertIn("[fail]", row)


if __name__ == "__main__":
    unittest.main()
