#!/usr/bin/env python3
"""Bounded read-only ZFS capacity and snapshot pages. No ZFS writes.
Snapshot used is accounting, never a forecast of reclaimable bytes.
"""
from __future__ import annotations
from collections import defaultdict, Counter
from datetime import datetime, timezone
from contextlib import contextmanager
import hashlib,json,os,re,selectors,subprocess,time
from pathlib import Path
LABELS=('frequent','hourly','daily','weekly','monthly','yearly')
CRON_FILES={'frequent':'/etc/cron.d/zfs-auto-snapshot','hourly':'/etc/cron.hourly/zfs-auto-snapshot','daily':'/etc/cron.daily/zfs-auto-snapshot','weekly':'/etc/cron.weekly/zfs-auto-snapshot','monthly':'/etc/cron.monthly/zfs-auto-snapshot','yearly':'/etc/cron.d/pve-zfs-manager-yearly'}
SNAP_PREFIX=re.compile(r'^zfs-auto-snap_(frequent|hourly|daily|weekly|monthly|yearly)-')
DATASET_PREFIX=re.compile(r'[A-Za-z0-9_.:~-]+(?:/[A-Za-z0-9_.:~-]+)*\Z')
MAX_ROWS=200_000;MAX_BYTES=64*1024*1024;MAX_LINE=4096;MAX_DATASETS=50_000;MAX_PAGE=200;MAX_POOL_ROWS=128
POOL_COMMAND=['/usr/sbin/zpool','list','-H','-p','-o','name,size,alloc,free,health']
SNAP_COMMAND=['/usr/sbin/zfs','list','-H','-p','-t','snapshot','-o','name,guid,creation,used','-s','name']
ENV={'PATH':'/usr/bin:/usr/sbin','LC_ALL':'C'}
class AuditError(ValueError):
 def __init__(self,message,reason='snapshot-query-failed'):super().__init__(message);self.reason=reason

def need(ok,msg,reason='snapshot-query-failed'):
 if not ok:raise AuditError(msg,reason)
def _positive(value,label):
 s=str(value);need(s.isascii() and s.isdigit() and len(s)<=20 and int(s)<=2**64-1,'invalid unsigned '+label);return int(s)
def parse_pool_lines(lines):
 items=[];seen=set()
 for line in lines:
  cols=line.rstrip('\n').split('\t');need(len(cols)==5,'Unexpected zpool list columns');name,size,allocated,free,health=cols
  need(name and name not in seen and '/' not in name and '@' not in name and len(name)<=200,'invalid/duplicate pool name');seen.add(name)
  total=_positive(size,'pool size');used=_positive(allocated,'pool allocated');available=_positive(free,'pool free');need(used<=total and available<=total,'invalid pool accounting')
  percent=round(100.0*used/total,1) if total else 0.0;risk='critical' if percent>=80 else 'warning' if percent>=70 else 'normal';items.append(dict(name=name,size=total,allocated=used,free=available,capacity_percent=percent,level=risk,health=health));need(len(items)<=MAX_POOL_ROWS,'pool limit exceeded','inventory-limit')
 return sorted(items,key=lambda x:x['name'])

def iter_snapshot_lines(lines,*,require_guid=False,ordered=False,max_rows=None):
 max_rows=MAX_ROWS if max_rows is None else max_rows;count=0;last=None
 for line in lines:
  count+=1;need(count<=max_rows,'snapshot row limit exceeded','inventory-limit');need(type(line) is str and len(line.encode('utf-8'))<=MAX_LINE,'snapshot line limit','inventory-limit')
  cols=line.rstrip('\n').split('\t');need(len(cols) in ((4,) if require_guid else (3,4)) and cols[0].count('@')==1,'unexpected snapshot columns');name=cols[0];ds,snap=name.split('@',1)
  need(ds and snap and len(name)<=1024 and all(ord(c)>=32 and ord(c)!=127 for c in name),'invalid snapshot name');key=name.encode('utf-8')
  if ordered:need(last is None or last<key,'snapshot list not strictly ordered; duplicate or changed native order','inventory-order-invalid');last=key
  if len(cols)==4:
   guid=str(_positive(cols[1],'snapshot GUID'));need(guid!='0' and guid==cols[1],'invalid exact snapshot GUID');creation,used=cols[2:]
  else:guid=None;creation,used=cols[1:]
  yield dict(dataset=ds,snapshot=snap,guid=guid,creation=_positive(creation,'creation'),used=_positive(used,'snapshot used'))
