# SPDX-License-Identifier: AGPL-3.0-only
"""Shared gate for the two systemd reconciliation services, never for ZFS actions."""
from pathlib import Path
import fcntl,hashlib,json,os,stat,subprocess,sys,tempfile,time
PRODUCT={'m':'pve-zfs-manager','r':'pve-zfs-replication-manager'}
RUN=Path('/run/bumavory-zfs-events')
COMMAND={'m':['/usr/sbin/pve-zfs-manager','reconcile'],'r':['/usr/sbin/pve-zrm','reconcile']}
def private(p):
    p.mkdir(mode=0o700,exist_ok=True)
    s=p.lstat()
    if not stat.S_ISDIR(s.st_mode) or s.st_uid!=os.geteuid() or s.st_mode&0o077:
        raise PermissionError('untrusted event directory')
def lock(root):
    private(root)
    fd=os.open(root/'integration.lock',os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW|os.O_NONBLOCK,0o600)
    f=os.fdopen(fd,'r+')
    try:
        s=os.fstat(fd)
        if not stat.S_ISREG(s.st_mode) or s.st_nlink!=1 or s.st_uid!=os.geteuid() or s.st_mode&0o077:
            raise PermissionError('untrusted gate')
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        return f
    except BaseException:
        f.close();raise
def save(p,data):
    with tempfile.NamedTemporaryFile(dir=p.parent,delete=False) as f:
        f.write(json.dumps(data,sort_keys=True).encode());f.flush();os.fsync(f.fileno())
    os.replace(f.name,p)
def signature(k,root=Path('/')):
    # Metadata is a suppression hint only. Native workers retain all safety checks.
    files=['usr/share/pve-manager/js/pvemanagerlib.js','usr/share/perl5/PVE/API2/Nodes.pm',
           'var/lib/dpkg/status','proc/sys/kernel/random/boot_id']
    if k=='m':files+=['usr/share/perl5/PVE/API2/ZFSSnapshotViewer.pm','usr/local/libexec/pve-zfs-manager/guest_policy.py','var/lib/pve-zfs-manager/state.json']
    else:files+=['usr/share/perl5/PVE/API2/ZFSReplicationManager.pm','var/lib/pve-zfs-replication-manager/integration.json','var/lib/pve-zfs-replication-manager/onboarding.json']
    lib=root/'usr/lib'/PRODUCT[k]
    if not lib.is_dir() or lib.is_symlink():return None
    h=hashlib.sha256()
    for path in [root/x for x in files]+sorted(p for p in lib.rglob('*') if '__pycache__' not in p.parts):
        try:s=path.lstat()
        except FileNotFoundError:return None
        if not (stat.S_ISDIR(s.st_mode) or stat.S_ISREG(s.st_mode)):return None
        h.update(repr((str(path),s.st_dev,s.st_ino,s.st_mode,s.st_uid,s.st_gid,s.st_size,s.st_ctime_ns,s.st_mtime_ns)).encode())
    return h.hexdigest()
def reconcile(k):
    p=subprocess.run(COMMAND[k],text=True,capture_output=True,timeout=185,check=True)
    print(p.stdout.strip(),flush=True)
    if k=='m':return any(p.stdout.rstrip().endswith('('+state+')') for state in ('unchanged','verified'))
    report=json.loads(p.stdout)
    if report.get('state')=='ok':return bool(report.get('verified_fingerprint'))
    if report.get('state') in ('integration_busy','installer_busy','package_busy','zfsm_busy','pve_services_pending'):return False
    raise RuntimeError('ZRM reconciliation failed')
def dispatch(k,root=RUN,observe=signature,worker=reconcile,clock=time.monotonic):
    if k not in PRODUCT:raise ValueError('unknown product')
    try:f=lock(root)
    except BlockingIOError:return 'busy'
    with f:
        p=root/(k+'.json')
        try:old=json.loads(p.read_bytes()) if not p.is_symlink() else None
        except (OSError,ValueError):old=None
        stamp=clock();before=observe(k)
        if (before and isinstance(old,dict) and old.get('key')==before and
            type(old.get('at')) in (int,float) and 0<=stamp-old['at']<60):return 'coalesced'
        save(p,{'state':'pending'})
        ok=worker(k)
        if ok and before and observe(k)==before:
            save(p,dict(at=stamp,key=before,state='verified'))
            return 'verified'
        return 'retry'
if __name__=='__main__':
    if os.geteuid()!=0:raise SystemExit('root required')
    os.umask(0o077)
    result=dispatch(sys.argv[1])
    print('suite-event',sys.argv[1],result)
