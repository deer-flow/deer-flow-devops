import base64
import json
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import register_extension as register

ROOT = Path(__file__).resolve().parents[1]


def pypi_release(version="0.1.0", *, wheel=True, yanked=False):
    return {
        "info": {"version": version, "summary": "A summary"},
        "urls": [
            {
                "packagetype": "bdist_wheel",
                "yanked": yanked,
                "filename": f"demo-{version}-py3-none-any.whl",
                "digests": {"sha256": "abc123"},
            },
            {"packagetype": "sdist", "yanked": False, "filename": f"demo-{version}.tar.gz"},
        ] if wheel else [],
    }


def github_release(tag="v0.1.0", *, draft=False, prerelease=False):
    return {
        "tag_name": tag,
        "draft": draft,
        "prerelease": prerelease,
        "html_url": f"https://github.com/deer-flow/deerflow-extension-demo/releases/tag/{tag}",
    }


EXTENSION = {
    "id": "deer-flow/deerflow-extension-demo",
    "package": "deerflow-extension-demo",
    "slug": "demo",
}
SOURCE = {"tag": "v0.1.0", "commit": "c" * 40, "url": "https://example.invalid/release"}
RELEASE = {"version": "0.1.0", "wheel": "demo-0.1.0-py3-none-any.whl", "sha256": "abc123"}


class PublishedReleaseTest(unittest.TestCase):
    @patch.object(register, "fetch_json", return_value=pypi_release())
    def test_wheel_release_is_published(self, fetch):
        release = register.published_release("deerflow-extension-demo")
        self.assertEqual(release["version"], "0.1.0")
        self.assertEqual(release["sha256"], "abc123")

    @patch.object(register, "fetch_json", return_value=pypi_release(wheel=False))
    def test_source_only_release_is_not_published(self, fetch):
        self.assertIsNone(register.published_release("deerflow-extension-demo"))

    @patch.object(register, "fetch_json", return_value=pypi_release(yanked=True))
    def test_yanked_wheel_is_not_published(self, fetch):
        self.assertIsNone(register.published_release("deerflow-extension-demo"))

    @patch.object(register, "fetch_json", return_value=pypi_release("0.1.0rc1"))
    def test_prerelease_is_not_published(self, fetch):
        self.assertIsNone(register.published_release("deerflow-extension-demo"))


class SourceReleaseTest(unittest.TestCase):
    @patch.object(register, "api_json")
    def test_release_resolves_to_an_immutable_commit(self, api_json):
        api_json.side_effect = [
            github_release(),
            {"object": {"type": "commit", "sha": "c" * 40}},
        ]
        source = register.source_release(EXTENSION, "0.1.0")
        self.assertEqual(source["commit"], "c" * 40)
        self.assertEqual(source["tag"], "v0.1.0")

    @patch.object(register, "api_json")
    def test_annotated_tag_resolves_to_its_commit(self, api_json):
        api_json.side_effect = [
            github_release(),
            {"object": {"type": "tag", "sha": "t" * 40}},
            {"object": {"sha": "c" * 40}},
        ]
        self.assertEqual(register.source_release(EXTENSION, "0.1.0")["commit"], "c" * 40)

    @patch.object(register, "api_json")
    def test_missing_release_is_not_a_source(self, api_json):
        api_json.side_effect = urllib_error(404)
        self.assertIsNone(register.source_release(EXTENSION, "0.1.0"))

    @patch.object(register, "api_json")
    def test_draft_release_is_not_a_source(self, api_json):
        api_json.side_effect = [github_release(draft=True)]
        self.assertIsNone(register.source_release(EXTENSION, "0.1.0"))


def urllib_error(code):
    import urllib.error

    def fail(*args, **kwargs):
        raise urllib.error.HTTPError("https://api.github.com", code, "error", {}, None)

    return fail


class CandidateTest(unittest.TestCase):
    @patch.object(register, "source_release", return_value=SOURCE)
    @patch.object(register, "published_release", return_value=RELEASE)
    def test_unregistered_release_is_a_candidate(self, published, source):
        extensions = {"demo": EXTENSION}
        entries = {"deer-flow/deerflow-extension-demo": {"compatibility": {"0.0.9": {}}}}
        found = register.candidates(extensions, entries)
        self.assertEqual([(slug, version) for slug, _, version, _, _ in found], [("demo", "0.1.0")])

    @patch.object(register, "source_release", return_value=SOURCE)
    @patch.object(register, "published_release", return_value=RELEASE)
    def test_registered_release_is_skipped(self, published, source):
        entries = {"deer-flow/deerflow-extension-demo": {"compatibility": {"0.1.0": {}}}}
        self.assertEqual(register.candidates({"demo": EXTENSION}, entries), [])

    @patch.object(register, "published_release", return_value=None)
    def test_unpublished_extension_is_skipped(self, published):
        self.assertEqual(register.candidates({"demo": EXTENSION}, {}), [])

    @patch.object(register, "source_release", return_value=None)
    @patch.object(register, "published_release", return_value=RELEASE)
    def test_pypi_only_version_is_not_a_candidate(self, published, source):
        """A version without a source release never reaches the Registry."""
        self.assertEqual(register.candidates({"demo": EXTENSION}, {}), [])


