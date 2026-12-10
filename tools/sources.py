#!/usr/bin/env python3
"""Corresponding source and licence notices for every stage (docs/PLAN.md §3.8, B3).

Runs on Linux from the profile manifest, after the Windows builds: every stage
records the repository, commit and submodules it was built from (snapshot.py
revisions), and the exact commands prepare.py ran.

For each stage, `bundle` writes three files into --out:

  <stage>-<id12>-src.tar.zst   the stage's sources at the recorded commit, with
                               the submodules that were initialised (and the
                               sparse cone prepare.py used), plus _build/:
                               BUILD.txt (revisions, cache key, the commands),
                               the patch files the stage names, and for
                               tdesktop_rust the generated crate, `cargo vendor`
                               of every locked crate and the rust-src of the
                               pinned toolchain (std is built with build-std).
                               Sources are pristine: patches are applied by the
                               commands, as in the original build.
  <stage>-<id12>-licenses.json what was found and declared, and the verdict
  <stage>-<id12>-NOTICES.txt   the licence texts

The policy (licenses/policy.json) declares each stage's licence as an SPDX
expression and lists the licences that may be redistributed. A stage fails
when it is missing from the policy, declares a licence outside the allowlist,
has no licence file and no recorded reason for that, or when a vendored crate
declares a licence outside the allowlist. What the scanner detects is reported
next to what is declared; a difference is a warning for a human to review.

Usage:
  sources.py bundle  --manifest M --policy P --work DIR --out DIR [--stages S ...]
  sources.py notices --manifest M --dir DIR --out THIRD_PARTY_NOTICES.txt
  sources.py check   --manifest M --policy P   (policy only, no network)
"""
import argparse
import fnmatch
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.request

LICENSE_NAME = re.compile(r'^(LICEN[CS]E|COPYING|COPYRIGHT|NOTICE|UNLICENSE|PATENTS)([._-].*)?$', re.I)
LICENSE_DIRS = ('LICENSES', 'LICENSE', 'licenses')
GIT_ENV = dict(os.environ, GIT_TERMINAL_PROMPT='0', GIT_LFS_SKIP_SMUDGE='1')
DEFAULT_MTIME = 315532800   # 1980-01-01, the zip epoch

# Text signatures, most specific first. Each maps to one SPDX id.
SIGNATURES = [
    # The GNU titles are matched as the centred, upper-case title line, so
    # that a licence that only mentions another (LGPL citing the GPL) does
    # not count as that one.
    ('GPL-3.0', [r'(?-i:^\s*GNU GENERAL PUBLIC LICENSE\s*$)', r'Version 3, 29 June 2007']),
    ('GPL-2.0', [r'(?-i:^\s*GNU GENERAL PUBLIC LICENSE\s*$)', r'Version 2, June 1991']),
    ('LGPL-3.0', [r'(?-i:^\s*GNU LESSER GENERAL PUBLIC LICENSE\s*$)', r'Version 3, 29 June 2007']),
    ('LGPL-2.1', [r'(?-i:^\s*GNU LESSER GENERAL PUBLIC LICENSE\s*$)', r'Version 2\.1, February 1999']),
    ('LGPL-2.0', [r'(?-i:^\s*GNU LIBRARY GENERAL PUBLIC LICENSE\s*$)', r'Version 2, June 1991']),
    ('GFDL-1.3', [r'GNU Free Documentation License', r'Version 1\.3']),
    ('MPL-2.0', [r'Mozilla Public License,? [Vv]ersion 2\.0']),
    ('Apache-2.0', [r'Apache License', r'Version 2\.0, January 2004']),
    ('BSL-1.0', [r'Boost Software License - Version 1\.0']),
    ('Unlicense', [r'This is free and unencumbered software released into the public domain']),
    ('ISC', [r'Permission to use, copy, modify, and(/or)? distribute this software for any\s+purpose with or without fee']),
    ('MIT', [r'Permission is hereby granted, free of charge, to any person obtaining']),
    ('BSD-3-Clause', [r'Redistribution and use in source and binary forms', r'(Neither the name|names of its\s+contributors)']),
    ('BSD-2-Clause', [r'Redistribution and use in source and binary forms']),
    ('Zlib', [r"provided ['‘]as-is['’]", r'Altered source versions must be plainly marked']),
    ('IJG', [r'Independent JPEG Group']),
    ('libpng-2.0', [r'PNG Reference Library License']),
    ('Unicode-3.0', [r'UNICODE LICENSE V3']),
    ('OpenSSL', [r'OpenSSL License', r'Original SSLeay License']),
    ('CC0-1.0', [r'CC0 1\.0 Universal']),
    ('LicenseRef-public-domain', [r'\bpublic domain\b']),
]


