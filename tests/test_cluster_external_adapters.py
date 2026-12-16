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


def zsync_service_fixture(tmp_path,monkeypatch,command=None):
    unit=tmp_path/'etc/systemd/system/node-zsync-production.service';unit.parent.mkdir(parents=True)
    unit.write_text('[Unit]\nDescription=Fixture Zsync\n[Service]\nType=oneshot\nExecStart='+ (command or '/opt/zsync/bashclub-zsync -c /opt/zsync/production.conf')+'\nTimeoutStartSec=0\nNice=10\n')
    conf=tmp_path/'opt/zsync/production.conf';conf.parent.mkdir(parents=True)
    conf.write_text('source=local\ntarget=backup/replication/production\ntag=bashclub:zsync\nsnapshot_filter="hourly=24|daily=7|weekly=2|monthly=1"\nsource_bookmark=0\nsource_hold=0\n')
    # Inject only file ownership transport. Parsing is exercised without sourcing
    # any shell file; real filesystem checks have their own negative test below.
    monkeypatch.setattr(ext,'bounded_config',lambda p:p.read_text())
    monkeypatch.setattr(ext,'trusted_program',lambda p:None)
    return unit,conf


def test_literal_service_config_outside_etc_discovers_target_and_protects_chain(tmp_path,monkeypatch):
    unit,conf=zsync_service_fixture(tmp_path,monkeypatch)
    names=[{'name':DS},{'name':'backup/replication/production/data'}]
    result=ext.discover(names,root=tmp_path,run=lambda args:DS+'\tall\nbackup/replication/production/data\t-')
    assert result['verified_services']==[unit.name] and not result['unknown']
    assert result['configurations']==['production.conf']
    assert ext.selected('backup/replication/production/data',result['scopes'],'target')
    ev=evidence();ev['external_adapter']=result;ev['native_jobs']=[]
    assert native.external_prune_protected(DS,ev)
    assert native.check(DS,'snapshot',ev,'zfs-auto-snap_hourly-new')['role']=='active'
    for action in ('prune','delete','rollback'):
        with pytest.raises(ctl.ControlError):native.check(DS,action,ev,'zfs-auto-snap_hourly-existing')
    assert not native.external_prune_protected('other/data',ev)


@pytest.mark.parametrize('command',[
    '/bin/bash -c /opt/zsync/run.sh',
    '/opt/zsync/bashclub-zsync -c ${CONFIG}',
    '/opt/zsync/bashclub-zsync -c /opt/../secrets.conf',
    '/opt/zsync/bashclub-zsync -c /opt/zsync/production.conf --other',
])
def test_unrecognized_service_stays_unverified(tmp_path,monkeypatch,command):
    zsync_service_fixture(tmp_path,monkeypatch,command)
    result=ext.discover([],root=tmp_path)
    assert result['unknown'] and not result['verified_services']


@pytest.mark.parametrize('change',['dropin','remote','missing','dynamic','extra-exec','environment'])
def test_service_config_ambiguity_fails_closed(tmp_path,monkeypatch,change):
    unit,conf=zsync_service_fixture(tmp_path,monkeypatch)
    if change=='dropin':
        folder=unit.parent/(unit.name+'.d');folder.mkdir();(folder/'override.conf').write_text('[Service]\nExecStart=/other')
    elif change=='remote':conf.write_text(conf.read_text().replace('source=local','source=remote'))
    elif change=='missing':conf.unlink()
    elif change=='dynamic':conf.write_text(conf.read_text()+'target=$(touch /tmp/never-executed)\n')
    elif change=='extra-exec':unit.write_text(unit.read_text()+'ExecStartPre=/other\n')
    elif change=='environment':unit.write_text(unit.read_text()+'EnvironmentFile=/other\n')
    result=ext.discover([],root=tmp_path)
    assert result['unknown'] and not result['verified_services']


