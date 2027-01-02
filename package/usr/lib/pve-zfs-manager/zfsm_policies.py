"""Cluster retention rules. Saving is read-only with respect to ZFS.

The existing timer executes managed rules. Only snapshots tagged with the current
policy generation are pruned automatically; historical snapshots need a separate
frozen, expiring preview and explicit confirmation. No replication jobs change.
"""
from collections import Counter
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
    if not data['rules']:return None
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


def group_slot(inventories, generation, bucket, *, migrated=False):
    """A carried global group satisfies creation only, never local prune ownership."""
    found = []
    label = bucket.split(':', 1)[0]
    for rows in inventories:
        matches = set()
        for row in rows:
            if row['bucket'] != bucket:
                continue
            gen = row['generation']
            snap = row.get('snapshot') or row['name'].partition('@')[2]
            if gen != generation:
                if not migrated or not re.fullmatch('[a-f0-9]{32}', gen):
                    continue
                pattern = r'zfs-auto-snap_' + label + r'-[0-9]{8}-[0-9]{6}-zfsm-' + gen[:8]
                if row.get('label') != label or not re.fullmatch(pattern, snap):
                    continue
            matches.add((gen, snap))
        found.append(matches)
    if not any(found):
        return None
    if len(found[0]) != 1 or any(group != found[0] for group in found):
        raise ctl.ControlError('Incomplete snapshot group or conflicting generations require review')
    return next(iter(found[0]))[0]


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


def suppress(dataset,role,*,lease,run=ctl.command,files=None,planned=None):
    """Record before first write, then false only. Never erase inherited intent."""
    files=files or ctl.Files(Path('/var/lib/pve-zfs-manager/passive-state'))
    key=ctl.digest({'dataset':dataset})+'.json';old=files.read(key)
    values=properties(dataset,run)
    existed=old is not None
    if old is None:
        guid=next(d['guid'] for d in native.dataset_inventory() if d['name']==dataset)
        old={'dataset':dataset,'guid':guid,'before':values,'role':role,'state':'prepared'};files.write(key,old)
    if all(v['value']=='false' for v in values.values()):return not existed
    safety.execute(['set',*[p+'=false' for p in safety.PROPS],dataset],lease=lease,allow_passive=True,run=run,planned=planned)
    old['state']='suppressed';files.write(key,old)
    return True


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
        safety.execute(args,lease=lease,run=run,planned=ev)
    old['state']='restored';files.write(key,old)
    return True


class SnapshotGroupError(ctl.ControlError):
    def __init__(self,message,completed):
        super().__init__(message);self.completed=list(completed)


def create_group(datasets,name,generation,label,slot,*,lease,run=ctl.command,planned=None):
    pools={}
    for ds in sorted(datasets):pools.setdefault(ds.split('/')[0],[]).append(ds)
    completed=[]
    try:
        for pool,members in sorted(pools.items()):
            safety.execute(['snapshot','-o','org.bumavory:zfsm-policy='+generation,'-o','org.bumavory:zfsm-bucket='+label+':'+slot,*[ds+'@'+name for ds in members]],lease=lease,run=run,planned=planned)
            completed.extend(ds+'@'+name for ds in members)
    except Exception as exc:
        if isinstance(exc,ctl.BusyError) and not completed:raise
        ctl.audit('policy-snapshot-group-incomplete',{'snapshot':name,'completed':completed,'expected':datasets,'error':str(exc)})
        raise SnapshotGroupError('Incomplete non-atomic snapshot group; review required. Completed='+ctl.canonical(completed)+'; '+str(exc),completed) from exc
    return {'completed':completed,'non_atomic':len(pools)>1}


def _idle_owners(online, path=Path('/etc/pve/.vmlist')):
    with path.open('rb') as stream:
        raw = stream.read(ctl.MAX_JSON+1)
    if len(raw)>ctl.MAX_JSON:
        raise ctl.ControlError('Oversized owner inventory')
    ids = ctl.strict_json(raw)['ids']
    if not isinstance(ids,dict) or not ids or len(ids)>10000:
        raise ctl.ControlError('Invalid owner inventory')
    rows = []
    for key,info in sorted(ids.items()):
        if (not re.fullmatch('[1-9][0-9]{1,8}',key) or info['node'] not in online
                or info['type'] not in ('qemu','lxc') or info.get('lock')):
            raise ctl.ControlError('Uncertain guest owner')
        rows.append(dict(vmid=int(key),node=info['node'],type=info['type'],status='unknown'))
    return rows


