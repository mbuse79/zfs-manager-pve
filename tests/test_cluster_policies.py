import pytest
from zfsm_control import ControlError
import zfsm_policies as p


def test_counts_zero_disables_and_no_partial_schema():
    assert p.counts(dict(zip(p.LABELS,[0,0,3,0,0,0])))['daily']==3
    for bad in ({'daily':3},dict.fromkeys(p.LABELS,True),dict.fromkeys(p.LABELS,-1)):
        with pytest.raises(ControlError):p.counts(bad)


def test_generation_protects_history_and_zero_does_not_delete():
    rule={'generation':'a'*32,'saved_at':100,'keep':dict.fromkeys(p.LABELS,0)};rule['keep']['daily']=3
    rows=[{'label':'daily','generation':'a'*32,'creation':i,'name':str(i)} for i in range(90,110)]
    rows += [{'label':'daily','generation':'old','creation':120,'name':'old'},{'label':'hourly','generation':'a'*32,'creation':150,'name':'hourly'}]
    result=p.automatic_prune(rows,rule)
    assert [r['creation'] for r in result]==list(range(100,107))


def test_utc_calendar_buckets():
    assert p.bucket('daily',0)=='19700101'
    assert p.bucket('frequent',0)==p.bucket('frequent',899)
    assert p.bucket('frequent',900)!=p.bucket('frequent',899)


def test_guest_rule_follows_uid_and_restore_does_not_inherit():
    identity={'uid':'a'*20,'rtime':'10'}
    rule={'kind':'vm','identity':identity}
    assert p.matches(rule,{'guest':'vm','identity':identity,'node':'pve4'}, {})
    assert not p.matches(rule,{'guest':'vm','identity':{**identity,'rtime':'11'}}, {})


def test_dataset_guid_not_reused_name():
    rule={'kind':'dataset','node':'pve2','guid':'123'}
    assert p.matches(rule,{'guid':'123'}, {'node':'pve2'})
    assert not p.matches(rule,{'guid':'124'}, {'node':'pve2'})
    assert not p.matches(rule,{'guid':'123'}, {'node':'pve4'})


def test_multi_pool_policy_group_reports_partial_completion_without_rollback(monkeypatch):
    calls=[];events=[]
    def execute(args,**kw):
        calls.append(args)
        if 'zpool/data/vm-430-disk-1@test' in args:raise RuntimeError('second pool unavailable')
    monkeypatch.setattr(p.safety,'execute',execute);monkeypatch.setattr(p.ctl,'audit',lambda event,data:events.append((event,data)))
    with pytest.raises(ControlError,match='Incomplete non-atomic'):
        p.create_group(['rpool/data/vm-430-disk-0','zpool/data/vm-430-disk-1'],'test','a'*32,'daily','20261212',lease={'id':'b'*32})
    assert len(calls)==2 and all(a[0]=='snapshot' for a in calls)
    assert events[0][1]['completed']==['rpool/data/vm-430-disk-0@test']


def test_zero_category_only_selects_history_in_separate_explicit_preview(monkeypatch):
    from test_cluster_native_safety import DS,evidence
    ev=evidence();ident={'uid':'a'*20,'rtime':'10'};ev['configs'][0]['identity']=ident
    rows=[{'name':DS+'@zfs-auto-snap_hourly-'+str(i),'snapshot':'zfs-auto-snap_hourly-'+str(i),'guid':str(i),'label':'hourly'} for i in range(1,3)]
    rows += [{'name':DS+'@manual','snapshot':'manual','guid':'9','label':None}]
    monkeypatch.setattr(p,'snapshot_rows',lambda ds,run:rows)
    checked=[]
    monkeypatch.setattr(p.safety,'preview',lambda args,**kw:checked.append(args))
    result=p.historical_evidence('vm','430',dict.fromkeys(p.LABELS,0),collect=lambda:ev,run=lambda args:'dry-run estimate')
    assert result['targets']==[r['name'] for r in rows[:2]]
    assert len(checked)==2 and all('manual' not in args[-1] for args in checked)
    # The automatic prune selector remains zero => no deletion, tested above.
