#!/usr/bin/env python3
"""The package store: GitHub Releases of this repository.

  pkg/<stage>/<id12>              one stage package (archive or parts + fragment)
  win64/<profile>/<mode>/<sha12>  one profile (manifest.json)

Phase 1 creates drafts only. Listing and downloading drafts needs a token
with push access (contents: write), so only the ubuntu jobs that run no
upstream code use this script.

  store.py index --out store.json
  store.py fetch --store store.json --plan plan.json --stages S... --out DIR [--fragments-only]
  store.py publish --store store.json --dir DIR
  store.py profile --store store.json --tag TAG --title T --notes FILE --files F...

Uses GITHUB_TOKEN (or GH_TOKEN), GITHUB_REPOSITORY and GITHUB_API_URL.
"""
import argparse
import glob
import hashlib
import http.client
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

API = os.environ.get('GITHUB_API_URL', 'https://api.github.com').rstrip('/')
REPO = os.environ.get('GITHUB_REPOSITORY', '')
TOKEN = os.environ.get('GITHUB_TOKEN') or os.environ.get('GH_TOKEN') or ''
PREFIXES = ('pkg/', 'win64/')


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def request(method, url, data=None, headers=None, ok=(200, 201, 204), retries=4):
    hdrs = {'Authorization': 'Bearer ' + TOKEN, 'Accept': 'application/vnd.github+json',
            'X-GitHub-Api-Version': '2022-11-28', 'User-Agent': 'tdesktop-prebuilt-deps-store'}
    hdrs.update(headers or {})
    body = json.dumps(data).encode() if isinstance(data, (dict, list)) else data
    if isinstance(data, (dict, list)):
        hdrs['Content-Type'] = 'application/json'
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, data=body, method=method, headers=hdrs)
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                raw = r.read()
                return r.status, (json.loads(raw) if raw and 'json' in r.headers.get('Content-Type', '') else raw)
        except urllib.error.HTTPError as e:
            if e.code in ok:
                return e.code, None
            if e.code >= 500 and attempt < retries:
                time.sleep(5 * (attempt + 1))
                continue
            raise SystemExit('store: %s %s -> %d %s' % (method, url, e.code, e.read()[:500]))
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            if attempt < retries:
                time.sleep(5 * (attempt + 1))
                continue
            raise SystemExit('store: %s %s failed: %s' % (method, url, e))


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 22), b''):
            h.update(chunk)
    return h.hexdigest()


def list_releases():
    out, page = [], 1
    while True:
        _, data = request('GET', '%s/repos/%s/releases?per_page=100&page=%d' % (API, REPO, page))
        if not data:
            break
        out.extend(data)
        page += 1
    return out


def is_complete(tag, assets):
    """A store release is complete once its fragment is uploaded: publish
    uploads the archive parts first and the fragment last, and a fetch checks
    the parts against the fragment."""
    if not tag.startswith('pkg/'):
        return True
    _, stage, id12 = tag.split('/', 2)
    return any(x['name'] == '%s-%s.json' % (stage, id12) for x in assets)


def cmd_index(a):
    rels = []
    for r in list_releases():
        if not r['tag_name'].startswith(PREFIXES):
            continue
        assets = [{'name': x['name'], 'id': x['id'], 'size': x['size']} for x in r['assets']
                  if x.get('state', 'uploaded') == 'uploaded']
        rels.append({'tag': r['tag_name'], 'id': r['id'], 'draft': r['draft'],
                     'prerelease': r['prerelease'], 'name': r['name'],
                     'complete': is_complete(r['tag_name'], assets), 'assets': assets})
    with open(a.out, 'w', encoding='utf-8') as f:
        json.dump({'repository': REPO, 'releases': rels}, f, indent=1)
    print('store: %d releases indexed' % len(rels))


