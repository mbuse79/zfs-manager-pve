"""Resolve real guest config shapes, then exercise all-disk exclusion paths."""
import contextlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import pytest
import zfsm_guest_rules as rules
from zfsm_guest_identity import config_identity,cluster_identities
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('firmware_policy',ROOT/'src/libexec/guest_policy.py')
policy=importlib.util.module_from_spec(spec);spec.loader.exec_module(policy)

@pytest.fixture
def inventory(tmp_path,monkeypatch):
    storage=tmp_path/'storage.cfg'
    storage.write_text('zfspool: main-zfs\n    pool tank/data\nzfspool: firmware-zfs\n    pool fast/data\ndir: local\n    path /var/lib/vz\n')
    nodes=tmp_path/'nodes';vms=nodes/'fixture/qemu-server';vms.mkdir(parents=True)
    config=vms/'3000.conf'
    config.write_text('''name: firmware-fixture
meta: uid=abcdefghijklmnopqrst,rtime=1234
scsi0: main-zfs:vm-3000-disk-0,size=32G
scsi1: file=main-zfs:vm-3000-disk-1,size=64G
efidisk0: firmware-zfs:vm-3000-disk-2,efitype=4m,pre-enrolled-keys=1,size=4M
tpmstate0: firmware-zfs:vm-3000-disk-3,size=4M,version=v2.0
ide2: local:iso/fixture.iso,media=cdrom
unused0: main-zfs:vm-3000-disk-4
''')
    (vms/'3001.conf').write_text('scsi0: main-zfs:vm-3001-disk-0\n')
    monkeypatch.setattr(policy,'get_status',lambda *_:'running')
    owners=policy.resolve_all(storage,tmp_path/'lxc',vms)
    return list(owners.values()),nodes,config


def test_resolver_includes_firmware_and_skips_cdrom_unused(inventory):
    rows,_,_=inventory
    selected=[r for r in rows if r['vmid']==3000]
    assert {r['drive'] for r in selected}=={'scsi0','scsi1','efidisk0','tpmstate0'}
    assert all(r['disk_count']==4 and r['other_disks']==0 and r['can_create'] for r in selected)
    assert not any('disk-4' in r['dataset'] for r in rows)


def test_confirmed_exclusion_covers_all_zfs_disks_without_cleanup(inventory):
    rows,_,_=inventory
    cp=subprocess.run(['perl','-T','-I'+str(ROOT/'src'),str(ROOT/'tests/perl_mock_guest_firmware.pl')],
        env={**os.environ,'ZFSM_FIRMWARE_ROWS':json.dumps(rows)},capture_output=True,text=True,timeout=30)
    assert cp.returncode==0,cp.stdout+cp.stderr
    assert 'PASS:' in cp.stdout


@pytest.mark.parametrize('efi_name',['vm-3000-disk-2','vm-3000-disk-efivars'])
def test_persistent_rule_catches_unexcluded_firmware_only(inventory,monkeypatch,efi_name):
    _,nodes,config=inventory
    config.write_text(config.read_text().replace('vm-3000-disk-2',efi_name))
    inventory_rows=list(policy.resolve_all(nodes.parent/'storage.cfg',nodes.parent/'lxc',config.parent).values())
    identity=config_identity(config)
    def enrich(row):return {**row,'guest_identity':identity if row['vmid']==3000 else None}
    selected=[enrich(r) for r in inventory_rows]
    mapping={r['dataset']:r for r in inventory_rows}
    monkeypatch.setattr(rules.os,'geteuid',lambda:0)
    monkeypatch.setattr(rules.socket,'gethostname',lambda:'fixture')
    monkeypatch.setattr(rules,'local_lock',contextlib.nullcontext)
    monkeypatch.setattr(rules,'quorum',lambda:None)
    monkeypatch.setattr(rules,'rows',lambda:selected)
    monkeypatch.setattr(rules,'enrich',enrich)
    monkeypatch.setattr(rules,'cluster_identities',lambda:cluster_identities(nodes))
    monkeypatch.setattr(rules,'load',lambda:{identity['uid']:{'guest':'vm','rtime':identity['rtime']}})
    writes=[]
    def run(args):
        if args[:2]==['/usr/sbin/zfs','get']:
            return ('false\n' if mapping[args[-1]]['drive'].startswith('scsi') else 'true\n')*7
        if 'resolve' in args:return json.dumps(mapping[args[args.index('--dataset')+1]])
        assert args[:6]==['/usr/bin/python3','-I','/usr/lib/pve-zfs-manager/zfsm_guard.py','exec','--','set']
        assert all(p.endswith('=false') for p in args[6:-1])
        writes.append(args[-1]);return ''
    monkeypatch.setattr(rules,'run',run)
    result=rules.reconcile()
    assert set(result['changed'])==set(writes)=={'fast/data/'+efi_name,'fast/data/vm-3000-disk-3'}


