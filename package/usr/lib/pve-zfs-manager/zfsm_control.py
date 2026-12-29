"""Shared, root-owned control state and bounded Proxmox cluster locks.

No configuration is created by a read. No credentials or host trust are generated.
Long jobs use a persistent lease; cfs locks only cover short state transactions.
"""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import select
import socket
import stat
import subprocess
import sys
import tempfile
import time

ENV={'PATH':'/usr/sbin:/usr/bin:/sbin:/bin','LANG':'C.UTF-8','PYTHONNOUSERSITE':'1'}
MAX_JSON=2_000_000

class ControlError(RuntimeError):pass
class BusyError(ControlError):
    """Ordinary live contention; defer without changing any existing lock."""
class LeaseBusy(BusyError):
    """Only for a live mutation lease. Never authorizes a write."""
    def __init__(self, record):
        self.owner = str(record.get('owner', '?'))
        self.kind = str(record.get('kind', '?'))
        self.phase = str(record.get('phase', '?'))
        super().__init__('Mutation lease busy: '+str(record.get('id')))

class RecoveryRequired(ControlError):
    """Uncertain/expired state needs evidence; never infer an orphan or steal."""


def exclusive_nonblocking(fd,resource):
    import fcntl
    try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError as exc:raise BusyError(resource+' busy; retry on the next scheduled run') from exc


def deferred(error):return {'deferred':True,'reason':str(error),'retry':'next scheduled run'}


def canonical(value):return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=True)
def digest(value):return hashlib.sha256(canonical(value).encode()).hexdigest()
def node_name():return socket.gethostname().split('.')[0]
def state_root():return Path('/etc/pve/priv/zfsm-control') if Path('/etc/pve/corosync.conf').exists() else Path('/var/lib/pve-zfs-manager/control')


def command(args,timeout=30,limit=8_000_000):
    from suite_window import mutation
    try:mutation(args)
    except (OSError,ValueError,subprocess.SubprocessError) as exc:raise ControlError('Maintenance guard: '+str(exc)) from exc
    p=subprocess.run(args,capture_output=True,text=True,timeout=timeout,env=ENV)
    if len(p.stdout.encode())+len(p.stderr.encode())>limit:raise ControlError('Command output limit')
    if p.returncode:raise ControlError(args[0]+': '+p.stderr[-3000:])
    return p.stdout


def strict_json(raw):
    def pairs(items):
        d={}
        for k,v in items:
            if k in d:raise ControlError('Duplicate JSON member')
            d[k]=v
        return d
    def invalid_constant(value):
        raise ControlError('Non-finite JSON number')
    return json.loads(raw,object_pairs_hook=pairs,parse_constant=invalid_constant)


class Files:
    def __init__(self,root=None):self.root=Path(root) if root is not None else state_root()
    def path(self,name):
        if not re.fullmatch('[a-z0-9][a-z0-9_.-]{0,100}',name):raise ControlError('Invalid state filename')
        return self.root/name
    def directory(self,create=False):
        for path in reversed((self.root,*self.root.parents)[:-1]):
            if create and not path.exists():path.mkdir(mode=0o700)
            meta=path.lstat()
            if not stat.S_ISDIR(meta.st_mode) or meta.st_uid!=0 or meta.st_mode&0o022:raise ControlError('Unsafe control directory')
    def read(self,name,default=None):
        try:
            self.directory();fd=os.open(self.path(name),os.O_RDONLY|os.O_NOFOLLOW)
        except FileNotFoundError:return default
        with os.fdopen(fd) as f:
            meta=os.fstat(f.fileno())
            if not stat.S_ISREG(meta.st_mode) or meta.st_uid!=0 or meta.st_mode&0o077 or meta.st_size>MAX_JSON:raise ControlError('Unsafe control file')
            return strict_json(f.read(MAX_JSON+1))
    def write(self,name,data):
        if os.geteuid()!=0:raise ControlError('Root required')
        text=canonical(data)
        if len(text.encode())>MAX_JSON:raise ControlError('Control state too large')
        self.directory(True);target=self.path(name)
        if target.is_symlink():raise ControlError('Symlink control file')
        fd,tmp=tempfile.mkstemp(prefix='.zfsm-',dir=self.root)
        try:
            with os.fdopen(fd,'w') as f:
                os.fchmod(f.fileno(),0o600);f.write(text);f.flush();os.fsync(f.fileno())
            os.replace(tmp,target)
        finally:Path(tmp).unlink(missing_ok=True)


