"""Determine which reviewed CI check a newly seeded target actually requires."""
import json
import re
import subprocess
import sys


STABLE = "extension-required"
LEGACY = "compatible-release / integration"
ACTIONS_APP = 15368


def select_gate(rules):
    if not isinstance(rules, list):
        raise ValueError("Invalid effective main rules; review target before seeding")
    checks = set()
    for rule in rules:
        if not isinstance(rule, dict):
            raise ValueError("Invalid effective main rule; review target before seeding")
        if rule.get("type") != "required_status_checks":
            continue
        parameters = rule.get("parameters")
        if not isinstance(parameters, dict) or not isinstance(parameters.get("required_status_checks"), list):
            raise ValueError("Invalid required status-check rule; review target before seeding")
        for check in parameters["required_status_checks"]:
            if (not isinstance(check, dict) or check.get("context") not in (STABLE, LEGACY)
                    or type(check.get("integration_id")) is not int
                    or check.get("integration_id") != ACTIONS_APP):
                raise ValueError("Unsupported required status check or GitHub App; review target main rules before seeding")
            checks.add(check["context"])
    if len(checks) != 1:
        raise ValueError("Expected exactly one supported required CI gate (extension-required or compatible-release / integration); review target main rules before seeding")
    return next(iter(checks))


def read_target_gate(repository):
    if not re.fullmatch(r"deer-flow/deerflow-extension-[a-z0-9-]+", repository):
        raise ValueError("Invalid target repository for Seed")
    path = f"repos/{repository}/rules/branches/main"
    # Read effective (active) rules, not a guessed Terraform configuration;
    # paginate in case multiple organization/repository rulesets contribute.
    pages = json.loads(subprocess.check_output(
        ["gh", "api", "--paginate", "--slurp", path], text=True, timeout=30))
    if not isinstance(pages, list) or not all(isinstance(page, list) for page in pages):
        raise ValueError("Invalid paginated main rules; review target before seeding")
    return select_gate([rule for page in pages for rule in page])


if __name__ == "__main__":
    try:
        print(read_target_gate(sys.argv[1]))
    except (ValueError, subprocess.SubprocessError) as exc:
        raise SystemExit(f"Cannot determine target required CI check: {exc}") from None