def parse_snapshot_lines(lines):
 # Compatibility parser for known old three-column fixtures only. Native paths
 # below require the exact GUID and sorted bounded stream.
 return list(iter_snapshot_lines(lines))

def page_args(offset,limit,expected=None,prefix=None):
 need(type(offset) is int and 0<=offset<=MAX_ROWS and type(limit) is int and 1<=limit<=MAX_PAGE,'invalid bounded page','invalid-page')
 need(expected is None or (type(expected) is str and re.fullmatch('[a-f0-9]{64}',expected) is not None),'invalid inventory token','invalid-page');need(offset==0 or expected is not None,'additional pages require previous inventory token','invalid-page')
 need(prefix is None or (type(prefix) is str and len(prefix)<=255 and DATASET_PREFIX.fullmatch(prefix) and all(x not in ('.','..') for x in prefix.split('/'))),'invalid dataset prefix','invalid-page')
 return offset,limit

def check_token(expected,actual):need(expected is None or expected==actual,'inventory changed; restart from first page','inventory-changed-refresh')
def _hash_row(h,item,include_used=True):
 fields=(item['dataset']+'@'+item['snapshot'],item.get('guid'),item['creation'])+((item['used'],) if include_used else ())
 h.update(json.dumps(fields,ensure_ascii=True,separators=(',',':')).encode()+b'\n')
def _label(snap):
 m=SNAP_PREFIX.match(snap);return m.group(1) if m else 'other-name'
def _stats_row(name):return dict(dataset=name,snapshots=0,snapshot_used_bytes=0,oldest_creation=None,newest_creation=None,labels=Counter())
def _accumulate(row,item):
 row['snapshots']+=1;row['snapshot_used_bytes']+=item['used'];t=item['creation'];row['oldest_creation']=t if row['oldest_creation'] is None else min(row['oldest_creation'],t);row['newest_creation']=t if row['newest_creation'] is None else max(row['newest_creation'],t);row['labels'][_label(item['snapshot'])]+=1

def read_retention_file(label, file):
    """Return configured --keep or None if unknown; no privileged assumptions."""
    path = Path(file)
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 32768:
        return None
    found = []
    for line in path.read_text(errors='replace').splitlines():
        if len(line) > 2048:
            return None
        disabled = line.startswith('# PVE-ZFS-MANAGER-DISABLED ')
        if disabled:
            line = line.removeprefix('# PVE-ZFS-MANAGER-DISABLED ')
        elif line.lstrip().startswith('#'):
            continue
        if 'zfs-auto-snapshot' not in line:
            continue
        match = re.search(r'--label=([a-z]+)(?=\s|$)', line)
        if not match or match.group(1) != label:
            continue
        keep = re.findall(r'(?<!\S)--keep=(\d+)(?=\s|$)', line)
        if len(keep) != 1:
            return None
        value = int(keep[0]); found.append(0 if disabled else value)
    return found[0] if len(found) == 1 else None


