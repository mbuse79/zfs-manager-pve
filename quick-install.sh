#!/usr/bin/env bash
# BuMaVory ZFSM 1.2.0. AGPL-3.0-only. Signed complete distribution.
set -Eeuo pipefail
exec python3 - "$@" <<'PYQUICK'
import argparse,hashlib,json,os,re,subprocess,sys,tempfile,urllib.request
from pathlib import Path
BASE='https://github.com/mbuse79/zfs-manager-pve/releases/download/v1.2.0/'
ZIP_URL=BASE+'BuMaVory-ZFS-Manager-1.2.0.zip'
BOOT_URL=BASE+'bootstrap-1.2.0.sh'
BOOT_SHA='9f76bd0e12803360503c62fea03716797ad3b492343957444089843d98ce2444'
KEY_PIN='2ec7e347402d02d370d2d6318070a5adfef9d084ea073a57713c82bf3408068f'


def fetch(url,path,limit):
    with urllib.request.urlopen(url,timeout=60) as response:
        if not response.url.startswith('https://'):raise ValueError('HTTPS required / HTTPS erforderlich')
        raw=response.read(limit+1)
    if len(raw)>limit:raise ValueError('Download too large / Download zu gross')
    path.write_bytes(raw);path.chmod(0o600)
    return raw


def release_metadata(root):
    pub=fetch(BASE+'release.pub',root/'pub',4096)
    raw=fetch(BASE+'release.json',root/'manifest',2_000_000)
    signature=fetch(BASE+'release.sig',root/'sig',1024)
    der=subprocess.check_output(['/usr/bin/openssl','pkey','-pubin','-in',str(root/'pub'),'-outform','DER'])
    if len(der)!=44 or hashlib.sha256(der).hexdigest()!=KEY_PIN:raise ValueError('Release key mismatch / Falscher Release-Schluessel')
    if len(signature)!=64:raise ValueError('Invalid signature')
    subprocess.run(['/usr/bin/openssl','pkeyutl','-verify','-pubin','-inkey',str(root/'pub'),'-rawin','-in',str(root/'manifest'),'-sigfile',str(root/'sig')],check=True)
    data=json.loads(raw)
    if data.get('version')!='1.2.0' or data.get('validated') is not True or not re.fullmatch('[a-f0-9]{64}',data.get('archive_sha256','')) or not re.fullmatch('[a-f0-9]{40,64}',data.get('build_id','')):raise ValueError('Unexpected signed release')
    return data


def main(argv=None):
    parser=argparse.ArgumentParser(description='ZFSM 1.2.0 signed complete installer')
    group=parser.add_mutually_exclusive_group()
    group.add_argument('--check-only',action='store_true');group.add_argument('--download-only',action='store_true')
    parser.add_argument('--lang',choices=('de','en'),default='de')
    args=parser.parse_args(argv)
    if os.geteuid()!=0:raise ValueError('root required / Root erforderlich')
    p=subprocess.run(['pveversion'],capture_output=True,text=True,check=True)
    if not re.match(r'^pve-manager/9\.[0-9]+\.[0-9]+/',p.stdout):raise ValueError('PVE 9.x required')
    with tempfile.TemporaryDirectory(prefix='zfsm-1.2.0-') as name:
        root=Path(name);meta=release_metadata(root)
        if args.download_only:
            fd,name=tempfile.mkstemp(prefix='BuMaVory-ZFS-Manager-1.2.0-',suffix='.zip');os.close(fd);path=Path(name)
            try:
                raw=fetch(ZIP_URL,path,100*1024*1024)
                if hashlib.sha256(raw).hexdigest()!=meta['archive_sha256']:raise ValueError('ZIP checksum mismatch')
            except BaseException:path.unlink(missing_ok=True);raise
            print(path);return 0
        path=root/'bootstrap.sh';raw=fetch(BOOT_URL,path,1024*1024)
        if hashlib.sha256(raw).hexdigest()!=BOOT_SHA:raise ValueError('Bootstrap checksum mismatch; no execution')
        cmd=['bash',str(path),ZIP_URL,meta['archive_sha256'],'--lang',args.lang]
        if args.check_only:cmd.append('--check-only')
        return subprocess.run(cmd).returncode


if __name__=='__main__':
    try:raise SystemExit(main())
    except (ValueError,OSError,subprocess.SubprocessError) as exc:print('STOP: '+str(exc),file=sys.stderr);raise SystemExit(1)
PYQUICK
