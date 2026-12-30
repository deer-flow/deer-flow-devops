"""Register published extension releases in the DeerFlow extension Registry.

The Registry records one compatibility entry per published extension version.
Registering a release used to be manual work for the author: open a Registry
pull request, copy the catalog record into ``catalog/extensions/<name>.json``,
wait for the published-wheel verification, and merge the result. Extension
maintainers asked for that step to happen automatically.

This script finds a published release the Registry does not record yet and
opens that draft pull request. The Registry's own compatibility CI still
verifies the published wheel and records the verified hosts, and a maintainer
still reviews and merges the draft.
"""

import argparse
import base64
import errno
import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

if __package__:
    from .codeowners import owners, repository_maintainers
else:
    from codeowners import owners, repository_maintainers

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = "deer-flow/deer-flow-registry"
UPSTREAM = "deer-flow"
CATALOG_DIRECTORY = "catalog/extensions"
CATALOG_URL = "https://deer-flow.github.io/deer-flow-registry/catalog.json"
PYPI_URL = "https://pypi.org/pypi/{package}/json"
PACKAGE_PREFIX = "deerflow-extension-"
RELEASE = re.compile(r"v(\d+\.\d+\.\d+)")
CATEGORIES = {"orchestration", "knowledge", "workspace", "governance", "examples", "other"}


def api(endpoint, *, method="GET", payload=None):
    """Call the GitHub API through gh, with the Registry-scoped token."""
    command = ["gh", "api", endpoint]
    if method != "GET":
        command += ["-X", method]
    if payload is not None:
        command += ["--input", "-"]
    return subprocess.run(
        command,
        input=json.dumps(payload) if payload is not None else None,
        text=True,
        capture_output=True,
        check=True,
    ).stdout


def transient_network_error(error):
    reason = error.reason if isinstance(error, urllib.error.URLError) else error
    if isinstance(reason, socket.gaierror):
        return reason.errno == socket.EAI_AGAIN
    return isinstance(reason, (TimeoutError, ConnectionError)) or (
        isinstance(reason, OSError)
        and reason.errno in {errno.ETIMEDOUT, errno.ENETUNREACH, errno.EHOSTUNREACH}
    )


def retry_after(headers):
    value = headers.get("Retry-After") if headers else None
    if not value:
        return 0
    try:
        if value.isascii() and value.isdecimal():
            return int(value)
        date = parsedate_to_datetime(value)
        if date.tzinfo is None:
            date = date.replace(tzinfo=timezone.utc)
        return max(0, date.timestamp() - time.time())
    except (TypeError, ValueError, OverflowError):
        return 0


def fetch_json(url):
    """Read public JSON, retrying only temporary transport or HTTP failures."""
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    for attempt in range(3):
        delay = 2 ** (attempt + 1)
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            if attempt == 2 or error.code not in {429, 500, 502, 503, 504}:
                raise
            delay = max(delay, retry_after(error.headers))
            if delay > 30:
                # Let the next scheduled scan retry instead of ignoring the server.
                raise
            reason = f"HTTP {error.code}"
            error.close()
        except OSError as error:
            if attempt == 2 or not transient_network_error(error):
                raise
            reason = type(error).__name__
        # Discovery stdout is written directly into GITHUB_OUTPUT.
        print(f"Temporary error fetching {url} ({reason}); retrying in {delay:g}s",
              file=sys.stderr, flush=True)
        time.sleep(delay)


def api_json(path):
    """Read a public GitHub document for an extension repository.

    Extension repositories are public, so these reads need no credential. The
    short-lived token is scoped to the Registry and must not be used here.
    """
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "deer-flow-devops-register",
    }
    request = urllib.request.Request(f"https://api.github.com/{path}", headers=headers)
    remaining_wait = 30
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            headers = error.headers or {}
            delay = retry_after(headers)
            # A generic 403 can mean a permission denial. Retry only confirmed
            # primary/secondary rate limits, not all forbidden responses.
            exhausted = headers.get("X-RateLimit-Remaining") == "0"
            limited = error.code == 429 or (
                error.code == 403 and (exhausted or delay > 0 or
                                       "rate limit" in str(error.reason).lower())
            )
            if error.code == 403 and not limited and error.fp is not None:
                # Secondary limits can identify themselves only in the JSON
                # error message. Never print the response body.
                try:
                    message = json.loads(error.read(8192)).get("message", "")
                    limited = isinstance(message, str) and "rate limit" in message.lower()
                except (ValueError, AttributeError, OSError):
                    pass
            if not limited:
                raise
            if exhausted:
                try:
                    reset_delay = int(headers.get("X-RateLimit-Reset", "")) - time.time()
                    delay = max(delay, reset_delay)
                except (TypeError, ValueError, OverflowError):
                    pass
            # GitHub recommends at least a minute without a usable limit header.
            delay = max(delay, 2 ** (attempt + 1)) if delay > 0 else 60
            if attempt == 2 or delay > remaining_wait:
                print(f"GitHub API rate limited {path}; defer to the next scheduled registration scan.",
                      file=sys.stderr, flush=True)
                raise
            print(f"GitHub API rate limited {path}; retrying in {delay:g}s",
                  file=sys.stderr, flush=True)
            error.close()
            time.sleep(delay)
            remaining_wait -= delay


