#!/usr/bin/env python3
"""Decide which stages to build, from upstream's stage keys and the store.

Inputs:
  --keys       keycalc.py output (stage keys and commands of the pinned prepare.py)
  --graph      graph/win64.json (input edges, job groups)
  --toolchain  toolchain.json from ci/build/Get-Toolchain.ps1
  --store      store index from store.py index (existing pkg/<stage>/<id12> releases)

For every Libraries stage it computes
  package_id = sha256(stage key, input package IDs, tool stage keys, toolchain fingerprint)
and builds the stages whose package is not in the store, plus the stages of
the same job they depend on (a job never builds against a pruned package of
its own group). Inputs from other groups are restored as pruned packages,
from this run's artifacts or from the store.

It also checks graph/win64.json against the commands (see check_graph) and
fails if upstream added, removed or rewired a stage.

Writes plan.json and, with --github-output, job outputs for release.yml.
"""
import argparse
import hashlib
import json
import re
import sys

PKG_FORMAT = 1
FINGERPRINT_FIELDS = ('vc_tools_version', 'windows_sdk', 'cmake', 'python')


class PlanError(Exception):
    pass


def load(path):
    with open(path, encoding='utf-8-sig') as f:
        return json.load(f)


def resolve_graph(graph, qt):
    def sub(s):
        return s.replace('$QT', qt)
    groups = []
    for g in graph['groups']:
        groups.append(dict(g, stages=[sub(s) for s in g['stages']]))
    stages = {}
    for name, info in graph['stages'].items():
        info = dict(info)
        for k in ('inputs', 'extra_outputs', 'ignore_refs', 'extra_tools'):
            info[k] = [sub(x) for x in info.get(k, [])]
        stages[sub(name)] = info
    return groups, stages


REF_PATTERNS = [
    re.compile(r'(?:%LIBS_DIR%|\$LIBS_DIR)[\\/]+([A-Za-z0-9_.\-]+)'),
    re.compile(r'(?:^|[\s"\'=(])(?:\.\.[\\/]+)+([A-Za-z0-9_.\-]*[A-Za-z0-9_\-])', re.M),
]
LOCAL_PATTERN = re.compile(r'%USED_PREFIX%|\$USED_PREFIX|(?:%LIBS_DIR%|\$LIBS_DIR)[\\/]+local\b')


def command_refs(commands, qt):
    text = commands.replace('%QT%', qt).replace('$QT', qt)
    refs = set()
    for pat in REF_PATTERNS:
        for m in pat.finditer(text):
            refs.add(m.group(1))
    if LOCAL_PATTERN.search(text):
        refs.add('local')
    return refs


def check_graph(keys, groups, gstages):
    """Graph and commands must agree; every reference must be a declared input."""
    errors = []
    qt = keys['qt']
    order = [s['name'] for s in keys['stages']]
    by_name = {s['name']: s for s in keys['stages']}
    grouped = {}
    for g in groups:
        for s in g['stages']:
            if s in grouped:
                errors.append('stage %s is in groups %s and %s' % (s, grouped[s], g['name']))
            grouped[s] = g['name']
    for s in order:
        if s not in grouped:
            errors.append('prepare.py stage %s is in no group of graph/win64.json' % s)
    for s in grouped:
        if s not in by_name:
            errors.append('graph stage %s is not a stage of this prepare.py (for x64)' % s)
    for g in groups:
        for s in g['stages']:
            if s in by_name and by_name[s]['location'] != g['location']:
                errors.append('stage %s is in %s, not %s' % (s, by_name[s]['location'], g['location']))
    group_of = grouped
    group_needs = {g['name']: set(g['needs']) for g in groups}
    for s in order:
        st = by_name[s]
        if st['location'] != 'Libraries':
            continue
        info = gstages.get(s)
        if info is None:
            errors.append('stage %s has no entry under "stages" in graph/win64.json' % s)
            continue
        inputs = set(info['inputs'])
        for i in inputs:
            if i not in by_name:
                errors.append('%s: input %s is not a stage' % (s, i))
                continue
            if order.index(i) > order.index(s):
                errors.append('%s: input %s comes later in prepare.py' % (s, i))
            gi, gs = group_of.get(i), group_of.get(s)
            if gi != gs and gi not in group_needs.get(gs, ()):
                errors.append('%s (group %s): input %s is in group %s, which %s does not need'
                              % (s, gs, i, gi, gs))
        allowed = inputs | {s} | set(info['extra_outputs']) | set(info['ignore_refs'])
        local_ok = info.get('installs_local') or any(gstages.get(i, {}).get('installs_local') for i in inputs)
        for ref in sorted(command_refs(st['commands'], qt)):
            if ref == 'local':
                if not local_ok:
                    errors.append('%s: uses Libraries/local but neither it nor its inputs install there' % s)
            elif ref not in allowed:
                errors.append('%s: commands reference %s, which is not a declared input' % (s, ref))
    if errors:
        raise PlanError('graph/win64.json does not match prepare.py:\n  ' + '\n  '.join(errors))


