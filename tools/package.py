#!/usr/bin/env python3
"""Pack built stages into store packages, and restore packages into a build root.

pack:     prune the Libraries tree with upstream's rule (read verbatim from the
          checkout's .github/workflows/win.yml), then write one
          <stage>-<id12>.tar.zst per built stage, split into .partNN files at
          --split-bytes, and a <stage>-<id12>.json manifest fragment.
          Stages marked keep_unpruned in graph/win64.json are packed as built
          (minus .git), because the prune rule deletes them entirely.
restore:  verify and unpack packages (from this run or the store) into
          Libraries\\win64, in prepare.py order, and check their cache keys.

Archive paths are relative to Libraries\\win64 and always include
cache_keys/<stage>, so prepare.py sees the stage as Good.
"""
import argparse
import datetime
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile

DEFAULT_SPLIT = int(1.9 * 1024 ** 3)
CHUNK = 1 << 20


def load(path):
    with open(path, encoding='utf-8-sig') as f:
        return json.load(f)


def dump(data, path):
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=1)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(CHUNK), b''):
            h.update(chunk)
    return h.hexdigest()


def tar_exe():
    if os.name == 'nt':
        return os.path.join(os.environ.get('SystemRoot', r'C:\Windows'), 'System32', 'tar.exe')
    return 'tar'


def bash_exe():
    if os.name == 'nt':
        for p in (r'C:\Program Files\Git\bin\bash.exe', r'C:\Program Files\Git\usr\bin\bash.exe'):
            if os.path.exists(p):
                return p
    return 'bash'


def base_name(stage, pkg_id):
    return '%s-%s' % (stage, pkg_id[:12])


def prune_args(tdesktop):
    """Arguments upstream passes to prune_libraries.sh after "$LibrariesPath"."""
    wf = os.path.join(tdesktop, '.github', 'workflows', 'win.yml')
    with open(wf, encoding='utf-8') as f:
        lines = [l for l in f if 'prune_libraries.sh' in l]
    if len(lines) != 1:
        raise SystemExit('package: expected one prune_libraries.sh line in %s, found %d' % (wf, len(lines)))
    marker = '"$LibrariesPath"'
    line = lines[0]
    if marker not in line:
        raise SystemExit('package: unexpected prune line: ' + line.strip())
    return shlex.split(line.split(marker, 1)[1])


def run_prune(libs, tdesktop):
    script = os.path.join(tdesktop, 'Telegram', 'build', 'prune_libraries.sh').replace('\\', '/')
    args = prune_args(tdesktop)
    cmd = [bash_exe(), script, libs.replace('\\', '/')] + args
    print('package: prune:', ' '.join(shlex.quote(c) for c in cmd), flush=True)
    subprocess.run(cmd, check=True)
    return args


def files_under(root, rel, skipped):
    """Regular files under root/rel. Symbolic links (dangling ones included,
    e.g. in git checkouts of brotli) are not packed: upstream's prune uses
    `find -type f`, so it leaves them alone, and nothing reads them."""
    out = []
    top = os.path.join(root, rel)
    if os.path.islink(top):
        skipped.append(rel)
        return out
    if os.path.isfile(top):
        return [rel]
    for dirpath, dirnames, filenames in os.walk(top):
        dirnames[:] = [d for d in dirnames if d != '.git']
        for fn in filenames:
            full = os.path.join(dirpath, fn)
            relp = os.path.relpath(full, root).replace('\\', '/')
            if os.path.islink(full) or not os.path.isfile(full):
                skipped.append(relp)
            else:
                out.append(relp)
    return out


def split_file(path, size):
    parts = []
    with open(path, 'rb') as src:
        n = 0
        while True:
            n += 1
            part = '%s.part%02d' % (path, n)
            written = 0
            with open(part, 'wb') as dst:
                while written < size:
                    chunk = src.read(min(CHUNK * 16, size - written))
                    if not chunk:
                        break
                    dst.write(chunk)
                    written += len(chunk)
            if written == 0:
                os.remove(part)
                break
            parts.append(part)
    return parts


