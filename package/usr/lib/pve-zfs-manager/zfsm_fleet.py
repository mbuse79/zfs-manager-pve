"""Sequential, approval-gated cluster convergence with persistent write leases.

Every installed member may coordinate. A shared lease serializes coordinators;
unknown outcomes block recovery rather than risk a second package transaction.
"""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import time

import zfsm_control as ctl
import zfsm_artifacts as artifacts

CACHE=Path('/var/lib/pve-zfs-manager/artifacts')


def compare(a,b):
    p=subprocess.run(['/usr/bin/dpkg','--compare-versions',a,'gt',b])
    if p.returncode not in (0,1):raise ctl.ControlError('Invalid Debian package version')
    return p.returncode==0


def decision(probe,target):
    if not probe.get('reachable'):return 'offline'
    if probe.get('audit'):return 'package-recovery-required'
    version=probe.get('version')
    if not version:return 'install'
    if compare(version,target['version']):return 'newer-preserved'
    if version!=target['version']:return 'update'
    if probe.get('build_id')!=target['build_id'] or probe.get('drift'):return 'repair'
    return 'compliant' if probe.get('healthy') else 'unhealthy'


def verify_probe(node,roster,probe):
    if probe.get('node')!=node or probe.get('cluster')!=roster.get('identity'):raise ctl.ControlError('Target node/cluster identity mismatch: '+node)
    if not re.match(r'^pve-manager/9\.[0-9]+\.[0-9]+/',probe.get('pve','')):raise ctl.ControlError('Unsupported target PVE identity')
    return probe


def source():
    import zfsm_cluster_remote as remote
    base=Path(remote.__file__).read_text().split("if __name__ == '__main__':",1)[0]
    return base+'\n'+Path(__file__).with_name('zfsm_fleet_remote.py').read_text()+'\nfleet_main()\n'


def send(node,mode,request=None,data=None):
    from zfsm_cluster import ssh_command
    if not re.fullmatch('[A-Za-z0-9][A-Za-z0-9-]{0,62}',node):raise ctl.ControlError('Invalid cluster node')
    argv=['/usr/bin/python3','-c',source(),mode,ctl.canonical(request or {})]
    if node!=ctl.node_name():argv=[*ssh_command(node),shlex.join(argv)]
    p=subprocess.run(argv,input=data or b'',capture_output=True,timeout=900 if mode in ('install','rollback') else 180)
    if len(p.stdout)>(150_000_000 if mode=='bundle' else 8_000_000):raise ctl.ControlError('Excessive remote output')
    try:value=ctl.strict_json(p.stdout)
    except (ValueError,UnicodeError) as exc:raise ctl.ControlError('Native SSH/helper failed: '+node) from exc
    if p.returncode or value.get('error'):raise ctl.ControlError(node+': '+value.get('error','Remote failure'))
    return value


def stage(archive,raw,signature,*,files=None):
    """Explicit staging authenticates the complete archive, but enables nothing."""
    if os.geteuid()!=0:raise ctl.ControlError('Root required')
    files=files or ctl.Files();meta=artifacts.trusted_verify(raw,signature,files)
    data=Path(archive).read_bytes()
    if len(data)>100*1024*1024 or hashlib.sha256(data).hexdigest()!=meta['archive_sha256']:raise ctl.ControlError('Signed archive digest mismatch')
    import tempfile
    import zfsm_cluster_remote as remote
    with tempfile.TemporaryDirectory(prefix='zfsm-stage-') as name:
        remote.unpack(data,meta['archive_sha256'],Path(name))
        deb=Path(name)/('pve-zfs-manager_'+meta['version']+'_all.deb')
        if hashlib.sha256(deb.read_bytes()).hexdigest()!=meta['deb_sha256']:raise ctl.ControlError('Signed package digest mismatch')
    root=CACHE/meta['archive_sha256'];safe=ctl.Files(root);safe.directory(True)
    path=root/'package.zip'
    if path.exists():
        if path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest()!=meta['archive_sha256']:raise ctl.ControlError('Immutable artifact collision')
    else:
        fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,'wb') as f:f.write(data);f.flush();os.fsync(f.fileno())
    receipt={'manifest':base64.b64encode(raw).decode(),'signature':base64.b64encode(signature).decode(),'meta':meta,'source_node':ctl.node_name()}
    safe.write('receipt.json',receipt)
    ctl.audit('artifact-staged',{'sha256':meta['archive_sha256'],'version':meta['version']})
    return receipt


