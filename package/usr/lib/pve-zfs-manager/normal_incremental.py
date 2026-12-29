#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Generalized private next-source same-lineage incremental adapter.
Internal use after independent, signed local capability and administrator plan;
not an executable public entrypoint. No force, remote target, prune or overwrite.
"""
import json,subprocess as sp,time,tempfile,selectors,hashlib,os
import normal_dispatch as D,normal_replication as R,normal_policy as P
ZFS=D.ZFS;MAX=R.MAX_BYTES;PRODUCT=R.PRODUCT;PROBE='bumavory-manual-incremental-probe'
def scope(source,target,base,next_label):
 R.require_scope(source,next_label,target);P.need(P.token(base,P.LABEL) and base!=next_label and base!=PROBE and next_label!=PROBE,'explicit distinct lineage labels')
def parse_estimate(stdout,stderr,source,base,next_label):
 lines=[x.split('\t') for x in (stdout+'\n'+stderr).splitlines() if x.strip()]
 inc=[x for x in lines if len(x)==4 and x[0]=='incremental' and x[1] in (source+'@'+base,base) and x[2]==source+'@'+next_label and x[3].isdecimal()]
 size=[int(x[1]) for x in lines if len(x)==2 and x[0]=='size' and x[1].isdecimal()]
 P.need(len(lines)==2 and len(inc)==len(size)==1 and int(inc[0][3])==size[0] and 0<size[0]<=MAX,'unknown/bounded incremental estimate')
 return size[0]
def estimate(source,target,base,next_label):
 scope(source,target,base,next_label);r=sp.run([ZFS,'send','-nP','-i',source+'@'+base,source+'@'+next_label],capture_output=True,timeout=20,check=True,env=D.ENV,text=True);return parse_estimate(r.stdout,r.stderr,source,base,next_label)
def argv_for(source,target,base,next_label,dry):
 scope(source,target,base,next_label);P.need(type(dry) is bool,'operation mode')
 return [ZFS,'send','-i',source+'@'+base,source+'@'+next_label],[ZFS,'receive','-u']+(['-n','-v'] if dry else [])+[target]
def proposed(source,target,base,next_label,source_guid,target_guid,base_guid,collect=D.collector,datasets=R.native_datasets,storage=D.native_storage_scope,target_scope=R.native_target_scope,run=D.read_cmd,est=estimate):
 scope(source,target,base,next_label);P.need(all(P.valid_guid(g) for g in (source_guid,target_guid,base_guid)) and source_guid!=target_guid,'explicit exact lineage authority')
 sh=storage(source,target);P.need(P.valid_digest(sh),'storage binding');s=collect(source);guard=P.preflight(s,PRODUCT,source,PROBE,int(time.time()))
 d=datasets();P.need(d.get(source)==source_guid==s['dataset']['guid'] and d.get(target)==target_guid==target_scope(target),'owned dataset identity mismatch')
 snaps=s['snapshot_inventory'];src=source+'@'+base;dst=target+'@'+base;new=source+'@'+next_label
 P.need(snaps.get(src)==snaps.get(dst)==base_guid and P.valid_guid(snaps.get(new)) and target+'@'+next_label not in snaps,'common base or new source snapshot missing')
 # Exact latest target and source snapshots are determined by native creation TXGs, not names or display order.
 for ds,label in ((source,next_label),(target,base)):
  rows=D.rows(run([ZFS,'list','-H','-p','-t','snapshot','-o','name,guid,createtxg','-s','createtxg','-r',ds]),3)
  P.need(rows and all(n.startswith(ds+'@') and P.valid_guid(g) and t.isdecimal() for n,g,t in rows) and rows[-1][:2]==[ds+'@'+label,snaps[ds+'@'+label]],'latest exact snapshot mismatch')
 P.need(run([ZFS,'get','-H','-p','-o','value','written@'+base,target]).strip()=='0','target modified since common base')
 size=est(source,target,base,next_label);P.need(type(size) is int and 0<size<=MAX,'bounded incremental estimate')
 P.need(datasets()==d and storage(source,target)==sh and target_scope(target)==target_guid,'preimage raced')
 return dict(guard=guard,source_guid=source_guid,target_guid=target_guid,base_guid=base_guid,new_guid=snaps[new],all_snapshot_sha=P.digest(snaps),all_dataset_sha=P.digest(d),storage_scope_sha256=sh,estimate=size)
def verify_post(before,after,source,target,base,next_label,after_ds,scope_hash):
 scope(source,target,base,next_label);name=target+'@'+next_label
 P.need(after['snapshot_inventory'].get(name)==before['new_guid']==after['snapshot_inventory'].get(source+'@'+next_label) and after_ds.get(target)==before['target_guid'],'received target identity mismatch')
 P.need(after['snapshot_inventory'].get(target+'@'+base)==before['base_guid'] and P.digest(after_ds)==before['all_dataset_sha'] and scope_hash==before['storage_scope_sha256'],'lineage or dataset drift')
 reduced=json.loads(P.canonical(after));reduced['snapshot_inventory'].pop(name)
 P.need(P.digest(reduced['snapshot_inventory'])==before['all_snapshot_sha'] and P.preflight(reduced,PRODUCT,source,PROBE,int(time.time()))==before['guard'],'post native guard drift')
 return dict(source_snapshot_guid=before['new_guid'],target_snapshot_guid=before['new_guid'],target_guid=before['target_guid'])

def stream(source,target,base,next_label,dry,estimate):
 # Strict same-lineage stream, never -F/-R/recursive or property overrides.
 P.need(type(estimate) is int and 0<estimate<=MAX,'bounded verified estimate required')
 send,receive=argv_for(source,target,base,next_label,dry)
 with tempfile.TemporaryFile(dir='/run') as se,tempfile.TemporaryFile(dir='/run') as re:
  a=sp.Popen(send,stdout=sp.PIPE,stderr=se,env=D.ENV,close_fds=True);b=None;total=0;h=hashlib.sha256();deadline=time.monotonic()+60
  try:
   b=sp.Popen(receive,stdin=sp.PIPE,stdout=re,stderr=re,env=D.ENV,close_fds=True)
   os.set_blocking(a.stdout.fileno(),False);os.set_blocking(b.stdin.fileno(),False)
   while True:
    with selectors.DefaultSelector() as sel:
     sel.register(a.stdout,selectors.EVENT_READ);P.need(sel.select(max(0,deadline-time.monotonic())),'send timeout')
    chunk=os.read(a.stdout.fileno(),65536)
    if not chunk:break
    total+=len(chunk);P.need(total<=MAX and total<=estimate+1024*1024,'actual incremental stream exceeds bound');h.update(chunk)
    off=0
    while off<len(chunk):
     with selectors.DefaultSelector() as sel:
      sel.register(b.stdin,selectors.EVENT_WRITE);P.need(sel.select(max(0,deadline-time.monotonic())),'receive timeout')
     n=os.write(b.stdin.fileno(),chunk[off:]);P.need(n>0,'receive pipe closed');off+=n
   b.stdin.close();a.stdout.close();P.need(a.wait(timeout=max(.1,deadline-time.monotonic()))==0,'incremental send failed');P.need(b.wait(timeout=max(.1,deadline-time.monotonic()))==0,'incremental receive failed')
   P.need(total>0,'empty stream');return dict(bytes=total,stream_sha256=h.hexdigest(),dry_run=dry)
  finally:
   for c in (a,b):
    if c and c.poll() is None:c.kill();c.wait(timeout=5)
   if a.stdout and not a.stdout.closed:a.stdout.close()
   if b and b.stdin and not b.stdin.closed:b.stdin.close()