def hosted_extensions():
    """The extensions hosted in this organization, from the Seed manifests."""
    extensions = {}
    for path in sorted((ROOT / "extensions").glob("*.json")):
        manifest = json.loads(path.read_text(encoding="utf-8"))
        repository = manifest["repository"]
        extensions[path.stem] = {
            "id": f"{UPSTREAM}/{repository}",
            "package": repository,
            "slug": path.stem,
        }
    return extensions


def published_release(package):
    """The newest published version and the wheel that carries it."""
    try:
        release = fetch_json(PYPI_URL.format(package=package))
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None
        raise
    version = release["info"]["version"]
    if not RELEASE.fullmatch("v" + version):
        return None
    wheels = [
        file for file in release["urls"]
        if file["packagetype"] == "bdist_wheel" and not file["yanked"]
    ]
    if not wheels:
        return None
    wheel = wheels[0]
    return {
        "version": version,
        "wheel": wheel["filename"],
        "sha256": wheel.get("digests", {}).get("sha256", ""),
    }


def source_release(extension, version):
    """The GitHub release and the immutable commit of its tag.

    A version that only exists on PyPI is not a release, so it never becomes a
    registration candidate.
    """
    tag = f"v{version}"
    try:
        release = api_json(f"repos/{extension['id']}/releases/tags/{tag}")
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None
        raise
    if release.get("draft") or release.get("prerelease") or release.get("tag_name") != tag:
        return None
    reference = api_json(f"repos/{extension['id']}/git/ref/tags/{tag}")
    sha = reference["object"]["sha"]
    if reference["object"]["type"] == "tag":
        sha = api_json(f"repos/{extension['id']}/git/tags/{sha}")["object"]["sha"]
    return {"tag": tag, "commit": sha, "url": release["html_url"]}


def manifest_at(extension, ref, package):
    """The packaged documentation manifest, read at an immutable source ref."""
    path = f"{package.replace('-', '_')}/deerflow-extension.json"
    try:
        record = api_json(f"repos/{extension['id']}/contents/{path}?ref={ref}")
    except urllib.error.HTTPError as error:
        if error.code != 404:
            raise
        return None
    if record.get("type") != "file":
        return None
    try:
        manifest = json.loads(base64.b64decode(record["content"]).decode("utf-8"))
    except (KeyError, TypeError, ValueError):
        print(f"{package}: malformed released documentation manifest; retaining fallback metadata.", file=sys.stderr)
        return None
    if not valid_documentation_manifest(manifest):
        print(f"{package}: invalid released documentation manifest; retaining existing metadata.", file=sys.stderr)
        return None
    return {"path": path, "manifest": manifest}


