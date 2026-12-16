"""One guarded execution path for existing AutoSnap cron entries.

Activation replaces only command paths in known, backed-up schedules. Timing,
label, keep, disabled state and global defaults stay untouched. There is no new
cleanup timer. Unknown cron shapes abort activation before the first write.
"""
import argparse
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


def dispatch(argv):
    args=invocation(argv)
    local=ctl.Files(Path('/var/lib/pve-zfs-manager/scheduler')).read('local.json')
    if not local or not local.get('enabled'):raise ctl.ControlError('Guarded scheduler not activated on this node')
    if args.keep==0:return {'created':[],'deleted':[]}
    data=policies.load();ev=native.evidence();created=[];deleted=[];errors=[];deferred=[]
    if data['defaults'] is not None:args.keep=data['defaults'][args.label]
    if args.keep==0:return {'created':[],'deleted':[]}
    if ev['external']:raise ctl.ControlError('Unreviewed external replication overlap')
    with ctl.Lease().hold('global-autosnap') as lease:
        groups={}
        # Establish complete guest groups before inspecting properties. If one
        # selected disk fails inspection, do not silently snapshot its siblings.
        for ds in ev['datasets']:
            name=ds['name']
            try:
                role=native.classify(name,ev)
                if role['role'] not in ('active','host-data'):continue
                key=role.get('guest','dataset')+':'+str(role.get('vmid',ds['guid']))
                groups.setdefault(key,[]).append(name)
            except Exception as exc:errors.append({'dataset':name,'phase':'classification','error':str(exc)})
        for key,members in groups.items():
            datasets=[];phase='selection'
            try:
                selected=[]
                for name in members:
                    if policies.policy_for(name,ev,data):continue
                    values=policies.properties(name)
                    if values['com.sun:auto-snapshot']['value']=='false' or values['com.sun:auto-snapshot:'+args.label]['value']=='false':continue
                    selected.append(name)
                datasets=selected
                if not datasets:continue
                phase='inventory'
                slot=policies.bucket(args.label,time.time());rows={ds:policies.snapshot_rows(ds) for ds in datasets}
                exists=[any(s['generation']==local['generation'] and s['bucket']==args.label+':'+slot for s in r) for r in rows.values()]
                if any(exists) and not all(exists):raise ctl.ControlError('Incomplete global snapshot group requires review')
                if not all(exists):
                    phase='creation'
                    stamp=time.strftime('%Y%m%d-%H%M%S',time.gmtime());snap='zfs-auto-snap_'+args.label+'-'+stamp+'-zfsm-'+local['generation'][:8]
                    result=policies.create_group(datasets,snap,local['generation'],args.label,slot,lease=lease)
                    created.extend(result['completed'])
                phase='retention'
                keep=dict.fromkeys(policies.LABELS,0);keep[args.label]=args.keep
                rule={**local,'keep':keep}
                for ds in datasets:
                    if native.external_prune_protected(ds,ev):continue
                    for snap in policies.automatic_prune(policies.snapshot_rows(ds),rule):
                        safety.execute(['destroy',snap['name']],lease=lease,managed_policy=local['generation']);deleted.append(snap['name'])
            except ctl.BusyError as exc:deferred.append({'scope':key,'datasets':members,'phase':phase,'reason':str(exc)})
            except Exception as exc:
                created.extend(getattr(exc,'completed',[]))
                errors.append({'scope':key,'datasets':members,'phase':phase,'error':str(exc)})
    result={'created':created,'deleted':deleted}
    if errors:result['errors']=errors
    if deferred:result['deferred_groups']=deferred
    return result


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
