#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Pure opt-in scheduler, retention and restore policy for bounded locally owned data.
No execution, timers, cron files, external calls or default activation. A separate
signed release capability and explicit administrator admission remain mandatory.
"""
import hashlib,json,re
from datetime import datetime,timezone
SCOPE=re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,62}/bumavory-manual-[A-Za-z0-9][A-Za-z0-9-]{0,48}\Z')
LABEL=re.compile(r'bumavory-manual-[A-Za-z0-9][A-Za-z0-9-]{0,64}\Z')
HEX=re.compile(r'[a-f0-9]{64}\Z')
def need(x,m):
 if not x:raise ValueError(m)
def guid(x):return type(x) is str and x.isdecimal() and x[0]!='0' and 0<int(x)<=2**64-1
def digest(x):return hashlib.sha256(json.dumps(x,sort_keys=True,separators=(',',':'),ensure_ascii=True).encode()).hexdigest()
def exact(x,keys):return type(x) is dict and set(x)==set(keys)
def owns(row):
 need(exact(row,('dataset','guid','pool_guid','creation_receipt','quota_bytes','owner')),'owned dataset schema')
 need(type(row['dataset']) is str and SCOPE.fullmatch(row['dataset']) and guid(row['guid']) and guid(row['pool_guid']) and type(row['creation_receipt']) is str and HEX.fullmatch(row['creation_receipt']) and type(row['quota_bytes']) is int and 0<row['quota_bytes']<=64*1024*1024 and row['owner']=='normal-local-opt-in-v1','explicit recorded owned scope required')
 return row
def validate(job):
 need(exact(job,('schema','mode','enabled','source','target','interval_seconds','start_utc','end_utc','max_runs','keep','approval_sha256','release_capability_sha256')),'unknown scheduler input')
 need(job['schema']==1 and job['mode'] in ('local-snapshot','local-snapshot-incremental') and type(job['enabled']) is bool,'scheduler mode')
 source=owns(job['source'])
 if job['mode']=='local-snapshot-incremental':
  target=owns(job['target']);need(target['dataset']!=source['dataset'] and target['guid']!=source['guid'] and target['pool_guid']==source['pool_guid'] and target['dataset'].split('/')[0]==source['dataset'].split('/')[0],'owned distinct target same pool only')
 else:need(job['target'] is None,'unexpected replication target')
 need(type(job['interval_seconds']) is int and 900<=job['interval_seconds']<=86400 and type(job['start_utc']) is int and type(job['end_utc']) is int and 0<job['end_utc']-job['start_utc']<=7*86400,'bounded schedule interval/window')
 need(type(job['max_runs']) is int and 1<=job['max_runs']<=96 and type(job['keep']) is int and 1<=job['keep']<=96,'bounded run/retention count')
 need(type(job['approval_sha256']) is str and HEX.fullmatch(job['approval_sha256']) and type(job['release_capability_sha256']) is str and HEX.fullmatch(job['release_capability_sha256']),'missing approval/capability identity')
 return digest(job)
def due(job,state,now):
 identity=validate(job)
 need(exact(state,('job_sha256','next_index','last_status','last_slot','inflight')) and state['job_sha256']==identity and type(state['next_index']) is int and state['next_index']>=0 and type(state['inflight']) is bool,'scheduler state identity')
 need(type(now) is int,'utc integer')
 if not job['enabled']:return {'status':'disabled','actions':[]}
 if state['inflight'] or state['last_status'] in ('ambiguous','blocked','failed'):return {'status':'blocked-requires-review','actions':[]}
 need(state['last_status'] in ('never','complete','missed'),'invalid prior status')
 i=state['next_index'];slot=job['start_utc']+i*job['interval_seconds']
 if i>=job['max_runs'] or slot>=job['end_utc'] or now>=job['end_utc']:return {'status':'finished','actions':[]}
 if now<slot:return {'status':'not-due','next_utc':slot,'actions':[]}
 if now>=slot+60:return {'status':'missed-no-catchup','next_utc':slot+job['interval_seconds'],'actions':[]}
 need(state['last_slot'] is None or type(state['last_slot']) is int and state['last_slot']<slot,'slot replay')
 label='bumavory-manual-'+identity[:12]+'-'+datetime.fromtimestamp(slot,timezone.utc).strftime('%Y%m%dT%H%M%SZ')
 return {'status':'due-explicit-authorized-slot','job_sha256':identity,'index':i,'slot_utc':slot,'label':label,'actions':['snapshot']+(['incremental'] if job['mode']=='local-snapshot-incremental' else [])}
def snapshot_record(row,source):
 need(exact(row,('dataset_guid','label','snapshot_guid','created_utc','receipt_sha256','owned')),'snapshot record schema')
 need(row['dataset_guid']==source['guid'] and type(row['label']) is str and LABEL.fullmatch(row['label']) and guid(row['snapshot_guid']) and type(row['created_utc']) is int and type(row['receipt_sha256']) is str and HEX.fullmatch(row['receipt_sha256']) and row['owned'] is True,'not positively owned snapshot')
 return row
def retention(job,records,live,common_guids,held,clones):
 validate(job);source=job['source'];need(type(records) is list and type(live) is dict and type(common_guids) is set and type(held) is set and type(clones) is set,'retention evidence')
 owned=[snapshot_record(x,source) for x in records]
 labels={x['label'] for x in owned};need(len(labels)==len(owned) and all(live.get(x['label'])==x['snapshot_guid'] for x in owned),'owned snapshot inventory drift')
 need(len({x['snapshot_guid'] for x in owned})==len(owned),'duplicate snapshot GUID')
 ordered=sorted(owned,key=lambda x:(x['created_utc'],x['snapshot_guid']))
 if len(ordered)<=job['keep']:return []
 retain=ordered[-job['keep']:]
 if job['mode']=='local-snapshot-incremental':
  need(any(x['snapshot_guid'] in common_guids for x in retain),'no newer verified common replication base')
 candidates=ordered[:-job['keep']]
 need(not any(x['snapshot_guid'] in held or x['snapshot_guid'] in clones for x in candidates),'owned prune candidate held or cloned')
 return [{'dataset':source['dataset'],'dataset_guid':source['guid'],'label':x['label'],'snapshot_guid':x['snapshot_guid'],'argv':['/usr/sbin/zfs','destroy',source['dataset']+'@'+x['label']]} for x in candidates]
def restore(owned,record,live_order,held,clones,preimage_sha,confirmation_sha):
 owns(owned);snapshot_record(record,owned);need(type(live_order) is list and live_order and live_order[-1]==(record['label'],record['snapshot_guid']),'only newest exact snapshot rollback, no deletion of newer history')
 need(record['snapshot_guid'] not in held and record['snapshot_guid'] not in clones,'snapshot held/cloned')
 need(type(preimage_sha) is str and HEX.fullmatch(preimage_sha),'missing verified preimage')
 plan=dict(dataset=owned['dataset'],dataset_guid=owned['guid'],snapshot=record['label'],snapshot_guid=record['snapshot_guid'],preimage_sha=preimage_sha,argv=['/usr/sbin/zfs','rollback',owned['dataset']+'@'+record['label']])
 need(confirmation_sha==digest(plan),'exact rollback confirmation required')
 return plan