def approved(files=None):return (files or ctl.Files()).read('approved-release.json')


def receipt_data(receipt,transport=send):
    sha=receipt['meta']['archive_sha256'];path=CACHE/sha/'package.zip'
    if path.is_file() and not path.is_symlink():
        data=path.read_bytes()
        if hashlib.sha256(data).hexdigest()==sha:return data
        raise ctl.ControlError('Local artifact cache integrity failure')
    roster=ctl.quorum();nodes=[n['name'] for n in roster['nodes'] if n['online'] and n['name']!=ctl.node_name()]
    nodes.sort(key=lambda node:(node!=receipt['source_node'],node))
    for node in nodes:
        try:
            data=base64.b64decode(transport(node,'bundle',{'sha256':sha})['archive'],validate=True)
            if hashlib.sha256(data).hexdigest()!=sha:continue
            return data
        except Exception:continue
    raise ctl.ControlError('Verified approved artifact unavailable on reachable nodes; no package change started')


def validate(receipt,node,transport=send,files=None):
    """An operator first installs a candidate on a selected test node. Validation
    requires its real installed version, build, runtime hashes and service/API
    health, plus the test suite attestation signed by the release authority.
    """
    files=files or ctl.Files()
    meta=artifacts.trusted_verify(base64.b64decode(receipt['manifest']),base64.b64decode(receipt['signature']),files)
    roster=ctl.quorum()
    if node not in {n['name'] for n in roster['nodes'] if n['online']}:raise ctl.ControlError('Reachable validation node required')
    probe=transport(node,'probe',{'target':meta})
    verify_probe(node,roster,probe)
    if decision(probe,meta)!='compliant':raise ctl.ControlError('Test node has not passed exact artifact/runtime/API/service validation')
    record={'artifact':meta['archive_sha256'],'build_id':meta['build_id'],'node':node,'time':int(time.time()),'probe':probe}
    with ctl.cluster_lock():files.write('validation.json',record)
    ctl.audit('artifact-host-validated',record)
    return record


def approve(receipt,*,files=None,transport=send):
    files=files or ctl.Files();meta=artifacts.trusted_verify(base64.b64decode(receipt['manifest']),base64.b64decode(receipt['signature']),files)
    with ctl.Lease(files).hold('approval'):
        validation=files.read('validation.json')
        if not validation or validation['artifact']!=meta['archive_sha256'] or validation['build_id']!=meta['build_id']:raise ctl.ControlError('Real test node validation required before approval')
        current=approved(files)
        if current and compare(current['meta']['version'],meta['version']):raise ctl.ControlError('Approved target downgrade refused')
        probe=transport(validation['node'],'probe',{'target':meta})
        verify_probe(validation['node'],ctl.quorum(),probe)
        if decision(probe,meta)!='compliant':raise ctl.ControlError('Validation node no longer matches approved candidate')
        files.write('approved-release.json',{**receipt,'approved_at':int(time.time()),'automatic':True,'validation':validation})
    ctl.audit('artifact-approved',{'version':meta['version'],'sha256':meta['archive_sha256']})
    return {'approved':meta,'automatic':True}


def status(*,files=None,transport=send):
    files=files or ctl.Files();target=approved(files);roster=ctl.quorum();rows=[]
    for node in roster['nodes']:
        if not node['online']:rows.append({'node':node['name'],'reachable':False,'action':'offline'});continue
        try:
            probe=transport(node['name'],'probe',{'target':target['meta'] if target else None})
            verify_probe(node['name'],roster,probe)
            rows.append({**probe,'node':node['name'],'action':decision(probe,target['meta']) if target else 'no-approved-target'})
        except Exception as exc:rows.append({'node':node['name'],'reachable':False,'action':'unreachable','error':str(exc)})
    return {'cluster':roster,'approved':target['meta'] if target else None,'automatic':bool(target and target.get('automatic')),
            'nodes':rows,'lease':files.read('mutation-lease.json'),'last_run':files.read('fleet-run.json')}


def _roster_key(roster):
    return (roster.get('identity'), sorted((r['name'],r['online']) for r in roster['nodes']))


class PollInProgress(ctl.BusyError):
    """A competing timer can wait until the next regular tick."""


def _poll_ready(files):
    prior=files.read('fleet-run.json')
    target=approved(files)
    if prior and target and prior.get('quarantined_artifact')==target['meta']['archive_sha256']:
        raise ctl.ControlError('Artifact quarantined after failed update')
    ctl.check_contention(files)
    return prior,target


