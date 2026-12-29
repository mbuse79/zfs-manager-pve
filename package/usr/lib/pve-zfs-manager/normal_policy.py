#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Private normal-lifecycle policy proposal. No production write or executor.

The package's actual preinst denies all installs until release evidence is
reviewed. This module has only a synthetic policy/transaction interface. It
does not replace RC5's existing runtime write blocks, perform integrations,
start timers, or call zfs/PVE APIs. A future real adapter requires an
independent normal-package and live safety acceptance.
"""
import contextlib, fcntl, hashlib, json, os, re, stat, tempfile, time, uuid
from pathlib import Path
PRODUCTS={'pve-zfs-manager','pve-zfs-replication-manager'}
WINDOW=60
ID=re.compile(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,62}\Z')
DATASET=re.compile(r'[A-Za-z0-9_][A-Za-z0-9_.:-]*(?:/[A-Za-z0-9_][A-Za-z0-9_.:-]*)+\Z')
LABEL=re.compile(r'bumavory-manual-[A-Za-z0-9][A-Za-z0-9-]{0,64}\Z')
GUID=re.compile(r'[1-9][0-9]{0,19}\Z')
def need(x,msg):
    if not x: raise ValueError(msg)
def canonical(x):return json.dumps(x,sort_keys=True,separators=(',',':'),ensure_ascii=True).encode()
def digest(x):return hashlib.sha256(canonical(x)).hexdigest()
def exact(x,keys):return type(x) is dict and set(x)==set(keys)
def token(x,rx):return type(x) is str and bool(rx.fullmatch(x))
def valid_guid(x):return token(x,GUID) and int(x)<=18446744073709551615
def fresh(t,now):
    need(type(t) is int and now-WINDOW<=t<=now,'missing/stale/future evidence')
def valid_dataset(x):
    return token(x,DATASET) and len(x)<=180 and all(c not in ('.','..') for c in x.split('/'))
def preflight(s,product,dataset,label,now):
    """Fail closed on unknown/busy state; a read-only dry plan, no mutation.
    All fields must be produced by an independently verified fresh collector.
    Tests supply synthetic facts; no real collector is exposed by this draft.
    """
    need(product in PRODUCTS and valid_dataset(dataset) and token(label,LABEL),'bounded scope')
    need(exact(s,('node','boot_id','observed_at','pve_version','quorum','members','pools',
        'tasks','pbs','replication','snapshot_jobs','scheduler_sources','snapshot_inventory','dataset')),'unknown state schema')
    need(token(s['node'],ID),'node')
    try:need(str(uuid.UUID(s['boot_id']))==s['boot_id'],'boot id')
    except (ValueError,TypeError,AttributeError):raise ValueError('boot id') from None
    fresh(s['observed_at'],now)
    # First normal test candidate target only; extra PVE releases need real acceptance.
    need(s['pve_version']=='9.3.1','untested PVE version')
    need(type(s['members']) is dict and s['members'] and s['node'] in s['members'] and all(token(n,ID) and v is True for n,v in s['members'].items()),'membership')
    need(s['quorum'] is True or (s['quorum']=='standalone-verified' and s['members']=={s['node']:True}),'membership/quorum')
    need(type(s['pools']) is dict and s['pools'],'missing pools')
    for n,p in s['pools'].items():
        need(token(n,ID) and exact(p,('guid','health')) and valid_guid(p['guid'])
             and p['health']=='ONLINE','pool identity/health')
    need(type(s['tasks']) is list and not s['tasks'],'busy or unknown task')
    need(exact(s['pbs'],('observed_at','state')) and s['pbs']['state']=='idle','PBS unverified/busy')
    fresh(s['pbs']['observed_at'],now)
    for k in ('replication','snapshot_jobs'):
        v=s[k]
        need(exact(v,('observed_at','state','next_due','failures')) and v['state']=='idle' and
            type(v['failures']) is int and v['failures']==0,'busy or failed '+k)
        fresh(v['observed_at'],now)
        # null only means a verified no-due state, never an omitted signal.
        need(v['next_due'] is None or (type(v['next_due']) is int and v['next_due']>now+2*WINDOW),'job due soon '+k)
    # No scheduler is considered safely idle merely because product timers are paused.
    # Require explicit per-source collector evidence for legacy cron, systemd path
    # watchers and timers, as well as native replication and external schedulers.
    sources=s['scheduler_sources']
    need(exact(sources,('legacy_cron','legacy_periodic','systemd_timers','systemd_paths','native_replication','external_jobs')),'scheduler inventory incomplete')
    for key,value in sources.items():
        need(exact(value,('observed_at','state','identity_sha256')) and value['state'] in ('verified-paused','verified-absent') and valid_digest(value['identity_sha256']),'scheduler not quiescent '+key)
        fresh(value['observed_at'],now)
    allsnaps=s['snapshot_inventory']
    need(type(allsnaps) is dict and len(allsnaps)<=50000,'global snapshot inventory missing or too large')
    for name,g in allsnaps.items():
        need(type(name) is str and name.count('@')==1 and valid_guid(g),'malformed snapshot identity')
        base,n=name.split('@')
        need((valid_dataset(base) or token(base,ID)) and token(n,re.compile(r'[A-Za-z0-9_.:-]{1,128}\Z')),'malformed snapshot name')
    d=s['dataset']
    need(exact(d,('name','guid','pool_guid','type','readonly','encrypted','snapshots')) and
        d['name']==dataset and valid_guid(d['guid']) and valid_guid(d['pool_guid']) and
        d['type'] in ('filesystem','volume') and d['readonly'] is False and d['encrypted'] is False,'dataset identity/state')
    pool=dataset.split('/')[0]
    need(pool in s['pools'] and s['pools'][pool]['guid']==d['pool_guid'],'dataset pool changed')
    snaps=d['snapshots']; need(type(snaps) is dict and label not in snaps,'existing snapshot or unknown inventory')
    need(all(token(n,re.compile(r'[A-Za-z0-9_.:-]{1,128}\Z')) and valid_guid(g) for n,g in snaps.items())
         and len(set(snaps.values()))==len(snaps),'snapshot identities')
    need({k.split('@',1)[1]:g for k,g in allsnaps.items() if k.startswith(dataset+'@')}==snaps,'global and scoped snapshot inventory mismatch')
    # Observation timestamps must be fresh each time, not identical; every
    # semantic state field is bound to the reviewed plan.
    state=json.loads(canonical(s))
    state.pop('observed_at')
    for k in ('pbs','replication','snapshot_jobs'):state[k].pop('observed_at')
    for item in state['scheduler_sources'].values():item.pop('observed_at')
    return {'state_sha256':digest(state),'preimage':{'dataset_guid':d['guid'],'pool_guid':d['pool_guid'],
        'snapshots':json.loads(canonical(snaps))},'argv':['/usr/sbin/zfs','snapshot',dataset+'@'+label]}
def fixture_root(p):
    p=Path(p).absolute()
    need(not any(x.is_symlink() for x in (p,*p.parents)),'linked fixture path')
    p=p.resolve()
    need(os.geteuid()!=0 and p!=Path('/') and p.is_dir() and not p.is_symlink(),
         'only non-root synthetic fixture')
    marker=p/'SYNTHETIC-FIXTURE'
    need(marker.is_file() and not marker.is_symlink() and marker.read_text()=='bumavory-normal-fixture-v1\n',
         'missing synthetic fixture marker')
    q=p/'lifecycle'
    if not q.exists():q.mkdir(mode=0o700)
    st=q.lstat()
    need(stat.S_ISDIR(st.st_mode) and not q.is_symlink() and st.st_uid==os.geteuid() and stat.S_IMODE(st.st_mode)==0o700,
         'unsafe state directory')
    return q
@contextlib.contextmanager
def locked(q):
    p=q/'lock'
    fd=os.open(p,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    try:
        s=os.fstat(fd); need(stat.S_ISREG(s.st_mode) and s.st_nlink==1 and stat.S_IMODE(s.st_mode)==0o600 and s.st_uid==os.geteuid(),'lock identity')
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB); yield
    finally:os.close(fd)
def unique(q,name,obj):
    p=q/name; raw=canonical(obj)
    fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'wb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
    d=os.open(q,os.O_RDONLY|os.O_DIRECTORY);os.fsync(d);os.close(d)
def read(q,name):
    p=q/name;s=p.lstat()
    need(stat.S_ISREG(s.st_mode) and s.st_nlink==1 and stat.S_IMODE(s.st_mode)==0o600 and s.st_uid==os.geteuid() and s.st_size<1024*1024,'unsafe receipt')
    with os.fdopen(os.open(p,os.O_RDONLY|os.O_NOFOLLOW),'rb') as f:raw=f.read()
    obj=json.loads(raw);need(canonical(obj)==raw,'invalid receipt');return obj
def valid_digest(x):return type(x) is str and bool(re.fullmatch('[a-f0-9]{64}',x))
def create_plan(root,product,dataset,label,state,now):
    q=fixture_root(root)
    with locked(q):
        e=preflight(state,product,dataset,label,now)
        obj=dict(schema=1,purpose='synthetic-manual-snapshot',product=product,dataset=dataset,label=label,
                 issued=now,expires=now+WINDOW,**e)
        h=digest(obj)
        unique(q,h+'.plan.json',obj);return h
def approve(root,plan_id,typed_digest,now):
    q=fixture_root(root);need(valid_digest(plan_id) and typed_digest==plan_id,'explicit digest confirmation required')
    with locked(q):
        p=read(q,plan_id+'.plan.json');need(digest(p)==plan_id and p['issued']<=now<p['expires'],'expired plan')
        need(not (q/(plan_id+'.consumed.json')).exists(),'already consumed')
        unique(q,plan_id+'.permit.json',dict(schema=1,plan=plan_id,approved=now,expires=p['expires']))
def apply(root,plan_id,collect,executor,now):
    """Synthetic exact recheck and single-use action. Never uses subprocess.
    Consume before the action; on ambiguity never retry or destroy snapshots.
    """
    q=fixture_root(root);need(valid_digest(plan_id),'plan digest')
    with locked(q):
        p=read(q,plan_id+'.plan.json'); a=read(q,plan_id+'.permit.json')
        need(digest(p)==plan_id and exact(a,('schema','plan','approved','expires')) and a['schema']==1 and
             a['plan']==plan_id and p['issued']<=a['approved']<=now<p['expires']==a['expires'],'invalid/expired approval')
        need(not (q/(plan_id+'.consumed.json')).exists(),'already consumed')
        e=preflight(collect(),p['product'],p['dataset'],p['label'],now)
        need(e=={k:p[k] for k in ('state_sha256','preimage','argv')},'changed state or preimage')
        # O_EXCL durable consume before invocation; replay cannot pass. Original
        # permit retained as evidence, never resurrect or auto-delete a snapshot.
        unique(q,plan_id+'.consumed.json',dict(plan=plan_id,time=now,state='intent',argv=p['argv']))
        try:
            executor(tuple(p['argv']))
            after=collect(); expected=p['preimage']; d=after['dataset']
            need(d['name']==p['dataset'] and d['guid']==expected['dataset_guid'] and
                 d['pool_guid']==expected['pool_guid'],'post dataset changed')
            snaps=d['snapshots']
            need(type(snaps) is dict and set(snaps)==set(expected['snapshots'])|{p['label']} and
                 all(snaps[k]==v for k,v in expected['snapshots'].items()) and valid_guid(snaps[p['label']])
                 and snaps[p['label']] not in expected['snapshots'].values(),'post snapshot identity mismatch')
            checked=json.loads(canonical(after)); del checked['dataset']['snapshots'][p['label']]
            full_name=p['dataset']+'@'+p['label']; need(checked['snapshot_inventory'].get(full_name)==snaps[p['label']],'post global snapshot mismatch')
            del checked['snapshot_inventory'][full_name]
            need(preflight(checked,p['product'],p['dataset'],p['label'],now)==e,'post safety state changed')
        except BaseException:
            unique(q,plan_id+'.result.json',dict(plan=plan_id,status='ambiguous-do-not-retry-or-delete'))
            raise
        unique(q,plan_id+'.result.json',dict(plan=plan_id,status='synthetic-complete',snapshot_guid=snaps[p['label']]))
        return snaps[p['label']]
def atomic_fixture_file(path,before,after):
    need(path.is_file() and not path.is_symlink() and path.read_bytes()==before,'CAS mismatch')
    st=path.lstat();need(stat.S_ISREG(st.st_mode) and st.st_nlink==1 and st.st_uid==os.geteuid(),'CAS file identity')
    fd,name=tempfile.mkstemp(prefix='.fixture-atomic-',dir=path.parent)
    try:
        os.fchmod(fd,stat.S_IMODE(st.st_mode))
        with os.fdopen(fd,'wb') as f:f.write(after);f.flush();os.fsync(f.fileno())
        need(not path.is_symlink() and path.read_bytes()==before,'CAS changed before replacement')
        os.replace(name,path)
        d=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY);os.fsync(d);os.close(d)
    finally:
        if os.path.lexists(name):os.unlink(name)
def transactional_fixture(root,changes,typed_digest,fail_after=None):
    """Synthetic preimage/CAS/rollback for future integration/migration.
    Only pre-existing regular files in fixture tree; no deletion/addition; no real PVE.
    """
    q=fixture_root(root); r=Path(root).resolve()
    need(type(changes) is dict and len(changes) in range(1,9),'change set bound')
    plan={}
    for name,pair in changes.items():
        p=Path(name)
        need(not p.is_absolute() and p.as_posix()==name and len(p.parts)>0 and '..' not in p.parts
             and p.parts[0]=='integration','fixture path scope')
        dst=r/p
        need(not any(a.is_symlink() for a in [dst,*dst.parents] if a==r or r in a.parents),
             'symlink')
        s=dst.lstat();need(stat.S_ISREG(s.st_mode) and s.st_nlink==1 and s.st_uid==os.geteuid(),'preimage file')
        before,after=pair;need(type(before) is bytes and type(after) is bytes and before!=after and len(after)<=1024*1024,'fixture bytes')
        plan[name]={'before':hashlib.sha256(before).hexdigest(),'after':hashlib.sha256(after).hexdigest()}
    need(typed_digest==digest(plan),'explicit preimage confirmation')
    with locked(q):
        for name,(before,_) in changes.items():need((r/name).read_bytes()==before,'preimage drift')
        ident=digest(plan)
        unique(q,ident+'.integration.intent.json',plan)
        applied=[]
        try:
            for name,(before,after) in changes.items():
                p=r/name;need(p.read_bytes()==before,'preimage drift')
                atomic_fixture_file(p,before,after);applied.append(name)
                if fail_after is not None and len(applied)==fail_after:raise RuntimeError('injected failure')
            for name,(_,after) in changes.items():need((r/name).read_bytes()==after,'postimage drift')
            unique(q,ident+'.integration.result.json',{'status':'synthetic-complete'})
        except BaseException:
            for name in reversed(applied):
                before,after=changes[name];p=r/name
                if p.read_bytes()==after:atomic_fixture_file(p,after,before)
            unique(q,ident+'.integration.result.json',{'status':'fixture-rollback','needs_review':any((r/n).read_bytes()!=x[0] for n,x in changes.items())})
            raise
    return ident
if __name__=='__main__':
    raise SystemExit('BLOCK: private synthetic lifecycle only; no approved production adapter')
