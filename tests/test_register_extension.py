import json
import subprocess
import unittest
from unittest.mock import patch

from scripts import register_extension as register


def release(version="0.1.0", *, wheel=True, yanked=False):
    return {
        "info": {"version": version, "summary": "A summary"},
        "urls": [
            {"packagetype": "bdist_wheel", "yanked": yanked, "filename": "demo-0.1.0-py3-none-any.whl"},
            {"packagetype": "sdist", "yanked": False, "filename": "demo-0.1.0.tar.gz"},
        ] if wheel else [],
    }


EXTENSION = {
    "id": "deer-flow/deerflow-extension-demo",
    "package": "deerflow-extension-demo",
    "slug": "demo",
}


class PublishedVersionTest(unittest.TestCase):
    @patch.object(register, "fetch_json", return_value=release())
    def test_wheel_release_is_published(self, fetch):
        self.assertEqual(register.published_version("deerflow-extension-demo"), "0.1.0")

    @patch.object(register, "fetch_json", return_value=release(wheel=False))
    def test_source_only_release_is_not_published(self, fetch):
        self.assertIsNone(register.published_version("deerflow-extension-demo"))

    @patch.object(register, "fetch_json", return_value=release(yanked=True))
    def test_yanked_wheel_is_not_published(self, fetch):
        self.assertIsNone(register.published_version("deerflow-extension-demo"))


class CandidateTest(unittest.TestCase):
    @patch.object(register, "published_version", return_value="0.2.0")
    def test_unregistered_release_is_a_candidate(self, published):
        extensions = {"demo": EXTENSION}
        entries = {"deer-flow/deerflow-extension-demo": {"compatibility": {"0.1.0": {}}}}
        self.assertEqual(
            register.candidates(extensions, entries),
            [("demo", EXTENSION, "0.2.0")],
        )

    @patch.object(register, "published_version", return_value="0.1.0")
    def test_registered_release_is_skipped(self, published):
        extensions = {"demo": EXTENSION}
        entries = {"deer-flow/deerflow-extension-demo": {"compatibility": {"0.1.0": {}}}}
        self.assertEqual(register.candidates(extensions, entries), [])

    @patch.object(register, "published_version", return_value=None)
    def test_unpublished_extension_is_skipped(self, published):
        self.assertEqual(register.candidates({"demo": EXTENSION}, {}), [])


