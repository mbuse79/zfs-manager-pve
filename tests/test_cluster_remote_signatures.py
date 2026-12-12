import base64,copy,hashlib,json,subprocess
from pathlib import Path
import pytest
import zfsm_artifacts as artifacts
import zfsm_fleet as fleet


def test_actual_remote_worker_signature_checks_before_package_execution(tmp_path):
    namespace={'__name__':'isolated_remote_fixture'}
    program=fleet.source().removesuffix('\nfleet_main()\n')
    exec(compile(program,'trusted-remote-helper','exec'),namespace)
    key=tmp_path/'key';pub=tmp_path/'pub';raw=tmp_path/'release';sig=tmp_path/'sig'
    subprocess.run(['openssl','genpkey','-algorithm','ED25519','-out',str(key)],check=True,capture_output=True)
    subprocess.run(['openssl','pkey','-in',str(key),'-pubout','-out',str(pub)],check=True,capture_output=True)
    data=b'isolation fixture; never a package'
    runtime={p:'a'*64 for p in ('usr/lib/pve-zfs-manager/zfsm_safety.py','usr/lib/pve-zfs-manager/universal.py','usr/lib/pve-zfs-manager/BUILD.json','usr/lib/pve-zfs-manager/zfs-auto-snapshot','lib/systemd/system/pve-zfs-manager-guest-rules.service','lib/systemd/system/pve-zfs-manager-guest-rules.timer')}
    meta={'schema':1,'version':'1.2.0~rc5','build_id':'b'*40,'archive_sha256':hashlib.sha256(data).hexdigest(),'deb_sha256':'c'*64,'validated':True,'runtime':runtime}
    raw.write_text(json.dumps(meta));subprocess.run(['openssl','pkeyutl','-sign','-inkey',str(key),'-rawin','-in',str(raw),'-out',str(sig)],check=True,capture_output=True)
    trust={'pem':pub.read_text(),'fingerprint':hashlib.sha256(artifacts.public_der(pub.read_bytes())).hexdigest()}
    namespace['fleet_read']=lambda p:trust
    namespace['fleet_root']=lambda:tmp_path
    receipt={'meta':meta,'manifest':base64.b64encode(raw.read_bytes()).decode(),'signature':base64.b64encode(sig.read_bytes()).decode()}
    assert namespace['fleet_verify'](receipt,data)==meta
    with pytest.raises(ValueError,match='checksum'):namespace['fleet_verify'](receipt,data+b'tamper')
    bad=copy.deepcopy(receipt);bad['meta']['version']='9.0'
    with pytest.raises(ValueError,match='attestation'):namespace['fleet_verify'](bad,data)
    bad=copy.deepcopy(receipt);bad['signature']=base64.b64encode(b'0'*64).decode()
    with pytest.raises(ValueError,match='signature failure'):namespace['fleet_verify'](bad,data)
    trust['fingerprint']='0'*64
    with pytest.raises(ValueError,match='Pinned signing key mismatch'):namespace['fleet_verify'](receipt,data)
