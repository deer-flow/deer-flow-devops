import itertools
import subprocess
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class ScopeTest(unittest.TestCase):
    def test_docs_only_skips_heavy_workflows(self):
        from scripts.devops_ci_scope import classify
        self.assertEqual(classify(["README.md", "docs/ci-channel-v1.md"]),
                         {"terraform": False, "release": False, "scheduler": False})

    def test_scheduler_terraform_and_unknown_paths(self):
        from scripts.devops_ci_scope import classify
        self.assertEqual(classify(["scheduler/worker.mjs", "docs/setup.md"]),
                         {"terraform": False, "release": False, "scheduler": True})
        self.assertEqual(classify(["terraform/bots.tf", "extensions/bots.json"]),
                         {"terraform": True, "release": False, "scheduler": False})
        self.assertEqual(classify(["terraform/bots.tf", "scheduler/tasks.json"]),
                         {"terraform": True, "release": False, "scheduler": True})
        for paths in ([], ["scripts/release_candidate.py"], [".github/workflows/devops-required.yml"],
                      ["tests/test_register_extension.py"], ["template/extension-ci.yml"],
                      ["scripts/unknown.py"], ["LICENSE"], ["docs/not-really-docs.js"],
                      ["README.md", "scripts/deleted.py"]):
            with self.subTest(paths=paths):
                self.assertEqual(classify(paths), {"terraform": True, "release": True, "scheduler": True})

    def test_required_terminal_condition_rejects_every_unexpected_state(self):
        workflow = (ROOT / ".github/workflows/devops-required.yml").read_text()
        terminal = workflow.split("  devops-required:\n", 1)[1]
        self.assertIn("if: always()", terminal)
        self.assertIn("needs: [scope, terraform, release, scheduler]", terminal)
        self.assertIn("if: cancelled()", terminal)
        self.assertIn("run: exit 1", terminal)
        script = textwrap.dedent(terminal.split("        run: |\n", 1)[1])
        from os import environ
        names = ("TERRAFORM", "RELEASE", "SCHEDULER")
        for flags in itertools.product(("true", "false"), repeat=3):
            for results in itertools.product(("success", "skipped", "failure", "cancelled"), repeat=3):
                env = dict(environ, SCOPE_RESULT="success")
                env.update({name + "_EXPECTED": flag for name, flag in zip(names, flags)})
                env.update({name + "_RESULT": result for name, result in zip(names, results)})
                compatible = all(result == ("success" if flag == "true" else "skipped")
                                 for flag, result in zip(flags, results))
                got = subprocess.run(["bash", "-e", "-c", script], env=env, capture_output=True)
                self.assertEqual(got.returncode == 0, compatible, (flags, results, got.stdout))
        env.update({name + "_EXPECTED": "false" for name in names})
        env.update({name + "_RESULT": "skipped" for name in names})
        for override in ({"SCOPE_RESULT": "failure"}, {"RELEASE_EXPECTED": ""}):
            result = subprocess.run(["bash", "-e", "-c", script], env={**env, **override}, capture_output=True)
            self.assertNotEqual(result.returncode, 0, override)

    def test_single_aggregate_always_runs_for_main_pull_requests(self):
        workflow = (ROOT / ".github/workflows/devops-required.yml").read_text()
        trigger = workflow.split("permissions:", 1)[0]
        self.assertIn("pull_request:", trigger)
        self.assertIn("branches: [main]", trigger)
        self.assertNotIn("paths:", trigger)
        for name in ("terraform-check", "release-workflow-check", "scheduler-check"):
            old = (ROOT / f".github/workflows/{name}.yml").read_text()
            self.assertIn("workflow_call:", old)
            self.assertNotIn("pull_request:", old.split("permissions:", 1)[0])
            self.assertIn(f"uses: ./.github/workflows/{name}.yml", workflow)
        self.assertNotIn("secrets: inherit", workflow)
        self.assertNotIn("id-token: write", workflow)