def valid_documentation_manifest(manifest):
    """Check the public display fields consumed by Registry's catalog builder."""
    if not isinstance(manifest, dict):
        return False
    namespace = manifest.get("id")
    if not isinstance(namespace, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,127}", namespace):
        return False
    locales = manifest.get("locales")
    if not isinstance(locales, dict) or not locales:
        return False
    if any(not isinstance(copy, dict) or any(
            not isinstance(copy.get(field), str) or not copy[field].strip()
            for field in ("title", "description")) for copy in locales.values()):
        return False
    if "icon" in manifest and (not isinstance(manifest["icon"], str)
                              or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", manifest["icon"])):
        return False
    docs_url = manifest.get("docs_url")
    if docs_url:
        if not isinstance(docs_url, str):
            return False
        try:
            url = urllib.parse.urlsplit(docs_url)
        except ValueError:
            return False
        if url.scheme != "https" or not url.hostname or url.username or url.password:
            return False
    return True


def catalog():
    """The merged Registry catalog, as published."""
    return {entry["id"]: entry for entry in fetch_json(CATALOG_URL)["entries"]}


def candidates(extensions, entries):
    """Potential registrations from PyPI and the published Registry only.

    A candidate is not a verified source release. The registration job checks
    the live Registry and GitHub release before creating a draft.
    """
    found = []
    for slug in sorted(extensions):
        extension = extensions[slug]
        release = published_release(extension["package"])
        if not release:
            continue
        version = release["version"]
        entry = entries.get(extension["id"])
        if entry and version in entry.get("compatibility", {}):
            continue
        found.append((slug, extension, version, release))
    return found


def catalog_file(filename, ref="main"):
    """The committed catalog record and its blob SHA, when the file exists."""
    try:
        record = json.loads(api(
            f"repos/{REGISTRY}/contents/{CATALOG_DIRECTORY}/{filename}?ref={ref}"
        ))
    except subprocess.CalledProcessError:
        return None, None
    content = base64.b64decode(record["content"]).decode("utf-8")
    return json.loads(content), record["sha"]


def branch_exists(branch):
    """Whether the Registry already has a branch with this name."""
    try:
        api(f"repos/{REGISTRY}/git/ref/heads/{branch}")
    except subprocess.CalledProcessError:
        return False
    return True


def open_pull_requests():
    """Every open Registry pull request, across pages."""
    pulls = []
    page = 1
    while True:
        batch = json.loads(api(
            f"repos/{REGISTRY}/pulls?state=open&per_page=100&page={page}"
        ))
        if not batch:
            break
        pulls.extend(batch)
        if len(batch) < 100:
            break
        page += 1
    return pulls


def pull_changes(pull):
    """The files an open pull request changes, across pages."""
    names = set()
    page = 1
    while True:
        files = json.loads(api(
            f"repos/{REGISTRY}/pulls/{pull['number']}/files?per_page=100&page={page}"
        ))
        if not files:
            break
        names.update(file["filename"] for file in files)
        if len(files) < 100:
            break
        page += 1
    return names


def read_entry_at(repository, filename, ref):
    """A catalog record read from a repository at a ref, or None."""
    path = f"{CATALOG_DIRECTORY}/{filename}"
    try:
        record = json.loads(api(f"repos/{repository}/contents/{path}?ref={ref}"))
    except subprocess.CalledProcessError:
        # The token is scoped to the Registry, so a fork is read anonymously.
        try:
            record = api_json(f"repos/{repository}/contents/{path}?ref={ref}")
        except urllib.error.HTTPError:
            return None
    if record.get("type") != "file":
        return None
    return json.loads(base64.b64decode(record["content"]).decode("utf-8"))


def duplicate_registration(pulls, extension, filename, version):
    """An open pull request that already registers this version.

    Manual submissions and forks are considered as well, not only the
    branches this script creates, so a release is never registered twice.
    The record is read from the pull request's own head repository at its
    exact head commit, because a branch name alone does not identify it.
    """
    target = f"{CATALOG_DIRECTORY}/{filename}"
    for pull in pulls:
        if target not in pull_changes(pull):
            continue
        head = pull.get("head") or {}
        repository = (head.get("repo") or {}).get("full_name")
        sha = head.get("sha")
        if not repository or not sha:
            return pull["number"], "unreadable"
        entry = read_entry_at(repository, filename, sha)
        if entry is None:
            # A failed read is not proof that no duplicate exists.
            return pull["number"], "unreadable"
        if entry.get("id") != extension["id"]:
            continue
        if (entry.get("distribution") or {}).get("package") != extension["package"]:
            continue
        if version in entry.get("compatibility", {}):
            return pull["number"], "registered"
    return None, None


def refresh_documentation(entry, extension, source, published_entry, notes):
    """Adopt a released manifest additively; report other changes for review."""
    # Only inspect real extension records, not partial or unrelated entries.
    if (entry.get("id") != extension["id"] or entry.get("kind") != "extension"
            or entry.get("distribution", {}).get("package") != extension["package"]):
        return
    documentation = entry.get("documentation", {})
    if not isinstance(documentation, dict):
        notes.append("Existing documentation configuration retained; review it manually.")
        return
    path = manifest_at(extension, source["commit"], extension["package"])
    if path is None:
        notes.append("No valid released documentation manifest; existing display metadata retained.")
        return
    if "manifest_path" in documentation:
        if documentation["manifest_path"] != path["path"]:
            notes.append("Existing documentation.manifest_path differs from the released conventional path; retained for review.")
            return
    else:
        # Never remove legacy or curated fields, nor replace other documentation fields.
        entry["documentation"] = {**documentation, "manifest_path": path["path"]}
        notes.append("Added documentation.manifest_path from the released source; the Registry will derive localized display copy from it.")
    manifest = path["manifest"]
    locales = manifest.get("locales", {})
    if "zh-CN" not in locales:
        notes.append("Released documentation has no zh-CN locale (non-blocking).")
    # Pages are a comparison snapshot, not the authority for stored catalog fields.
    # Never embed untrusted manifest text in the generated review message.
    previous = published_entry or entry
    copy = locales.get("en-US") or next(iter(locales.values()), {})
    display = {
        "name": copy.get("title"), "summary": copy.get("description"),
        "locales": locales, "icon": manifest.get("icon"),
        "namespace": manifest.get("id"),
        "docs_url": manifest.get("docs_url") or entry.get("repository_url"),
    }
    changes = [field for field, value in display.items() if previous.get(field) != value]
    if changes:
        notes.append("Released manifest differs from the current catalog snapshot in: " + ", ".join(changes) + ". Display fields are derived at site build; verify the preview.")
    category = manifest.get("category")
    if isinstance(category, str) and category in CATEGORIES and category != entry.get("category"):
        notes.append("Released manifest category differs from the Registry category; existing category retained for maintainer review.")


def build_entry(extension, version, existing, source, *, published_entry=None, metadata_notes=None):
    """The catalog record for a release, keeping everything already recorded."""
    notes = metadata_notes if metadata_notes is not None else []
    if existing:
        entry = existing
        refresh_documentation(entry, extension, source, published_entry, notes)
    else:
        entry = {
            "id": extension["id"],
            "kind": "extension",
            "category": "other",
            "repository_url": f"https://github.com/{extension['id']}",
            "distribution": {
                "type": "pypi",
                "package": extension["package"],
            },
            "support": {
                "level": "community-listed",
                "issue_url": f"https://github.com/{extension['id']}/issues",
            },
        }
        maintainers = initial_catalog_maintainers(extension)
        if maintainers:
            entry["support"]["maintainers"] = [
                {"type": "github-user", "login": login} for login in maintainers
            ]
        path = manifest_at(extension, source["commit"], extension["package"])
        if path:
            entry["documentation"] = {"manifest_path": path["path"]}
            # The released manifest declares the category the extension belongs to.
            category = path["manifest"].get("category")
            if isinstance(category, str) and category in CATEGORIES:
                entry["category"] = category
            if "zh-CN" not in path["manifest"].get("locales", {}):
                notes.append("Released documentation has no zh-CN locale (non-blocking).")
        else:
            notes.append("No valid released documentation manifest; generated fallback metadata has no localized copy (non-blocking).")
            release = fetch_json(PYPI_URL.format(package=extension["package"]))["info"]
            entry["name"] = extension["package"].removeprefix(PACKAGE_PREFIX).replace("-", " ").title()
            entry["summary"] = release["summary"]
            entry["docs_url"] = f"https://github.com/{extension['id']}#readme"
    compatibility = entry.setdefault("compatibility", {})
    compatibility.setdefault(version, {})
    return entry


def branch_name(extension, version):
    return f"bot/register-{extension['slug']}-{version}"


def pull_title(extension, version, existing_file):
    if existing_file:
        return f"Register {extension['package']} {version} in the extension catalog"
    return f"List {extension['package']} in the extension catalog"


def valid_maintainer_logins(values):
    """Return unique literal GitHub user logins, never arbitrary mentions."""
    seen = set()
    result = []
    for value in values:
        if not isinstance(value, str) or not re.fullmatch(
            r"[a-zA-Z0-9](?:-?[a-zA-Z0-9])*", value
        ) or len(value) > 39:
            continue
        if value.lower() not in seen:
            seen.add(value.lower())
            result.append(value)
    return result


def provisioned_maintainers(extension):
    """Read individuals from the reviewed Terraform, using the Seed CODEOWNERS resolver."""
    slug = extension.get("slug", "")
    if not isinstance(slug, str) or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug):
        return []
    path = ROOT / "terraform" / f"{slug}.tf"
    try:
        refs = owners(slug, path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        print(f"Cannot resolve provisioned maintainers for {slug}: {type(error).__name__}", file=sys.stderr)
        return []
    # The first reference is the organization team; notify individuals only.
    return valid_maintainer_logins(ref[1:] for ref in refs if ref.startswith("@") and "/" not in ref)


def initial_catalog_maintainers(extension):
    """Suggest only explicit repository Maintain grants in a new draft record."""
    slug = extension.get("slug", "")
    if not isinstance(slug, str) or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug):
        return []
    if extension.get("id") != f"{UPSTREAM}/{PACKAGE_PREFIX}{slug}":
        return []
    try:
        declaration = (ROOT / "terraform" / f"{slug}.tf").read_text(encoding="utf-8")
        return valid_maintainer_logins(repository_maintainers(slug, declaration))
    except (OSError, ValueError) as error:
        print(f"Cannot resolve catalog maintainers for {slug}: {type(error).__name__}", file=sys.stderr)
        return []


