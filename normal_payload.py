#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Private normal-build prototype. No installation, signing, upload or publication.
Consumes independently verified source and gate-rendered artifact map. Public release-cycle pins
verify actual source and receipts; the builder never signs, uploads, or grants runtime capability.
"""
import json, os, re, stat, tempfile, subprocess, hashlib
from pathlib import Path
from full_payload_check import check, normalized, need, sha
PRODUCTS={
'pve-zfs-manager':{'manager_patch.py','PVE/API2/ZFSSnapshotViewer.pm','zfsm_cli.py','readonly_preview.py'},
'pve-zfs-replication-manager':{'dashboard.js','PVE/API2/ZFSReplicationManager.pm','cli_entry.py','readonly_preview.py'},
}
def expected(source,product,version,maintainer,commit,rendered):
    need(product in PRODUCTS and re.fullmatch(r'[0-9]+(?:\.[0-9]+){2}(?:-[a-z]+[0-9]+)?',version),'normal version required')
    need(re.fullmatch('[a-f0-9]{40}',commit) and len(set(commit))>6,'commit identity')
    need(re.fullmatch(r'[^<>]+ <[A-Za-z0-9._+-]+@[A-Za-z0-9.-]+\.[a-z]{2,}>',maintainer),'maintainer')
    root=source/'package'
    need(root.is_dir() and not root.is_symlink(),'canonical package tree required')
    result={'data':{},'control':{}}
    total=0
    for p in sorted(root.rglob('*')):
        s=p.lstat(); n=p.relative_to(root).as_posix()
        need(normalized(n)==n and not set(Path(n).parts)&{'.git','__pycache__','.ssh','.env'},'unsafe path')
        if stat.S_ISDIR(s.st_mode):
            need(stat.S_IMODE(s.st_mode)==0o755,'directory mode')
            continue
        need(stat.S_ISREG(s.st_mode) and s.st_nlink==1 and stat.S_IMODE(s.st_mode) in (0o644,0o755) and s.st_size<=16*1024*1024,'unsafe source')
        total+=s.st_size;need(total<=32*1024*1024,'source cap')
        kind='control' if n.startswith('DEBIAN/') else 'data'
        if kind=='control':n=n[len('DEBIAN/'):]
        result[kind][n]=(stat.S_IMODE(s.st_mode),p.read_bytes())
    # Canonical Debian control must be part of the reviewed source, not a caller rewrite.
    mode,ctl=result['control']['control']; need(mode==0o644,'control mode')
    lines=ctl.decode().splitlines()
    for key,val in [('Package',product),('Version',version),('Maintainer',maintainer),('Architecture','all')]:
        need([l for l in lines if l.startswith(key+':')]==[key+': '+val],'control binding '+key)
    for n in result['control']:
        if n in ('preinst','postinst','prerm','postrm','config'):
            need(result['control'][n][0]==0o755,'script mode')
            need(b'--internal-rc4' not in result['control'][n][1] and b'rc4-fresh-disposable-offline-only' not in result['control'][n][1],'lab script in normal source')
    need(set(rendered)==PRODUCTS[product]|{'BUILD.json'},'render map exact keys')
    prefix='usr/lib/'+product+'/'
    for n,b in rendered.items():
        p=prefix+n
        need(type(b) is bytes and len(b)<=16*1024*1024,'rendered bytes')
        if n=='BUILD.json':
            need(p not in result['data'],'BUILD must be generated')
            need(json.loads(b)==dict(schema=1,version=version,build_id=commit),'generated identity')
            result['data'][p]=(0o644,b)
        else:
            need(p in result['data'],'template missing')
            mode,old=result['data'][p];need(b!=old,'template not rendered')
            result['data'][p]=(mode,b)
    return result
def build_once(exp,dest,epoch):
    need(not os.path.lexists(dest) and dest.parent.is_dir() and not dest.parent.is_symlink(),'fresh output required')
    need(type(epoch) is int and 946684800<=epoch<=2147483647,'epoch')
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        stage=Path(tmp)/'package';stage.mkdir(mode=0o755)
        for k,files in exp.items():
            for n,(mode,data) in sorted(files.items()):
                p=stage/('DEBIAN/'+n if k=='control' else n)
                p.parent.mkdir(parents=True,exist_ok=True)
                with p.open('xb') as f:f.write(data)
                p.chmod(mode)
        for p in [stage,*stage.rglob('*')]:
            if p.is_dir():p.chmod(0o755)
            os.utime(p,(epoch,epoch))
        candidate=Path(tmp)/'candidate.deb'
        subprocess.run(['/usr/bin/dpkg-deb','--root-owner-group','-Zxz','-z4','--build',str(stage),str(candidate)],env={'PATH':'/usr/bin:/bin','LC_ALL':'C','TZ':'UTC','SOURCE_DATE_EPOCH':str(epoch)},check=True,timeout=60,stdout=subprocess.DEVNULL)
        result=check(candidate,exp,epoch)
        digest=sha(candidate.read_bytes())
        os.link(candidate,dest)
        return {'sha256':digest,'manifest':result}
def commit_epoch(raw):
    lines=raw.partition(b'\n\n')[0].splitlines()
    row,=[x for x in lines if x.startswith(b'committer ')]
    return int(row.rsplit(b' ',2)[-2])
def prepare_and_build(gate,folder,product,version,out):
    """Integration draft: real gate verification happens before packaging.
       No final receipt, no promotion, no public action. Gate must be reviewed/pinned
       together with this module. Actual gate lacks keys and cannot reach this path today.
    """
    commit=gate.checkout_commit(gate.HERE)
    info,files=gate.prepare(folder,product,version,commit)
    exp=expected(folder/'source',product,version,gate.MAINTAINERS[product],commit,files)
    # Revalidate the archive/source binding after taking the expected byte inventory.
    info_again,files_again=gate.prepare(folder,product,version,commit)
    need(info_again==info and files_again==files and
         expected(folder/'source',product,version,gate.MAINTAINERS[product],commit,files_again)==exp,
         'staging source drift')
    raw=gate.regular(folder/'release.json.commit')
    epoch=commit_epoch(raw)
    need(gate.so.git_object(b'commit',raw).hex()==commit,'commit changed')
    return build_once(exp,out,epoch)
if __name__=='__main__':
    raise SystemExit('BLOCK: prototype only; integrated reviewed evidence and authority required')