def download_asset(asset_id, dest):
    url = '%s/repos/%s/releases/assets/%d' % (API, REPO, asset_id)
    opener = urllib.request.build_opener(NoRedirect)
    req = urllib.request.Request(url, headers={
        'Authorization': 'Bearer ' + TOKEN, 'Accept': 'application/octet-stream',
        'User-Agent': 'tdesktop-prebuilt-deps-store'})
    for attempt in range(5):
        try:
            try:
                resp = opener.open(req, timeout=120)
            except urllib.error.HTTPError as e:
                if e.code not in (301, 302, 307):
                    raise
                # Signed storage URL: must be fetched without our Authorization header.
                resp = urllib.request.urlopen(urllib.request.Request(
                    e.headers['Location'], headers={'User-Agent': 'tdesktop-prebuilt-deps-store'}), timeout=600)
            with resp, open(dest + '.part', 'wb') as f:
                while True:
                    chunk = resp.read(1 << 22)
                    if not chunk:
                        break
                    f.write(chunk)
            os.replace(dest + '.part', dest)
            return
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            if attempt == 4:
                raise SystemExit('store: download of asset %d failed: %s' % (asset_id, e))
            time.sleep(10 * (attempt + 1))


def cmd_fetch(a):
    with open(a.store, encoding='utf-8') as f:
        store = {r['tag']: r for r in json.load(f)['releases']}
    with open(a.plan, encoding='utf-8') as f:
        plan = {s['name']: s for s in json.load(f)['stages']}
    os.makedirs(a.out, exist_ok=True)
    for s in a.stages:
        tag = plan[s]['tag']
        rel = store.get(tag)
        if not rel:
            raise SystemExit('store: %s is not in the store' % tag)
        for asset in rel['assets']:
            if a.fragments_only and not asset['name'].endswith('.json'):
                continue
            dest = os.path.join(a.out, asset['name'])
            download_asset(asset['id'], dest)
            if os.path.getsize(dest) != asset['size']:
                raise SystemExit('store: size mismatch for %s' % asset['name'])
        print('store: fetched %s' % tag, flush=True)


def cmd_fetch_profile(a):
    """Profile manifest plus every package asset it lists, checked against the
    manifest (validation installs from this directory with -Offline)."""
    with open(a.store, encoding='utf-8') as f:
        store = {r['tag']: r for r in json.load(f)['releases']}
    prof = store.get(a.tag)
    if not prof:
        raise SystemExit('store: profile %s is not in the store' % a.tag)
    os.makedirs(a.out, exist_ok=True)
    for asset in prof['assets']:
        if asset['name'] in ('manifest.json', 'manifest.json.sha256'):
            download_asset(asset['id'], os.path.join(a.out, asset['name']))
    mpath = os.path.join(a.out, 'manifest.json')
    with open(mpath + '.sha256', encoding='utf-8') as f:
        want = f.read().split()[0].lower()
    if sha256_file(mpath) != want:
        raise SystemExit('store: manifest.json does not match its .sha256')
    with open(mpath, encoding='utf-8') as f:
        manifest = json.load(f)
    if a.manifest_only:
        return
    for st in manifest['stages']:
        rel = store.get(st['tag'])
        if not rel:
            raise SystemExit('store: %s is not in the store' % st['tag'])
        by_name = {x['name']: x for x in rel['assets']}
        for asset in st['assets']:
            src = by_name.get(asset['name'])
            if not src:
                raise SystemExit('store: %s has no asset %s' % (st['tag'], asset['name']))
            dest = os.path.join(a.out, asset['name'])
            download_asset(src['id'], dest)
            if os.path.getsize(dest) != asset['size'] or sha256_file(dest) != asset['sha256']:
                raise SystemExit('store: %s does not match the manifest' % asset['name'])
        print('store: fetched %s' % st['tag'], flush=True)


