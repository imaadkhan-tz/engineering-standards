import unittest

from helpers import make_repo, run_hook


def edit(repo, path, old, new):
    return {
        "hook_event_name": "PreToolUse",
        "tool_name": "Edit",
        "cwd": str(repo),
        "tool_input": {"file_path": str(repo / path), "old_string": old, "new_string": new},
    }


class GuardTestsTest(unittest.TestCase):
    def setUp(self):
        self.repo = make_repo()

    def test_asks_when_a_skip_marker_is_added(self):
        result = run_hook("guard_tests.py", edit(self.repo, "tests/test_orders.py",
                          "def test_refund():\n    assert refund(o) == 5\n",
                          "@pytest.mark.skip(reason='flaky')\ndef test_refund():\n    assert refund(o) == 5\n"))
        self.assertEqual(result.decision, "ask")
        self.assertIn("skip", result.json["hookSpecificOutput"]["permissionDecisionReason"])

    def test_asks_when_assertions_are_removed(self):
        result = run_hook("guard_tests.py", edit(self.repo, "tests/test_orders.py",
                          "    assert total == 10\n    assert status == 'paid'\n", "    assert total == 10\n"))
        self.assertEqual(result.decision, "ask")
        self.assertIn("removes 1 assertion", result.stdout)

    def test_asks_when_a_test_case_is_deleted(self):
        result = run_hook("guard_tests.py", edit(self.repo, "test_api.py",
                          "def test_a():\n    assert a()\n\ndef test_b():\n    assert b()\n", "def test_a():\n    assert a()\n"))
        self.assertEqual(result.decision, "ask")

    def test_flags_vacuous_assertion(self):
        result = run_hook("guard_tests.py", edit(self.repo, "tests/test_x.py",
                          "    assert compute() == 42\n", "    assert compute() is not None\n    assert True\n"))
        self.assertEqual(result.decision, "ask")
        self.assertIn("cannot fail", result.stdout)

    def test_flags_dotnet_skip(self):
        result = run_hook("guard_tests.py", edit(self.repo, "src/Orders.Tests/RefundTests.cs",
                          "    [Fact]\n    public void Refunds() { Assert.Equal(5, r); }",
                          "    [Fact(Skip = \"later\")]\n    public void Refunds() { Assert.Equal(5, r); }"))
        self.assertEqual(result.decision, "ask")

    def test_block_mode_denies(self):
        repo = make_repo({"hooks": {"guard_tests": "block"}})
        result = run_hook("guard_tests.py", edit(repo, "tests/test_orders.py", "    assert a == 1\n", ""))
        self.assertEqual(result.decision, "deny")

    def test_adding_tests_is_allowed_silently(self):
        result = run_hook("guard_tests.py", edit(self.repo, "tests/test_orders.py",
                          "def test_a():\n    assert a()\n", "def test_a():\n    assert a()\n\ndef test_b():\n    assert b() == 2\n"))
        self.assertEqual(result.stdout, "")

    def test_non_test_files_are_ignored(self):
        result = run_hook("guard_tests.py", edit(self.repo, "src/orders.py", "    assert x\n", ""))
        self.assertEqual(result.stdout, "")

    def test_write_compares_with_existing_file(self):
        (self.repo / "tests").mkdir()
        target = self.repo / "tests" / "test_w.py"
        target.write_text("def test_a():\n    assert a() == 1\n", encoding="utf-8")
        event = {"tool_name": "Write", "cwd": str(self.repo),
                 "tool_input": {"file_path": str(target), "content": "def test_a():\n    pass\n"}}
        result = run_hook("guard_tests.py", event)
        self.assertEqual(result.decision, "ask")


if __name__ == "__main__":
    unittest.main()