class BuildEntryTest(unittest.TestCase):
    @patch.object(register, "manifest_path", return_value="deerflow_extension_demo/deerflow-extension.json")
    def test_new_record_uses_the_packaged_manifest(self, manifest):
        entry = register.build_entry(EXTENSION, "0.1.0", None)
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

    @patch.object(register, "fetch_json", return_value=release())
    @patch.object(register, "manifest_path", return_value=None)
    def test_record_without_a_manifest_carries_its_own_copy(self, manifest, fetch):
        entry = register.build_entry(EXTENSION, "0.1.0", None)
        self.assertEqual(entry["name"], "Demo")
        self.assertEqual(entry["summary"], "A summary")
        self.assertEqual(entry["docs_url"], "https://github.com/deer-flow/deerflow-extension-demo#readme")
        self.assertNotIn("documentation", entry)

    @patch.object(register, "manifest_path", return_value="deerflow_extension_demo/deerflow-extension.json")
    def test_existing_record_keeps_its_evidence(self, manifest):
        existing = {
            "id": "deer-flow/deerflow-extension-demo",
            "kind": "extension",
            "category": "governance",
            "repository_url": "https://github.com/deer-flow/deerflow-extension-demo",
            "documentation": {"manifest_path": "deerflow_extension_demo/deerflow-extension.json"},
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
        entry = register.build_entry(EXTENSION, "0.2.0", existing)
        self.assertEqual(entry["category"], "governance")
        self.assertEqual(entry["support"]["maintainers"], [{"type": "github-user", "login": "octocat"}])
        self.assertIn("0.1.0", entry["compatibility"])
        self.assertEqual(entry["compatibility"]["0.2.0"], {})
        self.assertEqual(list(entry["compatibility"]), ["0.1.0", "0.2.0"])


class PullRequestTest(unittest.TestCase):
    @patch.object(register, "open_pull_requests", return_value=set())
    @patch.object(register, "catalog_file", return_value=(None, None))
    @patch.object(register, "manifest_path", return_value="deerflow_extension_demo/deerflow-extension.json")
    @patch.object(register, "api")
    def test_draft_pull_request_is_opened(self, api, manifest, catalog, pulls):
        def respond(endpoint, **kwargs):
            if endpoint.endswith("/git/ref/heads/main"):
                return json.dumps({"object": {"sha": "base-sha"}})
            if endpoint.endswith("/git/ref/heads/bot/register-demo-0.1.0"):
                raise subprocess.CalledProcessError(1, "gh api")
            if endpoint.endswith("/pulls"):
                return json.dumps({"html_url": "https://github.com/deer-flow/deer-flow-registry/pull/1"})
            return ""

        api.side_effect = respond
        entry = register.build_entry(EXTENSION, "0.1.0", None)
        url = register.open_registration_pull_request(
            EXTENSION, "0.1.0", entry, "demo.json", None
        )
        self.assertEqual(url, "https://github.com/deer-flow/deer-flow-registry/pull/1")
        endpoints = [call.args[0] for call in api.call_args_list]
        self.assertEqual(endpoints[0], "repos/deer-flow/deer-flow-registry/git/ref/heads/main")
        self.assertEqual(endpoints[1], "repos/deer-flow/deer-flow-registry/git/ref/heads/bot/register-demo-0.1.0")
        self.assertEqual(endpoints[2], "repos/deer-flow/deer-flow-registry/git/refs")
        self.assertEqual(endpoints[3], "repos/deer-flow/deer-flow-registry/contents/catalog/extensions/demo.json")
        self.assertEqual(endpoints[4], "repos/deer-flow/deer-flow-registry/pulls")
        self.assertEqual(
            api.call_args_list[2].kwargs["payload"]["ref"],
            "refs/heads/bot/register-demo-0.1.0",
        )
        pull = api.call_args_list[4].kwargs["payload"]
        self.assertTrue(pull["draft"])
        self.assertEqual(pull["head"], "bot/register-demo-0.1.0")
        self.assertEqual(pull["base"], "main")
        self.assertNotIn("sha", api.call_args_list[3].kwargs["payload"])

    @patch.object(register, "api")
    def test_leftover_branch_is_reset(self, api):
        def respond(endpoint, **kwargs):
            if endpoint.endswith("/git/ref/heads/main"):
                return json.dumps({"object": {"sha": "base-sha"}})
            return ""

        api.side_effect = respond
        register.ensure_branch("bot/register-demo-0.1.0", "base-sha")
        endpoints = [call.args[0] for call in api.call_args_list]
        self.assertEqual(endpoints[0], "repos/deer-flow/deer-flow-registry/git/ref/heads/bot/register-demo-0.1.0")
        self.assertEqual(endpoints[1], "repos/deer-flow/deer-flow-registry/git/refs/heads/bot/register-demo-0.1.0")
        self.assertEqual(api.call_args_list[1].kwargs["method"], "PATCH")
        self.assertEqual(api.call_args_list[1].kwargs["payload"]["sha"], "base-sha")

    @patch.object(register, "open_pull_requests", return_value={"bot/register-demo-0.1.0"})
    @patch.object(register, "catalog_file", return_value=(None, None))
    def test_open_pull_request_is_not_repeated(self, catalog, pulls):
        self.assertIsNone(register.register(EXTENSION, "0.1.0"))

    @patch.object(register, "open_pull_requests", return_value=set())
    @patch.object(register, "catalog_file", return_value=({"compatibility": {"0.1.0": {}}}, "sha"))
    def test_registered_version_is_not_repeated(self, catalog, pulls):
        self.assertIsNone(register.register(EXTENSION, "0.1.0"))

    @patch.object(register, "open_registration_pull_request")
    @patch.object(register, "manifest_path", return_value="deerflow_extension_demo/deerflow-extension.json")
    @patch.object(register, "open_pull_requests", return_value=set())
    @patch.object(register, "catalog_file", return_value=(None, None))
    def test_dry_run_opens_nothing(self, catalog, pulls, manifest, opener):
        self.assertIsNone(register.register(EXTENSION, "0.1.0", dry_run=True))
        opener.assert_not_called()


if __name__ == "__main__":
    unittest.main()