SPLIT = int(1.9 * 1024 ** 3)


def split(path, size=SPLIT):
    parts = []
    with open(path, 'rb') as f:
        for i in range(1000):
            name = '%s.part%02d' % (path, i)
            n = 0
            with open(name, 'wb') as out:
                while n < size:
                    chunk = f.read(min(1 << 20, size - n))
                    if not chunk:
                        break
                    out.write(chunk)
                    n += len(chunk)
            if not n:
                os.remove(name)
                break
            parts.append({'name': os.path.basename(name), 'size': n, 'sha256': sha256_file(name)})
    os.remove(path)
    return parts


def die(msg):
    sys.exit('sources: ' + msg)


def run(args, cwd=None, env=GIT_ENV, capture=False):
    r = subprocess.run(args, cwd=cwd, env=env, text=True,
                       stdout=subprocess.PIPE if capture else None)
    if r.returncode:
        die('%s failed (%d) in %s' % (' '.join(args), r.returncode, cwd))
    return r.stdout.strip() if capture else None


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def hashes_any_eol(path):
    """sha256 of the file as stored and with CRLF line ends: the Windows
    runners check out with core.autocrlf=true, so the build hashed CRLF text."""
    with open(path, 'rb') as f:
        data = f.read()
    lf = data.replace(b'\r\n', b'\n')
    return {hashlib.sha256(data).hexdigest(), hashlib.sha256(lf).hexdigest(),
            hashlib.sha256(lf.replace(b'\n', b'\r\n')).hexdigest()}


def load(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)


# ---------------------------------------------------------------- commands

def commands(stage):
    c = stage.get('commands') or ''
    return c if isinstance(c, str) else '\n'.join(c)


def initialized_submodules(stage):
    """Submodules whose sources the build used.

    Newer manifests record it. For older ones it follows the commands: a
    recursive clone or a bare `submodule update --init` initialises all of
    them, `submodule update --init ... a b` names them, otherwise none.
    """
    subs = (stage.get('sources') or {}).get('submodules') or []
    if all('initialized' in s for s in subs):
        return [s for s in subs if s['initialized']]
    text = commands(stage)
    if re.search(r'git clone\b[^\n]*--recurs', text):
        return subs
    named = set()
    for m in re.finditer(r'git submodule update\b([^\n]*)', text):
        args = [w for w in m.group(1).split() if not w.startswith('-')]
        if '--init' not in m.group(1):
            continue
        if not args:
            return subs
        named.update(args)
    return [s for s in subs if s['path'] in named or s['path'].split('/')[0] in named]


def sparse_cone(stage):
    m = re.search(r'git sparse-checkout set --cone ([^\n]+)', commands(stage))
    return m.group(1).split() if m else None


def applied_patches(stage):
    """Paths relative to the patches checkout that the commands git-apply."""
    return re.findall(r'git apply \.\./patches/(\S+)', commands(stage).replace('\\', '/'))


def named_patch_files(stage, patches_dir):
    """Files under patches/ that the stage names by depends: or in its commands."""
    pats, want = [], {}
    for d in stage.get('depends') or []:
        pattern = (d['pattern'] if isinstance(d, dict) else d).replace('\\', '/')
        if pattern.startswith('patches/'):
            pats.append(pattern[len('patches/'):])
        for f in (d.get('files') or []) if isinstance(d, dict) else []:
            path = f['path'].replace('\\', '/')
            if '/patches/' in path:
                want[path.split('/patches/', 1)[1]] = f['sha256']
    pats += applied_patches(stage)
    out = set()
    for p in pats:
        for f in glob.glob(os.path.join(patches_dir, p)):
            if os.path.isfile(f):
                out.add(os.path.relpath(f, patches_dir).replace(os.sep, '/'))
    for rel, h in want.items():
        if rel in out and h not in hashes_any_eol(os.path.join(patches_dir, rel)):
            die('%s: patches/%s differs from the file the build hashed' % (stage['name'], rel))
    return sorted(out)


