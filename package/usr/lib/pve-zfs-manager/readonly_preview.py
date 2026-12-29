#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Read-only source preview. No PVE patching, service, network or job activation."""
import argparse,json,os,stat,subprocess,sys,time
from pathlib import Path
sys.dont_write_bytecode=True
PRODUCTS=('pve-zfs-manager','pve-zfs-replication-manager')
SOURCE_OFFER=None # NORMAL_SOURCE_OFFER_TEMPLATE
PVE='/usr/bin/pvesh';ZFS='/usr/sbin/zfs'
PVE_INVENTORY=[PVE,'get','/cluster/resources','--type','vm','--output-format','json']
ZFS_INVENTORY=[ZFS,'list','-H','-p','-t','filesystem,volume','-o','name,guid,used']
def require(ok,message):
 if not ok:raise ValueError(message)
def bounded_read(argv):
 require(argv in (PVE_INVENTORY,ZFS_INVENTORY),'readonly allowlist')
 r=subprocess.run(argv,capture_output=True,text=True,timeout=25,check=True,env={'PATH':'/usr/bin:/usr/sbin','LC_ALL':'C'})
 require(len(r.stdout.encode())<8*1024*1024,'readonly output limit')
 return r.stdout

RETENTION_FILES={'frequent':'/etc/cron.d/zfs-auto-snapshot','hourly':'/etc/cron.hourly/zfs-auto-snapshot','daily':'/etc/cron.daily/zfs-auto-snapshot','weekly':'/etc/cron.weekly/zfs-auto-snapshot','monthly':'/etc/cron.monthly/zfs-auto-snapshot','yearly':'/etc/cron.d/pve-zfs-manager-yearly'}

def probe_availability(device=Path('/dev/zfs'),runner=subprocess.run,module=Path('/sys/module/zfs')):
 """Never modprobe or activate ZFS. Distinguish genuinely empty from unavailable."""
 try:valid=stat.S_ISCHR(device.lstat().st_mode) and not device.is_symlink()
 except FileNotFoundError:valid=False
 except OSError:return {'status':'unavailable','reason':'zfs-device-check-failed'}
 if not valid:return {'status':'unavailable','reason':'zfs-device-unavailable'}
 if not module.is_dir():return {'status':'unavailable','reason':'zfs-kernel-module-unavailable'}
 try:r=runner(['/usr/sbin/zpool','list','-H','-o','name'],capture_output=True,text=True,timeout=15,check=False,env={'PATH':'/usr/bin:/usr/sbin','LC_ALL':'C'})
 except (OSError,subprocess.SubprocessError):return {'status':'unavailable','reason':'pool-query-failed'}
 if (r.returncode==0 and not r.stdout.strip()) or (r.returncode in (0,1) and not r.stdout.strip() and r.stderr.strip()=='no pools available'):return {'status':'no-pools','reason':'no-imported-pools'}
 if r.returncode or not r.stdout.strip() or len(r.stdout)>65536:return {'status':'unavailable','reason':'pool-query-failed'}
 return {'status':'available','reason':None}

def retention_facts(paths=RETENTION_FILES,reader=None):
 if reader is None:
  from zfsm_capacity import read_retention_file as reader
 out=[]
 for label,filename in paths.items():
  p=Path(filename)
  if not p.exists() and not p.is_symlink():out.append({'label':label,'status':'not-configured','keep':None,'configured':False});continue
  if p.is_symlink() or not p.is_file():out.append({'label':label,'status':'unavailable','keep':None,'configured':None});continue
  try:keep=reader(label,p)
  except (OSError,ValueError):keep=None
  ok=type(keep) is int and 0<=keep<=9999
  out.append({'label':label,'status':'configured' if ok else 'unavailable','keep':keep if ok else None,'configured':True if ok else None})
 return out

def manager_report(probe=probe_availability,retention=retention_facts,*,offset=0,limit=10,expected=None):
 from zfsm_capacity import collect_report,AuditError
 deadline=time.monotonic()+26;available=probe();facts=retention();base={'product':PRODUCTS[0],'mode':'read-only-source-preview','actions_performed':False,'retention_verified':all(r['configured'] is True for r in facts),'retention':facts,'availability':available}
 if available['status']!='available':return dict(base,capacity=None,total_snapshots=0 if available['status']=='no-pools' else None)
 # Use exactly the already observed configured/disabled/unknown policy. No
 # second cron read and no false null policy in the nested capacity report.
 policy={r['label']:r['keep'] if r['configured'] is True else None for r in facts}
 try:
  remain=deadline-time.monotonic()
  if remain<=0:raise ValueError('capacity report expired')
  out=collect_report(policy=policy,offset=offset,limit=limit,expected=expected,timeout=min(25,remain))
 except (AuditError,OSError,subprocess.SubprocessError,ValueError) as e:return dict(base,availability={'status':'unavailable','reason':getattr(e,'reason','snapshot-query-failed')},capacity=None,total_snapshots=None)
 require(out.get('actions_performed') is False,'unexpected action')
 return dict(base,capacity=out,total_snapshots=out['total_snapshots'])
