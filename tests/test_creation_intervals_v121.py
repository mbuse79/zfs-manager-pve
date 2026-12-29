import contextlib,copy,importlib.util
from datetime import datetime,timezone
from pathlib import Path
import pytest
import zfsm_control as ctl
import zfsm_policies as p
from test_cluster_policy_tick import fixture_tick,UID,IDENT
from test_cluster_native_safety import DS,evidence


def test_free_thirty_minute_and_six_hour_buckets_are_independent_of_keep():
    for unit,every,period in [('minutes',30,1800),('hours',6,21600)]:
        spec={'enabled':True,'every':every,'unit':unit}
        assert p.scheduled_bucket('daily',0,spec)==p.scheduled_bucket('daily',period-1,spec)
        assert p.scheduled_bucket('daily',period,spec)!=p.scheduled_bucket('daily',period-1,spec)


def test_custom_calendar_months_preserve_calendar_boundaries():
    ts=lambda value:datetime.fromisoformat(value).replace(tzinfo=timezone.utc).timestamp()
    spec={'enabled':True,'every':2,'unit':'months'}
    assert p.scheduled_bucket('monthly',ts('2026-01-31'),spec)==p.scheduled_bucket('monthly',ts('2026-02-28'),spec)
    assert p.scheduled_bucket('monthly',ts('2026-03-01'),spec)!=p.scheduled_bucket('monthly',ts('2026-02-28'),spec)


@pytest.mark.parametrize('bad',[{'enabled':1},{'every':True},{'every':0},{'every':10001},{'unit':'seconds'},{'unit':'shell command'}])
def test_invalid_interval_never_accepted(bad):
    keep=dict.fromkeys(p.LABELS,3);value=p.legacy_schedule(keep);value['daily'].update(bad)
    with pytest.raises(ctl.ControlError):p.schedule_values(value,keep)


def test_creation_disabled_does_not_erase_retention_count(monkeypatch):
    ev,data,suppress,calls,snaps=fixture_tick(monkeypatch)
    rule=next(iter(data['rules'].values()));rule['schedule']=p.legacy_schedule(rule['keep']);rule['schedule']['daily']['enabled']=False;data['schema']=2
    result=p.tick(collect=lambda:ev,now=1000000)
    assert not calls and not result['errors'] and rule['keep']['daily']==3


def test_free_interval_executes_via_existing_worker_without_duplicate_bucket(monkeypatch):
    ev,data,suppress,calls,snaps=fixture_tick(monkeypatch)
    rule=next(iter(data['rules'].values()));rule['schedule']=p.legacy_schedule(rule['keep']);rule['schedule']['daily'].update(every=30,unit='minutes');data['schema']=2
    p.tick(collect=lambda:ev,now=1000000)
    assert len([a for a,k in calls if a[0]=='snapshot'])==1
    calls.clear();p.tick(collect=lambda:ev,now=1000030);assert not calls
    p.tick(collect=lambda:ev,now=1001800)
    assert len([a for a,k in calls if a[0]=='snapshot'])==1
    assert len([s for s in snaps if s['generation']=='a'*32])==3
    assert any(s['snapshot']=='manual' for s in snaps)
    assert any(s['generation']=='old' for s in snaps)


def test_schema_one_reads_without_writes_and_schema_two_save_preserves_legacy_rules(monkeypatch):
    ev=evidence();ev['configs'][0]['identity']=IDENT
    old={'schema':1,'enabled':True,'defaults':None,'rules':{'dataset:node:99':{'key':'dataset:node:99','kind':'dataset','node':'node','guid':'99','generation':'b'*32,'saved_at':0,'keep':dict.fromkeys(p.LABELS,2)}}}
    state=copy.deepcopy(old);writes=[]
    class Files:
        def read(self,*args):return copy.deepcopy(state)
        def write(self,name,data):writes.append(name);state.clear();state.update(copy.deepcopy(data))
    class Lease:
        def __init__(self,*args):pass
        @contextlib.contextmanager
        def hold(self,*args):yield {}
    monkeypatch.setattr(ctl,'Lease',Lease);monkeypatch.setattr(ctl,'cluster_lock',contextlib.nullcontext);monkeypatch.setattr(ctl,'quorum',lambda:None);monkeypatch.setattr(ctl,'audit',lambda *args:None)
    monkeypatch.setattr(p.safety,'execute',lambda *args,**kw:pytest.fail('rule save mutated ZFS'))
    assert p.load(Files())==old and not writes
    keep=dict.fromkeys(p.LABELS,0);keep['daily']=3;schedule=p.legacy_schedule(keep);schedule['daily'].update(every=6,unit='hours')
    saved=p.save('vm',430,keep,schedule=schedule,files=Files(),collect=lambda:ev)
    assert state['schema']==2 and saved['historical_snapshots_deleted']==0
    assert state['rules']['dataset:node:99']['schedule']==p.legacy_schedule(dict.fromkeys(p.LABELS,2))
    assert saved['rule']['schedule']['daily']=={'enabled':True,'every':6,'unit':'hours'}
    prior=copy.deepcopy(state)
    assert p.save('vm',430,keep,schedule=schedule,files=Files(),collect=lambda:ev)['unchanged']
    assert state==prior
    # Old 1.2.0 workers must fail closed instead of silently ignoring intervals.
    import gzip,hashlib,types
    raw=gzip.decompress((Path(__file__).parent/'fixtures/zfsm_policies-1.2.0.py.gz').read_bytes())
    assert hashlib.sha256(raw).hexdigest()=='f8d40385308ee9dc044a21f7ef1f60f56d741bcc8f31b4d45b4187b72f276e95'
    legacy=types.ModuleType('legacy_policy');exec(compile(raw,'published-v1.2.0','exec'),legacy.__dict__)
    with pytest.raises(ctl.ControlError,match='Unsupported'):legacy.load(Files())
