#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Durable recurring job state. Pure policy + local atomic evidence; no task execution."""
import fcntl,json,os,stat,tempfile
from pathlib import Path
import normal_job_policy as J
def secure_dir(root):
 p=Path(root);J.need(p.is_absolute(),'absolute state directory')
 for q in (p,*p.parents):
  s=q.lstat();J.need(stat.S_ISDIR(s.st_mode) and not q.is_symlink() and s.st_uid==0 and not stat.S_IMODE(s.st_mode)&0o022,'unsafe state path')
 J.need(stat.S_IMODE(p.stat().st_mode)==0o700,'private root state')
 return p
def atomic(p,row):
 fd,n=tempfile.mkstemp(prefix='.state-',dir=p.parent)
 try:
  with os.fdopen(fd,'wb') as f:f.write(json.dumps(row,sort_keys=True,separators=(',',':')).encode());f.flush();os.fsync(f.fileno())
  os.replace(n,p);d=os.open(p.parent,os.O_DIRECTORY);os.fsync(d);os.close(d)
 finally:
  if os.path.exists(n):os.unlink(n)
def transition(job,state,now,action,claim=None,status=None,receipt=None):
 identity=J.validate(job);J.need(J.exact(state,('job_sha256','next_index','last_status','last_slot','inflight','claim','receipt')) and state['job_sha256']==identity,'job state schema')
 core={k:state[k] for k in ('job_sha256','next_index','last_status','last_slot','inflight')}
 if action=='reserve':
  decision=J.due(job,core,now)
  if decision['status']=='missed-no-catchup':
   return dict(state,next_index=state['next_index']+1,last_status='missed',last_slot=job['start_utc']+state['next_index']*job['interval_seconds']),decision
  if decision['status']!='due-explicit-authorized-slot':return state,decision
  J.need(state['claim'] is None,'prior claim not cleared')
  mark=J.digest(decision);return dict(state,inflight=True,claim=mark,last_slot=decision['slot_utc'],receipt=None),dict(decision,claim=mark)
 J.need(action=='complete' and state['inflight'] and claim==state['claim'] and type(receipt) is str and J.HEX.fullmatch(receipt),'exact pending completion receipt required')
 J.need(status in ('complete','ambiguous','failed','blocked'),'unknown completion status')
 # Failed/ambiguous never progress automatically. Explicit recovery policy must be separately reviewed.
 return dict(state,inflight=False,claim=None,last_status=status,next_index=state['next_index']+(status=='complete'),receipt=receipt),{'status':status}
def reserve_atomic(root,job,now):
 p=secure_dir(root);lock=p/'lock';fd=os.open(lock,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
 try:
  s=os.fstat(fd);J.need(stat.S_ISREG(s.st_mode) and s.st_uid==0 and stat.S_IMODE(s.st_mode)==0o600 and s.st_nlink==1,'unsafe scheduler lock')
  fcntl.flock(fd,fcntl.LOCK_EX);q=p/'state.json'
  if q.exists():
   x=q.lstat();J.need(stat.S_ISREG(x.st_mode) and not q.is_symlink() and x.st_uid==0 and stat.S_IMODE(x.st_mode)==0o600 and x.st_nlink==1,'unsafe scheduler state')
   row=json.loads(q.read_text())
  else:row=dict(job_sha256=J.validate(job),next_index=0,last_status='never',last_slot=None,inflight=False,claim=None,receipt=None)
  new,decision=transition(job,row,now,'reserve');atomic(q,new);return decision
 finally:os.close(fd)
def complete_atomic(root,job,now,claim,status,receipt):
 p=secure_dir(root);fd=os.open(p/'lock',os.O_RDWR|os.O_NOFOLLOW)
 try:
  s=os.fstat(fd);J.need(stat.S_ISREG(s.st_mode) and s.st_uid==0 and stat.S_IMODE(s.st_mode)==0o600 and s.st_nlink==1,'unsafe scheduler lock')
  fcntl.flock(fd,fcntl.LOCK_EX);q=p/'state.json';x=q.lstat()
  J.need(stat.S_ISREG(x.st_mode) and not q.is_symlink() and x.st_uid==0 and stat.S_IMODE(x.st_mode)==0o600 and x.st_nlink==1,'unsafe scheduler state')
  row=json.loads(q.read_text());new,decision=transition(job,row,now,'complete',claim=claim,status=status,receipt=receipt);atomic(q,new);return decision
 finally:os.close(fd)
