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
def owner(name):
 P.need(D.SCOPE.fullmatch(name),'owned scope')
 q=owners()/(P.digest(name)+'.json');r=read(q);J.owns(r);P.need(r['dataset']==name,'owner registry identity');L.verify_owned(r);return r
def register(name,guid,pool,quota,receipt):
 r=dict(dataset=name,guid=guid,pool_guid=pool,creation_receipt=receipt,quota_bytes=quota,owner='normal-local-opt-in-v1');J.owns(r)
 P.unique(owners(),P.digest(name)+'.json',r);return r
def all_snapshots():return dict(D.rows(D.read_cmd([D.ZFS,'list','-H','-t','snapshot','-o','name,guid']),2))
def exact_confirm(plan,confirm=input):
 h=P.digest(plan);P.need(confirm('Exact operation plan SHA256 '+h+' : ').strip()==h,'explicit exact local authorization required');return h
def create_scope(name,quota):
 P.need(type(name) is str and D.SCOPE.fullmatch(name) and type(quota) is int and 0<quota<=R.MAX_BYTES,'exact new scratch name/quota')
 P.need(not Path('/etc/pve/corosync.conf').exists(),'standalone required')
 node=os.uname().nodename.split('.')[0];members=D.jsonlist(D.read_cmd([D.PVE,'get','/cluster/status','--output-format','json']))
 P.need(len(members)==1 and members[0].get('name')==node and members[0].get('local')==1 and members[0].get('online')==1,'standalone identity')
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
  return register(name,g,plan['pool_guid'],quota,P.digest(receipt))
def snapshot(name,label,commit,confirm=input,collect=D.collector):
 owned=owner(name);q=safe_dir(dirs()/'snapshots');P.need(P.token(label,P.LABEL),'explicit label')
 with P.locked(D.shared_lock_dir()):
  D._transaction(PRODUCT,argparse.Namespace(command='plan',dataset=name,label=label),commit,q,collect=collect)
  matches=[p for p in q.glob('*.plan.json') if read(p).get('dataset')==name and read(p).get('label')==label and read(p).get('build_id')==commit and not (q/(p.name.split('.')[0]+'.consumed.json')).exists()]
  P.need(len(matches)==1,'ambiguous or missing exact snapshot plan');h=matches[0].name.split('.')[0]
  D._transaction(PRODUCT,argparse.Namespace(command='approve',plan=h),commit,q,collect=collect,confirm=confirm)
  D._transaction(PRODUCT,argparse.Namespace(command='apply',plan=h),commit,q,collect=collect)
  r=read(q/(h+'.result.json'));P.need(r['status']=='manual-snapshot-complete','snapshot result')
  row=dict(dataset_guid=owned['guid'],label=label,snapshot_guid=r['snapshot_guid'],created_utc=int(time.time()),receipt_sha256=P.digest(r),owned=True);J.snapshot_record(row,owned)
  P.unique(safe_dir(dirs()/'snapshot-records'),P.digest(name+'@'+label)+'.json',row);return row
def full_send(source,label,target,commit,confirm=input):
 own=owner(source);q=safe_dir(dirs()/'full-send')
 with P.locked(D.shared_lock_dir()):
  R._transaction(argparse.Namespace(command='plan',source=source,label=label,target=target),commit,q)
  matches=[p for p in q.glob('*.replication.plan.json') if read(p).get('source')==source and read(p).get('target')==target and read(p).get('label')==label and not (q/(p.name.split('.')[0]+'.replication.consumed.json')).exists()]
  P.need(len(matches)==1,'ambiguous exact full-send plan');h=matches[0].name.split('.')[0]
  R._transaction(argparse.Namespace(command='approve',plan=h),commit,q,confirm=confirm);R._transaction(argparse.Namespace(command='apply',plan=h),commit,q)
  receipt=read(q/(h+'.replication.result.json'));P.need(receipt['status']=='full-send-complete','full send result')
  row=register(target,receipt['target_guid'],own['pool_guid'],R.MAX_BYTES,P.digest(receipt));return dict(receipt=receipt,target=row)
def incremental(source,target,base,next_label,commit,confirm=input,collect=D.collector):
 a=owner(source);b=owner(target);s=collect(source);g=s['dataset']['snapshots'].get(base);P.need(P.valid_guid(g),'source base missing')
 q=safe_dir(dirs()/'incremental');return L.incremental_transaction(q,commit,source,target,base,next_label,a['guid'],b['guid'],g,confirm=confirm,collect=collect)
