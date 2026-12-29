import contextlib,copy,importlib.util
from pathlib import Path
import pytest
import zfsm_control as ctl
import zfsm_fleet as fleet
from test_cluster_fleet import Files


def setup(monkeypatch,change=False):
    files=Files();files.write('mutation-lease.json',{'id':'a'*32,'owner':'pve4','status':'recovery_required','expires':1})
    turns=[]
    def roster():
        turns.append(1)
        names=['pve4','pve','pve2'] if len(turns)%2 else ['pve2','pve4','pve']
        return {'nodes':[{'name':name,'online':True} for name in names]}
    def send(node,*args):
        return {'version':'changed' if change and len(turns)>1 and node=='pve' else '1.2.0','build_id':'b'*40,'healthy':True,'audit':'','owner_alive':False,'transaction_active':False}
    monkeypatch.setattr(ctl,'quorum',roster);monkeypatch.setattr(ctl,'Files',lambda *args:files)
    monkeypatch.setattr(ctl,'cluster_lock',contextlib.nullcontext);monkeypatch.setattr(ctl,'audit',lambda *args:None)
    monkeypatch.setattr(ctl,'node_name',lambda:'pve4')
    original=fleet.recovery_evidence
    monkeypatch.setattr(fleet,'recovery_evidence',lambda:original(transport=send,files=files))
    return files


def test_recovery_preview_survives_reordered_members_but_not_changed_version(monkeypatch):
    files=setup(monkeypatch)
    plan=fleet.recovery_preview()
    assert [r['node'] for r in plan['preview']['nodes']]==['pve','pve2','pve4']
    assert fleet.recover(plan['plan'])['status']=='recovered'


def test_recovery_preview_still_rejects_changed_evidence(monkeypatch):
    files=setup(monkeypatch,change=True);plan=fleet.recovery_preview()
    with pytest.raises(ctl.ControlError,match='Preview changed'):fleet.recover(plan['plan'])
    assert files.read('mutation-lease.json')['status']=='recovery_required'


def helper():
    path=Path(__file__).resolve().parents[1]/'tools/recover_ordered_preview.py'
    spec=importlib.util.spec_from_file_location('ordered_helper',path);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize('change',[False,True])
def test_one_shot_helper_uses_real_recovery_guards_and_never_ignores_changed_state(monkeypatch,change):
    files=setup(monkeypatch,change);module=helper();monkeypatch.setattr(module.os,'geteuid',lambda:0)
    original=fleet.recovery_evidence
    # Emulate the old version's unstable list order, retaining every field.
    calls=[]
    def legacy():
        evidence=original();calls.append(1)
        if len(calls)%2:evidence['nodes'].reverse()
        return evidence
    monkeypatch.setattr(fleet,'recovery_evidence',legacy)
    if change:
        with pytest.raises(ctl.ControlError,match='Preview changed'):module.main(['--expected-lease','a'*32,'--confirm'])
        assert files.read('mutation-lease.json')['status']=='recovery_required'
    else:
        assert module.main(['--expected-lease','a'*32,'--confirm'])==0
        assert files.read('mutation-lease.json')['status']=='recovered'
    assert fleet.recovery_evidence is legacy and len(calls)==2


@pytest.mark.parametrize('bad',['lease','owner','health'])
def test_one_shot_helper_refuses_wrong_lease_owner_or_unhealthy_node(monkeypatch,bad):
    files=setup(monkeypatch);module=helper();monkeypatch.setattr(module.os,'geteuid',lambda:0)
    original=fleet.recovery_evidence
    def evidence():
        value=original()
        if bad=='lease':value['lease']['id']='b'*32
        elif bad=='owner':value['lease']['owner']='other'
        else:value['nodes'][0]['healthy']=False
        return value
    monkeypatch.setattr(fleet,'recovery_evidence',evidence)
    with pytest.raises(ctl.ControlError):module.main(['--expected-lease','a'*32,'--confirm'])
    assert files.read('mutation-lease.json')['status']=='recovery_required'
