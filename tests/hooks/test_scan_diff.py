import unittest

from helpers import make_repo, run_hook


def edit(repo, path, old, new):
    return {"hook_event_name": "PostToolUse", "tool_name": "Edit", "cwd": str(repo),
            "tool_input": {"file_path": str(repo / path), "old_string": old, "new_string": new}}


class ScanDiffTest(unittest.TestCase):
    def setUp(self):
        self.repo = make_repo()

    def scan(self, path, new, old="", repo=None):
        return run_hook("scan_diff.py", edit(repo or self.repo, path, old, new))

    def test_swallowed_exception_is_reported(self):
        result = self.scan("src/orders.py", "try:\n    load()\nexcept DatabaseError:\n    return []\n")
        self.assertIn("plausible value", result.context)

    def test_broad_except_pass(self):
        result = self.scan("src/orders.py", "try:\n    load()\nexcept Exception:\n    pass\n")
        self.assertIn("broad except", result.context)

    def test_python_slop_patterns(self):
        cases = {
            "x = f()  # type: ignore\n": "pyright: ignore[rule]",
            "x = f()  # type: ignore[attr-defined]  # stub missing\n": "pyright: ignore[rule]",
            "x = f()  # pyright: ignore\n": "needs a rule and a reason",
            "x = f()  # pyright: ignore[reportAttributeAccessIssue]\n": "needs a rule and a reason",
            "x = f()  # noqa\n": "noqa",
            "subprocess.run(argv)  # noqa: S603\n": "not why",
            "requests.get(url)\n": "timeout",
            "httpx.get(url, timeout=None)\n": "wait forever",
            "client = httpx.AsyncClient(timeout=None)\n": "wait forever",
            "await client.get(url, timeout=None)\n": "wait forever",
            "httpx.get(url, verify=False)\n": "SEC-10",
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
            "x = f()  # pyright: ignore[reportAttributeAccessIssue]  # stub missing upstream\n",
            "x = f()  # noqa: S603 - argv is a fixed list\n",
            "requests.get(url, timeout=5)\n",
            "def fetch(url, timeout=None):\n",
            "PASSWORD_ENV_VAR = 'DB_PASSWORD'\n",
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

    def test_mypy_projects_keep_coded_type_ignores(self):
        repo = make_repo({"python_type_checker": "mypy"})
        ok = "x = f()  # type: ignore[attr-defined]  # stub missing upstream\n"
        self.assertEqual(self.scan("src/svc.py", ok, repo=repo).stdout, "")
        self.assertIn("error code and a reason", self.scan("src/svc.py", "x = f()  # type: ignore\n", repo=repo).context)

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
        self.assertIn("secret-like", self.scan("appsettings.json", '"Password": "hunter2hunter2"\n').context)


class SecretTest(unittest.TestCase):
    CANARY = "CANARYsecretVALUE123"

    def setUp(self):
        self.repo = make_repo()

    def scan(self, path, new):
        return run_hook("scan_diff.py", edit(self.repo, path, "", new))

    def test_secret_value_is_masked_in_the_finding(self):
        for path, line in (
            ("app/settings.py", f'api_key = "{self.CANARY}"\n'),
            ("app/settings.py", f'password = "{self.CANARY}"  # TODO rotate\n'),
            (".env", f"API_KEY={self.CANARY}\n"),
            ("app/aws.py", 'KEY = "AKIAABCDEFGHIJKLMNOP"\n'),
        ):
            with self.subTest(path=path, line=line):
                context = self.scan(path, line).context
                self.assertTrue(context)
                self.assertNotIn(self.CANARY, context)
                self.assertNotIn("AKIAABCDEFGHIJKLMNOP", context)

    def test_env_files_are_matched_by_name(self):
        for name in (".env", ".env.local", ".env.production", "prod.env", "config/.env"):
            with self.subTest(name=name):
                self.assertIn("env file", self.scan(name, f"DB_PASSWORD={self.CANARY}\n").context)

    def test_env_example_files_may_hold_placeholders(self):
        self.assertEqual(self.scan(".env.example", "API_KEY=your-api-key-here\n").stdout, "")
        self.assertIn("credential", self.scan(".env.example", "AWS_KEY=AKIAABCDEFGHIJKLMNOP\n").context)

    def test_tests_are_exempt_from_the_generic_pattern_only(self):
        self.assertEqual(self.scan("tests/test_auth.py", f'password = "{self.CANARY}"\n').stdout, "")
        for key in ("AKIAABCDEFGHIJKLMNOP", "ghp_" + "a" * 36, "sk-" + "b" * 24):
            with self.subTest(key=key):
                self.assertIn("credential", self.scan("tests/test_auth.py", f'TOKEN = "{key}"\n').context)

    def test_documented_example_keys_pass(self):
        self.assertEqual(self.scan("tests/test_aws.py", 'KEY = "AKIAIOSFODNN7EXAMPLE"\n').stdout, "")

    def test_unknown_extensions_ignored(self):
        self.assertEqual(self.scan("README.md", "except:\n    pass\n").stdout, "")


if __name__ == "__main__":
    unittest.main()
