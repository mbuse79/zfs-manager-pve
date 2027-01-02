"""Read-only native ownership, replication and activity evidence for every writer.

Names only protect unknown objects; they never authorize a guest operation.
Authorization requires a native resource owner and its current config mapping.
"""
from collections import defaultdict
import importlib.util
import json
from pathlib import Path
import re
import socket
import time

from zfsm_control import ControlError,command,digest,strict_json
from zfsm_guest_identity import config_identity

SAFE=re.compile(r'^[A-Za-z0-9_.:~-]+(?:/[A-Za-z0-9_.:~-]+)*$')
GUEST_NAME=re.compile(r'^(vm|subvol)-([1-9][0-9]{1,8})-(?:disk-|state-)')
STATE_NAME=re.compile(r'^vm-[1-9][0-9]{1,8}-state-')
NATIVE_SNAP=re.compile(r'^__replicate_')
REPLICA_PART=re.compile(r'(?:^|[-_])(?:zrm|zsync|zrepl|replica|replication|backup|pbs)(?:$|[-_])',re.I)
BUSY_TYPES=re.compile(r'(vzdump|backup|migrat|replic|move.*disk|disk.*move|zfs.*(?:send|recv|receive)|restore|clone)',re.I)


def native_jobs():
    code=r'''use strict; use warnings; use PVE::Cluster; use PVE::ReplicationConfig; use PVE::ReplicationState; use PVE::ProcFSTools; use PVE::INotify; use JSON::PP;
PVE::Cluster::cfs_update(1); my $cfg=PVE::ReplicationConfig->new(); my $states=PVE::ReplicationState::read_state(); my $local=PVE::INotify::nodename(); my @jobs;
for my $id (sort keys %{$cfg->{ids}}) {
 my $c=$cfg->{ids}->{$id}; my $state=($c->{source}//$local) eq $local ? PVE::ReplicationState::extract_job_state($states,$c) : {};
 my $pid=$state->{pid}; my $running=$pid && $state->{ptime} && PVE::ProcFSTools::check_process_running($pid,$state->{ptime});
 push @jobs,{id=>$id,target=>$c->{target},type=>$c->{type},disabled=>($c->{disable}//0),last_sync=>$state->{last_sync},fail_count=>$state->{fail_count},running=>($running ? 1:0)};
} print encode_json(\@jobs);'''
    data=json.loads(command(['/usr/bin/perl','-e',code]))
    if not isinstance(data,list) or len(data)>4096:raise ControlError('Invalid native replication configuration')
    out=[]
    for r in data:
        m=re.fullmatch(r'([1-9][0-9]{1,8})-([0-9]{1,9})',str(r.get('id','')))
        if not m or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9-]{0,62}',str(r.get('target',''))):raise ControlError('Invalid native replication job')
        out.append({**r,'vmid':int(m[1])})
    return out


def local_transfers(proc=Path('/proc')):
    found=[]
    for p in proc.glob('[0-9]*/cmdline'):
        try:parts=p.read_bytes().split(b'\0')
        except (FileNotFoundError,ProcessLookupError,PermissionError):continue
        if len(parts)>1 and Path(parts[0].decode(errors='replace')).name=='zfs' and parts[1] in (b'send',b'recv',b'receive'):
            found.append({'pid':int(p.parent.name),'kind':parts[1].decode()})
    return found


def cluster_resources():
    rows=json.loads(command(['/usr/bin/pvesh','get','/cluster/resources','--type','vm','--output-format','json']))
    if not isinstance(rows,list) or len(rows)>10000:raise ControlError('Invalid native guest resources')
    return rows


def config_inventory(resources,root=Path('/etc/pve/nodes'),storage=Path('/etc/pve/storage.cfg')):
    source=Path(__file__).parent/'libexec/guest_policy.py'
    spec=importlib.util.spec_from_file_location('zfsm_read_only_policy',source)
    policy=importlib.util.module_from_spec(spec);spec.loader.exec_module(policy)
    statuses={({'qemu':'vm','lxc':'lxc'}.get(r.get('type')),r.get('vmid')):r.get('status') for r in resources}
    # Display-only bulk state is reused; mutation authorizations never rely on it.
    policy.bulk_guest_statuses=lambda:statuses
    result=[]
    for node in root.iterdir():
        if not node.is_dir():continue
        rows=policy.resolve_all(storage,node/'lxc',node/'qemu-server',status_mode='bulk')
        for row in rows.values():
            conf=node/('lxc' if row['guest']=='lxc' else 'qemu-server')/(str(row['vmid'])+'.conf')
            raw=policy.read_text(conf)
            manual=[line[1:-1] for line in raw.splitlines() if line.startswith('[') and line.endswith(']') and line not in ('[PENDING]','[special:pending]')]
            result.append({**row,'node':node.name,'identity':config_identity(conf),'pve_snapshots':manual})
    return result


