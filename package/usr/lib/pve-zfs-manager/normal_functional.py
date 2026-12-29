#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Explicit local functional entrypoint; default disabled, no auto scheduler install.
Only independently signed, newly owned standalone local filesystem scope.
"""
import argparse,hashlib,json,os,re,stat,subprocess as sp,sys,time
from pathlib import Path
from datetime import datetime,timezone
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import normal_dispatch as D,normal_policy as P,normal_replication as R,normal_job_policy as J,normal_schedule_state as S,normal_local_runtime as L,normal_extension_trust as T
PRODUCT=Path(__file__).resolve().parent.name
ROOT=Path('/var/lib/bumavory-zfs-normal')
WAIT=120
def read(p):return json.loads(D.path_root(p).read_bytes())
def safe_dir(p):
 try:p.mkdir(mode=0o700)
 except FileExistsError:pass
 D.path_root(p,directory=True);P.need(stat.S_IMODE(p.stat().st_mode)==0o700,'unsafe local owned registry')
 return p
def dirs():
 D.path_root(ROOT.parent,directory=True);return safe_dir(ROOT)
def owners():return safe_dir(dirs()/'owners')
def owner_row(name):
 P.need(D.SCOPE.fullmatch(name),'owned scope')
 q=owners()/(P.digest(name)+'.json');r=read(q);J.owns(r);P.need(r['dataset']==name,'owner registry identity')
 proof=read(safe_dir(dirs()/'creation-proofs')/(r['creation_receipt']+'.json'))
 P.need(P.digest(proof)==r['creation_receipt'] and P.exact(proof,('kind','dataset','guid','pool_guid','quota_bytes','receipt')) and proof['dataset']==name and proof['guid']==r['guid'] and proof['pool_guid']==r['pool_guid'] and proof['quota_bytes']==r['quota_bytes'],'owned creation proof identity')
 receipt=proof['receipt'];P.need(type(receipt) is dict and ((proof['kind']=='create-owned' and receipt.get('status')=='new-owned-dataset-created' and receipt.get('guid')==r['guid'] and receipt.get('pool_guid')==r['pool_guid']) or (proof['kind']=='full-send-new-target' and receipt.get('status')=='full-send-complete' and receipt.get('target_guid')==r['guid'])),'owned receipt origin')
 return r
def native_owner_fast(row):
 name=row['dataset'];P.need(owner_row(name)==row,'owner row replaced')
 P.need(D.scoped(name,D.read_cmd)==row['guid'],'owned live identity changed')
 raw=D.rows(D.read_cmd([D.ZFS,'get','-H','-p','-o','property,value,source','guid,refquota',name]),3);facts={k:(v,s) for k,v,s in raw}
 pool=D.read_cmd([D.ZPOOL,'get','-H','-o','value','guid',name.split('/')[0]]).strip()
 P.need(facts.get('guid',(None,None))[0]==row['guid'] and facts.get('refquota')==(str(row['quota_bytes']),'local') and pool==row['pool_guid'] and owner_row(name)==row,'owned quota/GUID/pool/registry drift')
 return row['guid']
def native_owner(row,delegate=D.collector):
 name=row['dataset'];native_owner_fast(row);state=delegate(name)
 P.need(state['dataset']['name']==name and state['dataset']['guid']==row['guid'] and state['dataset']['pool_guid']==row['pool_guid'],'owned collector identity changed')
 native_owner_fast(row);return state
def owner(name,delegate=D.collector):
 row=owner_row(name);native_owner(row,delegate);return row
def register(name,guid,pool,quota,receipt,kind):
 proof=dict(kind=kind,dataset=name,guid=guid,pool_guid=pool,quota_bytes=quota,receipt=receipt)
 r=dict(dataset=name,guid=guid,pool_guid=pool,creation_receipt=P.digest(proof),quota_bytes=quota,owner='normal-local-opt-in-v1');J.owns(r)
 # Real receipt must originate from the consumed create/full-send transaction.
 P.need((kind=='create-owned' and receipt.get('status')=='new-owned-dataset-created' and receipt.get('guid')==guid and receipt.get('pool_guid')==pool) or (kind=='full-send-new-target' and receipt.get('status')=='full-send-complete' and receipt.get('target_guid')==guid),'creation receipt mismatch')
 s=D.collector(name);P.need(s['dataset']['guid']==guid and s['dataset']['pool_guid']==pool,'target registration live identity')
 raw=D.rows(D.read_cmd([D.ZFS,'get','-H','-p','-o','property,value,source','guid,refquota',name]),3);facts={k:(v,t) for k,v,t in raw};P.need(facts.get('guid',(None,None))[0]==guid and facts.get('refquota')==(str(quota),'local'),'registration exact quota/GUID')
 P.unique(safe_dir(dirs()/'creation-proofs'),r['creation_receipt']+'.json',proof);P.unique(owners(),P.digest(name)+'.json',r);native_owner(r);return r
def positive_snapshot(row,label,state=None):
 name=row['dataset'];P.need(P.token(label,P.LABEL),'owned snapshot label')
 r=read(safe_dir(dirs()/'snapshot-records')/(P.digest(name+'@'+label)+'.json'));J.snapshot_record(r,row);P.need(r['label']==label,'owned label changed')
 proof=read(safe_dir(dirs()/'snapshot-proofs')/(r['receipt_sha256']+'.json'))
 P.need(P.digest(proof)==r['receipt_sha256'] and P.exact(proof,('kind','dataset','dataset_guid','label','snapshot_guid','receipt')) and proof['dataset']==name and proof['dataset_guid']==row['guid'] and proof['label']==label and proof['snapshot_guid']==r['snapshot_guid'],'owned snapshot receipt origin')
 a=proof['receipt'];P.need(type(a) is dict and ((proof['kind']=='snapshot' and a.get('status')=='manual-snapshot-complete' and a.get('snapshot_guid')==r['snapshot_guid']) or (proof['kind']=='full-send' and a.get('status')=='full-send-complete' and a.get('snapshot_guid')==r['snapshot_guid'] and a.get('target_guid')==row['guid']) or (proof['kind']=='incremental' and a.get('status')=='same-lineage-incremental-complete' and a.get('target_snapshot_guid')==r['snapshot_guid'] and a.get('target_guid')==row['guid'])),'unrecognized owned snapshot receipt')
 if state is None:
  native_owner_fast(row);g=D.read_cmd([D.ZFS,'get','-H','-o','value','guid',name+'@'+label]).strip();P.need(g==r['snapshot_guid'],'owned snapshot live GUID differs')
 else:P.need(state['dataset']['guid']==row['guid'] and state['dataset']['snapshots'].get(label)==r['snapshot_guid'],'owned snapshot live GUID differs')
 return r
def register_snapshot(row,label,guid,receipt,kind,delegate=D.collector):
 s=native_owner(row,delegate);P.need(s['dataset']['snapshots'].get(label)==guid,'registration snapshot live identity')
 proof=dict(kind=kind,dataset=row['dataset'],dataset_guid=row['guid'],label=label,snapshot_guid=guid,receipt=receipt)
 record=dict(dataset_guid=row['guid'],label=label,snapshot_guid=guid,created_utc=int(time.time()),receipt_sha256=P.digest(proof),owned=True);J.snapshot_record(record,row)
 P.unique(safe_dir(dirs()/'snapshot-proofs'),record['receipt_sha256']+'.json',proof)
 P.unique(safe_dir(dirs()/'snapshot-records'),P.digest(row['dataset']+'@'+label)+'.json',record)
 positive_snapshot(row,label,s);return record
def all_snapshots():return dict(D.rows(D.read_cmd([D.ZFS,'list','-H','-t','snapshot','-o','name,guid']),2))
def exact_confirm(plan,confirm=input):
 h=P.digest(plan);P.need(confirm('Exact operation plan SHA256 '+h+' : ').strip()==h,'explicit exact local authorization required');return h
def create_scope(name,quota):
 P.need(type(name) is str and D.SCOPE.fullmatch(name) and type(quota) is int and 0<quota<=R.MAX_BYTES,'exact new scratch name/quota')
 P.need(not Path('/etc/pve/corosync.conf').exists(),'standalone required')
 node=os.uname().nodename.split('.')[0];pmx=json.loads(Path('/etc/pve/.members').read_text());P.need(pmx.get('nodename')==node and 'cluster' not in pmx,'standalone pmxcfs');P.need(D.read_cmd(['/usr/bin/pveversion']).strip().split('/')[1]=='9.3.1','PVE version unsupported');service=D.read_cmd([D.SYSTEM,'show','--property=LoadState,ActiveState','--','pve-cluster.service']);P.need('LoadState=loaded\n' in service and 'ActiveState=active\n' in service,'pmxcfs unavailable');members=D.jsonlist(D.read_cmd([D.PVE,'get','/cluster/status','--output-format','json']))
 P.need(len(members)==1 and members[0].get('name')==node and members[0].get('local')==1 and members[0].get('online')==1 and members[0].get('type')=='node','standalone identity')
 P.need(D.jsonlist(D.read_cmd([D.PVE,'get','/nodes/'+node+'/tasks','--source','active','--output-format','json']))==[],'active PVE task')
 P.need(D.read_cmd([D.ZPOOL,'status','-x']).strip()=='all pools are healthy','pool health')
 facts=D.collect_sources(D.read_cmd,int(time.time()));D.proc_idle()
 ds=R.native_datasets();P.need(name not in ds and not any(k.startswith(name+'/') for k in ds),'owned target collision')
 sh=D.native_storage_scope(name);p=name.split('/')[0]
 pool=[(g,h) for n,g,h in D.rows(D.read_cmd([D.ZPOOL,'list','-H','-o','name,guid,health']),3) if n==p]
 P.need(len(pool)==1 and pool[0][1]=='ONLINE' and P.valid_guid(pool[0][0]),'exact pool identity')
 for v in facts.values():v.pop('observed_at')
 return dict(name=name,quota=quota,pool_guid=pool[0][0],storage_sha256=sh,all_ds_sha=P.digest(ds),all_snap_sha=P.digest(all_snapshots()),scheduler_sha=P.digest(facts),argv=[D.ZFS,'create','-o','canmount=off','-o','mountpoint=none','-o','refquota='+str(quota),'-o','com.sun:auto-snapshot=false','-o','org.bumavory:manual-managed=on',name])
def create_owned(name,quota,commit,confirm=input):
 with P.locked(D.shared_lock_dir()):
  q=safe_dir(dirs()/'create');plan=dict(build=commit,**create_scope(name,quota));h=exact_confirm(plan,confirm)
  P.need(create_scope(name,quota)=={k:v for k,v in plan.items() if k!='build'},'create preflight drift')
  P.unique(q,h+'.consumed.json',plan)
  try:
   sp.run(plan['argv'],check=True,capture_output=True,timeout=30,env=D.ENV)
   ds=R.native_datasets();g=ds.pop(name);P.need(P.valid_guid(g) and D.scoped(name,D.read_cmd)==g and P.digest(ds)==plan['all_ds_sha'] and P.digest(all_snapshots())==plan['all_snap_sha'] and D.native_storage_scope(name)==plan['storage_sha256'],'create post-state drift')
  except BaseException:
   P.unique(q,h+'.result.json',dict(plan=h,status='ambiguous-do-not-retry-or-delete'));raise
  receipt=dict(plan=h,status='new-owned-dataset-created',guid=g,pool_guid=plan['pool_guid']);P.unique(q,h+'.result.json',receipt)
  return register(name,g,plan['pool_guid'],quota,receipt,'create-owned')
def snapshot(name,label,commit,confirm=input,collect=D.collector):
 P.need(P.token(label,P.LABEL),'explicit label')
 with P.locked(D.shared_lock_dir()):
  owned=owner(name,collect);q=safe_dir(dirs()/'snapshots')
  def bound(dataset):
   P.need(dataset==name,'different snapshot source');return native_owner(owned,collect)
  D._transaction(PRODUCT,argparse.Namespace(command='plan',dataset=name,label=label),commit,q,collect=bound)
  matches=[p for p in q.glob('*.plan.json') if read(p).get('dataset')==name and read(p).get('label')==label and read(p).get('build_id')==commit and not (q/(p.name.split('.')[0]+'.consumed.json')).exists()]
  P.need(len(matches)==1,'ambiguous or missing exact snapshot plan');h=matches[0].name.split('.')[0]
  D._transaction(PRODUCT,argparse.Namespace(command='approve',plan=h),commit,q,collect=bound,confirm=confirm)
  D._transaction(PRODUCT,argparse.Namespace(command='apply',plan=h),commit,q,collect=bound)
  r=read(q/(h+'.result.json'));P.need(r['status']=='manual-snapshot-complete','snapshot result')
  return register_snapshot(owned,label,r['snapshot_guid'],r,'snapshot',collect)
def full_send(source,label,target,commit,confirm=input):
 with P.locked(D.shared_lock_dir()):
  own=owner(source);q=safe_dir(dirs()/'full-send');positive_snapshot(own,label)
  def bound(dataset):
   P.need(dataset==source,'different full-send source');state=native_owner(own);positive_snapshot(own,label,state);return state
  R._transaction(argparse.Namespace(command='plan',source=source,label=label,target=target),commit,q,collect=bound)
  matches=[p for p in q.glob('*.replication.plan.json') if read(p).get('source')==source and read(p).get('target')==target and read(p).get('label')==label and not (q/(p.name.split('.')[0]+'.replication.consumed.json')).exists()]
  P.need(len(matches)==1,'ambiguous exact full-send plan');h=matches[0].name.split('.')[0]
  R._transaction(argparse.Namespace(command='approve',plan=h),commit,q,collect=bound,confirm=confirm);R._transaction(argparse.Namespace(command='apply',plan=h),commit,q,collect=bound)
  receipt=read(q/(h+'.replication.result.json'));P.need(receipt['status']=='full-send-complete','full send result');bound(source)
  try:
   row=register(target,receipt['target_guid'],own['pool_guid'],R.MAX_BYTES,receipt,'full-send-new-target');register_snapshot(row,label,receipt['snapshot_guid'],receipt,'full-send')
  except BaseException:
   P.unique(q,h+'.registration.result.json',dict(plan=h,status='ambiguous-owned-registration-do-not-retry-or-delete'));raise
  P.unique(q,h+'.registration.result.json',dict(plan=h,status='owned-registration-complete',target=row));return dict(receipt=receipt,target=row)
def incremental(source,target,base,next_label,commit,confirm=input,collect=D.collector):
 with P.locked(D.shared_lock_dir()):
  a=owner(source,collect);b=owner(target,collect)
  def bound(dataset):
   P.need(dataset==source,'different incremental source');s=native_owner(a,collect);positive_snapshot(a,base,s);positive_snapshot(a,next_label,s);return s
  g=positive_snapshot(a,base,bound(source))['snapshot_guid']
  def scopecheck():
   native_owner_fast(a);native_owner_fast(b);P.need(positive_snapshot(a,base)['snapshot_guid']==positive_snapshot(b,base)['snapshot_guid']==g,'owned common base differs');positive_snapshot(a,next_label)
  def target_scope(dataset):
   P.need(dataset==target,'different incremental target');g2=native_owner_fast(b);positive_snapshot(b,base);return g2
  q=safe_dir(dirs()/'incremental');receipt=L.incremental_transaction(q,commit,source,target,base,next_label,a['guid'],b['guid'],g,confirm=confirm,collect=bound,scopecheck=scopecheck,target_scope=target_scope,shared_locked=True)
  try:scopecheck();register_snapshot(b,next_label,receipt['target_snapshot_guid'],receipt,'incremental',collect)
  except BaseException:
   P.unique(q,receipt['plan']+'.incremental.registration.json',dict(plan=receipt['plan'],status='ambiguous-owned-registration-do-not-retry-or-delete'));raise
  P.unique(q,receipt['plan']+'.incremental.registration.json',dict(plan=receipt['plan'],status='owned-registration-complete'));return receipt
def retention_view(name,keep,commit,label=None,expected=None,confirm=input,peer_names=()):
 import normal_retention as A
 with P.locked(D.shared_lock_dir()):
  row=owner(name)
  def bound(dataset):
   P.need(dataset==name,'different retention source');return native_owner(row)
  def known(dataset,snap):
   return os.path.lexists(safe_dir(dirs()/'snapshot-records')/(P.digest(dataset+'@'+snap)+'.json'))
  P.need(type(peer_names) in (tuple,list) and len(peer_names)<=4 and len(set(peer_names))==len(peer_names) and name not in peer_names,'unique explicit local peers')
  admitted={p:owner(p) for p in peer_names}
  def peer_evidence():
   out={}
   for peer,owned in admitted.items():
    P.need(owned['pool_guid']==row['pool_guid'] and owned['guid']!=row['guid'],'peer exact same-pool distinct owner')
    state=native_owner(owned);snaps=state['dataset']['snapshots'];facts={k:A.native_snapshot(peer+'@'+k) for k in snaps}
    P.need(all(v['guid']==snaps[k] for k,v in facts.items()) and len({v['txg'] for v in facts.values()})==len(facts),'peer native order/identity drift')
    newest=max(facts,key=lambda k:facts[k]['txg']) if facts else None
    proof=positive_snapshot(owned,newest,state) if newest is not None and known(peer,newest) else None
    out[peer]=dict(row=owned,snapshots=snaps,facts=facts,latest=newest,positive_latest=proof,guard=A.scope_guard(state,PRODUCT,peer))
   return out
  def collect():return A.proposal(row,keep,PRODUCT,bound,positive_snapshot,known,peers=peer_evidence)
  if expected is not None:
   P.need(label is not None,'explicit prune label required')
   cap=T.capability_digest(PRODUCT)
   def verify():P.need(T.require_extension(PRODUCT,'local-owned-retention')==commit and T.capability_digest(PRODUCT)==cap,'retention signed release changed')
   return A.apply(safe_dir(dirs()/'retention'),PRODUCT,commit,label,expected,collect,confirm,verify=verify)
  body=collect()
  return dict(dataset=name,dataset_guid=row['guid'],keep=keep,explicit_peers=sorted(admitted),candidates=[dict(label=k,snapshot_guid=body['facts'][k]['guid'],plan_sha256=P.digest(A.plan_for(body,k,commit,PRODUCT))) for k in body['candidates']],protected=body['protected'],automatic=False)
def restore_preview(source,label,target,commit):
 with P.locked(D.shared_lock_dir()):
  own=owner(source)
  def bound(dataset):
   P.need(dataset==source,'different restore source');state=native_owner(own);positive_snapshot(own,label,state);return state
  body=R.proposed(source,label,target,collect=bound)
  return dict(status='restore-to-new-target-plan-only',build=commit,source=source,label=label,target=target,source_guid=body['source_guid'],snapshot_guid=body['snapshot_guid'],estimated_bytes=body['estimate'],target_absent=True,preflight_sha256=P.digest(body),automatic=False,overwrites=False)
def restore_verify(source,label,target):
 with P.locked(D.shared_lock_dir()):
  R.require_scope(source,label,target);a=owner(source);b=owner(target)
  def evidence():
   sa=native_owner(a);sb=native_owner(b);ra=positive_snapshot(a,label,sa);rb=positive_snapshot(b,label,sb)
   P.need(a['pool_guid']==b['pool_guid'] and a['guid']!=b['guid'] and ra['snapshot_guid']==rb['snapshot_guid'],'restore snapshot GUID/identity mismatch')
   creation=read(safe_dir(dirs()/'creation-proofs')/(b['creation_receipt']+'.json'));proof=read(safe_dir(dirs()/'snapshot-proofs')/(rb['receipt_sha256']+'.json'));receipt=proof['receipt'];P.need(creation['kind']=='full-send-new-target' and proof['kind']=='full-send' and creation['receipt']==receipt and receipt['dry_run']['stream_sha256']==receipt['stream']['stream_sha256'] and receipt['dry_run']['bytes']==receipt['stream']['bytes'] and receipt['dry_run']['dry_run'] is True and receipt['stream']['dry_run'] is False and P.valid_digest(receipt['stream']['stream_sha256']),'target not exact positive full-send restoration')
   return dict(status='verified-new-target-snapshot-lineage',source_guid=a['guid'],target_guid=b['guid'],snapshot_guid=ra['snapshot_guid'],stream_sha256=receipt['stream']['stream_sha256'],stream_bytes=receipt['stream']['bytes'],source_snapshot_proof=ra['receipt_sha256'],target_snapshot_proof=rb['receipt_sha256'],mounted=False,guest_restore=False)
  answer=evidence();P.need(evidence()==answer,'restore verification changed');return answer
def jobdir(job):return safe_dir(safe_dir(dirs()/'jobs')/J.validate(job))
def calendar(job):
 J.validate(job);return [datetime.fromtimestamp(job['start_utc']+i*job['interval_seconds'],timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC') for i in range(job['max_runs']) if job['start_utc']+i*job['interval_seconds']<job['end_utc']]
def timer_command(job):
 unit='bumavory-cycle-'+J.validate(job)[:16];s=Path(__file__).resolve()
 cmds=['/usr/bin/systemd-run','--unit='+unit,'--timer-property=Persistent=no','--timer-property=RemainAfterElapse=no','--timer-property=AccuracySec=1s','--timer-property=RandomizedDelaySec=0','--property=Type=oneshot','--property=TimeoutStartSec=180']
 for spec in calendar(job):cmds.append('--on-calendar='+spec)
 cmds+=['/usr/bin/python3','-IB',str(s),'scheduled-run',J.validate(job)]
 return unit,cmds
def exact_runner(raw,runner,service_type):
 P.need(service_type=='oneshot' and type(raw) is str and raw.count('argv[]=')==1 and raw.count('{ path=')==1,'exact single oneshot runner required')
 match=re.fullmatch(r'\{ path=([^;]+?) ; argv\[\]=([^;]+?) ;[^{}]*\}',raw.strip())
 P.need(match is not None and match.group(1).strip()==runner[0] and match.group(2).strip()==' '.join(runner),'actual scheduled runner differs')
def unit_query(u,keys):
 return dict(x.split('=',1) for x in D.read_cmd([D.SYSTEM,'show','--property='+','.join(keys),'--',u]).splitlines())
def timer_definition(unit,calendars):
 config=D.path_root(Path('/run/systemd/transient')/(unit+'.timer')).read_text()
 actual=[line.split('=',1)[1] for line in config.splitlines() if line.startswith('OnCalendar=')]
 P.need(actual==calendars,'exact finite timer calendar drift')
 P.need(not any(line.startswith(('OnActiveSec=','OnBootSec=','OnStartupSec=','OnUnitActiveSec=','OnUnitInactiveSec=')) for line in config.splitlines()),'unexpected noncalendar timer trigger')
 timer=unit_query(unit+'.timer',['LoadState','ActiveState','Unit','Triggers','Transient','RemainAfterElapse','Persistent','TimersCalendar','TimersMonotonic','OnClockChange','OnTimezoneChange','AccuracyUSec','RandomizedDelayUSec'])
 P.need(timer['LoadState']=='loaded' and timer['ActiveState']=='active' and timer['Unit']==unit+'.service' and timer['Triggers']==unit+'.service' and timer['Transient']=='yes' and timer['RemainAfterElapse']=='no' and timer['Persistent']=='no' and timer.get('TimersCalendar') and not timer.get('TimersMonotonic') and timer.get('OnClockChange','no')=='no' and timer.get('OnTimezoneChange','no')=='no' and timer.get('AccuracyUSec')=='1s' and timer.get('RandomizedDelayUSec')=='0','exact own finite calendar timer')
 return timer
def inactive_schedule(unit,calendars,runner):
 timer=timer_definition(unit,calendars)
 service=unit_query(unit+'.service',['LoadState','ActiveState','MainPID','Transient','ExecStart','Type'])
 P.need(service['LoadState']=='loaded' and service['ActiveState'] in ('inactive','failed') and service['MainPID']=='0' and service['Transient']=='yes','scheduled service running or unknown; wait for completion')
 exact_runner(service['ExecStart'],runner,service['Type'])
 jobs=sp.check_output([D.SYSTEM,'list-jobs','--no-legend','--no-pager'],timeout=10,env=D.ENV,text=True)
 P.need(not any(unit+'.service' in x.split() or unit+'.timer' in x.split() for x in jobs.splitlines()),'own scheduler queued')
 return dict(timer=timer,service=service)
def activate(job,commit,confirm=input):
 P.need(job['enabled'] is True,'disabled job cannot activate')
 with P.locked(D.shared_lock_dir()):
  for row in (job['source'],job['target']):
   if row:P.need(owner(row['dataset'])==row,'owned registry differs')
  P.need(job['start_utc']>int(time.time())+WAIT,'start too soon')
  want=dict(job);want['approval_sha256']='0'*64;P.need(job['approval_sha256']==P.digest(want),'approval digest must bind canonical opted-in job')
  h=exact_confirm(dict(purpose='explicit-bounded-recurring-schedule',build=commit,job=job,calendars=calendar(job)),confirm)
  j=jobdir(job);P.unique(j,'job.json',job);P.unique(j,'activation.json',dict(job_sha256=J.validate(job),build=commit,plan_sha256=h,product=PRODUCT,calendars=calendar(job)))
  unit,cmds=timer_command(job);P.unique(j,'schedule.intent.json',dict(unit=unit,argv=cmds,plan=h))
  sp.run(cmds,check=True,capture_output=True,timeout=20,env=D.ENV)
  try:timer_definition(unit,calendar(job))
  except BaseException:
   sp.run([D.SYSTEM,'stop',unit+'.timer'],check=True,capture_output=True,timeout=20,env=D.ENV);P.unique(j,'schedule.failed.json',dict(unit=unit,status='calendar-mismatch-stopped'));raise
  return dict(status='explicit-transient-finite-schedule-started',unit=unit,job_sha256=J.validate(job))
def stop_job(jobid,commit,confirm=input):
 P.need(P.valid_digest(jobid),'job id')
 with P.locked(D.shared_lock_dir()):
  j=D.path_root(ROOT/'jobs'/jobid,directory=True);job=read(j/'job.json');a=read(j/'activation.json')
  P.need(J.validate(job)==jobid and a['job_sha256']==jobid and a['build']==commit and a['product']==PRODUCT,'exact activated schedule identity')
  unit,cmds=timer_command(job);intent=read(j/'schedule.intent.json');P.need(intent==dict(unit=unit,argv=cmds,plan=a['plan_sha256']),'schedule intent drift')
  runner=cmds[-5:];before=inactive_schedule(unit,a['calendars'],runner)
  h=exact_confirm(dict(purpose='stop-future-owned-schedule',job=jobid,unit=unit,identity=P.digest(before)),confirm)
  P.need(inactive_schedule(unit,a['calendars'],runner)==before,'own timer/service identity changed during confirmation')
  P.unique(j,'stop.intent.json',dict(job=jobid,unit=unit,plan=h))
  sp.run([D.SYSTEM,'stop',unit+'.timer'],check=True,capture_output=True,timeout=20,env=D.ENV)
  P.need(D.read_cmd([D.SYSTEM,'show','--property=ActiveState','--',unit+'.timer']).strip()=='ActiveState=inactive','own timer not stopped')
  P.unique(j,'stop.result.json',dict(job=jobid,unit=unit,status='future-schedule-stopped'));return dict(status='future-schedule-stopped',job=jobid)
def scheduler_facts(unit,calendars,runner):
 service=unit_query(unit+'.service',['LoadState','ActiveState','ExecMainPID','InvocationID','ControlGroup','Transient','ExecStart','Type'])
 P.need(service['LoadState']=='loaded' and service['ActiveState'] in ('active','activating') and service['ExecMainPID']==str(os.getpid()) and service['Transient']=='yes' and service['InvocationID'] and service['ControlGroup']=='/system.slice/'+unit+'.service' and service['ControlGroup'] in Path('/proc/self/cgroup').read_text(),'exact own scheduler invocation required')
 exact_runner(service['ExecStart'],runner,service['Type'])
 timer=timer_definition(unit,calendars)
 for line in D.read_cmd([D.SYSTEM,'list-units','--all','--plain','--no-legend','--type=timer']).splitlines():
  if 'bumavory-cycle-' in line:P.need(line.split()[0]==unit+'.timer','parallel product timer not admitted')
 return dict(service=service,timer=timer)
def scheduled_owner(job,name,delegate=D.collector):
 expected={r['dataset']:r for r in (job['source'],job['target']) if r is not None}
 P.need(name in expected and owner_row(name)==expected[name],'scheduled exact admitted owner row differs')
 state=native_owner(expected[name],delegate)
 P.need(owner_row(name)==expected[name] and state['dataset']['guid']==expected[name]['guid'] and state['dataset']['pool_guid']==expected[name]['pool_guid'],'scheduled admitted identity changed')
 return state
def scheduled(jobid,commit):
 P.need(P.valid_digest(jobid),'job id');j=D.path_root(ROOT/'jobs'/jobid,directory=True);job=read(j/'job.json');a=read(j/'activation.json')
 P.need(J.validate(job)==jobid and a['job_sha256']==jobid and a['build']==commit and a['product']==PRODUCT and a['calendars']==calendar(job),'exact local schedule activation mismatch')
 unit,cmds=timer_command(job);intent=read(j/'schedule.intent.json');P.need(intent==dict(unit=unit,argv=cmds,plan=a['plan_sha256']) and not (j/'stop.intent.json').exists(),'exact schedule intent or stopped state');runner=cmds[-5:];f=scheduler_facts(unit,a['calendars'],runner)
 # Timer facts and exact schedule intent are folded into native guard identity; no fake external job state.
 def collect(name):
  P.need(scheduler_facts(unit,a['calendars'],runner)==f,'own scheduler identity drift')
  s=scheduled_owner(job,name,D.collector);s['scheduler_sources']['external_jobs']['identity_sha256']=P.digest({'native':s['scheduler_sources']['external_jobs']['identity_sha256'],'job':jobid,'own_scheduler':f});return s
 decision=S.reserve_atomic(j,job,int(time.time()))
 if not decision['actions']:return decision
 claim=decision['claim'];receipt=None
 try:
  source=job['source']['dataset'];collect(source);label=decision['label']
  # Exact schedule was explicitly authorized at activation; scoped digest is internally bound to this consumed slot.
  def confirm_snapshot(prompt):
   q=dirs()/'snapshots';c=[p for p in q.glob('*.plan.json') if read(p).get('dataset')==source and read(p).get('label')==label and not (q/(p.name.split('.')[0]+'.consumed.json')).exists()]
   P.need(len(c)==1,'scheduled snapshot exact plan');return c[0].name.split('.')[0]
  snap=snapshot(source,label,commit,confirm_snapshot,collect)
  receipt=dict(job=jobid,claim=claim,snapshot=snap)
  if job['mode']=='local-snapshot-incremental':
   target=job['target']['dataset'];collect(target);ss=collect(source)['dataset']['snapshots'];ts=collect(target)['dataset']['snapshots']
   # No guessing: only the latest target snapshot with same name and GUID in source is admitted.
   rows=D.rows(D.read_cmd([D.ZFS,'list','-H','-p','-t','snapshot','-o','name,guid,createtxg','-s','createtxg','-r',target]),3);P.need(rows,'target has no common base')
   base=rows[-1][0].split('@',1)[1];P.need(ss.get(base)==ts.get(base)==rows[-1][1],'no exact latest common base')
   # Inner transaction plan is freshly bound to exact source/target, job and claim.
   def confirm_incremental(prompt):
    q=dirs()/'incremental';c=[p for p in q.glob('*.incremental.plan.json') if read(p).get('source')==source and read(p).get('target')==target and read(p).get('next')==label and not (q/(p.name.split('.')[0]+'.incremental.consumed.json')).exists()]
    P.need(len(c)==1,'scheduled incremental exact plan');return c[0].name.split('.')[0]
   receipt['replication']=incremental(source,target,base,label,commit,confirm_incremental,collect)
  P.unique(j,claim+'.result.json',receipt);S.complete_atomic(j,job,int(time.time()),claim,'complete',P.digest(receipt));return receipt
 except BaseException:
  evidence=dict(status='ambiguous-do-not-retry',job=jobid,claim=claim,partial=receipt);P.unique(j,claim+'.ambiguous.json',evidence);S.complete_atomic(j,job,int(time.time()),claim,'ambiguous',P.digest(evidence));raise
def gui_release_ids(products,commit):
 own={'pve-zfs-manager':'manager','pve-zfs-replication-manager':'replication'};P.need(PRODUCT in own and own[PRODUCT] in products,'current independently verified product must participate')
 P.need(T.require_extension(PRODUCT,'local-readonly-gui-integration')==commit,'current GUI release changed');entry=D.path_root(Path('/usr/lib')/PRODUCT/'readonly_preview.py')
 ids={PRODUCT:{'commit':commit,'capability_sha256':T.capability_digest(PRODUCT),'entry_sha256':hashlib.sha256(entry.read_bytes()).hexdigest()}}
 if len(products)==2:
  peer=next(p for p in own if p!=PRODUCT);path=D.path_root(Path('/usr/lib')/peer/'normal_functional.py')
  raw=sp.check_output(['/usr/bin/python3','-IB',str(path),'gui-capability-proof'],timeout=60,env=D.ENV);r=json.loads(raw)
  P.need(P.exact(r,('product','commit','capability_sha256','entry_sha256')) and r['product']==peer and type(r['commit']) is str and re.fullmatch('[a-f0-9]{40}',r['commit']) and P.valid_digest(r['capability_sha256']) and P.valid_digest(r['entry_sha256']),'peer exact signed GUI capability unavailable')
  ids[peer]={'commit':r['commit'],'capability_sha256':r['capability_sha256'],'entry_sha256':r['entry_sha256']}
 return ids
def main(argv=None):
 p=argparse.ArgumentParser(description='Explicit local-owned standalone functionality; no default activation or production guest/remote/cluster actions.')
 s=p.add_subparsers(dest='command',required=True)
 c=s.add_parser('create-owned');c.add_argument('dataset');c.add_argument('quota',type=int)
 c=s.add_parser('snapshot');c.add_argument('dataset');c.add_argument('label')
 for action in ('replicate-new','restore-new'):
  c=s.add_parser(action);c.add_argument('source');c.add_argument('label');c.add_argument('target')
 c=s.add_parser('retention-plan');c.add_argument('dataset');c.add_argument('keep',type=int);c.add_argument('--peer',action='append',default=[])
 c=s.add_parser('retention-prune-one');c.add_argument('dataset');c.add_argument('keep',type=int);c.add_argument('label');c.add_argument('plan_sha256');c.add_argument('--peer',action='append',default=[])
 for action in ('restore-plan','restore-verify'):
  c=s.add_parser(action);c.add_argument('source');c.add_argument('label');c.add_argument('target')
 c=s.add_parser('incremental');c.add_argument('source');c.add_argument('target');c.add_argument('base');c.add_argument('next')
 c=s.add_parser('activate-job');c.add_argument('job_file')
 c=s.add_parser('scheduled-run');c.add_argument('jobid')
 c=s.add_parser('stop-job');c.add_argument('jobid')
 c=s.add_parser('gui-apply');c.add_argument('--both',action='store_true')
 c=s.add_parser('gui-revert');c.add_argument('planid')
 s.add_parser('gui-capability-proof')
 a=p.parse_args(argv);feature={'create-owned':'local-owned-create','snapshot':'local-recurring-snapshot','replicate-new':'local-owned-incremental','restore-new':'local-restore-new','restore-plan':'local-restore-new','restore-verify':'local-restore-new','retention-plan':'local-owned-retention','retention-prune-one':'local-owned-retention','incremental':'local-owned-incremental','activate-job':'local-recurring-snapshot','scheduled-run':'local-recurring-snapshot','stop-job':'local-recurring-snapshot','gui-apply':'local-readonly-gui-integration','gui-revert':'local-readonly-gui-integration','gui-capability-proof':'local-readonly-gui-integration'}[a.command]
 commit=T.require_extension(PRODUCT,feature,interactive=a.command not in ('scheduled-run','gui-capability-proof'))
 if a.command=='create-owned':r=create_owned(a.dataset,a.quota,commit)
 elif a.command=='snapshot':r=snapshot(a.dataset,a.label,commit)
 elif a.command in ('replicate-new','restore-new'):r=full_send(a.source,a.label,a.target,commit)
 elif a.command=='retention-plan':r=retention_view(a.dataset,a.keep,commit,peer_names=a.peer)
 elif a.command=='retention-prune-one':r=retention_view(a.dataset,a.keep,commit,a.label,a.plan_sha256,peer_names=a.peer)
 elif a.command=='restore-plan':r=restore_preview(a.source,a.label,a.target,commit)
 elif a.command=='restore-verify':r=restore_verify(a.source,a.label,a.target)
 elif a.command=='incremental':r=incremental(a.source,a.target,a.base,a.next,commit)
 elif a.command=='activate-job':
  job=read(Path(a.job_file));P.need(job['release_capability_sha256']==T.capability_digest(PRODUCT),'job release capability mismatch')
  if job['mode']=='local-snapshot-incremental':T.require_extension(PRODUCT,'local-owned-incremental')
  r=activate(job,commit)
 elif a.command=='stop-job':r=stop_job(a.jobid,commit)
 elif a.command=='gui-capability-proof':r=dict(product=PRODUCT,commit=commit,capability_sha256=T.capability_digest(PRODUCT),entry_sha256=hashlib.sha256(D.path_root(Path('/usr/lib')/PRODUCT/'readonly_preview.py').read_bytes()).hexdigest())
 elif a.command=='gui-apply':
  import normal_gui_apply as G
  products=['manager','replication'] if a.both else ['manager' if PRODUCT=='pve-zfs-manager' else 'replication']
  r=G.apply(products,gui_release_ids(products,commit),verify=lambda:gui_release_ids(products,commit))
 elif a.command=='gui-revert':
  import normal_gui_apply as G
  P.need(P.valid_digest(a.planid),'GUI plan id');plan=P.read(D.path_root(ROOT/'gui'/a.planid,directory=True),'intent.json');products=plan['products']
  r=G.revert(a.planid,gui_release_ids(products,commit),verify=lambda:gui_release_ids(products,commit))
 else:
  P.need(P.valid_digest(a.jobid),'job id');j=read(ROOT/'jobs'/a.jobid/'job.json');P.need(j['release_capability_sha256']==T.capability_digest(PRODUCT),'scheduled release capability mismatch')
  if j['mode']=='local-snapshot-incremental':T.require_extension(PRODUCT,'local-owned-incremental',interactive=False)
  r=scheduled(a.jobid,commit)
 print(json.dumps(r,sort_keys=True));return 0
if __name__=='__main__':
 try:raise SystemExit(main())
 except (ValueError,OSError,sp.SubprocessError) as e:print('BLOCK:',e,file=sys.stderr);raise SystemExit(1)