def cmd_pack(a):
    plan = load(a.plan)
    keys = {s['name']: s for s in load(a.keys)['stages']}
    toolchain = load(a.toolchain)
    revisions = load(a.revisions) if a.revisions and os.path.exists(a.revisions) else {}
    group = plan['groups'][a.group]
    stages = {s['name']: s for s in plan['stages']}
    built = group['stages']
    libs = os.path.abspath(a.libs)
    os.makedirs(a.out, exist_ok=True)

    ownership = {}
    for s in built:
        p = os.path.join(a.ownership_dir, s + '.json')
        if not os.path.exists(p):
            raise SystemExit('package: no ownership record for %s' % s)
        ownership[s] = load(p)

    keep = [s for s in built if stages[s].get('keep_unpruned')]
    stash = tempfile.mkdtemp(prefix='keep-', dir=a.temp or None)
    for s in keep:
        for top in ownership[s]['top']:
            shutil.copytree(os.path.join(libs, top), os.path.join(stash, top), symlinks=True,
                            ignore=shutil.ignore_patterns('.git'))
    used_prune = run_prune(libs, a.tdesktop)
    for s in keep:
        for top in ownership[s]['top']:
            dst = os.path.join(libs, top)
            if os.path.exists(dst):
                shutil.rmtree(dst)
            shutil.move(os.path.join(stash, top), dst)
    shutil.rmtree(stash, ignore_errors=True)

    run_info = {k: os.environ.get(v) for k, v in (
        ('repository', 'GITHUB_REPOSITORY'), ('run_id', 'GITHUB_RUN_ID'),
        ('run_attempt', 'GITHUB_RUN_ATTEMPT'), ('workflow_ref', 'GITHUB_WORKFLOW_REF'),
        ('commit', 'GITHUB_SHA'))}
    run_info['runner_image'] = '%s/%s' % (os.environ.get('ImageOS', ''), os.environ.get('ImageVersion', ''))
    run_info['date'] = datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')

    for s in built:
        st, own, k = stages[s], ownership[s], keys[s]
        paths, skipped = [], []
        for top in own['top']:
            if os.path.lexists(os.path.join(libs, top)):
                paths += files_under(libs, top, skipped)
        local = [p for p in own['local_new'] + own['local_changed']
                 if os.path.isfile(os.path.join(libs, 'local', p))]
        paths += ['local/' + p for p in local]
        key_file = 'cache_keys/' + s
        if not os.path.isfile(os.path.join(libs, 'cache_keys', s)):
            raise SystemExit('package: %s has no %s' % (s, key_file))
        with open(os.path.join(libs, 'cache_keys', s), encoding='utf-8') as f:
            written_key = f.read()
        if written_key != st['key']:
            raise SystemExit('package: %s key %s differs from the plan (%s)' % (s, written_key, st['key']))
        paths.append(key_file)
        paths = sorted(set(paths))
        unpacked = sum(os.path.getsize(os.path.join(libs, p)) for p in paths)

        name = base_name(s, st['package_id'])
        listing = os.path.join(a.out, name + '.files')
        with open(listing, 'w', encoding='utf-8', newline='\n') as f:
            f.write('\n'.join(paths) + '\n')
        archive = os.path.join(a.out, name + '.tar.zst')
        subprocess.run([tar_exe(), '--zstd', '-cf', archive, '-C', libs, '-T', listing], check=True)
        archive_sha = sha256_file(archive)
        archive_size = os.path.getsize(archive)
        assets = []
        if archive_size >= a.split_bytes:
            for part in split_file(archive, a.split_bytes):
                assets.append({'name': os.path.basename(part), 'size': os.path.getsize(part),
                               'sha256': sha256_file(part)})
            os.remove(archive)
        else:
            assets.append({'name': os.path.basename(archive), 'size': archive_size, 'sha256': archive_sha})
        os.remove(listing)

        fragment = {
            'schema': 1,
            'name': s,
            'location': 'Libraries',
            'group': a.group,
            'mode': plan['mode'],
            'cache_key': st['key'],
            'version': st['version'],
            'package_id': st['package_id'],
            'tag': st['tag'],
            'inputs': [{'name': i, 'package_id': stages[i]['package_id']} for i in st['inputs']],
            'tools': st['tools'],
            'toolchain': toolchain,
            'sources': revisions.get(s, {}),
            'depends': k['dependencies'],
            'commands': k['commands'],
            'pruned': not st.get('keep_unpruned'),
            'prune_args': used_prune,
            'contents': {'top': own['top'], 'local_files': len(local), 'files': len(paths),
                         'unpacked_size': unpacked},
            'archive': {'name': os.path.basename(archive), 'format': 'tar.zst',
                        'size': archive_size, 'sha256': archive_sha},
            'assets': assets,
            'warnings': own.get('warnings', []) + (
                ['overwrites %d local files of earlier stages' % len(own['local_changed'])]
                if own['local_changed'] else []) + (
                ['%d symbolic links or special files not packed: %s' % (len(skipped), ', '.join(skipped[:20]))]
                if skipped else []),
            'built': run_info,
        }
        dump(fragment, os.path.join(a.out, name + '.json'))
        print('package: %s -> %s (%d files, %.1f MiB unpacked, %.1f MiB packed%s)' % (
            s, name, len(paths), unpacked / 2 ** 20, archive_size / 2 ** 20,
            ', %d parts' % len(assets) if len(assets) > 1 else ''), flush=True)