def download(stage):
    """(url, file name, sha256) of a stage that downloads an archive (opus)."""
    text = commands(stage)
    m = re.search(r'curl\s+[^\n]*?-o\s+(\S+)\s+(https://\S+)', text)
    if not m:
        return None
    h = re.search(r'\b([0-9a-f]{64})\b', text)
    return m.group(2), m.group(1), h.group(1) if h else None


# ---------------------------------------------------------------- fetching

def fetch_commit(url, commit, dest, cone=None):
    os.makedirs(dest, exist_ok=True)
    run(['git', 'init', '-q'], dest)
    run(['git', 'remote', 'add', 'origin', url], dest)
    if cone:
        run(['git', 'sparse-checkout', 'set', '--cone'] + cone, dest)
    run(['git', 'fetch', '-q', '--depth=1'] + (['--filter=blob:none'] if cone else []) +
        ['origin', commit], dest)
    run(['git', '-c', 'advice.detachedHead=false', 'checkout', '-q', 'FETCH_HEAD'], dest)
    got = run(['git', 'rev-parse', 'HEAD'], dest, capture=True)
    if got != commit:
        die('%s: expected %s, got %s' % (url, commit, got))


def submodule_url(super_dir, super_url, path):
    rel = path
    cfg = os.path.join(super_dir, '.gitmodules')
    if not os.path.exists(cfg):
        return None
    out = subprocess.run(['git', 'config', '-f', cfg, '--get-regexp', r'^submodule\..*\.path$'],
                         capture_output=True, text=True).stdout
    for line in out.splitlines():
        key, p = line.split(' ', 1)
        if p == rel:
            name = key[len('submodule.'):-len('.path')]
            url = subprocess.run(['git', 'config', '-f', cfg, 'submodule.%s.url' % name],
                                 capture_output=True, text=True).stdout.strip()
            if url.startswith('../') or url.startswith('./'):
                base = super_url.rstrip('/')
                if base.endswith('.git'):
                    base = base[:-4]
                parts = base.split('/')
                for seg in url.split('/'):
                    if seg == '..':
                        parts.pop()
                    elif seg != '.':
                        parts.append(seg)
                url = '/'.join(parts)
            return url
    return None


def fetch_stage(stage, dest):
    """Materialise the stage's sources in dest. Returns the commit time or None."""
    src = stage.get('sources') or {}
    if src.get('url') and src.get('commit'):
        fetch_commit(src['url'], src['commit'], dest, sparse_cone(stage))
        repos = {'': (dest, src['url'])}
        for sub in sorted(initialized_submodules(stage), key=lambda s: s['path']):
            parent = max((p for p in repos if p == '' or sub['path'].startswith(p + '/')), key=len)
            pdir, purl = repos[parent]
            rel = sub['path'][len(parent) + 1:] if parent else sub['path']
            url = submodule_url(pdir, purl, rel)
            if not url:
                die('%s: no URL for submodule %s' % (stage['name'], sub['path']))
            sdest = os.path.join(dest, sub['path'])
            shutil.rmtree(sdest, ignore_errors=True)
            fetch_commit(url, sub['commit'], sdest)
            repos[sub['path']] = (sdest, url)
        return int(run(['git', 'log', '-1', '--format=%ct'], dest, capture=True))
    dl = download(stage)
    if dl:
        url, name, want = dl
        os.makedirs(dest, exist_ok=True)
        path = os.path.join(dest, name)
        urllib.request.urlretrieve(url, path)
        if want and sha256_file(path) != want:
            die('%s: %s does not match the sha256 in the commands' % (stage['name'], url))
        with tarfile.open(path) as t:
            top = os.path.commonpath(t.getnames())
            t.extractall(dest, filter='data')
        # prepare.py extracts with --strip-components=1 and deletes the archive;
        # keep the archive itself, it is what the stage verified.
        if top and os.path.isdir(os.path.join(dest, top)):
            for n in os.listdir(os.path.join(dest, top)):
                shutil.move(os.path.join(dest, top, n), os.path.join(dest, n))
            os.rmdir(os.path.join(dest, top))
        return None
    if stage['name'] == 'tdesktop_rust':
        return None   # generated, see rust_crate()
    die('%s: no recorded revision and no download in the commands' % stage['name'])


# ---------------------------------------------------------------- rust

