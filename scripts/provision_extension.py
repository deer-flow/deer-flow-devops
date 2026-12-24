"""Generate provisioning files. --issue alone pushes a branch and opens a draft PR."""

import argparse
import datetime
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from string import Template

ROOT = Path(__file__).resolve().parents[1]
SLUG = r"[a-z0-9]+(?:-[a-z0-9]+)*"
HOSTING_REQUEST = "Yes, I would like a repository under deer-flow"
PROVISION_APPROVAL_LABEL = "extension:provision-approved"


def proposal_fields(issue):
    body = (issue.get("body") or "").replace("\r\n", "\n")
    parts = re.split(r"^### (.+)$", body, flags=re.MULTILINE)
    return dict(zip(parts[1::2], parts[2::2]))


def reviewed(issue):
    return issue.get("state") == "open" and "pull_request" not in issue and any(
        label["name"] == PROVISION_APPROVAL_LABEL for label in issue.get("labels", [])
    )


def proposal(value, require_review=False):
    match = re.fullmatch(
        r"(?:https://github.com/bytedance/deer-flow/issues/)?([1-9][0-9]*)/?", value
    )
    if not match:
        raise ValueError("Expected a bytedance/deer-flow issue URL or number")
    number = match.group(1)
    issue = json.loads(api(f"repos/{UPSTREAM}/issues/{number}"))
    if "pull_request" in issue:
        raise ValueError("Expected a proposal issue")
    if require_review and not reviewed(issue):
        return None
    fields = proposal_fields(issue)
    name = fields.get("Extension name", "").strip()
    package = re.search(rf"\bdeerflow-extension-({SLUG})\b", name)
    slug = package.group(1) if package else name
    description = " ".join(fields.get("Description and use case", "").split())
    links = set(
        re.findall(
            r"https://github\.com/([\w.-]+/[\w.-]+?)/?(?=[\s)>#]|$)",
            fields.get("Existing repository or prototype", ""),
            re.ASCII,
        )
    )
    hosting = fields.get("Repository hosting", "").strip()
    return (
        slug, description, links, number, hosting, issue["user"]["login"],
        fields.get("Repository description"),
    )


def select_description(summary, repository_description, *, truncate_legacy=False):
    if repository_description is not None:
        description = repository_description.strip()
        if (
            not description or description == "_No response_"
            or len(description) > 350 or not description.isprintable()
        ):
            raise ValueError(
                "Repository description must contain 1–350 printable characters "
                "on a single line"
            )
        return description
    if truncate_legacy and len(summary) > 350:
        return summary[:349].rstrip() + "…"
    return summary


def accounts(logins):
    for login in logins:
        if not re.fullmatch(r"[a-zA-Z0-9](?:-?[a-zA-Z0-9])*", login) or len(login) > 39:
            raise ValueError(f"Invalid GitHub login: {login!r}")
    return sorted({login.lower() for login in logins})


def terraform(args, slug, description):
    maintainers = accounts(args.maintainer)
    collaborators = accounts(args.collaborator)
    if set(maintainers).intersection(collaborators):
        raise ValueError("Choose one role per GitHub login")
    key = slug.replace("-", "_")
    if key[0].isdigit():
        key = "_" + key
    extra = ""
    if collaborators:
        extra = f'''resource "github_repository_collaborator" "{key}" {{
  for_each   = toset({json.dumps(collaborators)})
  repository = github_repository.{key}.name
  username   = each.key
  permission = "maintain"
}}

'''
    # Quoted HCL strings also interpret interpolation and directive markers.
    quoted = (
        json.dumps(description, ensure_ascii=False)
        .replace("${", "$${")
        .replace("%{", "%%{")
    )
    template = Template((ROOT / "template/extension.tf.tmpl").read_text())
    return template.substitute(
        slug=slug,
        key=key,
        description=quoted,
        maintainers=json.dumps(maintainers),
        collaborators=extra,
    )


