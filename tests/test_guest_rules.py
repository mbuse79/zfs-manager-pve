"""Persistent exclusions follow verified identity and current disks, never a VMID alone."""
import json
from pathlib import Path
import pytest
import zfsm_guest_identity as ident
import zfsm_guest_rules as rules

UID='abcdefghijklmnopqrst'
IDENT={'uid':UID,'rtime':'1234'}

def row(ds='rpool/data/vm-100-disk-0',**kw):
    return {'guest':'vm','vmid':100,'dataset':ds,'can_create':True,'guest_identity':dict(IDENT),'fingerprint':'config-v1',**kw}

def index(**kw):return {UID:[{**IDENT,'guest':'vm','vmid':100,'node':'fixture',**kw}]}

@pytest.fixture(autouse=True)
def host(monkeypatch):
    monkeypatch.setattr(rules.socket,'gethostname',lambda:'fixture')
    monkeypatch.setattr(rules,'quorum',lambda:None)

@pytest.mark.parametrize('meta',[None,'uid='+UID,'uid='+UID+',rtime=-1','uid='+UID.upper()+',rtime=1','uid='+UID+',rtime=1,rtime=2'])
def test_invalid_identity_is_unavailable(meta):assert ident.identity({'meta':meta or ''}) is None

def test_identity_schema():assert ident.identity({'meta':'ctime=1,uid='+UID+',rtime=1234'})==IDENT

def test_cluster_duplicates_include_non_zfs_and_ignore_snapshots(tmp_path):
    for node in ['node1','node2']:
        p=tmp_path/node/'lxc/100.conf';p.parent.mkdir(parents=True);p.write_text('meta: uid='+UID+',rtime=1234\n[old]\nmeta: uid=aaaaaaaaaaaaaaaaaaaa,rtime=99\n')
    result=ident.cluster_identities(tmp_path)
    assert len(result[UID])==2 and len(result)==1

def test_plan_binds_rules_identity_and_disks():
    first=rules.plan('vm',100,1,[row()],index(),{})
    second=rules.plan('vm',100,1,[row(),row('rpool/data/vm-100-disk-1')],index(),{})
    assert first['token']!=second['token']
    third=rules.plan('vm',100,1,[row()],index(),{UID:{'guest':'vm','rtime':'1234'}})
    assert first['token']!=third['token']

@pytest.mark.parametrize('bad',[{'node':'other'},{'rtime':'9999'},{'vmid':101},{'guest':'lxc'}])
def test_plan_rejects_other_owner(bad):
    with pytest.raises(ValueError):rules.plan('vm',100,1,[row()],index(**bad),{})

def test_missing_and_duplicate_identity_block():
    assert not rules.plan('vm',100,1,[row(guest_identity=None)],index(),{})['supported']
    duplicate=index();duplicate[UID]*=2
    with pytest.raises(ValueError):rules.plan('vm',100,1,[row()],duplicate,{})

def test_reconcile_requires_explicit_rule_and_matching_registration():
    saved={UID:{'guest':'vm','rtime':'1234'}}
    assert not rules.eligible(row(),index(),{})
    assert rules.eligible(row(),index(),saved)
    assert not rules.eligible(row(can_create=False),index(),saved)
    assert not rules.eligible(row(protected=True),index(),saved)
    assert not rules.eligible(row(),index(rtime='5678'),saved)
    assert not rules.eligible(row(guest_identity={**IDENT,'rtime':'5678'}),index(rtime='5678'),saved)
    assert rules.eligible(row(vmid=200),index(vmid=200),saved) # VMID not a policy key
    assert not rules.eligible(row(),index(node='destination'),saved)


def test_reconcile_only_excludes_current_disks(monkeypatch):
    import contextlib
    monkeypatch.setattr(rules,'local_lock',contextlib.nullcontext)
    monkeypatch.setattr(rules.os,'geteuid',lambda:0)
    monkeypatch.setattr(rules,'quorum',lambda:None)
    monkeypatch.setattr(rules,'enrich',lambda r:r)
    monkeypatch.setattr(rules,'load',lambda:{UID:{'guest':'vm','rtime':'1234'}})
    monkeypatch.setattr(rules,'rows',lambda:[row(),row('rpool/data/vm-100-disk-1'),row('rpool/data/vm-200-disk-0',vmid=200,guest_identity=None)])
    monkeypatch.setattr(rules,'cluster_identities',index)
    calls=[]
    def run(args):
        calls.append(args)
        if args[1]=='get':return 'true\n'*7
        if 'resolve' in args:return json.dumps(row(args[args.index('--dataset')+1]))
        assert args[:6]==['/usr/bin/python3','-I','/usr/lib/pve-zfs-manager/zfsm_guard.py','exec','--','set'] and all(p.endswith('=false') for p in args[6:-1]);return ''
    monkeypatch.setattr(rules,'run',run)
    result=rules.reconcile()
    assert len(result['changed'])==2
    assert len([c for c in calls if c[:6]==['/usr/bin/python3','-I','/usr/lib/pve-zfs-manager/zfsm_guard.py','exec','--','set']])==2
    assert not any('destroy' in c or any('=true' in x for x in c) for c in calls)