def test_efivars_named_volume_and_physical_disk_are_separate(inventory,monkeypatch):
    _,nodes,config=inventory
    config.write_text('''name: firmware-fixture
meta: uid=abcdefghijklmnopqrst,rtime=1234
efidisk0: main-zfs:vm-3000-disk-efivars,pre-enrolled-keys=0,size=4M
ide0: main-zfs:vm-3000-disk-0,size=1850M
sata0: main-zfs:vm-3000-disk-1,size=80G
sata1: /dev/disk/by-id/ata-FIXTURE_DISK,size=2T
''')
    owners=policy.resolve_all(nodes.parent/'storage.cfg',nodes.parent/'lxc',config.parent)
    selected=[r for r in owners.values() if r['vmid']==3000]
    assert {r['drive'] for r in selected}=={'efidisk0','ide0','sata0'}
    assert any(r['dataset']=='tank/data/vm-3000-disk-efivars' for r in selected)
    assert all(r['disk_count']==3 and r['other_disks']==1 and r['can_create'] and not r['can_rollback'] for r in selected)
    cp=subprocess.run(['perl','-T','-I'+str(ROOT/'src'),str(ROOT/'tests/perl_mock_guest_firmware.pl')],
        env={**os.environ,'ZFSM_FIRMWARE_ROWS':json.dumps(list(owners.values())),
             'ZFSM_EXPECT_ROLES':json.dumps(['efidisk0','ide0','sata0'])},capture_output=True,text=True,timeout=30)
    assert cp.returncode==0,cp.stdout+cp.stderr


@pytest.mark.parametrize('drive,volume',[
    ('efidisk0','vm-3001-disk-efivars'),
    ('sata0','vm-3000-disk-efivars'),
    ('ide0','vm-3000-disk-efivars'),
    ('tpmstate0','vm-3000-disk-efivars'),
    ('efidisk0','subvol-3000-disk-efivars'),
])
def test_efivars_wrong_owner_or_drive_kind_stops(inventory,drive,volume):
    _,nodes,config=inventory
    config.write_text(f'{drive}: main-zfs:{volume},size=4M\n')
    with pytest.raises(policy.PolicyError):
        policy.resolve_all(nodes.parent/'storage.cfg',nodes.parent/'lxc',config.parent)


def test_lxc_cannot_adopt_efivars_name(inventory):
    _,nodes,_=inventory
    lxcs=nodes.parent/'lxc';lxcs.mkdir();(lxcs/'3000.conf').write_text('rootfs: main-zfs:subvol-3000-disk-efivars\n')
    with pytest.raises(policy.PolicyError):policy.resolve_all(nodes.parent/'storage.cfg',lxcs,nodes/'fixture/qemu-server')


@pytest.mark.parametrize('name',['vm-3000-disk-efivars-old','vm-3000-disk-efi','vm-3000-disk-nvram'])
def test_efi_exception_does_not_adopt_other_nonnumeric_names(inventory,name):
    _,nodes,config=inventory
    config.write_text('efidisk0: main-zfs:'+name+'\nscsi0: main-zfs:vm-3000-disk-0\n')
    owners=policy.resolve_all(nodes.parent/'storage.cfg',nodes.parent/'lxc',config.parent)
    selected=[r for r in owners.values() if r['vmid']==3000]
    assert len(selected)==1 and selected[0]['drive']=='scsi0' and selected[0]['other_disks']==1
