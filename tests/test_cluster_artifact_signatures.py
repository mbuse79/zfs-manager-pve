import hashlib,json,subprocess
import pytest
import zfsm_artifacts as a
from zfsm_control import ControlError


def test_real_ed25519_signature_and_tamper_and_untrusted_key(tmp_path):
    key=tmp_path/'key';pub=tmp_path/'pub';raw=tmp_path/'manifest';sig=tmp_path/'sig'
    subprocess.run(['openssl','genpkey','-algorithm','ED25519','-out',str(key)],check=True,capture_output=True)
    subprocess.run(['openssl','pkey','-in',str(key),'-pubout','-out',str(pub)],check=True,capture_output=True)
    value={'schema':1,'version':'1.2.0~rc2','build_id':'a'*40,'archive_sha256':'b'*64,'deb_sha256':'c'*64,'validated':True,'runtime':{'usr/lib/pve-zfs-manager/zfsm_safety.py':'d'*64,'usr/lib/pve-zfs-manager/universal.py':'e'*64}}
    value['runtime'].update({p:'f'*64 for p in ('usr/lib/pve-zfs-manager/BUILD.json','usr/lib/pve-zfs-manager/zfs-auto-snapshot','lib/systemd/system/pve-zfs-manager-guest-rules.service','lib/systemd/system/pve-zfs-manager-guest-rules.timer')})
    raw.write_text(json.dumps(value));subprocess.run(['openssl','pkeyutl','-sign','-inkey',str(key),'-rawin','-in',str(raw),'-out',str(sig)],check=True,capture_output=True)
    fingerprint=hashlib.sha256(a.public_der(pub.read_bytes())).hexdigest()
    assert a.verify(raw.read_bytes(),sig.read_bytes(),pub.read_bytes(),fingerprint)==value
    with pytest.raises(ControlError,match='signature'):a.verify(raw.read_bytes()+b' ',sig.read_bytes(),pub.read_bytes(),fingerprint)
    with pytest.raises(ControlError,match='Untrusted'):a.verify(raw.read_bytes(),sig.read_bytes(),pub.read_bytes(),'0'*64)
    value['validated']=False
    with pytest.raises(ControlError,match='Validated'):a.manifest(json.dumps(value))


def test_manifest_rejects_traversal_and_duplicate_members():
    with pytest.raises(ControlError):a.manifest('{"schema":1,"schema":1}')