def _rule_disks(rules, local, online, jobs, disks, sample=None, reasons=None, pmxcfs=False):
    """Overestimate local work. Return None if ownership cannot be resolved."""
    from zfsm_guest_identity import cluster_identities

    def unclear(reason):
        if reasons is not None:
            reasons.append('ownership-'+reason)
        return None

    managed = {}
    local_guests = {}
    replicas = set()
    identities = None
    for rule in rules.values():
        kind = rule.get('kind')
        if kind == 'dataset':
            node, guid = rule.get('node'), rule.get('guid')
            if rule.get('key')!='dataset:'+str(node)+':'+str(guid):
                return unclear('dataset-key')
            if node not in online or not isinstance(guid,str) or not guid.isdecimal():
                return unclear('dataset-id')
            if node != local:
                continue
            names = [name for name,ds in disks.items() if ds['guid']==guid]
            if len(names)!=1 or names[0] in managed or names[0]!=rule.get('dataset'):
                return unclear('dataset-name')
            managed[names[0]] = rule
        elif kind in ('vm','lxc'):
            if identities is None:
                identities = cluster_identities() if sample is None else sample['identities']
            ident = rule['identity']
            if rule['key']!=kind+':'+ident['uid']+':'+ident['rtime']:
                return unclear('guest-key')
            owners = identities.get(ident['uid'],[])
            if len(owners)!=1:
                return unclear('identity-count')
            owner = owners[0]
            if (owner['node'] not in online or owner['guest']!=kind or
                    owner['rtime']!=ident['rtime'] or owner['vmid']!=rule['vmid']):
                return unclear('identity')
            if owner['node']==local:
                if owner['vmid'] in local_guests:
                    return unclear('multiple-rules')
                local_guests[owner['vmid']] = rule
        else:
            return unclear('kind')

    for job in jobs:
        if (job.get('type')!='local' or any(job.get(k) not in (None,False,0,'0')
                                             for k in ('disabled','running','fail_count')) or job['vmid'] in local_guests):
            return unclear('job')
        replicas.add(job['vmid'])
    if len(replicas)!=len(jobs):
        return unclear('duplicate-job')
    passive = set()
    if replicas or local_guests:
        # Use the same native resource and configuration parsers as evidence().
        # Never pass this projection to a guard, a lease or a write.
        if sample is None:
            # The live pmxcfs owner list is useful only for proving idleness.
            # Read on both sides of config parsing so a moving owner or a
            # changing inventory cannot use the shortcut.
            if pmxcfs:
                resources = _idle_owners(online)
                configs = native.config_inventory(resources)
                if resources != _idle_owners(online):
                    return unclear('moving')
            else:
                resources = native.cluster_resources()
                configs = native.config_inventory(resources)
        else:
            resources, configs = sample['resources'], sample['configs']
        uses = Counter(c['dataset'] for c in configs)
        for vmid in replicas.union(local_guests):
            owners = [r for r in resources if r.get('vmid')==vmid]
            rows = [r for r in configs if r['vmid']==vmid]
            if len(owners)!=1 or not rows or owners[0].get('lock'):
                return unclear('configuration')
            owner = owners[0]
            is_replica = vmid in replicas
            if owner['node'] not in online or (owner['node']==local)==is_replica:
                return unclear('node')
            for row in rows:
                name = row['dataset']
                # Existing manual PVE snapshots protect deletion but are
                # not an active lock. Only the read-only idle check may
                # proceed, and only with positive evidence from the parser.
                if row['protected'] and not (row.get('can_create') is True and row.get('pve_snapshots')):
                    return unclear('protected')
                if name not in disks:
                    return unclear('replica-missing' if is_replica else 'local-missing')
                if (row['node']!=owner['node'] or
                        owner['type']!=dict(vm='qemu',lxc='lxc')[row['guest']] or
                        name in managed or name in passive or
                        uses[name]!=1):
                    return unclear('volume')
                if is_replica:
                    passive.add(name)
                else:
                    rule = local_guests[vmid]
                    if not matches(rule,row,{'node':local}):
                        return unclear('binding')
                    managed[name] = rule
    return managed, passive


