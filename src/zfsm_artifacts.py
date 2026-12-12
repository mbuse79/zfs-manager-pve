"""Detached Ed25519 artifact attestations and explicit root-pinned trust.

A hash is integrity, not authenticity. Automatic rollout never trusts an unsigned
GitHub checksum or a key shipped inside the artifact being verified.
"""
import base64
import hashlib
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile

import zfsm_control as ctl

FIELDS={'schema','version','build_id','archive_sha256','deb_sha256','runtime','validated'}


def manifest(raw):
    value=ctl.strict_json(raw)
    if set(value)!=FIELDS or value['schema']!=1 or value['validated'] is not True:raise ctl.ControlError('Validated artifact attestation required')
    if not re.fullmatch(r'[0-9][A-Za-z0-9.+~:-]{0,80}',value['version']):raise ctl.ControlError('Invalid artifact version')
    if not re.fullmatch('[a-f0-9]{40,64}',value['build_id']):raise ctl.ControlError('Invalid build identity')
    if any(not re.fullmatch('[a-f0-9]{64}',value[k]) for k in ('archive_sha256','deb_sha256')):raise ctl.ControlError('Invalid artifact digest')
    if not isinstance(value['runtime'],dict) or not value['runtime'] or len(value['runtime'])>2000:raise ctl.ControlError('Complete runtime manifest required')
    for path,sha in value['runtime'].items():
        if not re.fullmatch(r'(?:(?:usr/lib/pve-zfs-manager|usr/sbin)/[A-Za-z0-9_./-]+|lib/systemd/system/pve-zfs-manager-[A-Za-z0-9_.-]+)',path) or '..' in Path(path).parts or not re.fullmatch('[a-f0-9]{64}',sha):raise ctl.ControlError('Invalid runtime manifest path/hash')
    required={'usr/lib/pve-zfs-manager/zfsm_safety.py','usr/lib/pve-zfs-manager/universal.py','usr/lib/pve-zfs-manager/BUILD.json','usr/lib/pve-zfs-manager/zfs-auto-snapshot','lib/systemd/system/pve-zfs-manager-guest-rules.service','lib/systemd/system/pve-zfs-manager-guest-rules.timer'}
    if not required.issubset(value['runtime']):raise ctl.ControlError('Incomplete runtime attestation')
    return value


def public_der(pem):
    p=subprocess.run(['/usr/bin/openssl','pkey','-pubin','-outform','DER'],input=pem,capture_output=True,timeout=10)
    if p.returncode or len(p.stdout)!=44 or p.stdout[:12]!=bytes.fromhex('302a300506032b6570032100'):raise ctl.ControlError('Only Ed25519 public keys accepted')
    return p.stdout


def verify(raw,signature,pem,expected_fingerprint):
    value=manifest(raw)
    fingerprint=hashlib.sha256(public_der(pem)).hexdigest()
    if fingerprint!=expected_fingerprint:raise ctl.ControlError('Untrusted signing key fingerprint')
    if len(signature)!=64:raise ctl.ControlError('Invalid Ed25519 signature')
    with tempfile.TemporaryDirectory(prefix='zfsm-signature-') as name:
        root=Path(name);os.chmod(root,0o700)
        for file,data in [('key',pem),('manifest',raw),('sig',signature)]:
            (root/file).write_bytes(data);(root/file).chmod(0o600)
        p=subprocess.run(['/usr/bin/openssl','pkeyutl','-verify','-pubin','-inkey',str(root/'key'),'-rawin','-in',str(root/'manifest'),'-sigfile',str(root/'sig')],capture_output=True,timeout=10)
        if p.returncode:raise ctl.ControlError('Artifact signature verification failed')
    return value


def trust_key(pem,fingerprint,files=None):
    if os.geteuid()!=0:raise ctl.ControlError('Root required')
    actual=hashlib.sha256(public_der(pem)).hexdigest()
    if not re.fullmatch('[a-f0-9]{64}',fingerprint) or actual!=fingerprint:raise ctl.ControlError('Explicit independently verified public key fingerprint required')
    ctl.quorum();files=files or ctl.Files()
    with ctl.Lease(files).hold('key-trust'), ctl.cluster_lock():files.write('artifact-trust.json',{'schema':1,'fingerprint':actual,'pem':pem.decode('ascii')})
    ctl.audit('artifact-key-trusted',{'fingerprint':actual})
    return actual


def trusted_verify(raw,signature,files=None):
    trust=(files or ctl.Files()).read('artifact-trust.json')
    if not trust:raise ctl.ControlError('No operator-pinned artifact signing key')
    return verify(raw,signature,trust['pem'].encode('ascii'),trust['fingerprint'])


def runtime_check(expected,root=Path('/')):
    drift=[]
    for relative,sha in expected.items():
        p=root/relative
        try:
            fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
            with os.fdopen(fd,'rb') as f:
                m=os.fstat(f.fileno())
                if not stat.S_ISREG(m.st_mode) or m.st_uid!=0 or m.st_mode&0o022 or m.st_size>16_000_000:raise ctl.ControlError('Unsafe runtime file')
                if hashlib.sha256(f.read(16_000_001)).hexdigest()!=sha:drift.append(relative)
        except (OSError,ctl.ControlError):drift.append(relative)
    # Detect unlisted executable runtime files as drift too. Mutable caches are
    # excluded; files added by another package are never silently removed.
    runtime=root/'usr/lib/pve-zfs-manager'
    for p in runtime.rglob('*'):
        if p.is_file() and p.suffix in ('.py','.pm') and p.relative_to(root).as_posix() not in expected:drift.append(p.relative_to(root).as_posix())
    return sorted(set(drift))
