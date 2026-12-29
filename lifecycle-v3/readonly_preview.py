#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Read-only source preview. No PVE patching, service, network or job activation."""
import argparse,json,os,subprocess,sys
from pathlib import Path
sys.dont_write_bytecode=True
PRODUCTS=('pve-zfs-manager','pve-zfs-replication-manager')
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

def manager_report():
 from zfsm_capacity import collect_report
 out=collect_report(cron_files={})
 require(out.get('actions_performed') is False,'unexpected action')
 return {'product':PRODUCTS[0],'mode':'read-only-source-preview','actions_performed':False,'retention_verified':False,
         'capacity':out}
def mr_report(run=bounded_read):
 from inventory import discover_guests
 rows=run(ZFS_INVENTORY).splitlines(); require(len(rows)<=50000,'inventory limit')
 ds={}
 for row in rows:
  n,g,u=row.split('\t');require(n not in ds and g.isdecimal() and u.isdecimal(),'invalid dataset record')
  ds[n]={'guid':g,'used':int(u)}
 def guarded(cmd):
  require(cmd==PVE_INVENTORY,'guest inventory allowlist');return run(cmd)
 guests,errors=discover_guests(ds,guarded)
 return {'product':PRODUCTS[1],'mode':'read-only-source-preview','actions_performed':False,
         'datasets':len(ds),'guests':len(guests),'eligible':sum(g['eligible'] for g in guests),
         'classified_errors':errors,'replication_or_restore_enabled':False}
def main(product,argv=None):
 require(product in PRODUCTS,'unknown product')
 parser=argparse.ArgumentParser(description='Read-only source preview; no scheduler, replication, restore or snapshot mutations')
 parser.add_argument('command', choices=['source-offer','capacity' if product==PRODUCTS[0] else 'inventory'])
 args=parser.parse_args(argv)
 if args.command=='source-offer':out={'product':product,'status':'review-only','public_release':False}
 else:
  if os.geteuid()!=0:raise ValueError('local root required for host inventory; no privilege escalation')
  out=manager_report() if product==PRODUCTS[0] else mr_report()
 print(json.dumps(out,sort_keys=True,ensure_ascii=False));return 0
if __name__=='__main__':
 try:
  root=Path(__file__).resolve().parent
  sys.path.insert(0,str(root))
  raise SystemExit(main(root.name))
 except (ValueError,OSError,subprocess.SubprocessError) as e:
  print('BLOCK: '+str(e),file=sys.stderr);raise SystemExit(1)