def generate(args, name, summary, repo, number):
    slug = args.id or name or ""
    if not re.fullmatch(SLUG, slug) or len("deerflow-extension-" + slug) > 100:
        raise ValueError("Supply a valid lowercase, dash-separated extension ID")
    description = (args.description or summary or "").strip()
    if not description or len(description) > 350 or not description.isprintable():
        raise ValueError("Supply --description with 1–350 printable characters")
    manifest = {"repository": "deerflow-extension-" + slug, "host_ref": args.host_ref}
    if args.template:
        if args.source_ref or args.source_path:
            raise ValueError("Source options require import mode")
        manifest.update(
            template=args.template,
            copyright_holder=args.copyright_holder,
            copyright_year=args.copyright_year
            if args.copyright_year is not None
            else datetime.date.today().year,
        )
    else:
        if args.copyright_holder or args.copyright_year is not None:
            raise ValueError("Copyright options require --template python")
        source = args.source or repo
        if not source or not args.source_ref:
            raise ValueError(
                "Import requires an unambiguous --source and approved --source-ref"
            )
        manifest["source"] = {
            "repository": source,
            "ref": args.source_ref,
            "path": args.source_path or ".",
        }
    if args.license:
        manifest["license"] = args.license
    config = terraform(args, slug, description)
    if number:
        config = (
            f"# Proposal: https://github.com/bytedance/deer-flow/issues/{number}\n"
            + config
        )
    declaration = Path(f"terraform/{slug}.tf")
    seed = Path(f"extensions/{slug}.json")
    content = json.dumps(manifest, indent=2, ensure_ascii=False) + "\n"
    with tempfile.TemporaryDirectory() as directory:
        staged = Path(directory) / seed
        staged.parent.mkdir()
        staged.write_text(content, encoding="utf-8")
        subprocess.run(
            [sys.executable, ROOT / "scripts/resolve_extension.py", slug],
            cwd=directory,
            check=True,
            stdout=subprocess.DEVNULL,
        )
    if args.dry_run:
        print(config, content, sep="\n")
        return slug
    created = []
    try:
        for path, data in ((ROOT / declaration, config), (ROOT / seed, content)):
            with path.open("x", encoding="utf-8") as output:
                created.append(path)
                output.write(data)
    except BaseException:
        for path in created:
            path.unlink(missing_ok=True)
        raise
    if not args.draft:
        print(f"Review {declaration} and {seed} before opening a pull request.")
    return slug


UPSTREAM = "bytedance/deer-flow"
DOWNSTREAM = "deer-flow/deer-flow-devops"
UPSTREAM_LINK = re.compile(r"github\.com/bytedance/deer-flow/issues/(\d+)")


def api(endpoint):
    return subprocess.check_output(["gh", "api", endpoint], text=True)


def records(repo):
    page = 1
    while True:
        batch = json.loads(
            api(f"repos/{repo}/issues?state=all&per_page=100&page={page}")
        )
        yield from batch
        if len(batch) < 100:
            return
        page += 1


def already_declared(number):
    for path in sorted((ROOT / "terraform").glob("*.tf")):
        text = path.read_text(encoding="utf-8")
        if f"# Proposal: https://github.com/{UPSTREAM}/issues/{number}" in text.splitlines():
            return path.name
    return None


def pr_title(slug, number):
    return f"Provision the {slug} extension from upstream proposal #{number}"


def pr_body(number, url, author, maintainers, host_ref, seed, check):
    return (
        f"Draft generated from [proposal #{number}]({url}) by @{author}.\n\n"
        f"{seed}\n"
        f"- Targets DeerFlow `{host_ref}` for the host compatibility check.\n"
        f"- Proposes Maintain access for @{author}. Team "
        f"maintainers: {', '.join(maintainers)}.\n"
        f"- Generates `terraform/<id>.tf` and `extensions/<id>.json` with "
        f"`scripts/provision_extension.py --issue {number}`.\n\n"
        "## Reviewer checklist\n\n"
        "- [ ] The community has agreed on hosting in the proposal.\n"
        "- [ ] Repository and distribution names match the proposal.\n"
        "- [ ] Maintainer and collaborator logins are correct.\n"
        f"{check}\n"
        "- [ ] The host ref is a supported DeerFlow version.\n\n"
        "Nothing is applied until this draft is reviewed and merged."
    )



