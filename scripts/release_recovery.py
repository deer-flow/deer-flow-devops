"""Read-only recovery planning for immutable, validated release artifacts.

PyPI's integrity endpoint serves attestations verified by PyPI at upload.
We rely on HTTPS to that registry, then bind the published bytes, certificate
identity and run to this exact release. No upload credentials are accepted.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import stat
import zipfile
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import HTTPRedirectHandler, Request, build_opener

from packaging.utils import canonicalize_name, parse_sdist_filename, parse_wheel_filename
from packaging.version import Version

try:
    from .release_candidate import github, pages
except ImportError:
    from release_candidate import github, pages

MAX_JSON = 2 * 1024 * 1024
MAX_ASSET = 100 * 1024 * 1024
HEX = re.compile(r"[0-9a-f]{64}")
REF = re.compile(r"[0-9a-f]{40}")
REPO = re.compile(r"deer-flow/deerflow-extension-[a-z0-9][a-z0-9-]*")
CERT_OID = "1.3.6.1.4.1.57264.1."

def require(ok, message):
    if not ok:
        raise ValueError(message)

def asset_hashes(directory, repository, tag):
    require(REPO.fullmatch(repository) is not None and tag.startswith("v"), "invalid release identity")
    version = Version(tag[1:])
    project = canonicalize_name(repository.split("/")[1])
    paths = list(directory.iterdir())
    require(len(paths) == 2, "exactly one wheel and sdist required")
    assets = {}
    kinds = set()
    for path in paths:
        require(path.is_file() and not path.is_symlink() and 0 < path.stat().st_size <= MAX_ASSET, "invalid release asset")
        if path.name.endswith(".whl"):
            name, ver, *_ = parse_wheel_filename(path.name)
            kinds.add("wheel")
        elif path.name.endswith(".tar.gz"):
            name, ver = parse_sdist_filename(path.name)
            kinds.add("sdist")
        else:
            raise ValueError("unexpected release asset")
        require(name == project and ver == version, "asset package/version mismatch")
        with path.open("rb") as stream:
            assets[path.name] = hashlib.file_digest(stream, "sha256").hexdigest()
    require(kinds == {"wheel", "sdist"}, "wheel/sdist pair missing")
    return assets

def extract_release_zip(blob, digest, output):
    require(isinstance(digest,str) and re.fullmatch(r"sha256:[0-9a-f]{64}",digest)
            and len(blob)<=2*MAX_ASSET+1024*1024
            and hashlib.sha256(blob).hexdigest()==digest[7:], "release artifact ZIP digest mismatch")
    require(not output.exists(),"release output already exists")
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        entries=archive.infolist()
        require(len(entries)==2 and len({e.filename for e in entries})==2,"unexpected release ZIP entries")
        for e in entries:
            require(re.fullmatch(r"[A-Za-z0-9_.+-]+(?:\.whl|\.tar\.gz)",e.filename)
                    and not stat.S_ISLNK(e.external_attr>>16) and 0<e.file_size<=MAX_ASSET,"unsafe release ZIP entry")
        output.mkdir()
        for e in entries:
            (output/e.filename).write_bytes(archive.read(e))

def download_original(repository,tag,source,run_id,asset_attempt,out):
    name=f"release-assets-{asset_attempt}"
    artifacts=[a for a in pages(f"repos/{repository}/actions/runs/{run_id}/artifacts?name={name}","artifacts") if a.get("name")==name]
    require(len(artifacts)==1,"missing or ambiguous original release artifact")
    artifact=artifacts[0]
    identity=artifact.get("workflow_run") or {}
    require(artifact.get("expired") is False and type(artifact.get("id")) is int
            and 0<artifact.get("size_in_bytes",0)<=2*MAX_ASSET+1024*1024
            and identity.get("id")==run_id and identity.get("head_sha")==source
            and identity.get("head_branch")==tag and identity.get("repository_id")==identity.get("head_repository_id")
            and type(identity.get("repository_id")) is int,"original artifact identity differs or expired")
    blob=github(f"repos/{repository}/actions/artifacts/{artifact['id']}/zip",binary=True)
    extract_release_zip(blob,artifact.get("digest"),out)

def pypi_missing(expected, data, verify):
    if data is None:
        return sorted(expected)
    rows = data.get("urls")
    require(isinstance(rows, list) and 0 < len(rows) <= len(expected), "unexpected or empty PyPI version files")
    found = set()
    for row in rows:
        name = row.get("filename")
        require(name in expected and name not in found and row.get("yanked") is False, "unexpected, duplicate or yanked PyPI asset")
        require((row.get("digests") or {}).get("sha256") == expected[name], "PyPI asset digest differs; stop")
        verify(name, expected[name])
        found.add(name)
    return sorted(set(expected) - found)

def github_missing(expected, release, tag):
    if release is None:
        return "create", sorted(expected)
    require(release.get("tag_name") == tag and release.get("draft") is False, "GitHub Release metadata differs")
    assets = release.get("assets")
    require(isinstance(assets, list) and len(assets) <= len(expected), "unexpected GitHub release assets")
    found = set()
    for row in assets:
        name = row.get("name")
        require(name in expected and name not in found and row.get("state") == "uploaded", "unexpected or incomplete GitHub release asset")
        require(row.get("digest") == "sha256:" + expected[name], "GitHub release asset digest absent or different")
        found.add(name)
    missing = sorted(set(expected) - found)
    return ("upload" if missing else "none"), missing

def stage(directory, output, filenames, expected):
    require(not output.exists(), "recovery output exists")
    output.mkdir()
    for filename in filenames:
        require(filename in expected and Path(filename).name == filename, "unknown staged file")
        source = directory / filename
        require(source.is_file() and not source.is_symlink(), "not a regular staged asset")
        dest = output / filename
        shutil.copyfile(source, dest)
        with dest.open("rb") as stream:
            require(hashlib.file_digest(stream, "sha256").hexdigest() == expected[filename], "staged asset digest changed")

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def get_json(url, *, token=None, absent_ok=False):
    headers = {"Accept": "application/json", "User-Agent": "deerflow-release-recovery-v1"}
    if token:
        require(url.startswith("https://api.github.com/"), "refuse sending GitHub token elsewhere")
        headers["Authorization"] = "Bearer " + token
        headers["X-GitHub-Api-Version"] = "2022-11-28"
    try:
        with build_opener(NoRedirect()).open(Request(url, headers=headers), timeout=30) as response:
            raw = response.read(MAX_JSON + 1)
    except HTTPError as exc:
        if exc.code == 404 and absent_ok:
            return None
        raise ValueError(f"Registry read failed: HTTP {exc.code}") from None
    require(len(raw) <= MAX_JSON, "registry response too large")
    return json.loads(raw)

def _cert_text(cert, oid):
    from cryptography.x509 import ObjectIdentifier
    raw = cert.extensions.get_extension_for_oid(ObjectIdentifier(CERT_OID + oid)).value.value
    # Fulcio v2 claims use DER UTF8String. Strict length and tag, no heuristic
    # parsing of human-readable openssl output.
    require(len(raw) >= 2 and raw[0] == 0x0C, "unexpected Fulcio claim encoding")
    length, start = raw[1], 2
    if length & 0x80:
        n = length & 0x7f
        require(1 <= n <= 4 and len(raw) >= start+n, "invalid Fulcio claim length")
        length = int.from_bytes(raw[start:start+n], "big")
        start += n
    require(start + length == len(raw), "invalid Fulcio claim length")
    return raw[start:].decode("utf-8")

def verify_provenance(data, filename, digest, repository, tag, source, run_id, asset_attempt, attempt):
    from cryptography import x509
    bundles = data.get("attestation_bundles")
    require(data.get("version") == 1 and isinstance(bundles,list) and bundles, "missing PyPI provenance")
    publisher = {"kind":"GitHub","repository":repository,"workflow":"release.yml","environment":"release"}
    workflow_uri = f"https://github.com/{repository}/.github/workflows/release.yml@refs/tags/{tag}"
    invocation = f"https://github.com/{repository}/actions/runs/{run_id}/attempts/"
    for bundle in bundles:
        if bundle.get("publisher") != publisher:
            continue
        for att in bundle.get("attestations",[]):
            try:
                statement = json.loads(base64.b64decode(att["envelope"]["statement"],validate=True))
                require(statement.get("predicateType")=="https://docs.pypi.org/attestations/publish/v1" and statement.get("subject")==[{"name":filename,"digest":{"sha256":digest}}], "attested subject differs")
                cert = x509.load_der_x509_certificate(base64.b64decode(att["verification_material"]["certificate"],validate=True))
                claims = {"8":"https://token.actions.githubusercontent.com","9":workflow_uri,"13":source,
                          "14":f"refs/tags/{tag}","18":workflow_uri,"19":source,"20":"push","23":"release"}
                require(all(_cert_text(cert,oid)==value for oid,value in claims.items()), "attested release identity differs")
                run_uri = _cert_text(cert,"21")
                require(run_uri.startswith(invocation) and re.fullmatch(r"[1-9][0-9]*",run_uri[len(invocation):]) is not None
                        and asset_attempt <= int(run_uri[len(invocation):]) <= attempt, "attested release run or asset attempt differs")
                return
            except (KeyError,TypeError,ValueError,AttributeError,x509.ExtensionNotFound):
                continue
    raise ValueError("No PyPI-verified attestation matches the exact release file, source, publisher and run")

def require_live_source(repository, tag, source, token):
    """Bounded annotated-tag resolution against the immutable event source."""
    root = f"https://api.github.com/repos/{repository}/git"
    live = get_json(f"{root}/ref/tags/{quote(tag, safe='')}", token=token)
    require(isinstance(live, dict) and live.get("ref") == f"refs/tags/{tag}", "release tag identity changed")
    obj = live.get("object")
    seen = set()
    for _ in range(5):
        require(isinstance(obj, dict), "invalid release tag object")
        oid = obj.get("sha", "")
        require(isinstance(oid, str) and REF.fullmatch(oid) and oid not in seen, "invalid or cyclic release tag")
        seen.add(oid)
        if obj.get("type") == "commit":
            require(oid == source, "release tag moved after validation")
            return
        require(obj.get("type") == "tag", "release tag does not identify a commit")
        annotated = get_json(f"{root}/tags/{oid}", token=token)
        require(isinstance(annotated, dict), "invalid annotated tag response")
        obj = annotated.get("object")
    raise ValueError("release tag nesting limit exceeded")


def execute(args):
    repo, tag = os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_REF_NAME"]
    run_id, attempt = int(os.environ["GITHUB_RUN_ID"]), int(os.environ["GITHUB_RUN_ATTEMPT"])
    source = args.source_sha
    require(REPO.fullmatch(repo) and REF.fullmatch(source) and run_id>0 and attempt>0
            and 1<=args.asset_attempt<=attempt and os.environ["GITHUB_EVENT_NAME"]=="push"
            and os.environ["GITHUB_REF"]==f"refs/tags/{tag}", "invalid recovery run identity")
    if args.download_original:
        download_original(repo,tag,source,run_id,args.asset_attempt,args.assets)
    expected = asset_hashes(args.assets, repo, tag)
    package = repo.split("/")[1]
    version = str(Version(tag[1:]))
    root = f"https://pypi.org"
    data = get_json(f"{root}/pypi/{quote(package,safe='')}/{quote(version,safe='')}/json",absent_ok=True)
    if data is not None:
        require(canonicalize_name(data["info"]["name"])==canonicalize_name(package) and Version(data["info"]["version"])==Version(version), "PyPI version identity differs")
    def attest(filename,digest):
        provenance = get_json(f"{root}/integrity/{quote(package,safe='')}/{quote(version,safe='')}/{quote(filename,safe='')}/provenance")
        verify_provenance(provenance,filename,digest,repo,tag,source,run_id,args.asset_attempt,attempt)
    missing = pypi_missing(expected,data,attest)
    # The GitHub Release should never precede complete PyPI publication.
    release = get_json(f"https://api.github.com/repos/{repo}/releases/tags/{quote(tag,safe='')}",token=os.environ.get("GH_TOKEN"),absent_ok=True)
    gh_action, gh_missing = github_missing(expected,release,tag)
    if args.phase == "publish":
        require(not missing or release is None, "GitHub Release exists before PyPI completion; investigate")
        files = missing
        action = "upload" if files else "none"
    else:
        require(not missing,"PyPI publication incomplete")
        files = gh_missing
        action = gh_action
        if args.phase == "verify":
            require(action=="none","GitHub Release incomplete")
            files=[]
    # Check after reading both registries and before certifying or staging.
    require_live_source(repo, tag, source, os.environ.get("GH_TOKEN"))
    if files:
        stage(args.assets,args.output,files,expected)
    print(f"Recovery phase={args.phase} action={action}, missing={len(files)} (no publication performed)")
    with open(os.environ["GITHUB_OUTPUT"],"a") as out:
        out.write(f"action={action}\nneeds_upload={'true' if files else 'false'}\n")

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase",choices=["publish","github","verify"],required=True)
    parser.add_argument("--assets",type=Path,required=True)
    parser.add_argument("--download-original",action="store_true")
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--source-sha",required=True)
    parser.add_argument("--asset-attempt",type=int,required=True)
    execute(parser.parse_args())

if __name__=="__main__":
    main()