def upload_asset(release_id, path, name=None):
    name = name or os.path.basename(path)
    size = os.path.getsize(path)
    target = urllib.parse.urlparse(API.replace('://api.', '://uploads.', 1))
    url = '/repos/%s/releases/%d/assets?name=%s' % (REPO, release_id, urllib.parse.quote(name))
    if target.path and target.path != '/':
        url = target.path.rstrip('/') + url
    for attempt in range(5):
        conn = http.client.HTTPSConnection(target.netloc, timeout=600)
        try:
            conn.putrequest('POST', url)
            for k, v in (('Authorization', 'Bearer ' + TOKEN), ('Accept', 'application/vnd.github+json'),
                         ('Content-Type', 'application/octet-stream'), ('Content-Length', str(size)),
                         ('User-Agent', 'tdesktop-prebuilt-deps-store')):
                conn.putheader(k, v)
            conn.endheaders()
            with open(path, 'rb') as f:
                while True:
                    chunk = f.read(1 << 22)
                    if not chunk:
                        break
                    conn.send(chunk)
            resp = conn.getresponse()
            body = resp.read()
            if resp.status == 201:
                return json.loads(body)
            if resp.status < 500 and resp.status != 422:
                raise SystemExit('store: upload of %s -> %d %s' % (name, resp.status, body[:300]))
            if resp.status == 422:
                # A failed earlier attempt can leave an asset with this name behind.
                _, rel = request('GET', '%s/repos/%s/releases/%d' % (API, REPO, release_id))
                for x in rel['assets']:
                    if x['name'] == name:
                        request('DELETE', '%s/repos/%s/releases/assets/%d' % (API, REPO, x['id']))
        except (OSError, http.client.HTTPException) as e:
            if attempt == 4:
                raise SystemExit('store: upload of %s failed: %s' % (name, e))
        finally:
            conn.close()
        time.sleep(10 * (attempt + 1))
    raise SystemExit('store: upload of %s failed' % name)


def create_draft(tag, title, notes):
    _, rel = request('POST', '%s/repos/%s/releases' % (API, REPO), {
        'tag_name': tag, 'name': title, 'body': notes, 'draft': True, 'prerelease': True})
    return rel


DRAFT_PKG_NOTE = 'Draft package: published once a profile using it passes validation.'
PKG_NOTE = 'Install with installer/Install-TDesktopDeps.ps1 from a profile release rather than by hand.'


def stage_notes(frag):
    src = frag.get('sources') or {}
    rev = ('%s @ %s' % (src.get('url'), src.get('commit'))) if src.get('commit') else 'see manifest fragment'
    return '\n'.join([
        'Stage `%s` of upstream prepare.py, mode `%s`.' % (frag['name'], frag['mode']),
        '',
        '- cache key: `%s`' % frag['cache_key'],
        '- package id: `%s`' % frag['package_id'],
        '- source: %s' % rev,
        '- MSVC %s, SDK %s' % (frag['toolchain'].get('vc_tools_version'), frag['toolchain'].get('windows_sdk')),
        '- built by run %s' % frag['built'].get('run_id'),
        '',
        'Unpack into `C:\\TBuild\\Libraries\\win64`. ' + DRAFT_PKG_NOTE,
    ])


def cmd_publish(a):
    with open(a.store, encoding='utf-8') as f:
        rels = {r['tag']: r for r in json.load(f)['releases']}
    frags = sorted(glob.glob(os.path.join(a.dir, '**', '*.json'), recursive=True))
    created = skipped = 0
    for fp in frags:
        with open(fp, encoding='utf-8') as f:
            frag = json.load(f)
        if frag.get('schema') != 1 or 'tag' not in frag:
            continue
        old = rels.get(frag['tag'])
        if old and old.get('complete', True):
            skipped += 1
            print('store: %s exists, not replaced' % frag['tag'])
            continue
        if old:
            # Left behind by an interrupted upload: replace it.
            request('DELETE', '%s/repos/%s/releases/%d' % (API, REPO, old['id']), ok=(204, 404))
            print('store: %s was incomplete, replacing it' % frag['tag'])
        rel = create_draft(frag['tag'], '%s %s' % (frag['name'], frag['package_id'][:12]), stage_notes(frag))
        folder = os.path.dirname(fp)
        for asset in frag['assets']:
            upload_asset(rel['id'], os.path.join(folder, asset['name']))
        upload_asset(rel['id'], fp)
        created += 1
        print('store: drafted %s' % frag['tag'], flush=True)
    print('store: %d drafted, %d already stored' % (created, skipped))