def _slots_present(inventories, rule, now):
    return all(group_slot(inventories, rule['generation'], label+':'+scheduled_bucket(label,now,spec))
               for label,spec in rule_schedule(rule).items() if spec['enabled'])


def _current_slots(inventories, rule, now):
    # Existing unprotected behavior: due creation OR retention requires full path.
    if any(automatic_prune(rows,rule) for rows in inventories):
        return False
    return _slots_present(inventories,rule,now)


def _protected_adapter_evidence(datasets, run):
    """Exact deployed-version external adapter read path; negative evidence only.
    Matches zfsm_replication._inventory (pinned source 78c6c8b6...).
    Keeping this helper local permits a one-file atomic installation, no
    changing the public R4 release or deployed writer/adapter modules.
    """
    import zfsm_external
    external=zfsm_external.discover(datasets,run=run);zrm=zfsm_external.zrm_inventory()
    external['scopes'].extend(zrm['scopes']);external['unknown'].extend(zrm['unknown']);external['zrm']=zrm
    products=native.external_overlap(runner=run)
    if zrm['present'] and not zrm['unknown']:products=[p for p in products if not re.search('zrm|zfs-replication',p,re.I)]
    if external['configurations'] and not external['unknown']:
        verified=set(external.get('verified_services',[]))
        products=[p for p in products if p!='bashclub-zsync' and p not in verified]
    return external,products


def _known_protected_prune_idle(names, inventory, run, sample=None):
    """Negative-only verdict: all pending prune sources explicitly protected NOW.
    Unknown, ambiguous, changed or unprotected evidence goes through full safety
    path. Never use this as a permission to create, prune, restore or suppress.
    """
    if not names:
        return False
    def identity(rows):
        out={}
        for d in rows:
            name=d['name'];guid=d['guid'];kind=d['type'];origin=d.get('origin')
            if name in out or not isinstance(name,str) or not native.SAFE.fullmatch(name) or kind not in ('filesystem','volume') or not isinstance(guid,str) or not re.fullmatch('[1-9][0-9]{0,19}',guid) or int(guid)>2**64-1:
                raise ctl.ControlError('Invalid idle dataset identity')
            out[name]=(guid,kind,origin)
        return out
    before=identity(inventory)
    if not set(names).issubset(before):
        return False
    adapter,products=_protected_adapter_evidence(inventory,run)
    # The writer intentionally skips unknown external scopes as well. The
    # idle optimization must be narrower: only known explicit Bashclub source
    # protection qualifies, not a missing or ambiguous adapter.
    if products!=[] or not isinstance(adapter,dict) or adapter.get('unknown')!=[] or not isinstance(adapter.get('scopes'),list) or not isinstance(adapter.get('configurations'),list) or not adapter['configurations'] or not isinstance(adapter.get('verified_services'),list) or not adapter['verified_services']:
        return False
    for scope in adapter['scopes']:
        if not isinstance(scope,dict) or scope.get('kind') not in ('source','target') or scope.get('product') not in ('bashclub-zsync','ZFSMR') or not isinstance(scope.get('dataset'),str) or not native.SAFE.fullmatch(scope['dataset']):
            return False
    if sample is not None and (sample.get('external_adapter')!=adapter or sample.get('external')!=products):
        return False
    # Recheck full name/GUID/type/origin identity, not volatile capacity bytes,
    # after adapter inspection. Drift or discovery errors are never idle.
    if before!=identity(native.dataset_inventory()):
        return False
    ev={'external_adapter':adapter}
    return all(native.external_prune_protected(name,ev) for name in names)


def _already_off(name, old, role, disk, run):
    """Negative observation only. Do not complete or alter a saved record."""
    if old.get('role')!=role or old.get('guid')!=disk['guid']:
        return False
    restoration_commands(name,old['before'])
    original_off = all(v['value']=='false' for v in old['before'].values())
    # suppress() records the starting values even if all were already false.
    # In that case it never performs a set or marks the record suppressed.
    # A prepared write with even one original non-false value is NOT idle.
    if old.get('state')=='prepared' and original_off:
        return properties(name,run)==old['before']
    if old.get('state')!='suppressed':
        return False
    return all(v=={'value':'false','source':'local'} for v in properties(name,run).values())


