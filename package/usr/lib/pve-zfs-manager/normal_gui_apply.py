#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Explicit root local read-only fresh GUI activation and exact reversible hooks.
No install-time activation; source entitlement and separately signed release feature
must be checked by the caller before invoking these internal functions.
"""
import json,os,stat,subprocess as sp,tempfile,time
from pathlib import Path
import normal_dispatch as D,normal_policy as P,normal_gui_policy as G
ROOT=Path('/var/lib/bumavory-zfs-normal')
def need(x,m):P.need(x,m)
def safe_dir(p):
 try:p.mkdir(mode=0o700)
 except FileExistsError:pass
 D.path_root(p,directory=True);need(stat.S_IMODE(p.stat().st_mode)==0o700,'unsafe GUI backup directory');return p
def file(path):
 p=Path('/')/path;D.path_root(p);s=p.lstat();need(s.st_uid==0 and s.st_gid==0 and stat.S_ISREG(s.st_mode) and not s.st_mode&0o022 and s.st_nlink==1,'unsafe live hook');return p.read_bytes()
def hostcheck():
 need(os.geteuid()==0 and not Path('/etc/pve/corosync.conf').exists(),'standalone local root only')
 need(D.read_cmd(['/usr/bin/pveversion']).strip().split('/')[1]=='9.3.1','PVE version')
 node=os.uname().nodename.split('.')[0];pmx=json.loads(Path('/etc/pve/.members').read_text());need(pmx.get('nodename')==node and 'cluster' not in pmx,'standalone pmxcfs')
 member=D.jsonlist(D.read_cmd([D.PVE,'get','/cluster/status','--output-format','json']));need(len(member)==1 and member[0].get('name')==node and member[0].get('local')==member[0].get('online')==1 and member[0].get('type')=='node','local member')
 need(D.jsonlist(D.read_cmd([D.PVE,'get','/nodes/'+node+'/tasks','--source','active','--output-format','json']))==[],'active PVE task')
 # GUI service restart must not collide with any locally scheduled storage cycle.
 for line in D.read_cmd([D.SYSTEM,'list-units','--all','--plain','--no-legend','--type=timer,service']).splitlines():
  fields=line.split()
  if fields and fields[0].startswith('bumavory-cycle-'):need(len(fields)>=4 and fields[2] in ('inactive','failed') and fields[3] in ('dead','failed'),'active or unknown local scheduler; stop future jobs before GUI activation')
 jobs=sp.check_output([D.SYSTEM,'list-jobs','--no-legend','--no-pager'],timeout=10,env=D.ENV,text=True);need(not any('bumavory-cycle-' in x for x in jobs.splitlines()),'queued local scheduler')
 for service in ('pvedaemon.service','pveproxy.service','pve-cluster.service'):
  need('ActiveState=active\n' in D.read_cmd([D.SYSTEM,'show','--property=ActiveState','--',service]),'PVE service unavailable '+service)
 return node
def atomic(path,data,mode):
 path=Path('/')/path;D.path_root(path.parent,directory=True)
 fd,tmp=tempfile.mkstemp(prefix='.bumavory-gui-',dir=path.parent)
 try:
  with os.fdopen(fd,'wb') as f:f.write(data);os.fchmod(f.fileno(),mode);f.flush();os.fsync(f.fileno())
  os.replace(tmp,path);d=os.open(path.parent,os.O_DIRECTORY);os.fsync(d);os.close(d)
 finally:
  if os.path.exists(tmp):os.unlink(tmp)
def raw_backup(p,b):
 fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
 with os.fdopen(fd,'wb') as f:f.write(b);f.flush();os.fsync(f.fileno())
def restart_verify(node,products):
 sp.run(['/usr/bin/perl','-T','-c','/usr/share/perl5/PVE/API2/Nodes.pm'],check=True,capture_output=True,timeout=45,env=D.ENV)
 sp.run([D.SYSTEM,'restart','pvedaemon.service','pveproxy.service'],check=True,capture_output=True,timeout=60,env=D.ENV)
 hostcheck()
 for product in products:
  path,expected=('/nodes/'+node+'/zfsmanager-ro/capacity','pve-zfs-manager') if product=='manager' else ('/nodes/'+node+'/zfs-replication/inventory','pve-zfs-replication-manager')
  r=json.loads(sp.check_output([D.PVE,'get',path,'--output-format','json'],timeout=45,env=D.ENV))
  need(r['product']==expected and r['actions_performed'] is False,'read-only route actual response')
def apply(products,release_ids,confirm=input):
 node=hostcheck()
 with P.locked(D.shared_lock_dir()):
  old={k:file(k) for k in (G.P,G.N)};new,plan=G.plan_fresh(old,products,'9.3.1')
  for path in new:
   if path not in old:need(not os.path.lexists('/'+path),'new GUI module already exists')
  plan=dict(plan,release_ids=release_ids,node=node)
  h=P.digest(plan);need(confirm('Exact explicit read-only GUI plan SHA256 '+h+' : ').strip()==h,'exact GUI opt-in required')
  hostcheck();need({k:file(k) for k in old}==old,'GUI preimage drift during confirmation')
  for path in new:
   if path not in old:need(not os.path.lexists('/'+path),'new GUI module collision')
  root=safe_dir(safe_dir(ROOT)/'gui');d=root/h;d.mkdir(mode=0o700);P.unique(d,'intent.json',plan)
  meta={}
  for k,b in old.items():
   mode=stat.S_IMODE((Path('/')/k).lstat().st_mode);raw_backup(d/(P.digest(k)+'.preimage'),b);meta[k]={'mode':mode,'sha256':G.sha(b)}
  P.unique(d,'preimage.json',meta)
  changed=[]
  try:
   for k,v in new.items():
    if k in old:need(file(k)==old[k],'hook changed before write')
    else:need(not os.path.lexists('/'+k),'new hook collision')
    atomic(k,v,meta[k]['mode'] if k in meta else 0o644);changed.append(k)
   restart_verify(node,products)
   for k,v in new.items():need(file(k)==v,'hook changed after activation')
  except BaseException:
   for k in reversed(changed):
    need(file(k)==new[k],'intervening GUI hook drift; manual recovery required')
    if k in old:atomic(k,old[k],meta[k]['mode'])
    else:os.unlink('/'+k)
   P.unique(d,'result.json',dict(plan=h,status='failed-restored-exact-preimage'))
   restart_verify(node,[]) # original PVE services only
   raise
  P.unique(d,'result.json',dict(plan=h,status='read-only-gui-active',files=plan['files'],products=products));return dict(plan=h,status='read-only-gui-active',products=products)
def revert(plan_id,release_ids,confirm=input):
 need(P.valid_digest(plan_id),'GUI plan identity');node=hostcheck()
 with P.locked(D.shared_lock_dir()):
  d=D.path_root(ROOT/'gui'/plan_id,directory=True);plan=P.read(d,'intent.json');result=P.read(d,'result.json');meta=P.read(d,'preimage.json')
  need(P.digest(plan)==plan_id and result['status']=='read-only-gui-active' and result['plan']==plan_id and plan['node']==node and plan['release_ids']==release_ids,'exact GUI activation receipt')
  current={k:file(k) for k in plan['files']};need(all(G.sha(v)==plan['files'][k]['after'] for k,v in current.items()),'GUI postimage drift; do not overwrite')
  old={}
  for k,v in meta.items():
   p=D.path_root(d/(P.digest(k)+'.preimage'));b=p.read_bytes();need(G.sha(b)==v['sha256']==plan['files'][k]['before'],'preimage evidence drift');old[k]=b
  h=P.digest(dict(purpose='explicit-readonly-gui-revert',plan=plan_id,postimages={k:G.sha(v) for k,v in current.items()}))
  need(confirm('Exact GUI revert plan SHA256 '+h+' : ').strip()==h,'exact GUI rollback confirmation')
  hostcheck();need({k:file(k) for k in current}==current,'GUI postimage drift after confirmation');P.unique(d,'revert.intent.json',dict(plan=plan_id,confirmation=h))
  changed=[]
  try:
   for k,v in current.items():
    need(file(k)==v,'intervening hook change')
    if k in old:atomic(k,old[k],meta[k]['mode'])
    else:os.unlink('/'+k)
    changed.append(k)
   restart_verify(node,[])
  except BaseException:
   for k in reversed(changed):
    if k in old:need(file(k)==old[k],'intervening rollback hook drift')
    else:need(not os.path.lexists('/'+k),'intervening rollback module drift')
    atomic(k,current[k],meta[k]['mode'] if k in meta else 0o644)
   restart_verify(node,plan['products']);raise
  P.unique(d,'revert.result.json',dict(plan=plan_id,status='exact-gui-preimage-restored'));return dict(plan=plan_id,status='exact-gui-preimage-restored')