def dataset_inventory():
    props='name,type,guid,used,usedbysnapshots,available,referenced,reservation,refreservation,mountpoint,origin,usedbydataset,usedbychildren,usedbyrefreservation,logicalused'
    raw=command(['/usr/sbin/zfs','list','-H','-p','-t','filesystem,volume','-o',props],limit=16_000_000)
    out=[]
    for line in raw.splitlines():
        cols=line.split('\t')
        if len(cols)!=len(props.split(',')) or not SAFE.fullmatch(cols[0]) or cols[1] not in ('filesystem','volume'):raise ControlError('Invalid dataset inventory')
        vals={k:v for k,v in zip(props.split(','),cols)}
        for k in ('guid','used','usedbysnapshots','available','referenced','reservation','refreservation','usedbydataset','usedbychildren','usedbyrefreservation','logicalused'):
            if k in ('available','usedbydataset','usedbychildren','usedbyrefreservation','logicalused') and vals[k]=='-':
                vals[k]=None;continue
            if not vals[k].isascii() or not vals[k].isdigit():raise ControlError('Invalid dataset accounting')
            if k!='guid':vals[k]=int(vals[k])
        out.append(vals)
        if len(out)>10000:raise ControlError('Dataset inventory limit')
    return out


def external_overlap(root=Path('/'),runner=command):
    """No inference of undocumented external job scope: require an explicit adapter.

    Return only product/unit presence, never commands or credentials. Unknown
    zsync/ZFSMR jobs block destructive automation until diagnosed, not reconfigured.
    """
    products=[]
    for label,paths in {
        'ZFSMR':('etc/zfs-replication-manager','var/lib/zfs-replication-manager','usr/lib/zfs-replication-manager'),
        'bashclub-zsync':('etc/zsync','etc/bashclub/zsync','etc/bashclub-zsync','var/lib/bashclub-zsync'),
    }.items():
        if any((root/p).exists() for p in paths):products.append(label)
    import zfsm_external
    for folder in zfsm_external.systemd_locations(root):
        for p in folder.glob('*.service'):
            if re.search(r'(zfs-replication|zrm-)',p.name,re.I):products.append(p.name)
    products.extend(zfsm_external.service_units(root,runner))
    return sorted(set(products))


def active_tasks(cluster):
    """The active source belongs to the node API, not /cluster/tasks.

    Ask every online member, including migration peers, and fail closed on an
    unavailable member or truncated inventory. Offline members have no running
    workers. The active source also retains recently completed tasks.
    """
    if cluster.get('idle_only'):raise ControlError('Read-only membership cannot certify tasks')
    nodes=cluster.get('nodes')
    if not isinstance(nodes,list) or not nodes or len(nodes)>64:raise ControlError('Invalid task membership')
    tasks=[];seen=set()
    for node in nodes:
        if not isinstance(node,dict) or type(node.get('online')) is not bool:raise ControlError('Invalid task membership state')
        name=node.get('name')
        if not isinstance(name,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9-]{0,62}',name) or name in seen:raise ControlError('Invalid task node')
        seen.add(name)
    if not any(node['online'] for node in nodes):raise ControlError('No online task sources')
    for node in nodes:
        if not node['online']:continue
        name=node['name']
        try:
            rows=strict_json(command(['/usr/bin/pvesh','get','/nodes/'+name+'/tasks','--source','active','--limit','10001','--output-format','json']))
        except (ValueError,UnicodeError) as exc:
            raise ControlError('Invalid task response from '+name) from exc
        if not isinstance(rows,list) or len(rows)>=10001:raise ControlError('Invalid or truncated active task inventory')
        for row in rows:
            if not isinstance(row,dict) or not isinstance(row.get('type'),str) or not row['type'] or row.get('node',name)!=name:raise ControlError('Invalid active task row')
            if row.get('endtime') is not None:
                if type(row['endtime']) is not int or row['endtime']<=0:raise ControlError('Invalid task end time')
                continue
            tasks.append({**row,'node':name})
        if len(tasks)>10000:raise ControlError('Active task inventory limit')
    return tasks


def evidence():
    return _inventory(planning=False)


