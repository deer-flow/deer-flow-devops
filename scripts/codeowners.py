"""Derive repository code owners from a reviewed Terraform declaration."""

import json
import re
import sys
from pathlib import Path


def block(declaration, resource):
    """Return the flat body of the single resource block, if present."""
    blocks = re.findall(rf'resource "{resource}" "[^"]+" \{{([^}}]*)\}}', declaration)
    if len(blocks) > 1:
        raise ValueError(f"Expected at most one {resource} block")
    return blocks[0] if blocks else None


def block_logins(body, resource):
    """Read the logins of one resource block in for_each or single form."""
    match = re.search(r"for_each\s*=\s*toset\((\[[^\]]*\])\)", body)
    if match:
        return logins(match.group(1))
    match = re.search(r'username\s*=\s*"([^"]*)"', body)
    if match:
        return logins(f'["{match.group(1)}"]')
    raise ValueError(f"{resource} must use toset([...]) or a username")


def logins(value):
    accounts = json.loads(value)
    if not isinstance(accounts, list) or not accounts:
        raise ValueError(f"toset({value}) must list GitHub logins")
    for account in accounts:
        if not re.fullmatch(r"[a-zA-Z0-9](?:-?[a-zA-Z0-9])*", account) or len(account) > 39:
            raise ValueError(f"Invalid GitHub login: {account!r}")
    return accounts


def owners(extension_id, declaration):
    """Return the code owner references: team, maintainers and collaborators."""
    team = block(declaration, "github_team")
    if team is None:
        raise ValueError("Declaration lacks a github_team block")
    match = re.search(r'name\s*=\s*"([^"]*)"', team)
    if not match or match.group(1) != f"extension-{extension_id}":
        raise ValueError(f"Team name must be extension-{extension_id}")
    membership = block(declaration, "github_team_membership")
    if membership is None:
        raise ValueError("Declaration lacks a github_team_membership block")
    match = re.search(r"for_each\s*=\s*toset\((\[[^\]]*\])\)", membership)
    if not match:
        raise ValueError("Team membership must use toset([...])")
    maintainers = logins(match.group(1))
    collaborators = []
    for body in re.findall(
        r'resource "github_repository_collaborator" "[^"]+" \{([^}]*)\}', declaration
    ):
        collaborators += block_logins(body, "github_repository_collaborator")
    if set(maintainers).intersection(collaborators):
        raise ValueError("A login is both maintainer and collaborator")
    return [f"@deer-flow/extension-{extension_id}"] + [
        f"@{login}" for login in maintainers + collaborators
    ]


def repository_maintainers(extension_id, declaration):
    """Return explicitly declared outside maintainers for this repository.

    Team membership is an organization-side review/maintenance role and does
    not establish who should be listed as a plugin's public support contact.
    Only literal repository-specific Maintain grants are proposed here.
    """
    owners(extension_id, declaration)  # validate the reviewed Seed declaration
    repository_key = extension_id.replace("-", "_")
    repository = re.search(
        rf'resource "github_repository" "{re.escape(repository_key)}" \{{([^}}]*)\}}',
        declaration,
    )
    if repository is None or not re.search(
        rf'^\s*name\s*=\s*"deerflow-extension-{re.escape(extension_id)}"\s*$',
        repository.group(1), re.MULTILINE,
    ):
        raise ValueError("Declaration does not match the extension repository")
    result = []
    for body in re.findall(
        r'resource "github_repository_collaborator" "[^"]+" \{([^}]*)\}', declaration
    ):
        if not re.search(r'^\s*permission\s*=\s*"maintain"\s*$', body, re.MULTILINE):
            continue
        if not re.search(
            rf'^\s*repository\s*=\s*github_repository\.{re.escape(repository_key)}\.name\s*$',
            body, re.MULTILINE,
        ):
            continue
        result.extend(block_logins(body, "github_repository_collaborator"))
    return result


if __name__ == "__main__":
    extension_id = sys.argv[1] if len(sys.argv) > 1 else ""
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", extension_id):
        raise SystemExit("Usage: codeowners.py <extension-id>")
    declaration = (Path("terraform") / f"{extension_id}.tf").read_text(encoding="utf-8")
    print("codeowners=" + " ".join(owners(extension_id, declaration)))
