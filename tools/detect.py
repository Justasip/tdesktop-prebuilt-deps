#!/usr/bin/env python3
"""Decide whether upstream changed in a way that needs a release run, and
dispatch release.yml if it did (docs/PLAN.md §3, Phase 2 item 4).

Stage keys depend only on Telegram/build/prepare/ (prepare.py, the modules it
imports, breakpad/CMakeLists.txt; the patches and qt6_windows7 revisions are
pinned inside prepare.py) and the toolchain, whose upstream half is the SDK
version in docs/building-win.md. So the fingerprint of a tdesktop commit is
the git tree hash of Telegram/build/prepare plus that SDK version; it is read
from a blobless shallow fetch, without a checkout.

The baseline is the newest release.yml run for the same mode whose title
carries an exact commit ("Release <sha40> (<mode>)", the run-name detect
dispatches with), whatever its outcome: a failed run is not retried every
six hours, it is reported. Nothing is dispatched while a release run is queued
or running.

Usage: detect.py --repo URL --ref dev --mode full [--dispatch-ref main]
                 [--dry-run] [--github-output F] [--summary F]
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request

API = os.environ.get('GITHUB_API_URL', 'https://api.github.com')
REPO = os.environ.get('GITHUB_REPOSITORY', '')
TOKEN = os.environ.get('GITHUB_TOKEN', '')
WORKFLOW = 'release.yml'
TITLE = re.compile(r'^Release ([0-9a-f]{40}) \((full|skip-release)\)$')
ACTIVE = ('queued', 'in_progress', 'waiting', 'pending', 'requested')
PREPARE_DIR = 'Telegram/build/prepare'
SDK_DOC = 'docs/building-win.md'
SDK_LINE = re.compile(r'\*\*([^*]+)\*\* SDK version')


def api(method, path, body=None):
    req = urllib.request.Request(
        API + path, method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={'Authorization': 'Bearer ' + TOKEN,
                 'Accept': 'application/vnd.github+json',
                 'X-GitHub-Api-Version': '2022-11-28'})
    with urllib.request.urlopen(req, timeout=60) as r:
        data = r.read()
    return json.loads(data) if data else None


def git(cwd, *args):
    return subprocess.run(('git',) + args, cwd=cwd, check=True,
                          capture_output=True, text=True).stdout


def resolve(repo, ref):
    if re.fullmatch(r'[0-9a-f]{40}', ref):
        return ref
    refs = ['HEAD'] if ref == 'HEAD' else ['refs/heads/' + ref, 'refs/tags/' + ref]
    out = subprocess.run(['git', 'ls-remote', repo] + refs, check=True,
                         capture_output=True, text=True).stdout.split()
    if not out:
        sys.exit('detect: %s not found in %s' % (ref, repo))
    return out[0]


def sdk_version(text):
    m = SDK_LINE.search(text)
    return m.group(1) if m else None


def fingerprints(repo, shas):
    """{sha: {'prepare_tree': ..., 'sdk': ...}} from one blobless shallow fetch."""
    out = {}
    with tempfile.TemporaryDirectory() as d:
        git(d, 'init', '-q')
        git(d, 'remote', 'add', 'origin', repo)
        git(d, 'fetch', '-q', '--depth=1', '--filter=blob:none', 'origin', *sorted(set(shas)))
        for sha in shas:
            out[sha] = {
                'prepare_tree': git(d, 'rev-parse', '%s:%s' % (sha, PREPARE_DIR)).strip(),
                'sdk': sdk_version(git(d, 'show', '%s:%s' % (sha, SDK_DOC))),
            }
    return out


def baseline(runs, mode):
    """(active run or None, newest exact-commit run for mode or None)."""
    active = next((r for r in runs if r.get('status') in ACTIVE), None)
    for r in runs:   # the API lists newest first
        m = TITLE.match(r.get('display_title') or '')
        if m and m.group(2) == mode:
            return active, dict(r, sha=m.group(1))
    return active, None


def decide(runs, mode, head, fp):
    """Pure decision. fp(shas) -> fingerprints. Returns (action, reason, base)."""
    active, base = baseline(runs, mode)
    if active:
        return 'wait', 'release run %s is %s' % (active.get('id'), active.get('status')), base
    if base is None:
        return 'dispatch', 'no earlier release run for an exact commit', None
    if base['sha'] == head:
        return 'none', 'upstream is still at %s' % head[:12], base
    f = fp([base['sha'], head])
    if f[head] == f[base['sha']]:
        return 'none', 'prepare inputs unchanged since %s' % base['sha'][:12], base
    changed = [k for k in ('prepare_tree', 'sdk') if f[head][k] != f[base['sha']][k]]
    return 'dispatch', '%s changed since %s' % (' and '.join(changed), base['sha'][:12]), base


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--repo', default='https://github.com/telegramdesktop/tdesktop.git')
    ap.add_argument('--ref', default='HEAD')
    ap.add_argument('--mode', choices=('full', 'skip-release'), default='full')
    ap.add_argument('--dispatch-ref', default='main', help='branch of this repository to run release.yml from')
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--github-output')
    ap.add_argument('--summary')
    a = ap.parse_args()
    if not TOKEN or not REPO:
        sys.exit('detect: GITHUB_TOKEN and GITHUB_REPOSITORY are required')

    head = resolve(a.repo, a.ref)
    runs = api('GET', '/repos/%s/actions/workflows/%s/runs?per_page=50' % (REPO, WORKFLOW))['workflow_runs']
    action, reason, base = decide(runs, a.mode, head, lambda s: fingerprints(a.repo, s))
    if base and base.get('conclusion') not in (None, 'success') and action == 'none':
        reason += '; note: that run ended %s (%s), not retried' % (base['conclusion'], base.get('html_url', ''))

    if action == 'dispatch' and not a.dry_run:
        api('POST', '/repos/%s/actions/workflows/%s/dispatches' % (REPO, WORKFLOW),
            {'ref': a.dispatch_ref, 'inputs': {'tdesktop_repo': a.repo, 'tdesktop_ref': head, 'mode': a.mode}})
    done = action + (' (dry run)' if a.dry_run and action == 'dispatch' else '')
    line = 'detect: %s at %s: %s, %s' % (a.ref, head[:12], done, reason)
    print(line)
    if a.github_output:
        with open(a.github_output, 'a', encoding='utf-8') as f:
            f.write('action=%s\nsha=%s\n' % (action, head))
    if a.summary:
        with open(a.summary, 'a', encoding='utf-8') as f:
            f.write('### Upstream check\n\n| | |\n|---|---|\n'
                    '| ref | `%s` at `%s` |\n| baseline | %s |\n| decision | **%s** |\n| reason | %s |\n'
                    % (a.ref, head[:12], ('`%s`' % base['sha'][:12]) if base else 'none', done, reason))


if __name__ == '__main__':
    main()