def fingerprint(toolchain):
    missing = [f for f in FINGERPRINT_FIELDS if not toolchain.get(f)]
    if missing:
        raise PlanError('toolchain.json lacks ' + ', '.join(missing))
    return {f: toolchain[f] for f in FINGERPRINT_FIELDS}


def package_ids(keys, gstages, default_tools, fp):
    tp_keys = {s['name']: s['key'] for s in keys['stages'] if s['location'] == 'ThirdParty'}
    ids = {}
    for st in keys['stages']:
        if st['location'] != 'Libraries':
            continue
        info = gstages[st['name']]
        tools = list(dict.fromkeys(default_tools + info['extra_tools']))
        missing = [t for t in tools if t not in tp_keys]
        if missing:
            raise PlanError('%s: unknown tool stage(s) %s' % (st['name'], ', '.join(missing)))
        blob = {
            'format': PKG_FORMAT,
            'stage': st['name'],
            'key': st['key'],
            'inputs': {i: ids[i] for i in sorted(info['inputs'])},
            'tools': {t: tp_keys[t] for t in sorted(tools)},
            'toolchain': fp,
        }
        ids[st['name']] = hashlib.sha256(
            json.dumps(blob, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    return ids


def tag_for(stage, pkg_id):
    return 'pkg/%s/%s' % (stage, pkg_id[:12])


def closure(names, gstages):
    seen, todo = set(), list(names)
    while todo:
        n = todo.pop()
        if n in seen:
            continue
        seen.add(n)
        todo.extend(gstages[n]['inputs'])
    return seen


def make_plan(keys, graph, toolchain, store, force=(), profile='upstream'):
    groups, gstages = resolve_graph(graph, keys['qt'])
    check_graph(keys, groups, gstages)
    fp = fingerprint(toolchain)
    ids = package_ids(keys, gstages, graph['default_tools'], fp)
    order = [s['name'] for s in keys['stages']]
    by_name = {s['name']: s for s in keys['stages']}
    group_of = {s: g['name'] for g in groups for s in g['stages']}
    # Incomplete releases (an interrupted upload) count as absent and are rebuilt.
    stored = {r['tag'] for r in store.get('releases', []) if r.get('complete', True)}

    force = set(force)
    known = set(order) | {g['name'] for g in groups} | {'all'}
    unknown = force - known
    if unknown:
        raise PlanError('unknown --force names: ' + ', '.join(sorted(unknown)))
    libs = [s for s in order if by_name[s]['location'] == 'Libraries']
    needed = set()
    for s in libs:
        if tag_for(s, ids[s]) not in stored or 'all' in force or s in force or group_of[s] in force:
            needed.add(s)

    plan_groups = {}
    built = set()
    for g in groups:
        if g['location'] != 'Libraries':
            continue
        mine = [s for s in g['stages'] if s in needed]
        # Same-group inputs of what we build are rebuilt too.
        todo = set(mine)
        for s in closure(mine, gstages):
            if group_of[s] == g['name']:
                todo.add(s)
        build = [s for s in order if s in todo]
        built.update(build)
        plan_groups[g['name']] = {'build': bool(build), 'stages': build, 'needs': g['needs']}

    any_build = any(v['build'] for v in plan_groups.values())
    tp = next(g for g in groups if g['location'] == 'ThirdParty')
    plan_groups[tp['name']] = {'build': any_build, 'stages': [s for s in order if s in tp['stages']],
                               'needs': []}

    store_fetch = set()
    for name, pg in plan_groups.items():
        if name == tp['name'] or not pg['build']:
            pg.update(restore_run=[], restore_store=[], restore_run_groups=[])
            continue
        required = closure(pg['stages'], gstages) - set(pg['stages'])
        run_side = sorted((s for s in required if s in built), key=order.index)
        store_side = sorted((s for s in required if s not in built), key=order.index)
        for s in store_side:
            if tag_for(s, ids[s]) not in stored:
                raise PlanError('%s needs %s, which is neither built nor stored' % (name, s))
        pg['restore_run'] = run_side
        pg['restore_store'] = store_side
        pg['restore_run_groups'] = sorted({group_of[s] for s in run_side})
        store_fetch.update(store_side)

    stages_out = []
    for s in order:
        st = by_name[s]
        entry = {'name': s, 'location': st['location'], 'group': group_of[s], 'key': st['key'],
                 'version': st['version']}
        if st['location'] == 'Libraries':
            info = gstages[s]
            entry.update({
                'package_id': ids[s], 'tag': tag_for(s, ids[s]),
                'inputs': info['inputs'],
                'tools': list(dict.fromkeys(graph['default_tools'] + info['extra_tools'])),
                'extra_outputs': info['extra_outputs'],
                'installs_local': bool(info.get('installs_local')),
                'keep_unpruned': bool(info.get('keep_unpruned')),
                'stored': tag_for(s, ids[s]) in stored,
                'build': s in built,
            })
        stages_out.append(entry)

    return {
        'schema': 1,
        'profile': profile,
        'mode': keys['mode'],
        'qt': keys['qt'],
        'prepare_py_sha256': keys['prepare_py_sha256'],
        'toolchain_fingerprint': fp,
        'any_build': any_build,
        'groups': plan_groups,
        'store_fetch': sorted(store_fetch, key=order.index),
        'stages': stages_out,
    }


def write_github_output(plan, path):
    lines = ['any_build=%s' % str(plan['any_build']).lower(),
             'store_fetch=%s' % ' '.join(plan['store_fetch'])]
    for name, g in plan['groups'].items():
        lines.append('build_%s=%s' % (name, str(g['build']).lower()))
        lines.append('stages_%s=%s' % (name, ' '.join(g['stages'])))
        lines.append('restore_%s=%s' % (name, ' '.join(g.get('restore_run', []) + g.get('restore_store', []))))
        lines.append('restore_groups_%s=%s' % (name, ' '.join(g.get('restore_run_groups', []))))
    with open(path, 'a', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')


def summary(plan):
    rows = ['| Group | Build | Stages | Restore from run | Restore from store |', '|---|---|---|---|---|']
    for name, g in plan['groups'].items():
        rows.append('| %s | %s | %s | %s | %s |' % (
            name, 'yes' if g['build'] else 'no', ' '.join(g['stages']) or '–',
            ' '.join(g.get('restore_run', [])) or '–', ' '.join(g.get('restore_store', [])) or '–'))
    stored = sum(1 for s in plan['stages'] if s.get('stored'))
    libs = sum(1 for s in plan['stages'] if s['location'] == 'Libraries')
    return '\n'.join(['### Plan (%s, Qt %s)' % (plan['mode'], plan['qt']), '',
                      '%d of %d Libraries packages are already in the store.' % (stored, libs), ''] + rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--keys', required=True)
    ap.add_argument('--graph', required=True)
    ap.add_argument('--toolchain', required=True)
    ap.add_argument('--store', required=True)
    ap.add_argument('--force', default='', help='comma/space separated stages, groups or "all"')
    ap.add_argument('--profile', default='upstream')
    ap.add_argument('--out', required=True)
    ap.add_argument('--github-output')
    ap.add_argument('--summary')
    a = ap.parse_args()
    try:
        plan = make_plan(load(a.keys), load(a.graph), load(a.toolchain), load(a.store),
                         [x for x in re.split(r'[,\s]+', a.force) if x], a.profile)
    except PlanError as e:
        sys.exit('plan: %s' % e)
    with open(a.out, 'w', encoding='utf-8') as f:
        json.dump(plan, f, indent=1)
    if a.github_output:
        write_github_output(plan, a.github_output)
    text = summary(plan)
    print(text)
    if a.summary:
        with open(a.summary, 'a', encoding='utf-8') as f:
            f.write(text + '\n')


if __name__ == '__main__':
    main()
