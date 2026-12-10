import copy
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
os.environ.setdefault('GITHUB_TOKEN', 'test-token')
os.environ.setdefault('GITHUB_REPOSITORY', 'owner/repo')

FIXTURES = os.path.join(ROOT, 'tests', 'fixtures')


def fixture(name):
    with open(os.path.join(FIXTURES, name), encoding='utf-8') as f:
        return json.load(f)


def graph():
    with open(os.path.join(ROOT, 'graph', 'win64.json'), encoding='utf-8') as f:
        return json.load(f)


def keys():
    return fixture('keys.json')


def toolchain():
    return fixture('toolchain.json')


def store_of(plan, names=None, complete=True):
    """A store index holding the packages of `names` (default: all Libraries stages)."""
    rels = []
    for s in plan['stages']:
        if s['location'] != 'Libraries' or (names is not None and s['name'] not in names):
            continue
        rels.append({'tag': s['tag'], 'id': len(rels) + 1, 'draft': True, 'complete': complete, 'assets': []})
    return {'releases': rels}


def with_key(k, stage, key):
    k = copy.deepcopy(k)
    for s in k['stages']:
        if s['name'] == stage:
            s['key'] = key
    return k