RUST_DEPS = ('tlottie', 'wallet-engine', 'tinyasr', 'tinylid', 'tmath', 'tmarkdown')


def rust_crate(stage, by_name, libs, build_dir):
    """Recreate the generated umbrella crate and vendor every locked crate."""
    text = commands(stage).replace('\r', '')
    crate = os.path.join(libs, 'tdesktop_rust')
    os.makedirs(os.path.join(crate, 'src'), exist_ok=True)
    lines = re.findall(r'echo (.+?);>>? src\\+lib\.rs', text)
    if not lines:
        die('tdesktop_rust: lib.rs lines not found in the commands')
    with open(os.path.join(crate, 'src', 'lib.rs'), 'w', newline='\n') as f:
        f.write(''.join(l + ';\n' for l in lines))
    for n in ('Cargo.toml', 'Cargo.lock'):
        shutil.copy2(os.path.join(libs, 'patches', 'tdesktop_rust', n), crate)
    # Checkouts the crate points at, patched as their own stages patch them.
    for dep in RUST_DEPS:
        d = os.path.join(libs, dep)
        if not os.path.isdir(d):
            fetch_stage(by_name[dep], d)
        for p in applied_patches(by_name[dep]):
            run(['git', 'apply', os.path.join(libs, 'patches', p)], d)
    bindgen = os.path.join(libs, 'wallet-engine', 'bindgen', 'cpp', 'bindgen', 'Cargo.toml')
    vend = ['cargo', 'vendor', '--locked', '--versioned-dirs', '--quiet']
    if os.path.exists(bindgen):
        vend += ['--sync', bindgen]
    vend.append(os.path.join(build_dir, 'vendor'))
    env = dict(GIT_ENV, CARGO_NET_GIT_FETCH_WITH_CLI='true')
    config = run(vend, crate, env=env, capture=True)
    with open(os.path.join(build_dir, 'vendor-config.toml'), 'w', newline='\n') as f:
        f.write(config.replace(build_dir.replace('\\', '/') + '/', '') + '\n')
    shutil.copytree(crate, os.path.join(build_dir, 'tdesktop_rust'))
    tc = re.search(r'RUSTUP_TOOLCHAIN=([0-9.]+)', text)
    if tc:
        name = 'rust-src-%s.tar.xz' % tc.group(1)
        url = 'https://static.rust-lang.org/dist/' + name
        path = os.path.join(build_dir, name)
        urllib.request.urlretrieve(url, path)
        with urllib.request.urlopen(url + '.sha256', timeout=60) as r:
            want = r.read().decode().split()[0]
        if sha256_file(path) != want:
            die('rust-src checksum mismatch')
    return tc.group(1) if tc else None


# ---------------------------------------------------------------- licences

def classify(text):
    found = []
    for spdx, pats in SIGNATURES:
        if all(re.search(p, text, re.I | re.M) for p in pats):
            if spdx == 'BSD-2-Clause' and 'BSD-3-Clause' in found:
                continue
            if spdx == 'LicenseRef-public-domain' and found:
                continue
            found.append(spdx)
    return found


def license_files(root, subdirs=('',)):
    out = []
    for sub in subdirs:
        base = os.path.join(root, sub)
        if not os.path.isdir(base):
            continue
        for n in sorted(os.listdir(base)):
            p = os.path.join(base, n)
            if os.path.isfile(p) and LICENSE_NAME.match(n):
                out.append(p)
            elif os.path.isdir(p) and n in LICENSE_DIRS:
                out += sorted(os.path.join(p, f) for f in os.listdir(p) if os.path.isfile(os.path.join(p, f)))
    return out


def read_text(path):
    with open(path, 'rb') as f:
        data = f.read(512 * 1024)
    return data.decode('utf-8', 'replace')


def spdx_ids(expr):
    expr = (expr or '').replace('/', ' OR ')
    words = re.split(r'[\s()]+', expr)
    ids, skip = [], False
    for w in words:
        if not w:
            continue
        if w in ('OR', 'AND'):
            continue
        if w == 'WITH':
            skip = True
            continue
        if skip:
            skip = False
            continue
        ids.append(w)
    return ids


