"""Cluster retention rules. Saving is read-only with respect to ZFS.

The existing timer executes managed rules. Only snapshots tagged with the current
policy generation are pruned automatically; historical snapshots need a separate
frozen, expiring preview and explicit confirmation. No replication jobs change.
"""
from datetime import datetime,timezone
import json
from pathlib import Path
import re
import secrets
import time

import zfsm_control as ctl
import zfsm_replication as native
import zfsm_safety as safety

LABELS=('frequent','hourly','daily','weekly','monthly','yearly')
FILE='retention.json'
DEFAULT={'schema':1,'enabled':False,'rules':{},'defaults':None}


def counts(value):
    if not isinstance(value,dict) or set(value)!=set(LABELS) or any(type(v) is not int or v<0 or v>10000 for v in value.values()):raise ctl.ControlError('Six integer retention values 0..10000 required')
    return value


CADENCE={'frequent':(15,'minutes'),'hourly':(1,'hours'),'daily':(1,'days'),'weekly':(1,'weeks'),'monthly':(1,'months'),'yearly':(1,'years')}
UNITS=('minutes','hours','days','weeks','months','years')


def legacy_schedule(keep):
    return {label:{'enabled':keep[label]>0,'every':CADENCE[label][0],'unit':CADENCE[label][1]} for label in LABELS}


def schedule_values(value,keep):
    if not isinstance(value,dict) or set(value)!=set(LABELS):raise ctl.ControlError('Six creation schedules required')
    for spec in value.values():
        if not isinstance(spec,dict) or set(spec)!={'enabled','every','unit'} or type(spec['enabled']) is not bool or type(spec['every']) is not int or not 1<=spec['every']<=10000 or spec['unit'] not in UNITS:raise ctl.ControlError('Creation schedule requires enabled, every 1..10000 and a supported unit')
    if any(value[label]['enabled'] and keep[label]==0 for label in LABELS):raise ctl.ControlError('Enabled creation requires retention at least 1; disable creation separately')
    return value


def rule_schedule(rule):return schedule_values(rule.get('schedule',legacy_schedule(rule['keep'])),rule['keep'])


