#!/usr/bin/env python3
"""Existing guest-rules timer: one bounded orchestration/policy worker."""
import json
import resource
from pathlib import Path
import time
import zfsm_control as ctl


def sample_reports(metrics, policies, native, idle_sample=None):
    # An idle tick or contention before lease entry may share a report. A possible
    # mutation requires a new report after the worker finishes.
    inventory = idle_sample[0] if idle_sample else native.evidence()
    def collect():
        return inventory
    space = metrics.status(sample=True, collect=collect)
    reports = ctl.Files(Path('/var/lib/pve-zfs-manager/cluster-metrics'))
    reports.write('native.json', native.report(inventory))
    reports.write('compliance.json', policies.compliance(collect=collect))
    return space


def cpu_seconds():
    children=resource.getrusage(resource.RUSAGE_CHILDREN)
    return time.process_time()+children.ru_utime+children.ru_stime


def main():
    timings={}
    def timed(name,action):
        start=cpu_seconds()
        try:
            return action()
        finally:
            timings[name]=round(max(0,cpu_seconds()-start),5)

    import zfsm_guest_rules as exclusions
    import zfsm_policies as policies
    import zfsm_fleet as fleet
    import zfsm_cluster_metrics as metrics
    result={}
    import zfsm_scheduler as scheduler
    try:result['scheduler']=timed('scheduler',scheduler.bootstrap)
    except ctl.BusyError as exc:result['scheduler']=ctl.deferred(exc)
    except Exception as exc:result['scheduler']={'error':str(exc)}
    # Mutations are each protected by the same cluster lease. Deploy at most
    # one node per tick, keeping the service bounded and rechecking membership
    # between nodes. Installed nodes resume convergence on the next timer tick.
    files=ctl.Files(Path('/var/lib/pve-zfs-manager/tick'))
    prior=files.read('last.json',{})
    sample=[] if int(time.time())-prior.get('metrics_at',0)>=300 else None
    check_policies = policies.tick if sample is None else lambda: policies.tick(idle_sample=sample)
    for name,action in [('exclusions',exclusions.reconcile),('policies',check_policies)]:
        try:result[name]=timed(name,action)
        except ctl.BusyError as exc:result[name]=ctl.deferred(exc)
        except Exception as exc:result[name]={'error':str(exc)}
    now=int(time.time())
    if now-prior.get('metrics_at',0)>=300:
        try:
            import zfsm_replication as native
            result['metrics']=timed('metrics',lambda:sample_reports(metrics,policies,native,sample))
            prior['metrics_at']=now
        except ctl.BusyError as exc:result['metrics']=ctl.deferred(exc)
        except Exception as exc:result['metrics']={'error':str(exc)}
    if now-prior.get('fleet_at',0)>=300:
        try:
            result['fleet']=timed('fleet',lambda:fleet.periodic(now))
            prior['fleet_at']=now
        except fleet.PollInProgress as exc:
            result['fleet']=dict(ctl.deferred(exc),poll_pending=True)
        except ctl.BusyError as exc:result['fleet']=ctl.deferred(exc)
        except Exception as exc:result['fleet']={'error':str(exc)}
    # Local CPU only, including waited-for children. Keep a bounded history
    # in the existing local state, without extra journals, timers or probes.
    history=prior.get('cpu_history',[])
    if not isinstance(history,list):
        history=[]
    history=history[-159:]
    policy=result['policies']
    mode=('deferred' if policy.get('deferred') else 'error' if policy.get('error') or policy.get('errors')
          else 'idle' if policy.get('idle_local') else 'full' if policy.get('enabled') else 'disabled')
    if mode=='idle' and policy.get('idle_source'):
        mode+='-'+policy['idle_source']
    entry=dict(time=int(time.time()),cpu=timings,mode=mode)
    if policy.get('full_reason'):
        entry['full_reason']=policy['full_reason']
    if 'fleet' in result:
        poll=result['fleet']
        entry['fleet_mode']=('pending' if poll.get('poll_pending') else 'busy' if poll.get('deferred')
                             else 'error' if poll.get('error') else 'shared' if 'shared_poll' in poll else 'polled')
    history.append(entry)
    prior.update(time=now,result=result,cpu_history=history)
    files.write('last.json',prior)
    print(json.dumps(result,ensure_ascii=False))
    return 0

if __name__=='__main__':raise SystemExit(main())
