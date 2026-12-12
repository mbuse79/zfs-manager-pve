import contextlib,copy
import pytest
import zfsm_control as ctl
import zfsm_policies as p
from test_cluster_native_safety import DS,evidence

UID='abcdefghijklmnopqrst';IDENT={'uid':UID,'rtime':'10'}


def fixture_tick(monkeypatch,node='pve2',owner='pve2',excluded=False):
    ev=evidence(node,owner);ev['configs'][0]['identity']=IDENT
    key='vm:'+UID+':10';rule={'kind':'vm','identity':IDENT,'key':key,'vmid':430,'generation':'a'*32,'saved_at':0,'keep':dict(zip(p.LABELS,(0,0,3,0,0,0)))}
    data={'schema':1,'enabled':True,'defaults':None,'rules':{key:rule}}
    class Files:
        def __init__(self,*a):pass
        def read(self,name,default=None):
            if name==p.FILE:return copy.deepcopy(data)
            if name=='local.json':return {'enabled':True}
            return default
    class Lease:
        @contextlib.contextmanager
        def hold(self,*args):yield {'id':'b'*32}
    monkeypatch.setattr(ctl,'Files',Files);monkeypatch.setattr(ctl,'Lease',Lease);monkeypatch.setattr(ctl,'quorum',lambda:None)
    import zfsm_guest_rules as exclusions
    monkeypatch.setattr(exclusions,'load',lambda:{UID:{'guest':'vm','rtime':'10'}} if excluded else {})
    suppress=[];calls=[]
    monkeypatch.setattr(p,'suppress',lambda ds,role,**kw:suppress.append((ds,role)))
    snaps=[{'name':DS+'@zfs-auto-snap_daily-owned-'+str(i),'snapshot':'zfs-auto-snap_daily-owned-'+str(i),'generation':'a'*32,'creation':i,'bucket':'daily:old'+str(i),'label':'daily'} for i in range(1,6)]
    snaps += [{'name':DS+'@manual','snapshot':'manual','generation':'-','creation':0,'bucket':'-','label':None}, {'name':DS+'@zfs-auto-snap_daily-historical','snapshot':'zfs-auto-snap_daily-historical','generation':'old','creation':0,'bucket':'-','label':'daily'}]
    monkeypatch.setattr(p,'snapshot_rows',lambda ds,run:copy.deepcopy(snaps))
    def execute(args,**kw):
        calls.append((args,kw))
        if args[0]=='snapshot':
            target=args[-1];name=target.split('@')[1];slot=args[4].split('=',1)[1]
            snaps.append({'name':target,'snapshot':name,'generation':'a'*32,'creation':1000000,'bucket':slot,'label':'daily'})
        elif args[0]=='destroy':snaps[:]=[s for s in snaps if s['name']!=args[1]]
        else:raise AssertionError(args)
    monkeypatch.setattr(p.safety,'execute',execute)
    return ev,data,suppress,calls,snaps


def test_active_daily_three_creates_once_and_prunes_only_current_owned(monkeypatch):
    ev,data,suppress,calls,snaps=fixture_tick(monkeypatch)
    result=p.tick(collect=lambda:ev,now=1000000)
    assert not result['errors'] and len([c for c in calls if c[0][0]=='snapshot'])==1
    assert len([s for s in snaps if s['generation']=='a'*32])==3
    assert {s['snapshot'] for s in snaps}>={'manual','zfs-auto-snap_daily-historical'}
    assert all(kw.get('managed_policy')=='a'*32 for args,kw in calls if args[0]=='destroy')
    calls.clear();p.tick(collect=lambda:ev,now=1000030)
    assert not calls # same bucket, no duplicate, already within retention


def test_passive_native_never_creates_independent_snapshot(monkeypatch):
    ev,data,suppress,calls,snaps=fixture_tick(monkeypatch,'pve4','pve2')
    result=p.tick(collect=lambda:ev,now=1000000)
    assert not result['errors'] and not calls and suppress==[(DS,'passive-native')]


def test_ha_new_active_host_uses_same_shared_rule(monkeypatch):
    ev,data,suppress,calls,snaps=fixture_tick(monkeypatch,'pve4','pve4');ev['native_jobs'][0]['target']='pve2'
    p.tick(collect=lambda:ev,now=1000000)
    assert any(a[0]=='snapshot' for a,k in calls)
    assert data['rules']['vm:'+UID+':10']['keep']['daily']==3


def test_persistent_guest_exclusion_wins_over_custom_rule(monkeypatch):
    ev,data,suppress,calls,snaps=fixture_tick(monkeypatch,excluded=True)
    p.tick(collect=lambda:ev,now=1000000)
    assert not calls and not suppress
