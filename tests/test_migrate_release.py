import hashlib
import tempfile
import unittest
from pathlib import Path

from patches.migrate_release import changes, apply, blob_sha, load_config, render_pr_body


class MigrationTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / ".github/workflows").mkdir(parents=True)
        self.ci = self.root / ".github/workflows/ci.yml"
        self.release = self.root / ".github/workflows/release.yml"
        self.ci.write_text("old ci\n")
        self.release.write_text("old release\n")
        self.hook = b"#!/bin/bash\necho check\n"
        self.entry = dict(repository="deerflow-extension-example",
                          base_sha="b"*40, host_ref="a"*40,
                          ci_blob=blob_sha(self.ci.read_bytes()),
                          release_blob=blob_sha(self.release.read_bytes()),
                          hook="hooks/example.sh")
        self.templates = {"ci": b"new-ci PINNED_DEVOPS_COMMIT\n",
                          "release": b"new-release PINNED_DEVOPS_COMMIT\n"}
        self.pin = "c"*40

    def test_render_all_managed_files_and_idempotent(self):
        other = self.root / "README.md"
        other.write_text("keep")
        result = changes(self.root, self.entry, self.pin, self.templates, self.hook)
        self.assertEqual(len(result), 4)
        self.assertEqual(self.ci.read_text(), "old ci\n")
        apply(result)
        self.assertEqual(self.ci.read_text(), f"new-ci {self.pin}\n")
        self.assertEqual(other.read_text(), "keep")
        self.assertEqual((self.root / ".github/scripts/release-check.sh").read_bytes(), self.hook)
        self.assertIn('host_ref = "' + 'a'*40 + '"', (self.root / ".github/deerflow-compatibility.toml").read_text())
        self.assertEqual(changes(self.root, self.entry, self.pin, self.templates, self.hook), {})

    def test_changed_old_workflow_refuses_without_touching_files(self):
        self.ci.write_text("unreviewed change\n")
        with self.assertRaisesRegex(ValueError, "unexpected existing"):
            changes(self.root, self.entry, self.pin, self.templates, self.hook)
        self.assertEqual(self.release.read_text(), "old release\n")

    def test_existing_policy_or_hook_refused(self):
        policy = self.root / ".github/deerflow-compatibility.toml"
        policy.write_text('host_ref = "main"\n')
        with self.assertRaisesRegex(ValueError, "unexpected existing"):
            changes(self.root, self.entry, self.pin, self.templates, self.hook)

    def test_config_rejects_duplicate_targets_and_non_org_repository(self):
        config = self.root / "migration.toml"
        text = 'devops_ref = "' + self.pin + '"\n'
        entry = '\n[[targets]]\n' + '\n'.join(f'{k} = "{v}"' for k, v in self.entry.items()) + '\n'
        config.write_text(text + entry + entry)
        with self.assertRaises(ValueError):
            load_config(config)
        config.write_text(text + entry.replace("deerflow-extension-example", "other/repo"))
        with self.assertRaises(ValueError):
            load_config(config)

    def test_generic_pr_checklist_and_configured_review_notes(self):
        body = render_pr_body(self.entry, self.pin)
        self.assertIn("README", body)
        self.assertIn("required check", body)
        self.assertNotIn("Notebook Preview", body)
        self.assertNotIn("OpenDocKit", body)
        custom = render_pr_body({**self.entry, "maintainer": "alice",
                                 "review_notes": "Verify the installed image renderer."}, self.pin)
        self.assertIn("Verify the installed image renderer.", custom)
        self.assertIn("@alice", custom)
        self.assertIn(self.entry["host_ref"], custom)

    def test_config_accepts_review_notes_and_rejects_invalid_values(self):
        config = self.root / "migration.toml"
        text = 'devops_ref = "' + self.pin + '"\n'
        entry = '\n[[targets]]\n' + '\n'.join(f'{k} = "{v}"' for k, v in self.entry.items()) + '\n'
        config.write_text(text + entry + 'review_notes = "Check the README."\n')
        self.assertEqual(load_config(config)["targets"][0]["review_notes"], "Check the README.")
        config.write_text(text + entry + 'review_notes = 42\n')
        with self.assertRaises(ValueError):
            load_config(config)

    def test_blob_matches_git_hash_definition(self):
        self.assertEqual(blob_sha(b"hello\n"), hashlib.sha1(b"blob 6\0hello\n").hexdigest())


