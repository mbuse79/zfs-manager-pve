# SPDX-License-Identifier: AGPL-3.0-only
"""Dev 2.2 local guard. No authorization is inferred from a missing signal."""
import json,os,subprocess,re,time
from pathlib import Path
BUSY=re.compile(r'vzdump|backup|verify|garbage.collect|(^|-)gc($|-)|zsync|migrat|apt|dpkg|upgrade|update|replic|restore|scrub|resilver',re.I)
def window(pools,quorum,nodes,tasks,pbs):
    if not pools or any(v!='ONLINE' for v in pools.values()):raise ValueError('pool unavailable')
    if quorum is not True or not nodes or any(v is not True for v in nodes):raise ValueError('cluster unavailable')
    if not isinstance(tasks,list) or any(not isinstance(t,str) or not t or BUSY.search(t) for t in tasks):
        raise ValueError('busy or unknown task')
    if pbs!='idle':raise ValueError('PBS not verified')
def stagger(names,local,remaining):
    if not names or local not in names or len(set(names))!=len(names):raise ValueError('membership')
    delay=sorted(names).index(local)*min(12,120//len(names))
    return delay if remaining>delay+5 else 0
def cron_delay(label,clock,bucket):
    if not Path('/etc/pve/corosync.conf').exists():return
    state=json.loads(Path('/etc/pve/.members').read_text())
    if state['cluster']['quorate']!=1:raise ValueError('quorum')
    names=list(state['nodelist'])
    if len(names)!=state['cluster']['nodes']:raise ValueError('membership changed')
    now=clock.time()
    delay=stagger(names,state['nodename'],900-int(now)%900)
    if delay and bucket(label,now)==bucket(label,now+delay):
        clock.sleep(delay)
        if bucket(label,now)!=bucket(label,clock.time()):raise ValueError('window changed')
def mutation(cmd):
    if len(cmd)<2 or os.path.basename(cmd[0])!='zfs' or cmd[1] not in ('destroy','rollback','snapshot','inherit','set'):return
    if cmd[1]=='destroy' and '-n' in cmd[2:]:return
    raise ValueError('Offline review candidate: ZFS writes disabled')