def test_changed_disk_blocks_write(monkeypatch):
    import contextlib
    monkeypatch.setattr(rules,'local_lock',contextlib.nullcontext)
    monkeypatch.setattr(rules.os,'geteuid',lambda:0)
    monkeypatch.setattr(rules,'quorum',lambda:None)
    monkeypatch.setattr(rules,'enrich',lambda r:r)
    monkeypatch.setattr(rules,'load',lambda:{UID:{'guest':'vm','rtime':'1234'}})
    monkeypatch.setattr(rules,'rows',lambda:[row()]);monkeypatch.setattr(rules,'cluster_identities',index)
    calls=[]
    def run(args):
        calls.append(args)
        return 'true\n'*7 if args[1]=='get' else json.dumps(row(fingerprint='changed'))
    monkeypatch.setattr(rules,'run',run)
    with pytest.raises(RuntimeError,match='completed='):rules.reconcile()
    assert not any(c[:2]==['/usr/sbin/zfs','set'] for c in calls)


def test_stale_save_never_writes(monkeypatch,tmp_path):
    monkeypatch.setattr(rules.os,'geteuid',lambda:0);monkeypatch.setattr(rules,'quorum',lambda:None)
    monkeypatch.setattr(rules,'RULES',tmp_path/'rules.json');monkeypatch.setattr(rules,'load',lambda:{})
    monkeypatch.setattr(rules,'plan',lambda *a,**kw:{'supported':True,'token':'current','identity':IDENT})
    with pytest.raises(ValueError):rules.save('vm',100,1,'stale')
    assert not (tmp_path/'rules.json').exists()


def test_root_owned_rule_save_remove_and_symlink(monkeypatch,tmp_path):
    import os
    if os.geteuid()!=0:pytest.skip('Run ownership fixture under fakeroot')
    path=tmp_path/'rules.json'
    monkeypatch.setattr(rules,'RULES',path);monkeypatch.setattr(rules,'quorum',lambda:None)
    original_load=rules.load
    monkeypatch.setattr(rules,'load',lambda:original_load(path))
    monkeypatch.setattr(rules,'plan',lambda *a,**kw:{'supported':True,'token':'current','identity':IDENT})
    rules.save('vm',100,1,'current')
    assert original_load(path)=={UID:{'guest':'vm','rtime':'1234'}}
    assert path.stat().st_mode&0o777==0o600
    rules.save('vm',100,0,'current');assert original_load(path)=={}
    path.chmod(0o644)
    with pytest.raises(ValueError):original_load(path)
    path.unlink();path.symlink_to(tmp_path/'missing')
    with pytest.raises(OSError):original_load(path)


def test_no_quorum_prevents_preview_and_writes(monkeypatch):
    def blocked():raise ValueError('No quorum')
    monkeypatch.setattr(rules,'quorum',blocked)
    with pytest.raises(ValueError,match='quorum'):rules.plan('vm',100,1,[row()],index(),{})


def test_cli_does_not_allow_unconfirmed_save(monkeypatch):
    import zfsm_cli
    called=[]
    monkeypatch.setattr(rules,'main',lambda args:called.append(args))
    assert zfsm_cli.main(['guest-rules','save'])==1
    assert called==[]
    assert zfsm_cli.main(['guest-rules','status'])==0
    assert called==[['status']]


def test_same_identity_can_follow_migration_to_updated_node(monkeypatch):
    monkeypatch.setattr(rules.socket,'gethostname',lambda:'destination')
    saved={UID:{'guest':'vm','rtime':'1234'}}
    assert rules.eligible(row(),index(node='destination'),saved)
    assert not rules.eligible(row(),index(node='source'),saved)


def test_reconciliation_limit_stops_before_any_property_write(monkeypatch):
    import contextlib
    monkeypatch.setattr(rules,'local_lock',contextlib.nullcontext)
    monkeypatch.setattr(rules.os,'geteuid',lambda:0)
    monkeypatch.setattr(rules,'load',lambda:{UID:{'guest':'vm','rtime':'1234'}})
    monkeypatch.setattr(rules,'rows',lambda:[row('rpool/data/vm-100-disk-'+str(i)) for i in range(33)])
    monkeypatch.setattr(rules,'cluster_identities',index)
    monkeypatch.setattr(rules,'run',lambda args:pytest.fail('No ZFS operation allowed'))
    with pytest.raises(ValueError,match='Too many'):rules.reconcile()