def planning_inventory():
    """Cron indexing only. No task verdict or permission to write."""
    return _inventory(planning=True)


def _inventory(*, planning):
    from zfsm_control import quorum
    cluster=quorum();resources=cluster_resources()
    tasks=None if planning else active_tasks(cluster)
    rows=config_inventory(resources);datasets=dataset_inventory()
    from zfsm_guest_identity import cluster_identities
    identities=cluster_identities()
    import zfsm_external
    external=zfsm_external.discover(datasets);zrm=zfsm_external.zrm_inventory()
    external['scopes'].extend(zrm['scopes']);external['unknown'].extend(zrm['unknown']);external['zrm']=zrm
    products=external_overlap()
    if zrm['present'] and not zrm['unknown']:products=[p for p in products if not re.search('zrm|zfs-replication',p,re.I)]
    if external['configurations'] and not external['unknown']:
        verified=set(external.get('verified_services',[]))
        products=[p for p in products if p!='bashclub-zsync' and p not in verified]
    return {'node':socket.gethostname().split('.')[0],'cluster':cluster,'resources':resources,
            'configs':rows,'identities':identities,'native_jobs':native_jobs(),'tasks':tasks,'transfers':local_transfers(),
            'datasets':datasets,'external':products,'external_adapter':external,'generated_at':int(time.time())}


def classify(dataset,ev):
    if not SAFE.fullmatch(dataset):raise ControlError('Invalid dataset')
    ds=next((x for x in ev['datasets'] if x['name']==dataset),None)
    if ds is None:return {'role':'missing','reason':'dataset not imported'}
    import zfsm_external
    if zfsm_external.selected(dataset,ev.get('external_adapter',{}).get('scopes',[]),'target'):return {'role':'external-replica-or-backup','reason':'Verified external replication target'}
    leaf=dataset.rsplit('/',1)[-1]
    if STATE_NAME.fullmatch(leaf) or STATE_NAME.match(leaf):return {'role':'vm-state','reason':'native state volume'}
    if any(REPLICA_PART.search(p) for p in dataset.split('/')):return {'role':'external-replica-or-backup','reason':'protected independent replication/backup namespace'}
    configured=[r for r in ev['configs'] if r['dataset']==dataset]
    if configured:
        owners={(r['guest'],r['vmid'],r['node']) for r in configured}
        if len(owners)!=1:return {'role':'ambiguous','reason':'multiple config owners'}
        row=configured[0]
        native=[r for r in ev['resources'] if r.get('vmid')==row['vmid'] and r.get('type')==('qemu' if row['guest']=='vm' else 'lxc')]
        if len(native)!=1 or native[0].get('node')!=row['node']:return {'role':'ambiguous','reason':'native owner/config disagreement'}
        base={'guid':ds['guid'],'owner':row['node'],'guest':row['guest'],'vmid':row['vmid'],'config':row}
        if row['node']==ev['node']:return {**base,'role':'active'}
        jobs=[j for j in ev['native_jobs'] if j['vmid']==row['vmid'] and j['target']==ev['node'] and j.get('type')=='local']
        if jobs:return {**base,'role':'passive-native','native_jobs':[j['id'] for j in jobs]}
        return {**base,'role':'independent-backup-or-orphan','reason':'remote owner without local native replication target'}
    if GUEST_NAME.match(leaf):return {'role':'unknown-guest','reason':'no authoritative current guest mapping'}
    return {'role':'host-data','guid':ds['guid'],'reason':'not a guest/state/replica volume'}


def active_identity(role, ev):
    """Check all independent owner records already collected on this node."""
    from zfsm_control import BusyError
    row = role['config']
    ident = row.get('identity')
    if role['role'] != 'active' or row['node'] != ev['node']:
        raise BusyError('Guest owner changed')
    if ident and 'identities' in ev:
        owners = ev['identities'].get(ident['uid'], [])
        expected = {**ident, 'guest':row['guest'], 'vmid':row['vmid'], 'node':ev['node']}
        if owners != [expected]:
            raise BusyError('Guest identity ambiguous or migrating')
    return ident


def active_group(members, ev):
    result = group_binding(members, ev)
    if busy(ev, classify(members[0], ev)['vmid']):
        from zfsm_control import BusyError
        raise BusyError('Guest disks incomplete or native operation in progress')
    return result