def manager_snapshot_page(probe=probe_availability,*,offset=0,limit=100,expected=None,prefix=None):
 from zfsm_capacity import collect_snapshot_page,page_args,AuditError
 page_args(offset,limit,expected,prefix);deadline=time.monotonic()+26;available=probe();base={'product':PRODUCTS[0],'mode':'read-only-source-preview','actions_performed':False,'availability':available,'snapshot_page':None}
 if available['status']!='available':return dict(base,total_snapshots=0 if available['status']=='no-pools' else None)
 try:
  remain=deadline-time.monotonic()
  if remain<=0:raise ValueError('snapshot report expired')
  page=collect_snapshot_page(offset=offset,limit=limit,expected=expected,prefix=prefix,timeout=min(25,remain))
 except (AuditError,OSError,subprocess.SubprocessError,ValueError) as e:return dict(base,availability={'status':'unavailable','reason':getattr(e,'reason','snapshot-query-failed')},total_snapshots=None)
 require(page['actions_performed'] is False,'unexpected action');return dict(base,snapshot_page=page,total_snapshots=page['total_snapshots'])

def mr_report(run=bounded_read,probe=probe_availability):
 from inventory import discover_guests
 available=probe();base={'product':PRODUCTS[1],'mode':'read-only-source-preview','actions_performed':False,'availability':available,'replication_or_restore_enabled':False}
 if available['status']!='available':return dict(base,datasets=0 if available['status']=='no-pools' else None,guests=None,eligible=None,classified_errors=[])
 try:rows=run(ZFS_INVENTORY).splitlines()
 except (OSError,subprocess.SubprocessError,ValueError):return dict(base,availability={'status':'unavailable','reason':'dataset-query-failed'},datasets=None,guests=None,eligible=None,classified_errors=[])
 require(len(rows)<=50000,'inventory limit')
 ds={}
 for row in rows:
  n,g,u=row.split('\t');require(n not in ds and g.isdecimal() and u.isdecimal(),'invalid dataset record')
  ds[n]={'guid':g,'used':int(u)}
 def guarded(cmd):
  require(cmd==PVE_INVENTORY,'guest inventory allowlist');return run(cmd)
 guests,errors=discover_guests(ds,guarded)
 return dict(base,datasets=len(ds),guests=len(guests),eligible=sum(g['eligible'] for g in guests),classified_errors=errors)
def main(product,argv=None):
 require(product in PRODUCTS,'unknown product')
 parser=argparse.ArgumentParser(description='Read-only source preview; no scheduler, replication, restore or snapshot mutations')
 parser.add_argument('command', choices=['source-offer','capacity','snapshots'] if product==PRODUCTS[0] else ['source-offer','inventory'])
 parser.add_argument('--offset',type=int,default=0);parser.add_argument('--limit',type=int);parser.add_argument('--expected-sha256');parser.add_argument('--dataset-prefix')
 args=parser.parse_args(argv)
 if args.command in ('source-offer','inventory'):require(args.offset==0 and args.limit is None and args.expected_sha256 is None and args.dataset_prefix is None,'page arguments not admitted for this command')
 if args.command=='source-offer':out=SOURCE_OFFER if SOURCE_OFFER is not None else {'product':product,'status':'review-only','public_release':False}
 else:
  if os.geteuid()!=0:raise ValueError('local root required for host inventory; no privilege escalation')
  if args.command=='capacity':
   require(args.dataset_prefix is None,'dataset prefix only for snapshots');out=manager_report(offset=args.offset,limit=10 if args.limit is None else args.limit,expected=args.expected_sha256)
  elif args.command=='snapshots':out=manager_snapshot_page(offset=args.offset,limit=100 if args.limit is None else args.limit,expected=args.expected_sha256,prefix=args.dataset_prefix)
  else:out=mr_report()
 print(json.dumps(out,sort_keys=True,ensure_ascii=False));return 0
if __name__=='__main__':
 try:
  root=Path(__file__).resolve().parent
  sys.path.insert(0,str(root))
  raise SystemExit(main(root.name))
 except (ValueError,OSError,subprocess.SubprocessError) as e:
  print('BLOCK: '+str(e),file=sys.stderr);raise SystemExit(1)
