#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Explicit, single-snapshot local retention. Common GUIDs and bookmarks are
protected unless an explicit peer has a newer positively owned common base. No scheduler,
recursive destruction, force, adoption, or destructive restore is enabled.
"""
import time, json, subprocess as sp
import normal_dispatch as D, normal_policy as P, normal_replication as R, normal_job_policy as J
PROBE='bumavory-manual-retention-probe'

def native_bookmarks(run=D.read_cmd):
 pairs=D.rows(run([D.ZFS,'list','-H','-p','-t','bookmark','-o','name,guid']),2)
 out=dict(pairs);P.need(len(out)==len(pairs) and all(n.count('#')==1 and P.valid_guid(g) for n,g in pairs),'ambiguous bookmark inventory')
 return out

def native_snapshot(name,run=D.read_cmd):
 pairs=D.rows(run([D.ZFS,'get','-H','-p','-o','property,value','guid,createtxg,userrefs,clones,defer_destroy',name]),2)
 f=dict(pairs);P.need(len(f)==len(pairs) and set(f)=={'guid','createtxg','userrefs','clones','defer_destroy'},'exact snapshot properties required')
 P.need(P.valid_guid(f['guid']) and f['createtxg'].isdecimal() and int(f['createtxg'])>0 and f['userrefs'].isdecimal() and f['defer_destroy'] in ('on','off'),'invalid snapshot properties')
 return dict(guid=f['guid'],txg=int(f['createtxg']),users=int(f['userrefs']),clones=f['clones'],deferred=f['defer_destroy']=='on')

def select(row,keep,facts,records,inventory,bookmarks,peers=None):
 J.owns(row);P.need(type(keep) is int and 1<=keep<=96,'explicit keep 1..96')
 name=row['dataset'];local={k.split('@',1)[1]:g for k,g in inventory.items() if k.startswith(name+'@')}
 P.need(set(facts)==set(local) and set(records)<=set(local),'incomplete local facts')
 P.need(all(P.exact(v,('guid','txg','users','clones','deferred')) and v['guid']==local[k] and type(v['txg']) is int and v['txg']>0 and type(v['users']) is int and v['users']>=0 and type(v['clones']) is str and v['clones'] and type(v['deferred']) is bool for k,v in facts.items()),'snapshot facts drift')
 P.need(len({v['txg'] for v in facts.values()})==len(facts),'ambiguous native snapshot order')
 for label,r in records.items():J.snapshot_record(r,row);P.need(r['label']==label and r['snapshot_guid']==local[label],'positive record mismatch')
 # Keep newest N positively owned, plus newest live (even if not owned).
 owned=sorted(records,key=lambda k:facts[k]['txg']);keep_set=set(owned[-keep:]);newest=max(facts,key=lambda k:facts[k]['txg']) if facts else None
 peers={} if peers is None else peers;P.need(type(peers) is dict and len(peers)<=4,'explicit bounded peer inventory')
 shared={g:{n for n,v in inventory.items() if v==g and not n.startswith(name+'@')} for g in local.values()};bookmark_guids=set(bookmarks.values())
 # A shared historical GUID can become eligible only on an explicitly admitted
 # peer that positively owns its latest common snapshot and both datasets have
 # no newer snapshot. Unknown peer, diverged head, or missing proof protects it.
 peer_safe={};common_latest=set()
 for peer,e in peers.items():
  P.need(P.exact(e,('row','snapshots','latest','positive_latest','facts','guard')) and e['row']['dataset']==peer and peer!=name and e['row']['guid']!=row['guid'] and e['row']['pool_guid']==row['pool_guid'],'peer identity');J.owns(e['row'])
  P.need(e['snapshots']=={k.split('@',1)[1]:g for k,g in inventory.items() if k.startswith(peer+'@')} and set(e['facts'])==set(e['snapshots']),'peer inventory drift')
  if e['latest'] is None:continue
  l=e['latest'];pr=e['positive_latest'];P.need(l in e['snapshots'] and max(e['facts'],key=lambda x:e['facts'][x]['txg'])==l,'peer latest drift')
  if l!=newest or l not in records or pr is None or local.get(l)!=e['snapshots'][l]:continue
  J.snapshot_record(pr,e['row']);P.need(pr['label']==l and pr['snapshot_guid']==local[l],'peer latest positive record drift')
  common_latest.add(local[l]);peer_safe[peer]=l
 candidates=[];protected={}
 for label in sorted(local,key=lambda k:facts[k]['txg']):
  f=facts[label];g=f['guid'];why=[]
  if label not in records:why.append('not-positively-owned')
  if label in keep_set or label==newest:why.append('keep/newest')
  if g in common_latest or any(n.split('@',1)[0] not in peer_safe or n.split('@',1)[1]!=label for n in shared[g]):why.append('shared-lineage')
  if g in bookmark_guids:why.append('bookmark-lineage')
  if f['users']:why.append('held')
  if f['clones']!='-':why.append('cloned')
  if f['deferred']:why.append('deferred-destroy')
  if why:protected[label]=why
  else:candidates.append(label)
 return dict(candidates=candidates,protected=protected,keep=keep)

def scope_guard(s,product,name):
 reduced=json.loads(P.canonical(s));reduced['snapshot_inventory']={};reduced['dataset']['snapshots']={}
 return P.preflight(reduced,product,name,PROBE,int(time.time()))['state_sha256']

def proposal(row,keep,product,collect,positive,known,*,snapshot=native_snapshot,bookmarks=native_bookmarks,datasets=R.native_datasets,peers=lambda:{}):
 name=row['dataset'];s=collect(name);guard=P.preflight(s,product,name,PROBE,int(time.time()));P.need(s['dataset']['guid']==row['guid'] and s['dataset']['pool_guid']==row['pool_guid'],'owned identity changed')
 facts={label:snapshot(name+'@'+label) for label in s['dataset']['snapshots']}
 records={label:positive(row,label,s) for label in facts if known(name,label)}
 ds=datasets();bm=bookmarks();P.need(ds.get(name)==row['guid'],'dataset inventory mismatch')
 peerfacts=peers();choices=select(row,keep,facts,records,s['snapshot_inventory'],bm,peerfacts)
 # Double-collect all guarded inventories; semantic guard excludes timestamps.
 last=collect(name);P.need(P.preflight(last,product,name,PROBE,int(time.time()))==guard and ds==datasets() and bm==bookmarks() and facts=={label:snapshot(name+'@'+label) for label in facts} and records=={label:positive(row,label,last) for label in facts if known(name,label)} and peers()==peerfacts,'retention evidence changed')
 return dict(row=row,guard=guard,scope_guard=scope_guard(s,product,name),facts=facts,records=records,inventory=s['snapshot_inventory'],datasets=ds,bookmarks=bm,peers=peerfacts,**choices)

def plan_for(body,label,commit,product):
 P.need(label in body['candidates'],'snapshot protected or not positively owned')
 name=body['row']['dataset'];P.need(len(P.canonical(body))<750000,'retention proof too large');P.need(P.token(label,P.LABEL),'exact allowed label')
 return dict(purpose='explicit-owned-single-prune-v1',product=product,build=commit,body=body,label=label,argv=[D.ZFS,'destroy',name+'@'+label])

def verify_post(before,after,label):
 # Recompute after state in full; only exact chosen snapshot may disappear.
 expected=dict(before['inventory']);name=before['row']['dataset']+'@'+label;P.need(expected.pop(name)==before['facts'][label]['guid'],'preimage mismatch')
 P.need(after['row']==before['row'] and after['scope_guard']==before['scope_guard'] and after['inventory']==expected and after['datasets']==before['datasets'] and after['bookmarks']==before['bookmarks'] and after['peers']==before['peers'],'post-prune global identity drift')
 P.need(after['facts']=={k:v for k,v in before['facts'].items() if k!=label} and after['records']=={k:v for k,v in before['records'].items() if k!=label},'post-prune retained snapshot or proof drift')
 P.need(after['guard']['preimage']['dataset_guid']==before['guard']['preimage']['dataset_guid'] and after['guard']['preimage']['pool_guid']==before['guard']['preimage']['pool_guid'],'post-prune owner drift')

def exact_kernel(argv,name):
 P.need(D.SCOPE.fullmatch(name.split('@')[0]) and name.count('@')==1 and P.token(name.split('@')[1],P.LABEL) and argv==[D.ZFS,'destroy',name],'exact nonrecursive destroy only')
 sp.run(argv,check=True,capture_output=True,timeout=30,env=D.ENV)

def apply(q,product,commit,label,expected,collect,confirm=input,kernel=exact_kernel,clock=time.time,verify=lambda:None):
 # Caller holds cross-product lock and verifies signed release before entering.
 now=int(clock());before=collect();plan=plan_for(before,label,commit,product);h=P.digest(plan)
 P.need(P.valid_digest(expected) and h==expected,'preview plan changed; get a fresh plan')
 op=P.digest(dict(purpose='owned-snapshot-destroy-once-v1',pool_guid=before['row']['pool_guid'],dataset_guid=before['row']['guid'],snapshot_guid=before['facts'][label]['guid'],positive_receipt=before['records'][label]['receipt_sha256']))
 tomb=q/(op+'.operation.json')
 P.need(not tomb.exists() and not tomb.is_symlink() and not (q/(h+'.intent.json')).exists(),'consumed or ambiguous snapshot operation; never retry under changed plan')
 P.need(confirm('Type exact single-prune plan SHA256 '+h+': ').strip()==h,'explicit exact local approval')
 P.need(0<=int(clock())-now<P.WINDOW and collect()==before,'retention approval expired or evidence changed')
 verify()
 P.need(0<=int(clock())-now<P.WINDOW and collect()==before,'retention scope changed after signed capability verification')
 P.need(0<=int(clock())-now<P.WINDOW,'retention approval expired during final collector')
 P.unique(q,op+'.operation.json',dict(operation=op,plan=h,identity=before['records'][label],owner=before['row'],approved=int(clock())))
 P.unique(q,h+'.intent.json',dict(plan=plan,operation=op,approved=int(clock())))
 if not 0<=int(clock())-now<P.WINDOW:
  P.unique(q,h+'.result.json',dict(plan=h,operation=op,status='blocked-before-kernel-expired-no-retry'));raise ValueError('retention approval expired before kernel; operation consumed without mutation')
 try:
  kernel(plan['argv'],before['row']['dataset']+'@'+label)
  verify_post(before,collect(),label)
 except BaseException:
  P.unique(q,h+'.result.json',dict(plan=h,status='ambiguous-do-not-retry-or-delete'));raise
 result=dict(plan=h,operation=op,status='owned-single-snapshot-pruned',dataset=before['row']['dataset'],snapshot_guid=before['facts'][label]['guid'],label=label,proof_retained=before['records'][label]['receipt_sha256']);P.unique(q,h+'.result.json',result);return result
