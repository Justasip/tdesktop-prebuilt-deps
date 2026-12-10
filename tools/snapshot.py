#!/usr/bin/env python3
"""Work out which files a stage produced, and which sources it used.

Several stages install into the shared Libraries\\win64\\local prefix, and
the qt stage writes Qt-<ver> next to its own directory, so a stage's output
is not just Libraries\\win64\\<stage>. The builder takes a snapshot before
and after each stage and attributes the difference to that stage.

  snapshot.py take --libs DIR --out FILE
  snapshot.py diff --before A --after B --stage NAME --out FILE
  snapshot.py revisions --libs DIR --stages S1 S2 ... --out FILE
"""
import argparse
import json
import os
import subprocess
import sys

SHARED = ('local', 'cache_keys')


def walk(root):
    files = {}
    for dirpath, dirnames, filenames in os.walk(root):
        for fn in filenames:
            p = os.path.join(dirpath, fn)
            try:
                st = os.lstat(p)
            except OSError:
                continue
            files[os.path.relpath(p, root).replace('\\', '/')] = [st.st_size, st.st_mtime_ns]
    return files


def take(libs):
    top = sorted(e for e in os.listdir(libs)) if os.path.isdir(libs) else []
    local = os.path.join(libs, 'local')
    return {'top': top, 'local': walk(local) if os.path.isdir(local) else {}}


def diff(before, after, stage):
    top_new = [e for e in after['top'] if e not in before['top'] and e not in SHARED]
    new, changed = [], []
    for path, meta in after['local'].items():
        old = before['local'].get(path)
        if old is None:
            new.append(path)
        elif old != meta:
            changed.append(path)
    removed = [p for p in before['local'] if p not in after['local']]
    warnings = []
    if stage not in top_new:
        warnings.append('stage directory %s was not created' % stage)
    if removed:
        warnings.append('%d files under local were removed' % len(removed))
    return {
        'stage': stage,
        'top': sorted(top_new),
        'local_new': sorted(new),
        'local_changed': sorted(changed),
        'local_removed': sorted(removed),
        'warnings': warnings,
    }


def git(args, cwd):
    r = subprocess.run(['git'] + args, cwd=cwd, capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else None


def revisions(libs, stages):
    out = {}
    for s in stages:
        d = os.path.join(libs, s)
        info = {'path': s}
        if os.path.isdir(os.path.join(d, '.git')):
            info['url'] = git(['remote', 'get-url', 'origin'], d)
            info['commit'] = git(['rev-parse', 'HEAD'], d)
            info['describe'] = git(['describe', '--tags', '--always'], d)
            subs = git(['submodule', 'status', '--recursive'], d) or ''
            info['submodules'] = []
            for line in subs.splitlines():
                parts = line.strip().split()
                if len(parts) >= 2:
                    # A leading '-' marks a submodule that is not initialised:
                    # its sources were not used, so source bundles skip it.
                    info['submodules'].append({'path': parts[1], 'commit': parts[0].lstrip('+-U'),
                                               'initialized': not line.strip().startswith('-')})
        else:
            info['note'] = 'not a git checkout (downloaded archive or generated)'
        out[s] = info
    return out


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    t = sub.add_parser('take'); t.add_argument('--libs', required=True); t.add_argument('--out', required=True)
    d = sub.add_parser('diff'); d.add_argument('--before', required=True); d.add_argument('--after', required=True)
    d.add_argument('--stage', required=True); d.add_argument('--out', required=True)
    r = sub.add_parser('revisions'); r.add_argument('--libs', required=True)
    r.add_argument('--stages', nargs='+', required=True); r.add_argument('--out', required=True)
    a = ap.parse_args()
    if a.cmd == 'take':
        data = take(a.libs)
    elif a.cmd == 'diff':
        with open(a.before, encoding='utf-8') as f:
            before = json.load(f)
        with open(a.after, encoding='utf-8') as f:
            after = json.load(f)
        data = diff(before, after, a.stage)
        for w in data['warnings']:
            print('snapshot: %s: %s' % (a.stage, w), file=sys.stderr)
    else:
        data = revisions(a.libs, a.stages)
    with open(a.out, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=1)


if __name__ == '__main__':
    main()
