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
def entry_hashes(products,release_ids):
 mapping={'manager':'pve-zfs-manager','replication':'pve-zfs-replication-manager'}
 need(type(products) is list and products and len(products)==len(set(products)) and set(products)<=set(mapping),'exact GUI products')
 need(type(release_ids) is dict and set(release_ids)=={mapping[x] for x in products},'exact peer release identities')
 out={}
 for product in products:
  package=mapping[product];r=release_ids[package]
  need(P.exact(r,('commit','capability_sha256','entry_sha256')) and type(r['commit']) is str and len(r['commit'])==40 and P.valid_digest(r['capability_sha256']) and P.valid_digest(r['entry_sha256']),'exact verified release identity')
  path=D.path_root(Path('/usr/lib')/package/'readonly_preview.py');need(G.sha(path.read_bytes())==r['entry_sha256'],'verified read-only entrypoint drift')
  out[product]=r['entry_sha256']
 return out
def regenerate(plan,meta,backups):
 need(P.exact(plan,('scope','pve_version','products','scheduler_changes','entry_hashes','files','release_ids','node')) and plan['scope']=='explicit-readonly-fresh-insertion' and plan['pve_version']=='9.3.1' and plan['scheduler_changes'] is False,'exact GUI plan schema')
 products=plan['products'];need(type(products) is list and products and len(products)==len(set(products)) and set(products)<={'manager','replication'},'exact GUI product selection')
 allow={G.P,G.N}|({G.M} if 'manager' in products else set())|({G.R} if 'replication' in products else set())
 need(type(meta) is dict and set(meta)=={G.P,G.N} and type(plan['files']) is dict and set(plan['files'])==allow,'GUI file allowlist mismatch')
 need(set(backups)=={G.P,G.N} and all(P.exact(meta[k],('mode','sha256')) and meta[k]['mode']==0o644 and meta[k]['sha256']==G.PVE931_CLEAN[k]==G.sha(backups[k]) for k in backups),'exact upstream backup metadata')
 fresh,expected=G.plan_fresh(backups,products,'9.3.1',plan['entry_hashes'])
 need(all(plan[k]==v for k,v in expected.items()),'regenerated exact GUI plan mismatch')
 return fresh
def apply(products,release_ids,confirm=input,*,verify=None):
 node=hostcheck()
 with P.locked(D.shared_lock_dir()):
  need(callable(verify) and verify()==release_ids,'exact own/peer release verifier required');pins=entry_hashes(products,release_ids)
  old={k:file(k) for k in (G.P,G.N)};need(all(stat.S_IMODE((Path('/')/k).lstat().st_mode)==0o644 for k in old),'exact upstream mode required');new,plan=G.plan_fresh(old,products,'9.3.1',pins)
  for path in new:
   if path not in old:need(not os.path.lexists('/'+path),'new GUI module already exists')
  plan=dict(plan,release_ids=release_ids,node=node)
  h=P.digest(plan);need(confirm('Exact explicit read-only GUI plan SHA256 '+h+' : ').strip()==h,'exact GUI opt-in required')
  hostcheck();need(verify()==release_ids and entry_hashes(products,release_ids)==pins,'GUI own/peer release changed during confirmation');need({k:file(k) for k in old}==old and all(stat.S_IMODE((Path('/')/k).lstat().st_mode)==0o644 for k in old),'GUI preimage/mode drift during confirmation')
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
    if k in old:need(file(k)==old[k] and stat.S_IMODE((Path('/')/k).lstat().st_mode)==0o644,'hook bytes/mode changed before write')
    else:need(not os.path.lexists('/'+k),'new hook collision')
    atomic(k,v,meta[k]['mode'] if k in meta else 0o644);changed.append(k)
   restart_verify(node,products)
   for k,v in new.items():need(file(k)==v and stat.S_IMODE((Path('/')/k).lstat().st_mode)==0o644,'hook bytes/mode changed after activation')
  except BaseException:
   for k in reversed(changed):
    need(file(k)==new[k],'intervening GUI hook drift; manual recovery required')
    if k in old:atomic(k,old[k],meta[k]['mode'])
    else:os.unlink('/'+k)
   P.unique(d,'result.json',dict(plan=h,status='failed-restored-exact-preimage'))
   restart_verify(node,[]) # original PVE services only
   raise
  P.unique(d,'result.json',dict(plan=h,status='read-only-gui-active',files=plan['files'],products=products));return dict(plan=h,status='read-only-gui-active',products=products)
