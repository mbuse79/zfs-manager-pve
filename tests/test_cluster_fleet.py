import contextlib
import copy
import pytest
import zfsm_control as ctl
import zfsm_fleet as fleet

TARGET={'version':'1.2.0','build_id':'a'*40,'archive_sha256':'b'*64,'deb_sha256':'c'*64,'runtime':{},'validated':True,'schema':1}

class Files:
    def __init__(self):self.values={}
    def read(self,name,default=None):return copy.deepcopy(self.values.get(name,default))
    def write(self,name,data):self.values[name]=copy.deepcopy(data)


def probe(version='1.2.0',build='a'*40,drift=None,healthy=True):
    return {'reachable':True,'version':version,'build_id':build,'drift':drift or [],'healthy':healthy,'audit':''}


def test_actual_package_build_and_runtime_drift():
    assert fleet.decision(probe(),TARGET)=='compliant'
    assert fleet.decision(probe('1.1.2'),TARGET)=='update'
    assert fleet.decision(probe(None),TARGET)=='install'
    assert fleet.decision(probe('2.0'),TARGET)=='newer-preserved'
    assert fleet.decision(probe(build='d'*40),TARGET)=='repair'
    assert fleet.decision(probe(drift=['runtime.py']),TARGET)=='repair'
    assert fleet.decision(probe(healthy=False),TARGET)=='unhealthy'
    assert fleet.decision({'reachable':False},TARGET)=='offline'


def setup(monkeypatch,states):
    files=Files();receipt={'meta':TARGET,'manifest':'e30=','signature':'e30=','automatic':True,'source_node':'pve'}
    files.write('approved-release.json',receipt)
    roster=lambda:{'nodes':[{'name':name,'online':value is not None} for name,value in states.items()]}
    monkeypatch.setattr(ctl,'quorum',roster);monkeypatch.setattr(ctl,'cluster_lock',contextlib.nullcontext)
    monkeypatch.setattr(ctl,'node_name',lambda:'pve');monkeypatch.setattr(fleet.artifacts,'trusted_verify',lambda *a:TARGET)
    monkeypatch.setattr(fleet,'receipt_data',lambda *a:b'archive')
    # Lease's bound default lock was captured at import: supply the actual
    # in-memory lease implementation with an explicit fixture lock.
    original=ctl.Lease
    monkeypatch.setattr(ctl,'Lease',lambda files=None:original(files,lock=contextlib.nullcontext))
    calls=[]
    def send(node,mode,request=None,data=None):
        calls.append((node,mode))
        if mode=='probe':return {**copy.deepcopy(states[node]),'node':node,'cluster':None,'pve':'pve-manager/9.3.1/fixture'}
        if mode=='install':states[node]=probe();return {'ok':True}
        raise AssertionError(mode)
    return files,send,calls


def test_join_offline_return_sequential_and_coordinator_last(monkeypatch):
    states={'pve':probe('1.1.2'),'pve2':probe(None),'pve4':None};files,send,calls=setup(monkeypatch,states)
    fleet.converge(files=files,transport=send)
    assert [n for n,m in calls if m=='install']==['pve2','pve']
    assert files.read('mutation-lease.json')['status']=='released'
    states['pve4']=probe(None);calls.clear();fleet.converge(files=files,transport=send)
    assert [n for n,m in calls if m=='install']==['pve4']
    states['pve5']=probe(None);calls.clear();fleet.converge(files=files,transport=send)
    assert [n for n,m in calls if m=='install']==['pve5']


def test_failed_update_stops_and_unknown_lease_blocks_second_controller(monkeypatch):
    states={'pve':probe('1.1.2'),'pve2':probe('1.1.2')};files,send,calls=setup(monkeypatch,states)
    def fail(node,mode,request=None,data=None):
        if mode=='install':raise TimeoutError('connection lost')
        return send(node,mode,request,data)
    with pytest.raises(TimeoutError):fleet.converge(files=files,transport=fail)
    assert files.read('mutation-lease.json')['status']=='recovery_required'
    assert files.read('fleet-run.json')['quarantined_artifact']==TARGET['archive_sha256']
    with pytest.raises(ctl.ControlError,match='quarantined'):fleet.converge(files=files,transport=send)