def build_report(pools,snapshots,policy,*,now=None,top_limit=10,offset=0,expected=None):
 """One-pass bounded aggregate. Only ranked dataset page, never all snapshots."""
 page_args(offset,top_limit,expected);now=int(datetime.now(timezone.utc).timestamp()) if now is None else now
 need(type(policy) is dict and set(policy)<=set(LABELS) and all(v is None or type(v) is int and 0<=v<=9999 for v in policy.values()),'invalid read-only retention observation')
 need(type(pools) is list and len(pools)<=MAX_POOL_ROWS and all(type(p) is dict and type(p.get("name")) is str and p["name"] for p in pools),"invalid pool inventory","inventory-incomplete");pools=sorted(pools,key=lambda p:p["name"]);pool_names={p["name"] for p in pools};need(len(pool_names)==len(pools),"duplicate pool inventory","inventory-incomplete")
 ds_stats={};pool_stats={};groups=defaultdict(Counter);labels_total=Counter();count=0;used=0;identity=hashlib.sha256();view=hashlib.sha256()
 for item in snapshots:
  count+=1;need(count<=MAX_ROWS,'snapshot row limit exceeded','inventory-limit');ds=item['dataset'];pool=ds.split('/')[0];need(pool in pool_names,'snapshot references absent pool','inventory-incomplete')
  if ds not in ds_stats:need(len(ds_stats)<MAX_DATASETS,'dataset aggregation limit','inventory-limit');ds_stats[ds]=_stats_row(ds)
  if pool not in pool_stats:need(len(pool_stats)<MAX_POOL_ROWS,'snapshot pool limit','inventory-limit');pool_stats[pool]=_stats_row(pool)
  _accumulate(ds_stats[ds],item);_accumulate(pool_stats[pool],item);lab=_label(item['snapshot']);labels_total[lab]+=1
  if lab in LABELS:groups[lab][ds]+=1
  used+=item['used'];_hash_row(identity,item,False);_hash_row(view,item,True)
 inventory_sha=identity.hexdigest();view.update(json.dumps({"policy":policy,"pools":pools},sort_keys=True,separators=(',',':'),allow_nan=False).encode());view_sha=view.hexdigest();check_token(expected,view_sha)
 ranked=sorted(ds_stats.values(),key=lambda d:(-d['snapshot_used_bytes'],-d['snapshots'],d['dataset']))
 for row in ranked:row['oldest_age_days']=max(0,(now-row['oldest_creation'])//86400)
 retention=[]
 for label in LABELS:
  keep=policy.get(label);over=sum(max(0,n-keep) for n in groups[label].values()) if type(keep) is int and keep>0 else None
  retention.append(dict(label=label,keep=keep,observed_snapshots=labels_total[label],datasets=len(groups[label]),over_keep_observed=over,disabled=keep==0,over_keep_is_deletion_forecast=False))
 pool_summary=[dict(pool=k,snapshots=v['snapshots'],snapshot_used_bytes=v['snapshot_used_bytes'],oldest_creation=v['oldest_creation'],newest_creation=v['newest_creation'],labels=dict(v['labels'])) for k,v in sorted(pool_stats.items())]
 return dict(schema=1,generated_at=int(now),pools=pools,total_snapshots=count,datasets_with_snapshots=len(ranked),snapshot_used_total_bytes=used,top_datasets=ranked[offset:offset+top_limit],retention=retention,snapshot_used_is_reclaim_forecast=False,actions_performed=False,inventory_sha256=inventory_sha,capacity_view_sha256=view_sha,pool_snapshot_summary=pool_summary,labels=dict(labels_total),page=dict(offset=offset,limit=top_limit,total=len(ranked),next_offset=offset+top_limit if offset+top_limit<len(ranked) else None,expected_sha256=view_sha),retention_scope_note='Host observed labels only; not ownership, deletion eligibility, remote/replica retention or reclaim forecast.')

def _capture(command,*,runner=subprocess.run,timeout=5,max_bytes=1024*1024,max_rows=MAX_POOL_ROWS):
 result=runner(command,capture_output=True,text=True,timeout=timeout,check=False);need(result.returncode==0,'read-only command failed');need(len(result.stdout.encode('utf-8'))<=max_bytes,'read-only output limit','inventory-limit');lines=result.stdout.splitlines();need(len(lines)<=max_rows,'read-only row limit','inventory-limit');return lines

@contextmanager
def native_snapshot_stream(*,timeout=25):
 """Bound all output while reading; abort/reap on any malformed/limit/expiry.
 Native sorted name/GUID command is fixed. Never creates a cache or temp file.
 """
 need(type(timeout) in (int,float) and 0<timeout<=25,'invalid native timeout','inventory-timeout');proc=subprocess.Popen(SNAP_COMMAND,stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=ENV,close_fds=True);sel=selectors.DefaultSelector();deadline=time.monotonic()+timeout
 try:
  for stream,tag in ((proc.stdout,'out'),(proc.stderr,'err')):os.set_blocking(stream.fileno(),False);sel.register(stream,selectors.EVENT_READ,tag)
  def lines():
   pending=bytearray();total=0;stderr=0
   while sel.get_map():
    wait=deadline-time.monotonic();need(wait>0,'snapshot scan timeout','inventory-timeout');events=sel.select(wait);need(events,'snapshot scan timeout','inventory-timeout')
    for key,_ in events:
     try:chunk=os.read(key.fileobj.fileno(),65536)
     except BlockingIOError:continue
     if not chunk:sel.unregister(key.fileobj);continue
     if key.data=='err':stderr+=len(chunk);need(stderr<=65536,'snapshot stderr limit','inventory-limit');continue
     total+=len(chunk);need(total<=MAX_BYTES,'snapshot output byte limit','inventory-limit');pending.extend(chunk)
     while True:
      n=pending.find(b'\n')
      if n<0:break
      need(n<=MAX_LINE,'snapshot line limit','inventory-limit');line=bytes(pending[:n]);del pending[:n+1];yield line.decode('utf-8','strict')
     need(len(pending)<=MAX_LINE,'unterminated snapshot line limit','inventory-limit')
   if pending:yield bytes(pending).decode('utf-8','strict')
   remaining=deadline-time.monotonic();need(remaining>0,'snapshot scan timeout','inventory-timeout')
   try:rc=proc.wait(timeout=remaining)
   except subprocess.TimeoutExpired:raise AuditError('snapshot scan timeout','inventory-timeout') from None
   need(rc==0,'native snapshot query failed')
  yield lines()
 finally:
  sel.close()
  if proc.poll() is None:proc.kill();proc.wait(timeout=5)
  for stream in (proc.stdout,proc.stderr):
   if stream and not stream.closed:stream.close()

def collect_report(*,runner=None,cron_files=None,policy=None,now=None,offset=0,limit=10,expected=None,timeout=25):
 page_args(offset,limit,expected);need(type(timeout) in (int,float) and 0<timeout<=25,'invalid report deadline','inventory-timeout');deadline=time.monotonic()+timeout
 pools=parse_pool_lines(_capture(POOL_COMMAND,runner=runner or subprocess.run,timeout=min(5,timeout)))
 if policy is None:
  locations=CRON_FILES if cron_files is None else cron_files;policy={label:read_retention_file(label,locations[label]) if label in locations else None for label in LABELS}
 remaining=deadline-time.monotonic();need(remaining>0,'capacity budget expired','inventory-timeout')
 if runner is not None:
  # Explicit injected runner supports old three-column test fixtures, no native call.
  raw=_capture(SNAP_COMMAND,runner=runner,timeout=remaining,max_bytes=MAX_BYTES,max_rows=MAX_ROWS);return build_report(pools,iter_snapshot_lines(raw),policy,now=now,top_limit=limit,offset=offset,expected=expected)
 with native_snapshot_stream(timeout=remaining) as raw:return build_report(pools,iter_snapshot_lines(raw,require_guid=True,ordered=True),policy,now=now,top_limit=limit,offset=offset,expected=expected)

def snapshot_page_from_rows(rows,*,offset=0,limit=100,expected=None,prefix=None,now=None):
 page_args(offset,limit,expected,prefix);now=int(time.time()) if now is None else now;identity=hashlib.sha256();total=0;matched=0;page=[];oldest=None;newest=None
 for item in rows:
  total+=1;need(total<=MAX_ROWS,'snapshot row limit exceeded','inventory-limit');_hash_row(identity,item,False);ds=item['dataset']
  if prefix is not None and ds!=prefix and not ds.startswith(prefix+'/'):continue
  idx=matched;matched+=1;t=item['creation'];oldest=t if oldest is None else min(oldest,t);newest=t if newest is None else max(newest,t)
  if offset<=idx<offset+limit:page.append(dict(item,label=_label(item['snapshot'])))
 identity_sha=identity.hexdigest();token=identity_sha if prefix is None else hashlib.sha256(json.dumps(dict(inventory_sha256=identity_sha,prefix=prefix),sort_keys=True,separators=(',',':')).encode()).hexdigest();check_token(expected,token)
 return dict(schema=1,generated_at=now,total_snapshots=total,matched_snapshots=matched,dataset_prefix=prefix,oldest_creation=oldest,newest_creation=newest,snapshots=page,inventory_sha256=identity_sha,page=dict(offset=offset,limit=limit,total=matched,next_offset=offset+limit if offset+limit<matched else None,expected_sha256=token),actions_performed=False,snapshot_used_is_reclaim_forecast=False)
def collect_snapshot_page(*,offset=0,limit=100,expected=None,prefix=None,timeout=25):
 page_args(offset,limit,expected,prefix)
 with native_snapshot_stream(timeout=timeout) as raw:return snapshot_page_from_rows(iter_snapshot_lines(raw,require_guid=True,ordered=True),offset=offset,limit=limit,expected=expected,prefix=prefix)
