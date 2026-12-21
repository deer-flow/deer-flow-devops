"""Emit a workflow matrix of recently updated hosted extension requests."""

import json
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

from scripts.provision_extension import (
    DOWNSTREAM,
    HOSTING_REQUEST,
    UPSTREAM,
    api,
    proposal_fields,
)


def window_start(now):
    runs = json.loads(api(
        f"repos/{DOWNSTREAM}/actions/workflows/poll-upstream-proposals.yml/runs"
        "?event=schedule&status=success&branch=main&per_page=1"
    ))["workflow_runs"]
    if not runs:
        return now - timedelta(hours=2)
    # Use creation time so updates during the previous run are included.
    created = datetime.fromisoformat(runs[0]["created_at"].replace("Z", "+00:00"))
    return created - timedelta(minutes=5)


def candidates(since):
    numbers = set()
    page = 1
    while True:
        query = urlencode({
            "state": "open", "since": since.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "sort": "updated", "direction": "asc", "per_page": 100, "page": page,
        })
        issues = json.loads(api(f"repos/{UPSTREAM}/issues?{query}"))
        for issue in issues:
            if "pull_request" in issue:
                continue
            if not issue["title"].lower().startswith("[extension]") and not any(
                label["name"].lower() == "extension" for label in issue["labels"]
            ):
                continue
            hosting = proposal_fields(issue).get("Repository hosting", "").strip()
            if hosting == HOSTING_REQUEST:
                numbers.add(issue["number"])
        if len(issues) < 100:
            return [str(number) for number in sorted(numbers)]
        page += 1


if __name__ == "__main__":
    since = window_start(datetime.now(timezone.utc))
    print("issues=" + json.dumps(candidates(since)))