def idle_locally(data, cluster, run, now, sample=None, reasons=None):
    """A fresh negative filter only. Any potential work takes the complete path."""
    def fallback(reason):
        if reasons is not None:
            reasons.append(reason)
        return False
    local = ctl.node_name()
    if sample is not None and sample['node'] != local:
        return fallback('node')
    jobs = [job for job in (native.native_jobs() if sample is None else sample['native_jobs']) if job['target']==local]
    if jobs and not data['rules']:
        return fallback('replica-no-rules')
    inventory = native.dataset_inventory() if sample is None else sample['datasets']
    disks = {ds['name']:ds for ds in inventory}
    if len(disks)!=len(inventory):
        return fallback('duplicate')
    saved = ctl.Files(Path('/var/lib/pve-zfs-manager/passive-state'))
    records = {}
    states = set()
    for name in disks:
        if native.STATE_NAME.match(name.rsplit('/',1)[-1]):
            states.add(name)
        old = saved.read(ctl.digest({'dataset':name})+'.json')
        if old is None:
            continue
        if not isinstance(old,dict) or old.get('dataset')!=name:
            return fallback('record')
        if old.get('state')!='restored':
            records[name] = old
    if not data['rules']:
        return not records and not states
    if not cluster or not inventory:
        return fallback('inventory')
    online = {n['name'] for n in cluster['nodes'] if n['online']}
    if local not in online:
        return fallback('membership')
    scope = _rule_disks(data['rules'],local,online,jobs,disks,sample,reasons,cluster.get('idle_only') is True)
    if scope is None:
        return False
    managed, passive = scope
    if states.intersection(managed) or states.intersection(passive):
        return fallback('state-overlap')
    required = set(managed).union(passive, states)
    # A prior managed override can outlive a rule or migration. It cannot
    # trigger restore_promoted (only passive-native records can). Never infer
    # that an old passive disk, a missing record or an unknown role is idle.
    if not required.issubset(records):
        return fallback('missing-record')
    if any(records[name].get('role')!='managed-policy' or records[name].get('state')!='suppressed'
           for name in set(records)-required):
        return fallback('prior-role')
    if len(records)>12:
        return fallback('size')
    inventories = {}
    for name,old in records.items():
        expected = 'vm-state' if name in states else 'passive-native' if name in passive else 'managed-policy'
        if not _already_off(name,old,expected,disks[name],run):
            return fallback('properties')
        if name in managed:
            inventories[name] = snapshot_rows(name,run)
    moment = int(time.time()) if now is None else now
    grouped = {}
    for name, rows in inventories.items():
        grouped.setdefault(managed[name]['key'], []).append(rows)
    # True due/incomplete creation cannot be hidden by a protected prune veto.
    if not all(_slots_present(group, data['rules'][key], moment) for key,group in grouped.items()):
        return fallback('window-or-retention')
    pending = {name for name,rows in inventories.items() if automatic_prune(rows,managed[name])}
    if pending:
        if not _known_protected_prune_idle(pending,inventory,run,sample):
            return fallback('window-or-retention')
        if reasons is not None:
            reasons.append('protected-retention-idle')
    return True


