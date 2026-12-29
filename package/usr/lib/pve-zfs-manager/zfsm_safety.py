#!/usr/bin/env python3
"""One execution boundary for ZFSM ZFS mutations, native replication aware."""
from contextlib import contextmanager,ExitStack
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import sys

import zfsm_control as ctl
import zfsm_replication as native

PROPS=['com.sun:auto-snapshot']+['com.sun:auto-snapshot:'+x for x in ('frequent','hourly','daily','weekly','monthly','yearly')]
SNAP=re.compile(r'^[A-Za-z0-9_.:-]{1,128}$')
META='org.bumavory:zfsm'
MAX_SNAPSHOT_TARGETS=32


def operands(args):
    """Narrow grammar; no recursive destroy/rollback or user-selected executables."""
    if not args:raise ctl.ControlError('Missing ZFS operation')
    verb=args[0];rest=list(args[1:]);targets=[]
    if verb=='set':
        if len(rest)<2:raise ctl.ControlError('Missing ZFS properties')
        props=rest[:-1]
        if any(not re.fullmatch(r'com\.sun:auto-snapshot(?::(?:frequent|hourly|daily|weekly|monthly|yearly))?=(?:true|false)',p) for p in props):raise ctl.ControlError('Unsupported property mutation')
        action='exclude' if all(p.endswith('=false') for p in props) else 'enable'
        targets=[(rest[-1],None)]
    elif verb=='inherit':
        # Only restoration of a recorded passive override may use this path.
        if rest and rest[0]=='-S':rest=rest[1:]
        if len(rest)!=2 or rest[0] not in PROPS:raise ctl.ControlError('Unsupported inherit operation')
        targets=[(rest[1],None)];action='enable'
    elif verb in ('snapshot','destroy','rollback'):
        if verb=='snapshot':
            action='snapshot';i=0
            while i<len(rest):
                if rest[i]=='-o':
                    if i+1>=len(rest) or not re.fullmatch(r'org\.bumavory:zfsm-(?:policy|bucket|scope)=[A-Za-z0-9_.:-]{1,128}',rest[i+1]):raise ctl.ControlError('Invalid snapshot metadata')
                    i+=2;continue
                if rest[i].startswith('-'):raise ctl.ControlError('Recursive or unknown snapshot option')
                target=rest[i];i+=1
                if target.count('@')!=1:raise ctl.ControlError('Exact snapshot required')
                ds,snap=target.split('@');targets.append((ds,snap))
        else:
            action='delete' if verb=='destroy' else 'rollback'
            if (not rest or (verb=='rollback' and len(rest)!=1) or any(t.count('@')!=1 for t in rest)):
                raise ctl.ControlError('Exact snapshot targets required; recursive operations refused')
            targets=[tuple(t.split('@')) for t in rest]
    else:raise ctl.ControlError('Unsupported ZFS mutation')
    if not targets or len(targets)>(500 if action=='delete' else MAX_SNAPSHOT_TARGETS):raise ctl.ControlError('Target limit')
    if any(not native.SAFE.fullmatch(ds) or (sn is not None and not SNAP.fullmatch(sn)) for ds,sn in targets):raise ctl.ControlError('Invalid ZFS operand')
    if len(set(targets))!=len(targets):raise ctl.ControlError('Duplicate target')
    return action,targets


