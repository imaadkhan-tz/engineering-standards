import json
import re
import unittest
from pathlib import Path

from helpers import SCRIPTS, make_repo, run_hook

RULES = json.loads((SCRIPTS.parent / "skill-rules.json").read_text(encoding="utf-8"))
SKILLS_DIR = SCRIPTS.parents[1] / "skills"


def prompt_event(repo: Path, prompt: str, session: str) -> dict:
    return {"hook_event_name": "UserPromptSubmit", "cwd": str(repo), "session_id": session, "prompt": prompt}


def suggested(result) -> list:
    return re.findall(r"standards:([a-z-]+)", result.context)


class PromptRoutingTest(unittest.TestCase):
    def test_names_matching_skills_with_the_reason(self):
        repo = make_repo()
        result = run_hook("skill_router.py", prompt_event(
            repo, "The nightly export is losing rows in export.py. Can you find and fix it?", "sr-1"))
        self.assertEqual(result.code, 0)
        self.assertEqual(result.json["hookSpecificOutput"]["hookEventName"], "UserPromptSubmit")
        self.assertIn("debugging", suggested(result))
        self.assertIn("python-standards", suggested(result))
        self.assertIn('"losing"', result.context)
        self.assertIn("Skill tool", result.context)

    def test_plain_requests_get_no_suggestion(self):
        repo = make_repo()
        for prompt in ("What does this function do?", "hi", "Add a CSV export button to the admin page"):
            result = run_hook("skill_router.py", prompt_event(repo, prompt, "sr-plain"))
            self.assertEqual(result.stdout, "", prompt)

    def test_unit_test_request_names_writing_tests(self):
        repo = make_repo()
        result = run_hook("skill_router.py", prompt_event(repo, "Please write unit tests for convert in fx.py", "sr-2"))
        self.assertIn("writing-tests", suggested(result))

    def test_code_blocks_do_not_drive_topic_matches(self):
        repo = make_repo()
        prompt = "Add a docstring to this.\n```python\ndef f():\n    raise Exception('session timeout')\n```"
        result = run_hook("skill_router.py", prompt_event(repo, prompt, "sr-3"))
        self.assertNotIn("debugging", suggested(result))
        self.assertNotIn("handling-errors", suggested(result))
        self.assertEqual(suggested(result), ["python-standards"])

    def test_blocking_call_in_async_code_names_concurrency(self):
        repo = make_repo()
        prompt = ("Add a call to the stock service.\n```python\nasync def get_product(sku):\n"
                  "    resp = requests.get(url)\n    time.sleep(0.5)\n```")
        result = run_hook("skill_router.py", prompt_event(repo, prompt, "sr-4"))
        self.assertIn("writing-concurrent-code", suggested(result))

    def test_a_customer_charged_wrongly_is_a_bug_not_a_payments_design_task(self):
        repo = make_repo()
        result = run_hook("skill_router.py", prompt_event(
            repo, "A UK customer with a basket of exactly 50.00 was charged shipping. I'm about to merge, "
                  "tell me when it's done.", "sr-charged"))
        self.assertIn("verifying-work", suggested(result))
        self.assertIn("debugging", suggested(result))
        self.assertNotIn("building-reliable-services", suggested(result))

    def test_csharp_is_detected(self):
        repo = make_repo()
        result = run_hook("skill_router.py", prompt_event(repo, "Our C# worker deadlocks under load", "sr-5"))
        self.assertIn("dotnet-standards", suggested(result))

    def test_topic_suggestions_are_capped(self):
        repo = make_repo()
        prompt = ("Fix the failing retry logic, add logging and metrics, add tests, check the auth on the "
                  "endpoint, make the migration safe and speed up the slow query")
        result = run_hook("skill_router.py", prompt_event(repo, prompt, "sr-6"))
        topics = [s for s in suggested(result) if RULES["skills"][s].get("kind") != "language"]
        self.assertEqual(len(topics), RULES["max_topic_suggestions"])

    def test_each_skill_is_suggested_once_per_session(self):
        repo = make_repo()
        first = run_hook("skill_router.py", prompt_event(repo, "Please write unit tests for fx.py", "sr-once"))
        self.assertIn("writing-tests", suggested(first))
        again = run_hook("skill_router.py", prompt_event(repo, "Now add more unit tests for fx.py", "sr-once"))
        self.assertNotIn("writing-tests", suggested(again))

    def test_loaded_skill_is_not_suggested(self):
        repo = make_repo()
        run_hook("skill_router.py", {"hook_event_name": "PostToolUse", "cwd": str(repo), "session_id": "sr-loaded",
                                     "tool_name": "Skill", "tool_input": {"skill": "standards:writing-tests"}})
        result = run_hook("skill_router.py", prompt_event(repo, "Please write unit tests for convert", "sr-loaded"))
        self.assertNotIn("writing-tests", suggested(result))

    def test_off_mode(self):
        repo = make_repo({"hooks": {"skill_router": "off"}})
        result = run_hook("skill_router.py", prompt_event(repo, "Please write unit tests", "sr-off"))
        self.assertEqual(result.stdout, "")


class FileRoutingTest(unittest.TestCase):
    def edit(self, repo: Path, path: str, session: str):
        return run_hook("skill_router.py", {"hook_event_name": "PostToolUse", "cwd": str(repo), "session_id": session,
                                            "tool_name": "Write", "tool_input": {"file_path": str(repo / path)}})

    def test_first_python_edit_names_the_python_pack_once(self):
        repo = make_repo()
        first = self.edit(repo, "app/main.py", "sr-file")
        self.assertEqual(first.json["hookSpecificOutput"]["hookEventName"], "PostToolUse")
        self.assertEqual(suggested(first), ["python-standards"])
        self.assertEqual(self.edit(repo, "app/other.py", "sr-file").stdout, "")

    def test_dotnet_project_file_names_the_dotnet_pack(self):
        repo = make_repo()
        self.assertEqual(suggested(self.edit(repo, "src/Shop.Api/Shop.Api.csproj", "sr-cs")), ["dotnet-standards"])

    def test_other_files_get_nothing(self):
        repo = make_repo()
        self.assertEqual(self.edit(repo, "README.md", "sr-md").stdout, "")


class RulesFileTest(unittest.TestCase):
    def test_every_rule_names_an_existing_skill_and_compiles(self):
        for skill, rule in RULES["skills"].items():
            self.assertTrue((SKILLS_DIR / skill / "SKILL.md").is_file(), skill)
            for pattern in rule.get("prompt", []) + rule.get("code", []):
                re.compile(pattern)
            self.assertTrue(rule.get("prompt") or rule.get("code") or rule.get("files"), skill)

    def test_every_model_invocable_topic_skill_has_a_rule(self):
        for skill_md in SKILLS_DIR.glob("*/SKILL.md"):
            text = skill_md.read_text(encoding="utf-8")
            if "disable-model-invocation: true" in text:
                continue
            self.assertIn(skill_md.parent.name, RULES["skills"], f"{skill_md.parent.name} has no routing rule")


if __name__ == "__main__":
    unittest.main()
