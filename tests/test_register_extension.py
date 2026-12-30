import argparse
import base64
import io
import json
import ssl
import subprocess
import unittest
import urllib.error
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import call, patch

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


def manifest_document(category=None):
    document = {"id": "community.demo", "locales": {"en-US": {"title": "Demo", "description": "Demo description"}}}
    if category:
        document["category"] = category
    return {
        "type": "file",
        "content": base64.b64encode(json.dumps(document).encode()).decode(),
    }


def catalog_document(compatibility):
    return {
        "type": "file",
        "content": base64.b64encode(json.dumps({
            "id": "deer-flow/deerflow-extension-demo",
            "kind": "extension",
            "distribution": {"type": "pypi", "package": "deerflow-extension-demo"},
            "compatibility": compatibility,
        }).encode()).decode(),
    }


EXTENSION = {
    "id": "deer-flow/deerflow-extension-demo",
    "package": "deerflow-extension-demo",
    "slug": "demo",
}
SOURCE = {"tag": "v0.1.0", "commit": "c" * 40, "url": "https://example.invalid/release"}
RELEASE = {"version": "0.1.0", "wheel": "demo-0.1.0-py3-none-any.whl", "sha256": "abc123"}


def http_error(code):
    import urllib.error

    def fail(*args, **kwargs):
        raise urllib.error.HTTPError("https://api.github.com", code, "error", {}, None)

    return fail


class PublicJsonRetryTest(unittest.TestCase):
    def response(self):
        return io.BytesIO(json.dumps(pypi_release()).encode())

    def test_pypi_recovers_from_wrapped_tls_handshake_timeout(self):
        error = urllib.error.URLError(TimeoutError("TLS handshake timed out"))
        stderr = io.StringIO()
        stdout = io.StringIO()
        with patch("urllib.request.urlopen", side_effect=[error, self.response()]) as open_url, \
                patch("time.sleep") as sleep, redirect_stderr(stderr), redirect_stdout(stdout):
            release = register.published_release("deerflow-extension-demo")
        self.assertEqual(release["version"], "0.1.0")
        self.assertEqual(open_url.call_count, 2)
        sleep.assert_called_once_with(2)
        self.assertEqual(stdout.getvalue(), "")
        self.assertIn("retry", stderr.getvalue().lower())

    def test_discovery_output_survives_a_temporary_pypi_failure(self):
        stdout = io.StringIO()
        with patch.object(register, "hosted_extensions", return_value={"demo": EXTENSION}), \
                patch.object(register, "catalog", return_value={}), \
                patch.object(register, "source_release", return_value=SOURCE), \
                patch("urllib.request.urlopen", side_effect=[TimeoutError(), self.response()]), \
                patch("time.sleep"), redirect_stdout(stdout), redirect_stderr(io.StringIO()):
            register.run(argparse.Namespace(discover=True, extension="", dry_run=False))
        self.assertEqual(stdout.getvalue(), 'extensions=["demo"]\n')

    def test_retries_raw_timeout_and_transient_http_error(self):
        url = register.PYPI_URL.format(package="deerflow-extension-demo")
        error = urllib.error.HTTPError(url, 503, "unavailable", {}, None)
        with patch("urllib.request.urlopen", side_effect=[TimeoutError(), error, self.response()]) as open_url, \
                patch("time.sleep") as sleep, redirect_stderr(io.StringIO()):
            self.assertEqual(register.published_release("deerflow-extension-demo")["version"], "0.1.0")
        self.assertEqual(open_url.call_count, 3)
        self.assertEqual(sleep.call_args_list, [call(2), call(4)])

    def test_exhaustion_stays_an_error_not_an_unpublished_release(self):
        with patch("urllib.request.urlopen", side_effect=TimeoutError("timed out")) as open_url, \
                patch("time.sleep") as sleep, redirect_stderr(io.StringIO()):
            with self.assertRaises(TimeoutError):
                register.published_release("deerflow-extension-demo")
        self.assertEqual(open_url.call_count, 3)
        self.assertEqual(sleep.call_args_list, [call(2), call(4)])

    def test_missing_package_is_not_retried(self):
        url = register.PYPI_URL.format(package="deerflow-extension-demo")
        error = urllib.error.HTTPError(url, 404, "not found", {}, None)
        with patch("urllib.request.urlopen", side_effect=error) as open_url, patch("time.sleep") as sleep:
            self.assertIsNone(register.published_release("deerflow-extension-demo"))
        open_url.assert_called_once()
        sleep.assert_not_called()

    def test_permanent_tls_error_is_not_retried(self):
        error = urllib.error.URLError(ssl.SSLCertVerificationError("certificate verification failed"))
        with patch("urllib.request.urlopen", side_effect=error) as open_url, patch("time.sleep") as sleep:
            with self.assertRaises(urllib.error.URLError):
                register.published_release("deerflow-extension-demo")
        open_url.assert_called_once()
        sleep.assert_not_called()

    def test_malformed_json_is_not_retried(self):
        with patch("urllib.request.urlopen", return_value=io.BytesIO(b"invalid")) as open_url, \
                patch("time.sleep") as sleep:
            with self.assertRaises(json.JSONDecodeError):
                register.published_release("deerflow-extension-demo")
        open_url.assert_called_once()
        sleep.assert_not_called()

    def test_rate_limit_respects_retry_after(self):
        url = register.PYPI_URL.format(package="deerflow-extension-demo")
        error = urllib.error.HTTPError(url, 429, "rate limited", {"Retry-After": "7"}, None)
        with patch("urllib.request.urlopen", side_effect=[error, self.response()]), \
                patch("time.sleep") as sleep, redirect_stderr(io.StringIO()):
            self.assertEqual(register.published_release("deerflow-extension-demo")["version"], "0.1.0")
        sleep.assert_called_once_with(7)

    def test_long_retry_after_defers_to_next_scheduled_run(self):
        url = register.PYPI_URL.format(package="deerflow-extension-demo")
        error = urllib.error.HTTPError(url, 429, "rate limited", {"Retry-After": "120"}, None)
        with patch("urllib.request.urlopen", side_effect=error) as open_url, patch("time.sleep") as sleep:
            with self.assertRaises(urllib.error.HTTPError):
                register.published_release("deerflow-extension-demo")
        open_url.assert_called_once()
        sleep.assert_not_called()


