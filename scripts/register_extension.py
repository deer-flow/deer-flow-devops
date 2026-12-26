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
import json
import os
import re
import subprocess
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = "deer-flow/deer-flow-registry"
UPSTREAM = "deer-flow"
CATALOG_DIRECTORY = "catalog/extensions"
CATALOG_URL = "https://deer-flow.github.io/deer-flow-registry/catalog.json"
PYPI_URL = "https://pypi.org/pypi/{package}/json"
PACKAGE_PREFIX = "deerflow-extension-"
RELEASE = re.compile(r"v(\d+\.\d+\.\d+)")


def api(endpoint, *, method="GET", payload=None):
    """Call the GitHub API through gh."""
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


def fetch_json(url):
    """Read a public JSON document."""
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def api_json(path):
    """Read a GitHub API document, authenticated when a token is available."""
    headers = {"Accept": "application/vnd.github+json"}
    token = os.environ.get("GH_TOKEN", "")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(f"https://api.github.com/{path}", headers=headers)
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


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


def published_version(package):
    """The newest version published to PyPI with a usable wheel."""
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
    return version if wheels else None


def catalog():
    """The merged Registry catalog, as published."""
    return {entry["id"]: entry for entry in fetch_json(CATALOG_URL)["entries"]}


def candidates(extensions, entries):
    """Published releases the Registry does not record yet."""
    found = []
    for slug in sorted(extensions):
        extension = extensions[slug]
        version = published_version(extension["package"])
        if not version:
            continue
        entry = entries.get(extension["id"])
        if entry and version in entry.get("compatibility", {}):
            continue
        found.append((slug, extension, version))
    return found


def catalog_file(filename):
    """The committed catalog record and its blob SHA, when the file exists."""
    try:
        record = json.loads(api(f"repos/{REGISTRY}/contents/{CATALOG_DIRECTORY}/{filename}"))
    except subprocess.CalledProcessError:
        return None, None
    content = base64.b64decode(record["content"]).decode("utf-8")
    return json.loads(content), record["sha"]


def manifest_path(extension):
    """The packaged documentation manifest, when the extension ships one."""
    package = extension["package"].replace("-", "_")
    path = f"{package}/deerflow-extension.json"
    try:
        api_json(f"repos/{extension['id']}/contents/{path}")
    except urllib.error.HTTPError as error:
        if error.code not in (403, 404):
            raise
        return None
    return path


def build_entry(extension, version, existing):
    """The catalog record for a release, keeping everything already recorded."""
    if existing:
        # An existing record keeps the display metadata a maintainer chose.
        entry = existing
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
        path = manifest_path(extension)
        if path:
            entry["documentation"] = {"manifest_path": path}
        else:
            release = fetch_json(PYPI_URL.format(package=extension["package"]))["info"]
            entry["name"] = extension["package"].removeprefix(PACKAGE_PREFIX).replace("-", " ").title()
            entry["summary"] = release["summary"]
            entry["docs_url"] = f"https://github.com/{extension['id']}#readme"
    compatibility = entry.setdefault("compatibility", {})
    compatibility.setdefault(version, {})
    return entry


def branch_name(extension, version):
    return f"bot/register-{extension['slug']}-{version}"


def open_pull_requests():
    """The open Registry pull requests, with their head branches."""
    pulls = json.loads(api(f"repos/{REGISTRY}/pulls?state=open&per_page=100"))
    return {pull["head"]["ref"] for pull in pulls}


def pull_title(extension, version, existing_file):
    if existing_file:
        return f"Register {extension['package']} {version} in the extension catalog"
    return f"List {extension['package']} in the extension catalog"


def pull_body(extension, version, filename, existing_file):
    tag = f"v{version}"
    release = f"https://github.com/{extension['id']}/releases/tag/{tag}"
    pypi = f"https://pypi.org/project/{extension['package']}/{version}/"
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
    return (
        f"Draft generated from the published release of `{extension['package']}`.\n\n"
        f"- Release: [{tag}]({release})\n"
        f"- PyPI: [{version}]({pypi})\n"
        f"- Repository: https://github.com/{extension['id']}\n\n"
        f"{change}\n\n"
        "The Registry compatibility CI tests the published wheel against the "
        "latest formal DeerFlow release and current main, and records the "
        "verified hosts in this pull request. Nothing is listed in the "
        "Marketplace until a maintainer merges it.\n\n"
        "## Reviewer checklist\n\n"
        "- [ ] The package name and version match the published release.\n"
        "- [ ] The category is correct.\n"
        "- [ ] The maintainers are listed under `support.maintainers`.\n"
        "- [ ] `requires_deerflow` reflects the hosts the extension claims.\n"
        "- [ ] The documentation manifest path is correct.\n"
    )


def ensure_branch(branch, sha):
    """Create the branch, or reset a leftover one to the base commit."""
    try:
        api(f"repos/{REGISTRY}/git/ref/heads/{branch}")
    except subprocess.CalledProcessError:
        api(f"repos/{REGISTRY}/git/refs", method="POST", payload={
            "ref": f"refs/heads/{branch}",
            "sha": sha,
        })
        return
    api(f"repos/{REGISTRY}/git/refs/heads/{branch}", method="PATCH", payload={
        "sha": sha,
        "force": True,
    })


def open_registration_pull_request(extension, version, entry, filename, existing_sha):
    """Create the branch, write the record and open the draft pull request."""
    branch = branch_name(extension, version)
    base = json.loads(api(f"repos/{REGISTRY}/git/ref/heads/main"))
    ensure_branch(branch, base["object"]["sha"])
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
    body = pull_body(extension, version, filename, existing_sha)
    pull = json.loads(api(f"repos/{REGISTRY}/pulls", method="POST", payload={
        "title": title,
        "body": body,
        "head": branch,
        "base": "main",
        "draft": True,
    }))
    return pull["html_url"]


def register(extension, version, dry_run=False):
    """Register one published release, unless it is already handled."""
    filename = f"{extension['slug']}.json"
    existing, sha = catalog_file(filename)
    if existing and version in existing.get("compatibility", {}):
        print(f"{extension['package']} {version} is already registered.")
        return None
    branch = branch_name(extension, version)
    if branch in open_pull_requests():
        print(f"{extension['package']} {version} already has an open pull request.")
        return None
    entry = build_entry(extension, version, existing)
    if dry_run:
        print(f"{extension['package']} {version} -> {CATALOG_DIRECTORY}/{filename}")
        print(json.dumps(entry, ensure_ascii=False, indent=2))
        return None
    url = open_registration_pull_request(extension, version, entry, filename, sha)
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
    return [slug for slug, extension, version in candidates(extensions, entries)]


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
    for slug, extension, version in candidates(extensions, entries):
        register(extension, version, dry_run=args.dry_run)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--extension", default="", help="Seed manifest name of one extension")
    parser.add_argument("--discover", action="store_true", help="Print the candidates as JSON")
    parser.add_argument("--dry-run", action="store_true", help="Report the work without opening a pull request")
    args = parser.parse_args()
    run(args)


if __name__ == "__main__":
    main()