def spdx_ok(expr, allow):
    """Evaluates an SPDX expression: OR needs one allowed side, AND both;
    an exception (WITH) only adds permissions. 'A/B' is the old OR."""
    toks = re.findall(r'\(|\)|[^\s()]+', (expr or '').replace('/', ' OR '))
    pos = [0]

    def peek():
        return toks[pos[0]] if pos[0] < len(toks) else None

    def atom():
        t = peek()
        pos[0] += 1
        if t == '(':
            v = disj()
            pos[0] += 1   # ')'
        else:
            v = t is not None and allowed(t, allow)
        if peek() == 'WITH':
            pos[0] += 2
        return v

    def conj():
        v = atom()
        while peek() == 'AND':
            pos[0] += 1
            v = atom() and v
        return v

    def disj():
        v = conj()
        while peek() == 'OR':
            pos[0] += 1
            v = conj() or v
        return v

    return bool(toks) and disj()


def allowed(spdx, allow):
    base = re.sub(r'-(only|or-later)$', '', spdx.rstrip('+'))
    return spdx in allow or base in allow


def crate_licenses(vendor):
    out = []
    if not os.path.isdir(vendor):
        return out
    try:
        import tomllib
    except ImportError:   # Python < 3.11
        tomllib = None
    for n in sorted(os.listdir(vendor)):
        d = os.path.join(vendor, n)
        toml = os.path.join(d, 'Cargo.toml')
        if not os.path.isfile(toml):
            continue
        expr, lfile = None, None
        if tomllib:
            with open(toml, 'rb') as f:
                pkg = tomllib.load(f).get('package', {})
            expr, lfile = pkg.get('license'), pkg.get('license-file')
        else:
            m = re.search(r'^license\s*=\s*"([^"]+)"', read_text(toml), re.M)
            expr = m.group(1) if m else None
        files = license_files(d)
        if lfile and os.path.isfile(os.path.join(d, lfile)):
            files.append(os.path.join(d, lfile))
        out.append({'crate': n, 'license': expr, 'files': sorted(set(files))})
    return out


def fetch_file(url, commit, path, dest):
    d = dest + '.git-tmp'
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    run(['git', 'init', '-q'], d)
    run(['git', 'fetch', '-q', '--depth=1', '--filter=blob:none', url, commit], d)
    data = subprocess.run(['git', 'show', '%s:%s' % (commit, path)], cwd=d, env=GIT_ENV,
                          capture_output=True, check=True).stdout
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    with open(dest, 'wb') as f:
        f.write(data)


def evaluate(stage, policy, src_root, subdirs, build_dir, extra_files=()):
    """The licence report of one stage, with errors and warnings."""
    allow = set(policy['allow'])
    entry = policy['stages'].get(stage['name'])
    rep = {'stage': stage['name'], 'package_id': stage['package_id'],
           'sources': {k: v for k, v in (stage.get('sources') or {}).items() if k != 'submodules'},
           'errors': [], 'warnings': [], 'files': [], 'detected': [], 'crates': []}
    files = license_files(src_root, subdirs) + list(extra_files)
    for rel in (entry or {}).get('license_files', []):   # licence text kept elsewhere, e.g. a header
        p = os.path.join(src_root, rel)
        if not os.path.isfile(p):
            rep['errors'].append('policy license_files: %s not found' % rel)
        elif p not in files:
            files.append(p)
    for p in files:
        ids = classify(read_text(p))
        rel = os.path.relpath(p, build_dir if p.startswith(build_dir + os.sep) else src_root)
        rep['files'].append({'path': rel.replace('\\', '/'),
                             'sha256': sha256_file(p), 'detected': ids})
        rep['detected'] += [i for i in ids if i not in rep['detected']]
    if entry is None:
        rep['errors'].append('not in the licence policy')
        return rep, files
    rep['declared'] = entry['license']
    rep['package_only'] = list(entry.get('package_only', []))
    rep['note'] = entry.get('note', '')
    rep['evidence'] = list(entry.get('evidence', []))
    # Open review items do not fail the bundle, but store.py finalize will not
    # publish while any remains: a maintainer clears them in the policy.
    rep['reviews'] = [entry['review']] if entry.get('review') else []
    bad = [i for i in spdx_ids(entry['license']) if not allowed(i, allow)]
    if bad:
        rep['errors'].append('declared licence not allowed: ' + ', '.join(bad))
    bad = [i for i in rep['package_only'] if not allowed(i, allow)]
    if bad:
        rep['errors'].append('package_only licence not allowed: ' + ', '.join(bad))
    if not files and not entry.get('no_license_file'):
        rep['errors'].append('no licence file found and no reason recorded (no_license_file)')
    declared = {re.sub(r'-(only|or-later)$', '', i) for i in spdx_ids(entry['license'])}
    known = set(entry.get('also_present', [])) | set(rep['package_only'])
    extra = [i for i in rep['detected'] if i not in declared and i not in known]
    if extra:
        rep['warnings'].append('detected but not declared: ' + ', '.join(extra))
    for c in crate_licenses(os.path.join(build_dir, 'vendor')):
        ok = spdx_ok(c['license'], allow)
        c['ok'] = ok
        if not ok:
            rep['errors'].append('crate %s: licence %r not allowed' % (c['crate'], c['license']))
        rep['crates'].append({'crate': c['crate'], 'license': c['license'], 'ok': ok,
                              'files': [os.path.relpath(p, build_dir).replace('\\', '/') for p in c['files']]})
        files += c['files']
    return rep, files


