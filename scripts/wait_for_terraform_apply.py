"""Wait for an applied VCS run for one exact Git commit."""

import json
import os
import re
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen

API = "https://app.terraform.io/api/v2"


def get(path, token, **query):
    suffix = "?" + urlencode(query) if query else ""
    request = Request(API + path + suffix, headers={"Authorization": f"Bearer {token}"})
    with urlopen(request, timeout=20) as response:
        return json.load(response)["data"]


def wait_for_apply(workspace, sha, token, timeout=1500):
    deadline = time.monotonic() + timeout
    failed = {"errored", "canceled", "force_canceled", "discarded", "planned_and_finished"}
    while time.monotonic() < deadline:
        runs = get(f"/workspaces/{workspace}/runs", token, **{"search[basic]": sha})
        for run in runs:
            attrs = run["attributes"]
            if attrs.get("plan-only"):
                continue
            config = run["relationships"]["configuration-version"]["data"]["id"]
            commit = get(f"/configuration-versions/{config}/ingress-attributes", token)
            if commit["attributes"]["commit-sha"] != sha:
                continue
            status = attrs["status"]
            print(f"HCP run {run['id']}: {status}", flush=True)
            if status == "applied":
                return
            if status in failed:
                raise SystemExit(f"HCP run {run['id']} did not apply: {status}")
            break
        time.sleep(15)
    raise SystemExit(f"Timed out waiting for Terraform Apply for {sha}")


if __name__ == "__main__":
    workspace = os.environ.get("HCP_TERRAFORM_WORKSPACE_ID", "")
    sha = os.environ["GITHUB_SHA"]
    token = os.environ.get("HCP_TERRAFORM_TOKEN", "")
    if not re.fullmatch(r"ws-[A-Za-z0-9]+", workspace):
        raise SystemExit("Set repository variable HCP_TERRAFORM_WORKSPACE_ID (ws-...)")
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise SystemExit("Expected a full Git commit SHA")
    if not token:
        raise SystemExit("Set repository secret HCP_TERRAFORM_TOKEN")
    wait_for_apply(workspace, sha, token)
