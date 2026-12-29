"""One guarded execution path for existing AutoSnap cron entries.

Activation replaces only command paths in known, backed-up schedules. Timing,
label, keep, disabled state and global defaults stay untouched. There is no new
cleanup timer. Unknown cron shapes abort activation before the first write.
"""
import argparse
from contextlib import contextmanager, ExitStack
import hashlib
import os
from pathlib import Path
import re
import secrets
import shlex
import time

import zfsm_control as ctl
import zfsm_host_audit as audit
import zfsm_policies as policies
import zfsm_replication as native
import zfsm_safety as safety

WRAPPER='/usr/lib/pve-zfs-manager/zfs-auto-snapshot'


def validate_cron_arguments(tokens):
    seen={};i=0
    if not tokens or tokens[-1]!='//':raise ctl.ControlError('Unrecognized AutoSnap scope/command suffix')
    while i<len(tokens)-1:
        token=tokens[i];i+=1
        if token in ('--quiet','--syslog'):
            if token in seen:raise ctl.ControlError('Duplicate AutoSnap option')
            seen[token]=True;continue
        if '=' in token:key,value=token.split('=',1)
        elif token in ('--label','--keep') and i<len(tokens)-1:key=token;value=tokens[i];i+=1
        else:raise ctl.ControlError('Unrecognized AutoSnap option')
        if key in seen:raise ctl.ControlError('Duplicate AutoSnap option')
        if key=='--label' and value in policies.LABELS:seen[key]=value
        elif key=='--keep' and value.isascii() and value.isdigit() and int(value)<=10000:seen[key]=int(value)
        else:raise ctl.ControlError('Invalid AutoSnap label/count/option')
    if '--label' not in seen or '--keep' not in seen:raise ctl.ControlError('Incomplete AutoSnap command')
    return seen


def schedule_changes(root=Path('/')):
    report=audit.discover(root=root)
    auto=report['autosnap']
    if auto['duplicate_labels'] or report['other_cleanup_cron'] or report['other_cleanup_units']:raise ctl.ControlError('Resolve competing schedules before activation')
    changes=[]
    paths=set(audit.STANDARD.values())
    for row in auto.get('schedules',[]):
        source=row.get('source','')
        if not source.startswith('/etc/cron.') or row['label'] not in policies.LABELS or row['keep'] is None:raise ctl.ControlError('Unrecognized/root-crontab AutoSnap schedule; review required')
        paths.add(source.lstrip('/'))
    for relative in paths:
        path=root/relative
        if not path.exists():continue
        m=path.lstat()
        import stat
        if not stat.S_ISREG(m.st_mode) or m.st_uid!=0 or m.st_mode&0o022 or path.is_symlink():raise ctl.ControlError('Unsafe standard cron file')
        raw=path.read_text();new=raw
        for number,line in enumerate(raw.splitlines(),1):
            candidate=line.removeprefix('# PVE-ZFS-MANAGER-DISABLED ')
            if candidate.lstrip().startswith('#') or not audit.autosnap_invocation(candidate):continue
            if not audit.LABEL_RE.search(line) or not audit.KEEP_RE.search(line):raise ctl.ControlError('Unrecognized AutoSnap command')
            # Match only the command followed by options, never the `which`
            # guard preceding it in Debian's frequent cron entry.
            expression=r'(?<![A-Za-z0-9_/-])(?:(?:/usr/sbin/)?zfs-auto-snapshot|'+re.escape(WRAPPER)+r')(?=\s+--)'
            matches=list(re.finditer(expression,line))
            if len(matches)!=1:raise ctl.ControlError('Unrecognized/ambiguous AutoSnap executable')
            try:tokens=shlex.split(line[matches[0].end():],comments=True)
            except ValueError as exc:raise ctl.ControlError('Unrecognized AutoSnap shell syntax') from exc
            validate_cron_arguments(tokens)
            new=new.replace(line,re.sub(expression,WRAPPER,line))
        if raw!=new:changes.append({'path':relative,'before':raw,'after':new,'mode':m.st_mode&0o777,'sha256':hashlib.sha256(raw.encode()).hexdigest()})
    return changes


def activation_evidence(strict_external=True):
    ev=native.evidence()
    if strict_external and ev['external']:raise ctl.ControlError('External replication adapter must be verified before scheduler activation')
    return {'node':ev['node'],'changes':schedule_changes(),'native_jobs':ev['native_jobs'],
            'note':'Preserves existing schedules and counts. Only newly tagged snapshots are automatically pruned; historical pruning remains separately confirmed.'}


