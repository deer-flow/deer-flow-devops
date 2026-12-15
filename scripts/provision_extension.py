"""Generate a repository declaration and Seed manifest for maintainer review."""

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


def proposal(value):
    match = re.fullmatch(
        r"(?:https://github.com/bytedance/deer-flow/issues/)?([1-9][0-9]*)/?", value
    )
    if not match:
        raise ValueError("Expected a bytedance/deer-flow issue URL or number")
    number = match.group(1)
    body = subprocess.check_output(
        ["gh", "api", f"repos/bytedance/deer-flow/issues/{number}", "--jq", ".body"],
        text=True,
    )
    parts = re.split(r"^### (.+)$", body, flags=re.MULTILINE)
    fields = dict(zip(parts[1::2], parts[2::2]))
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
    return slug, description, next(iter(links)) if len(links) == 1 else None, number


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


def generate(args):
    name, summary, repo, number = proposal(args.issue) if args.issue else (None,) * 4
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
        return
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
    print(f"Review {declaration} and {seed} before opening a pull request.")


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
        required=True,
        help="Team maintainer (repeatable)",
    )
    parser.add_argument(
        "--collaborator",
        action="append",
        default=[],
        help="Outside maintainer (repeatable)",
    )
    parser.add_argument(
        "--host-ref", required=True, help="DeerFlow version or commit for CI"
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
    try:
        generate(parser.parse_args())
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.error(str(error))