def _reserve_poll(files, now, old):
    """Short advisory ticket only. No package rights or live lock over SSH."""
    import secrets
    with ctl.cluster_lock():
        prior,target=_poll_ready(files)
        if (files.read('fleet-status.json') or {})!=old:
            raise PollInProgress('New fleet observation available')
        context=ctl.digest([old,prior,target])
        other=files.read('fleet-poll.json')
        if (isinstance(other,dict) and other.get('context')==context
                and type(other.get('start')) is int and 0<=now-other['start']<90):
            raise PollInProgress('Fleet poll in progress')
        ticket=dict(start=now,context=context,id=secrets.token_hex(16),owner=ctl.node_name())
        files.write('fleet-poll.json',ticket)
        return ticket


def _check_ticket(files,ticket):
    if files.read('fleet-poll.json')!=ticket:
        raise PollInProgress('Fleet poll superseded')


def periodic(now, *, files=None, transport=send):
    """Deduplicate completed healthy timer polls. No shared write approvals.

    A missed or concurrent sample can cause an extra scan, never a deployment.
    Manual status, repair and convergence calls bypass this timer hint.
    """
    files=files or ctl.Files()
    prior,target=_poll_ready(files)
    old=files.read('fleet-status.json') or {}
    stamp=old.get('polled_at')
    # Timer only. An obsolete approved build has no upgrade work on any
    # member. Keep all existing trust, context, health and quorum checks.
    rows=old.get('nodes')
    preserved=(isinstance(rows,list) and rows and all(
        isinstance(r,dict) and r.get('action')=='newer-preserved' and
        not r.get('audit') and r.get('version') for r in rows))
    horizon=540 if preserved else 300
    if type(stamp) is int and 0<=now-stamp<horizon and old.get('automatic') is True:
        if (target and target.get('automatic') and old.get('target_digest')==ctl.digest(target)
                and old.get('approved')==target['meta'] and old.get('last_run')==prior
                and prior and prior.get('enabled') is True):
            ctl.check_contention(files)
            roster=ctl.idle_roster()
            rows=old.get('nodes',[])
            if (rows and _roster_key(roster)==_roster_key(old['cluster'])
                    and all(n['online'] for n in roster['nodes'])
                    and sorted(r['node'] for r in rows)==sorted(n['name'] for n in roster['nodes'])
                    and all(r.get('healthy') is True and r.get('reachable') is True
                            and r.get('action') in ('compliant','newer-preserved') for r in rows)):
                meta=artifacts.trusted_verify(base64.b64decode(target['manifest']),base64.b64decode(target['signature']),files)
                if meta!=target['meta']:raise ctl.ControlError('Approved metadata mismatch')
                return {'enabled':True,'shared_poll':stamp,'nodes':[]}
    ticket=_reserve_poll(files,now,old)
    observed={}
    result=converge(files=files,transport=transport,max_changes=1,observed=observed,
                    timer_poll=True,ticket=ticket)
    if not observed:
        # No shared idle shortcut for disabled, unhealthy or post-deploy reports.
        fresh=status(files=files,transport=transport)
        with ctl.cluster_lock():
            _check_ticket(files,ticket)
            if files.read('fleet-run.json')!=fresh['last_run']:
                raise ctl.BusyError('Cluster changed during status poll')
            files.write('fleet-status.json',fresh)
    return result


