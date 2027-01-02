"""Read-only Bashclub-zsync scope adapter. Never source shell configurations.

Upstream contract: bashclub/zsync README, tag=bashclub:zsync, target dataset,
source properties and received targets. Scope uncertainty is protected, not
converted into an empty job list. ZFSM does not alter external jobs or holds.
"""
from pathlib import Path
import re
import os
import shlex
import stat

import zfsm_control as ctl

SAFE=re.compile(r'^[A-Za-z0-9_.:~-]+(?:/[A-Za-z0-9_.:~-]+)*$')
TAG=re.compile(r'^[A-Za-z0-9_.-]+:[A-Za-z0-9_.-]+$')


def bounded_config(path):
    ctl.Files(path.parent).directory()
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd) as f:
        m=os.fstat(f.fileno())
        if not stat.S_ISREG(m.st_mode) or m.st_uid!=0 or m.st_mode&0o022 or m.st_size>65536:raise ctl.ControlError('Unsafe zsync configuration')
        raw=f.read(65537)
        if len(raw.encode())>65536:raise ctl.ControlError('Oversized zsync configuration')
    return raw


def config_values(path):
    raw=bounded_config(path)
    values={}
    for line in raw.splitlines():
        match=re.fullmatch(r'\s*(target|tag|source|snapshot_filter|source_hold|source_bookmark)\s*=\s*(.*?)\s*',line)
        if not match:continue
        key,value=match.groups()
        if key in values or re.search(r'[$`\x00-\x1f]',value):raise ctl.ControlError('Dynamic/duplicate zsync scope requires review')
        words=shlex.split(value,comments=True)
        if len(words)!=1:raise ctl.ControlError('Unrecognized zsync scope assignment')
        values[key]=words[0]
    if 'target' not in values or not SAFE.fullmatch(values['target']):raise ctl.ControlError('Missing/invalid zsync target')
    if 'tag' in values and not TAG.fullmatch(values['tag']):raise ctl.ControlError('Invalid zsync tag')
    return values


def systemd_locations(root):
    return [root/p for p in ('etc/systemd/system.control','run/systemd/system.control','run/systemd/transient','run/systemd/generator.early','etc/systemd/system','run/systemd/system','run/systemd/generator','usr/lib/systemd/system','lib/systemd/system','run/systemd/generator.late')]


def trusted_program(program):
    ctl.Files(program.parent).directory();m=program.lstat()
    if not stat.S_ISREG(m.st_mode) or m.st_uid!=0 or m.st_mode&0o022 or not m.st_mode&0o111:raise ctl.ControlError('Unsafe zsync executable')


def service_units(root=Path('/'),run=ctl.command):
    """Concrete zsync units, including instances without a separate unit file.

    A bare template is not a job. Query loaded AND installed instances before
    ignoring it; failure to obtain this evidence must still block mutations.
    No systemd specifier is expanded or executed by this adapter.
    """
    units={};templates={};locations=systemd_locations(root)
    for folder in locations:
        for path in sorted(folder.glob('*.service')):
            if 'zsync' not in path.name.lower():continue
            (templates if path.name.endswith('@.service') else units).setdefault(path.name,path)
    def instance(name):
        if not isinstance(name,str) or len(name)>255 or not re.fullmatch(r'[A-Za-z0-9_.:@\\-]+[.]service',name):raise ctl.ControlError('Invalid zsync unit inventory')
        if 'zsync' not in name.lower() or name.endswith('@.service'):return
        template=name.split('@',1)[0]+'@.service' if '@' in name else None
        units.setdefault(name,templates.get(template))
    if templates:
        # Enabled timer/target dependencies may instantiate a template without
        # creating a top-level unit file. Include them even in offline fixtures.
        for folder in locations:
            for pattern in ('*.wants/*.service','*.requires/*.service'):
                for path in folder.glob(pattern):
                    if 'zsync' in path.name.lower():instance(path.name)
        if root==Path('/'):
            for verb,key in (('list-units','unit'),('list-unit-files','unit_file')):
                import json
                rows=json.loads(run(['/usr/bin/systemctl',verb,'--all','--type=service','--output=json','--no-pager']))
                if not isinstance(rows,list) or len(rows)>20000:raise ctl.ControlError('Invalid systemd service inventory')
                for row in rows:
                    if not isinstance(row,dict) or not isinstance(row.get(key),str):raise ctl.ControlError('Incomplete systemd service inventory')
                    if 'zsync' in row[key].lower():instance(row[key])
    if len(units)>100:raise ctl.ControlError('Zsync service inventory limit')
    return units