class ChannelMigrationTest(unittest.TestCase):
    """Exercise only synthetic files / mocked GitHub; never perform writes remotely."""
    def setUp(self):
        import patches.channel_migration as channel
        self.channel = channel
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.pin = "c" * 40
        self.previous = "b" * 40
        self.ci = self.root / channel.CI_PATH
        self.release = self.root / channel.RELEASE_PATH
        self.policy = self.root / channel.POLICY_PATH
        self.ci.parent.mkdir(parents=True)
        self.old_ci_template = (channel.ROOT / "template/extension-ci.yml").read_bytes().replace(b"PINNED_DEVOPS_COMMIT", self.previous.encode())
        self.old_release_template = (channel.ROOT / "template/extension-release.yml").read_bytes().replace(b"PINNED_DEVOPS_COMMIT", self.previous.encode())
        self.new_ci_template = (channel.ROOT / "template/extension-ci-channel-v1.yml").read_bytes()
        self.new_release_template = (channel.ROOT / "template/extension-release-channel-v1.yml").read_bytes()
        self.ci.write_bytes(self.old_ci_template)
        self.release.write_bytes(self.old_release_template)
        self.policy.write_text('host_ref = "' + 'a'*40 + '"\nrequired_stable_refs = ["v2.2.0"]\n')
        self.entry = {"repository": "deerflow-extension-example", "base_sha": "a"*40,
                      "previous_devops_ref": self.previous, "ci_blob": blob_sha(self.ci.read_bytes()),
                      "release_blob": blob_sha(self.release.read_bytes()), "policy_blob": blob_sha(self.policy.read_bytes()),
                      "host_ref": "a"*40, "current_main_on_pr": False, "required_checks": [channel.LEGACY_CHECK]}
        from unittest.mock import patch
        self.patch = patch
        patcher = patch.object(channel, "template", side_effect=lambda ref, kind, channel=False: {
            (False, "ci"): self.old_ci_template, (False, "release"): self.old_release_template,
            (True, "ci"): self.new_ci_template, (True, "release"): self.new_release_template}[channel, kind])
        self.templates = patcher.start()
        self.addCleanup(patcher.stop)

    def plan(self):
        return self.channel.plan_channel(self.root, self.entry, self.pin)

    def update_ci(self, data):
        self.ci.write_bytes(data)
        self.entry["ci_blob"] = blob_sha(data)

    def test_channel_keeps_policy_and_exact_release_template(self):
        policy = self.policy.read_bytes()
        plan = self.plan()
        self.assertEqual(set(plan), {self.ci, self.release})
        self.assertEqual(plan[self.release], self.new_release_template)
        self.assertIn(b"@ci-v1", plan[self.ci])
        self.assertIn(b"name: compatible-release / integration", plan[self.ci])
        self.assertIn(b"always()", plan[self.ci])
        self.assertIn(b'run: test "$SHARED_CI_RESULT" = success', plan[self.ci])
        self.assertEqual(self.ci.read_bytes(), self.old_ci_template)
        apply(plan)
        self.assertEqual(self.policy.read_bytes(), policy)

    def test_no_legacy_check_does_not_add_bridge(self):
        self.entry["required_checks"] = []
        self.assertEqual(self.plan()[self.ci], self.new_ci_template)

    def test_bridge_fails_on_every_non_success(self):
        import subprocess
        for value in ("success", "failure", "cancelled", "skipped", "", "unknown"):
            result = subprocess.run(["bash", "-c", 'test "$SHARED_CI_RESULT" = success'], env={"SHARED_CI_RESULT": value})
            self.assertEqual(result.returncode == 0, value == "success")

    def test_reviewed_current_main_on_pr_preserved(self):
        self.update_ci(self.old_ci_template.replace(b"if: github.event_name == 'schedule' ||", b"if: github.event_name == 'pull_request' || github.event_name == 'schedule' ||"))
        with self.assertRaisesRegex(ValueError, "modified legacy"):
            self.plan()
        self.entry["current_main_on_pr"] = True
        self.assertIn(b"current_main_on_pr: true", self.plan()[self.ci])

    def test_extra_jobs_require_explicit_review_and_keep_steps(self):
        browser = b"  browser:\n    runs-on: ubuntu-latest\n    steps:\n      - run: npm test\n\n"
        locked = b"  locked-host:\n    needs: host-policy\n    runs-on: ubuntu-latest\n    steps:\n      - run: bash scripts/test-locked-host.sh\n\n"
        self.update_ci(self.old_ci_template.replace(b"\njobs:\n", b"\njobs:\n" + browser + locked))
        with self.assertRaisesRegex(ValueError, "extra workflow jobs"):
            self.plan()
        self.entry["extra_jobs"] = ["browser", "locked-host"]
        with self.assertRaisesRegex(ValueError, "dependency"):
            self.plan()
        self.entry["independent_host_policy_jobs"] = ["locked-host"]
        new = self.plan()[self.ci]
        self.assertIn(browser, new)
        self.assertIn(locked.replace(b"    needs: host-policy\n", b""), new)
        self.assertIn(b"shared-ci:", new)

    def test_extra_job_must_not_use_removed_host_policy_output(self):
        extra = b"  extra:\n    needs: host-policy\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo ${{ needs.host-policy.outputs.host_ref }}\n\n"
        self.update_ci(self.old_ci_template.replace(b"\njobs:\n", b"\njobs:\n" + extra))
        self.entry.update(extra_jobs=["extra"], independent_host_policy_jobs=["extra"])
        with self.assertRaisesRegex(ValueError, "dependency"):
            self.plan()

    def test_unknown_caller_or_custom_publisher_refused_even_if_hash_reviewed(self):
        self.update_ci(self.old_ci_template.replace(b"contents: read", b"contents: write", 1))
        with self.assertRaisesRegex(ValueError, "header"):
            self.plan()
        self.update_ci(self.old_ci_template)
        data = self.old_release_template.replace(b"environment: release", b"environment: changed")
        self.release.write_bytes(data)
        self.entry["release_blob"] = blob_sha(data)
        with self.assertRaisesRegex(ValueError, "custom legacy release"):
            self.plan()

    def test_hash_drift_policy_and_hook_fail_closed(self):
        self.ci.write_bytes(self.old_ci_template + b"\n")
        with self.assertRaisesRegex(ValueError, "Unreviewed content"):
            self.plan()
        self.update_ci(self.old_ci_template)
        policy = self.policy.read_bytes() + b"release_check = true\n"
        self.policy.write_bytes(policy)
        self.entry["policy_blob"] = blob_sha(policy)
        path = self.root / self.channel.HOOK_PATH
        path.parent.mkdir()
        path.write_text("echo check\n")
        with self.assertRaisesRegex(ValueError, "Release check must be explicitly reviewed"):
            self.plan()
        self.entry["hook_blob"] = blob_sha(path.read_bytes())
        self.assertNotIn(path, self.plan())
        path.write_text("unreviewed\n")
        with self.assertRaisesRegex(ValueError, "Unreviewed content"):
            self.plan()

    def test_unprotected_divergent_shadowed_or_moved_channel_fails(self):
        channel = self.channel
        def response(path):
            if path.endswith("branches/main"):
                return {"name": "main", "protected": True, "commit": {"sha": "d"*40}}
            if path.endswith("branches/ci-v1"):
                return {"name": "ci-v1", "protected": True, "commit": {"sha": self.pin}}
            if path.endswith("matching-refs/tags/ci-v1"):
                return []
            if path.endswith("branches/ci-v1/protection"):
                return {"enforce_admins": {"enabled": True}, "allow_force_pushes": {"enabled": False}, "allow_deletions": {"enabled": False}}
            if "/compare/" in path:
                return {"status": "ahead", "merge_base_commit": {"sha": self.pin}}
            raise AssertionError(path)
        with self.patch.object(channel, "api", side_effect=response):
            channel.verify_channel(self.pin)
        overrides = [("branches/ci-v1", {"name": "ci-v1", "protected": False, "commit": {"sha": self.pin}}),
                     ("branches/ci-v1", {"name": "ci-v1", "protected": True, "commit": {"sha": "e"*40}}),
                     ("matching-refs/tags/ci-v1", [{"ref": "refs/tags/ci-v1"}]),
                     ("branches/ci-v1/protection", {"enforce_admins": {"enabled": False}}),
                     ("/compare/", {"status": "diverged", "merge_base_commit": {"sha": "e"*40}})]
        for pattern, value in overrides:
            with self.subTest(pattern=pattern), self.patch.object(channel, "api", side_effect=lambda p: value if pattern in p else response(p)):
                with self.assertRaises(ValueError):
                    channel.verify_channel(self.pin)

    def test_rulesets_and_classic_checks_are_both_read(self):
        from subprocess import CompletedProcess
        rules = [{"type": "required_status_checks", "parameters": {"required_status_checks": [{"context": self.channel.LEGACY_CHECK, "integration_id": 15368}]}}]
        classic = CompletedProcess([], 0, '{"required_status_checks":{"checks":[{"context":"browser","app_id":15368}],"contexts":["browser"]}}', '')
        with self.patch.object(self.channel, "api", return_value=rules), self.patch.object(self.channel.subprocess, "run", return_value=classic):
            self.assertEqual(self.channel.required_checks("deer-flow/example"), {self.channel.LEGACY_CHECK, "browser"})
        missing = CompletedProcess([], 1, '{"message":"Branch not protected"}', '')
        with self.patch.object(self.channel, "api", return_value=rules), self.patch.object(self.channel.subprocess, "run", return_value=missing):
            self.assertEqual(self.channel.required_checks("deer-flow/example"), {self.channel.LEGACY_CHECK})
        denied = CompletedProcess([], 1, '{"message":"Not Found"}', '')
        with self.patch.object(self.channel, "api", return_value=rules), self.patch.object(self.channel.subprocess, "run", return_value=denied):
            with self.assertRaisesRegex(ValueError, "classic branch protection"):
                self.channel.required_checks("deer-flow/example")
        rules[0]["parameters"]["required_status_checks"][0]["integration_id"] = 123
        with self.patch.object(self.channel, "api", return_value=rules), self.patch.object(self.channel.subprocess, "run", return_value=missing):
            with self.assertRaisesRegex(ValueError, "integration"):
                self.channel.required_checks("deer-flow/example")

    def test_existing_pr_exact_diff_or_refuse(self):
        channel = self.channel
        repo = "deer-flow/deerflow-extension-example"
        pr = {"number": 1, "state": "open", "head": {"repo": {"full_name": repo}, "sha": "d"*40},
              "base": {"repo": {"full_name": repo}, "ref": "main", "sha": self.entry["base_sha"]},
              "html_url": "https://github.com/example/pr/1", "changed_files": 2}
        files = [{"filename": channel.CI_PATH, "sha": "e"*40, "status": "modified"},
                 {"filename": channel.RELEASE_PATH, "sha": "f"*40, "status": "modified"}]
        with self.patch.object(channel, "pages", return_value=files):
            self.assertEqual(channel.verify_existing(repo, pr, self.entry, "e"*40, "f"*40, "d"*40), pr["html_url"])
            with self.assertRaisesRegex(ValueError, "mismatched identity"):
                channel.verify_existing(repo, pr, self.entry, "e"*40, "f"*40, "1"*40)
            with self.assertRaisesRegex(ValueError, "does not match"):
                channel.verify_existing(repo, pr, self.entry, "1"*40, "f"*40)
            self.entry.update(existing_pr=1, existing_head_sha="d"*40, existing_ci_blob="e"*40)
            with self.patch.object(channel, "api", return_value=pr):
                self.assertEqual(channel.existing_or_conflict(repo, self.entry, "branch", "1"*40, "f"*40), pr["html_url"])
        with self.patch.object(channel, "pages", return_value=files[:1]):
            with self.assertRaisesRegex(ValueError, "Incomplete"):
                channel.verify_existing(repo, pr, self.entry, "e"*40, "f"*40)

    def test_no_duplicate_on_overlapping_open_pr(self):
        channel = self.channel
        pr = {"number": 2, "html_url": "https://github.com/example/pr/2", "changed_files": 1}
        with self.patch.object(channel, "pages", side_effect=[[], [{"number": 2}], [{"filename": channel.CI_PATH}]]), self.patch.object(channel, "api", return_value=pr):
            with self.assertRaisesRegex(ValueError, "overlaps migration-owned files"):
                channel.existing_or_conflict("deer-flow/example", self.entry, "branch", "e"*40, "f"*40)

    def test_rollout_record_cannot_publish(self):
        channel = self.channel
        config = {"mode": "ci-v1", "template_ref": self.pin, "targets": [{**self.entry, "existing_pr": 1, "existing_head_sha": "d"*40, "existing_ci_blob": "e"*40}]}
        with self.patch.object(channel, "load_channel_config", return_value=config), self.patch.object(channel, "gh", return_value="zhfeng"), self.patch.object(channel, "verify_channel") as verify:
            with self.assertRaisesRegex(ValueError, "records are read-only"):
                channel.migrate_channel(self.root / "config.toml", True, [self.entry["repository"]], "zhfeng")
            verify.assert_not_called()

    def test_config_rollout_records_and_invalid_unknown_checks(self):
        import json
        config = self.root / "channel.toml"
        def write(entry):
            config.write_text(f'mode = "ci-v1"\ntemplate_ref = "{self.pin}"\n\n[[targets]]\n' + "\n".join(f"{k} = {json.dumps(v)}" for k,v in entry.items()) + "\n")
        write(self.entry)
        self.assertEqual(self.channel.load_channel_config(config)["targets"][0], self.entry)
        for invalid in ({"ci_blob": "main"}, {"required_checks": ["unknown"]}, {"existing_pr": 2}, {"extra_jobs": ["shared-ci"]}, {"current_main_on_pr": "true"}):
            with self.subTest(invalid=invalid):
                write({**self.entry, **invalid})
                with self.assertRaises(ValueError):
                    self.channel.load_channel_config(config)

    def test_canonical_check_preserves_exact_required_status(self):
        self.entry["required_checks"] = [self.channel.CANONICAL_CHECK]
        new = self.plan()[self.ci]
        self.assertIn(b"name: extension-required", new)
        self.assertNotIn(b"name: compatible-release / integration", new)
        self.assertIn(b'run: test "$SHARED_CI_RESULT" = success', new)
        self.entry["required_checks"].append(self.channel.LEGACY_CHECK)
        new = self.plan()[self.ci]
        self.assertIn(b"name: extension-required", new)
        self.assertIn(b"name: compatible-release / integration", new)

    def test_already_channel_caller_never_rewrites_or_duplicates(self):
        generated = self.plan()
        self.update_ci(generated[self.ci])
        self.release.write_bytes(generated[self.release])
        self.entry["release_blob"] = blob_sha(self.release.read_bytes())
        self.assertEqual(self.plan(), {})
        self.release.write_bytes(self.old_release_template)
        self.entry["release_blob"] = blob_sha(self.old_release_template)
        with self.assertRaisesRegex(ValueError, "Partially migrated"):
            self.plan()
