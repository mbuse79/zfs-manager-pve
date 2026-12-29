#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Internal exact local runtime transaction coordinator for next source.
No invocation or activation by default. Public entrypoints must perform independent
release and local administrator admission; all direct kernel writers remain bounded.
"""
import argparse,json,os,time,contextlib
from pathlib import Path
import normal_dispatch as D,normal_policy as P,normal_replication as R,normal_incremental as I,normal_job_policy as J
def incremental_transaction(q,commit,source,target,base,next_label,source_guid,target_guid,base_guid,confirm=input,collect=D.collector,scopecheck=lambda:None,target_scope=R.native_target_scope,shared_locked=False):
 # q is a private root state directory already bound to exact release/admission.
 with (contextlib.nullcontext() if shared_locked else P.locked(D.shared_lock_dir())),P.locked(q):
  scopecheck();e=I.proposed(source,target,base,next_label,source_guid,target_guid,base_guid,collect=collect,target_scope=target_scope)
  now=int(time.time());plan=dict(purpose='local-owned-incremental-v1',build_id=commit,source=source,target=target,base=base,next=next_label,issued=now,expires=now+P.WINDOW,preimage=e)
  h=P.digest(plan);P.unique(q,h+'.incremental.plan.json',plan)
  P.need(confirm('Exact incremental plan SHA256 '+h+' : ').strip()==h,'explicit exact local authorization')
  scopecheck();P.need(int(time.time())<plan['expires'] and I.proposed(source,target,base,next_label,source_guid,target_guid,base_guid,collect=collect,target_scope=target_scope)==e,'incremental preimage drift')
  dry=I.stream(source,target,base,next_label,True,e['estimate'])
  scopecheck();P.need(int(time.time())<plan['expires'] and I.proposed(source,target,base,next_label,source_guid,target_guid,base_guid,collect=collect,target_scope=target_scope)==e,'dry run mutated state or expired')
  P.unique(q,h+'.incremental.consumed.json',dict(plan=h,dry=dry,issued=int(time.time())))
  try:
   real=I.stream(source,target,base,next_label,False,e['estimate']);P.need(real['bytes']==dry['bytes'] and real['stream_sha256']==dry['stream_sha256'],'incremental stream changed')
   after=collect(source);ds=R.native_datasets();P.need(target_scope(target)==target_guid,'target scope changed');scopecheck()
   post=I.verify_post(e,after,source,target,base,next_label,ds,D.native_storage_scope(source,target))
  except BaseException:
   P.unique(q,h+'.incremental.result.json',dict(plan=h,status='ambiguous-do-not-retry-or-delete'));raise
  receipt=dict(plan=h,status='same-lineage-incremental-complete',dry=dry,stream=real,**post);P.unique(q,h+'.incremental.result.json',receipt);return receipt
def verify_owned(owned):
 J.owns(owned);name=owned['dataset'];g=D.scoped(name,D.read_cmd);P.need(g==owned['guid'],'owned dataset GUID changed')
 raw=D.rows(D.read_cmd([D.ZFS,'get','-H','-p','-o','property,value,source','guid,refquota',name]),3);facts={k:(v,s) for k,v,s in raw}
 P.need(facts.get('guid',(None,None))[0]==owned['guid'] and facts.get('refquota')==(str(owned['quota_bytes']),'local'),'owned exact quota/GUID changed')
 state=D.collector(name);P.need(state['dataset']['guid']==owned['guid'] and state['dataset']['pool_guid']==owned['pool_guid'],'owned pool/GUID changed');return state
def retention_plan(job,records,common_guids):
 owned=job['source'];state=verify_owned(owned);name=owned['dataset'];snapshots=state['dataset']['snapshots'];held=set();cloned=set()
 # Native liveness of holds and clone properties is checked for each positive owned candidate.
 for row in records:
  J.snapshot_record(row,owned);snap=name+'@'+row['label'];P.need(snapshots.get(row['label'])==row['snapshot_guid'],'owned record no longer matches')
  h=D.read_cmd([D.ZFS,'get','-H','-p','-o','value','userrefs',snap]).strip()
  c=D.read_cmd([D.ZFS,'get','-H','-o','value','clones',snap]).strip()
  P.need(h.isdecimal(),'unknown hold count')
  if int(h):held.add(row['snapshot_guid'])
  if c!='-':cloned.add(row['snapshot_guid'])
 if job['mode']=='local-snapshot-incremental':
  target=job['target'];t=verify_owned(target);D.native_storage_scope(name,target['dataset'])
  native=set(snapshots.values())&set(t['dataset']['snapshots'].values());P.need(set(common_guids)<=native,'verified common lineage not present live')
 q=J.retention(job,records,snapshots,set(common_guids),held,cloned)
 P.need(all(x['argv']==[D.ZFS,'destroy',name+'@'+x['label']] for x in q),'retention exact nonrecursive command')
 return dict(job_sha256=J.digest(job),owned=owned,actions=q,source_inventory_sha256=P.digest(state['snapshot_inventory']),source_guard_sha256=P.digest(P.preflight(state,'pve-zfs-manager',name,'bumavory-manual-retention-probe',int(time.time()))))
def restore_plan(owned,record,preimage_sha,confirmation_sha):
 state=verify_owned(owned);name=owned['dataset']
 rows=D.rows(D.read_cmd([D.ZFS,'list','-H','-p','-t','snapshot','-o','name,guid,createtxg','-s','createtxg','-r',name]),3)
 P.need(rows and all(n.startswith(name+'@') and P.valid_guid(g) and t.isdecimal() for n,g,t in rows),'exact native latest inventory')
 snap=name+'@'+record['label'];h=D.read_cmd([D.ZFS,'get','-H','-p','-o','value','userrefs',snap]).strip();c=D.read_cmd([D.ZFS,'get','-H','-o','value','clones',snap]).strip()
 P.need(h.isdecimal(),'unknown hold count')
 result=J.restore(owned,record,[(n.split('@',1)[1],g) for n,g,_ in rows],{record['snapshot_guid']} if int(h) else set(),{record['snapshot_guid']} if c!='-' else set(),preimage_sha,confirmation_sha)
 P.need(result['argv']==[D.ZFS,'rollback',snap],'exact nonrecursive latest rollback')
 return result