def service_configs(root,run=ctl.command):
    """Only literal direct zsync -c invocations; never execute unit or config.

    Unit overrides, shell wrappers and dynamic arguments require review rather
    than allowing one known configuration to authorize unrelated services.
    """
    paths={};unknown=[];locations=systemd_locations(root)
    units=service_units(root,run)
    for name,path in units.items():
        try:
            if path is None:raise ctl.ControlError('Zsync instance definition unavailable')
            dropins=[name+'.d','service.d']+([name.split('@',1)[0]+'@.service.d'] if '@' in name else [])+[part+'-.service.d' for part in ['-'.join(name.removesuffix('.service').split('-')[:i]) for i in range(1,len(name.removesuffix('.service').split('-')))]]
            if any(list((folder/dropin).glob('*.conf')) for folder in locations for dropin in dropins):raise ctl.ControlError('Zsync unit overrides require review')
            raw=bounded_config(path);section=None;commands=[]
            for line in raw.splitlines():
                line=line.strip()
                if not line or line.startswith(('#',';')):continue
                if line.startswith('['):section=line;continue
                if section=='[Service]' and line.startswith('Exec'):
                    if not line.startswith('ExecStart='):raise ctl.ControlError('Additional zsync service commands require review')
                    commands.append(line[len('ExecStart='):])
                if section=='[Service]' and not line.startswith(('ExecStart=','Type=oneshot','TimeoutStartSec=','Nice=')):raise ctl.ControlError('Zsync execution environment requires review')
            if len(commands)!=1 or re.search(r'[$`%\\\x00-\x1f]',commands[0]):raise ctl.ControlError('Dynamic/ambiguous zsync service')
            args=shlex.split(commands[0])
            if len(args)!=3 or not args[0].startswith('/') or Path(args[0]).name not in ('bashclub-zsync','zsync') or args[1]!='-c':raise ctl.ControlError('Unsupported zsync service invocation')
            conf=Path(args[2])
            if not conf.is_absolute() or '..' in conf.parts or conf.as_posix()!=args[2] or conf.suffix!='.conf':raise ctl.ControlError('Invalid zsync service configuration path')
            # Verify program ownership too, without reading/executing its code.
            program=root/args[0].lstrip('/')
            trusted_program(program)
            paths[name]=root/args[2].lstrip('/')
        except Exception as exc:unknown.append({'product':'bashclub-zsync','service':name,'reason':str(exc)})
    return paths,unknown


def discover(datasets,root=Path('/'),run=ctl.command):
    scopes=[];tags={'bashclub:zsync'};configs=[];verified=[]
    services,unknown=service_configs(root,run)
    candidates={p:[] for p in sorted((root/'etc/bashclub').glob('*.conf')) if p.name!='zsync-checkmk.conf'}
    for service,path in services.items():candidates.setdefault(path,[]).append(service)
    if len(candidates)>200:raise ctl.ControlError('Zsync configuration inventory limit')
    for path,service_names in candidates.items():
        try:
            if not service_names and not re.search(r'^\s*(?:target|tag)\s*=',bounded_config(path),re.M):continue
            values=config_values(path)
            if values.get('source','local')!='local':raise ctl.ControlError('Remote zsync source requires adapter review')
            tags.add(values.get('tag','bashclub:zsync'));configs.append(path.name);verified.extend(service_names)
            scopes.append({'kind':'target','dataset':values['target'],'product':'bashclub-zsync','configuration':path.name})
        except Exception as exc:unknown.append({'product':'bashclub-zsync','configuration':path.name,'reason':str(exc)})
    names=[d['name'] for d in datasets]
    for tag in sorted(tags):
        for start in range(0,len(names),200):
            raw=run(['/usr/sbin/zfs','get','-H','-o','name,value',tag,*names[start:start+200]])
            expected=set(names[start:start+200])
            seen=set()
            for line in raw.splitlines():
                fields=line.split('\t')
                if len(fields)!=2 or fields[0] not in expected or fields[0] in seen:raise ctl.ControlError('Invalid zsync property inventory')
                dataset,value=fields;seen.add(dataset)
                if value not in ('-','false','off','no','0'):
                    scopes.append({'kind':'source','dataset':dataset,'product':'bashclub-zsync','tag':tag})
            if seen!=expected:raise ctl.ControlError('Incomplete zsync property inventory')
    return {'scopes':scopes,'unknown':unknown,'configurations':configs,'verified_services':sorted(verified)}