def cmd_finalize(a):
    """Publishes a validated profile: first every store release its manifest
    lists (still prereleases, so none becomes 'latest'), then the profile
    release itself, marked latest. Uses the live release list, not an index."""
    live = {r['tag_name']: r for r in list_releases()}
    prof = live.get(a.tag)
    if not prof:
        raise SystemExit('store: profile %s does not exist' % a.tag)
    asset = next((x for x in prof['assets'] if x['name'] == 'manifest.json'), None)
    if not asset:
        raise SystemExit('store: %s has no manifest.json' % a.tag)
    os.makedirs(a.work, exist_ok=True)
    mpath = os.path.join(a.work, 'manifest.json')
    download_asset(asset['id'], mpath)
    with open(mpath, encoding='utf-8') as f:
        manifest = json.load(f)
    bad = licence_gate(live, manifest, a.work)
    if bad:
        raise SystemExit('store: not publishing %s, licence compliance (PLAN B3) is incomplete:\n  %s'
                         % (a.tag, '\n  '.join(bad)))
    published = 0
    for st in manifest['stages']:
        rel = live.get(st['tag'])
        if not rel:
            raise SystemExit('store: %s is missing' % st['tag'])
        if rel['draft']:
            body = (rel.get('body') or '').replace(DRAFT_PKG_NOTE, PKG_NOTE).replace(
                'Draft package (Phase 1); not for general use yet.', PKG_NOTE)
            request('PATCH', '%s/repos/%s/releases/%d' % (API, REPO, rel['id']),
                    {'draft': False, 'prerelease': True, 'body': body})
            published += 1
    with open(a.notes, encoding='utf-8') as f:
        notes = f.read()
    if prof['draft'] or a.update_notes:
        request('PATCH', '%s/repos/%s/releases/%d' % (API, REPO, prof['id']),
                {'draft': False, 'prerelease': False, 'make_latest': 'true', 'body': notes})
    print('store: published %d store releases and %s' % (published, a.tag))


def licence_asset(st):
    return '%s-%s-licenses.json' % (st['name'], st['package_id'][:12])