def run(args):
    if args.issue:
        data = proposal(args.issue, args.require_review)
        if data is None:
            print(f"Skipping proposal without an open issue and {PROVISION_APPROVAL_LABEL} label.")
            return
        name, summary, links, number, hosting, author, repository_description = data
    else:
        name = summary = number = repository_description = None
        links = set()
    source = next(iter(links)) if len(links) == 1 else None
    if not args.draft:
        if not args.maintainer or not args.host_ref:
            raise ValueError("Manual generation requires --maintainer and --host-ref")
        if not args.description:
            summary = select_description(summary, repository_description)
        generate(args, name, summary, source, number)
        return

    if hosting != HOSTING_REQUEST:
        print(f"Proposal #{number} did not select deer-flow hosting. Skipping.")
        return
    url = f"https://github.com/{UPSTREAM}/issues/{number}"
    if not args.force:
        declaration = already_declared(number)
        if declaration:
            print(
                f"Proposal #{number} is already declared in {declaration}; "
                "nothing to do."
            )
            return
        existing = sorted(
            {
                record["number"]
                for record in records(DOWNSTREAM)
                if number in UPSTREAM_LINK.findall(record.get("body") or "")
            }
        )
        if existing:
            print(
                f"Proposal #{number} is already referenced by "
                + ", ".join(f"#{n}" for n in existing)
                + "; nothing to do."
            )
            return
    summary = select_description(summary, repository_description, truncate_legacy=True)
    args.maintainer = args.maintainer or ["zhfeng"]
    if author.lower() not in accounts(args.maintainer):
        args.collaborator.append(author)
    args.host_ref = args.host_ref or json.loads(
        api(f"repos/{UPSTREAM}/releases/latest")
    )["tag_name"]
    if source:
        if not re.fullmatch(r"[a-zA-Z0-9-]+/[a-zA-Z0-9_-][a-zA-Z0-9_.-]*", source):
            raise ValueError("Invalid source repository")
        head = json.loads(api(f"repos/{source}/commits/HEAD"))["sha"]
        args.source = source
        args.source_ref = head
        seed = (
            f"- Imports `{source}` at provisional commit `{head}` (default "
            "branch head; replace with the commit agreed with the author)."
        )
        check = (
            "- [ ] The source commit is the one agreed with the author "
            "(the provisional default branch head must be replaced)."
        )
    elif not links:
        args.template = "python"
        args.license = "MIT"
        args.copyright_holder = author
        seed = "- Seeds the MIT Python starter; the proposal links no prototype."
        check = "- [ ] License and copyright holder are correct for a starter."
    else:
        sys.exit(
            f"Proposal #{number} links multiple source repositories "
            f"({', '.join(links)}); open the provisioning pull request manually."
        )
    if not args.dry_run:
        status = subprocess.check_output(
            ["git", "status", "--porcelain"], cwd=ROOT, text=True
        )
        if status.strip():
            raise ValueError("Run draft provisioning from a clean checkout")
    slug = generate(args, name, summary, source, number)
    branch = f"proposal-{number}-{slug}"
    title = pr_title(slug, number)
    body = pr_body(number, url, author, args.maintainer, args.host_ref, seed, check)
    if args.dry_run:
        print(f"[dry-run] draft PR from {branch}\n{title}\n\n{body}")
        return

    def execute(*command):
        subprocess.run(command, cwd=ROOT, check=True)

    execute("git", "checkout", "-b", branch)
    paths = [f"terraform/{slug}.tf", f"extensions/{slug}.json"]
    execute("git", "add", "--", *paths)
    execute("git", "commit", "-m", title, "-m", f"Proposal: {url}", "--", *paths)
    execute("git", "push", "origin", branch)
    execute(
        "gh", "pr", "create", "--draft", "--repo", DOWNSTREAM,
        "--base", "main", "--head", branch, "--title", title, "--body", body,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "id", nargs="?", help="Short extension ID, overriding the proposal"
    )
    parser.add_argument("--issue", help="Upstream proposal number or URL (requires gh)")
    parser.add_argument("--description")
    parser.add_argument(
        "--maintainer",
        action="append",
        help="Team maintainer (repeatable)",
    )
    parser.add_argument(
        "--collaborator",
        action="append",
        default=[],
        help="Outside maintainer (repeatable)",
    )
    parser.add_argument(
        "--host-ref", help="DeerFlow version or commit for CI"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--source", help="Source owner/repo, overriding the proposal")
    mode.add_argument("--template", choices=["python"])
    parser.add_argument("--source-ref", help="Approved full source commit SHA")
    parser.add_argument("--source-path")
    parser.add_argument("--license", choices=["MIT", "Apache-2.0"])
    parser.add_argument("--copyright-holder")
    parser.add_argument("--copyright-year", type=int)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--draft", action="store_true", help="Open a draft PR")
    parser.add_argument("--force", action="store_true", help="Preview duplicates")
    parser.add_argument("--require-review", action="store_true",
                        help=f"Require an open issue with the {PROVISION_APPROVAL_LABEL} label")
    args = parser.parse_args()
    if args.require_review and not args.issue:
        parser.error("--require-review requires --issue")
    manual = any(value is not None for value in (
        args.id, args.description, args.source, args.source_ref, args.source_path,
        args.template, args.license, args.copyright_holder, args.copyright_year,
    )) or bool(args.collaborator)
    if args.draft and (manual or not args.issue):
        parser.error("--draft requires --issue and automatic seed selection")
    if args.issue and not manual and not (args.maintainer or args.host_ref):
        args.draft = True
    if args.force and not (args.draft and args.dry_run):
        parser.error("--force is only available for draft previews")
    try:
        run(args)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.error(str(error))