class ManifestTest(unittest.TestCase):
    @patch.object(register, "api_json")
    def test_manifest_is_read_at_the_release_tag(self, api_json):
        api_json.return_value = {
            "type": "file",
            "content": base64.b64encode(
                json.dumps({"id": "community.demo", "locales": {"en-US": {}}}).encode()
            ).decode(),
        }
        path = register.manifest_at(EXTENSION, "v0.1.0", "deerflow-extension-demo")
        self.assertEqual(path, "deerflow_extension_demo/deerflow-extension.json")
        self.assertIn("ref=v0.1.0", api_json.call_args.args[0])

    @patch.object(register, "api_json", side_effect=urllib_error(404))
    def test_missing_manifest_is_not_used(self, api_json):
        self.assertIsNone(register.manifest_at(EXTENSION, "v0.1.0", "deerflow-extension-demo"))


class BuildEntryTest(unittest.TestCase):
    @patch.object(register, "manifest_at", return_value="deerflow_extension_demo/deerflow-extension.json")
    def test_new_record_uses_the_packaged_manifest(self, manifest):
        entry = register.build_entry(EXTENSION, "0.1.0", None, SOURCE)
        self.assertEqual(entry["id"], "deer-flow/deerflow-extension-demo")
        self.assertEqual(entry["kind"], "extension")
        self.assertEqual(entry["category"], "other")
        self.assertEqual(entry["distribution"], {"type": "pypi", "package": "deerflow-extension-demo"})
        self.assertEqual(entry["support"]["level"], "community-listed")
        self.assertEqual(
            entry["support"]["issue_url"],
            "https://github.com/deer-flow/deerflow-extension-demo/issues",
        )
        self.assertEqual(
            entry["documentation"]["manifest_path"],
            "deerflow_extension_demo/deerflow-extension.json",
        )
        self.assertEqual(entry["compatibility"], {"0.1.0": {}})
        self.assertNotIn("icon", entry)
        self.assertNotIn("namespace", entry)

    @patch.object(register, "fetch_json", return_value=pypi_release())
    @patch.object(register, "manifest_at", return_value=None)
    def test_record_without_a_manifest_carries_its_own_copy(self, manifest, fetch):
        entry = register.build_entry(EXTENSION, "0.1.0", None, SOURCE)
        self.assertEqual(entry["name"], "Demo")
        self.assertEqual(entry["summary"], "A summary")
        self.assertEqual(entry["docs_url"], "https://github.com/deer-flow/deerflow-extension-demo#readme")
        self.assertNotIn("documentation", entry)

    @patch.object(register, "manifest_at", return_value=None)
    def test_existing_record_keeps_its_evidence(self, manifest):
        existing = {
            "id": "deer-flow/deerflow-extension-demo",
            "kind": "extension",
            "category": "governance",
            "repository_url": "https://github.com/deer-flow/deerflow-extension-demo",
            "distribution": {"type": "pypi", "package": "deerflow-extension-demo"},
            "support": {
                "level": "community-listed",
                "issue_url": "https://github.com/deer-flow/deerflow-extension-demo/issues",
                "maintainers": [{"type": "github-user", "login": "octocat"}],
            },
            "compatibility": {
                "0.1.0": {
                    "verified_hosts": [
                        {
                            "version": "2.2.0",
                            "ci_url": "https://github.com/deer-flow/deerflow-extension-demo/actions/runs/1/job/2",
                        }
                    ]
                }
            },
        }
        entry = register.build_entry(EXTENSION, "0.2.0", existing, SOURCE)
        self.assertEqual(entry["category"], "governance")
        self.assertEqual(entry["support"]["maintainers"], [{"type": "github-user", "login": "octocat"}])
        self.assertIn("0.1.0", entry["compatibility"])
        self.assertEqual(entry["compatibility"]["0.2.0"], {})
        self.assertEqual(list(entry["compatibility"]), ["0.1.0", "0.2.0"])


class DuplicatePullRequestTest(unittest.TestCase):
    @patch.object(register, "catalog_file")
    @patch.object(register, "pull_changes")
    def test_manual_pull_request_for_the_same_version_is_found(self, changes, catalog):
        changes.return_value = {"catalog/extensions/demo.json"}
        catalog.return_value = ({"compatibility": {"0.1.0": {}}}, "sha")
        pulls = [{"number": 7, "head": {"ref": "author/branch"}}]
        self.assertEqual(register.already_registered(pulls, "demo.json", "0.1.0"), 7)

    @patch.object(register, "catalog_file")
    @patch.object(register, "pull_changes")
    def test_pull_request_for_another_version_does_not_match(self, changes, catalog):
        changes.return_value = {"catalog/extensions/demo.json"}
        catalog.return_value = ({"compatibility": {"0.0.9": {}}}, "sha")
        pulls = [{"number": 7, "head": {"ref": "author/branch"}}]
        self.assertIsNone(register.already_registered(pulls, "demo.json", "0.1.0"))

    @patch.object(register, "catalog_file")
    @patch.object(register, "pull_changes")
    def test_pull_request_for_another_extension_does_not_match(self, changes, catalog):
        changes.return_value = {"catalog/extensions/other.json"}
        pulls = [{"number": 7, "head": {"ref": "author/branch"}}]
        self.assertIsNone(register.already_registered(pulls, "demo.json", "0.1.0"))