def test_dry_run_no_state_write_no_install(monkeypatch):
    states={'pve':probe('1.1.2')};files,send,calls=setup(monkeypatch,states);before=copy.deepcopy(files.values)
    fleet.converge(files=files,transport=send,dry_run=True)
    assert files.values==before and all(m=='probe' for _,m in calls)


def test_disabled_without_target():
    assert fleet.converge(files=Files())=={'enabled':False,'nodes':[]}


def test_fleet_refuses_hostname_and_cluster_identity_mismatch():
    roster={'identity':{'name':'expected','nodes':[['node-a',1]]}}
    base={'node':'node-a','cluster':roster['identity'],'pve':'pve-manager/9.3.1/fixture'}
    assert fleet.verify_probe('node-a',roster,base)==base
    for changed in ({**base,'node':'outside'},{**base,'cluster':{'name':'other'}}):
        with pytest.raises(ctl.ControlError,match='identity mismatch'):fleet.verify_probe('node-a',roster,changed)


def test_recovery_requires_all_reachable_and_no_live_transaction(monkeypatch):
    files=Files();files.write('mutation-lease.json',{'id':'a'*32,'owner':'pve','status':'recovery_required','expires':1})
    monkeypatch.setattr(ctl,'quorum',lambda:{'nodes':[{'name':'pve','online':True}]})
    good=lambda *a:{'transaction_active':False,'owner_alive':False,'audit':'','version':'1.1.2','healthy':True,'build_id':None}
    assert fleet.recovery_evidence(transport=good,files=files)['nodes'][0]['healthy']
    for key in ('owner_alive','transaction_active'):
        with pytest.raises(ctl.ControlError,match='Live/unfinished'):
            fleet.recovery_evidence(transport=lambda *a:{**good(),key:True},files=files)
    monkeypatch.setattr(ctl,'quorum',lambda:{'nodes':[{'name':'pve','online':False}]})
    with pytest.raises(ctl.ControlError,match='all cluster nodes reachable'):fleet.recovery_evidence(transport=good,files=files)


def test_live_competition_defers_without_quarantine_then_three_hosts_converge(monkeypatch):
    import time
    states={name:probe('1.1.2') for name in ('pve','pve2','pve4')}
    files,send,calls=setup(monkeypatch,states)
    held={'id':'f'*32,'status':'held','expires':time.time()+300,'owner':'pve4'}
    files.write('mutation-lease.json',held)
    with pytest.raises(ctl.BusyError):fleet.converge(files=files,transport=send)
    assert files.read('mutation-lease.json')==held
    assert not files.read('fleet-run.json') and not any(mode=='install' for _,mode in calls)
    # Simulate the real owner's normal release; the contender never steals it.
    files.write('mutation-lease.json',{**held,'status':'released'});calls.clear()
    result=fleet.converge(files=files,transport=send)
    assert [n for n,m in calls if m=='install']==['pve2','pve4','pve']
    assert all(row['status']=='installed' for row in result['nodes'])
    calls.clear();fleet.converge(files=files,transport=send)
    assert not any(mode=='install' for _,mode in calls)


def test_remote_state_ignores_only_observation_metadata():
    import zfsm_fleet_remote as remote
    base={**probe(),'node':'fixture','time':1,'integration_log':'old','replication':{'generated_at':1,'native_jobs':['job'],'busy':[],'external_overlap':[]}}
    changed=copy.deepcopy(base);changed.update(time=2,integration_log='new');changed['replication']['generated_at']=2
    assert remote.installation_state(base)==remote.installation_state(changed)
    for key,value in [('node','other'),('healthy',False),('audit','pending'),('build_id','new'),('scheduler_guarded',False)]:
        assert remote.installation_state(base)!=remote.installation_state({**changed,key:value})
    changed['replication']['busy']=['migration']
    assert remote.installation_state(base)!=remote.installation_state(changed)