def write_notices(path, stage, rep, files, roots):
    seen = {}
    with open(path, 'w', encoding='utf-8', newline='\n') as out:
        src = rep['sources']
        out.write('=' * 78 + '\n%s\n' % stage['name'])
        if src.get('url'):
            out.write('Source: %s @ %s\n' % (src['url'], src.get('commit')))
        out.write('Licence: %s\n' % rep.get('declared', 'UNKNOWN'))
        if rep.get('package_only'):
            out.write('Also in the package, not compiled in: %s\n' % ', '.join(rep['package_only']))
        if rep.get('note'):
            out.write('Note: %s\n' % rep['note'])
        for e in rep.get('evidence', []):
            out.write('Evidence (%s, %s): %s <%s>\n' % (e['kind'], e['scope'], e['finding'], e['url']))
        out.write('=' * 78 + '\n')
        for p in files:
            h = sha256_file(p)
            rel = p
            for r in roots:
                if p.startswith(r + os.sep):
                    rel = os.path.relpath(p, r)
                    break
            rel = rel.replace('\\', '/')
            if h in seen:
                out.write('\n--- %s: same text as %s\n' % (rel, seen[h]))
                continue
            seen[h] = rel
            out.write('\n--- %s\n\n' % rel)
            out.write(read_text(p).rstrip() + '\n')


# ---------------------------------------------------------------- bundle

def build_txt(stage, extra):
    src = stage.get('sources') or {}
    lines = ['Stage: %s (%s/%s)' % (stage['name'], stage['location'], stage.get('group', '')),
             'Version: %s' % stage.get('version'),
             'Cache key (prepare.py): %s' % stage['cache_key'],
             'Package ID: %s' % stage['package_id'],
             'Built for mode: %s' % stage.get('mode')]
    if src.get('url'):
        lines += ['Repository: %s' % src['url'], 'Commit: %s' % src['commit']]
        for s in initialized_submodules(stage):
            lines.append('Submodule: %s @ %s' % (s['path'], s['commit']))
    lines += extra
    lines += ['', 'The sources in this archive are as fetched: the commands below apply',
              'the patches in _build/patches (from desktop-app/patches, see the patches',
              'stage) exactly as prepare.py did. Files here have the line ends of the',
              'repositories; the Windows build checked them out with core.autocrlf=true.',
              'Build root: C:\\TBuild, run from',
              'C:\\TBuild\\Libraries\\win64 by tdesktop\'s Telegram\\build\\prepare\\win.bat.',
              '', 'depends:']
    for d in stage.get('depends') or []:
        if isinstance(d, dict):
            lines.append('  ' + d['pattern'])
            lines += ['    %s  %s' % (f['sha256'], f['path']) for f in d.get('files') or []]
        else:
            lines.append('  ' + d)
    lines += ['', 'Commands (prepare.py, %s):' % stage.get('mode'), commands(stage)]
    return '\n'.join(lines).rstrip() + '\n'


def make_tar(work, names, out, mtime):
    level = os.environ.get('SOURCES_ZSTD_LEVEL', '12')
    tar = ['tar', '--sort=name', '--mtime=@%d' % mtime, '--owner=0', '--group=0',
           '--numeric-owner', '--format=posix', '--exclude=.git',
           '--pax-option=exthdr.name=%d/PaxHeaders/%f,delete=atime,delete=ctime',
           '-C', work, '-cf', '-'] + names
    with open(out, 'wb') as f:
        t = subprocess.Popen(tar, stdout=subprocess.PIPE)
        z = subprocess.run(['zstd', '-q', '-T0', '-' + level, '--long=27', '-c'], stdin=t.stdout, stdout=f)
        t.stdout.close()
        if t.wait() or z.returncode:
            die('archiving %s failed' % out)


