"""Exact reversal of the reviewed shared-safety boundary, no regex stripping.

Historical tests still compare every remaining byte with immutable old hashes.
The separately marked new API routes have independent authorization tests.
"""
import hashlib,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
DELTA_SHA='2d6c78a87f7207cff1a8bcaa92e3a6900b89b577ca34bf189d68a515ced0c529'


def before_cluster_safety(raw):
    start=b'# BEGIN ZFSM CLUSTER CONTROL\n';end=b'# END ZFSM CLUSTER CONTROL\n\n'
    assert raw.count(start)==raw.count(end)==1
    a=raw.index(start);b=raw.index(end,a)+len(end);raw=raw[:a]+raw[b:]
    path=ROOT/'tests/fixtures/cluster-safety-api-delta.json';delta=path.read_bytes()
    assert hashlib.sha256(delta).hexdigest()==DELTA_SHA
    data=json.loads(delta)
    for change in data['changes']:
        after=change['after'].encode();before=change['before'].encode()
        assert raw.count(after)==1,'Audited safety delta changed; review it explicitly'
        raw=raw.replace(after,before,1)
    assert hashlib.sha256(raw).hexdigest()==data['base_sha256']
    return raw


def before_emergency_safety(raw):
    delta=(ROOT/'tests/fixtures/cluster-emergency-delta.json').read_bytes()
    assert hashlib.sha256(delta).hexdigest()=='9460d8d786316a5003af5386bdf9cf16f621515578ba1cb7d4a20da73ba96f87'
    data=json.loads(delta)
    for change in data['changes']:
        after=change['after'].encode();before=change['before'].encode()
        assert raw.count(after)==1
        raw=raw.replace(after,before,1)
    assert hashlib.sha256(raw).hexdigest()==data['base_sha256']
    return raw