def test_unsafe_program_rejected_before_authorization(tmp_path,monkeypatch):
    class FixtureFiles:
        def __init__(self,root):pass
        def directory(self):pass
    monkeypatch.setattr(ctl,'Files',FixtureFiles)
    p=tmp_path/'program';p.write_text('not executed');p.chmod(0o777)
    with pytest.raises(ctl.ControlError,match='Unsafe'):ext.trusted_program(p)
    link=tmp_path/'link';link.symlink_to(p)
    with pytest.raises(ctl.ControlError,match='Unsafe'):ext.trusted_program(link)


def template_fixture(tmp_path,monkeypatch):
    unit=tmp_path/'etc/systemd/system/zsync-autorun@.service';unit.parent.mkdir(parents=True)
    unit.write_text('[Service]\nType=oneshot\nExecStart=/opt/zsync/bashclub-zsync -c /etc/bashclub/%i.conf\n')
    monkeypatch.setattr(ext,'bounded_config',lambda p:p.read_text())
    monkeypatch.setattr(ext,'trusted_program',lambda p:None)
    return unit


def test_unused_template_is_not_an_unknown_replication_job(tmp_path,monkeypatch):
    template_fixture(tmp_path,monkeypatch)
    assert ext.discover([],root=tmp_path)['unknown']==[]
    assert native.external_overlap(root=tmp_path)==[]


@pytest.mark.parametrize('dependency',['wants','requires'])
def test_enabled_instance_via_template_stays_protected(tmp_path,monkeypatch,dependency):
    unit=template_fixture(tmp_path,monkeypatch)
    folder=unit.parent/('fixture.target.'+dependency);folder.mkdir()
    (folder/'zsync-autorun@production.service').symlink_to('../'+unit.name)
    result=ext.discover([],root=tmp_path)
    assert result['unknown'][0]['service']=='zsync-autorun@production.service'
    assert native.external_overlap(root=tmp_path)==['zsync-autorun@production.service']


@pytest.mark.parametrize('kind',['loaded','installed'])
def test_runtime_or_installed_instance_cannot_be_hidden_by_skipping_template(tmp_path,monkeypatch,kind):
    unit=template_fixture(tmp_path,monkeypatch)
    monkeypatch.setattr(ext,'systemd_locations',lambda root:[unit.parent])
    calls=[]
    def run(args):
        calls.append(args)
        if args[1]=='list-units':return json.dumps([{'unit':'zsync-autorun@production.service'}] if kind=='loaded' else [])
        assert args[1]=='list-unit-files'
        return json.dumps([{'unit_file':'zsync-autorun@production.service'}] if kind=='installed' else [])
    result=ext.discover([],root=Path('/'),run=run)
    assert result['unknown'][0]['service']=='zsync-autorun@production.service'
    assert len(calls)==2


def test_runtime_template_without_instances_uses_both_inventories(tmp_path,monkeypatch):
    unit=template_fixture(tmp_path,monkeypatch);monkeypatch.setattr(ext,'systemd_locations',lambda root:[unit.parent])
    calls=[]
    def run(args):
        calls.append(args[1]);return json.dumps([{'unit_file':unit.name}]) if args[1]=='list-unit-files' else '[]'
    assert not ext.service_units(Path('/'),run)
    assert calls==['list-units','list-unit-files']


def test_failed_instance_inventory_does_not_authorize_deletion(tmp_path,monkeypatch):
    unit=template_fixture(tmp_path,monkeypatch);monkeypatch.setattr(ext,'systemd_locations',lambda root:[unit.parent])
    def unavailable(args):raise ctl.ControlError('systemd query failed')
    with pytest.raises(ctl.ControlError,match='systemd query failed'):ext.service_units(Path('/'),unavailable)
    with pytest.raises(ctl.ControlError):ext.service_units(Path('/'),lambda args:'{}')


def test_unused_template_does_not_remove_tagged_source_protection(tmp_path,monkeypatch):
    template_fixture(tmp_path,monkeypatch)
    result=ext.discover([{'name':DS}],root=tmp_path,run=lambda args:DS+'\tall')
    assert not result['unknown'] and ext.selected(DS,result['scopes'],'source')
    ev=evidence();ev['external_adapter']=result;ev['external']=[];ev['native_jobs']=[]
    with pytest.raises(ctl.ControlError,match='chain protected'):native.check(DS,'delete',ev,'zfs-auto-snap_daily-old')