class PullRequestTest(unittest.TestCase):
    @patch.object(register, "manifest_at", return_value="deerflow_extension_demo/deerflow-extension.json")
    @patch.object(register, "already_registered", return_value=None)
    @patch.object(register, "open_pull_requests", return_value=[])
    @patch.object(register, "catalog_file", return_value=(None, None))
    @patch.object(register, "branch_exists", return_value=False)
    @patch.object(register, "api")
    def test_draft_pull_request_is_opened(self, api, branch, catalog, pulls, duplicate, manifest):
        def respond(endpoint, **kwargs):
            if endpoint.endswith("/git/ref/heads/main"):
                return json.dumps({"object": {"sha": "base-sha"}})
            if endpoint.endswith("/pulls"):
                return json.dumps({"html_url": "https://github.com/deer-flow/deer-flow-registry/pull/1"})
            return ""

        api.side_effect = respond
        entry = register.build_entry(EXTENSION, "0.1.0", None, SOURCE)
        url = register.open_registration_pull_request(
            EXTENSION, "0.1.0", entry, "demo.json", None, SOURCE, RELEASE
        )
        self.assertEqual(url, "https://github.com/deer-flow/deer-flow-registry/pull/1")
        endpoints = [call.args[0] for call in api.call_args_list]
        self.assertEqual(endpoints[0], "repos/deer-flow/deer-flow-registry/git/ref/heads/main")
        self.assertEqual(endpoints[1], "repos/deer-flow/deer-flow-registry/git/refs")
        self.assertEqual(endpoints[2], "repos/deer-flow/deer-flow-registry/contents/catalog/extensions/demo.json")
        self.assertEqual(endpoints[3], "repos/deer-flow/deer-flow-registry/pulls")
        self.assertEqual(
            api.call_args_list[1].kwargs["payload"]["ref"],
            "refs/heads/bot/register-demo-0.1.0",
        )
        pull = api.call_args_list[3].kwargs["payload"]
        self.assertTrue(pull["draft"])
        self.assertEqual(pull["head"], "bot/register-demo-0.1.0")
        self.assertEqual(pull["base"], "main")
        self.assertNotIn("sha", api.call_args_list[2].kwargs["payload"])

    @patch.object(register, "api")
    def test_existing_branch_is_reused_not_reset(self, api):
        """A branch that already carries changes must not be overwritten."""
        api.side_effect = lambda endpoint, **kwargs: (
            json.dumps({"html_url": "https://github.com/deer-flow/deer-flow-registry/pull/1"})
            if endpoint.endswith("/pulls") else ""
        )
        register.open_registration_pull_request(
            EXTENSION, "0.1.0", {}, "demo.json", "sha", SOURCE, RELEASE
        )
        endpoints = [call.args[0] for call in api.call_args_list]
        self.assertNotIn("repos/deer-flow/deer-flow-registry/git/refs", endpoints)
        self.assertNotIn("repos/deer-flow/deer-flow-registry/git/refs/heads/bot/register-demo-0.1.0", endpoints)
        # The existing blob is reused, so earlier changes on the branch survive.
        content = api.call_args_list[1].kwargs["payload"]
        self.assertEqual(content["sha"], "sha")
        self.assertEqual(content["branch"], "bot/register-demo-0.1.0")

    @patch.object(register, "already_registered", return_value=7)
    @patch.object(register, "open_pull_requests", return_value=[])
    def test_duplicate_pull_request_is_not_opened(self, pulls, duplicate):
        self.assertIsNone(register.register(EXTENSION, "0.1.0", SOURCE, RELEASE))

    @patch.object(register, "open_registration_pull_request")
    @patch.object(register, "manifest_at", return_value="deerflow_extension_demo/deerflow-extension.json")
    @patch.object(register, "already_registered", return_value=None)
    @patch.object(register, "open_pull_requests", return_value=[])
    @patch.object(register, "branch_exists", return_value=False)
    @patch.object(register, "catalog_file", return_value=(None, None))
    def test_dry_run_opens_nothing(self, catalog, branch, pulls, duplicate, manifest, opener):
        self.assertIsNone(register.register(EXTENSION, "0.1.0", SOURCE, RELEASE, dry_run=True))
        opener.assert_not_called()


class WorkflowTest(unittest.TestCase):
    """The registration workflow must not change the App installation."""

    def setUp(self):
        self.workflow = (ROOT / ".github/workflows/register-extension.yml").read_text()

    def test_installation_is_not_changed_at_runtime(self):
        self.assertNotIn("user/installations", self.workflow)

    def test_token_is_scoped_to_the_registry(self):
        self.assertIn("repositories: deer-flow-registry", self.workflow)
        self.assertNotIn("repositories: '", self.workflow)

    def test_dry_run_only_reads(self):
        self.assertIn("--dry-run", self.workflow)


if __name__ == "__main__":
    unittest.main()