def converge(*,files=None,transport=send,dry_run=False,max_changes=64,observed=None,timer_poll=False,ticket=None):
    files=files or ctl.Files();target=approved(files)
    if not target or not target.get('automatic'):return {'enabled':False,'nodes':[]}
    meta=artifacts.trusted_verify(base64.b64decode(target['manifest']),base64.b64decode(target['signature']),files)
    if dry_run:return status(files=files,transport=transport)
    def check_quarantine():
        prior=files.read('fleet-run.json',{})
        if prior.get('quarantined_artifact')==meta['archive_sha256']:raise ctl.ControlError('Artifact quarantined after failed update; diagnose and explicitly recover')
    # A busy hint may only defer. The authoritative acquisition below is
    # still required, including after a race with a new writer.
    check_quarantine()
    ctl.check_contention(files)
    previous_run=files.read('fleet-run.json') if timer_poll else None
    inventory=status(files=files,transport=transport)
    check_quarantine()
    # A fully healthy timer poll publishes observations only. Serialize that
    # metadata against deployment/approval, but never claim a package writer.
    rows=inventory['nodes']
    if (timer_poll and observed is not None and inventory['approved']==meta
            and inventory['automatic'] and rows and all(
                row.get('healthy') is True and row.get('reachable') is True
                and row['action'] in ('compliant','newer-preserved') for row in rows)):
        result={'enabled':True,'time':int(time.time()),'nodes':[
            {'node':r['node'],'status':r['action']} for r in rows]}
        with ctl.cluster_lock():
            ctl.check_contention(files)
            check_quarantine()
            if approved(files)!=target or files.read('fleet-run.json')!=previous_run:
                raise ctl.BusyError('Cluster changed during status poll')
            if ticket is not None:
                _check_ticket(files,ticket)
            files.write('fleet-run.json',result)
            observed.update(inventory,target_digest=ctl.digest(target),last_run=result,
                            lease=files.read('mutation-lease.json'))
            if ticket is not None:
                observed['polled_at']=ticket['start']
                files.write('fleet-status.json',observed)
        return result
    manager=ctl.Lease(files);results=[];data=None
    with manager.hold('deploy') as lease:
        if ticket is not None:
            _check_ticket(files,ticket)
            check_quarantine()
            if approved(files)!=target or files.read('fleet-run.json')!=previous_run:
                raise ctl.BusyError('Cluster changed during deployment poll')
        for row in sorted(inventory['nodes'],key=lambda r:(r['node']==ctl.node_name(),r['node'])):
            node=row['node'];action=row['action']
            if sum(r.get('status')=='installed' for r in results)>=max_changes:break
            if action not in ('install','update','repair'):
                results.append({'node':node,'status':action});continue
            live=ctl.quorum()
            if node not in {n['name'] for n in live['nodes'] if n['online']}:
                results.append({'node':node,'status':'offline'});continue
            if approved(files)!=target:raise ctl.ControlError('Approved target changed during rollout')
            fresh=transport(node,'probe',{'target':meta})
            verify_probe(node,live,fresh)
            action=decision(fresh,meta)
            if action not in ('install','update','repair'):results.append({'node':node,'status':action});continue
            if data is None:data=receipt_data(target,transport)
            manager.phase(lease['id'],'installing')
            try:
                result=transport(node,'install',{'receipt':target,'lease':lease['id'],'expected':fresh},data)
                if not result.get('ok') and result.get('rolled_back'):
                    manager.phase(lease['id'],'checked')
                    raise ctl.ControlError('Update failed; verified previous version restored: '+str(result.get('error_detail')))
                health=transport(node,'probe',{'target':meta})
                verify_probe(node,ctl.quorum(),health)
                if not result.get('ok') or decision(health,meta)!='compliant':raise ctl.ControlError('Post-install verification failed')
                results.append({'node':node,'status':'installed','build_id':meta['build_id'],'time':int(time.time())})
                manager.phase(lease['id'],'checked')
            except Exception as exc:
                # Remote executor attempts an exact verified previous-package
                # rollback itself. A lost connection remains unknown and keeps
                # the global lease blocked until independent recovery checks.
                files.write('fleet-run.json',{'time':int(time.time()),'nodes':results,'failed_node':node,'error':str(exc),'quarantined_artifact':meta['archive_sha256']})
                raise
        result={'enabled':True,'time':int(time.time()),'nodes':results};files.write('fleet-run.json',result)
    # Reuse only for the dashboard after a no-op, never for a deployment.
    if (ticket is None and observed is not None and approved(files)==target and inventory['approved']==meta
            and all(row['status'] in ('compliant','newer-preserved') for row in results)):
        observed.update(inventory, target_digest=ctl.digest(target), last_run=result, lease=files.read('mutation-lease.json'))
    return result


def recovery_evidence(transport=send,files=None):
    files=files or ctl.Files();lease=files.read('mutation-lease.json')
    if not lease or lease.get('status') not in ('held','recovery_required') or lease.get('expires',0)>=time.time():raise ctl.ControlError('Only expired, uncertain leases may be recovered')
    roster=ctl.quorum();nodes=[]
    for node in roster['nodes']:
        if not node['online']:raise ctl.ControlError('Recovery requires all cluster nodes reachable')
        probe=transport(node['name'],'recovery-probe',{'lease':lease})
        if probe.get('transaction_active') or probe.get('owner_alive') or probe.get('audit'):raise ctl.ControlError('Live/unfinished transaction still present: '+node['name'])
        nodes.append({'node':node['name'],'version':probe.get('version'),'healthy':probe.get('healthy'),'build_id':probe.get('build_id')})
    return {'lease':lease,'nodes':sorted(nodes,key=lambda row:row['node'])}