def activation_preview():return ctl.private_preview('policy-activation',activation_evidence())


def activate(plan,enable_policies=True):
    with ctl.installer_or_lease('policy-activation'):
        evidence=activation_evidence(strict_external=enable_policies);ctl.consume_preview(plan,'policy-activation',evidence)
        backup=ctl.Files(Path('/var/lib/pve-zfs-manager/scheduler-backups'))
        backup.write(str(time.time_ns())+'.json',evidence)
        import fcntl
        import zfsm_autosnap_resolve as resolver
        fd=os.open('/run/lock/pve-zfs-manager-retention.lock',os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
        changed=[];files=ctl.Files();before=policies.load(files)
        local_files=ctl.Files(Path('/var/lib/pve-zfs-manager/scheduler'));old_local=local_files.read('local.json',{})
        try:
            ctl.exclusive_nonblocking(fd,'retention schedule lock')
            changes={}
            for row in evidence['changes']:
                path=resolver._safe_path(Path('/'),'/'+row['path'])
                if path.read_text()!=row['before']:raise ctl.ControlError('Schedule changed before activation')
                changes['/'+row['path']]={'before':row['before'].encode(),'after':row['after'].encode(),'stat':path.stat(),'disabled':set()}
            if changes:resolver._backup_and_apply(Path('/'),changes)
            changed=list(evidence['changes'])
            # Local activation metadata is durable before shared enablement.
            # A crash can disable execution, never create a second scheduler.
            local_files.write('local.json',{'generation':old_local.get('generation') or secrets.token_hex(16),'saved_at':old_local.get('saved_at',int(time.time())),'enabled':True})
            with ctl.cluster_lock():
                data=policies.load(files)
                if enable_policies:data['enabled']=True;files.write(policies.FILE,data)
        except Exception:
            for row in reversed(changed):
                path=resolver._safe_path(Path('/'),'/'+row['path'])
                if path.read_text()==row['after']:resolver._replace(path,row['before'].encode(),path.stat())
            local_files.write('local.json',old_local)
            raise
        finally:os.close(fd)
    ctl.audit('scheduler-activated',{'node':evidence['node'],'files':[r['path'] for r in evidence['changes']]})
    return {'enabled':True,'wrapped_files':[r['path'] for r in evidence['changes']]}


def invocation(argv):
    p=argparse.ArgumentParser();p.add_argument('--label',required=True,choices=policies.LABELS);p.add_argument('--keep',required=True,type=int)
    p.add_argument('--quiet',action='store_true');p.add_argument('--syslog',action='store_true');p.add_argument('scope',choices=['//'])
    args=p.parse_args(argv)
    if not 0<=args.keep<=10000:raise ctl.ControlError('Invalid global keep')
    return args


# Keep guest disks together and bound the number of native configuration
# locks taken at once. Single-pool snapshots are atomic in OpenZFS.
BATCH_SIZE = 12


@contextmanager
def _cron_lease(label, slot, *, prepare=None, until=None):
    """Retry only acquisition. Never replay a body, a release or a stale slot."""
    deadline = time.monotonic() + (14 * 60 if label == 'frequent' else 30 * 60)
    if until is not None:
        deadline = min(until, deadline)
    source = Path(__file__).stat()
    with ExitStack() as stack:
        while True:
            # Read-only preparation never holds the shared writer. Discard
            # it after a lost race. Rules, slots and properties are read inside.
            waiting = False
            if prepare:
                try:
                    ctl._check_autosnap(ctl.Files(), time.time)
                except ctl.BusyError:
                    waiting = True
                if not waiting:
                    prepare()
                    if time.monotonic() >= deadline or policies.bucket(label,time.time()) != slot:
                        raise ctl.BusyError('AutoSnap window expired')
            try:
                if waiting:
                    raise ctl.BusyError('AutoSnap waiting for writer')
                lease = stack.enter_context(ctl.Lease().hold('global-autosnap'))
                break
            except ctl.BusyError:
                # Poll the shared record without repeatedly invoking pvesh and
                # contending for the cfs lock. Authentication is still by acquire.
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0 or policies.bucket(label, time.time()) != slot:
                        raise ctl.BusyError('AutoSnap wait ended for '+label+':'+slot)
                    time.sleep(min(remaining, 3 + secrets.randbelow(5)))
                    record = ctl.Files().read('mutation-lease.json') or {}
                    if record.get('status') == 'released' and ctl.autosnap_after(record) > time.time():
                        continue
                    if record.get('status') != 'held' or record.get('expires', 0) <= time.time():
                        break
                if time.monotonic() >= deadline or policies.bucket(label, time.time()) != slot:
                    raise ctl.BusyError('AutoSnap window expired for '+label+':'+slot)
        if not os.path.samestat(source, Path(__file__).stat()):
            raise ctl.BusyError('Scheduler changed during wait')
        if policies.bucket(label, time.time()) != slot:
            raise ctl.BusyError('AutoSnap window expired for '+label+':'+slot)
        yield lease


def _batches(groups, *, limit=BATCH_SIZE):
    """Do not split a guest, even across pools. Isolate multi-pool guests."""
    batch = []
    size = 0
    pool = None
    for key, datasets in groups:
        pools = {ds.split('/')[0] for ds in datasets}
        if batch and (pools != {pool} or len(batch) >= BATCH_SIZE or size + len(datasets) > limit):
            yield batch
            batch, size = [], 0
        if len(pools) != 1 or len(datasets) > limit:
            yield [(key, datasets)]
            continue
        pool = next(iter(pools))
        batch.append((key, datasets))
        size += len(datasets)
    if batch:
        yield batch


def _guarded_batch(batch, phase, operation, failed):
    """Isolate a rejected preflight. No retry after a mutating command began."""
    attempted = False

    def run(argv, **kwargs):
        nonlocal attempted
        if argv[1] == 'snapshot' or (argv[1] == 'destroy' and '-n' not in argv):
            attempted = True
        return ctl.command(argv, **kwargs)

    try:
        operation([ds for _, members in batch for ds in members], run)
    except Exception as exc:
        if not attempted and isinstance(exc,(safety.ManagementBusy,safety.ActivityBusy)):
            remaining = []
            for key, members in batch:
                if isinstance(exc,safety.ManagementBusy) or any(t.split('@')[0] in exc.blocked for t in members):
                    failed(key,members,phase,exc,retryable=phase=='creation')
                else:
                    remaining.append((key,members))
            if remaining and len(remaining)<len(batch):
                _guarded_batch(remaining,phase,operation,failed)
            elif remaining:
                raise
            return
        if len(batch) > 1 and not attempted and not getattr(exc, 'completed', None):
            mid = len(batch) // 2
            for half in (batch[:mid], batch[mid:]):
                _guarded_batch(half, phase, operation, failed)
            return
        for key, members in batch:
            failed(key, members, phase, exc)


def dispatch(argv):
    args = invocation(argv)
    from suite_window import cron_delay
    cron_delay(args.label,time,policies.bucket)
    slot = policies.bucket(args.label, time.time())
    source = Path(__file__).stat()
    deadline = time.monotonic() + (840 if args.label=='frequent' else 1800)
    result, waiting = _dispatch_once(args, slot, deadline)
    # Only a positively identified activity/management veto *before*
    # creation qualifies. Never replay a command, a prune or an error.
    for delay in (30,60,120):
        if not waiting or time.monotonic()+delay >= deadline or policies.bucket(args.label,time.time()+delay)!=slot:
            break
        time.sleep(delay)
        if (time.monotonic()>=deadline or policies.bucket(args.label,time.time())!=slot
                or not os.path.samestat(source,Path(__file__).stat())):
            break
        try:
            more, pending = _dispatch_once(invocation(argv), slot, deadline, waiting)
        except ctl.BusyError:
            break
        result['retry_rounds'] = result.get('retry_rounds',0)+1
        for field in ('created','deleted','errors'):
            if more.get(field):
                result.setdefault(field,[]).extend(more[field])
        left = [r for r in result['deferred_groups'] if r['scope'] not in waiting]
        left.extend(more.get('deferred_groups',[]))
        if left:
            result['deferred_groups']=left
        else:
            del result['deferred_groups']
        waiting = pending
    return result


def _dispatch_once(args, slot, deadline, only=None):
    retry, bindings = {}, {}
    ev = None
    def prepare():
        nonlocal ev
        ev = native.planning_inventory()

    created, deleted, errors, deferred = [], [], [], []
    result = {'created': created, 'deleted': deleted}
    if not args.keep:
        return result, retry

    def failed(key, members, phase, exc, retryable=False):
        if retryable:
            retry[key] = bindings[key]
        row = {'scope': key, 'datasets': members, 'phase': phase}
        if isinstance(exc, ctl.BusyError):
            deferred.append({**row, 'reason': str(exc)})
        else:
            created.extend(getattr(exc, 'completed', []))
            errors.append({**row, 'error': str(exc)})

    with _cron_lease(args.label, slot, prepare=prepare, until=deadline) as lease:
        # A waiting invocation must not act on old policy or ownership data.
        local = ctl.Files(Path('/var/lib/pve-zfs-manager/scheduler')).read('local.json')
        if not local or not local.get('enabled'):
            raise ctl.ControlError('Guarded scheduler not activated on this node')
        data = policies.load()
        if data['defaults'] is not None:
            args.keep = data['defaults'][args.label]
        if not args.keep:
            return result, retry
        if ev['external']:
            raise ctl.ControlError('Unreviewed external replication overlap')
        groups = {}
        for ds in ev['datasets']:
            name = ds['name']
            try:
                role = native.classify(name, ev)
                if role['role'] not in ('active', 'host-data'):
                    continue
                key = role.get('guest', 'dataset') + ':' + str(role.get('vmid', ds['guid']))
                groups.setdefault(key, []).append(name)
            except Exception as exc:
                errors.append({'dataset': name, 'phase': 'classification', 'error': str(exc)})

        if only is not None:
            for key in only.keys()-groups.keys():
                failed(key, [], 'selection', ctl.BusyError('Deferred group moved or missing'))
            groups = {key:members for key,members in groups.items() if key in only}
        import zfsm_guest_rules as exclusions
        excluded = exclusions.load()
        ready = set()
        generation = local['generation']
        bucket = args.label + ':' + slot

        def create(datasets, run):
            if only is not None:
                # The two guard collections can cross the boundary. Test at
                # the first actual command, never split a multi-pool write.
                original = run
                started = False
                def run(argv, **kwargs):
                    nonlocal started
                    if argv[1]=='snapshot' and not started:
                        if time.monotonic()>=deadline or policies.bucket(args.label,time.time())!=slot:
                            raise ctl.BusyError('Retry window expired during preflight')
                        started=True
                    return original(argv, **kwargs)
            stamp = time.strftime('%Y%m%d-%H%M%S', time.gmtime())
            snap = 'zfs-auto-snap_' + args.label + '-' + stamp + '-zfsm-' + generation[:8]
            completed = policies.create_group(datasets, snap, generation, args.label, slot,
                                              lease=lease, run=run, planned=ev)['completed']
            created.extend(completed)
            ready.update(datasets)

        # Establish complete guest groups before inspecting properties.
        # Up to 12 whole guest groups, never more than the safety boundary's
        # 32 snapshot operands in one pool. Multi-pool guests stay independent.
        def pending_groups(window):
            # Only selected groups consume a batch slot. Empty groups
            # cannot split an otherwise contiguous same-pool batch.
            for key, members in window:
                phase = 'selection'
                try:
                    ident = None
                    guest = key.startswith(('vm:', 'lxc:'))
                    if guest:
                        kind, ident = native.group_binding(members, ev)
                        if ident and excluded.get(ident['uid']) == {'guest':kind, 'rtime':ident['rtime']}:
                            # The target may not yet have reconciled local properties.
                            continue
                    selected = []
                    for name in members:
                        if policies.policy_for(name, ev, data):
                            continue
                        props = policies.properties(name)
                        if any(props[k]['value'] == 'false' for k in
                               ('com.sun:auto-snapshot', 'com.sun:auto-snapshot:' + args.label)):
                            continue
                        selected.append(name)
                    if not selected:
                        continue
                    binding = (generation, tuple(sorted(selected)), tuple(sorted(
                        (ds['name'],ds['guid']) for ds in ev['datasets'] if ds['name'] in members)),
                        ctl.digest(ident), ev.get('node'))
                    if only is not None and binding != only[key]:
                        raise ctl.BusyError('Deferred group binding changed')
                    bindings[key] = binding
                    phase = 'inventory'
                    existing = policies.group_slot((policies.snapshot_rows(ds) for ds in selected),
                                                   generation, bucket, migrated=bool(guest and ident))
                    if existing == generation:
                        if only is None:
                            ready.update(selected)
                    elif existing is None:
                        yield key, selected
                except Exception as exc:
                    failed(key, members, phase, exc)
        def flush(pending):
            for batch in _batches(pending, limit=safety.MAX_SNAPSHOT_TARGETS):
                _guarded_batch(batch, 'creation', create, failed)

        # Compact two adjacent source batches at most. Bound selection
        # latency and never merge a multi-pool guest, even if a rule has
        # excluded all but one of its pools.
        carry = []
        for window in _batches(groups.items(), limit=safety.MAX_SNAPSHOT_TARGETS):
            isolated = len({ds.partition('/')[0] for _,members in window for ds in members})>1
            if isolated:
                flush(carry)
                carry = []
            pending = list(pending_groups(window))
            if carry or isolated or len(pending)==len(window):
                flush(carry+pending)
                carry = []
            else:
                carry = pending
        flush(carry)

        if only is not None:
            # A retry is creation-only. Leave retention for the next regular run.
            ready.clear()
        keep = dict.fromkeys(policies.LABELS, 0)
        keep[args.label] = args.keep
        rule = {**local, 'keep': keep}

        def prune(targets, run):
            safety.execute(['destroy', *targets], lease=lease, managed_policy=generation, run=run, planned=ev)
            deleted.extend(targets)

        # The existing safety boundary still checks each exact target, including
        # policy, holds, clones, replication, dry run and locked owner recheck.
        def candidates():
            # Pack by actual candidates, not by the number of unrelated disks
            # that happened to precede a candidate in the creation phase.
            for key, members in groups.items():
                for ds in members:
                    if ds not in ready:
                        continue
                    try:
                        if native.external_prune_protected(ds, ev):
                            continue
                        rows = policies.snapshot_rows(ds)
                        targets = [snap['name'] for snap in policies.automatic_prune(rows, rule)]
                        if targets:
                            yield key, targets
                    except Exception as exc:
                        failed(key, [ds], 'retention', exc)

        for batch in _batches(candidates()):
            key, targets = batch[0]
            if len(targets) <= BATCH_SIZE:
                _guarded_batch(batch, 'retention', prune, failed)
                continue
            # Oversized groups are isolated. Stop on the first failure.
            for pos in range(0, len(targets), BATCH_SIZE):
                chunk = targets[pos:pos+BATCH_SIZE]
                try:
                    prune(chunk, ctl.command)
                except Exception as exc:
                    failed(key, chunk, 'retention', exc)
                    break

    if errors:
        result['errors'] = errors
    if deferred:
        result['deferred_groups'] = deferred
    return result, retry


def bootstrap():
    """Install migration: protect known existing cron writers, without enabling
    individual policies or approving automatic cluster distribution. A validated
    installer owns the cluster lease already; schedule migration is performed
    after package configuration, outside that installer lease by the next tick.
    """
    if ctl.Files(Path('/var/lib/pve-zfs-manager/scheduler')).read('local.json',{}).get('enabled'):return {'already_guarded':True}
    evidence=activation_evidence(strict_external=False)
    plan=ctl.private_preview('policy-activation',evidence)
    return activate(plan['plan'],enable_policies=False)


def unwrap_for_removal():
    """Reversible package removal/older rollback migration, never a ZFS write.

    Keep current operator-edited counts and disabled lines, replacing only this
    package's exact executable path. A previous original cron backup is not
    blindly restored over later administrator edits.
    """
    import zfsm_autosnap_resolve as resolver
    changes={}
    for relative in set(audit.STANDARD.values()):
        path=Path('/')/relative
        if not path.exists():continue
        path=resolver._safe_path(Path('/'),'/'+relative);before=path.read_bytes()
        after=before.replace(WRAPPER.encode(),b'/usr/sbin/zfs-auto-snapshot')
        if after!=before:changes['/'+relative]={'before':before,'after':after,'stat':path.stat(),'disabled':set()}
    if changes:resolver._backup_and_apply(Path('/'),changes)
    files=ctl.Files(Path('/var/lib/pve-zfs-manager/scheduler'));data=files.read('local.json',{})
    if data:data['enabled']=False;files.write('local.json',data)
    ctl.audit('scheduler-unwrapped-for-package-removal',{'files':list(changes)})
    return {'unwrapped_files':list(changes)}
