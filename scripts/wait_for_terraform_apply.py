"""Wait for an applied VCS run for one exact Git commit."""

import errno
import json
import os
import re
import socket
import time
from datetime import timezone
from email.utils import parsedate_to_datetime
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

API = "https://app.terraform.io/api/v2"


def remaining_time(deadline, sha):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise SystemExit(f"Timed out waiting for Terraform Apply for {sha}")
    return remaining


def transient_network_error(error):
    reason = error.reason if isinstance(error, URLError) else error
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


def get(path, token, *, deadline, sha, **query):
    suffix = "?" + urlencode(query) if query else ""
    request = Request(API + path + suffix, headers={"Authorization": f"Bearer {token}"})
    backoff = 2
    while True:
        timeout = min(20, remaining_time(deadline, sha))
        delay = backoff
        try:
            with urlopen(request, timeout=timeout) as response:
                data = json.load(response)["data"]
        except HTTPError as error:
            if error.code not in {429, 500, 502, 503, 504}:
                raise
            delay = max(delay, retry_after(error.headers))
            reason = f"HTTP {error.code}"
            error.close()
        except OSError as error:
            if not transient_network_error(error):
                raise
            reason = type(error).__name__
        else:
            remaining_time(deadline, sha)
            return data

        delay = min(delay, remaining_time(deadline, sha))
        print(f"Transient HCP API error ({reason}); retrying in {delay:g}s", flush=True)
        time.sleep(delay)
        backoff = min(30, backoff * 2)


def wait_for_apply(workspace, sha, token, timeout=1500):
    deadline = time.monotonic() + timeout
    failed = {"errored", "canceled", "force_canceled", "discarded", "planned_and_finished"}
    while True:
        runs = get(
            f"/workspaces/{workspace}/runs", token,
            deadline=deadline, sha=sha, **{"search[basic]": sha}
        )
        for run in runs:
            attrs = run["attributes"]
            if attrs.get("plan-only"):
                continue
            config = run["relationships"]["configuration-version"]["data"]["id"]
            commit = get(
                f"/configuration-versions/{config}/ingress-attributes",
                token, deadline=deadline, sha=sha,
            )
            if commit["attributes"]["commit-sha"] != sha:
                continue
            status = attrs["status"]
            print(f"HCP run {run['id']}: {status}", flush=True)
            if status == "applied":
                return
            if status in failed:
                raise SystemExit(f"HCP run {run['id']} did not apply: {status}")
            break
        time.sleep(min(15, remaining_time(deadline, sha)))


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
