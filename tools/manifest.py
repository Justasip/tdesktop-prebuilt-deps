#!/usr/bin/env python3
"""Assemble and validate a profile manifest from stage fragments.

  manifest.py assemble --plan plan.json --toolchain toolchain.json
                       --repo URL --commit SHA --dirs DIR... --out manifest.json
  manifest.py validate --schema schemas/manifest.schema.json FILE...

assemble takes, for every Libraries stage of the plan, the fragment whose
package ID matches (built in this run, or fetched from the store) and fails
if any is missing, so a manifest always describes a complete Libraries tree.
validate uses the jsonschema package when installed; without it, only the
structural checks in this file run.
"""
import argparse
import datetime
import glob
import hashlib
import json
import os
import sys


def load(path):
    with open(path, encoding='utf-8-sig') as f:
        return json.load(f)


def find_fragments(dirs):
    found = {}
    for d in dirs:
        for p in glob.glob(os.path.join(d, '**', '*.json'), recursive=True):
            try:
                data = load(p)
            except (ValueError, OSError):
                continue
            if isinstance(data, dict) and data.get('schema') == 1 and 'package_id' in data and 'cache_key' in data:
                found[data['package_id']] = data
    return found


def assemble(plan, toolchain, repo, commit, fragments, profile=None):
    stages, missing = [], []
    for st in plan['stages']:
        if st['location'] != 'Libraries':
            continue
        frag = fragments.get(st['package_id'])
        if frag is None:
            missing.append(st['name'])
            continue
        if frag['name'] != st['name'] or frag['cache_key'] != st['key']:
            raise SystemExit('manifest: fragment for %s does not match the plan' % st['name'])
        stages.append(frag)
    if missing:
        raise SystemExit('manifest: no package for: ' + ', '.join(missing))
    return {
        'schema': 1,
        'profile': profile or plan['profile'],
        'target': 'win64',
        'mode': plan['mode'],
        'generated': datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
        'run': {'repository': os.environ.get('GITHUB_REPOSITORY'), 'run_id': os.environ.get('GITHUB_RUN_ID'),
                'workflow_ref': os.environ.get('GITHUB_WORKFLOW_REF'), 'commit': os.environ.get('GITHUB_SHA')},
        'tdesktop': {'repo': repo, 'commit': commit, 'prepare_py_sha256': plan['prepare_py_sha256'],
                     'qt_version': plan['qt']},
        'build_root': 'C:\\TBuild',
        'toolchain': toolchain,
        'toolchain_fingerprint': plan['toolchain_fingerprint'],
        'thirdparty': [{'name': s['name'], 'cache_key': s['key']}
                       for s in plan['stages'] if s['location'] == 'ThirdParty'],
        'stages': stages,
    }


def structural_errors(m):
    errs = []
    names = [s['name'] for s in m.get('stages', [])]
    if len(names) != len(set(names)):
        errs.append('duplicate stage names')
    ids = {s['name']: s['package_id'] for s in m.get('stages', [])}
    for s in m.get('stages', []):
        for i in s.get('inputs', []):
            if ids.get(i['name']) != i['package_id']:
                errs.append('%s: input %s is not the package in this manifest' % (s['name'], i['name']))
        # A fragment's mode may differ from the profile's: a stage whose commands
        # do not depend on the mode has the same key, hence the same package, in
        # both modes, and is shared by their profiles.
        if len(s.get('assets', [])) == 1 and s['assets'][0]['sha256'] != s['archive']['sha256']:
            errs.append('%s: single asset is not the archive' % s['name'])
    return errs


def validate(schema_path, paths):
    schema = load(schema_path)
    try:
        import jsonschema
    except ImportError:
        jsonschema = None
        print('manifest: jsonschema not installed; structural checks only', file=sys.stderr)
    bad = 0
    for p in paths:
        m = load(p)
        errs = structural_errors(m)
        if jsonschema:
            v = jsonschema.Draft202012Validator(schema)
            errs += ['%s: %s' % ('/'.join(map(str, e.absolute_path)), e.message) for e in v.iter_errors(m)]
        for e in errs:
            print('manifest: %s: %s' % (p, e), file=sys.stderr)
        bad += bool(errs)
        if not errs:
            print('manifest: %s is valid' % p)
    return bad


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    a_ = sub.add_parser('assemble')
    for k in ('--plan', '--toolchain', '--repo', '--commit', '--out'):
        a_.add_argument(k, required=True)
    a_.add_argument('--dirs', nargs='+', required=True)
    a_.add_argument('--profile')
    v = sub.add_parser('validate')
    v.add_argument('--schema', required=True)
    v.add_argument('files', nargs='+')
    a = ap.parse_args()
    if a.cmd == 'assemble':
        m = assemble(load(a.plan), load(a.toolchain), a.repo, a.commit,
                     find_fragments(a.dirs), a.profile)
        with open(a.out, 'w', encoding='utf-8') as f:
            json.dump(m, f, indent=1)
        digest = hashlib.sha256(open(a.out, 'rb').read()).hexdigest()
        with open(a.out + '.sha256', 'w', encoding='utf-8', newline='\n') as f:
            f.write('%s  %s\n' % (digest, os.path.basename(a.out)))
        print('manifest: %d stages -> %s (sha256 %s)' % (len(m['stages']), a.out, digest))
    else:
        sys.exit(1 if validate(a.schema, a.files) else 0)


if __name__ == '__main__':
    main()
