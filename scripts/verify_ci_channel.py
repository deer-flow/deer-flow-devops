"""Fail closed before Seed obtains a provisioning token for a new caller."""
import json
import re
import subprocess


CENTER = "repos/deer-flow/deer-flow-devops"
SHA = re.compile(r"[0-9a-f]{40}")
WORKFLOWS = ("extension-channel-ci-v1.yml", "extension-channel-release-v1.yml")


def api(path):
    return json.loads(subprocess.check_output(["gh", "api", path], text=True, timeout=30))


def verify_channel(fetch=api):
    def protected_tip(name):
        branch = fetch(f"{CENTER}/branches/{name}")
        tip = (branch.get("commit") or {}).get("sha", "")
        if branch.get("name") != name or branch.get("protected") is not True or not SHA.fullmatch(tip):
            raise ValueError(f"Missing protected center branch: {name}")
        return tip

    channel = protected_tip("ci-v1")
    main = protected_tip("main")
    tags = fetch(f"{CENTER}/git/matching-refs/tags/ci-v1")
    if not isinstance(tags, list) or any(item.get("ref") == "refs/tags/ci-v1" for item in tags):
        raise ValueError("A same-name tag shadows the protected CI channel")
    if channel != main:
        comparison = fetch(f"{CENTER}/compare/{channel}...{main}")
        if comparison.get("status") != "ahead" or (comparison.get("merge_base_commit") or {}).get("sha") != channel:
            raise ValueError("Center channel is not a reviewed ancestor of main")
    for filename in WORKFLOWS:
        path = f".github/workflows/{filename}"
        file = fetch(f"{CENTER}/contents/{path}?ref={channel}")
        if file.get("type") != "file" or file.get("path") != path:
            raise ValueError(f"Missing shared workflow at protected ci-v1: {path}")
    return channel


if __name__ == "__main__":
    print(f"Verified Seed CI channel revision: {verify_channel()}")
