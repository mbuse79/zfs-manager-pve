#!/usr/bin/env python3
"""Explicit cluster-shared guest exclusions. Reconciliation only sets false, never deletes.

API rule writes must hold the Proxmox cluster file lock. Reconciliation shares the
existing local guest lock and independently validates current ownership per disk.
"""
import argparse
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import socket
import stat
import subprocess
import sys
import tempfile

from zfsm_guest_identity import cluster_identities, config_identity
import zfsm_control as ctl

RULES=Path('/etc/pve/priv/zfsm-guest-exclusions.json')
POLICY=Path('/usr/local/libexec/pve-zfs-manager/guest_policy.py')
LOCK=Path('/run/lock/pve-zfs-manager-guest.lock')
PROPS=['com.sun:auto-snapshot']+['com.sun:auto-snapshot:'+x for x in ('frequent','hourly','daily','weekly','monthly','yearly')]


def run(args):
    try:cp=subprocess.run(args,capture_output=True,text=True,timeout=30,check=True,env={'PATH':'/usr/sbin:/usr/bin:/sbin:/bin','LANG':'C'})
    except subprocess.CalledProcessError as exc:
        if exc.returncode==75:raise ctl.BusyError((exc.stderr or 'Guest mutation busy').strip()) from exc
        raise
    if len(cp.stdout)>2000000:raise ValueError('Excessive guest inventory')
    return cp.stdout


def enrich(row):
    if row.get('guest') not in ('vm','lxc') or type(row.get('vmid')) is not int or not 10<=row['vmid']<=999999999:
        raise ValueError('Invalid guest inventory')
    subdir='qemu-server' if row['guest']=='vm' else 'lxc'
    return {**row,'guest_identity':config_identity(Path('/etc/pve')/subdir/(str(row['vmid'])+'.conf'))}


def rows():return [enrich(r) for r in json.loads(run(['/usr/bin/python3',str(POLICY),'list']))]


def load(path=RULES):
    try:
        fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    except FileNotFoundError:return {}
    with os.fdopen(fd) as f:
        st=os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_uid!=0 or st.st_mode & 0o077 or st.st_size>1000000:
            raise ValueError('Unsafe guest rule file')
        data=json.load(f)
    if not isinstance(data,dict) or data.get('format')!=1 or not isinstance(data.get('rules'),dict):raise ValueError('Invalid rule format')
    rules=data['rules']
    if len(rules)>4096:raise ValueError('Too many guest rules')
    import re
    for uid,rule in rules.items():
        if not re.fullmatch('[a-z2-7]{20}',uid) or not isinstance(rule,dict) or set(rule)!= {'guest','rtime'} or rule['guest'] not in ('vm','lxc') or not isinstance(rule['rtime'],str) or not re.fullmatch('[0-9]{1,15}',rule['rtime']):raise ValueError('Invalid guest rule')
    return rules


def digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def plan(guest,vmid,excluded,inventory=None,index=None,rules=None):
    inventory=rows() if inventory is None else inventory
    index=cluster_identities() if index is None else index
    rules=load() if rules is None else rules
    selected=[r for r in inventory if r['guest']==guest and r['vmid']==vmid]
    if not selected or len(selected)>32 or any(not r.get('can_create') for r in selected):raise ValueError('Guest disks not authorized')
    ident=selected[0].get('guest_identity')
    if not ident:return {'supported':False,'reason':'identity-unavailable'}
    if any(r.get('guest_identity')!=ident for r in selected):raise ValueError('Guest identity changed')
    quorum()
    owners=index.get(ident['uid'],[])
    if len(owners)!=1 or any(owners[0].get(k)!=v for k,v in {**ident,'guest':guest,'vmid':vmid,'node':socket.gethostname().split('.')[0]}.items()):raise ValueError('Guest identity ambiguous or not local')
    state={'guest':guest,'vmid':vmid,'excluded':bool(excluded),'identity':ident,'rules_digest':digest(rules),
           'disks':sorted((r['dataset'],r['fingerprint']) for r in selected)}
    return {'supported':True,'identity':ident,'excluded':bool(excluded),'token':digest(state)}


def quorum():
    if Path('/etc/pve/corosync.conf').exists():
        status=json.loads(run(['/usr/bin/pvesh','get','/cluster/status','--output-format','json']))
        clusters=[r for r in status if r.get('type')=='cluster']
        if len(clusters)!=1 or clusters[0].get('quorate')!=1:raise ValueError('Cluster quorum required')


def save(guest,vmid,excluded,token):
    if os.geteuid()!=0:raise ValueError('Root required')
    quorum()
    rules=load();current=plan(guest,vmid,excluded,rules=rules)
    if not current.get('supported') or current['token']!=token:raise ValueError('Guest rule preview changed')
    ident=current['identity']
    if excluded:rules[ident['uid']]={'guest':guest,'rtime':ident['rtime']}
    else:rules.pop(ident['uid'],None)
    if len(rules)>4096:raise ValueError('Too many guest rules')
    fd,name=tempfile.mkstemp(prefix='.zfsm-rules-',dir=RULES.parent)
    try:
        with os.fdopen(fd,'w') as f:
            os.fchmod(f.fileno(),0o600);json.dump({'format':1,'rules':rules},f,sort_keys=True);f.flush();os.fsync(f.fileno())
        os.replace(name,RULES)
    finally:
        Path(name).unlink(missing_ok=True)
    return {'saved':True,'excluded':bool(excluded)}