def license_from(entry):
    """The policy's license_from: one {url, commit, path, reason} or a list."""
    lf = (entry or {}).get('license_from') or []
    return [lf] if isinstance(lf, dict) else list(lf)


EVIDENCE_KINDS = ('explicit', 'inferred', 'provenance', 'build')
EVIDENCE_SCOPES = ('source', 'package', 'binary')


def bundle_stage(stage, by_name, policy, work, out_dir):
    name, id12 = stage['name'], stage['package_id'][:12]
    root = os.path.join(work, '%s-%s' % (name, id12))
    shutil.rmtree(root, ignore_errors=True)
    libs = os.path.join(work, 'Libraries')   # shared checkouts, for patches and rust
    os.makedirs(libs, exist_ok=True)
    patches = os.path.join(libs, 'patches')
    if not os.path.isdir(patches) and 'patches' in by_name:
        fetch_stage(by_name['patches'], patches)
    path = (stage.get('sources') or {}).get('path') or name
    src_dir = os.path.join(root, path)
    build_dir = os.path.join(root, '_build')
    os.makedirs(build_dir)
    extra, extra_files = [], []
    # Licence texts kept elsewhere: published after the pinned revision, or
    # in the project the stage's code comes from.
    for lf in license_from(policy['stages'].get(name)):
        dst = os.path.join(build_dir, 'license-from-upstream', os.path.basename(lf['path']))
        fetch_file(lf['url'], lf['commit'], lf['path'], dst)
        extra_files.append(dst)
        extra.append('Licence text: _build/license-from-upstream/%s, from %s @ %s: %s'
                     % (os.path.basename(lf['path']), lf['url'], lf['commit'], lf.get('reason', '')))
    if name == 'tdesktop_rust':
        tc = rust_crate(stage, by_name, libs, build_dir)
        extra += ['Generated crate: _build/tdesktop_rust (Cargo.toml and Cargo.lock from patches/tdesktop_rust)',
                  'Vendored crates: _build/vendor (cargo vendor --locked; _build/vendor-config.toml)',
                  'Path dependencies: the source archives of %s' % ', '.join(RUST_DEPS),
                  'Rust toolchain: %s; std is compiled with -Z build-std from _build/rust-src-%s.tar.xz' % (tc, tc)]
        mtime = DEFAULT_MTIME
        src_root, subdirs = os.path.join(build_dir, 'tdesktop_rust'), ('',)
        names = ['_build']
    else:
        mtime = fetch_stage(stage, src_dir) or DEFAULT_MTIME
        subdirs = [''] + [s['path'] for s in initialized_submodules(stage)]
        src_root = src_dir
        names = [path, '_build']
        dl = download(stage)
        if dl:   # the verified archive is the source; the extracted copy is for the scan
            names = [os.path.join(path, dl[1]), '_build']
            extra.append('Downloaded: %s (sha256 %s), kept as %s/%s' % (dl[0], dl[2], path, dl[1]))
    if os.path.isdir(patches):
        for rel in named_patch_files(stage, patches):
            dst = os.path.join(build_dir, 'patches', rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(os.path.join(patches, rel), dst)
    with open(os.path.join(build_dir, 'BUILD.txt'), 'w', encoding='utf-8', newline='\n') as f:
        f.write(build_txt(stage, extra))

    rep, files = evaluate(stage, policy, src_root, subdirs, build_dir, extra_files)
    base = os.path.join(out_dir, '%s-%s' % (name, id12))
    write_notices(base + '-NOTICES.txt', stage, rep, files, [src_root, build_dir])
    make_tar(root, names, base + '-src.tar.zst', mtime)
    arc = base + '-src.tar.zst'
    rep['archive'] = {'name': os.path.basename(arc), 'size': os.path.getsize(arc), 'sha256': sha256_file(arc)}
    if rep['archive']['size'] > SPLIT:   # release assets must stay under 2 GiB
        rep['archive']['parts'] = split(arc)
    with open(base + '-licenses.json', 'w', encoding='utf-8') as f:
        json.dump(rep, f, indent=1)
    shutil.rmtree(root, ignore_errors=True)
    return rep


def check_policy(manifest, policy):
    """Policy-only problems: stages missing, licences outside the allowlist."""
    allow = set(policy['allow'])
    errs = []
    for s in manifest['stages']:
        e = policy['stages'].get(s['name'])
        if e is None:
            errs.append('%s: not in the licence policy' % s['name'])
            continue
        bad = [i for i in spdx_ids(e['license']) + list(e.get('package_only', [])) if not allowed(i, allow)]
        if bad:
            errs.append('%s: declared licence not allowed: %s' % (s['name'], ', '.join(bad)))
        for lf in license_from(e):
            if not all(lf.get(k) for k in ('url', 'commit', 'path')):
                errs.append('%s: license_from needs url, commit and path' % s['name'])
        for ev in e.get('evidence', []):
            if ev.get('kind') not in EVIDENCE_KINDS or ev.get('scope') not in EVIDENCE_SCOPES \
                    or not ev.get('url') or not ev.get('finding'):
                errs.append('%s: evidence needs url, finding, kind (%s) and scope (%s)'
                            % (s['name'], '/'.join(EVIDENCE_KINDS), '/'.join(EVIDENCE_SCOPES)))
    names = {s['name'] for s in manifest['stages']}
    for n in policy['stages']:
        if n not in names:
            errs.append('%s: in the policy but not in the manifest (stale entry?)' % n)
    return errs


def cmd_bundle(a):
    m, policy = load(a.manifest), load(a.policy)
    by_name = {s['name']: s for s in m['stages']}
    todo = a.stages or [s['name'] for s in m['stages']]
    unknown = [n for n in todo if n not in by_name]
    if unknown:
        die('unknown stages: ' + ', '.join(unknown))
    os.makedirs(a.out, exist_ok=True)
    failed = 0
    for n in todo:
        rep = bundle_stage(by_name[n], by_name, policy, os.path.abspath(a.work), a.out)
        status = 'FAIL' if rep['errors'] else 'ok'
        print('%-18s %-4s %8.1f MiB  %s%s' % (n, status, rep['archive']['size'] / 1048576,
                                            rep.get('declared', '?'),
                                            ''.join('\n    error: ' + e for e in rep['errors']) +
                                            ''.join('\n    warning: ' + w for w in rep['warnings']) +
                                            ''.join('\n    review: ' + w for w in rep.get('reviews', []))))
        failed += bool(rep['errors'])
    if failed:
        die('%d stage(s) failed the licence check' % failed)


def cmd_notices(a):
    m = load(a.manifest)
    with open(a.out, 'w', encoding='utf-8', newline='\n') as out:
        out.write('Third-party notices for the tdesktop Windows x64 dependency packages\n'
                  'Profile: %s / %s, tdesktop %s\n\n' % (m.get('profile'), m.get('mode'),
                                                       (m.get('tdesktop') or {}).get('commit', '')))
        out.write('Each stage\'s complete corresponding source is published as\n'
                  '<stage>-<id12>-src.tar.zst next to its package. See LICENSES.md.\n\n')
        for s in m['stages']:
            p = os.path.join(a.dir, '%s-%s-NOTICES.txt' % (s['name'], s['package_id'][:12]))
            if not os.path.exists(p):
                die('missing ' + p)
            with open(p, encoding='utf-8') as f:
                out.write(f.read() + '\n')


def cmd_check(a):
    errs = check_policy(load(a.manifest), load(a.policy))
    for e in errs:
        print('error: ' + e)
    if errs:
        die('%d policy error(s)' % len(errs))
    print('sources: policy covers every stage')


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    b = sub.add_parser('bundle')
    b.add_argument('--manifest', required=True); b.add_argument('--policy', required=True)
    b.add_argument('--work', required=True); b.add_argument('--out', required=True)
    b.add_argument('--stages', nargs='*')
    n = sub.add_parser('notices')
    n.add_argument('--manifest', required=True); n.add_argument('--dir', required=True)
    n.add_argument('--out', required=True)
    c = sub.add_parser('check')
    c.add_argument('--manifest', required=True); c.add_argument('--policy', required=True)
    a = ap.parse_args()
    {'bundle': cmd_bundle, 'notices': cmd_notices, 'check': cmd_check}[a.cmd](a)


if __name__ == '__main__':
    main()