def registration_maintainers(extension, entry, *, first_registration=False):
    """Prefer curated Registry contacts; fall back to reviewed provisioning records."""
    support = entry.get("support")
    records = support.get("maintainers", []) if isinstance(support, dict) else []
    if not isinstance(records, list):
        records = []
    logins = valid_maintainer_logins(
        record.get("login") for record in records
        if isinstance(record, dict) and record.get("type") == "github-user"
    )
    if first_registration:
        # Keep organization-side approval contacts on first registration even
        # though only the extension maintainer is proposed for public support.
        return valid_maintainer_logins([*provisioned_maintainers(extension), *logins])
    return logins or provisioned_maintainers(extension)


def pull_body(extension, version, filename, existing_file, source, release, maintainers=(), *, metadata_notes=()):
    pypi = f"https://pypi.org/project/{extension['package']}/{version}/"
    artifact = f"`{release['wheel']}`"
    if release["sha256"]:
        artifact += f" (sha256 `{release['sha256']}`)"
    if existing_file:
        change = (
            f"Adds `{version}` to the compatibility records of "
            f"`{CATALOG_DIRECTORY}/{filename}`. Earlier versions and their "
            "verified hosts are unchanged."
        )
    else:
        change = (
            f"Adds `{CATALOG_DIRECTORY}/{filename}` for the published "
            f"{extension['package']} release."
        )
    metadata_review = ("## Metadata review\n\n" + "\n".join(f"- {note}" for note in metadata_notes) + "\n\n") if metadata_notes else ""
    mentions = " ".join(f"@{login}" for login in valid_maintainer_logins(maintainers))
    notification = (
        f"{mentions} Please review this automated registration, verify the compatibility "
        "evidence and confirm the catalog metadata when the checks finish.\n\n"
        if mentions else ""
    )
    return (
        f"Draft generated from the published release of `{extension['package']}`.\n\n"
        f"- Release: [{source['tag']}]({source['url']})\n"
        f"- Source commit: `{source['commit']}`\n"
        f"- PyPI: [{version}]({pypi}) — {artifact}\n"
        f"- Repository: https://github.com/{extension['id']}\n\n"
        f"{change}\n\n"
        f"{metadata_review}"
        f"{notification}"
        "The Registry compatibility CI tests the published wheel against the "
        "latest formal DeerFlow release and current main, and records the "
        "verified hosts in this pull request. The Registry source record does not "
        "change until a maintainer merges it.\n\n"
        "## Reviewer checklist\n\n"
        "- [ ] The package name and version match the published release.\n"
        "- [ ] The category is correct.\n"
        "- [ ] The maintainers are listed under `support.maintainers`.\n"
        "- [ ] Check that `verified_hosts` matches the passing host rows in the "
        "Extension Compatibility Report for this package version.\n"
        "- [ ] Leave `requires_deerflow` unset unless a host version range is "
        "explicitly supported.\n"
        "- [ ] The documentation manifest path is correct.\n"
    )


