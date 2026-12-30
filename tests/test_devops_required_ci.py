import itertools
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class ScopeTest(unittest.TestCase):
    def test_docs_only_skips_heavy_workflows(self):
        from scripts.devops_ci_scope import classify
        self.assertEqual(classify(["README.md", "docs/ci-channel-v1.md"]),
                         {"python": False, "terraform": False, "release": False, "scheduler": False})

    def test_reviewed_lane_local_and_mixed_paths(self):
        from scripts.devops_ci_scope import classify, RELEASE_ONLY, PROVISION_ONLY, SCHEDULED_PROVISION, SCHEDULER_ONLY
        cases = (
            (RELEASE_ONLY, {"python": True, "terraform": False, "release": True, "scheduler": False}),
            (PROVISION_ONLY, {"python": True, "terraform": True, "release": False, "scheduler": False}),
            (SCHEDULED_PROVISION, {"python": True, "terraform": True, "release": False, "scheduler": True}),
            (SCHEDULER_ONLY, {"python": False, "terraform": False, "release": False, "scheduler": True}),
        )
        for paths, expected in cases:
            for path in paths:
                with self.subTest(path=path):
                    self.assertEqual(classify([path, "README.md"]), expected)
        self.assertEqual(classify(["scheduler/worker.mjs", "docs/setup.md"]),
                         {"python": False, "terraform": False, "release": False, "scheduler": True})
        self.assertEqual(classify(["terraform/bots.tf", "extensions/bots.json"]),
                         {"python": True, "terraform": True, "release": False, "scheduler": False})
        self.assertEqual(classify(["terraform/new-extension.tf", "extensions/new-extension.json"]),
                         {"python": True, "terraform": True, "release": False, "scheduler": False})
        self.assertEqual(classify(["terraform/bots.tf", "scheduler/tasks.json"]),
                         {"python": True, "terraform": True, "release": False, "scheduler": True})
        self.assertEqual(classify(["scripts/release_candidate.py", "scripts/provision_extension.py"]),
                         {"python": True, "terraform": True, "release": True, "scheduler": False})

    def test_shared_new_and_unknown_paths_select_every_lane(self):
        from scripts.devops_ci_scope import classify, ALL
        self.assertEqual(ALL, {"python": True, "terraform": True, "release": True, "scheduler": True})
        for paths in ([], [".github/workflows/devops-required.yml"],
                      [".github/workflows/devops-python-check.yml"], ["scripts/devops_ci_scope.py"],
                      ["tests/test_register_extension.py"], ["template/extension-ci.yml"],
                      ["template/extension-host-policy.toml"], ["scripts/host_policy.py"],
                      ["scripts/seed_extension.sh"], [".github/workflows/seed-report-sections.yml"],
                      ["scripts/unknown.py"], [".github/workflows/unknown.yml"], ["LICENSE"],
                      ["docs/not-really-docs.js"], ["scheduler/new-worker.mjs"],
                      ["terraform/not-a-declaration.txt"], ["extensions/new/schema.json"],
                      ["README.md", "scripts/deleted.py"]):
            with self.subTest(paths=paths):
                self.assertEqual(classify(paths), ALL)

    def test_rename_counts_both_paths_and_incomplete_diff_is_conservative(self):
        from scripts.devops_ci_scope import changed_paths, classify, ALL
        from os import getcwd, chdir
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            def git(*args):
                return subprocess.check_output(["git", "-C", directory, *args], text=True).strip()
            def commit(message):
                git("add", ".")
                git("-c", "user.name=CI fixture", "-c", "user.email=ci-fixture@example.invalid",
                    "commit", "-m", message)
                return git("rev-parse", "HEAD")
            git("init", "-q")
            (root / "scripts").mkdir()
            (root / "scripts/release_candidate.py").write_text("# old code\n")
            (root / "scripts/host_policy.py").write_text("# shared code\n")
            (root / "docs").mkdir()
            first = commit("initial")
            git("mv", "scripts/release_candidate.py", "docs/release.md")
            second = commit("rename release script to docs")
            git("mv", "scripts/host_policy.py", "docs/policy.md")
            third = commit("rename shared script to docs")
            original = getcwd()
            try:
                chdir(root)
                git("checkout", "--detach", second)
                paths = changed_paths(first, second)
                self.assertCountEqual(paths, ["scripts/release_candidate.py", "docs/release.md"])
                self.assertEqual(classify(paths),
                                 {"python": True, "terraform": False, "release": True, "scheduler": False})
                self.assertEqual(classify(changed_paths("0" * 40, second)), ALL)
                self.assertEqual(classify(changed_paths(third, second)), ALL)
                with self.assertRaisesRegex(ValueError, "Checked out commit differs"):
                    changed_paths(first, third)
                git("checkout", "--detach", third)
                self.assertCountEqual(changed_paths(second, third), ["scripts/host_policy.py", "docs/policy.md"])
                self.assertEqual(classify(changed_paths(second, third)), ALL)
            finally:
                chdir(original)

    def test_required_terminal_condition_rejects_every_unexpected_state(self):
        workflow = (ROOT / ".github/workflows/devops-required.yml").read_text()
        terminal = workflow.split("  devops-required:\n", 1)[1]
        self.assertIn("if: always()", terminal)
        self.assertIn("needs: [scope, python, terraform, release, scheduler]", terminal)
        self.assertIn("if: cancelled()", terminal)
        self.assertIn("run: exit 1", terminal)
        script = textwrap.dedent(terminal.split("        run: |\n", 1)[1])
        from os import environ
        names = ("PYTHON", "TERRAFORM", "RELEASE", "SCHEDULER")
        for flags in itertools.product(("true", "false"), repeat=4):
            for results in itertools.product(("success", "skipped", "failure", "cancelled"), repeat=4):
                env = dict(environ, SCOPE_RESULT="success")
                env.update({name + "_EXPECTED": flag for name, flag in zip(names, flags)})
                env.update({name + "_RESULT": result for name, result in zip(names, results)})
                compatible = all(result == ("success" if flag == "true" else "skipped")
                                 for flag, result in zip(flags, results))
                compatible = compatible and (flags[0] == "true" or flags[1:3] == ("false", "false"))
                got = subprocess.run(["bash", "-e", "-c", script], env=env, capture_output=True)
                self.assertEqual(got.returncode == 0, compatible, (flags, results, got.stdout))
        env.update({name + "_EXPECTED": "false" for name in names})
        env.update({name + "_RESULT": "skipped" for name in names})
        for override in ({"SCOPE_RESULT": "failure"}, {"SCOPE_RESULT": "cancelled"},
                         {"SCOPE_RESULT": ""}, {"RELEASE_EXPECTED": ""},
                         {"PYTHON_EXPECTED": ""}, {"PYTHON_RESULT": ""},
                         {"PYTHON_EXPECTED": "true", "PYTHON_RESULT": "skipped"},
                         {"PYTHON_EXPECTED": "true", "PYTHON_RESULT": "failure"},
                         {"PYTHON_EXPECTED": "true", "PYTHON_RESULT": "cancelled"}):
            result = subprocess.run(["bash", "-e", "-c", script], env={**env, **override}, capture_output=True)
            self.assertNotEqual(result.returncode, 0, override)

    def test_retarget_edits_schedule_the_required_check(self):
        workflow = (ROOT / ".github/workflows/devops-required.yml").read_text()
        trigger = workflow.split("permissions:", 1)[0]
        self.assertIn("types: [opened, synchronize, reopened, edited]", trigger)
        self.assertIn("branches: [main]", trigger)

    def test_pushes_have_independent_groups_and_validate_their_own_diffs(self):
        workflow = (ROOT / ".github/workflows/devops-required.yml").read_text()
        self.assertIn("group: devops-required-${{ github.event_name == 'pull_request' && "
                      "format('pr-{0}', github.event.pull_request.number) || "
                      "format('push-{0}', github.run_id) }}", workflow)
        self.assertIn("cancel-in-progress: ${{ github.event_name == 'pull_request' }}", workflow)
        # Exercise the real scope CLI against consecutive pushes, not a mocked diff.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)

            def git(*args):
                return subprocess.check_output(["git", "-C", directory, *args], text=True).strip()

            def commit(message):
                git("add", ".")
                git("-c", "user.name=CI fixture", "-c", "user.email=ci-fixture@example.invalid",
                    "commit", "-m", message)
                return git("rev-parse", "HEAD")

            def scope(base, head):
                self.assertEqual(git("rev-parse", "HEAD"), head)
                result = subprocess.check_output([sys.executable, str(ROOT / "scripts/devops_ci_scope.py"),
                                                  "--base", base, "--head", head], cwd=root, text=True)
                return dict(line.split("=") for line in result.splitlines())

            git("init", "-q")
            (root / "README.md").write_text("initial\n")
            initial = commit("initial")
            (root / "scheduler").mkdir()
            (root / "scheduler/worker.mjs").write_text("// updated scheduler\n")
            push_a = commit("A: scheduler change")
            self.assertEqual(scope(initial, push_a),
                             {"python": "false", "terraform": "false", "release": "false", "scheduler": "true"})
            (root / "README.md").write_text("docs-only\n")
            push_b = commit("B: documentation change")
            self.assertEqual(scope(push_a, push_b),
                             {"python": "false", "terraform": "false", "release": "false", "scheduler": "false"})
            # B only considers A..B, so it cannot substitute for A's scheduler validation.
            self.assertEqual(scope(initial, push_b)["scheduler"], "true")

    def test_manual_terraform_and_called_runs_have_separate_groups(self):
        workflow = (ROOT / ".github/workflows/terraform-check.yml").read_text()
        self.assertIn("workflow_dispatch:", workflow)
        self.assertIn("workflow_call:", workflow)
        self.assertIn("group: terraform-check-${{ github.event_name == 'workflow_dispatch' && "
                      "github.ref || format('called-{0}', github.run_id) }}", workflow)
        self.assertIn("cancel-in-progress: true", workflow)

    def test_single_aggregate_always_runs_for_main_pull_requests(self):
        workflow = (ROOT / ".github/workflows/devops-required.yml").read_text()
        trigger = workflow.split("permissions:", 1)[0]
        self.assertIn("pull_request:", trigger)
        self.assertIn("branches: [main]", trigger)
        self.assertNotIn("paths:", trigger)
        for name in ("devops-python-check", "terraform-check", "release-workflow-check", "scheduler-check"):
            old = (ROOT / f".github/workflows/{name}.yml").read_text()
            self.assertIn("workflow_call:", old)
            self.assertNotIn("pull_request:", old.split("permissions:", 1)[0])
            self.assertIn(f"uses: ./.github/workflows/{name}.yml", workflow)
        self.assertNotIn("secrets: inherit", workflow)
        self.assertNotIn("id-token: write", workflow)

    def test_common_python_suite_is_called_once_before_terraform_and_release(self):
        workflow = (ROOT / ".github/workflows/devops-required.yml").read_text()
        common = (ROOT / ".github/workflows/devops-python-check.yml").read_text()
        terraform = (ROOT / ".github/workflows/terraform-check.yml").read_text()
        release = (ROOT / ".github/workflows/release-workflow-check.yml").read_text()
        self.assertIn("python: ${{ steps.scope.outputs.python }}", workflow)
        self.assertIn("if: needs.scope.outputs.python == 'true'", workflow)
        self.assertEqual(workflow.count("needs: [scope, python]"), 2)
        for lane in ("terraform", "release"):
            self.assertIn(f"if: needs.scope.outputs.{lane} == 'true' && needs.python.result == 'success'", workflow)
        self.assertIn("python_checks_already_run: true", workflow)
        self.assertIn("workflow_call:", common)
        self.assertIn("python3 scripts/check_extensions.py", common)
        self.assertEqual(common.count("python3 -B -m unittest discover -s tests"), 1)
        self.assertIn("bash -n scripts/seed_extension.sh", common)
        self.assertIn("python-hcl2==7.3.1 packaging==26.2", common)
        self.assertIn("workflow_dispatch:", terraform)
        self.assertIn("default: false", terraform)
        self.assertIn("if: ${{ github.event_name == 'workflow_dispatch' || !inputs.python_checks_already_run }}", terraform)
        self.assertIn("uses: ./.github/workflows/devops-python-check.yml", terraform)
        self.assertNotIn("unittest discover", terraform)
        self.assertNotIn("unittest discover", release)
        self.assertNotIn("needs: version-plan", release)
        self.assertNotIn("version-plan:", release)
        for smoke_check in ("smoke-version-pr:", "smoke-unchanged:", "smoke-sealed-bundle:", "smoke-release-dag:"):
            self.assertIn(smoke_check, release)
        self.assertIn("scenario: [reuse, fallback, invalid]", release)
        self.assertIn("python3 scripts/release_candidate.py verify-bundle", release)
        self.assertIn("terraform -chdir=terraform validate -no-color", terraform)
