import unittest

from helpers import make_repo, run_hook


def edit(repo, path, old, new):
    return {"hook_event_name": "PostToolUse", "tool_name": "Edit", "cwd": str(repo),
            "tool_input": {"file_path": str(repo / path), "old_string": old, "new_string": new}}


class ScanDiffTest(unittest.TestCase):
    def setUp(self):
        self.repo = make_repo()

    def scan(self, path, new, old=""):
        return run_hook("scan_diff.py", edit(self.repo, path, old, new))

    def test_swallowed_exception_is_reported(self):
        result = self.scan("src/orders.py", "try:\n    load()\nexcept DatabaseError:\n    return []\n")
        self.assertIn("plausible value", result.context)

    def test_broad_except_pass(self):
        result = self.scan("src/orders.py", "try:\n    load()\nexcept Exception:\n    pass\n")
        self.assertIn("broad except", result.context)

    def test_python_slop_patterns(self):
        cases = {
            "x = f()  # type: ignore\n": "type: ignore",
            "x = f()  # noqa\n": "noqa",
            "requests.get(url)\n": "timeout",
            "httpx.get(url, verify=False)\n": "TLS",
            "logger.info(f'user {user}')\n": "f-string",
            "API_KEY = 'abcd1234efgh5678'\n": "secret",
            "# TODO: handle errors\n": "TODO",
            "subprocess.run(cmd, shell=True)\n": "shell=True",
            "now = datetime.utcnow()\n": "naive datetime",
        }
        for code, expected in cases.items():
            with self.subTest(code=code):
                self.assertIn(expected, self.scan("src/svc.py", code).context)

    def test_justified_lines_pass(self):
        for code in (
            "x = f()  # type: ignore[attr-defined]  # stub missing upstream\n",
            "x = f()  # noqa: S603\n",
            "requests.get(url, timeout=5)\n",
            "# TODO(PROJ-123): remove after migration\n",
            "logger.info('order shipped', order_id=order.id)\n",
        ):
            with self.subTest(code=code):
                self.assertEqual(self.scan("src/svc.py", code).stdout, "")

    def test_only_added_lines_are_scanned(self):
        old = "requests.get(url)\nvalue = 1\n"
        new = "requests.get(url)\nvalue = 2\n"
        self.assertEqual(self.scan("src/svc.py", new, old).stdout, "")

    def test_tests_may_print_and_sleep(self):
        self.assertEqual(self.scan("tests/test_svc.py", "print(result)\ntime.sleep(0.1)\n").stdout, "")

    def test_csharp_patterns(self):
        cases = {
            "try { Do(); } catch { }": "empty catch",
            "catch (Exception ex) { throw ex; }": "stack trace",
            "var r = client.GetAsync(u).Result;": "Await",
            "public async void Handle()": "async void",
            "using var c = new HttpClient();": "IHttpClientFactory",
            "_logger.LogInformation($\"Order {id}\");": "message template",
        }
        for code, expected in cases.items():
            with self.subTest(code=code):
                self.assertIn(expected, self.scan("src/Orders/Service.cs", code + "\n").context)

    def test_secrets_in_config_files(self):
        self.assertIn("credential", self.scan("appsettings.json", '"Key": "AKIAABCDEFGHIJKLMNOP"\n').context)

    def test_unknown_extensions_ignored(self):
        self.assertEqual(self.scan("README.md", "except:\n    pass\n").stdout, "")


if __name__ == "__main__":
    unittest.main()