@contextlib.contextmanager
def local_lock():
    fd=os.open(LOCK,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
    try:
        st=os.fstat(fd)
        if st.st_uid!=0 or not stat.S_ISREG(st.st_mode) or st.st_mode&0o077:raise ValueError('Unsafe guest lock')
        ctl.exclusive_nonblocking(fd,'local guest rules lock');yield
    finally:os.close(fd)


def eligible(row,index,rules):
    ident=row.get('guest_identity')
    if not ident or row.get('protected') or not row.get('can_create'):return False
    rule=rules.get(ident['uid'])
    owners=index.get(ident['uid'],[])
    return bool(rule and rule=={'guest':row['guest'],'rtime':ident['rtime']} and len(owners)==1 and
                all(owners[0].get(k)==v for k,v in {**ident,'guest':row['guest'],'vmid':row['vmid'],'node':socket.gethostname().split('.')[0]}.items()))


def reconcile():
    if os.geteuid()!=0:raise ValueError('Root required')
    with local_lock():
        rules=load()
        if not rules:return {'changed':[],'rules':0}
        quorum()
        index=cluster_identities()
        local=socket.gethostname().split('.')[0]
        if not any(owner['node']==local for uid in rules for owner in index.get(uid,())):
            return {'changed':[],'rules':len(rules)}
        # A match only triggers an inventory. Re-resolve identity after the
        # inventory and immediately before every actual change, as before.
        inventory=rows();index=cluster_identities();done=[]
        counts={}
        for row in inventory:
            key=(row['guest'],row['vmid']);counts[key]=counts.get(key,0)+1
        if any(n>32 for n in counts.values()):raise ValueError('Too many guest disks; no reconciliation writes')
        try:
            for row in inventory:
                if not eligible(row,index,rules):continue
                ds=row['dataset']
                values=run(['/usr/sbin/zfs','get','-H','-o','value',','.join(PROPS),ds]).splitlines()
                if len(values)!=len(PROPS):raise ValueError('Incomplete ZFS properties')
                if all(v=='false' for v in values):continue
                # Re-resolve the exact current disk immediately before changing properties.
                fresh=enrich(json.loads(run(['/usr/bin/python3',str(POLICY),'resolve','--dataset',ds,'--create'])))
                if fresh!=row or not eligible(fresh,cluster_identities(),load()):raise ValueError('Guest or exclusion changed; retry later')
                quorum()
                # The common guard rechecks quorum, native ownership, active
                # replication and the native guest migration lock at execution.
                run(['/usr/bin/python3','-I','/usr/lib/pve-zfs-manager/zfsm_guard.py',
                     'exec','--','set',*[p+'=false' for p in PROPS],ds]);done.append(ds)
        except ctl.BusyError as exc:return {**ctl.deferred(exc),'changed':done,'rules':len(rules)}
        except Exception as exc:
            raise RuntimeError('Reconciliation stopped; completed='+json.dumps(done)+'; failed/unknown='+str(row.get('dataset'))+'; '+str(exc)) from exc
        return {'changed':done,'rules':len(rules)}


def status():
    configured=load();inventory=rows();index=cluster_identities()
    guests={}
    for row in inventory:
        ident=row.get('guest_identity')
        key=(row['guest'],row['vmid'])
        guests[key]={'guest':row['guest'],'vmid':row['vmid'],'identity':ident,
                     'rule_saved':bool(ident and ident['uid'] in configured),
                     'rule_applicable':eligible(row,index,configured)}
    return {'saved_rules':len(configured),'guests':list(guests.values()),
            'interval_seconds':30,'automatic_action':'exclude only; never enable or delete'}


def main(argv=None):
    p=argparse.ArgumentParser();p.add_argument('command',choices=['preview','save','reconcile','status'])
    p.add_argument('--guest',choices=['vm','lxc']);p.add_argument('--vmid',type=int);p.add_argument('--excluded',type=int,choices=[0,1]);p.add_argument('--token')
    a=p.parse_args(argv)
    if a.command=='reconcile':result=reconcile()
    elif a.command=='status':result=status()
    else:
        if a.guest is None or a.vmid is None or a.excluded is None:raise ValueError('Guest selection required')
        result=save(a.guest,a.vmid,a.excluded,a.token) if a.command=='save' else plan(a.guest,a.vmid,a.excluded)
    print(json.dumps(result))

if __name__=='__main__':
    try:main()
    except Exception as e:print('Guest exclusion stopped: '+str(e),file=sys.stderr);sys.exit(1)
