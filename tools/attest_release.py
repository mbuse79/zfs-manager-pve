#!/usr/bin/env python3
"""Sign an already tested distribution; never generate/import trust on a host."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path,PurePosixPath
import stat
import subprocess
import sys
import tarfile
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import zfsm_artifacts as artifacts
import zfsm_cluster_remote as remote


def run(args):return subprocess.check_output(args,timeout=60)


def attest(archive,deb,key,build_id,validation,output):
    report=json.loads(validation.read_text())
    if report.get('tests_passed') is not True or report.get('source_commit')!=build_id:raise ValueError('Passing validation report for this exact source build required')
    m=key.lstat()
    if not stat.S_ISREG(m.st_mode) or m.st_uid!=os.geteuid() or m.st_mode&0o077:raise ValueError('Private signing key must be owner-only and owned by the build user')
    package=run(['dpkg-deb','-f',str(deb),'Package']).decode().strip()
    version=run(['dpkg-deb','-f',str(deb),'Version']).decode().strip()
    if package!='pve-zfs-manager':raise ValueError('Unexpected package')
    blob=archive.read_bytes();sha=hashlib.sha256(blob).hexdigest();debsha=hashlib.sha256(deb.read_bytes()).hexdigest()
    with tempfile.TemporaryDirectory(prefix='zfsm-attest-') as name:
        expanded=Path(name);remote.unpack(blob,sha,expanded)
        bundled=expanded/('pve-zfs-manager_'+version+'_all.deb')
        if hashlib.sha256(bundled.read_bytes()).hexdigest()!=debsha:raise ValueError('Archive/DEB mismatch')
    raw=run(['dpkg-deb','--fsys-tarfile',str(deb)])
    if len(raw)>remote.MAX_EXPANDED:raise ValueError('Package runtime too large')
    runtime={};build=None
    with tarfile.open(fileobj=io.BytesIO(raw)) as t:
        for member in t.getmembers():
            name=member.name.removeprefix('./')
            if not member.isfile():continue
            if not (name.startswith('usr/lib/pve-zfs-manager/') or name.startswith('usr/sbin/') or name.startswith('lib/systemd/system/pve-zfs-manager-')):continue
            path=PurePosixPath(name)
            if path.is_absolute() or '..' in path.parts or path.as_posix()!=name or name in runtime or member.size>16_000_000:raise ValueError('Unsafe runtime path')
            content=t.extractfile(member).read();runtime[name]=hashlib.sha256(content).hexdigest()
            if name=='usr/lib/pve-zfs-manager/BUILD.json':build=json.loads(content)
    if not build or build.get('build_id')!=build_id or build.get('version')!=version:raise ValueError('Package build identity mismatch')
    meta={'schema':1,'version':version,'build_id':build_id,'archive_sha256':sha,'deb_sha256':debsha,'runtime':runtime,'validated':True}
    raw=(json.dumps(meta,sort_keys=True,separators=(',',':'))+'\n').encode();artifacts.manifest(raw)
    output.mkdir(parents=True,exist_ok=True)
    for name in ('release.json','release.sig','release.pub','release-fingerprint.txt','release-validation.json'):
        if (output/name).exists():raise ValueError('Immutable attestation output already exists: '+name)
    manifest=output/'release.json';manifest.write_bytes(raw)
    pub=run(['openssl','pkey','-in',str(key),'-pubout']);der=artifacts.public_der(pub);fingerprint=hashlib.sha256(der).hexdigest()
    (output/'release.pub').write_bytes(pub)
    subprocess.run(['openssl','pkeyutl','-sign','-inkey',str(key),'-rawin','-in',str(manifest),'-out',str(output/'release.sig')],check=True,capture_output=True,timeout=30)
    artifacts.verify(raw,(output/'release.sig').read_bytes(),pub,fingerprint)
    (output/'release-fingerprint.txt').write_text(fingerprint+'\n')
    (output/'release-validation.json').write_text(json.dumps(report,indent=2)+'\n')
    return {'version':version,'build_id':build_id,'sha256':sha,'signer_fingerprint':fingerprint,'runtime_files':len(runtime)}


def main():
    p=argparse.ArgumentParser();p.add_argument('--archive',type=Path,required=True);p.add_argument('--deb',type=Path,required=True);p.add_argument('--private-key',type=Path,required=True);p.add_argument('--build-id',required=True);p.add_argument('--validation-report',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    print(json.dumps(attest(a.archive,a.deb,a.private_key,a.build_id,a.validation_report,a.output),indent=2))

if __name__=='__main__':main()
