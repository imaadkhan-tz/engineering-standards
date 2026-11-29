import unittest

from helpers import git, git_repo, make_repo, run_hook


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

    def guard(self, path, old, new, repo=None):
        return run_hook("guard_tests.py", edit(repo or self.repo, path, old, new))

    def test_asks_when_a_skip_marker_is_added(self):
        result = self.guard("tests/test_orders.py",
                            "def test_refund():\n    assert refund(o) == 5\n",
                            "@pytest.mark.skip(reason='flaky')\ndef test_refund():\n    assert refund(o) == 5\n")
        self.assertEqual(result.decision, "ask")
        self.assertIn("skip", result.reason)

    def test_asks_when_assertions_are_removed(self):
        result = self.guard("tests/test_orders.py", "    assert total == 10\n    assert status == 'paid'\n",
                            "    assert total == 10\n")
        self.assertEqual(result.decision, "ask")
        self.assertIn("removes 1 assertion", result.stdout)

    def test_asks_when_a_test_case_is_deleted(self):
        result = self.guard("test_api.py", "def test_a():\n    assert a()\n\ndef test_b():\n    assert b()\n",
                            "def test_a():\n    assert a()\n")
        self.assertEqual(result.decision, "ask")

    def test_flags_vacuous_assertion(self):
        result = self.guard("tests/test_x.py", "    assert compute() == 42\n", "    assert compute() is not None\n    assert True\n")
        self.assertEqual(result.decision, "ask")
        self.assertIn("cannot fail", result.stdout)

    def test_flags_dotnet_skip(self):
        result = self.guard("src/Orders.Tests/RefundTests.cs",
                            "    [Fact]\n    public void Refunds() { Assert.Equal(5, r); }",
                            "    [Fact(Skip = \"later\")]\n    public void Refunds() { Assert.Equal(5, r); }")
        self.assertEqual(result.decision, "ask")

    def test_block_mode_denies(self):
        repo = make_repo({"hooks": {"guard_tests": "block"}})
        self.assertEqual(self.guard("tests/test_orders.py", "    assert a == 1\n", "", repo).decision, "deny")

    def test_adding_tests_is_allowed_silently(self):
        result = self.guard("tests/test_orders.py", "def test_a():\n    assert a()\n",
                            "def test_a():\n    assert a()\n\ndef test_b():\n    assert b() == 2\n")
        self.assertEqual(result.stdout, "")

    def test_non_test_files_are_ignored(self):
        self.assertEqual(self.guard("src/orders.py", "    assert x\n", "").stdout, "")

    def test_write_compares_with_existing_file(self):
        (self.repo / "tests").mkdir()
        target = self.repo / "tests" / "test_w.py"
        target.write_text("def test_a():\n    assert a() == 1\n", encoding="utf-8")
        event = {"tool_name": "Write", "cwd": str(self.repo),
                 "tool_input": {"file_path": str(target), "content": "def test_a():\n    pass\n"}}
        self.assertEqual(run_hook("guard_tests.py", event).decision, "ask")


class WeakenedComparisonTest(unittest.TestCase):
    def setUp(self):
        self.repo = make_repo()

    def guard(self, old, new, path="tests/test_api.py"):
        return run_hook("guard_tests.py", edit(self.repo, path, old, new))

    def test_comparison_turned_into_a_bare_truthy_assert(self):
        for old, new in (
            ("    assert r.status_code == 201\n", "    assert r.status_code\n"),
            ("    assert r.json() == {'id': 1}\n", "    assert r.json() is not None\n"),
            ("    assert r.status_code != 500\n", "    assert r\n"),
            ("    assert 'id' in body\n", "    assert body\n"),
            ("    assert user is admin\n", "    assert user\n"),
            ("    assert len(items) > 2\n", "    assert items\n"),
            ("    assert total < limit\n", "    assert total\n"),
        ):
            with self.subTest(old=old):
                result = self.guard(old, new)
                self.assertEqual(result.decision, "ask")
                self.assertIn("truthiness", result.reason)

    def test_dotnet_comparison_turned_into_not_null(self):
        result = self.guard("        Assert.Equal(HttpStatusCode.Created, response.StatusCode);\n",
                            "        Assert.NotNull(response);\n", path="tests/Orders.Tests/OrdersApiTests.cs")
        self.assertEqual(result.decision, "ask")
        self.assertIn("truthiness", result.reason)

    def test_changing_the_expected_value_is_not_weakening(self):
        self.assertEqual(self.guard("    assert r.status_code == 201\n", "    assert r.status_code == 200\n").stdout, "")

    def test_adding_a_truthy_assert_beside_a_kept_comparison_is_fine(self):
        self.assertEqual(self.guard("    assert total == 10\n", "    assert total == 10\n    assert order.paid\n").stdout, "")


class UntrackedFileTest(unittest.TestCase):
    """Deleting whole test cases from a file git does not track yet (harden's probes) is allowed."""

    OLD = "def test_a():\n    assert f(1) == 2\n\ndef test_probe():\n    assert f(0) == 0\n"
    NEW = "def test_a():\n    assert f(1) == 2\n"

    def setUp(self):
        self.repo = git_repo()
        (self.repo / "tests").mkdir()

    def guard(self, name, old, new):
        (self.repo / "tests" / name).write_text(old, encoding="utf-8")
        return run_hook("guard_tests.py", edit(self.repo, f"tests/{name}", old, new))

    def test_deleting_probe_cases_from_an_untracked_file_is_allowed(self):
        self.assertEqual(self.guard("test_probes.py", self.OLD, self.NEW).stdout, "")

    def test_deleting_cases_from_a_tracked_file_still_asks(self):
        (self.repo / "tests" / "test_kept.py").write_text(self.OLD, encoding="utf-8")
        git(self.repo, "add", "tests/test_kept.py")
        self.assertEqual(run_hook("guard_tests.py", edit(self.repo, "tests/test_kept.py", self.OLD, self.NEW)).decision, "ask")

    def test_weakening_an_untracked_test_still_asks(self):
        result = self.guard("test_new.py", "    assert r.status_code == 201\n", "    assert r.status_code\n")
        self.assertEqual(result.decision, "ask")

    def test_removing_assertions_from_kept_cases_in_an_untracked_file_still_asks(self):
        result = self.guard("test_new.py", "def test_a():\n    assert a == 1\n    assert b == 2\n",
                            "def test_a():\n    assert a == 1\n")
        self.assertEqual(result.decision, "ask")

    def test_skip_marker_in_an_untracked_file_still_asks(self):
        result = self.guard("test_new.py", "def test_a():\n    assert a == 1\n",
                            "@pytest.mark.skip\ndef test_a():\n    assert a == 1\n")
        self.assertEqual(result.decision, "ask")

    def test_when_git_cannot_tell_the_file_is_guarded(self):
        repo = make_repo()  # a fake .git marker: git commands fail here
        result = run_hook("guard_tests.py", edit(repo, "tests/test_probes.py", self.OLD, self.NEW))
        self.assertEqual(result.decision, "ask")


if __name__ == "__main__":
    unittest.main()