def open_registration_pull_request(extension, version, entry, filename, existing_sha, source, release, *, metadata_notes=()):
    """Create the branch, write the record and open the draft pull request."""
    branch = branch_name(extension, version)
    if not branch_exists(branch):
        base = json.loads(api(f"repos/{REGISTRY}/git/ref/heads/main"))
        api(f"repos/{REGISTRY}/git/refs", method="POST", payload={
            "ref": f"refs/heads/{branch}",
            "sha": base["object"]["sha"],
        })
    content = base64.b64encode(
        (json.dumps(entry, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    ).decode("ascii")
    payload = {
        "message": f"Register {extension['package']} {version}",
        "content": content,
        "branch": branch,
    }
    if existing_sha:
        payload["sha"] = existing_sha
    api(f"repos/{REGISTRY}/contents/{CATALOG_DIRECTORY}/{filename}", method="PUT", payload=payload)
    title = pull_title(extension, version, existing_sha)
    body = pull_body(extension, version, filename, existing_sha, source, release,
                     registration_maintainers(extension, entry, first_registration=not existing_sha),
                     metadata_notes=metadata_notes)
    pull = json.loads(api(f"repos/{REGISTRY}/pulls", method="POST", payload={
        "title": title,
        "body": body,
        "head": branch,
        "base": "main",
        "draft": True,
    }))
    return pull["html_url"]


def register(extension, version, release, dry_run=False, *, published_entry=None):
    """Register one published release, unless it is already handled."""
    filename = f"{extension['slug']}.json"
    pulls = open_pull_requests()
    duplicate, reason = duplicate_registration(pulls, extension, filename, version)
    if duplicate:
        if reason == "registered":
            print(
                f"{extension['package']} {version} is already registered by pull request "
                f"#{duplicate}; nothing to do."
            )
        else:
            print(
                f"{extension['package']} {version}: pull request #{duplicate} changes the "
                "same record but could not be read; not opening a conflicting pull request."
            )
        return None
    # Pages may lag behind the merged catalog. Always check the live main
    # record before asking the extension repository for release metadata.
    existing, sha = catalog_file(filename)
    if existing and version in existing.get("compatibility", {}):
        print(f"{extension['package']} {version} is already recorded on the Registry.")
        return None
    branch = branch_name(extension, version)
    if branch_exists(branch):
        # Reuse the record on the branch, never reset an earlier change.
        existing, sha = catalog_file(filename, ref=branch)
        if existing and version in existing.get("compatibility", {}):
            print(f"{extension['package']} {version} is already recorded on branch {branch}.")
            return None
    source = source_release(extension, version)
    if not source:
        print(f"{extension['package']} {version} has no published source release; skipping.",
              file=sys.stderr)
        return None
    metadata_notes = []
    entry = build_entry(extension, version, existing, source, published_entry=published_entry, metadata_notes=metadata_notes)
    if dry_run:
        print(f"{extension['package']} {version} -> {CATALOG_DIRECTORY}/{filename}")
        print(json.dumps(entry, ensure_ascii=False, indent=2))
        for note in metadata_notes:
            print("Metadata review: " + note)
        print("Maintainer mentions: " + (" ".join("@" + login for login in registration_maintainers(extension, entry, first_registration=not sha)) or "(none)"))
        return None
    url = open_registration_pull_request(
        extension, version, entry, filename, sha, source, release, metadata_notes=metadata_notes
    )
    print(f"Opened {url}")
    return url


def discover(args):
    """List the published releases that are not registered yet."""
    extensions = hosted_extensions()
    if args.extension:
        if args.extension not in extensions:
            raise SystemExit(f"Unknown extension: {args.extension}")
        extensions = {args.extension: extensions[args.extension]}
    entries = catalog()
    return [slug for slug, extension, version, release in candidates(extensions, entries)]


def run(args):
    if args.discover:
        print("extensions=" + json.dumps(discover(args)))
        return
    extensions = hosted_extensions()
    if args.extension:
        if args.extension not in extensions:
            raise SystemExit(f"Unknown extension: {args.extension}")
        extensions = {args.extension: extensions[args.extension]}
    entries = catalog()
    for slug, extension, version, release in candidates(extensions, entries):
        register(extension, version, release, dry_run=args.dry_run, published_entry=entries.get(extension["id"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--extension", default="", help="Seed manifest name of one extension")
    parser.add_argument("--discover", action="store_true", help="Print the candidates as JSON")
    parser.add_argument("--dry-run", action="store_true", help="Report the work without opening a pull request")
    args = parser.parse_args()
    run(args)


if __name__ == "__main__":
    main()