class GitHubRateLimitTest(unittest.TestCase):
    def test_short_reset_is_honored(self):
        error = urllib.error.HTTPError(
            "https://api.github.com", 403, "rate limit exceeded",
            {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1010"}, None,
        )
        with patch("urllib.request.urlopen", side_effect=[error, io.BytesIO(b'{"ok": true}')]) as request, \
                patch("time.time", return_value=1000), patch("time.sleep") as sleep, redirect_stderr(io.StringIO()):
            self.assertEqual(register.api_json("repos/deer-flow/demo/releases/latest"), {"ok": True})
        self.assertEqual(request.call_count, 2)
        sleep.assert_called_once_with(10)

    def test_long_limit_is_reported_without_retry(self):
        error = urllib.error.HTTPError(
            "https://api.github.com", 429, "rate limited", {"Retry-After": "120"}, None,
        )
        stderr = io.StringIO()
        with patch("urllib.request.urlopen", side_effect=error) as request, patch("time.sleep") as sleep, redirect_stderr(stderr):
            with self.assertRaises(urllib.error.HTTPError):
                register.api_json("repos/deer-flow/demo/releases/latest")
        request.assert_called_once()
        sleep.assert_not_called()
        self.assertIn("defer", stderr.getvalue().lower())

    def test_secondary_rate_limit_without_delay_is_deferred(self):
        error = urllib.error.HTTPError(
            "https://api.github.com", 403, "Forbidden", {},
            io.BytesIO(b'{"message":"You have exceeded a secondary rate limit."}'),
        )
        stderr = io.StringIO()
        with patch("urllib.request.urlopen", side_effect=error) as request, patch("time.sleep") as sleep, redirect_stderr(stderr):
            with self.assertRaises(urllib.error.HTTPError):
                register.api_json("repos/deer-flow/demo/releases/latest")
        request.assert_called_once()
        sleep.assert_not_called()
        self.assertIn("defer", stderr.getvalue().lower())

    def test_wait_budget_is_shared_across_retries(self):
        def limit():
            return urllib.error.HTTPError(
                "https://api.github.com", 429, "rate limited", {"Retry-After": "20"}, None,
            )
        with patch("urllib.request.urlopen", side_effect=[limit(), limit()]) as request, patch("time.sleep") as sleep, redirect_stderr(io.StringIO()):
            with self.assertRaises(urllib.error.HTTPError):
                register.api_json("repos/deer-flow/demo/releases/latest")
        self.assertEqual(request.call_count, 2)
        sleep.assert_called_once_with(20)

    def test_permission_denied_is_not_a_rate_limit(self):
        error = urllib.error.HTTPError("https://api.github.com", 403, "Forbidden", {}, None)
        stderr = io.StringIO()
        with patch("urllib.request.urlopen", side_effect=error) as request, patch("time.sleep") as sleep, redirect_stderr(stderr):
            with self.assertRaises(urllib.error.HTTPError):
                register.api_json("repos/deer-flow/demo/releases/latest")
        request.assert_called_once()
        sleep.assert_not_called()
        self.assertNotIn("defer", stderr.getvalue().lower())


class EarlyDeduplicationTest(unittest.TestCase):
    def invoke(self, **kwargs):
        register.run(argparse.Namespace(discover=False, extension="demo", dry_run=False, **kwargs))

    def test_discovery_does_not_read_github_source(self):
        stdout = io.StringIO()
        with patch.object(register, "hosted_extensions", return_value={"demo": EXTENSION}), \
                patch.object(register, "catalog", return_value={}), \
                patch.object(register, "published_release", return_value=RELEASE), \
                patch.object(register, "source_release", side_effect=AssertionError("unnecessary GitHub read")), redirect_stdout(stdout):
            register.run(argparse.Namespace(discover=True, extension="demo", dry_run=False))
        self.assertEqual(stdout.getvalue(), 'extensions=["demo"]\n')

    def test_existing_draft_avoids_github_source(self):
        with patch.object(register, "hosted_extensions", return_value={"demo": EXTENSION}), \
                patch.object(register, "catalog", return_value={}), \
                patch.object(register, "published_release", return_value=RELEASE), \
                patch.object(register, "open_pull_requests", return_value=[]), \
                patch.object(register, "duplicate_registration", return_value=(36, "registered")), \
                patch.object(register, "source_release", side_effect=AssertionError("unnecessary GitHub read")), \
                patch.object(register, "open_registration_pull_request") as opener, redirect_stdout(io.StringIO()):
            self.invoke()
        opener.assert_not_called()

    def test_live_main_record_avoids_github_source_even_if_pages_lags(self):
        with patch.object(register, "open_pull_requests", return_value=[]), \
                patch.object(register, "catalog_file", return_value=({"compatibility": {"0.1.0": {}}}, "sha")), \
                patch.object(register, "source_release", side_effect=AssertionError("unnecessary GitHub read")), redirect_stdout(io.StringIO()):
            self.assertIsNone(register.register(EXTENSION, "0.1.0", RELEASE))

    def test_existing_branch_avoids_github_source(self):
        with patch.object(register, "open_pull_requests", return_value=[]), \
                patch.object(register, "branch_exists", return_value=True), \
                patch.object(register, "catalog_file", side_effect=[(None, None), ({"compatibility": {"0.1.0": {}}}, "sha")]), \
                patch.object(register, "source_release", side_effect=AssertionError("unnecessary GitHub read")), redirect_stdout(io.StringIO()):
            self.assertIsNone(register.register(EXTENSION, "0.1.0", RELEASE))

    def test_new_candidate_without_source_never_opens_pr(self):
        with patch.object(register, "hosted_extensions", return_value={"demo": EXTENSION}), \
                patch.object(register, "catalog", return_value={}), \
                patch.object(register, "published_release", return_value=RELEASE), \
                patch.object(register, "open_pull_requests", return_value=[]), \
                patch.object(register, "duplicate_registration", return_value=(None, None)), \
                patch.object(register, "branch_exists", return_value=False), \
                patch.object(register, "catalog_file", return_value=(None, None)), \
                patch.object(register, "source_release", return_value=None) as source, \
                patch.object(register, "open_registration_pull_request") as opener, redirect_stderr(io.StringIO()):
            self.invoke()
        source.assert_called_once_with(EXTENSION, "0.1.0")
        opener.assert_not_called()

    def test_new_candidate_verifies_source_once_before_opening(self):
        with patch.object(register, "hosted_extensions", return_value={"demo": EXTENSION}), \
                patch.object(register, "catalog", return_value={}), \
                patch.object(register, "published_release", return_value=RELEASE), \
                patch.object(register, "open_pull_requests", return_value=[]), \
                patch.object(register, "duplicate_registration", return_value=(None, None)), \
                patch.object(register, "branch_exists", return_value=False), \
                patch.object(register, "catalog_file", return_value=(None, None)), \
                patch.object(register, "source_release", return_value=SOURCE) as source, \
                patch.object(register, "manifest_at", return_value={"path": "demo/deerflow-extension.json", "manifest": {"category": "other"}}), \
                patch.object(register, "open_registration_pull_request", return_value="https://example.invalid/pr") as opener, redirect_stdout(io.StringIO()):
            self.invoke()
        source.assert_called_once_with(EXTENSION, "0.1.0")
        self.assertEqual(opener.call_args.args[-2:], (SOURCE, RELEASE))
        self.assertIn("0.1.0", opener.call_args.args[2]["compatibility"])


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

    @patch.object(register, "api_json", side_effect=http_error(404))
    def test_missing_release_is_not_a_source(self, api_json):
        self.assertIsNone(register.source_release(EXTENSION, "0.1.0"))

    @patch.object(register, "api_json")
    def test_draft_release_is_not_a_source(self, api_json):
        api_json.side_effect = [github_release(draft=True)]
        self.assertIsNone(register.source_release(EXTENSION, "0.1.0"))


class CandidateTest(unittest.TestCase):
    @patch.object(register, "source_release", return_value=SOURCE)
    @patch.object(register, "published_release", return_value=RELEASE)
    def test_unregistered_release_is_a_candidate(self, published, source):
        entries = {"deer-flow/deerflow-extension-demo": {"compatibility": {"0.0.9": {}}}}
        found = register.candidates({"demo": EXTENSION}, entries)
        self.assertEqual([(slug, version) for slug, _, version, _ in found], [("demo", "0.1.0")])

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
    def test_pypi_only_version_is_only_a_potential_candidate(self, published, source):
        """Discovery does not claim source verification; registration checks it."""
        self.assertEqual(register.candidates({"demo": EXTENSION}, {}), [("demo", EXTENSION, "0.1.0", RELEASE)])
        source.assert_not_called()


class DiscoveryOutputTest(unittest.TestCase):
    """The discovery command writes a machine-readable output file."""

    @patch.object(register, "source_release", return_value=None)
    @patch.object(register, "published_release", return_value=RELEASE)
    @patch.object(register, "catalog", return_value={})
    def test_potential_candidate_keeps_stdout_machine_readable(self, catalog, published, source):
        stdout = io.StringIO()
        with redirect_stdout(stdout):
            register.run(argparse.Namespace(discover=True, extension="vicevox", dry_run=False))
        self.assertEqual(stdout.getvalue(), 'extensions=["vicevox"]\n')
        source.assert_not_called()

    @patch.object(register, "source_release", return_value=None)
    @patch.object(register, "published_release", return_value=RELEASE)
    @patch.object(register, "catalog", return_value={})
    def test_discovery_does_not_emit_source_diagnostics(self, catalog, published, source):
        stderr = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(stderr):
            register.run(argparse.Namespace(discover=True, extension="vicevox", dry_run=False))
        self.assertEqual(stderr.getvalue(), "")
        source.assert_not_called()


class ManifestTest(unittest.TestCase):
    @patch.object(register, "api_json")
    def test_manifest_is_read_at_the_resolved_commit(self, api_json):
        api_json.return_value = manifest_document()
        found = register.manifest_at(EXTENSION, "c" * 40, "deerflow-extension-demo")
        self.assertEqual(found["path"], "deerflow_extension_demo/deerflow-extension.json")
        self.assertIn(f"ref={'c' * 40}", api_json.call_args.args[0])

    @patch.object(register, "api_json", side_effect=http_error(404))
    def test_missing_manifest_is_not_used(self, api_json):
        self.assertIsNone(register.manifest_at(EXTENSION, "c" * 40, "deerflow-extension-demo"))


class BuildEntryTest(unittest.TestCase):
    @patch.object(register, "manifest_at", return_value={"path": "demo/deerflow-extension.json", "manifest": {"id": "community.demo", "locales": {}}})
    def test_first_registration_records_explicit_extension_maintainer(self, manifest):
        extension = register.hosted_extensions()["vicevox"]
        entry = register.build_entry(extension, "0.1.0", None, SOURCE)
        self.assertEqual(entry["support"].get("maintainers"), [
            {"type": "github-user", "login": "zhom"},
        ])
        self.assertEqual(entry["compatibility"], {"0.1.0": {}})

    @patch.object(register, "manifest_at", return_value={"path": "demo/deerflow-extension.json", "manifest": {"id": "community.demo", "locales": {}}})
    def test_first_registration_without_explicit_maintainer_does_not_guess(self, manifest):
        extension = register.hosted_extensions()["agent-teams"]
        entry = register.build_entry(extension, "0.1.0", None, SOURCE)
        self.assertNotIn("maintainers", entry["support"])

    @patch.object(register, "manifest_at", return_value={"path": "demo/deerflow-extension.json", "manifest": {"id": "community.demo", "locales": {}}})
    def test_initial_contacts_exclude_read_write_admin_and_unrelated_repo(self, manifest):
        declaration = (ROOT / "terraform/vicevox.tf").read_text()
        declaration += """
resource "github_repository_collaborator" "second" {
  for_each = toset(["second-maintainer", "ZHOM"])
  repository = github_repository.vicevox.name
  permission = "maintain"
}
resource "github_repository_collaborator" "writer" {
  username = "writer"
  repository = github_repository.vicevox.name
  permission = "write"
}
resource "github_repository_collaborator" "admin" {
  username = "org-admin"
  repository = github_repository.vicevox.name
  permission = "admin"
}
resource "github_repository_collaborator" "unrelated" {
  username = "other-maintainer"
  repository = github_repository.other.name
  permission = "maintain"
}
"""
        extension = register.hosted_extensions()["vicevox"]
        with patch.object(Path, "read_text", return_value=declaration):
            entry = register.build_entry(extension, "0.1.0", None, SOURCE)
        self.assertEqual(entry["support"].get("maintainers"), [
            {"type": "github-user", "login": "zhom"},
            {"type": "github-user", "login": "second-maintainer"},
        ])

    def test_existing_missing_or_empty_maintainers_remains_curated(self):
        extension = register.hosted_extensions()["vicevox"]
        for support in ({"level": "community-listed"}, {"level": "community-listed", "maintainers": []}):
            with self.subTest(support=support):
                existing = {"support": dict(support), "compatibility": {"0.1.0": {}}}
                entry = register.build_entry(extension, "0.2.0", existing, SOURCE)
                self.assertEqual(entry["support"], support)

    @patch.object(register, "manifest_at")
    def test_new_record_uses_the_packaged_manifest(self, manifest):
        manifest.return_value = {
            "path": "deerflow_extension_demo/deerflow-extension.json",
            "manifest": {"id": "community.demo", "locales": {}, "category": "governance"},
        }
        entry = register.build_entry(EXTENSION, "0.1.0", None, SOURCE)
        self.assertEqual(entry["id"], "deer-flow/deerflow-extension-demo")
        self.assertEqual(entry["kind"], "extension")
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

    @patch.object(register, "manifest_at")
    def test_category_comes_from_the_released_manifest(self, manifest):
        manifest.return_value = {
            "path": "deerflow_extension_demo/deerflow-extension.json",
            "manifest": {"id": "community.demo", "locales": {}, "category": "governance"},
        }
        entry = register.build_entry(EXTENSION, "0.1.0", None, SOURCE)
        self.assertEqual(entry["category"], "governance")

    @patch.object(register, "manifest_at")
    def test_unknown_manifest_category_falls_back_to_other(self, manifest):
        manifest.return_value = {
            "path": "deerflow_extension_demo/deerflow-extension.json",
            "manifest": {"id": "community.demo", "locales": {}, "category": "nonsense"},
        }
        entry = register.build_entry(EXTENSION, "0.1.0", None, SOURCE)
        self.assertEqual(entry["category"], "other")

    @patch.object(register, "fetch_json", return_value=pypi_release())
    @patch.object(register, "manifest_at", return_value=None)
    def test_record_without_a_manifest_carries_its_own_copy(self, manifest, fetch):
        entry = register.build_entry(EXTENSION, "0.1.0", None, SOURCE)
        self.assertEqual(entry["name"], "Demo")
        self.assertEqual(entry["summary"], "A summary")
        self.assertEqual(entry["docs_url"], "https://github.com/deer-flow/deerflow-extension-demo#readme")
        self.assertNotIn("documentation", entry)

    @patch.object(register, "manifest_at", return_value=None)
    def test_existing_record_keeps_its_curated_category(self, manifest):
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


class MetadataRefreshTest(unittest.TestCase):
    def legacy(self):
        return {
            "id": EXTENSION["id"], "kind": "extension", "category": "governance",
            "repository_url": f"https://github.com/{EXTENSION['id']}",
            "name": "Curated title", "summary": "Curated summary",
            "docs_url": "https://example.invalid/custom-docs",
            "distribution": {"type": "pypi", "package": EXTENSION["package"]},
            "support": {"level": "community-listed", "maintainers": [{"type": "github-user", "login": "octocat"}]},
            "compatibility": {"0.1.0": {"verified_hosts": [{"version": "2.2.0", "ci_url": "https://example.invalid/ci"}]}},
        }

    def manifest(self):
        return {"path": "deerflow_extension_demo/deerflow-extension.json", "manifest": {
            "id": "community.demo", "category": "workspace", "icon": "file-text",
            "locales": {"en-US": {"title": "Demo", "description": "English"},
                        "zh-CN": {"title": "示例", "description": "中文"}},
            "docs_url": "https://example.invalid/new-docs",
        }}

    def test_existing_legacy_record_adopts_release_manifest_without_overwriting_fields(self):
        import copy
        old = self.legacy()
        before = copy.deepcopy(old)
        with patch.object(register, "manifest_at", return_value=self.manifest()) as manifest:
            entry = register.build_entry(EXTENSION, "0.2.0", old, SOURCE)
        manifest.assert_called_once_with(EXTENSION, SOURCE["commit"], EXTENSION["package"])
        self.assertEqual(entry["documentation"], {"manifest_path": self.manifest()["path"]})
        for key in before:
            if key != "compatibility":
                self.assertEqual(entry[key], before[key])
        self.assertEqual(entry["compatibility"], {**before["compatibility"], "0.2.0": {}})

    def test_invalid_release_manifest_is_not_adopted(self):
        data = self.manifest()["manifest"]
        del data["locales"]["zh-CN"]["description"]
        encoded = {"type": "file", "content": base64.b64encode(json.dumps(data).encode()).decode()}
        with patch.object(register, "api_json", return_value=encoded), redirect_stderr(io.StringIO()):
            entry = register.build_entry(EXTENSION, "0.2.0", self.legacy(), SOURCE)
        self.assertNotIn("documentation", entry)

    def test_manifest_with_credential_bearing_docs_url_is_not_adopted(self):
        data = self.manifest()["manifest"]
        data["docs_url"] = "https://user:secret@example.invalid/docs"
        encoded = {"type": "file", "content": base64.b64encode(json.dumps(data).encode()).decode()}
        with patch.object(register, "api_json", return_value=encoded), redirect_stderr(io.StringIO()):
            self.assertIsNone(register.manifest_at(EXTENSION, SOURCE["commit"], EXTENSION["package"]))

    def test_invalid_manifest_data_is_not_used(self):
        data = self.manifest()["manifest"]
        del data["locales"]["zh-CN"]["description"]
        encoded = {"type": "file", "content": base64.b64encode(json.dumps(data).encode()).decode()}
        with patch.object(register, "api_json", return_value=encoded), redirect_stderr(io.StringIO()):
            self.assertIsNone(register.manifest_at(EXTENSION, SOURCE["commit"], EXTENSION["package"]))

    def test_existing_documentation_reference_is_not_overwritten(self):
        old = self.legacy()
        old["documentation"] = {"manifest_path": "custom/deerflow-extension.json"}
        with patch.object(register, "manifest_at", return_value=self.manifest()):
            entry = register.build_entry(EXTENSION, "0.2.0", old, SOURCE)
        self.assertEqual(entry["documentation"], {"manifest_path": "custom/deerflow-extension.json"})

    def test_missing_manifest_keeps_legacy_record(self):
        old = self.legacy()
        with patch.object(register, "manifest_at", return_value=None):
            entry = register.build_entry(EXTENSION, "0.2.0", old, SOURCE)
        self.assertNotIn("documentation", entry)
        self.assertEqual(entry["summary"], "Curated summary")

    def test_release_metadata_differences_are_review_notes_not_curated_field_updates(self):
        old = self.legacy()
        published = {**old, "name": "Previous", "summary": "Old", "locales": {"en-US": {"title": "Previous", "description": "Old"}}}
        notes = []
        with patch.object(register, "manifest_at", return_value=self.manifest()):
            entry = register.build_entry(EXTENSION, "0.2.0", old, SOURCE, published_entry=published, metadata_notes=notes)
        self.assertEqual(entry["category"], "governance")
        self.assertTrue(any("category" in note for note in notes))
        self.assertTrue(any("locales" in note for note in notes))
        body = register.pull_body(EXTENSION, "0.2.0", "demo.json", "sha", SOURCE, RELEASE, metadata_notes=notes)
        self.assertIn("Metadata review", body)
        self.assertIn("locales", body)

    def test_metadata_refresh_reuses_the_single_version_registration_draft(self):
        old = self.legacy()
        manifest = self.manifest()
        def respond(endpoint, **kwargs):
            if endpoint.endswith("/git/ref/heads/main"):
                return json.dumps({"object": {"sha": "base"}})
            if endpoint.endswith("/pulls"):
                return json.dumps({"html_url": "https://example.invalid/pr"})
            return ""
        with patch.object(register, "open_pull_requests", return_value=[]),                 patch.object(register, "duplicate_registration", return_value=(None, None)),                 patch.object(register, "catalog_file", return_value=(old, "old-blob")),                 patch.object(register, "branch_exists", return_value=False),                 patch.object(register, "source_release", return_value=SOURCE),                 patch.object(register, "manifest_at", return_value=manifest),                 patch.object(register, "api", side_effect=respond) as api, redirect_stdout(io.StringIO()):
            self.assertEqual(register.register(EXTENSION, "0.2.0", RELEASE, published_entry=old), "https://example.invalid/pr")
        writes = [item.kwargs["payload"] for item in api.call_args_list if item.kwargs.get("method") == "PUT"]
        self.assertEqual(len(writes), 1)
        entry = json.loads(base64.b64decode(writes[0]["content"]))
        self.assertEqual(entry["documentation"]["manifest_path"], manifest["path"])
        self.assertIn("0.1.0", entry["compatibility"])
        self.assertIn("0.2.0", entry["compatibility"])
        self.assertEqual(entry["support"], old["support"])
        prs = [item.kwargs["payload"] for item in api.call_args_list if item.args[0].endswith("/pulls")]
        self.assertEqual(len(prs), 1)
        self.assertTrue(prs[0]["draft"])
        self.assertIn("Added documentation.manifest_path", prs[0]["body"])

    def test_unchanged_linked_manifest_has_no_metadata_review_differences(self):
        old = self.legacy()
        data = self.manifest()
        old["documentation"] = {"manifest_path": data["path"]}
        manifest = data["manifest"]
        old["category"] = manifest["category"]
        published = {**old, "name": "Demo", "summary": "English", "locales": manifest["locales"],
                     "icon": manifest["icon"], "namespace": manifest["id"], "docs_url": manifest["docs_url"]}
        notes = []
        with patch.object(register, "manifest_at", return_value=data):
            register.build_entry(EXTENSION, "0.2.0", old, SOURCE, published_entry=published, metadata_notes=notes)
        self.assertEqual(notes, [])

    def test_first_registration_missing_chinese_is_reported_not_blocked(self):
        data = self.manifest()
        del data["manifest"]["locales"]["zh-CN"]
        notes = []
        with patch.object(register, "manifest_at", return_value=data):
            entry = register.build_entry(EXTENSION, "0.1.0", None, SOURCE, metadata_notes=notes)
        self.assertIn("documentation", entry)
        self.assertTrue(any("zh-CN" in note for note in notes))

    def test_missing_chinese_locale_is_nonblocking_and_reported(self):
        old = self.legacy()
        data = self.manifest()
        del data["manifest"]["locales"]["zh-CN"]
        notes = []
        with patch.object(register, "manifest_at", return_value=data):
            entry = register.build_entry(EXTENSION, "0.2.0", old, SOURCE, metadata_notes=notes)
        self.assertIn("documentation", entry)
        self.assertTrue(any("zh-CN" in note for note in notes))


class DuplicatePullRequestTest(unittest.TestCase):
    @patch.object(register, "read_entry_at")
    @patch.object(register, "pull_changes")
    def test_pull_request_for_the_same_version_is_found(self, changes, read):
        changes.return_value = {"catalog/extensions/demo.json"}
        read.return_value = {"id": EXTENSION["id"], "distribution": {"package": EXTENSION["package"]}, "compatibility": {"0.1.0": {}}}
        pulls = [{
            "number": 7,
            "head": {"ref": "author/branch", "sha": "s" * 40, "repo": {"full_name": "deer-flow/deer-flow-registry"}},
        }]
        number, reason = register.duplicate_registration(pulls, EXTENSION, "demo.json", "0.1.0")
        self.assertEqual(number, 7)
        self.assertEqual(reason, "registered")

    @patch.object(register, "read_entry_at")
    @patch.object(register, "pull_changes")
    def test_fork_pull_request_is_read_from_its_own_head(self, changes, read):
        changes.return_value = {"catalog/extensions/demo.json"}
        read.return_value = {"id": EXTENSION["id"], "distribution": {"package": EXTENSION["package"]}, "compatibility": {"0.1.0": {}}}
        pulls = [{
            "number": 9,
            "head": {"ref": "patch-1", "sha": "f" * 40, "repo": {"full_name": "contributor/deer-flow-registry"}},
        }]
        number, reason = register.duplicate_registration(pulls, EXTENSION, "demo.json", "0.1.0")
        self.assertEqual(number, 9)
        self.assertEqual(reason, "registered")
        self.assertEqual(read.call_args.args[0], "contributor/deer-flow-registry")
        self.assertEqual(read.call_args.args[2], "f" * 40)

    @patch.object(register, "read_entry_at", return_value=None)
    @patch.object(register, "pull_changes")
    def test_unreadable_pull_request_is_treated_as_a_duplicate(self, changes, read):
        """A failed read is not proof that no duplicate exists."""
        changes.return_value = {"catalog/extensions/demo.json"}
        pulls = [{
            "number": 11,
            "head": {"ref": "patch-2", "sha": "u" * 40, "repo": {"full_name": "contributor/deer-flow-registry"}},
        }]
        number, reason = register.duplicate_registration(pulls, EXTENSION, "demo.json", "0.1.0")
        self.assertEqual(number, 11)
        self.assertEqual(reason, "unreadable")

    @patch.object(register, "read_entry_at")
    @patch.object(register, "pull_changes")
    def test_pull_request_for_another_version_does_not_match(self, changes, read):
        changes.return_value = {"catalog/extensions/demo.json"}
        read.return_value = {"id": EXTENSION["id"], "distribution": {"package": EXTENSION["package"]}, "compatibility": {"0.0.9": {}}}
        pulls = [{
            "number": 7,
            "head": {"ref": "author/branch", "sha": "s" * 40, "repo": {"full_name": "deer-flow/deer-flow-registry"}},
        }]
        number, reason = register.duplicate_registration(pulls, EXTENSION, "demo.json", "0.1.0")
        self.assertIsNone(number)

    @patch.object(register, "read_entry_at")
    @patch.object(register, "pull_changes")
    def test_pull_request_for_another_package_does_not_match(self, changes, read):
        changes.return_value = {"catalog/extensions/demo.json"}
        read.return_value = {"id": "other/extension", "distribution": {"package": "other"}, "compatibility": {"0.1.0": {}}}
        pulls = [{
            "number": 7,
            "head": {"ref": "author/branch", "sha": "s" * 40, "repo": {"full_name": "deer-flow/deer-flow-registry"}},
        }]
        number, reason = register.duplicate_registration(pulls, EXTENSION, "demo.json", "0.1.0")
        self.assertIsNone(number)

    @patch.object(register, "pull_changes")
    def test_pull_request_for_another_extension_does_not_match(self, changes):
        changes.return_value = {"catalog/extensions/other.json"}
        pulls = [{
            "number": 7,
            "head": {"ref": "author/branch", "sha": "s" * 40, "repo": {"full_name": "deer-flow/deer-flow-registry"}},
        }]
        number, reason = register.duplicate_registration(pulls, EXTENSION, "demo.json", "0.1.0")
        self.assertIsNone(number)

    @patch.object(register, "api")
    def test_changed_file_list_is_paginated(self, api):
        api.side_effect = [
            json.dumps([{"filename": f"catalog/extensions/{index}.json"} for index in range(100)]),
            json.dumps([{"filename": "catalog/extensions/demo.json"}]),
        ]
        names = register.pull_changes({"number": 3})
        self.assertIn("catalog/extensions/demo.json", names)
        self.assertEqual(len(names), 101)
        self.assertIn("page=2", api.call_args_list[1].args[0])


class PullRequestTest(unittest.TestCase):
    @patch.object(register, "duplicate_registration", return_value=(None, None))
    @patch.object(register, "manifest_at")
    @patch.object(register, "open_pull_requests", return_value=[])
    @patch.object(register, "catalog_file", return_value=(None, None))
    @patch.object(register, "branch_exists", return_value=False)
    @patch.object(register, "api")
    def test_draft_pull_request_is_opened(self, api, branch, catalog, pulls, manifest, duplicate):
        def respond(endpoint, **kwargs):
            if endpoint.endswith("/git/ref/heads/main"):
                return json.dumps({"object": {"sha": "base-sha"}})
            if endpoint.endswith("/pulls"):
                return json.dumps({"html_url": "https://github.com/deer-flow/deer-flow-registry/pull/1"})
            return ""

        api.side_effect = respond
        manifest.return_value = {
            "path": "deerflow_extension_demo/deerflow-extension.json",
            "manifest": {"id": "community.demo", "locales": {}},
        }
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
        pull = api.call_args_list[3].kwargs["payload"]
        self.assertTrue(pull["draft"])
        self.assertEqual(pull["head"], "bot/register-demo-0.1.0")
        self.assertEqual(pull["base"], "main")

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
        content = api.call_args_list[1].kwargs["payload"]
        self.assertEqual(content["sha"], "sha")
        self.assertEqual(content["branch"], "bot/register-demo-0.1.0")

    @patch.object(register, "duplicate_registration", return_value=(7, "registered"))
    @patch.object(register, "open_pull_requests", return_value=[])
    def test_duplicate_pull_request_is_not_opened(self, pulls, duplicate):
        self.assertIsNone(register.register(EXTENSION, "0.1.0", RELEASE))

    @patch.object(register, "duplicate_registration", return_value=(8, "unreadable"))
    @patch.object(register, "open_pull_requests", return_value=[])
    def test_unreadable_pull_request_is_not_opened(self, pulls, duplicate):
        self.assertIsNone(register.register(EXTENSION, "0.1.0", RELEASE))

    @patch.object(register, "open_registration_pull_request")
    @patch.object(register, "manifest_at")
    @patch.object(register, "duplicate_registration", return_value=(None, None))
    @patch.object(register, "open_pull_requests", return_value=[])
    @patch.object(register, "branch_exists", return_value=False)
    @patch.object(register, "catalog_file", return_value=(None, None))
    def test_dry_run_opens_nothing(self, catalog, branch, pulls, duplicate, manifest, opener):
        manifest.return_value = {
            "path": "deerflow_extension_demo/deerflow-extension.json",
            "manifest": {"id": "community.demo", "locales": {}},
        }
        with patch.object(register, "source_release", return_value=SOURCE):
            self.assertIsNone(register.register(EXTENSION, "0.1.0", RELEASE, dry_run=True))
        opener.assert_not_called()


class MaintainerNotificationTest(unittest.TestCase):
    def test_first_registration_keeps_organization_contact_in_mentions(self):
        entry = {"support": {"maintainers": [{"type": "github-user", "login": "zhom"}]}}
        extension = register.hosted_extensions()["vicevox"]
        with patch.object(register, "api") as api, patch.object(register, "branch_exists", return_value=True):
            api.side_effect = lambda endpoint, **kwargs: (
                json.dumps({"html_url": "https://github.com/deer-flow/deer-flow-registry/pull/1"})
                if endpoint.endswith("/pulls") else ""
            )
            register.open_registration_pull_request(extension, "0.1.0", entry, "vicevox.json", None, SOURCE, RELEASE)
        self.assertIn("@zhfeng @zhom", api.call_args_list[-1].kwargs["payload"]["body"])
        self.assertEqual(register.registration_maintainers(extension, entry), ["zhom"])

    def test_first_registration_uses_reviewed_provisioning_contacts(self):
        skill = {"slug": "skill-review"}
        self.assertEqual(
            register.registration_maintainers(skill, {}),
            ["zhfeng", "shaojunying"],
        )
        self.assertEqual(
            register.registration_maintainers({"slug": "vicevox"}, {}),
            ["zhfeng", "zhom"],
        )

    @patch.object(register, "provisioned_maintainers")
    def test_registered_maintainers_take_precedence_and_are_deduplicated(self, fallback):
        entry = {"support": {"maintainers": [
            {"type": "github-user", "login": "octocat"},
            {"type": "github-user", "login": "OctoCat"},
            {"type": "github-user", "login": "bad @mention"},
            {"type": "github-team", "login": "other/team"},
        ]}}
        self.assertEqual(register.registration_maintainers(EXTENSION, entry), ["octocat"])
        fallback.assert_not_called()

    def test_unknown_or_invalid_extension_is_not_guessed(self):
        for slug in ["demo", "../skill-review"]:
            self.assertEqual(register.registration_maintainers({"slug": slug}, {}), [])

    @patch.object(register, "provisioned_maintainers", return_value=["zhfeng", "shaojunying"])
    @patch.object(register, "api")
    @patch.object(register, "branch_exists", return_value=True)
    def test_draft_mentions_maintainers_without_changing_catalog(self, branch, api, fallback):
        api.side_effect = lambda endpoint, **kwargs: (
            json.dumps({"html_url": "https://github.com/deer-flow/deer-flow-registry/pull/1"})
            if endpoint.endswith("/pulls") else ""
        )
        entry = {"compatibility": {"0.1.0": {}}}
        register.open_registration_pull_request(EXTENSION, "0.1.0", entry, "demo.json", None, SOURCE, RELEASE)
        pull = api.call_args_list[-1].kwargs["payload"]
        self.assertIn("@zhfeng @shaojunying", pull["body"])
        self.assertIn("Please review", pull["body"])
        self.assertTrue(pull["draft"])
        self.assertEqual(entry, {"compatibility": {"0.1.0": {}}})
        content = api.call_args_list[-2].kwargs["payload"]["content"]
        self.assertEqual(json.loads(base64.b64decode(content)), entry)

    def test_checklist_distinguishes_verified_hosts_from_claimed_range(self):
        body = register.pull_body(EXTENSION, "0.1.0", "demo.json", None, SOURCE, RELEASE)
        self.assertIn(
            "- [ ] Check that `verified_hosts` matches the passing host rows in the "
            "Extension Compatibility Report for this package version.",
            body,
        )
        self.assertIn(
            "- [ ] Leave `requires_deerflow` unset unless a host version range is explicitly supported.",
            body,
        )
        self.assertNotIn("`requires_deerflow` reflects the hosts the extension claims", body)

    def test_no_mentions_when_no_maintainer_is_known(self):
        body = register.pull_body(EXTENSION, "0.1.0", "demo.json", None, SOURCE, RELEASE, [])
        self.assertNotIn("@", body)
        self.assertNotIn("Please review", body)


class WorkflowTest(unittest.TestCase):
    """The registration workflow must not change the App installation."""

    def setUp(self):
        self.workflow = (ROOT / ".github/workflows/register-extension.yml").read_text()

    def test_installation_is_not_changed_at_runtime(self):
        self.assertNotIn("user/installations", self.workflow)

    def test_token_is_scoped_to_the_registry(self):
        self.assertIn("repositories: deer-flow-registry", self.workflow)

    def test_dry_run_only_reads(self):
        self.assertIn("--dry-run", self.workflow)


if __name__ == "__main__":
    unittest.main()