def revert(plan_id,release_ids,confirm=input,*,verify=None):
 need(P.valid_digest(plan_id),'GUI plan identity');node=hostcheck()
 with P.locked(D.shared_lock_dir()):
  d=D.path_root(ROOT/'gui'/plan_id,directory=True);plan=P.read(d,'intent.json');result=P.read(d,'result.json');meta=P.read(d,'preimage.json')
  need(P.exact(result,('plan','status','files','products')) and P.digest(plan)==plan_id and result['status']=='read-only-gui-active' and result['plan']==plan_id and P.exact(plan,('scope','pve_version','products','scheduler_changes','entry_hashes','files','release_ids','node')) and plan['node']==node and plan['release_ids']==release_ids and result['files']==plan['files'] and result['products']==plan['products'],'exact GUI activation receipt')
  products=plan['products'];need(callable(verify) and verify()==release_ids and entry_hashes(products,release_ids)==plan['entry_hashes'],'exact GUI release identities')
  allow={G.P,G.N}|({G.M} if 'manager' in products else set())|({G.R} if 'replication' in products else set())
  need(type(meta) is dict and set(meta)=={G.P,G.N} and type(plan['files']) is dict and set(plan['files'])==allow,'GUI file allowlist mismatch')
  old={}
  for k in (G.P,G.N):
   p=D.path_root(d/(P.digest(k)+'.preimage'));old[k]=p.read_bytes()
  expected=regenerate(plan,meta,old)
  current={k:file(k) for k in expected};need(current==expected and all(stat.S_IMODE((Path('/')/k).lstat().st_mode)==0o644 for k in expected),'GUI postimage drift; do not overwrite')
  h=P.digest(dict(purpose='explicit-readonly-gui-revert',plan=plan_id,postimages={k:G.sha(v) for k,v in current.items()}))
  need(confirm('Exact GUI revert plan SHA256 '+h+' : ').strip()==h,'exact GUI rollback confirmation')
  hostcheck();need(verify()==release_ids and entry_hashes(products,release_ids)==plan['entry_hashes'],'GUI release identity changed during confirmation');need({k:file(k) for k in current}==current and all(stat.S_IMODE((Path('/')/k).lstat().st_mode)==0o644 for k in current),'GUI postimage/mode drift after confirmation');P.unique(d,'revert.intent.json',dict(plan=plan_id,confirmation=h))
  changed=[]
  try:
   for k,v in current.items():
    need(file(k)==v and stat.S_IMODE((Path('/')/k).lstat().st_mode)==0o644,'intervening hook bytes/mode change')
    if k in old:atomic(k,old[k],meta[k]['mode'])
    else:os.unlink('/'+k)
    changed.append(k)
   restart_verify(node,[])
   need({k:file(k) for k in old}==old and all(stat.S_IMODE((Path('/')/k).lstat().st_mode)==0o644 for k in old) and all(not os.path.lexists('/'+k) for k in expected if k not in old),'exact upstream restore postimage/mode mismatch')
  except BaseException:
   for k in reversed(changed):
    if k in old:need(file(k)==old[k],'intervening rollback hook drift')
    else:need(not os.path.lexists('/'+k),'intervening rollback module drift')
    atomic(k,current[k],meta[k]['mode'] if k in meta else 0o644)
   restart_verify(node,plan['products']);raise
  P.unique(d,'revert.result.json',dict(plan=plan_id,status='exact-gui-preimage-restored'));return dict(plan=plan_id,status='exact-gui-preimage-restored')