def group_binding(members, ev):
    """Only a complete set of currently attached, local ZFS disks may run."""
    from zfsm_control import BusyError
    roles = [classify(ds, ev) for ds in members]
    first = roles[0]
    kind, vmid = first['guest'], first['vmid']
    expected = [r['dataset'] for r in ev['configs'] if r['guest']==kind and r['vmid']==vmid]
    if sorted(members) != sorted(expected):
        raise BusyError('Guest disks incomplete or native operation in progress')
    identities = [active_identity(role, ev) for role in roles]
    if any(i != identities[0] for i in identities):
        raise BusyError('Guest identity changed between disks')
    return kind, identities[0]


def external_prune_protected(dataset,ev):
    """Bashclub can select the same hourly/daily labels; never prune its source."""
    import zfsm_external
    return bool(ev.get('external_adapter',{}).get('unknown') or any(s['product']=='bashclub-zsync' for s in zfsm_external.selected(dataset,ev.get('external_adapter',{}).get('scopes',[]),'source')))


def busy(ev,vmid=None):
    if 'tasks' in ev and ev['tasks'] is None:
        raise ControlError('Planning inventory cannot certify task activity')
    reasons=[]
    if ev.get('transfers'):reasons.append('active local ZFS transfer')
    if any(j.get('running') and (vmid is None or j['vmid']==vmid) for j in ev.get('native_jobs',[])):reasons.append('active native replication worker')
    for t in ev.get('tasks',[]):
        if BUSY_TYPES.search(str(t.get('type',''))) and (not t.get('id') or vmid is None or str(t.get('id'))==str(vmid)):
            reasons.append('active native task: '+str(t.get('type')))
    return reasons


def check(dataset,action,ev,snapshot=None,allow_passive_exclude=False):
    role=classify(dataset,ev)
    allowed=role['role'] in ('active','host-data')
    if allow_passive_exclude and action=='exclude' and role['role'] in ('passive-native','vm-state'):allowed=True
    if not allowed:raise ControlError('Protected '+role['role']+': '+dataset)
    import zfsm_external
    overlap=zfsm_external.selected(dataset,ev.get('external_adapter',{}).get('scopes',[]),'source')
    if overlap and any(j['vmid']==role.get('vmid') for j in ev['native_jobs']):raise ControlError('Native/external replication overlap: review required')
    if overlap and action in ('delete','rollback','prune'):
        # Verified ZFS RM definitions use their own zrm job/set labels. Its
        # management lock plus per-snapshot holds/bookmarks protect that chain;
        # unrelated ZFSM AutoSnap labels may retain normally. A generic zsync
        # source can replicate daily/hourly labels, so its scope stays blocked.
        independent_auto=bool(snapshot and re.fullmatch(r'zfs-auto-snap_(?:frequent|hourly|daily|weekly|monthly|yearly)-[A-Za-z0-9_.:-]+',snapshot) and all(s['product']=='ZFSMR' for s in overlap))
        if action=='rollback' or not independent_auto:raise ControlError('External replication source chain protected')
    if ev.get('external_adapter',{}).get('unknown') and action in ('delete','rollback','prune'):raise ControlError('Unresolved external replication scope')
    reasons=busy(ev,role.get('vmid'))
    if reasons:
        from zfsm_control import BusyError
        raise BusyError('; '.join(reasons))
    row=role.get('config')
    if row and not (allow_passive_exclude and action=='exclude') and not row.get('can_create'):raise ControlError('Guest locked/protected or native snapshot metadata present')
    if snapshot and (re.match(r'^(?:__replicate_|zrm-set-|zrm[a-f0-9]{12}-|zfs-auto-snap_zrm)',snapshot) or (row and snapshot in row.get('pve_snapshots',[]))):raise ControlError('Native replication/manual Proxmox snapshot protected')
    if action in ('delete','rollback','prune') and ev.get('external'):raise ControlError('External replication overlap requires adapter review')
    if action in ('delete','rollback') and row and (row.get('state')!='stopped' or not row.get('can_delete')):raise ControlError('Guest must be stopped and unprotected')
    return role


def report(ev):
    roles=[{'dataset':d['name'],**classify(d['name'],ev)} for d in ev['datasets']]
    # Config fingerprints and identities are evidence, not secrets; omit the raw
    # config row from public inventory, and never expose device paths.
    for row in roles:row.pop('config',None)
    return {'node':ev['node'],'generated_at':ev['generated_at'],'native_jobs':ev['native_jobs'],
            'datasets':roles,'busy':busy(ev),'external_overlap':ev['external'],'external_adapter':ev.get('external_adapter'),
            'fingerprint':digest({k:v for k,v in ev.items() if k!='generated_at'})}
