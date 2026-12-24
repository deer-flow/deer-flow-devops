"""List open, reviewed proposals that explicitly request organization hosting."""

import json

from scripts.provision_extension import (
    HOSTING_REQUEST,
    PROVISION_APPROVAL_LABEL,
    UPSTREAM,
    already_declared,
    api,
    proposal_fields,
    reviewed,
)


def candidates():
    numbers = set()
    page = 1
    while True:
        issues = json.loads(api(
            f"repos/{UPSTREAM}/issues?state=open&labels={PROVISION_APPROVAL_LABEL}&per_page=100&page={page}"
        ))
        for issue in issues:
            if not reviewed(issue):
                continue
            hosting = proposal_fields(issue).get("Repository hosting", "").strip()
            if hosting == HOSTING_REQUEST:
                numbers.add(issue["number"])
        if len(issues) < 100:
            return [str(n) for n in sorted(numbers) if not already_declared(str(n))]
        page += 1


if __name__ == "__main__":
    print("issues=" + json.dumps(candidates()))
