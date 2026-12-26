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