@contextmanager
def guest_migration_locks(vmids):
    # Same PVE::GuestHelpers lock used by native replication and migration.
    with ExitStack() as stack:
        for vmid in sorted(set(vmids)):
            path=Path('/var/lock/pve-manager')/('pve-migrate-'+str(vmid))
            path.parent.mkdir(mode=0o755,exist_ok=True)
            fd=os.open(path,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
            stack.callback(os.close,fd)
            meta=os.fstat(fd)
            import stat
            if not stat.S_ISREG(meta.st_mode) or meta.st_uid!=0 or meta.st_mode&0o022:raise ctl.ControlError('Unsafe native guest migration lock')
            try:
                ctl.exclusive_nonblocking(fd,'native guest migration lock')
            except ctl.BusyError as exc:
                raise MigrationBusy(vmid) from exc
        yield


@contextmanager
def external_management_lock():
    # Exact shared flock used by ZFS RM Preview4 management, repeat, guest-set
    # capture/restore and retention. Never create an external product state tree.
    path=Path('/var/lib/pve-zfs-replication-manager/management.lock')
    if not path.parent.exists():yield;return
    ctl.Files(path.parent).directory()
    fd=os.open(path,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
    try:
        import stat
        m=os.fstat(fd)
        if not stat.S_ISREG(m.st_mode) or m.st_uid!=0 or m.st_mode&0o077:raise ctl.ControlError('Unsafe ZFSMR management lock')
        try:
            ctl.exclusive_nonblocking(fd,'ZFSMR management lock')
        except ctl.BusyError as exc:
            raise ManagementBusy(str(exc)) from exc
        yield
    finally:os.close(fd)


@contextmanager
def native_config_locks(roles):
    guests=sorted({(r['guest'],r['vmid']) for r in roles if r['role']=='active'})
    if not guests:yield;return
    code=r'''use strict;use warnings;use PVE::Cluster;use PVE::QemuConfig;use PVE::LXC::Config;
$|=1;PVE::Cluster::check_cfs_quorum();
my @guests=@ARGV;
my $next; $next=sub {
 if (!@guests) {print "READY\n";my $line=<STDIN>;die "guard disconnected\n" unless defined($line) && $line eq "DONE\n";return;}
 my $guest=shift @guests;my ($kind,$vmid)=$guest=~m!^(vm|lxc)/([1-9][0-9]{1,8})$!;die "invalid guest\n" unless $vmid;
 my $class=$kind eq 'vm' ? 'PVE::QemuConfig' : 'PVE::LXC::Config';
 $class->lock_config($vmid,sub {$next->();});
};$next->();'''
    import select
    p=subprocess.Popen(['/usr/bin/perl','-e',code,*[kind+'/'+str(vmid) for kind,vmid in guests]],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,env=ctl.ENV)
    try:
        ready,_,_=select.select([p.stdout],[],[],20)
        if not ready or p.stdout.readline()!='READY\n':raise ctl.ControlError('Native guest config lock unavailable')
        yield
        p.stdin.write('DONE\n');p.stdin.flush();p.stdin.close();p.wait(timeout=10)
        if p.returncode:raise ctl.ControlError('Native config lock failed')
    finally:
        if p.poll() is None:p.kill();p.wait()
        for stream in (p.stdout,p.stderr):stream.close()
        if not p.stdin.closed:p.stdin.close()


def snapshot_protection(dataset,snapshot,runner=ctl.command):
    raw=runner(['/usr/sbin/zfs','get','-H','-p','-o','property,value','userrefs,clones',dataset+'@'+snapshot])
    values={}
    for line in raw.splitlines():
        cols=line.split('\t')
        if len(cols)!=2:raise ctl.ControlError('Incomplete snapshot protection')
        values[cols[0]]=cols[1]
    if set(values)!={'userrefs','clones'} or values['userrefs']!='0' or values['clones'] not in ('-','none',''):raise ctl.ControlError('Snapshot hold/clone protected')
    bookmarks=runner(['/usr/sbin/zfs','list','-H','-t','bookmark','-o','name','-r',dataset])
    if bookmarks.strip():raise ctl.ControlError('Dataset bookmarks require review')


def expand_range(args,runner=ctl.command):
    if not args or args[0]!='destroy' or len(args)!=2 or '%' not in args[1]:return args
    target=args[1]
    if target.count('@')!=1:raise ctl.ControlError('Invalid bounded range')
    ds,span=target.split('@')
    ends=span.split('%')
    if not native.SAFE.fullmatch(ds) or len(ends)!=2 or not all(SNAP.fullmatch(n) for n in ends):raise ctl.ControlError('Invalid bounded range')
    raw=runner(['/usr/sbin/zfs','list','-H','-p','-t','snapshot','-o','name,createtxg','-r',ds])
    rows=[]
    for line in raw.splitlines():
        name,txg=line.split('\t')
        if name.startswith(ds+'@'):
            if not txg.isdigit():raise ctl.ControlError('Invalid snapshot TXG')
            rows.append((int(txg),name.split('@',1)[1]))
    rows.sort();names=[n for _,n in rows]
    if any(names.count(n)!=1 for n in ends):raise ctl.ControlError('Bounded range endpoints changed')
    a,b=[names.index(n) for n in ends]
    if b<a or b-a>=500:raise ctl.ControlError('Bounded range invalid or too large')
    return ['destroy',*[ds+'@'+n for n in names[a:b+1]]]


def preview(args,collect=native.evidence,run=ctl.command):
    args=expand_range(args,run);action,targets=operands(args);ev=collect()
    roles=[native.check(ds,action,ev,sn) for ds,sn in targets]
    if action in ('delete','rollback'):
        for ds,sn in targets:snapshot_protection(ds,sn,run)
    return {'allowed':True,'action':action,'targets':targets,'roles':[r['role'] for r in roles]}


def recheck_locked(ev,roles,run=ctl.command):
    """Bounded per-target recheck while native guest and ZFSMR locks stay held.

    Rebuilding every guest configuration for every snapshot is quadratic. Native
    locks prevent guest mutation; check quorum, current native owner, config /
    storage fingerprint, dataset GUID and transfers without re-listing the fleet.
    """
    run(['/usr/bin/perl','-MPVE::Cluster','-e','PVE::Cluster::cfs_update(1);PVE::Cluster::check_cfs_quorum();'])
    if native.local_transfers():raise ctl.ControlError('Active ZFS transfer before mutation')
    guests=[r for r in roles if r['role']=='active']
    if guests:
        raw=Path('/etc/pve/.vmlist').read_bytes()
        if len(raw)>ctl.MAX_JSON:raise ctl.ControlError('Native owner inventory too large')
        members=ctl.strict_json(raw)['ids'];storage=Path('/etc/pve/storage.cfg').read_text()
        import hashlib
        for role in guests:
            owner=members.get(str(role['vmid']))
            if not owner or owner.get('node')!=ev['node'] or owner.get('type')!=('qemu' if role['guest']=='vm' else 'lxc'):raise ctl.ControlError('Native guest owner changed')
            path=Path('/etc/pve/nodes')/ev['node']/('qemu-server' if role['guest']=='vm' else 'lxc')/(str(role['vmid'])+'.conf')
            raw=path.read_text()
            if len(raw)>512000 or hashlib.sha256((raw+'\0'+storage).encode()).hexdigest()!=role['config']['fingerprint']:raise ctl.ControlError('Native guest/storage configuration changed')
    for role in roles:
        if role.get('guid') and run(['/usr/sbin/zfs','get','-H','-p','-o','value','guid',role.get('config',{}).get('dataset',role.get('dataset',''))]).strip()!=role['guid']:raise ctl.ControlError('Dataset GUID changed')


def _validate_plan(roles, ev, planned):
    """Planning data is a veto only. Both native checks still authorize each write."""
    for role in roles:
        prior = native.classify(role['dataset'], planned)
        if role['role']=='active':
            native.active_identity(role, ev)
            def disks(inventory):
                return sorted(row['dataset'] for row in inventory['configs']
                              if (row['guest'],row['vmid']) == (role['guest'],role['vmid']))
            if disks(ev) != disks(planned):
                raise ctl.BusyError('Guest disk set changed since scheduling')
        def binding(r):
            config = r.get('config') or {}
            return (r['role'], r.get('guid'), r.get('owner'), r.get('guest'), r.get('vmid'),
                    config.get('identity'), config.get('fingerprint'))
        if binding(role) != binding(prior):
            raise ctl.BusyError('Guest or dataset changed since scheduling')


class ActivityBusy(ctl.BusyError):
    """Only these datasets were blocked before any ZFS command."""
    def __init__(self, blocked):
        self.blocked = frozenset(blocked)
        super().__init__('Native activity in progress')


class MigrationBusy(ctl.BusyError):
    def __init__(self, vmid):
        self.vmid = vmid
        super().__init__('Native guest migration lock busy')


class ManagementBusy(ctl.BusyError):
    """The same local replication lock covers the entire batch."""


def _check_targets(targets, action, ev, allow_passive):
    try:
        return [{**native.check(ds, action, ev, sn, allow_passive_exclude=allow_passive),
                 'dataset':ds} for ds,sn in targets]
    except ctl.BusyError:
        # A veto can separate blocked peers. All others must start both
        # independent checks again before any command is allowed.
        blocked = {ds for ds,_ in targets if native.busy(ev, native.classify(ds,ev).get('vmid'))}
        if not blocked:
            raise
        raise ActivityBusy(blocked)


def execute(args,*,collect=native.evidence,run=ctl.command,lease=None,allow_passive=False,managed_policy=None,planned=None):
    if os.geteuid()!=0:raise ctl.ControlError('Root required')
    args=expand_range(args,run)
    action,targets=operands(args);ctl.quorum()
    if managed_policy:
        if action!='delete' or not re.fullmatch('[a-f0-9]{32}',managed_policy):raise ctl.ControlError('Invalid managed pruning request')
        for ds,sn in targets:
            actual=run(['/usr/sbin/zfs','get','-H','-o','value',META+'-policy',ds+'@'+sn]).strip()
            if actual!=managed_policy or not sn.startswith('zfs-auto-snap_'):raise ctl.ControlError('Snapshot not owned by policy')
    if action=='snapshot' and len({ds.split('/')[0] for ds,_ in targets})>1:raise ctl.ControlError('Snapshot group must use one pool')
    manager=ctl.Lease()
    with ExitStack() as stack:
        if lease is None:
            lease=stack.enter_context(manager.hold('zfs',[ds for ds,_ in targets]))
        else:
            stored=manager.files.read('mutation-lease.json')
            if not stored or stored.get('id')!=lease['id'] or stored.get('status')!='held':raise ctl.ControlError('Mutation lease invalid')
        stack.enter_context(external_management_lock())
        ev=collect()
        roles=_check_targets(targets, 'prune' if managed_policy else action, ev, allow_passive)
        if planned is not None:_validate_plan(roles,ev,planned)
        try:
            stack.enter_context(guest_migration_locks([r['vmid'] for r in roles if 'vmid' in r]))
        except MigrationBusy as exc:
            raise ActivityBusy(r['dataset'] for r in roles if r.get('vmid')==exc.vmid) from exc
        stack.enter_context(native_config_locks(roles))
        # Native lock acquired, now refresh activity, owner and config once more.
        fresh=collect()
        current=_check_targets(targets, 'prune' if managed_policy else action, fresh, allow_passive)
        if planned is not None:_validate_plan(current,fresh,planned)
        if ctl.digest(roles)!=ctl.digest(current):raise ctl.ControlError('Owner/config changed before mutation')
        if action in ('delete','rollback'):
            for ds,sn in targets:snapshot_protection(ds,sn,run)
        manager.phase(lease['id'],'zfs-writing')
        done=[]
        try:
            if action=='delete':
                for ds,sn in targets:run(['/usr/sbin/zfs','destroy','-n','-v',ds+'@'+sn])
                for ds,sn in targets:
                    recheck_locked(fresh,[next(r for r in current if r['dataset']==ds)],run)
                    snapshot_protection(ds,sn,run)
                    run(['/usr/sbin/zfs','destroy',ds+'@'+sn],timeout=35);done.append(ds+'@'+sn)
                result='\n'.join(done)
            else:result=run(['/usr/sbin/zfs',*args],timeout=35)
        except Exception as e:
            ctl.audit('zfs-failed',{'action':action,'targets':targets,'completed':done,'error':str(e)});raise
        ctl.audit('zfs-complete',{'action':action,'targets':targets})
        return result


def main(argv=None):
    argv=list(sys.argv[1:] if argv is None else argv)
    if argv[:1]==['preview']:
        args=argv[1:]
        if args[:1]==['--']:args=args[1:]
        print(json.dumps(preview(args)));return 0
    if argv[:1]==['dry-run']:
        args=argv[1:]
        if args[:1]==['--']:args=args[1:]
        if len(args)!=1:raise ctl.ControlError('One exact or bounded target required')
        preview(['destroy',*args])
        print(ctl.command(['/usr/sbin/zfs','destroy','-n','-v',args[0]]),end='');return 0
    if argv[:1]==['exec']:
        argv=argv[1:]
        if argv[:1]==['--']:argv=argv[1:]
        print(execute(argv),end='');return 0
    if argv==['diagnose']:
        print(json.dumps(native.report(native.evidence()),ensure_ascii=False));return 0
    raise ctl.ControlError('Use diagnose or exec -- <verified operation>')

if __name__=='__main__':
    try:raise SystemExit(main())
    except Exception as e:print('ZFSM safety stop: '+str(e),file=sys.stderr);raise SystemExit(1)