def tick(*,collect=None,run=ctl.command,files=None,now=None,idle_sample=None):
    data=load(files)
    local=ctl.Files(Path('/var/lib/pve-zfs-manager/scheduler')).read('local.json',{})
    if not data['enabled'] or not local.get('enabled'):return {'enabled':False,'changed':[]}
    ctl.check_contention(files or ctl.Files())
    # A report due in this same worker can prove *inactivity* only.
    # Discard it on any doubt. Mutations never use this collector.
    sample = None
    if idle_sample is not None and collect is None:
        try:
            sample = native.evidence()
        except (ctl.BusyError,ctl.RecoveryRequired):
            raise
        except Exception:
            pass
    if sample is not None:
        cluster=sample['cluster']
    else:
        cluster=ctl.idle_roster() if collect is None else ctl.quorum()
    # Explicit collectors retain their own inventory contract in fixtures.
    reasons=[]
    if collect is None:
        try:
            idle=idle_locally(data,cluster,run,now,sample,reasons)
        except (ctl.BusyError,ctl.RecoveryRequired):
            raise
        except Exception:
            # One unreadable scope must not prevent unrelated groups from
            # running. The original collector rechecks every source from zero.
            if not data['rules']:raise
            reasons.append('inspection')
            idle=False
        if idle:
            if sample is not None:
                idle_sample.append(sample)
            source='report' if sample is not None else 'pmxcfs' if (cluster or {}).get('idle_only') else 'regular'
            result={'enabled':True,'changed':[],'errors':[],'idle_local':True,'idle_source':source}
            if 'protected-retention-idle' in reasons:
                result['protected_retention_pending']=True
                result['idle_reason']='external-source-prune-veto'
            return result
        collect=native.evidence
    ev=sample if sample is not None else collect()
    changed=[];errors=[];deferred=[];now=int(time.time()) if now is None else now
    deadline=time.monotonic()+60
    def finish(pending=False):
        result={'enabled':True,'changed':changed,'errors':errors}
        if reasons:result['full_reason']=reasons[0]
        if deferred:result['deferred_groups']=deferred
        if pending:result['deferred']=True
        return result
    def problem(scope,exc):
        if isinstance(exc,ctl.BusyError):deferred.append({**scope,**ctl.deferred(exc)})
        else:errors.append({**scope,'error':str(exc)})
    # A busy acquisition may still supply a report. Once inside a lease,
    # invalidate the observation first, including on partial or failed work.
    touched=False
    if sample is not None:
        idle_sample.append(sample)
    with ctl.Lease().hold('policies') as lease:
        if sample is not None:
            idle_sample.pop()
        if load(files) != data:
            raise ctl.BusyError('Guest settings changed during scheduling')
        groups={}
        for ds in ev['datasets']:
            if time.monotonic()>=deadline:return finish(True)
            name=ds['name'];role=native.classify(name,ev)
            if role['role'] in ('passive-native','vm-state'):
                try:
                    if suppress(name,role['role'],lease=lease,run=run,planned=ev) is not False:
                        changed.append({'dataset':name,'action':'suppress-passive-or-state'})
                except Exception as exc:problem({'dataset':name},exc)
                continue
            if role['role'] not in ('active','host-data'):continue
            try:rule=policy_for(name,ev,data)
            except Exception as exc:
                problem({'dataset':name},exc)
                continue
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
                if rule['kind'] in ('vm','lxc'):
                    if native.active_group(datasets,ev)!=(rule['kind'],rule['identity']):
                        raise ctl.BusyError('Guest rule owner changed')
                schedule=rule_schedule(rule)
                slots={label:scheduled_bucket(label,now,spec)
                       for label,spec in schedule.items() if spec['enabled']}
                inventories={ds:snapshot_rows(ds,run) for ds in datasets} if slots else {}
                # Check every enabled window before any pruning. An incomplete
                # later label must not be pruned while processing an earlier one.
                for label,slot in slots.items():
                    group_slot(inventories.values(),rule['generation'],label+':'+slot)
                for ds in datasets:
                    if suppress(ds,'managed-policy',lease=lease,run=run,planned=ev) is not False:
                        touched=True
                for label,slot in slots.items():
                    if time.monotonic()>=deadline:return finish(True)
                    if group_slot(inventories.values(),rule['generation'],label+':'+slot):continue
                    name='zfs-auto-snap_'+label+'-'+datetime.fromtimestamp(now,timezone.utc).strftime('%Y%m%d-%H%M%S')+'-zfsm-'+rule['generation'][:8]
                    group_result=create_group(datasets,name,rule['generation'],label,slots[label],lease=lease,run=run,planned=ev)
                    changed.append({'scope':rule['key'],'action':'snapshot','snapshot':name,**group_result})
                    inventories={ds:snapshot_rows(ds,run) for ds in datasets}
                for label,slot in slots.items():
                    if not group_slot(inventories.values(),rule['generation'],label+':'+slot):
                        raise ctl.ControlError('Snapshot group missing after creation')
                for ds,rows in inventories.items():
                    if native.external_prune_protected(ds,ev):continue
                    for snap in automatic_prune(rows,rule):
                        if time.monotonic()>=deadline:return finish(True)
                        safety.execute(['destroy',snap['name']],lease=lease,run=run,managed_policy=rule['generation'],planned=ev)
                        changed.append({'action':'prune-owned','snapshot':snap['name']})
            except Exception as exc:problem({'scope':rule['key']},exc)
    if sample is not None and not (changed or errors or deferred or touched):
        idle_sample.append(sample)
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
