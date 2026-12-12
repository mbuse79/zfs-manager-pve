import contextlib,copy
import pytest
import zfsm_control as ctl
import zfsm_safety as safety
from test_cluster_native_safety import DS,evidence


@pytest.fixture
def isolated(monkeypatch):
    monkeypatch.setattr(safety.os,'geteuid',lambda:0)
    monkeypatch.setattr(ctl,'quorum',lambda:None)
    monkeypatch.setattr(safety,'recheck_locked',lambda ev,roles,run:None)
    locks=[]
    @contextlib.contextmanager
    def lock(name):locks.append(name);yield
    monkeypatch.setattr(safety,'guest_migration_locks',lambda ids:lock(('migration',tuple(sorted(set(ids))))))
    monkeypatch.setattr(safety,'native_config_locks',lambda roles:lock(('config',tuple(sorted({r['vmid'] for r in roles})))))
    monkeypatch.setattr(safety,'external_management_lock',lambda:lock(('zrm',)))
    events=[]
    class Lease:
        @contextlib.contextmanager
        def hold(self,kind,targets):events.append(('acquire',kind));yield {'id':'a'*32};events.append(('release',kind))
        def phase(self,ident,phase):events.append(('phase',phase))
    monkeypatch.setattr(ctl,'Lease',Lease);monkeypatch.setattr(ctl,'audit',lambda *a:events.append(('audit',a[0])))
    calls=[]
    def run(args,**kw):
        calls.append(args)
        if 'userrefs,clones' in args:return 'userrefs\t0\nclones\t-\n'
        if 'bookmark' in args:return ''
        if 'org.bumavory:zfsm-policy' in args:return 'b'*32+'\n'
        return ''
    return locks,events,calls,run


def test_exact_delete_dry_runs_every_target_before_any_write(isolated):
    locks,events,calls,run=isolated;ev=evidence();ev['configs'][0].update(state='stopped',can_delete=True)
    safety.execute(['destroy',DS+'@auto1',DS+'@auto2'],collect=lambda:copy.deepcopy(ev),run=run)
    deletes=[a for a in calls if a[1]=='destroy']
    assert [a[2] for a in deletes[:2]]==['-n','-n']
    assert deletes[2:]==[['/usr/sbin/zfs','destroy',DS+'@auto1'],['/usr/sbin/zfs','destroy',DS+'@auto2']]
    assert ('migration',(430,)) in locks and ('config',(430,)) in locks and ('zrm',) in locks
    assert events[0]==('acquire','zfs') and events[-1]==('release','zfs')


def test_dataset_recreated_after_lock_aborts_before_write(isolated):
    _,_,calls,run=isolated;ev=evidence();changed=copy.deepcopy(ev);changed['datasets'][0]['guid']='999'
    data=iter([ev,changed])
    with pytest.raises(ctl.ControlError,match='Owner/config changed'):safety.execute(['snapshot',DS+'@test'],collect=lambda:next(data),run=run)
    assert not calls


def test_native_snapshot_in_batch_prevents_all_deletion(isolated):
    _,_,calls,run=isolated;ev=evidence();ev['configs'][0].update(state='stopped',can_delete=True)
    with pytest.raises(ctl.ControlError):safety.execute(['destroy',DS+'@auto',DS+'@__replicate_430-0'],collect=lambda:ev,run=run)
    assert not calls


def test_only_tagged_owned_prune_can_run_while_guest_running(isolated):
    _,_,calls,run=isolated;ev=evidence()
    with pytest.raises(ctl.ControlError):safety.execute(['destroy',DS+'@zfs-auto-snap_daily-old'],collect=lambda:ev,run=run)
    calls.clear()
    safety.execute(['destroy',DS+'@zfs-auto-snap_daily-owned'],collect=lambda:copy.deepcopy(ev),run=run,managed_policy='b'*32)
    assert ['/usr/sbin/zfs','destroy',DS+'@zfs-auto-snap_daily-owned'] in calls
    calls.clear()
    with pytest.raises(ctl.ControlError,match='not owned'):safety.execute(['destroy',DS+'@zfs-auto-snap_daily-unowned'],collect=lambda:ev,run=run,managed_policy='c'*32)
    assert not any(a[1]=='destroy' for a in calls)
