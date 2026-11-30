import tempfile
import unittest
from pathlib import Path

from helpers import git, git_repo, make_repo, run_hook

REVIEWER = "standards:security-reviewer"
TESTER = "standards:adversarial-tester"
AUDITOR = "standards:test-auditor"


def shell(repo, command, agent=REVIEWER, tool="Bash"):
    event = {"hook_event_name": "PreToolUse", "tool_name": tool, "cwd": str(repo),
             "tool_input": {"command": command}}
    if agent:
        event["agent_type"] = agent
    return event


def write(repo, path, agent=REVIEWER, tool="Write"):
    key = "notebook_path" if tool == "NotebookEdit" else "file_path"
    event = {"hook_event_name": "PreToolUse", "tool_name": tool, "cwd": str(repo),
             "tool_input": {key: str(path), "content": "x"}}
    if agent:
        event["agent_type"] = agent
    return event


class GuardAgentsTest(unittest.TestCase):
    def setUp(self):
        self.repo = make_repo()
        self.scratch = Path(tempfile.mkdtemp(prefix="es-scratch-"))

    def guard(self, event, repo=None):
        return run_hook("guard_agents.py", event, cwd=repo or self.repo)

    def assert_blocked(self, event, needle=None):
        result = self.guard(event)
        self.assertEqual(result.decision, "deny", event)
        self.assertIn("engineering-standards:", result.reason)
        if needle:
            self.assertIn(needle, result.reason)
        return result

    def assert_allowed(self, event):
        result = self.guard(event)
        self.assertEqual(result.stdout, "", event)

    def test_reviewer_cannot_edit_the_repository(self):
        for tool in ("Edit", "Write", "MultiEdit"):
            with self.subTest(tool=tool):
                self.assert_blocked(write(self.repo, self.repo / "src" / "app.py", tool=tool),
                                    "read-only reviewer")
        self.assert_blocked(write(self.repo, self.repo / "nb.ipynb", tool="NotebookEdit"))
        self.assert_blocked(write(self.repo, "src/relative.py"))

    def test_reviewer_shell_writes_in_the_repository_are_blocked(self):
        commands = [
            "echo 'x = 1' > src/app.py",
            "printf x >> README.md",
            "cat > notes.md <<'EOF'\nfindings\nEOF",
            "sed -i 's/timeout=5/timeout=50/' src/client.py",
            "sed -i.bak -e 's/a/b/' src/client.py",
            "tee src/out.txt < /dev/null",
            "rm src/legacy.py",
            "mv src/a.py src/b.py",
            "touch src/__init__.py",
            "cp /tmp/patched.py src/app.py",
            "git commit -am 'fix'",
            "git stash",
            "git checkout -- src/app.py",
            "git -C . add -A",
            "git apply fix.patch",
            "git branch -D feature",
            "git config user.name x",
            "ruff format .",
            "uv run ruff check --fix src",
            "black src/app.py",
            "dotnet format",
            "dotnet add package Polly",
            "uv add httpx",
            "uv lock",
            "cd src && echo x > a.py",
            "(cd src && touch b.py)",
            "f=src/app.py; sed -i 's/a/b/' \"$f\"",
            "bash -c 'echo x >> src/b.py'",
            "pytest -q && echo done > STATUS",
        ]
        for command in commands:
            with self.subTest(command=command):
                self.assert_blocked(shell(self.repo, command))

    def test_reviewer_reads_runs_and_scratches_outside(self):
        commands = [
            "git diff main...HEAD",
            "git log --oneline -5",
            "git status --short",
            "git stash list",
            "git apply --check fix.patch",
            "git branch --show-current",
            "git config --get user.name",
            "git worktree add --detach /tmp/tree abc123",
            "git worktree remove --force /tmp/tree",
            "pytest -q 2>&1 | tail -20",
            "uv run pytest tests/test_api.py -x > /tmp/out.txt 2>&1",
            "dotnet test --no-build 2>&1 | tail",
            "ruff check src",
            "ruff format --check .",
            "dotnet format --verify-no-changes",
            "uv lock --check",
            f"echo 'print(1)' > {self.scratch}/repro.py && python {self.scratch}/repro.py",
            f"cat > {self.scratch}/repro.py <<'EOF'\nopen('src/app.py', 'w')\nEOF",
            "rg -n 'timeout' src > /dev/null",
            "grep -rn TODO src 2>/dev/null",
            "d=$(mktemp -d) && echo x > \"$d/probe.txt\"",
            "echo 'rm -rf src' | wc -c",
        ]
        for command in commands:
            with self.subTest(command=command):
                self.assert_allowed(shell(self.repo, command))
        self.assert_allowed(write(self.repo, self.scratch / "repro.py"))

    def test_adversarial_tester_writes_only_test_files(self):
        for path in ("tests/test_probe.py", "tests/conftest.py", "test/unit/test_x.py", "pkg/test_cancel.py",
                     "pkg/cancel_test.py", "Orders.Tests/RefundProbes.cs", "src/__tests__/probe.py"):
            with self.subTest(path=path):
                self.assert_allowed(write(self.repo, self.repo / path, agent=TESTER))
        for path in ("src/app.py", "pyproject.toml", "uv.lock", ".github/workflows/ci.yml", "Orders/Refund.cs"):
            with self.subTest(path=path):
                self.assert_blocked(write(self.repo, self.repo / path, agent=TESTER), "test files")
        self.assert_allowed(shell(self.repo, "mkdir -p tests/probes && touch tests/probes/test_a.py", agent=TESTER))
        self.assert_allowed(shell(self.repo, "rm tests/test_probe_scratch.py", agent=TESTER))
        self.assert_blocked(shell(self.repo, "echo x >> src/app.py", agent=TESTER))
        self.assert_blocked(shell(self.repo, "git add tests/test_probe.py", agent=TESTER))
        self.assert_blocked(shell(self.repo, "uv add hypothesis", agent=TESTER))

    def test_adversarial_tester_may_write_in_a_dotnet_test_project(self):
        project = self.repo / "src" / "Orders.Specs.Acceptance"
        project.mkdir(parents=True)
        (project / "Orders.Specs.Acceptance.csproj").write_text(
            '<Project><ItemGroup><PackageReference Include="xunit" /></ItemGroup></Project>', encoding="utf-8")
        self.assert_allowed(write(self.repo, project / "RefundProbes.cs", agent=TESTER))
        app = self.repo / "src" / "Orders"
        app.mkdir(parents=True)
        (app / "Orders.csproj").write_text("<Project />", encoding="utf-8")
        self.assert_blocked(write(self.repo, app / "Refund.cs", agent=TESTER))

    def test_test_auditor_may_copy_tests_into_its_throwaway_worktree(self):
        repo = git_repo()
        tree = Path(tempfile.mkdtemp(prefix="es-revert-")) / "base"
        git(repo, "worktree", "add", "-q", "--detach", str(tree), "HEAD")
        (tree / "tests").mkdir()
        self.assertTrue((tree / ".git").is_file())
        allowed = [
            f"cp {repo}/tests/test_refund.py {tree}/tests/",
            f"cp -r {repo}/tests/new {tree}/tests/",
            "d=$(mktemp -d) && git worktree add --detach \"$d\" HEAD && cp tests/test_a.py \"$d/tests/\"",
        ]
        for command in allowed:
            with self.subTest(command=command):
                result = self.guard(shell(repo, command, agent=AUDITOR), repo=repo)
                self.assertEqual(result.stdout, "")
        blocked = [
            f"cp {repo}/src/app.py {tree}/src/app.py",
            f"cp {tree}/tests/test_refund.py {repo}/tests/",
            f"git -C {tree} checkout HEAD~1",
        ]
        for command in blocked:
            with self.subTest(command=command):
                result = self.guard(shell(repo, command, agent=AUDITOR), repo=repo)
                self.assertEqual(result.decision, "deny")
                self.assertIn("throwaway worktree", result.reason)
        # Reviewers get no such exception.
        result = self.guard(shell(repo, f"cp {repo}/tests/test_refund.py {tree}/tests/"), repo=repo)
        self.assertEqual(result.decision, "deny")

    def test_powershell_writes_are_checked(self):
        blocked = [
            "Set-Content -Path .\\src\\App.cs -Value 'x'",
            "Set-Content src\\App.cs 'x'",
            "Add-Content README.md 'x'",
            "'x' | Out-File -FilePath src\\notes.txt",
            "New-Item -ItemType File -Path src -Name Probe.cs",
            "Remove-Item src\\Old.cs, src\\Older.cs -Force",
            "Move-Item -Path src\\A.cs -Destination src\\B.cs",
            "dotnet test *> results.txt",
            "git commit -am wip",
            "dotnet format",
            "cd src; Set-Content App.cs 'x'",
        ]
        for command in blocked:
            with self.subTest(command=command):
                self.assert_blocked(shell(self.repo, command, tool="PowerShell"))
        allowed = [
            "dotnet test --no-build 2>&1 | Select-Object -Last 20",
            f"Set-Content -Path {self.scratch}/repro.csx -Value 'x'",
            "Get-Content src\\App.cs | Select-String Timeout",
            "dotnet test *> $null",
            "git diff --stat",
        ]
        for command in allowed:
            with self.subTest(command=command):
                self.assert_allowed(shell(self.repo, command, tool="PowerShell"))
        self.assert_allowed(shell(self.repo, "New-Item -ItemType File -Path tests -Name ProbeTests.cs",
                                  agent=TESTER, tool="PowerShell"))

    def test_main_conversation_and_other_agents_are_unaffected(self):
        for agent in (None, "general-purpose", "Explore", "other-plugin:security-reviewer", "standards:no-such-agent"):
            with self.subTest(agent=agent):
                self.assert_allowed(write(self.repo, self.repo / "src" / "app.py", agent=agent))
                self.assert_allowed(shell(self.repo, "echo x > src/app.py", agent=agent))

    def test_other_tools_are_ignored(self):
        event = {"tool_name": "Read", "cwd": str(self.repo), "agent_type": REVIEWER,
                 "tool_input": {"file_path": str(self.repo / "src" / "app.py")}}
        self.assert_allowed(event)

    def test_writes_outside_any_work_tree_are_allowed(self):
        self.assert_allowed(write(self.repo, self.scratch / "notes.md"))
        self.assert_allowed(shell(self.repo, f"rm -rf {self.scratch}/old"))

    def test_off_and_ask_modes(self):
        off = make_repo({"hooks": {"guard_agents": "off"}})
        self.assertEqual(self.guard(write(off, off / "src" / "app.py"), repo=off).stdout, "")
        ask = make_repo({"hooks": {"guard_agents": "ask"}})
        result = self.guard(write(ask, ask / "src" / "app.py"), repo=ask)
        self.assertEqual(result.decision, "ask")

    def test_reason_lists_what_was_blocked(self):
        result = self.assert_blocked(shell(self.repo, "echo x > src/app.py && git commit -am x"))
        self.assertIn("src/app.py", result.reason)
        self.assertIn("git commit", result.reason)
        self.assertIn("$TMPDIR", result.reason)


if __name__ == "__main__":
    unittest.main()