def jobdir(job):return safe_dir(safe_dir(dirs()/'jobs')/J.validate(job))
def calendar(job):
 J.validate(job);return [datetime.fromtimestamp(job['start_utc']+i*job['interval_seconds'],timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC') for i in range(job['max_runs']) if job['start_utc']+i*job['interval_seconds']<job['end_utc']]
def activate(job,commit,confirm=input):
 P.need(job['enabled'] is True,'disabled job cannot activate')
 for row in (job['source'],job['target']):
  if row:P.need(owner(row['dataset'])==row,'owned registry differs')
 P.need(job['start_utc']>int(time.time())+WAIT,'start too soon')
 want=dict(job);want['approval_sha256']='0'*64;P.need(job['approval_sha256']==P.digest(want),'approval digest must bind canonical opted-in job')
 h=exact_confirm(dict(purpose='explicit-bounded-recurring-schedule',build=commit,job=job,calendars=calendar(job)),confirm)
 j=jobdir(job);P.unique(j,'job.json',job);P.unique(j,'activation.json',dict(job_sha256=J.validate(job),build=commit,plan_sha256=h,product=PRODUCT,calendars=calendar(job)))
 # Only this optional transient bounded timer can run. No persistent service/timer is installed by dpkg.
 unit='bumavory-cycle-'+J.validate(job)[:16];s=Path(__file__).resolve()
 cmds=['/usr/bin/systemd-run','--unit='+unit,'--timer-property=Persistent=no','--timer-property=RemainAfterElapse=no','--timer-property=AccuracySec=1s','--timer-property=RandomizedDelaySec=0','--property=Type=oneshot','--property=TimeoutStartSec=180']
 for spec in calendar(job):cmds.append('--on-calendar='+spec)
 cmds+=['/usr/bin/python3','-IB',str(s),'scheduled-run',J.validate(job)]
 P.unique(j,'schedule.intent.json',dict(unit=unit,argv=cmds,plan=h))
 sp.run(cmds,check=True,capture_output=True,timeout=20,env=D.ENV)
 return dict(status='explicit-transient-finite-schedule-started',unit=unit,job_sha256=J.validate(job))
def scheduler_facts(unit,calendars):
 def query(u,keys):return dict(x.split('=',1) for x in D.read_cmd([D.SYSTEM,'show','--property='+','.join(keys),'--',u]).splitlines())
 service=query(unit+'.service',['LoadState','ActiveState','ExecMainPID','InvocationID','ControlGroup','Transient','ExecStart'])
 P.need(service['LoadState']=='loaded' and service['ActiveState'] in ('active','activating') and service['ExecMainPID']==str(os.getpid()) and service['Transient']=='yes' and service['InvocationID'] and service['ControlGroup']=='/system.slice/'+unit+'.service' and service['ControlGroup'] in Path('/proc/self/cgroup').read_text(),'exact own scheduler invocation required')
 timer=query(unit+'.timer',['LoadState','ActiveState','Unit','Triggers','Transient','RemainAfterElapse','Persistent','TimersCalendar','AccuracyUSec','RandomizedDelayUSec'])
 P.need(timer['LoadState']=='loaded' and timer['ActiveState']=='active' and timer['Unit']==unit+'.service' and timer['Triggers']==unit+'.service' and timer['Transient']=='yes' and timer['RemainAfterElapse']=='no' and timer['Persistent']=='no' and timer.get('TimersCalendar'),'exact own finite timer')
 config=D.path_root(Path('/run/systemd/transient')/(unit+'.timer')).read_text()
 actual=[line.split('=',1)[1] for line in config.splitlines() if line.startswith('OnCalendar=')]
 P.need(actual==calendars,'exact finite timer calendar drift')
 for line in D.read_cmd([D.SYSTEM,'list-units','--all','--plain','--no-legend','--type=timer']).splitlines():
  if 'bumavory-cycle-' in line:P.need(line.split()[0]==unit+'.timer','parallel product timer not admitted')
 return dict(service=service,timer=timer)
def scheduled(jobid,commit):
 P.need(P.valid_digest(jobid),'job id');j=D.path_root(ROOT/'jobs'/jobid,directory=True);job=read(j/'job.json');a=read(j/'activation.json')
 P.need(J.validate(job)==jobid and a['job_sha256']==jobid and a['build']==commit and a['product']==PRODUCT and a['calendars']==calendar(job),'exact local schedule activation mismatch')
 unit='bumavory-cycle-'+jobid[:16];f=scheduler_facts(unit,a['calendars'])
 # Timer facts and exact schedule intent are folded into native guard identity; no fake external job state.
 def collect(name):
  P.need(scheduler_facts(unit,a['calendars'])==f,'own scheduler identity drift')
  s=D.collector(name);s['scheduler_sources']['external_jobs']['identity_sha256']=P.digest({'native':s['scheduler_sources']['external_jobs']['identity_sha256'],'job':jobid,'own_scheduler':f});return s
 decision=S.reserve_atomic(j,job,int(time.time()))
 if not decision['actions']:return decision
 claim=decision['claim'];receipt=None
 try:
  source=job['source']['dataset'];owner(source);label=decision['label']
  # Exact schedule was explicitly authorized at activation; scoped digest is internally bound to this consumed slot.
  def confirm_snapshot(prompt):
   q=dirs()/'snapshots';c=[p for p in q.glob('*.plan.json') if read(p).get('dataset')==source and read(p).get('label')==label and not (q/(p.name.split('.')[0]+'.consumed.json')).exists()]
   P.need(len(c)==1,'scheduled snapshot exact plan');return c[0].name.split('.')[0]
  snap=snapshot(source,label,commit,confirm_snapshot,collect)
  receipt=dict(job=jobid,claim=claim,snapshot=snap)
  if job['mode']=='local-snapshot-incremental':
   target=job['target']['dataset'];owner(target);ss=collect(source)['dataset']['snapshots'];ts=collect(target)['dataset']['snapshots']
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
def main(argv=None):
 p=argparse.ArgumentParser(description='Explicit local-owned standalone functionality; no default activation or production guest/remote/cluster actions.')
 s=p.add_subparsers(dest='command',required=True)
 c=s.add_parser('create-owned');c.add_argument('dataset');c.add_argument('quota',type=int)
 c=s.add_parser('snapshot');c.add_argument('dataset');c.add_argument('label')
 for action in ('replicate-new','restore-new'):
  c=s.add_parser(action);c.add_argument('source');c.add_argument('label');c.add_argument('target')
 c=s.add_parser('incremental');c.add_argument('source');c.add_argument('target');c.add_argument('base');c.add_argument('next')
 c=s.add_parser('activate-job');c.add_argument('job_file')
 c=s.add_parser('scheduled-run');c.add_argument('jobid')
 a=p.parse_args(argv);feature={'create-owned':'local-owned-create','snapshot':'local-recurring-snapshot','replicate-new':'local-owned-incremental','restore-new':'local-restore-new','incremental':'local-owned-incremental','activate-job':'local-recurring-snapshot','scheduled-run':'local-recurring-snapshot'}[a.command]
 commit=T.require_extension(PRODUCT,feature,interactive=a.command!='scheduled-run')
 if a.command=='create-owned':r=create_owned(a.dataset,a.quota,commit)
 elif a.command=='snapshot':r=snapshot(a.dataset,a.label,commit)
 elif a.command in ('replicate-new','restore-new'):r=full_send(a.source,a.label,a.target,commit)
 elif a.command=='incremental':r=incremental(a.source,a.target,a.base,a.next,commit)
 elif a.command=='activate-job':
  job=read(Path(a.job_file));P.need(job['release_capability_sha256']==T.capability_digest(PRODUCT),'job release capability mismatch')
  if job['mode']=='local-snapshot-incremental':T.require_extension(PRODUCT,'local-owned-incremental')
  r=activate(job,commit)
 else:
  P.need(P.valid_digest(a.jobid),'job id');j=read(ROOT/'jobs'/a.jobid/'job.json');P.need(j['release_capability_sha256']==T.capability_digest(PRODUCT),'scheduled release capability mismatch')
  if j['mode']=='local-snapshot-incremental':T.require_extension(PRODUCT,'local-owned-incremental',interactive=False)
  r=scheduled(a.jobid,commit)
 print(json.dumps(r,sort_keys=True));return 0
if __name__=='__main__':
 try:raise SystemExit(main())
 except (ValueError,OSError,sp.SubprocessError) as e:print('BLOCK:',e,file=sys.stderr);raise SystemExit(1)
