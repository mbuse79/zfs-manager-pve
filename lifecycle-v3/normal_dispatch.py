#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Private normal release source candidate, local root manual snapshot only.
No automatic activation. Public release verification has no approved trust roots.
This module is not installed/connected to legacy HTTP, commands, timers or cron.
"""
import argparse,grp,hashlib,hmac,json,os,re,stat,subprocess,sys,time
from pathlib import Path
sys.dont_write_bytecode=True
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import normal_policy as P
ZFS='/usr/sbin/zfs';ZPOOL='/usr/sbin/zpool';PVE='/usr/bin/pvesh';SYSTEM='/usr/bin/systemctl'
PRODUCTS=P.PRODUCTS
SCOPE=re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,62}/bumavory-manual-[A-Za-z0-9][A-Za-z0-9-]{0,48}\Z')
KNOWN_TIMERS=('pve-zfs-manager-reconcile.timer','pve-zrm-monitor.timer','pve-zrm-reconcile.timer','pve-zfs-manager-emergency.timer','pve-zfs-manager-update-check.timer','pve-zfs-manager-guest-rules.timer','pvesr.timer')
KNOWN_PATHS=('pve-zfs-manager-reconcile.path',)
WATCH=re.compile(r'zfs|zrm|zsync|syncoid|sanoid|replic|snapshot|vzdump|backup',re.I)
# Other known unrelated Debian maintenance timer is not a storage scheduler.
UNRELATED={'dpkg-db-backup.timer'}
ENV={'PATH':'/usr/bin:/usr/sbin','LC_ALL':'C'}
def get_root():
 P.need(os.geteuid()==0,'local root only')
 P.need(sys.stdin.isatty() and sys.stdout.isatty(),'interactive local terminal required')
def path_root(p,*,directory=False):
 p=Path(p);P.need(p.is_absolute(),'absolute local path')
 for x in (p,*p.parents):
  st=x.lstat();P.need(not stat.S_ISLNK(st.st_mode) and st.st_uid==0 and not stat.S_IMODE(st.st_mode)&0o022,'unsafe root-owned path')
 st=p.lstat();P.need(stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode) and st.st_nlink==1,'wrong evidence type')
 return p

def require_release(product):
 """Independent exact installed source and final artifact verification.
 No test key, URL, source manifest or user-supplied boolean can bypass trust.
 """
 get_root();P.need(product in PRODUCTS and HERE==Path('/usr/lib')/product,'installed product path required')
 import release_gate as gate, normal_payload as normal, source_offer as so
 gate.trust() # no trusted roots in this private source, blocks all real dispatch today
 build=path_root(HERE/'BUILD.json');identity=json.loads(build.read_bytes())
 P.need(P.exact(identity,('schema','version','build_id')) and identity['schema']==1,'build identity')
 evidence=path_root(Path('/var/lib')/product/'normal-release-evidence',directory=True)
 # Validate immutable source and artifact, plus separately signed runtime capability.
 # Historical release availability/final receipts may have expired since publication;
 # never reuse an expired *build/promotion* authorization to promote anything.
 for name in ('release.json','release.json.sig','release.json.commit','source.zip','product.deb','receipt.json','receipt.json.sig','runtime-release.json','runtime-release.json.sig'):
  path_root(evidence/name)
 src=path_root(evidence/'source',directory=True)
 manifest=so.parse(gate.regular(evidence/'release.json'));gate.check_identity(product,identity['version'],identity['build_id'],manifest)
 raw_commit=gate.regular(evidence/'release.json.commit')
 info=so.verify(manifest,product,identity['version'],src,evidence/'source.zip',gate.regular(evidence/'release.json.sig'),raw_commit)
 for name in gate.TOOLS: P.need(gate.regular(src/name)==gate.regular(HERE/name),'gate source drift')
 rendered=gate.ch.rendered(src,product,info);rendered['BUILD.json']=so.canonical(dict(schema=1,version=identity['version'],build_id=identity['build_id']))+b'\n'
 blob=gate.regular(evidence/'product.deb');gate.verify_payload(product,identity['version'],identity['build_id'],blob,rendered)
 old=gate.signed(evidence,'receipt.json');issued=old.get('issued');expires=old.get('expires')
 P.need(type(issued) is int and type(expires) is int and issued<=int(time.time()) and issued<expires<=issued+86400,'invalid historical review')
 P.need(old==dict(gate.binding(info,rendered,blob),issued=issued,expires=expires),'historical exact review mismatch')
 expected=normal.expected(src,product,identity['version'],gate.MAINTAINERS[product],identity['build_id'],rendered)
 inventory=normal.check(evidence/'product.deb',expected,normal.commit_epoch(raw_commit))
 runtime=gate.signed(evidence,'runtime-release.json')
 want=dict(purpose='runtime-local-manual-snapshot-v1',product=product,version=identity['version'],commit=identity['build_id'],
           source_sha256=info['sha'],manifest_sha256=info['build'],artifact_sha256=so.digest(blob),
           payload_inventory=inventory,final_review_sha256=so.digest(gate.regular(evidence/'receipt.json')),scope='standalone-tagged-scratch-only')
 P.need(runtime==want,'signed exact runtime capability absent or different')
 # Every installed package data file must match approved full bytes/modes, including this script.
 for n,(mode,raw) in expected['data'].items():
  f=path_root(Path('/')/n);P.need(stat.S_IMODE(f.stat().st_mode)==mode and f.read_bytes()==raw,'installed payload drift')
 # Package source and artifact gate are exact; install identity is never read from user plan.
 P.need(hmac.compare_digest(info['commit'],identity['build_id']),'identity drift')
 return identity['build_id']

def read_cmd(argv):
 """Fixed arguments supplied only by collector. No shell, no remote contact."""
 P.need(type(argv) is list and argv and argv[0] in (ZFS,ZPOOL,PVE,SYSTEM,'/usr/bin/pveversion','/usr/sbin/pveversion'),'unknown collector binary')
 # Explicit verbs per binary; no caller provided subcommand accepted.
 allowed={ZFS:('list','get'),ZPOOL:('list','status','get'),PVE:('get',),SYSTEM:('show','list-unit-files','list-units'),'/usr/bin/pveversion':(),'/usr/sbin/pveversion':()}
 P.need((len(argv)==1 and not allowed[argv[0]]) or (len(argv)>1 and argv[1] in allowed[argv[0]]),'non-read command')
 r=subprocess.run(argv,check=True,capture_output=True,text=True,timeout=25,env=ENV)
 P.need(len(r.stdout.encode())<8*1024*1024,'collector output limit')
 return r.stdout

def rows(raw,cols):
 out=[]
 for line in raw.splitlines():
  x=line.split('\t');P.need(len(x)==cols and all(x),'invalid native output');out.append(x)
 P.need(len(out)<=50000,'native row limit');return out

def jsonlist(raw):
 obj=json.loads(raw);P.need(type(obj) is list,'invalid PVE API response');return obj

def unit_fact(run,name):
 d={}
 for line in run([SYSTEM,'show','--property=LoadState,ActiveState,UnitFileState','--',name]).splitlines():
  a,b=line.split('=',1);P.need(a not in d,'unit duplicate');d[a]=b
 P.need(P.exact(d,('LoadState','ActiveState','UnitFileState')),'unit facts missing')
 if d['LoadState']=='not-found': P.need(d['ActiveState']=='inactive','unknown missing unit state')
 else:P.need(d['LoadState']=='loaded' and d['ActiveState']=='inactive','scheduler not paused: '+name)
 return d

def collect_sources(run,now):
 cron=unit_fact(run,'cron.service')
 # Cron must be proved inactive; nonstandard cron daemons or running processes block independently below.
 result={}
 def fact(name,body,state='verified-paused'):
  result[name]={'observed_at':now,'state':state,'identity_sha256':P.digest(body)}
 fact('legacy_cron',cron,'verified-absent' if cron['LoadState']=='not-found' else 'verified-paused')
 # Hash exact scheduler file content and identities, not user-provided claims. No symlinks.
 cron_files={}
 for directory in ('/etc/cron.d','/etc/cron.daily','/etc/cron.hourly','/etc/cron.weekly','/etc/cron.monthly','/var/spool/cron/crontabs'):
  p=Path(directory)
  if not p.exists():continue
  if directory=='/var/spool/cron/crontabs':
   path_root(p.parent,directory=True);st=p.lstat();P.need(stat.S_ISDIR(st.st_mode) and not p.is_symlink() and st.st_uid==0 and (stat.S_IMODE(st.st_mode)&0o022==0 or (stat.S_IMODE(st.st_mode)==0o1730 and grp.getgrgid(st.st_gid).gr_name=='crontab')),'unsafe cron spool')
  else:path_root(p,directory=True)
  for x in sorted(p.iterdir()):
   if x.is_file():
    path_root(x);P.need(x.stat().st_size<=1024*1024,'cron file limit');cron_files[str(x)]=hashlib.sha256(x.read_bytes()).hexdigest()
   else:P.need(not x.is_symlink(),'unknown linked scheduler input')
 fact('legacy_periodic',cron_files)
 for kind,known in [('timer',KNOWN_TIMERS),('path',KNOWN_PATHS)]:
  candidates=set(known)
  raw=run([SYSTEM,'list-unit-files','--type='+kind,'--no-legend','--no-pager'])+'\n'+run([SYSTEM,'list-units','--all','--type='+kind,'--no-legend','--plain','--no-pager'])
  for line in raw.splitlines():
   if not line.strip():continue
   unit=line.split()[0]
   P.need(unit.endswith('.'+kind),'unknown systemd unit inventory')
   if WATCH.search(unit) and unit not in UNRELATED:candidates.add(unit)
  # Any previously unknown potentially relevant unit blocks until explicitly identified.
  P.need(candidates==set(known),'unreviewed scheduler unit: '+','.join(sorted(candidates-set(known))))
  fact('systemd_'+kind+'s',{u:unit_fact(run,u) for u in sorted(candidates)})
 for path,label in [('/cluster/replication','native_replication'),('/cluster/backup','external_jobs')]:
  jobs=jsonlist(run([PVE,'get',path,'--output-format','json']));P.need(jobs==[],'configured jobs are not admitted: '+path);fact(label,jobs,'verified-absent')
 return result

def proc_idle():
 # No reliance on names alone for controlling external schedulers; this is an additional fail-closed signal.
 matches=[]
 for p in Path('/proc').iterdir():
  if not p.name.isdecimal():continue
  try:
   comm=(p/'comm').read_text().strip();cmd=(p/'cmdline').read_bytes().split(b'\0')
  except (FileNotFoundError,ProcessLookupError):continue
  except PermissionError:raise ValueError('proc evidence unavailable') from None
  names={'cron','crond','zfs-auto-snapshot','zfs-auto-snapsh','zsync','sanoid','syncoid','vzdump','pvesr','apt','apt-get','dpkg','unattended-upgrades'}
  if comm in names or any(Path(os.fsdecode(a)).name in names for a in cmd[:3]) or (cmd and Path(os.fsdecode(cmd[0])).name=='zfs' and len(cmd)>1 and cmd[1] in (b'send',b'receive',b'snapshot',b'destroy',b'rollback',b'inherit',b'set')):matches.append(comm)
 P.need(not matches,'storage or cron process active')

def scoped(dataset,run):
 P.need(type(dataset) is str and SCOPE.fullmatch(dataset),'only explicitly named manual scratch filesystem')
 ds=rows(run([ZFS,'get','-H','-p','-o','property,value,source','guid,type,readonly,encryption,origin,canmount,mountpoint,refquota,com.sun:auto-snapshot,org.bumavory:manual-managed',dataset]),3)
 facts={k:(v,s) for k,v,s in ds};P.need(len(facts)==len(ds),'duplicate dataset property')
 needed={'guid','type','readonly','encryption','origin','canmount','mountpoint','refquota','com.sun:auto-snapshot','org.bumavory:manual-managed'}
 P.need(set(facts)==needed and P.valid_guid(facts['guid'][0]),'missing dataset property')
 P.need(facts['type'][0]=='filesystem' and facts['readonly'][0]=='off' and facts['encryption'][0]=='off' and facts['origin'][0]=='-' and facts['canmount']==('off','local') and facts['mountpoint']==('none','local') and facts['com.sun:auto-snapshot']==('false','local') and facts['org.bumavory:manual-managed']==('on','local'),'dataset not explicitly isolated')
 quota=facts['refquota'][0];P.need(facts['refquota'][1]=='local' and quota.isdecimal() and 0<int(quota)<=1073741824,'bounded local refquota required')
 children=run([ZFS,'list','-H','-o','name','-r',dataset]).splitlines();P.need(children==[dataset],'nested dataset scope')
 return facts['guid'][0]

def collector(dataset,run=read_cmd):
 """First real adapter deliberately limited to standalone PVE 9.3.1, no PBS/remote jobs.
 Cluster and external PBS support remains blocked pending independent coordinator integration.
 """
 now=int(time.time());P.need(os.uname().nodename.split('.')[0] and not Path('/etc/pve/corosync.conf').exists(),'standalone PVE only')
 node=os.uname().nodename.split('.')[0]
 members=json.loads(Path('/etc/pve/.members').read_text());P.need(members.get('nodename')==node and 'cluster' not in members,'not confirmed standalone pmxcfs')
 membership=jsonlist(run([PVE,'get','/cluster/status','--output-format','json']));P.need(len(membership)==1 and membership[0].get('name')==node and membership[0].get('local')==1 and membership[0].get('online')==1 and membership[0].get('type')=='node','not confirmed standalone local node')
 s=run([SYSTEM,'show','--property=LoadState,ActiveState','--','pve-cluster.service']);P.need('LoadState=loaded\n' in s and 'ActiveState=active\n' in s,'pmxcfs unavailable')
 version=run(['/usr/bin/pveversion']).strip().split('/');P.need(len(version)>=2 and version[0]=='pve-manager' and version[1]=='9.3.1','PVE version')
 # Standalone only, no external backup/remote storage in initial implementation.
 config=Path('/etc/pve/storage.cfg').read_text();types=re.findall(r'^([A-Za-z0-9_-]+):\s+\S+',config,re.M)
 P.need(types and not set(types)-{'dir','zfspool'},'remote or unknown storage not admitted')
 # Manual scratch may not be a PVE storage target; refuse if it appears in actual config.
 owners=re.findall(r'^\s+pool\s+(\S+)',config,re.M)
 P.need(dataset not in config and all(dataset!=owner and not dataset.startswith(owner+'/') for owner in owners),'dataset referenced by PVE storage')
 task=jsonlist(run([PVE,'get','/nodes/'+node+'/tasks','--source','active','--output-format','json']));P.need(task==[],'active PVE task')
 pools={}
 for p,g,h in rows(run([ZPOOL,'list','-H','-o','name,guid,health']),3):
  P.need(p not in pools,'duplicate pool');pools[p]={'guid':g,'health':h}
 P.need(run([ZPOOL,'status','-x']).strip()=='all pools are healthy','pool health')
 sg=collect_sources(run,now);proc_idle()
 # Inventory entire host twice; count alone cannot detect rotation or replacement.
 cmd=[ZFS,'list','-H','-t','snapshot','-o','name,guid'];pairs=rows(run(cmd),2);all_snaps=dict(pairs)
 P.need(len(all_snaps)==len(pairs),'duplicate snapshot record')
 local={k.split('@',1)[1]:g for k,g in all_snaps.items() if k.startswith(dataset+'@')}
 guid=scoped(dataset,run);pool=dataset.split('/')[0]
 P.need(dict(rows(run(cmd),2))==all_snaps,'snapshot inventory raced')
 P.need(int(time.time())-now<P.WINDOW,'collector expired')
 # No PBS configured or backup jobs scheduled: local standalone-only scope, not a claim about a remote PBS.
 # Exact state hashes include explicit independent scheduler facts; never fabricate cluster quorum.
 return dict(node=node,boot_id=Path('/proc/sys/kernel/random/boot_id').read_text().strip(),observed_at=now,pve_version=version[1],quorum='standalone-verified',members={node:True},pools=pools,tasks=task,pbs={'state':'idle','observed_at':now},replication={'state':'idle','next_due':None,'failures':0,'observed_at':now},snapshot_jobs={'state':'idle','next_due':None,'failures':0,'observed_at':now},scheduler_sources=sg,snapshot_inventory=all_snaps,dataset={'name':dataset,'guid':guid,'pool_guid':pools[pool]['guid'],'type':'filesystem','readonly':False,'encrypted':False,'snapshots':local})

def state_dir(product):
 base=path_root(Path('/var/lib')/product,directory=True);p=base/'normal-manual'
 if not p.exists():p.mkdir(mode=0o700)
 path_root(p,directory=True);P.need(stat.S_IMODE(p.stat().st_mode)==0o700,'unsafe manual state');return p

def snapshot_only(argv,dataset,label):
 P.need(SCOPE.fullmatch(dataset) and P.token(label,P.LABEL) and tuple(argv)==(ZFS,'snapshot',dataset+'@'+label),'wrong kernel command')
 subprocess.run([ZFS,'snapshot',dataset+'@'+label],check=True,capture_output=True,text=True,timeout=30,env=ENV)

def run_dispatch(product,args):
 commit=require_release(product);q=state_dir(product);now=int(time.time())
 with P.locked(q):
  if args.command=='plan':
   s=collector(args.dataset);now=int(time.time());e=P.preflight(s,product,args.dataset,args.label,now)
   o=dict(schema=1,purpose='local-root-manual-snapshot',product=product,build_id=commit,dataset=args.dataset,label=args.label,issued=now,expires=now+P.WINDOW,**e)
   ident=P.digest(o);P.unique(q,ident+'.plan.json',o);print(json.dumps(o,sort_keys=True));print('Plan SHA256:',ident);return
  ident=args.plan;P.need(P.valid_digest(ident),'invalid plan identity');o=P.read(q,ident+'.plan.json')
  P.need(P.digest(o)==ident and o['purpose']=='local-root-manual-snapshot' and o['product']==product and o['build_id']==commit and o['issued']<=now<o['expires'],'plan identity/expiry')
  P.need(not (q/(ident+'.consumed.json')).exists(),'consumed plan')
  if args.command=='approve':
   P.need(hmac.compare_digest(input('Exact plan SHA256 (one local manual snapshot): ').strip(),ident),'explicit digest authorization required')
   now=int(time.time());P.need(now<o['expires'],'approval expired');P.unique(q,ident+'.permit.json',dict(plan=ident,approved=now,expires=o['expires'],build_id=commit));return
  P.need(args.command=='apply','unknown dispatcher operation')
  a=P.read(q,ident+'.permit.json');P.need(P.exact(a,('plan','approved','expires','build_id')) and a['plan']==ident and a['build_id']==commit and o['issued']<=a['approved']<=now<a['expires']==o['expires'],'approval evidence')
  s=collector(o['dataset']);now=int(time.time());P.need(now<o['expires'],'expired apply');e=P.preflight(s,product,o['dataset'],o['label'],now)
  P.need(e=={k:o[k] for k in ('state_sha256','preimage','argv')},'scope/state drift')
  P.unique(q,ident+'.consumed.json',dict(plan=ident,argv=o['argv'],time=now,state='intent'))
  try:
   snapshot_only(o['argv'],o['dataset'],o['label'])
   after=collector(o['dataset']);d=after['dataset'];name=o['dataset']+'@'+o['label'];guid=d['snapshots'][o['label']]
   P.need(P.valid_guid(guid) and after['snapshot_inventory'].get(name)==guid,'post snapshot identity missing')
   del d['snapshots'][o['label']];del after['snapshot_inventory'][name]
   P.need(P.preflight(after,product,o['dataset'],o['label'],int(time.time()))==e,'post state/preimage drift')
  except BaseException:
   P.unique(q,ident+'.result.json',dict(plan=ident,status='ambiguous-do-not-retry-or-delete'));raise
  P.unique(q,ident+'.result.json',dict(plan=ident,status='manual-snapshot-complete',snapshot_guid=guid));print(guid)

def main(argv=None):
 parser=argparse.ArgumentParser(description='Local root only; first manual scratch snapshot adapter. All automatic/admin/restore writes disabled.')
 s=parser.add_subparsers(dest='command',required=True);p=s.add_parser('plan');p.add_argument('dataset');p.add_argument('label')
 for command in ('approve','apply'):p=s.add_parser(command);p.add_argument('plan')
 args=parser.parse_args(argv);return run_dispatch(HERE.name,args)
if __name__=='__main__':
 try: main()
 except (ValueError,OSError,subprocess.SubprocessError) as e: print('BLOCK: '+str(e),file=sys.stderr);raise SystemExit(1)
