import json
from pathlib import Path
import pytest
import zfsm_control as ctl
import zfsm_external as ext
from test_cluster_native_safety import DS,evidence
import zfsm_replication as native


def test_zrm_preview4_schema_scopes_without_exporting_guest_configuration(tmp_path,monkeypatch):
    root=tmp_path;state=root/'var/lib/pve-zfs-replication-manager'
    jid='zrm-123456abcdef'
    (state/'definitions').mkdir(parents=True);(state/'managed').mkdir()
    definition={'schema_version':1,'id':jid,'guest':'qemu/430','source':DS,'source_guid':'10','target':'backup/zrm-job','config_sha256':'redacted'}
    (state/'definitions'/(jid+'.json')).write_text(json.dumps(definition))
    (state/'managed'/(jid+'.json')).write_text(json.dumps({'id':jid,'guest':'qemu/430','target':'backup/zrm-job','phase':'verified','config':'DO NOT EXPORT'}))
    # Schema fixtures deliberately inject only file transport; real ownership
    # verification remains in control.Files and its separate root-only tests.
    class FixtureFiles:
        def __init__(self,root):self.root=root
        def directory(self):pass
        def read(self,name):return json.loads((self.root/name).read_text())
    monkeypatch.setattr(ctl,'Files',FixtureFiles)
    result=ext.zrm_inventory(root)
    assert result['present'] and not result['unknown'] and len(result['scopes'])==2
    assert 'DO NOT EXPORT' not in json.dumps(result) and 'config_sha256' not in json.dumps(result)
    ev=evidence();ev['external_adapter']=result
    with pytest.raises(ctl.ControlError,match='overlap'):native.check(DS,'snapshot',ev,'zfs-auto-snap_daily-test')
    ev['native_jobs']=[]
    assert native.check(DS,'snapshot',ev,'zfs-auto-snap_daily-test')['role']=='active'
    assert native.check(DS,'prune',ev,'zfs-auto-snap_daily-test')['role']=='active'
    with pytest.raises(ctl.ControlError,match='chain protected'):native.check(DS,'rollback',ev,'zfs-auto-snap_daily-test')
    ev['external_adapter']['scopes'].append({'kind':'source','dataset':DS,'product':'bashclub-zsync'})
    with pytest.raises(ctl.ControlError,match='chain protected'):native.check(DS,'prune',ev,'zfs-auto-snap_daily-test')


def test_zrm_and_native_snapshots_always_protected():
    ev=evidence()
    for snap in ('__replicate_430-0_123','zrm-set-123-1234abcd','zrm123456abcdef-20261212','zfs-auto-snap_zrm123456abcdef-test'):
        with pytest.raises(ctl.ControlError):native.check(DS,'prune',ev,snap)


def test_zsync_tag_inheritance_and_disabled_selection(tmp_path):
    names=[{'name':'rpool/data'},{'name':DS},{'name':'backup/zsync'}]
    def run(args):return '\n'.join([names[0]['name']+'\tfalse',names[1]['name']+'\tall',names[2]['name']+'\t-'])
    data=ext.discover(names,root=tmp_path,run=run)
    assert data['scopes']==[{'kind':'source','dataset':DS,'product':'bashclub-zsync','tag':'bashclub:zsync'}]
    with pytest.raises(ctl.ControlError,match='Incomplete'):ext.discover(names,root=tmp_path,run=lambda a:'')


def test_new_or_unknown_zrm_schema_is_not_silently_empty(tmp_path,monkeypatch):
    state=tmp_path/'var/lib/pve-zfs-replication-manager';(state/'definitions').mkdir(parents=True)
    (state/'definitions/zrm-123456abcdef.json').write_text('{}')
    class FixtureFiles:
        def __init__(self,root):pass
        def directory(self):pass
        def read(self,name):return {'schema_version':999}
    monkeypatch.setattr(ctl,'Files',FixtureFiles)
    assert ext.zrm_inventory(tmp_path)['unknown']
