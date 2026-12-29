#!/usr/bin/env python3
"""JSON CLI used by both native PVE API and administrators."""
import argparse
import json
import os
from pathlib import Path
import sys

import zfsm_control as ctl


def main(argv=None):
    p=argparse.ArgumentParser(description='ZFSM cluster control; automatic deployment requires signed target and test-node validation')
    p.add_argument('action',choices=['retry-preview','retry','compliance','presentation','cached-status','status','refresh','diagnose','replication','space','space-config','rules','rule-save','defaults-save','prune-preview','prune-apply','activate-preview','activate','align','trust','stage','validate','approve','recovery-preview','recover','rollback-preview','rollback'])
    p.add_argument('--scope',choices=['vm','lxc','dataset']);p.add_argument('--target');p.add_argument('--keep');p.add_argument('--schedule');p.add_argument('--plan');p.add_argument('--archive');p.add_argument('--manifest');p.add_argument('--signature');p.add_argument('--key');p.add_argument('--fingerprint');p.add_argument('--receipt');p.add_argument('--transaction');p.add_argument('--dry-run',action='store_true');p.add_argument('--confirm',action='store_true');p.add_argument('--warning',type=int);p.add_argument('--critical',type=int);p.add_argument('--forecast-hours',type=int,default=24)
    a=p.parse_args(argv)
    if os.geteuid()!=0:raise ctl.ControlError('Root required')
    import zfsm_fleet as fleet
    import zfsm_replication as native
    import zfsm_policies as policies
    import zfsm_cluster_metrics as metrics
    import zfsm_scheduler as scheduler
    import zfsm_artifacts as artifacts
    read={'retry-preview','compliance','presentation','cached-status','status','refresh','diagnose','replication','space','rules','prune-preview','activate-preview','recovery-preview','rollback-preview'}
    if a.action not in read and not a.dry_run and not a.confirm:raise ctl.ControlError('Explicit --confirm required for changes')
    keep=policies.counts(ctl.strict_json(a.keep)) if a.keep is not None else None
    schedule=policies.schedule_values(ctl.strict_json(a.schedule),keep) if a.schedule is not None and keep is not None else None
    if a.schedule is not None and (a.action!='rule-save' or keep is None):raise ctl.ControlError('--schedule requires rule-save and all six --keep values')
    if a.action=='retry-preview':result=fleet.retry_evidence() if a.dry_run else fleet.retry_preview()
    elif a.action=='retry':result=fleet.retry_evidence() if a.dry_run else fleet.retry(a.plan)
    elif a.action=='compliance':result=policies.compliance()
    elif a.action=='presentation':result=policies.presentation()
    elif a.action=='cached-status':
        files=ctl.Files();result={'status':files.read('fleet-status.json'),'approved':files.read('approved-release.json'),'rules':files.read('retention.json'),'lease':files.read('mutation-lease.json'),'last_run':files.read('fleet-run.json')}
    elif a.action in ('status','refresh'):
        result=fleet.status()
        if a.action=='refresh':ctl.Files().write('fleet-status.json',result)
    elif a.action=='rules':result=policies.load()
    elif a.action=='diagnose':result={'fleet':fleet.status(),'native':native.report(native.evidence()),'rules':policies.load(),'space':metrics.status()}
    elif a.action=='replication':result=native.report(native.evidence())
    elif a.action=='space':result=metrics.status()
    elif a.action=='space-config':
        value=metrics.thresholds({'warning':a.warning,'critical':a.critical,'forecast_hours':a.forecast_hours})
        if not a.dry_run:
            with ctl.Lease().hold('space-config'):ctl.Files().write('space-thresholds.json',value)
            ctl.audit('space-thresholds-saved',value)
        result=value
    elif a.action=='rule-save':
        if keep is None or a.scope is None or a.target is None:raise ctl.ControlError('--scope, --target and all six --keep values required')
        result=policies.scope(a.scope,a.target,native.evidence()) if a.dry_run else policies.save(a.scope,a.target,keep,schedule=schedule)
    elif a.action=='defaults-save':
        if keep is None:raise ctl.ControlError('Six default counts required')
        result={'defaults':keep,'zfs_changed':False}
        if not a.dry_run:
            with ctl.Lease().hold('defaults-save'):
                files=ctl.Files();data=policies.load(files);data['defaults']=keep;files.write(policies.FILE,data)
            ctl.audit('retention-defaults-saved',result)
    elif a.action=='prune-preview':result=policies.historical_evidence(a.scope,a.target,keep) if a.dry_run else policies.historical_preview(a.scope,a.target,keep)
    elif a.action=='prune-apply':result=policies.historical_evidence(a.scope,a.target,keep) if a.dry_run else policies.historical_apply(a.plan,a.scope,a.target,keep)
    elif a.action=='activate-preview':result=scheduler.activation_evidence() if a.dry_run else scheduler.activation_preview()
    elif a.action=='activate':result=scheduler.activation_evidence() if a.dry_run else scheduler.activate(a.plan)
    elif a.action=='align':result=fleet.converge(dry_run=a.dry_run)
    elif a.action=='trust':
        pem=Path(a.key).read_bytes()
        if a.dry_run:result={'fingerprint':__import__('hashlib').sha256(artifacts.public_der(pem)).hexdigest()}
        else:result={'fingerprint':artifacts.trust_key(pem,a.fingerprint)}
    elif a.action=='stage':
        if a.dry_run:result=artifacts.trusted_verify(Path(a.manifest).read_bytes(),Path(a.signature).read_bytes())
        else:result=fleet.stage(a.archive,Path(a.manifest).read_bytes(),Path(a.signature).read_bytes())
    elif a.action in ('validate','approve'):
        receipt=ctl.strict_json(Path(a.receipt).read_bytes())
        if a.dry_run:result={'candidate':receipt['meta'],'enabled':False}
        else:result=fleet.validate(receipt,a.target) if a.action=='validate' else fleet.approve(receipt)
    elif a.action=='rollback-preview':result=fleet.rollback_evidence(a.target,a.transaction) if a.dry_run else fleet.rollback_preview(a.target,a.transaction)
    elif a.action=='rollback':result=fleet.rollback_evidence(a.target,a.transaction) if a.dry_run else fleet.rollback(a.target,a.transaction,a.plan)
    elif a.action=='recovery-preview':result=fleet.recovery_evidence() if a.dry_run else fleet.recovery_preview()
    elif a.action=='recover':result=fleet.recovery_evidence() if a.dry_run else fleet.recover(a.plan)
    print(json.dumps(result,ensure_ascii=False));return 0

if __name__=='__main__':
    try:raise SystemExit(main())
    except Exception as exc:
        print(json.dumps({'error':str(exc)},ensure_ascii=False),file=sys.stderr);raise SystemExit(1)