def selected(dataset,scopes,kind=None):
    return [s for s in scopes if (kind is None or s['kind']==kind) and (dataset==s['dataset'] or dataset.startswith(s['dataset']+'/'))]


def zrm_inventory(root=Path('/')):
    """ZFSMR 0.9 schema from verified Preview4 source; no importing its code.

    Read only definitions/managed/guest-sets metadata. Saved guest configurations,
    plans, keys, engine commands and credentials are never exported.
    """
    state=root/'var/lib/pve-zfs-replication-manager';scopes=[];unknown=[];jobs=[]
    if not state.exists():return {'present':False,'scopes':[],'unknown':[],'jobs':[]}
    ctl.Files(state).directory()
    for path in sorted((state/'definitions').glob('*.json'))[:1001]:
        try:
            if len(jobs)>=1000:raise ctl.ControlError('ZFSMR job inventory limit')
            value=ctl.Files(path.parent).read(path.name)
            if value.get('schema_version')!=1 or value.get('id')!=path.stem or not re.fullmatch('zrm-[a-f0-9]{12}',value['id']):raise ctl.ControlError('Unknown ZFSMR definition schema')
            if not all(SAFE.fullmatch(value.get(k,'')) for k in ('source','target')):raise ctl.ControlError('Invalid ZFSMR dataset scope')
            managed=ctl.Files(state/'managed').read(path.name)
            if not managed or any(value[k]!=managed.get(k) for k in ('id','target','guest')):raise ctl.ControlError('ZFSMR definition/managed identity mismatch')
            jobs.append({'id':value['id'],'guest':value['guest'],'source':value['source'],'target':value['target'],'phase':managed.get('phase'),'last_success':managed.get('last_success')})
            for kind in ('source','target'):scopes.append({'kind':kind,'dataset':value[kind],'product':'ZFSMR','job':value['id']})
        except Exception as exc:unknown.append({'product':'ZFSMR','record':path.name,'reason':str(exc)})
    for folder in sorted((state/'guest-sets').glob('*'))[:1000]:
        if not folder.is_dir() or not re.fullmatch(r'(?:qemu|vm|lxc)-[1-9][0-9]{1,8}',folder.name):continue
        for path in sorted(folder.glob('zrm-set-*.json'),reverse=True)[:100]:
            try:
                value=ctl.Files(folder).read(path.name)
                if not SAFE.fullmatch(value.get('target','')) or not isinstance(value.get('disks'),dict):raise ctl.ControlError('Unknown ZFSMR guest-set schema')
                scopes.append({'kind':'target','dataset':value['target'],'product':'ZFSMR','guest_set':path.stem})
                for disk in value['disks'].values():
                    if not SAFE.fullmatch(disk.get('dataset','')):raise ctl.ControlError('Invalid ZFSMR guest-set source')
                    scopes.append({'kind':'source','dataset':disk['dataset'],'product':'ZFSMR','guest_set':path.stem})
            except Exception as exc:unknown.append({'product':'ZFSMR','record':path.name,'reason':str(exc)})
    # A legacy managed job without a schema-1 definition is not silently ignored.
    for path in (state/'managed').glob('*.json'):
        if not (state/'definitions'/path.name).is_file():unknown.append({'product':'ZFSMR','record':path.name,'reason':'legacy job definition missing'})
    return {'present':True,'scopes':scopes,'unknown':unknown,'jobs':jobs}
