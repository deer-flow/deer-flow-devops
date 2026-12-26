"""Resolve candidate version changes and compatibility hosts to immutable commits."""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import tomllib
from pathlib import Path
from urllib.parse import quote

try:
    from .host_policy import policy_from_values
except ImportError:
    from host_policy import policy_from_values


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


def version_change(repo, base, candidate, *, force=False):
    """Compare git trees, not the checked-out branch's previous commit."""
    def read(ref, allow_absent=False):
        if not SHA.fullmatch(ref):
            raise ValueError(f'Expected full extension commit SHA, got {ref!r}')
        cmd = ['git', '-C', str(repo)]
        subprocess.run(cmd + ['cat-file', '-e', ref + '^{commit}'], check=True)
        entry = subprocess.check_output(cmd + ['ls-tree', ref, '--', 'pyproject.toml'], text=True)
        if not entry and allow_absent:
            return None
        content = subprocess.check_output(cmd + ['show', ref + ':pyproject.toml'], text=True)
        version = tomllib.loads(content)['project']['version']
        if not isinstance(version, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.+!_-]*', version):
            raise ValueError('Expected a static project.version')
        return version

    old = read(base, allow_absent=True)
    new = read(candidate)
    return None if old == new and not force else (old, new)


def plan(baseline, *, required_stable_refs=(), fetch=github):
    if any(not STABLE_TAG.fullmatch(ref) for ref in required_stable_refs):
        raise ValueError('Required stable host refs must be exact vX.Y.Z tags')
    include = []

    def add(label, sha, required):
        existing = next((target for target in include if target['host_ref'] == sha), None)
        if existing:
            existing['label'] += '-' + label
            existing['required'] |= required
        else:
            include.append({'label': label, 'host_ref': sha, 'required': required})

    add('baseline', resolve(baseline, fetch), True)
    release = fetch('/releases/latest')
    tag = release.get('tag_name')
    if release.get('draft') is not False or release.get('prerelease') is not False or not isinstance(tag, str) or not STABLE_TAG.fullmatch(tag):
        raise ValueError('Expected a formal DeerFlow release')
    add('latest-stable', resolve(tag, fetch), False)
    add('current-main', resolve('main', fetch), False)
    for ref in dict.fromkeys(required_stable_refs):
        add('required-' + ref.replace('.', '-'), resolve(ref, fetch), True)
    return {'include': include}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host-ref', required=True)
    parser.add_argument('--required-stable-refs', default='')
    parser.add_argument('--extension', type=Path, required=True)
    parser.add_argument('--base', required=True)
    parser.add_argument('--candidate', required=True)
    parser.add_argument("--force-candidate", action="store_true")
    args = parser.parse_args()
    # Invalid or missing declarations must block even when the version is unchanged.
    policy_from_values(args.host_ref, args.required_stable_refs.split())
    change = version_change(args.extension, args.base, args.candidate, force=args.force_candidate)
    if change is None:
        print('changed=false')
        return
    _, version = change
    matrix = plan(args.host_ref, required_stable_refs=args.required_stable_refs.split())
    print('changed=true')
    print('version=' + version)
    print('matrix=' + json.dumps(matrix, separators=(',', ':')))


if __name__ == '__main__':
    main()
