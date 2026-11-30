import unittest

from helpers import SCRIPTS, make_repo, run_hook

CORE = (SCRIPTS.parents[1] / "core" / "CORE.md").read_text(encoding="utf-8")


def start(repo, agent_type):
    return {"hook_event_name": "SubagentStart", "session_id": "s1", "cwd": str(repo),
            "agent_id": "a1", "agent_type": agent_type}


class SubagentStartTest(unittest.TestCase):
    def setUp(self):
        self.repo = make_repo()

    def run_start(self, agent_type, repo=None):
        return run_hook("subagent_start.py", start(repo or self.repo, agent_type), cwd=repo or self.repo)

    def test_writing_agents_get_the_four_invariants(self):
        for agent in ("general-purpose", "standards:adversarial-tester", "my-custom-agent", "other-plugin:fixer"):
            with self.subTest(agent=agent):
                result = self.run_start(agent)
                self.assertEqual(result.json["hookSpecificOutput"]["hookEventName"], "SubagentStart")
                self.assertIn("## Four invariants", result.context)
                self.assertIn("No fix without a reproduction", result.context)
                self.assertIn("commands you ran", result.context)

    def test_only_the_invariants_are_injected(self):
        result = self.run_start("general-purpose")
        self.assertNotIn("## Before writing", result.context)
        self.assertLess(len(result.context.splitlines()), 20)

    def test_text_comes_from_core(self):
        section = CORE.split("## Four invariants\n", 1)[1].split("\n## ", 1)[0].strip()
        self.assertIn(section, self.run_start("general-purpose").context)

    def test_read_only_agents_are_skipped(self):
        for agent in ("Explore", "Plan", "claude-code-guide", "standards:security-reviewer",
                      "standards:finding-validator", "standards:test-auditor"):
            with self.subTest(agent=agent):
                self.assertEqual(self.run_start(agent).stdout, "")

    def test_off_mode_and_missing_agent_type(self):
        off = make_repo({"hooks": {"subagent_start": "off"}})
        self.assertEqual(self.run_start("general-purpose", repo=off).stdout, "")
        self.assertEqual(self.run_start("").stdout, "")


if __name__ == "__main__":
    unittest.main()
