"""Resolve an extension release's host baseline and latest stable host to immutable commits."""
from __future__ import annotations

import argparse
import json
import re
import subprocess
from urllib.parse import quote


REPO = 'repos/bytedance/deer-flow'
SHA = re.compile(r'[0-9a-f]{40}')
STABLE_TAG = re.compile(r'v\d+\.\d+\.\d+')


def github(path):
    result = subprocess.run(['gh', 'api', REPO + path], check=True, text=True, capture_output=True, timeout=30)
    return json.loads(result.stdout)


def resolve(ref, fetch):
    if not re.fullmatch(r'[A-Za-z0-9._/-]+', ref) or any(part in ('', '.', '..') for part in ref.split('/')):
        raise ValueError(f'Invalid DeerFlow host ref: {ref!r}')
    sha = fetch('/commits/' + quote(ref, safe='')).get('sha')
    if not isinstance(sha, str) or not SHA.fullmatch(sha):
        raise ValueError(f'Invalid commit for DeerFlow host {ref!r}')
    if SHA.fullmatch(ref) and ref != sha:
        raise ValueError(f'DeerFlow resolved a different commit for {ref!r}')
    return sha


def plan(baseline, fetch=github):
    baseline_sha = resolve(baseline, fetch)
    release = fetch('/releases/latest')
    tag = release.get('tag_name')
    if release.get('draft') is not False or release.get('prerelease') is not False or not isinstance(tag, str) or not STABLE_TAG.fullmatch(tag):
        raise ValueError('Expected a formal DeerFlow release')
    stable_sha = resolve(tag, fetch)
    include = [{'label': 'baseline', 'host_ref': baseline_sha, 'required': True}]
    if stable_sha != baseline_sha:
        # A new formal release is a discovery target, not an automatic support promise.
        include.append({'label': 'latest-stable', 'host_ref': stable_sha, 'required': False})
    return {'include': include}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host-ref', required=True)
    args = parser.parse_args()
    print('matrix=' + json.dumps(plan(args.host_ref), separators=(',', ':')))


if __name__ == '__main__':
    main()
