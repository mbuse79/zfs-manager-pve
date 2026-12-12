"""Read-only space accounting; sampling is an explicit timer action, not status."""
import time
from pathlib import Path
import zfsm_control as ctl
import zfsm_replication as native


def thresholds(value=None):
    value=value or {'warning':75,'critical':85,'forecast_hours':24}
    if set(value)!={'warning','critical','forecast_hours'} or any(type(v) is not int for v in value.values()) or not 1<=value['warning']<value['critical']<=99 or not 1<=value['forecast_hours']<=8760:raise ctl.ControlError('Invalid cluster space thresholds')
    return value


def analyze(ev,pools,previous=None,now=None,settings=None):
    now=int(time.time()) if now is None else now;settings=thresholds(settings);previous=previous or {};datasets=[]
    elapsed=now-previous.get('time',now)
    for ds in ev['datasets']:
        role=native.classify(ds['name'],ev)['role'];old=previous.get('datasets',{}).get(ds['guid'])
        own_data=(ds.get('usedbydataset') if ds.get('usedbydataset') is not None else ds['used'])
        own_accounted=own_data+ds['usedbysnapshots'] if ds.get('usedbydataset') is not None else ds['used']
        rate=(own_accounted-old)/elapsed if old is not None and elapsed>=60 else None
        forecast=max(0,rate)*3600*settings['forecast_hours'] if rate is not None else None
        datasets.append({**ds,'role':role,'own_data_and_snapshots_bytes':own_accounted,'replica_bytes':own_accounted if role in ('passive-native','external-replica-or-backup','independent-backup-or-orphan') else 0,
                         'growth_bytes_per_second':rate,'forecast_additional_bytes':forecast,'forecast_hours':settings['forecast_hours'],
                         'forecast_confidence':'two-sample linear estimate' if rate is not None else 'insufficient history'})
    result=[]
    for pool in pools:
        used=pool['allocated'];size=pool['size'];percent=used*100/size if size else 100
        old=previous.get('pools',{}).get(pool['name'])
        rate=(used-old)/elapsed if old is not None and elapsed>=60 else None
        forecast=max(0,rate)*3600*settings['forecast_hours'] if rate is not None else None
        eta=max(0,(size*settings['critical']/100-used)/rate) if rate is not None and rate>0 else None
        result.append({**pool,'growth_bytes_per_second':rate,'forecast_additional_bytes':forecast,'seconds_to_critical_estimate':eta,'percent':percent,'severity':'critical' if percent>=settings['critical'] or pool['health']!='ONLINE' else 'warning' if percent>=settings['warning'] else 'normal'})
    return {'node':ev['node'],'time':now,'thresholds':settings,'pools':result,'datasets':datasets,
            'accounting_note':'Dataset used includes children and reservations; do not sum parent and child rows. Own data/snapshot counters exclude own refreservation; pool allocated is actual pool allocation. Replica bytes are physical used of classified replicas; snapshot used is not a guaranteed reclaim amount.'}


def read_pools(run=ctl.command):
    raw=run(['/usr/sbin/zpool','list','-H','-p','-o','name,size,allocated,free,health'])
    rows=[]
    for line in raw.splitlines():
        name,size,allocated,free,health=line.split('\t')
        if not native.SAFE.fullmatch(name) or not all(v.isdigit() for v in (size,allocated,free)):raise ctl.ControlError('Invalid pool accounting')
        rows.append({'name':name,'size':int(size),'allocated':int(allocated),'free':int(free),'health':health})
    return rows


def status(*,sample=False,collect=native.evidence,run=ctl.command):
    ev=collect();files=ctl.Files(Path('/var/lib/pve-zfs-manager/cluster-metrics'))
    prev=files.read('sample.json',{})
    if prev.get('schema')!=2:prev={}
    config=ctl.Files().read('space-thresholds.json')
    data=analyze(ev,read_pools(run),prev,settings=config)
    if sample:
        files.write('sample.json',{'schema':2,'time':data['time'],'datasets':{d['guid']:d['own_data_and_snapshots_bytes'] for d in data['datasets']},'pools':{p['name']:p['allocated'] for p in data['pools']}})
        files.write('report.json',data)
    return data