@contextmanager
def cluster_lock(domain='control',timeout=10):
    if not re.fullmatch('[a-z0-9-]{1,48}',domain):raise ControlError('Invalid lock domain')
    if os.geteuid()!=0:raise ControlError('Root required')
    if not Path('/etc/pve/corosync.conf').exists():
        import fcntl
        path=Path('/run/lock')/('pve-zfsm-'+domain+'.lock')
        fd=os.open(path,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
        try:
            m=os.fstat(fd)
            if not stat.S_ISREG(m.st_mode) or m.st_uid!=0 or m.st_mode&0o077:raise ControlError('Unsafe local lock')
            exclusive_nonblocking(fd,'local cluster lock');yield
        finally:os.close(fd)
        return
    code=r'''use strict; use warnings; use PVE::Cluster;
$|=1; PVE::Cluster::cfs_update(1);
PVE::Cluster::cfs_lock_domain('zfsm-'.$ARGV[0],10,sub {
 print "READY\n"; my $reply=<STDIN>; die "lock holder lost\n" unless defined($reply) && $reply eq "DONE\n";
}); die $@ if $@;'''
    p=subprocess.Popen(['/usr/bin/perl','-e',code,domain],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,env=ENV)
    acquired=False
    try:
        ready,_,_=select.select([p.stdout],[],[],timeout+5)
        if not ready or p.stdout.readline()!='READY\n':
            try:p.wait(timeout=2)
            except subprocess.TimeoutExpired:raise ControlError('Cluster lock acquisition outcome unavailable')
            detail=p.stderr.read()[-2000:]
            error=BusyError if 'lock request timeout' in detail and 'no quorum' not in detail.lower() else ControlError
            raise error('Cluster lock unavailable: '+detail)
        acquired=True
        yield
    finally:
        original_error=sys.exc_info()[1];failure=None
        # Always let native cfs_lock_domain leave its callback and rmdir its
        # own lock, including when the protected Python operation raised.
        try:
            if not p.stdin.closed:
                try:
                    if acquired:p.stdin.write('DONE\n');p.stdin.flush()
                finally:p.stdin.close()
        except (BrokenPipeError,OSError) as exc:failure=str(exc)
        try:p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            failure='native lock holder did not exit after cooperative release'
            p.terminate()
            try:p.wait(timeout=3)
            except subprocess.TimeoutExpired:p.kill();p.wait()
        detail=p.stderr.read()[-2000:]
        if p.returncode:failure='Cluster lock failed: '+detail
        for stream in (p.stdout,p.stderr):stream.close()
        if failure:
            if original_error is None:raise ControlError(failure)
            if not acquired and isinstance(original_error,ControlError):original_error.args=(str(original_error)+"; "+failure,)
            else:original_error.add_note(failure)


def quorum():
    if not Path('/etc/pve/corosync.conf').exists():return {'standalone':True,'nodes':[{'name':node_name(),'online':True}]}
    from zfsm_cluster_remote import membership
    return membership(strict_json(command(['/usr/bin/pvesh','get','/cluster/status','--output-format','json'])))


def _idle_members(root, reference, now):
    """Corroborate a successful native poll with live local pmxcfs data.

    Only for skipping redundant work. A write, an explicit status request and
    every full evidence collection always use quorum() independently.
    """
    from zfsm_cluster_remote import membership
    stamp = reference['polled_at']
    if type(stamp) is not int or not 0 <= now-stamp < 600:
        return None
    # PVE::Cluster::check_cfs_quorum checks the owner write bit on local
    # via lstat (access(2) for root would not establish quorum).
    def quorate():
        link = (root/'local').lstat()
        return stat.S_ISLNK(link.st_mode) and link.st_uid==0 and bool(link.st_mode & 0o200)
    if not quorate():
        return None
    with (root/'.members').open('rb') as stream:
        raw = stream.read(131073)
    if len(raw)>131072:
        return None
    current = strict_json(raw.decode('utf-8'))
    info, members = current['cluster'], current['nodelist']
    local = node_name()
    if (current['nodename']!=local or not isinstance(members,dict) or local not in members
            or type(info['quorate']) is not int or info['quorate']!=1
            or type(info['nodes']) is not int or info['nodes']!=len(members)
            or not isinstance(info['name'],str) or not info['name']):
        return None
    rows = [dict(type='cluster',name=info['name'],quorate=info['quorate'])]
    rows.extend(dict(type='node',name=name,nodeid=row['id'],online=row['online'])
                for name,row in members.items())
    live = membership(rows)
    previous = reference['cluster']
    if live['identity']!=previous['identity']:
        return None
    def online_names(cluster):
        return sorted(n['name'] for n in cluster['nodes'] if n['online'] is True)
    if (online_names(live)!=sorted(members) or online_names(previous)!=sorted(members)
            or len(previous['nodes'])!=len(members) or not quorate()):
        return None
    return dict(live,idle_only=True)


def idle_roster():
    """Fail back to the regular API for any unconfirmed idle hint."""
    try:
        if Path('/etc/pve/corosync.conf').exists():
            reference = Files().read('fleet-status.json')
            if reference:
                roster = _idle_members(Path('/etc/pve'), reference, time.time())
                if roster is not None:
                    return roster
    except (OSError,ValueError,TypeError,KeyError,ControlError,AttributeError):
        pass
    return quorum()


def check_contention(files,clock=time.time):
    current=files.read('mutation-lease.json')
    if current is None:return
    if not isinstance(current,dict) or current.get('status') not in ('held','released','recovered','recovery_required'):
        raise RecoveryRequired('Unknown mutation lease state')
    if current['status'] in ('held','recovery_required'):
        deadline=current.get('expires')
        live=current['status']=='held' and type(deadline) in (int,float) and deadline>clock()
        if live:
            raise LeaseBusy(current)
        raise RecoveryRequired('Mutation lease recovery required: '+str(current.get('id')))
    return current


AUTOSNAP_GAP = 15


def autosnap_after(record):
    # Stored on the existing lease so even a short intervening writer preserves
    # the gap. This is a scheduling hint only, never permission to take a lease.
    if not record:return 0
    return record.get('autosnap_after', 0)


def _check_autosnap(files, clock):
    previous = check_contention(files, clock)
    if autosnap_after(previous) > clock():
        raise BusyError('AutoSnap cooldown')
    return previous


class Lease:
    """One shared mutation lease, never silently steal an expired write job."""
    def __init__(self,files=None,lock=cluster_lock,clock=time.time):self.files=files or Files();self.lock=lock;self.clock=clock
    def acquire(self,kind,targets=(),ttl=1200):
        autosnap = kind == 'global-autosnap'
        if autosnap:_check_autosnap(self.files,self.clock)
        quorum();ident=secrets.token_hex(16)
        with self.lock():
            previous = (_check_autosnap if autosnap else check_contention)(self.files,self.clock)
            data={'id':ident,'owner':node_name(),'pid':os.getpid(),'kind':kind,'targets':list(targets),'phase':'checking','status':'held','process_start':Path('/proc/self/stat').read_text().split(') ',1)[1].split()[19],'created':int(self.clock()),'expires':int(self.clock())+ttl}
            if autosnap_after(previous) > self.clock():
                data['autosnap_after'] = autosnap_after(previous)
            self.files.write('mutation-lease.json',data)
        return data
    def phase(self,ident,phase):
        with self.lock():
            data=self.files.read('mutation-lease.json')
            if not data or data.get('id')!=ident or data.get('status')!='held':raise ControlError('Mutation lease lost')
            data.update(phase=phase,expires=int(self.clock())+1200);self.files.write('mutation-lease.json',data)
    def release(self,ident,error=None):
        with self.lock():
            data=self.files.read('mutation-lease.json')
            if not data or data.get('id')!=ident:raise ControlError('Mutation lease changed')
            uncertain=bool(error and data.get('kind') in ('deploy','update','rollback') and data.get('phase') in ('installing','rolling-back','unknown'))
            data.update(status='recovery_required' if uncertain else 'released',error=error,ended=int(self.clock()))
            if data.get('kind') == 'global-autosnap':
                data['autosnap_after'] = data['ended'] + AUTOSNAP_GAP
            self.files.write('mutation-lease.json',data)
    @contextmanager
    def hold(self,kind,targets=()):
        data=self.acquire(kind,targets)
        try:yield data
        except BaseException as e:
            self.release(data['id'],str(e));raise
        else:self.release(data['id'])


def audit(event,details,root=Path('/var/lib/pve-zfs-manager/control-log')):
    files=Files(root);files.directory(True)
    ident=str(time.time_ns())+'-'+secrets.token_hex(4)+'.json'
    files.write(ident,{'time':int(time.time()),'node':node_name(),'event':event,'details':details})
    # Bounded audit retention, only our own root-private log filename grammar.
    entries=sorted(p for p in root.glob('*.json') if re.fullmatch(r'[0-9]{16,24}-[a-f0-9]{8}\.json',p.name))
    for path in entries[:-10000]:
        m=path.lstat()
        if stat.S_ISREG(m.st_mode) and m.st_uid==0 and not m.st_mode&0o077:path.unlink()


def private_preview(kind,evidence,ttl=300,files=None):
    files=files or Files(Path('/var/lib/pve-zfs-manager/control-plans'))
    ident=secrets.token_hex(16)
    value={'id':ident,'kind':kind,'expires':int(time.time())+ttl,'used':False,'evidence':evidence,'digest':digest(evidence)}
    files.write(ident+'.json',value)
    return {'plan':ident,'expires':value['expires'],'digest':value['digest'],'preview':evidence}


def consume_preview(ident,kind,evidence,files=None):
    if not re.fullmatch('[a-f0-9]{32}',ident):raise ControlError('Invalid plan')
    files=files or Files(Path('/var/lib/pve-zfs-manager/control-plans'))
    value=files.read(ident+'.json')
    if not value or value['kind']!=kind or value['used'] or value['expires']<=time.time() or value['digest']!=digest(evidence):raise ControlError('Preview changed, expired or consumed')
    value['used']=True;files.write(ident+'.json',value)
    return value


@contextmanager
def debian_guard(paths=('/var/lib/dpkg/lock-frontend','/var/lib/dpkg/lock')):
    """Adapted from ZFS RM Preview 6 package_guard (AGPL-3.0-only).

    Retain POSIX locks through reconciliation. An installer may only probe
    and must close these descriptors before launching dpkg.
    """
    from contextlib import ExitStack
    import fcntl
    with ExitStack() as stack:
        for path in paths:
            fd = os.open(path, os.O_RDWR | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK)
            stack.callback(os.close, fd)
            meta = os.fstat(fd)
            if not stat.S_ISREG(meta.st_mode) or meta.st_uid != 0 or meta.st_mode & 0o022:
                raise ControlError('Unsafe Debian lock: '+str(path))
            try:
                fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except (BlockingIOError, PermissionError) as exc:
                raise BusyError('Debian package management: '+str(path)) from exc
        yield


@contextmanager
def integration_lock():
    """Coexist with ZFS RM's published installer/reconcile locking protocol."""
    from contextlib import ExitStack
    import fcntl
    if not Path('/usr/lib/pve-zfs-replication-manager').exists():yield;return
    with ExitStack() as stack:
        for path in ('/run/lock/zfs-rm-installer.lock','/run/lock/pve-zrm-integration.lock'):
            fd=os.open(path,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600);stack.callback(os.close,fd)
            m=os.fstat(fd)
            if not stat.S_ISREG(m.st_mode) or m.st_uid!=0 or m.st_mode&0o022:raise ControlError('Unsafe shared integration lock')
            exclusive_nonblocking(fd,'shared integration lock')
        yield


@contextmanager
def installer_or_lease(kind):
    """Allow the verified installer to finish migrations inside its own lease."""
    token=os.environ.get('ZFSM_CLUSTER_LEASE')
    if token:
        if os.geteuid()!=0 or not re.fullmatch('[a-f0-9]{32}',token):raise ControlError('Invalid inherited installer lease')
        data=Files().read('mutation-lease.json')
        if not data or data.get('id')!=token or data.get('status')!='held' or data.get('kind') not in ('deploy','update','rollback') or data.get('expires',0)<time.time():raise ControlError('Inherited installer lease unavailable')
        quorum();yield data
    else:
        with Lease().hold(kind) as lease:yield lease
