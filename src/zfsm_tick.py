#!/usr/bin/env python3
"""Existing guest-rules timer: one bounded orchestration/policy worker."""
import json
from pathlib import Path
import time
import zfsm_control as ctl


def main():
    import zfsm_guest_rules as exclusions
    import zfsm_policies as policies
    import zfsm_fleet as fleet
    import zfsm_cluster_metrics as metrics
    result={}
    import zfsm_scheduler as scheduler
    try:result['scheduler']=scheduler.bootstrap()
    except ctl.BusyError as exc:result['scheduler']=ctl.deferred(exc)
    except Exception as exc:result['scheduler']={'error':str(exc)}
    # Mutations are each protected by the same cluster lease. Deploy at most
    # one node per tick, keeping the service bounded and rechecking membership
    # between nodes. Installed nodes resume convergence on the next timer tick.
    for name,action in [('exclusions',exclusions.reconcile),('policies',policies.tick)]:
        try:result[name]=action()
        except ctl.BusyError as exc:result[name]=ctl.deferred(exc)
        except Exception as exc:result[name]={'error':str(exc)}
    files=ctl.Files(Path('/var/lib/pve-zfs-manager/tick'))
    prior=files.read('last.json',{});now=int(time.time())
    if now-prior.get('metrics_at',0)>=300:
        try:
            result['metrics']=metrics.status(sample=True);prior['metrics_at']=now
            import zfsm_replication as native
            ctl.Files(Path('/var/lib/pve-zfs-manager/cluster-metrics')).write('native.json',native.report(native.evidence()))
            ctl.Files(Path('/var/lib/pve-zfs-manager/cluster-metrics')).write('compliance.json',policies.compliance())
        except ctl.BusyError as exc:result['metrics']=ctl.deferred(exc)
        except Exception as exc:result['metrics']={'error':str(exc)}
    if now-prior.get('fleet_at',0)>=300:
        try:
            result['fleet']=fleet.converge(max_changes=1);prior['fleet_at']=now
            ctl.Files().write('fleet-status.json',fleet.status())
        except ctl.BusyError as exc:result['fleet']=ctl.deferred(exc)
        except Exception as exc:result['fleet']={'error':str(exc)}
    prior.update(time=now,result=result);files.write('last.json',prior)
    print(json.dumps(result,ensure_ascii=False))
    return 0

if __name__=='__main__':raise SystemExit(main())