def recovery_preview():return ctl.private_preview('fleet-recovery',recovery_evidence())


def recover(plan):
    evidence=recovery_evidence();ctl.consume_preview(plan,'fleet-recovery',evidence)
    files=ctl.Files()
    with ctl.cluster_lock():
        if files.read('mutation-lease.json')!=evidence['lease']:raise ctl.ControlError('Lease changed during recovery')
        lease=evidence['lease'];lease.update(status='recovered',recovered_at=int(time.time()),recovery_nodes=evidence['nodes'])
        files.write('mutation-lease.json',lease)
    ctl.audit('fleet-lease-recovered',evidence)
    return lease


def rollback_evidence(node,transaction,transport=send):
    roster=ctl.quorum()
    if node not in {n['name'] for n in roster['nodes'] if n['online']}:raise ctl.ControlError('Reachable rollback target required')
    info=transport(node,'rollback-info',{'transaction':transaction})
    current=info['current'];verify_probe(node,roster,current)
    if current.get('audit'):raise ctl.ControlError('Package recovery required before rollback')
    # Exclude observation timestamps/logs from a stable, five-minute preview.
    current={k:v for k,v in current.items() if k not in ('time','integration_log')}
    return {'node':node,'transaction':transaction,'previous':info['previous'],'current':current}


def rollback_preview(node,transaction):return ctl.private_preview('fleet-rollback',rollback_evidence(node,transaction))


def rollback(node,transaction,plan,transport=send):
    manager=ctl.Lease()
    with manager.hold('rollback',[node]) as lease:
        evidence=rollback_evidence(node,transaction,transport);ctl.consume_preview(plan,'fleet-rollback',evidence)
        manager.phase(lease['id'],'rolling-back')
        result=transport(node,'rollback',{'transaction':transaction,'previous':evidence['previous'],'lease':lease['id']})
        manager.phase(lease['id'],'checked')
        # Freeze the approved automatic target after an operator rollback so the
        # following timer cannot immediately re-apply the rejected version.
        files=ctl.Files();target=approved(files)
        if target:target['automatic']=False;files.write('approved-release.json',target)
    ctl.audit('fleet-rollback-completed',{'node':node,'transaction':transaction,'result':result})
    return result


def retry_evidence(*,files=None,transport=send):
    files=files or ctl.Files();target=approved(files);run=files.read('fleet-run.json',{})
    if not target or run.get('quarantined_artifact')!=target['meta']['archive_sha256']:raise ctl.ControlError('No matching quarantined target')
    meta=artifacts.trusted_verify(base64.b64decode(target['manifest']),base64.b64decode(target['signature']),files)
    validation=files.read('validation.json')
    if not validation or validation.get('artifact')!=meta['archive_sha256']:raise ctl.ControlError('Repeat exact candidate validation before retry')
    roster=ctl.quorum();nodes=[]
    wanted={validation['node'],run.get('failed_node')}
    for node in sorted(n for n in wanted if n):
        if node not in {n['name'] for n in roster['nodes'] if n['online']}:raise ctl.ControlError('Retry/validation node must be reachable')
        probe=transport(node,'probe',{'target':meta});verify_probe(node,roster,probe)
        if probe.get('audit') or not probe.get('healthy'):raise ctl.ControlError('Retry node health not verified: '+node)
        if node==validation['node'] and decision(probe,meta)!='compliant':raise ctl.ControlError('Validation node no longer matches exact candidate')
        nodes.append({k:probe.get(k) for k in ('node','version','build_id','drift','healthy','services')})
    return {'artifact':meta['archive_sha256'],'failure':run,'nodes':nodes}


def retry_preview():return ctl.private_preview('fleet-retry',retry_evidence())


def retry(plan):
    files=ctl.Files()
    with ctl.Lease(files).hold('retry'):
        evidence=retry_evidence(files=files);ctl.consume_preview(plan,'fleet-retry',evidence)
        run=files.read('fleet-run.json');run.pop('quarantined_artifact',None);run['retry_authorized_at']=int(time.time());files.write('fleet-run.json',run)
    ctl.audit('fleet-retry-authorized',{'artifact':evidence['artifact']})
    return {'quarantine_cleared':True,'automatic':bool(approved(files).get('automatic'))}