def load_manifest(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def cmd_licence_status(a):
    """Stages whose store release has no licence report yet (the report is
    uploaded after the source archive and notices, so it marks them complete)."""
    live = {r['tag_name']: r for r in list_releases()}
    missing = []
    for st in load_manifest(a.manifest)['stages']:
        rel = live.get(st['tag'])
        names = {x['name'] for x in (rel or {}).get('assets', []) if x.get('state', 'uploaded') == 'uploaded'}
        if licence_asset(st) not in names:
            missing.append(st['name'])
    print('store: %d stage(s) without sources: %s' % (len(missing), ' '.join(missing) or '-'))
    if a.github_output:
        with open(a.github_output, 'a', encoding='utf-8') as f:
            f.write('missing=%s\n' % ' '.join(missing))


def replace_assets(rel, paths):
    """Uploads paths to rel, replacing assets of the same name."""
    have = {x['name']: x for x in rel['assets']}
    for p in paths:
        old = have.get(os.path.basename(p))
        if old:
            request('DELETE', '%s/repos/%s/releases/assets/%d' % (API, REPO, old['id']), ok=(204, 404))
        upload_asset(rel['id'], p)


def cmd_attach_sources(a):
    """Uploads each stage's source archive (or its parts), then its notices,
    then its licence report, which marks the stage's sources complete."""
    live = {r['tag_name']: r for r in list_releases()}
    n = 0
    for st in load_manifest(a.manifest)['stages']:
        base = os.path.join(a.dir, '%s-%s' % (st['name'], st['package_id'][:12]))
        report = base + '-licenses.json'
        if not os.path.exists(report):
            continue
        rel = live.get(st['tag'])
        if not rel:
            raise SystemExit('store: %s is missing' % st['tag'])
        archives = sorted(glob.glob(glob.escape(base) + '-src.tar.zst*'))
        replace_assets(rel, archives + [base + '-NOTICES.txt', report])
        n += 1
        print('store: sources of %s attached' % st['tag'], flush=True)
    print('store: %d stage(s) updated' % n)


def cmd_fetch_licences(a):
    live = {r['tag_name']: r for r in list_releases()}
    os.makedirs(a.out, exist_ok=True)
    for st in load_manifest(a.manifest)['stages']:
        names = {x['name']: x for x in live.get(st['tag'], {}).get('assets', [])}
        for name in (licence_asset(st), licence_asset(st).replace('-licenses.json', '-NOTICES.txt')):
            if name not in names:
                raise SystemExit('store: %s has no %s' % (st['tag'], name))
            download_asset(names[name]['id'], os.path.join(a.out, name))


def cmd_attach(a):
    rel = next((r for r in list_releases() if r['tag_name'] == a.tag), None)
    if not rel:
        raise SystemExit('store: %s does not exist' % a.tag)
    replace_assets(rel, a.files)
    print('store: attached %d file(s) to %s' % (len(a.files), a.tag))


def licence_gate(live, manifest, work):
    """Every stage needs a licence report without errors (PLAN B3)."""
    bad = []
    for st in manifest['stages']:
        rel = live.get(st['tag']) or {}
        asset = next((x for x in rel.get('assets', []) if x['name'] == licence_asset(st)), None)
        if not asset:
            bad.append('%s: no source archive and licence report' % st['name'])
            continue
        path = os.path.join(work, licence_asset(st))
        download_asset(asset['id'], path)
        rep = load_manifest(path)
        if rep.get('errors'):
            bad.append('%s: %s' % (st['name'], '; '.join(rep['errors'])))
        if rep.get('reviews'):
            bad.append('%s: open review: %s' % (st['name'], '; '.join(rep['reviews'])))
    return bad


def cmd_profile(a):
    with open(a.store, encoding='utf-8') as f:
        rels = {r['tag']: r for r in json.load(f)['releases']}
    old = rels.get(a.tag)
    if old:
        if not old['draft']:
            print('store: %s is already published, not replaced' % a.tag)
            sys.exit(3)
        request('DELETE', '%s/repos/%s/releases/%d' % (API, REPO, old['id']), ok=(204, 404))
    with open(a.notes, encoding='utf-8') as f:
        notes = f.read()
    rel = create_draft(a.tag, a.title, notes)
    for p in a.files:
        upload_asset(rel['id'], p)
    print('store: drafted %s' % a.tag)


def main():
    if not TOKEN or not REPO:
        raise SystemExit('store: GITHUB_TOKEN and GITHUB_REPOSITORY are required')
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    i = sub.add_parser('index'); i.add_argument('--out', required=True)
    f = sub.add_parser('fetch'); f.add_argument('--store', required=True); f.add_argument('--plan', required=True)
    f.add_argument('--stages', nargs='+', required=True); f.add_argument('--out', required=True)
    f.add_argument('--fragments-only', action='store_true')
    p = sub.add_parser('publish'); p.add_argument('--store', required=True); p.add_argument('--dir', required=True)
    fp = sub.add_parser('fetch-profile'); fp.add_argument('--store', required=True)
    fp.add_argument('--tag', required=True); fp.add_argument('--out', required=True)
    fz = sub.add_parser('finalize'); fz.add_argument('--tag', required=True)
    fz.add_argument('--notes', required=True); fz.add_argument('--work', default='finalize')
    fz.add_argument('--update-notes', action='store_true')
    r = sub.add_parser('profile'); r.add_argument('--store', required=True); r.add_argument('--tag', required=True)
    r.add_argument('--title', required=True); r.add_argument('--notes', required=True)
    r.add_argument('--files', nargs='+', required=True)
    ls = sub.add_parser('licence-status'); ls.add_argument('--manifest', required=True)
    ls.add_argument('--github-output')
    at = sub.add_parser('attach-sources'); at.add_argument('--manifest', required=True)
    at.add_argument('--dir', required=True)
    fl = sub.add_parser('fetch-licences'); fl.add_argument('--manifest', required=True)
    fl.add_argument('--out', required=True)
    ax = sub.add_parser('attach'); ax.add_argument('--tag', required=True)
    ax.add_argument('--files', nargs='+', required=True)
    fp.add_argument('--manifest-only', action='store_true')
    a = ap.parse_args()
    {'licence-status': cmd_licence_status, 'attach-sources': cmd_attach_sources,
     'fetch-licences': cmd_fetch_licences, 'attach': cmd_attach,
     'index': cmd_index, 'fetch': cmd_fetch, 'publish': cmd_publish, 'profile': cmd_profile,
     'fetch-profile': cmd_fetch_profile, 'finalize': cmd_finalize}[a.cmd](a)


if __name__ == '__main__':
    main()