def find(dirs, name):
    for d in dirs:
        for dirpath, _, filenames in os.walk(d):
            if name in filenames:
                return os.path.join(dirpath, name)
    return None


def cmd_restore(a):
    plan = load(a.plan)
    stages = {s['name']: s for s in plan['stages']}
    order = [s['name'] for s in plan['stages']]
    libs = os.path.abspath(a.libs)
    os.makedirs(libs, exist_ok=True)
    for s in sorted(a.stages, key=order.index):
        st = stages[s]
        name = base_name(s, st['package_id'])
        frag_path = find(a.dirs, name + '.json')
        if not frag_path:
            raise SystemExit('restore: no package %s for %s' % (name, s))
        frag = load(frag_path)
        if frag['package_id'] != st['package_id'] or frag['cache_key'] != st['key']:
            raise SystemExit('restore: %s does not match the plan' % name)
        parts = []
        for asset in frag['assets']:
            p = find(a.dirs, asset['name'])
            if not p:
                raise SystemExit('restore: missing asset %s' % asset['name'])
            if os.path.getsize(p) != asset['size'] or sha256_file(p) != asset['sha256']:
                raise SystemExit('restore: checksum mismatch for %s' % asset['name'])
            parts.append(p)
        archive = parts[0]
        joined = None
        if len(parts) > 1:
            joined = os.path.join(a.temp or tempfile.gettempdir(), frag['archive']['name'])
            with open(joined, 'wb') as out:
                for p in parts:
                    with open(p, 'rb') as f:
                        shutil.copyfileobj(f, out, CHUNK * 16)
            archive = joined
        if sha256_file(archive) != frag['archive']['sha256']:
            raise SystemExit('restore: archive checksum mismatch for %s' % name)
        subprocess.run([tar_exe(), '-xf', archive, '-C', libs], check=True)
        if joined:
            os.remove(joined)
        with open(os.path.join(libs, 'cache_keys', s), encoding='utf-8') as f:
            if f.read() != st['key']:
                raise SystemExit('restore: %s key after unpacking differs from the plan' % s)
        print('restore: %s (%s)' % (s, name), flush=True)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('pack')
    p.add_argument('--libs', required=True)
    p.add_argument('--plan', required=True)
    p.add_argument('--keys', required=True)
    p.add_argument('--toolchain', required=True)
    p.add_argument('--group', required=True)
    p.add_argument('--ownership-dir', required=True)
    p.add_argument('--revisions')
    p.add_argument('--tdesktop', required=True)
    p.add_argument('--out', required=True)
    p.add_argument('--temp')
    p.add_argument('--split-bytes', type=int, default=DEFAULT_SPLIT)
    r = sub.add_parser('restore')
    r.add_argument('--plan', required=True)
    r.add_argument('--libs', required=True)
    r.add_argument('--stages', nargs='+', required=True)
    r.add_argument('--dirs', nargs='+', required=True)
    r.add_argument('--temp')
    a = ap.parse_args()
    if a.cmd == 'pack':
        cmd_pack(a)
    else:
        cmd_restore(a)


if __name__ == '__main__':
    sys.exit(main())
