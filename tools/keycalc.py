#!/usr/bin/env python3
"""Compute the cache key of every stage of upstream's prepare.py without building.

Runs the unmodified prepare.py source, with one change: its final
runStages() call is redirected to a hook. The hook walks the stage list in
order and calls prepare.py's own computeCacheKey(), so the keys are exactly
the ones a real `win.bat silent` run would write to cache_keys/<stage>.

Keys hash files named by `depends:` lines, so the hook first materialises
those inputs the way prepare.py would: it runs the real commands of the
cheap source-only stages (patches, qt6_windows7) and of ThirdParty/python
(the venv's activate.bat is hashed), and writes cache_keys/opus, which
ffmpeg and tg_owt depend on.

Must run on Windows from an x64 Native Tools environment, against the
checkout under the build root (keys contain absolute paths).

Usage: keycalc.py --prepare C:\\TBuild\\tdesktop\\Telegram\\build\\prepare\\prepare.py
                  --mode full|skip-release --out keys.json
"""
import argparse
import glob
import hashlib
import json
import os
import sys

HOOK = 'def runStages():'
# Stages whose outputs other keys hash (through depends:), materialised by
# running their real commands.
MATERIALISE = ('patches', 'qt6_windows7', 'python')
# Stages whose own key file other keys hash.
WRITE_KEY = ('opus',)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--prepare', required=True)
    ap.add_argument('--mode', choices=('full', 'skip-release'), required=True)
    ap.add_argument('--out', required=True)
    args = ap.parse_args()

    prepare = os.path.realpath(args.prepare)
    out_path = os.path.abspath(args.out)
    with open(prepare, encoding='utf-8') as f:
        source = f.read()
    if source.count(HOOK) != 1:
        sys.exit('keycalc: expected exactly one "%s" in %s' % (HOOK, prepare))
    source = source.replace(
        HOOK, HOOK + '\n    return __keycalc_hook__(globals())\n\ndef __upstream_runStages():', 1)

    result = {}

    def hook(g):
        stages = g['stages']
        lib_dir, tp_dir = g['libsDir'], g['thirdPartyDir']
        out = []
        for st in stages:
            target = os.path.join(st['directory'], st['name'])
            if st['name'] in MATERIALISE and not os.path.exists(target):
                os.chdir(st['directory'])
                if not g['run'](g['removeDir'](st['name']) + '\n' + st['commands']):
                    g['error']('keycalc: materialising %s failed' % st['name'])
            st['key'] = g['computeCacheKey'](st)
            if st['name'] in WRITE_KEY:
                g['writeCacheKey'](st)
            deps = []
            for pattern in st['dependencies']:
                paths = glob.glob(os.path.join(lib_dir, pattern)) or glob.glob(os.path.join(tp_dir, pattern))
                files = []
                for p in sorted(paths):
                    files.append({'path': os.path.relpath(p, g['rootDir']).replace('\\', '/'),
                                  'sha256': sha256_file(p)})
                deps.append({'pattern': pattern, 'files': files})
            out.append({
                'name': st['name'],
                'location': st['location'],
                'version': st['version'],
                'key': st['key'],
                'commands': st['commands'],
                'dependencies': deps,
            })
        result.update({
            'qt': g['qt'],
            'root_dir': g['rootDir'],
            'libs_dir': lib_dir,
            'thirdparty_dir': tp_dir,
            'environment': g['environment'],
            'stages': out,
        })

    sys.argv = [prepare] + (['skip-release'] if args.mode == 'skip-release' else []) + ['silent']
    namespace = {'__file__': prepare, '__name__': '__main__', '__keycalc_hook__': hook}
    # As for `python prepare.py`: its own directory comes first on sys.path
    # (it imports sibling modules such as msvc).
    sys.path.insert(0, os.path.dirname(os.path.realpath(prepare)))
    cwd = os.getcwd()
    try:
        exec(compile(source, prepare, 'exec'), namespace)
    finally:
        os.chdir(cwd)
    if not result.get('stages'):
        sys.exit('keycalc: the hook did not run')
    result['mode'] = args.mode
    result['prepare_py_sha256'] = sha256_file(prepare)
    with open(out_path, 'w', encoding='utf-8') as f:
        json.dump(result, f, indent=1)
    print('keycalc: %d stages -> %s' % (len(result['stages']), out_path))


if __name__ == '__main__':
    main()