def scheduled_bucket(label,now,spec):
    if (spec['every'],spec['unit'])==CADENCE[label]:return bucket(label,now)
    every=spec['every'];unit=spec['unit'];dt=datetime.fromtimestamp(now,timezone.utc)
    if unit=='months':index=((dt.year-1970)*12+dt.month-1)//every
    elif unit=='years':index=(dt.year-1970)//every
    else:
        period=every*{'minutes':60,'hours':3600,'days':86400,'weeks':604800}[unit]
        index=int((now-(345600 if unit=='weeks' else 0))//period)
    return 'every-'+str(every)+'-'+unit+'-'+str(index)


def load(files=None):
    data=(files or ctl.Files()).read(FILE,json.loads(json.dumps(DEFAULT)))
    if data.get('schema') not in (1,2) or type(data.get('enabled')) is not bool or not isinstance(data.get('rules'),dict):raise ctl.ControlError('Unsupported retention configuration')
    if data.get('defaults') is not None:counts(data['defaults'])
    for key,r in data['rules'].items():
        if r.get('key')!=key or not re.fullmatch('[a-f0-9]{32}',r.get('generation','')):raise ctl.ControlError('Invalid policy identity')
        counts(r['keep'])
        if data['schema']==2 and 'schedule' not in r:raise ctl.ControlError('Missing creation schedule in schema 2')
        rule_schedule(r)
    return data


def scope(kind,value,ev):
    if kind in ('vm','lxc'):
        if not str(value).isascii() or not str(value).isdigit():raise ctl.ControlError('Invalid guest ID')
        rows=[r for r in ev['configs'] if r['guest']==kind and r['vmid']==int(value)]
        if not rows:raise ctl.ControlError('Guest has no supported ZFS volumes')
        identities={ctl.canonical(r.get('identity')) for r in rows}
        if len(identities)!=1 or rows[0].get('identity') is None:raise ctl.ControlError('Native UID/rtime identity required')
        ident=rows[0]['identity']
        # A reused numeric VM ID or a restore must never inherit an old rule.
        owners={(r['guest'],r['vmid'],r['node']) for r in ev['configs'] if r.get('identity')==ident}
        if len(owners)!=1 or ('identities' in ev and len(ev['identities'].get(ident['uid'],[]))!=1):raise ctl.ControlError('Duplicate guest identity')
        return {'key':kind+':'+ident['uid']+':'+ident['rtime'],'kind':kind,'identity':ident,'vmid':int(value)}
    if kind=='dataset':
        ds=next((d for d in ev['datasets'] if d['name']==value),None)
        if not ds or native.classify(value,ev)['role']!='host-data':raise ctl.ControlError('Dataset rule requires independent local host data; use guest rule for guest disks')
        return {'key':'dataset:'+ev['node']+':'+ds['guid'],'kind':'dataset','guid':ds['guid'],'node':ev['node'],'dataset':value}
    raise ctl.ControlError('Scope must be vm, lxc or dataset')


def matches(rule,row,ev):
    if rule['kind']=='dataset':return ev['node']==rule['node'] and row.get('guid')==rule['guid']
    return row.get('guest')==rule['kind'] and row.get('identity')==rule['identity']


def policy_for(dataset,ev,data):
    role=native.classify(dataset,ev)
    candidate=role.get('config') or next(d for d in ev['datasets'] if d['name']==dataset)
    found=[r for r in data['rules'].values() if matches(r,candidate,ev)]
    if len(found)>1:raise ctl.ControlError('Overlapping retention scopes')
    if found and found[0]['kind']!='dataset':
        rule=found[0];owners={(r['guest'],r['vmid'],r['node']) for r in ev['configs'] if r.get('identity')==rule['identity']}
        if len(owners)!=1 or ('identities' in ev and len(ev['identities'].get(rule['identity']['uid'],[]))!=1):raise ctl.ControlError('Duplicate policy identity; no automatic action')
    return found[0] if found else None


def save(kind,value,keep,*,schedule=None,files=None,collect=native.evidence):
    counts(keep);ctl.quorum();ev=collect();identity=scope(kind,value,ev);files=files or ctl.Files()
    with ctl.Lease(files).hold('policy-save'), ctl.cluster_lock():
        data=load(files)
        existing=data['rules'].get(identity['key'])
        explicit=schedule is not None or data['schema']==2
        effective=schedule_values(schedule if schedule is not None else (rule_schedule(existing) if existing and explicit else legacy_schedule(keep)),keep)
        if existing and existing['keep']==keep and rule_schedule(existing)==effective:return {'rule':existing,'unchanged':True,'zfs_changed':False,'historical_snapshots_deleted':0}
        rule={**identity,'keep':keep,'generation':secrets.token_hex(16),'saved_at':int(time.time()),'timezone':'UTC','historical_pruning':False}
        if explicit:
            for previous in data['rules'].values():previous['schedule']=rule_schedule(previous)
            data['schema']=2;rule['schedule']=effective
        data['rules'][rule['key']]=rule;files.write(FILE,data)
    ctl.audit('retention-saved',{'scope':identity,'keep':keep,'generation':rule['generation']})
    return {'rule':rule,'zfs_changed':False,'historical_snapshots_deleted':0}


def bucket(label,now):
    dt=datetime.fromtimestamp(now,timezone.utc)
    if label=='frequent':return dt.strftime('%Y%m%d%H')+str(dt.minute//15)
    return {'hourly':dt.strftime('%Y%m%d%H'),'daily':dt.strftime('%Y%m%d'),
            'weekly':dt.strftime('%G%V'),'monthly':dt.strftime('%Y%m'),'yearly':dt.strftime('%Y')}[label]


def snapshot_rows(dataset,run=ctl.command):
    props='name,creation,org.bumavory:zfsm-policy,org.bumavory:zfsm-bucket,guid'
    raw=run(['/usr/sbin/zfs','list','-H','-p','-t','snapshot','-o',props,'-r',dataset])
    result=[]
    for line in raw.splitlines():
        fields=line.split('\t')
        if len(fields)!=5:raise ctl.ControlError('Invalid snapshot metadata')
        name,created,generation,slot,guid=fields
        if not name.startswith(dataset+'@'):continue
        snap=name.split('@',1)[1]
        if not safety.SNAP.fullmatch(snap) or not created.isdigit() or not guid.isdigit():raise ctl.ControlError('Invalid snapshot inventory')
        m=re.match(r'^zfs-auto-snap_(frequent|hourly|daily|weekly|monthly|yearly)-',snap)
        result.append({'name':name,'snapshot':snap,'creation':int(created),'generation':generation,'bucket':slot,'guid':guid,'label':m[1] if m else None})
    return sorted(result,key=lambda r:(r['creation'],r['name']))


def automatic_prune(rows,rule):
    result=[]
    for label,keep in rule['keep'].items():
        # Zero stops creation, never a request to delete an entire category.
        if not keep:continue
        owned=[r for r in rows if r['label']==label and r['generation']==rule['generation'] and r['creation']>=rule['saved_at']]
        result.extend(owned[:-keep])
    return result


def property_value(value,source):
    if value=='-' and source=='-':return {'value':'-','source':'-'}
    if value not in ('true','false'):raise ctl.ControlError('Invalid AutoSnap property value/source')
    if source not in ('local','received','default'):
        prefix='inherited from '
        if not source.startswith(prefix) or not native.SAFE.fullmatch(source[len(prefix):]) or any(part in ('.','..') for part in source[len(prefix):].split('/')):raise ctl.ControlError('Invalid AutoSnap property source')
    return {'value':value,'source':source}


def properties(dataset,run=ctl.command):
    raw=run(['/usr/sbin/zfs','get','-H','-o','property,value,source',','.join(safety.PROPS),dataset])
    result={}
    for line in raw.splitlines():
        cols=line.split('\t')
        if len(cols)!=3 or cols[0] not in safety.PROPS or cols[0] in result:raise ctl.ControlError('Incomplete/duplicate AutoSnap properties')
        result[cols[0]]=property_value(cols[1],cols[2])
    if set(result)!=set(safety.PROPS):raise ctl.ControlError('Incomplete AutoSnap properties')
    return result


def restoration_commands(dataset,before):
    if not isinstance(before,dict) or set(before)!=set(safety.PROPS):raise ctl.ControlError('Incomplete original AutoSnap properties')
    commands=[]
    for prop in safety.PROPS:
        row=before[prop]
        if not isinstance(row,dict) or set(row)!={'value','source'}:raise ctl.ControlError('Invalid original property record')
        original=property_value(row['value'],row['source'])
        if original['source']=='local':args=['set',prop+'='+original['value'],dataset]
        elif original['source']=='received':args=['inherit','-S',prop,dataset]
        else:args=['inherit',prop,dataset]
        commands.append(args)
    return commands


def suppress(dataset,role,*,lease,run=ctl.command,files=None):
    """Record before first write, then false only. Never erase inherited intent."""
    files=files or ctl.Files(Path('/var/lib/pve-zfs-manager/passive-state'))
    key=ctl.digest({'dataset':dataset})+'.json';old=files.read(key)
    values=properties(dataset,run)
    if old is None:
        guid=next(d['guid'] for d in native.dataset_inventory() if d['name']==dataset)
        old={'dataset':dataset,'guid':guid,'before':values,'role':role,'state':'prepared'};files.write(key,old)
    if all(v['value']=='false' for v in values.values()):return
    safety.execute(['set',*[p+'=false' for p in safety.PROPS],dataset],lease=lease,allow_passive=True,run=run)
    old['state']='suppressed';files.write(key,old)


def restore_promoted(dataset,ev,*,lease,run=ctl.command,files=None):
    files=files or ctl.Files(Path('/var/lib/pve-zfs-manager/passive-state'))
    key=ctl.digest({'dataset':dataset})+'.json';old=files.read(key)
    if not old or old['role']!='passive-native' or old['state']!='suppressed':return False
    current=next(d for d in ev['datasets'] if d['name']==dataset)
    if old.get('guid')!=current['guid']:raise ctl.ControlError('Dataset identity changed since passive suppression')
    values=properties(dataset,run)
    if not all(v=={'value':'false','source':'local'} for v in values.values()):raise ctl.ControlError('Passive override changed externally; promotion requires review')
    role=native.classify(dataset,ev)
    import zfsm_guest_rules as exclusions
    identity=role.get('config',{}).get('identity')
    if identity and exclusions.load().get(identity['uid'])=={'guest':role['guest'],'rtime':identity['rtime']}:return False
    for args in restoration_commands(dataset,old['before']):
        safety.execute(args,lease=lease,run=run)
    old['state']='restored';files.write(key,old)
    return True


class SnapshotGroupError(ctl.ControlError):
    def __init__(self,message,completed):
        super().__init__(message);self.completed=list(completed)


def create_group(datasets,name,generation,label,slot,*,lease,run=ctl.command):
    pools={}
    for ds in sorted(datasets):pools.setdefault(ds.split('/')[0],[]).append(ds)
    completed=[]
    try:
        for pool,members in sorted(pools.items()):
            safety.execute(['snapshot','-o','org.bumavory:zfsm-policy='+generation,'-o','org.bumavory:zfsm-bucket='+label+':'+slot,*[ds+'@'+name for ds in members]],lease=lease,run=run)
            completed.extend(ds+'@'+name for ds in members)
    except Exception as exc:
        if isinstance(exc,ctl.BusyError) and not completed:raise
        ctl.audit('policy-snapshot-group-incomplete',{'snapshot':name,'completed':completed,'expected':datasets,'error':str(exc)})
        raise SnapshotGroupError('Incomplete non-atomic snapshot group; review required. Completed='+ctl.canonical(completed)+'; '+str(exc),completed) from exc
    return {'completed':completed,'non_atomic':len(pools)>1}


def tick(*,collect=native.evidence,run=ctl.command,files=None,now=None):
    data=load(files)
    local=ctl.Files(Path('/var/lib/pve-zfs-manager/scheduler')).read('local.json',{})
    if not data['enabled'] or not local.get('enabled'):return {'enabled':False,'changed':[]}
    ctl.quorum();ev=collect();changed=[];errors=[];deferred=[];now=int(time.time()) if now is None else now
    deadline=time.monotonic()+60
    def finish(pending=False):
        result={'enabled':True,'changed':changed,'errors':errors}
        if deferred:result['deferred_groups']=deferred
        if pending:result['deferred']=True
        return result
    def problem(scope,exc):
        if isinstance(exc,ctl.BusyError):deferred.append({**scope,**ctl.deferred(exc)})
        else:errors.append({**scope,'error':str(exc)})
    with ctl.Lease().hold('policies') as lease:
        groups={}
        for ds in ev['datasets']:
            if time.monotonic()>=deadline:return finish(True)
            name=ds['name'];role=native.classify(name,ev)
            if role['role'] in ('passive-native','vm-state'):
                try:suppress(name,role['role'],lease=lease,run=run);changed.append({'dataset':name,'action':'suppress-passive-or-state'})
                except Exception as exc:problem({'dataset':name},exc)
                continue
            rule=policy_for(name,ev,data)
            if role['role']=='active' and not rule:
                try:
                    if restore_promoted(name,ev,lease=lease,run=run):changed.append({'dataset':name,'action':'restore-promoted'})
                except Exception as exc:problem({'dataset':name},exc)
            if not rule or role['role'] not in ('active','host-data'):continue
            groups.setdefault(rule['key'],{'rule':rule,'datasets':[]})['datasets'].append(name)
        for group in groups.values():
            rule=group['rule'];datasets=sorted(group['datasets'])
            try:
                if native.busy(ev):raise ctl.BusyError('Cluster activity; retry after current task')
                if ev.get('external'):raise ctl.ControlError('External replication requires adapter review')
                # Explicit exclusions always take precedence over a retention rule.
                import zfsm_guest_rules as exclusions
                excluded=exclusions.load()
                if rule.get('identity') and excluded.get(rule['identity']['uid'])=={'guest':rule['kind'],'rtime':rule['identity']['rtime']}:continue
                for ds in datasets:suppress(ds,'managed-policy',lease=lease,run=run)
                for label,keep in rule['keep'].items():
                    if time.monotonic()>=deadline:return finish(True)
                    spec=rule_schedule(rule)[label]
                    if not spec['enabled']:continue
                    slot=scheduled_bucket(label,now,spec)
                    inventories={ds:snapshot_rows(ds,run) for ds in datasets}
                    exists=[any(s['generation']==rule['generation'] and s['bucket']==label+':'+slot for s in rows) for rows in inventories.values()]
                    if any(exists) and not all(exists):raise ctl.ControlError('Incomplete snapshot group requires review')
                    if not all(exists):
                        name='zfs-auto-snap_'+label+'-'+datetime.fromtimestamp(now,timezone.utc).strftime('%Y%m%d-%H%M%S')+'-zfsm-'+rule['generation'][:8]
                        group_result=create_group(datasets,name,rule['generation'],label,slot,lease=lease,run=run)
                        changed.append({'scope':rule['key'],'action':'snapshot','snapshot':name,**group_result})
                    for ds in datasets:
                        if native.external_prune_protected(ds,ev):continue
                        for snap in automatic_prune(snapshot_rows(ds,run),rule):
                            safety.execute(['destroy',snap['name']],lease=lease,run=run,managed_policy=rule['generation'])
                            changed.append({'action':'prune-owned','snapshot':snap['name']})
            except Exception as exc:problem({'scope':rule['key']},exc)
    return finish()


def historical_evidence(kind,value,keep,collect=native.evidence,run=ctl.command):
    counts(keep);ev=collect();identity=scope(kind,value,ev);targets=[];protected=[];estimate=[];guids={}
    for ds in ev['datasets']:
        role=native.classify(ds['name'],ev);row=role.get('config') or ds
        if not matches(identity,row,ev):continue
        rows=snapshot_rows(ds['name'],run)
        for label,n in keep.items():
            candidates=[s for s in rows if s['label']==label]
            # Only this separately confirmed historical operation can select
            # an entire disabled category. Rule save and automatic prune cannot.
            selected=candidates[:-n] if n else candidates
            for snap in selected:
                try:
                    safety.preview(['destroy',snap['name']],collect=collect,run=run)
                    estimate.append(run(['/usr/sbin/zfs','destroy','-n','-v',snap['name']]).strip());targets.append(snap['name']);guids[snap['name']]=snap['guid']
                except Exception as exc:protected.append({'snapshot':snap['name'],'reason':str(exc)})
    return {'scope':identity,'keep':keep,'targets':targets,'snapshot_guids':guids,'protected':protected,'estimate_output':estimate,'estimate_note':'ZFS dry-run estimate; actual freed space may differ; shared blocks are not additive.'}


def historical_preview(kind,value,keep):return ctl.private_preview('historical-prune',historical_evidence(kind,value,keep))


def historical_apply(plan,kind,value,keep):
    with ctl.Lease().hold('historical-prune') as lease:
        ev=historical_evidence(kind,value,keep);ctl.consume_preview(plan,'historical-prune',ev)
        if not ev['targets']:return {'deleted':[]}
        safety.execute(['destroy',*ev['targets']],lease=lease)
        return {'deleted':ev['targets']}


def presentation(collect=native.evidence):
    """Effective read-only UI state; guarded cron false is not guest exclusion."""
    data=load()
    if not data['rules']:return []
    ev=collect();local=ctl.Files(Path('/var/lib/pve-zfs-manager/scheduler')).read('local.json',{})
    import zfsm_guest_rules as exclusions
    excluded=exclusions.load();rows=[]
    for ds in ev['datasets']:
        rule=policy_for(ds['name'],ev,data)
        if not rule:continue
        role=native.classify(ds['name'],ev)
        identity=rule.get('identity')
        manual=bool(identity and excluded.get(identity['uid'])=={'guest':rule['kind'],'rtime':identity['rtime']})
        active=bool(data['enabled'] and local.get('enabled') and role['role'] in ('active','host-data') and not manual)
        rows.append({'dataset':ds['name'],'managed_retention':True,'retention_active':active,'retention_keep':rule['keep'],
                     'retention_schedule':rule_schedule(rule),'autosnap_excluded':int(not active or not any(v['enabled'] for v in rule_schedule(rule).values())),'autosnap_partial':0})
    return rows


def compliance(*,collect=native.evidence,run=ctl.command):
    """Observed counts, not a deletion decision; a historical excess is review."""
    data=load();ev=collect();local=ctl.Files(Path('/var/lib/pve-zfs-manager/scheduler')).read('local.json',{})
    from zfsm_capacity import CRON_FILES,read_retention_file
    defaults=data['defaults'] or {label:read_retention_file(label,path) for label,path in CRON_FILES.items()}
    rows=[];overdue=0;history_review=0
    for ds in ev['datasets']:
        rule=policy_for(ds['name'],ev,data)
        if not rule:continue
        role=native.classify(ds['name'],ev)['role'];snaps=snapshot_rows(ds['name'],run);labels={}
        for label,keep in rule['keep'].items():
            selected=[s for s in snaps if s['label']==label];owned=[s for s in selected if s['generation']==rule['generation']]
            historical=len(selected)-len(owned)
            spec=rule_schedule(rule)[label]
            status='disabled' if not spec['enabled'] else 'overdue' if len(owned)>keep else 'awaiting-first-snapshot' if not owned else 'within-limit'
            if role in ('passive-native','vm-state'):status='passive-protected'
            if status=='overdue':overdue+=1
            if historical:history_review+=1
            labels[label]={'keep':keep,'schedule':spec,'owned':len(owned),'historical':historical,'status':status}
        rows.append({'scope':rule['key'],'dataset':ds['name'],'role':role,'labels':labels})
    return {'node':ev['node'],'enabled':bool(data['enabled'] and local.get('enabled')),'global_defaults':defaults,'datasets':rows,'overdue_categories':overdue,'historical_categories_for_review':history_review,'time':int(time.time())}
