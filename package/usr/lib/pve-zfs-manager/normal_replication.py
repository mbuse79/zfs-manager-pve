#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Private first normal full-send replication adapter. Local standalone only.
New tagged scratch target only; no -F, recursive, incremental, remote send,
destructive overwrite, prune, timer, restore, or legacy HTTP activation.
"""
import argparse,hashlib,hmac,json,os,re,subprocess,sys,time
from pathlib import Path
sys.dont_write_bytecode=True
HERE=Path(__file__).resolve().parent;sys.path.insert(0,str(HERE))
import normal_dispatch as D, normal_policy as P
PRODUCT='pve-zfs-replication-manager';MAX_BYTES=64*1024*1024;PROBE_LABEL='bumavory-manual-repl-probe'
ZFS=D.ZFS

def require_scope(source,label,target):
 P.need(type(source) is str and type(target) is str and D.SCOPE.fullmatch(source) and D.SCOPE.fullmatch(target) and source!=target and source.split('/')[0]==target.split('/')[0],'two unique explicit scratch names in one pool')
 P.need(P.token(label,P.LABEL) and label!=PROBE_LABEL,'explicit source snapshot')

def native_datasets(run=D.read_cmd):
 pairs=D.rows(run([ZFS,'list','-H','-t','filesystem,volume','-o','name,guid']),2);out=dict(pairs)
 P.need(len(out)==len(pairs) and all(P.valid_guid(g) for g in out.values()),'dataset inventory')
 return out

def send_estimate(source,label):
 require_scope(source,label,source.split('/')[0]+'/bumavory-manual-estimate-target')
 r=subprocess.run([ZFS,'send','-nP',source+'@'+label],capture_output=True,text=True,timeout=20,check=True,env=D.ENV)
 # OpenZFS machine-readable estimate prints `full\t<snapshot>\t<size>` and `size\t<size>`; fail if unrecognized.
 lines=(r.stdout+'\n'+r.stderr).splitlines();sizes=[];full=[]
 for row in lines:
  if not row.strip():continue
  f=row.split('\t')
  if len(f)==2 and f[0]=='size' and f[1].isdecimal():sizes.append(int(f[1]))
  elif len(f)==3 and f[0]=='full' and f[1]==source+'@'+label and f[2].isdecimal():full.append(int(f[2]))
  else:raise ValueError('unrecognized ZFS send estimate')
 P.need(len(sizes)==1 and len(full)==1 and sizes[0]==full[0] and 0<sizes[0]<=MAX_BYTES,'bounded exact full-send estimate')
 return sizes[0]

def proposed(source,label,target,collect=D.collector,datasets=native_datasets,estimate=send_estimate,storage=D.native_storage_scope):
 require_scope(source,label,target);storage_hash=storage(source,target);P.need(P.valid_digest(storage_hash),'storage binding missing');s=collect(source);now=int(time.time());guard=P.preflight(s,PRODUCT,source,PROBE_LABEL,now)
 d=datasets();P.need(source in d and d[source]==s['dataset']['guid'] and target not in d and not any(k.startswith(target+'/') for k in d),'target absent or source dataset binding wrong')
 P.need(not any(k.startswith(target+'@') or k.startswith(target+'/') for k in s['snapshot_inventory']),'target snapshot/child exists')
 g=s['dataset']['snapshots'].get(label);P.need(P.valid_guid(g) and s['snapshot_inventory'].get(source+'@'+label)==g,'source lineage missing')
 size=estimate(source,label);P.need(type(size) is int and 0<size<=MAX_BYTES,'invalid size')
 # Exact property constraints use receiver arguments below. Never overwrite an existing dataset.
 P.need(datasets()==d and storage(source,target)==storage_hash,'dataset/storage identity raced')
 return {'guard':guard,'source_guid':d[source],'pool_guid':s['dataset']['pool_guid'],'snapshot_guid':g,'datasets_sha256':P.digest(d),'target_absent':True,'estimate':size,'storage_scope_sha256':storage_hash}

def argv_for(source,label,target,dry):
 require_scope(source,label,target);P.need(type(dry) is bool,'operation mode')
 send=[ZFS,'send',source+'@'+label]
 recv=[ZFS,'receive','-u']+(['-n','-v'] if dry else [])+['-o','canmount=off','-o','mountpoint=none','-o','refquota='+str(MAX_BYTES),'-o','com.sun:auto-snapshot=false','-o','org.bumavory:manual-managed=on',target]
 return send,recv

def stream(source,label,target,dry,estimate):
 """Fixed local kernel commands; bounded stream through Python, no shell or file staging.
 On any error terminate processes; do not retry or remove possible partial target.
 """
 P.need(type(estimate) is int and 0<estimate<=MAX_BYTES,'verified estimate required');send,recv=argv_for(source,label,target,dry)
 import tempfile,selectors
 # Bounded exact bytes; no uncontrolled pipe waiting; child stderr to private tmpfs files.
 with tempfile.TemporaryFile(dir='/run') as se,tempfile.TemporaryFile(dir='/run') as re:
  a=subprocess.Popen(send,stdout=subprocess.PIPE,stderr=se,env=D.ENV,close_fds=True)
  b=None;total=0;h=hashlib.sha256();deadline=time.monotonic()+60
  try:
   b=subprocess.Popen(recv,stdin=subprocess.PIPE,stdout=re,stderr=re,env=D.ENV,close_fds=True)
   os.set_blocking(a.stdout.fileno(),False);os.set_blocking(b.stdin.fileno(),False)
   while True:
    with selectors.DefaultSelector() as sel:
     sel.register(a.stdout,selectors.EVENT_READ);P.need(sel.select(max(0,deadline-time.monotonic())),'send timeout')
    chunk=os.read(a.stdout.fileno(),65536)
    if not chunk:break
    total+=len(chunk);P.need(total<=MAX_BYTES and total<=estimate+1024*1024,'actual full-send exceeds bounded estimate');h.update(chunk)
    off=0
    while off<len(chunk):
     with selectors.DefaultSelector() as sel:
      sel.register(b.stdin,selectors.EVENT_WRITE);P.need(sel.select(max(0,deadline-time.monotonic())),'receive timeout')
     n=os.write(b.stdin.fileno(),chunk[off:]);P.need(n>0,'receive pipe closed');off+=n
   b.stdin.close();a.stdout.close();P.need(a.wait(timeout=max(0.1,deadline-time.monotonic()))==0,'send failed');P.need(b.wait(timeout=max(0.1,deadline-time.monotonic()))==0,'receive failed')
   P.need(total>0,'empty stream');return {'bytes':total,'stream_sha256':h.hexdigest(),'dry_run':dry}
  finally:
   for child in (a,b):
    if child is None:continue
    if child.poll() is None:child.kill();child.wait(timeout=5)
   if a.stdout and not a.stdout.closed:a.stdout.close()
   if b is not None and b.stdin and not b.stdin.closed:b.stdin.close()

def verify_post(before,after,source,target,label,before_ds,after_ds):
 P.need(target in after_ds and target not in before_ds and P.valid_guid(after_ds[target]) and after_ds[target] not in before_ds.values(),'received dataset identity')
 restored=dict(after_ds);del restored[target];P.need(restored==before_ds,'other dataset identities changed')
 name=target+'@'+label;src=source+'@'+label;P.need(after['snapshot_inventory'].get(name)==before['snapshot_inventory'].get(src) and P.valid_guid(after['snapshot_inventory'].get(name)),'received snapshot GUID mismatch')
 reduced=json.loads(P.canonical(after));del reduced['snapshot_inventory'][name]
 a=P.preflight(before,PRODUCT,source,PROBE_LABEL,int(time.time()));b=P.preflight(reduced,PRODUCT,source,PROBE_LABEL,int(time.time()));P.need(a==b,'other snapshot/preflight state changed')
 return {'target_guid':after_ds[target],'snapshot_guid':after['snapshot_inventory'][name]}

def native_target_scope(dataset):
 return D.scoped(dataset,D.read_cmd)

def _transaction(args,commit,q,collect=D.collector,datasets=native_datasets,estimate=send_estimate,kernel=stream,confirm=input,target_scope=native_target_scope,storage=D.native_storage_scope):
 now=int(time.time())
 with P.locked(q):
  if args.command=='plan':
   e=proposed(args.source,args.label,args.target,collect,datasets,estimate,storage);now=int(time.time())
   o=dict(schema=1,purpose='local-root-full-send-new-target',product=PRODUCT,build_id=commit,source=args.source,label=args.label,target=args.target,issued=now,expires=now+P.WINDOW,**e)
   ident=P.digest(o);P.unique(q,ident+'.replication.plan.json',o);print(json.dumps(o,sort_keys=True));print('Plan SHA256:',ident);return
  ident=args.plan;P.need(P.valid_digest(ident),'wrong plan');o=P.read(q,ident+'.replication.plan.json')
  P.need(P.digest(o)==ident and o['purpose']=='local-root-full-send-new-target' and o['product']==PRODUCT and o['build_id']==commit and o['issued']<=now<o['expires'],'expired or mismatched plan')
  P.need(not (q/(ident+'.replication.consumed.json')).exists(),'consumed plan')
  if args.command=='approve':
   P.need(hmac.compare_digest(confirm('Exact plan SHA256 (full send to new local scratch target): ').strip(),ident),'explicit digest authorization')
   now=int(time.time());P.need(now<o['expires'],'approval expired');P.unique(q,ident+'.replication.permit.json',dict(plan=ident,approved=now,expires=o['expires'],build_id=commit));return
  P.need(args.command=='apply','invalid operation')
  a=P.read(q,ident+'.replication.permit.json');P.need(P.exact(a,('plan','approved','expires','build_id')) and a['plan']==ident and a['build_id']==commit and o['issued']<=a['approved']<=now<a['expires']==o['expires'],'approval invalid')
  source,target,label=o['source'],o['target'],o['label'];keys=('guard','source_guid','pool_guid','snapshot_guid','datasets_sha256','target_absent','estimate','storage_scope_sha256')
  e={k:o[k] for k in keys};P.need(proposed(source,label,target,collect,datasets,estimate,storage)==e and int(time.time())<o['expires'],'preflight changed')
  before=collect(source);before_ds=datasets();P.need(P.digest(before_ds)==o['datasets_sha256'],'dataset before drift')
  # Dry-run is exact same stream with receive -n. It may never create target.
  dry=kernel(source,label,target,True,o['estimate']);P.need(proposed(source,label,target,collect,datasets,estimate,storage)==e,'dry-run mutated state')
  P.need(int(time.time())<o['expires'],'plan expired after dry-run')
  P.unique(q,ident+'.replication.consumed.json',dict(plan=ident,time=int(time.time()),source=source,target=target,label=label,dry_run=dry))
  try:
   real=kernel(source,label,target,False,o['estimate']);after=collect(source);after_ds=datasets();receipt=verify_post(before,after,source,target,label,before_ds,after_ds)
   P.need(target_scope(target)==receipt['target_guid'] and storage(source,target)==o['storage_scope_sha256'],'target properties/storage identity mismatch')
   P.need(dry['stream_sha256']==real['stream_sha256'] and dry['bytes']==real['bytes'],'stream changed between dry-run and receive')
  except BaseException:
   P.unique(q,ident+'.replication.result.json',dict(plan=ident,status='ambiguous-do-not-retry-or-delete'));raise
  P.unique(q,ident+'.replication.result.json',dict(plan=ident,status='full-send-complete',dry_run=dry,stream=real,**receipt));print(json.dumps(receipt,sort_keys=True))

def main(argv=None):
 p=argparse.ArgumentParser(description='Local root full send to new exact scratch target only; no automatic jobs, overwrites or prune.')
 s=p.add_subparsers(dest='command',required=True);a=s.add_parser('plan');a.add_argument('source');a.add_argument('label');a.add_argument('target')
 for c in ('approve','apply'):a=s.add_parser(c);a.add_argument('plan')
 args=p.parse_args(argv);commit=D.require_release(PRODUCT)
 with P.locked(D.shared_lock_dir()):
  q=D.state_dir(PRODUCT);return _transaction(args,commit,q)
if __name__=='__main__':
 try:main()
 except (ValueError,OSError,subprocess.SubprocessError) as e:print('BLOCK:',e,file=sys.stderr);raise SystemExit(1)
