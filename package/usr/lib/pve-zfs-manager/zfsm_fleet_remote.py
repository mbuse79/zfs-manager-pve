"""Standard-library fleet worker appended to the trusted native SSH helper.

This file is not an independent daemon and never generates host keys. The remote
controller's code arrives over existing native root SSH trust; artifact authority
is additionally checked against a separately root-pinned cluster key.
"""
import base64
import time


def fleet_root():
    return Path('/etc/pve/priv/zfsm-control') if Path('/etc/pve/corosync.conf').exists() else Path('/var/lib/pve-zfs-manager/control')


def fleet_read(path):
    for parent in path.parents:
        meta=parent.lstat()
        if not stat.S_ISDIR(meta.st_mode) or meta.st_uid!=0 or meta.st_mode&0o022:raise ValueError('Unsafe fleet state directory')
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,'rb') as f:
        m=os.fstat(f.fileno())
        if m.st_uid!=0 or not stat.S_ISREG(m.st_mode) or m.st_mode&0o077 or m.st_size>2_000_000:raise ValueError('Unsafe fleet state')
        return json.load(f)


def fleet_quorum():
    if not Path('/etc/pve/corosync.conf').exists():return None
    return membership(json.loads(output(['/usr/bin/pvesh','get','/cluster/status','--output-format','json'])))


def fleet_service_health(units):
    # is-active succeeds if ANY unit is active. Only the exact all-active
    # response is sufficient. Keep per-unit semantics for every other case.
    command=['/usr/bin/systemctl','is-active']
    p=subprocess.run([*command,*units],capture_output=True,text=True,timeout=10)
    if p.returncode==0 and not p.stderr and p.stdout.splitlines()==['active']*len(units):
        return dict.fromkeys(units,'active'), True
    services={}
    ok=True
    for unit in units:
        p=subprocess.run([*command,unit],capture_output=True,text=True,timeout=10)
        services[unit]=p.stdout.strip()
        if p.returncode or not services[unit]:ok=False
    return services,ok


def fleet_probe(target=None):
    node=socket.gethostname().split('.')[0]
    # One package database read and one SSH round trip for both products.
    # Optional partner metadata never authorizes an install or a deletion.
    raw=output(['/usr/bin/dpkg-query','-W','-f=${Package}\t${Status}\t${Version}\n','pve-zfs-*'],(0,1))
    packages={}
    for line in raw.splitlines():
        key, record=line.split('\t',1)
        if key in packages:raise ValueError('Ambiguous package state')
        packages[key]=record
    package=packages.get('pve-zfs-manager','')
    partner=packages.get('pve-zfs-replication-manager','')
    zrm_version=partner.split('\t',1)[1] if partner.startswith('install ok installed\t') else None
    version=package.split('\t',1)[1] if package.startswith('install ok installed\t') else None
    if package and version is None and not package.startswith('deinstall ok config-files\t'):raise ValueError('Unfinished ZFSM package state')
    result={'node':node,'reachable':True,'version':version,'zrm_version':zrm_version,'pve':output(['/usr/bin/pveversion']),
            'audit':output(['/usr/bin/dpkg','--audit']),'build_id':None,'drift':[],'healthy':False,'services':{},'time':int(time.time())}
    if not re.match(r'^pve-manager/9\.\d+\.\d+/',result['pve']):raise ValueError('Native PVE 9.x required')
    roster=fleet_quorum();result['cluster']=roster['identity'] if roster else None
    build=Path('/usr/lib/pve-zfs-manager/BUILD.json')
    if build.is_file():result['build_id']=json.loads(build.read_text()).get('build_id')
    if target:
        for path,sha in target['runtime'].items():
            p=Path('/')/path
            try:
                fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
                with os.fdopen(fd,'rb') as f:
                    m=os.fstat(f.fileno())
                    if not stat.S_ISREG(m.st_mode) or m.st_uid!=0 or m.st_mode&0o022 or m.st_size>16_000_000 or hashlib.sha256(f.read(16_000_001)).hexdigest()!=sha:result['drift'].append(path)
            except OSError:result['drift'].append(path)
    if version:
        commands=[['/usr/bin/python3','/usr/lib/pve-zfs-manager/universal.py','check']]
        ok=True
        for args in commands:
            p=subprocess.run(args,capture_output=True,text=True,timeout=60)
            if p.returncode:ok=False
            result['integration_log']=(p.stdout+p.stderr)[-3000:]
        units=[]
        for unit in ('pveproxy.service','pvedaemon.service','pve-zfs-manager-reconcile.path','pve-zfs-manager-reconcile.timer','pve-zfs-manager-emergency.timer','pve-zfs-manager-update-check.timer','pve-zfs-manager-guest-rules.timer'):
            if unit=='pve-zfs-manager-guest-rules.timer' and not any((Path(prefix)/unit).is_file() for prefix in ('/usr/lib/systemd/system','/lib/systemd/system')):continue
            units.append(unit)
        result['services'],units_ok=fleet_service_health(units)
        if not units_ok:ok=False
        api=Path('/usr/share/perl5/PVE/API2/ZFSSnapshotViewer.pm')
        check=subprocess.run(['/usr/bin/pvesh','get','/nodes/'+node+'/zfsmanager-ro/admin-status','--output-format','json'],capture_output=True,text=True,timeout=30)
        result['healthy']=ok and api.is_file() and check.returncode==0
        if Path('/usr/lib/pve-zfs-manager/zfsm_scheduler.py').is_file():
            try:
                migrated=fleet_read(Path('/var/lib/pve-zfs-manager/scheduler/local.json')).get('enabled')
                if not migrated:result['healthy']=False
            except FileNotFoundError:result['healthy']=False
            result['scheduler_guarded']=bool(result['healthy'] and migrated) if 'migrated' in locals() else False
        try:
            metrics=fleet_read(Path('/var/lib/pve-zfs-manager/cluster-metrics/report.json'))
            result['pools']='; '.join(r['name']+' '+str(round(r['percent'],1))+'% '+r['health'] for r in metrics.get('pools',[]))
        except FileNotFoundError:result['pools']='not yet sampled'
        try:
            replication=fleet_read(Path('/var/lib/pve-zfs-manager/cluster-metrics/native.json'))
            result['replication']={k:replication.get(k) for k in ('native_jobs','busy','external_overlap','generated_at')}
        except FileNotFoundError:result['replication']=None
        try:result['policy_status']=fleet_read(Path('/var/lib/pve-zfs-manager/cluster-metrics/compliance.json'))
        except FileNotFoundError:result['policy_status']=None
        if target:
            known=set(target['runtime'])
            for path in Path('/usr/lib/pve-zfs-manager').rglob('*'):
                relative=path.relative_to('/').as_posix()
                if path.suffix in ('.py','.pm') and relative not in known:result['drift'].append(relative)
    return result


def fleet_verify(receipt,data):
    trust=fleet_read(fleet_root()/'artifact-trust.json')
    raw=base64.b64decode(receipt['manifest'],validate=True);sig=base64.b64decode(receipt['signature'],validate=True)
    meta=json.loads(raw)
    if meta!=receipt['meta'] or meta.get('schema')!=1 or meta.get('validated') is not True:raise ValueError('Invalid release attestation')
    if set(meta)!={'schema','version','build_id','archive_sha256','deb_sha256','runtime','validated'} or not isinstance(meta.get('runtime'),dict) or not meta['runtime'] or len(meta['runtime'])>2000:raise ValueError('Invalid signed manifest schema')
    required={'usr/lib/pve-zfs-manager/zfsm_safety.py','usr/lib/pve-zfs-manager/universal.py','usr/lib/pve-zfs-manager/BUILD.json','usr/lib/pve-zfs-manager/zfs-auto-snapshot','lib/systemd/system/pve-zfs-manager-guest-rules.service','lib/systemd/system/pve-zfs-manager-guest-rules.timer'}
    if not required.issubset(meta['runtime']) or not re.fullmatch(r'[0-9][A-Za-z0-9.+~:-]{0,80}',meta['version']) or not re.fullmatch('[a-f0-9]{40,64}',meta['build_id']):raise ValueError('Incomplete signed runtime/version attestation')
    for path,sha in meta['runtime'].items():
        if not re.fullmatch(r'(?:(?:usr/lib/pve-zfs-manager|usr/sbin)/[A-Za-z0-9_./-]+|lib/systemd/system/pve-zfs-manager-[A-Za-z0-9_.-]+)',path) or '..' in Path(path).parts or not re.fullmatch('[a-f0-9]{64}',sha):raise ValueError('Invalid signed runtime path')
    if len(sig)!=64 or len(data)>MAX_ZIP or hashlib.sha256(data).hexdigest()!=meta['archive_sha256']:raise ValueError('Artifact checksum/signature length failure')
    with tempfile.TemporaryDirectory(prefix='zfsm-trust-') as name:
        root=Path(name)
        (root/'key').write_text(trust['pem']);(root/'sig').write_bytes(sig);(root/'manifest').write_bytes(raw)
        der=subprocess.run(['/usr/bin/openssl','pkey','-pubin','-in',str(root/'key'),'-outform','DER'],capture_output=True,timeout=10)
        if der.returncode or len(der.stdout)!=44 or der.stdout[:12]!=bytes.fromhex('302a300506032b6570032100') or hashlib.sha256(der.stdout).hexdigest()!=trust['fingerprint']:raise ValueError('Pinned signing key mismatch')
        p=subprocess.run(['/usr/bin/openssl','pkeyutl','-verify','-pubin','-inkey',str(root/'key'),'-rawin','-in',str(root/'manifest'),'-sigfile',str(root/'sig')],capture_output=True,timeout=10)
        if p.returncode:raise ValueError('Artifact signature failure')
    return meta


def fleet_verify_installed_deb(deb):
    import tarfile
    p=subprocess.run(['/usr/bin/dpkg-deb','--fsys-tarfile',str(deb)],capture_output=True,timeout=60)
    if p.returncode or len(p.stdout)>MAX_EXPANDED:raise ValueError('Rollback package inventory failed')
    checked=0
    with tarfile.open(fileobj=io.BytesIO(p.stdout)) as archive:
        for member in archive.getmembers():
            name=member.name.removeprefix('./')
            if not member.isfile() or not (name.startswith('usr/lib/pve-zfs-manager/') or name.startswith('usr/sbin/') or name.startswith('lib/systemd/system/pve-zfs-manager-')):continue
            if '..' in Path(name).parts or name.startswith('/') or member.size>16_000_000:raise ValueError('Unsafe rollback runtime inventory')
            wanted=archive.extractfile(member).read();path=Path('/')/name
            fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
            with os.fdopen(fd,'rb') as current:
                m=os.fstat(fd)
                if not stat.S_ISREG(m.st_mode) or m.st_uid!=0 or m.st_mode&0o022 or current.read(16_000_001)!=wanted:raise ValueError('Rollback runtime mismatch: '+name)
            checked+=1
    if checked<10:raise ValueError('Incomplete rollback runtime inventory')


def fleet_restore_cache(source):
    command=['/usr/bin/python3','-c','import sys;sys.path.insert(0,"/usr/lib/pve-zfs-manager");from zfsm_cluster_cache import register;register(sys.argv[1])',str(source)]
    p=subprocess.run(command,capture_output=True,text=True,timeout=120)
    if p.returncode:raise ValueError('Previous distribution cache restore failed')


def installation_state(probe):
    """Keep every safety-relevant field; ignore only observation timestamps/logs."""
    result=dict(probe)
    for key in ('time','integration_log'):result.pop(key,None)
    if isinstance(result.get('replication'),dict):
        result['replication']=dict(result['replication']);result['replication'].pop('generated_at',None)
    return result


def fleet_install(request,data):
    fleet_quorum();lease=fleet_read(fleet_root()/'mutation-lease.json')
    if lease.get('id')!=request['lease'] or lease.get('status')!='held' or lease.get('phase')!='installing' or lease.get('expires',0)<time.time():raise ValueError('Cluster deployment lease invalid')
    approval=fleet_read(fleet_root()/'approved-release.json')
    if approval!=request['receipt']:raise ValueError('Approved release changed')
    meta=fleet_verify(approval,data)
    before=fleet_probe(meta)
    if installation_state(before)!=installation_state(request['expected']):raise ValueError('Target host changed before installation')
    if before['version']:
        if subprocess.run(['/usr/bin/dpkg','--compare-versions',before['version'],'gt',meta['version']]).returncode==0:raise ValueError('Downgrade refused')
    backup=Path('/var/lib/pve-zfs-manager/rollbacks')/request['lease']
    backup.mkdir(mode=0o700,parents=True,exist_ok=False)
    # Config backups are local evidence only. Native replication/storage/HA
    # configuration is never changed or automatically restored by an updater.
    configs={}
    for path in ('/etc/pve/storage.cfg','/etc/pve/replication.cfg','/etc/pve/datacenter.cfg','/etc/pve/ha/resources.cfg','/etc/pve/priv/zfsm-guest-exclusions.json'):
        p=Path(path)
        if p.is_file():configs[path]=base64.b64encode(p.read_bytes()).decode()
    (backup/'configuration.json').write_text(json.dumps(configs));(backup/'configuration.json').chmod(0o600)
    previous=None
    if before['version']:
        # Existing installer registration is root-owned and hash-pinned. Keep
        # the complete previous bundle, not just a dpkg status version string.
        cached=Path('/var/lib/pve-zfs-manager/cluster/bundle')
        registration=fleet_read(cached/('0'*32+'.json'))
        fd=os.open(cached/'package.zip',os.O_RDONLY|os.O_NOFOLLOW)
        with os.fdopen(fd,'rb') as f:
            m=os.fstat(f.fileno())
            if m.st_uid!=0 or m.st_mode&0o077 or m.st_size>MAX_ZIP:raise ValueError('Unsafe previous bundle')
            previous=f.read(MAX_ZIP+1)
        if registration['version']!=before['version'] or hashlib.sha256(previous).hexdigest()!=registration['sha256']:raise ValueError('Verified previous full bundle required for automatic update')
        (backup/'previous.zip').write_bytes(previous);(backup/'previous.zip').chmod(0o600)
        (backup/'previous.json').write_text(json.dumps(registration));(backup/'previous.json').chmod(0o600)
    with tempfile.TemporaryDirectory(prefix='zfsm-fleet-') as name:
        root=Path(name);unpack(data,meta['archive_sha256'],root)
        deb=root/('pve-zfs-manager_'+meta['version']+'_all.deb')
        if hashlib.sha256(deb.read_bytes()).hexdigest()!=meta['deb_sha256'] or output(['/usr/bin/dpkg-deb','-f',str(deb),'Package'])!='pve-zfs-manager' or output(['/usr/bin/dpkg-deb','-f',str(deb),'Version'])!=meta['version']:raise ValueError('Unexpected signed package')
        log=[]
        try:
            # Keep the existing driver's dependency/preflight restrictions. Its
            # same-version guard is bypassed only for root-approved hash drift
            # repair: first check, then exact package reinstall under dpkg locks.
            args=['/usr/bin/python3',str(root/'install_driver.py'),'--lang','en']
            for command in ([*args,'--check-only'],args):
                p=subprocess.run(command,capture_output=True,text=True,timeout=660,env={**os.environ,'ZFSM_CLUSTER_LEASE':request['lease']});log.append((p.stdout+p.stderr)[-16000:])
                if p.returncode:raise ValueError('Validated installer failed')
            if before['version']==meta['version'] and before.get('drift'):
                p=subprocess.run(['/usr/bin/dpkg','-i',str(deb)],capture_output=True,text=True,timeout=300);log.append((p.stdout+p.stderr)[-16000:])
                if p.returncode:raise ValueError('Exact-version package repair failed')
            after=fleet_probe(meta)
            if after['version']!=meta['version'] or after['build_id']!=meta['build_id'] or after['drift'] or not after['healthy']:raise ValueError('Post-update runtime/service/API validation failed')
            cached=Path('/var/lib/pve-zfs-manager/artifacts')/meta['archive_sha256']
            cached.mkdir(mode=0o700,parents=True,exist_ok=True)
            archive=cached/'package.zip'
            if archive.exists():
                if archive.is_symlink() or hashlib.sha256(archive.read_bytes()).hexdigest()!=meta['archive_sha256']:raise ValueError('Immutable artifact cache collision')
            else:
                fd=os.open(archive,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
                with os.fdopen(fd,'wb') as f:f.write(data);f.flush();os.fsync(f.fileno())
            (cached/'receipt.json').write_text(json.dumps(approval));(cached/'receipt.json').chmod(0o600)
            (backup/'result.json').write_text(json.dumps({'status':'installed','after':after}));(backup/'result.json').chmod(0o600)
            return {'ok':True,'after':after,'log':'\n'.join(log)}
        except Exception as exc:
            rolled_back=False;rollback_error=None
            if previous:
                try:
                    old=root/'previous';old.mkdir();unpack(previous,registration['sha256'],old)
                    olddeb=old/('pve-zfs-manager_'+before['version']+'_all.deb')
                    if hashlib.sha256(olddeb.read_bytes()).hexdigest()!=registration['deb_sha256']:raise ValueError('Rollback package digest mismatch')
                    p=subprocess.run(['/usr/bin/dpkg','-i',str(olddeb)],capture_output=True,text=True,timeout=300);log.append((p.stdout+p.stderr)[-16000:])
                    restored=fleet_probe()
                    if p.returncode==0:fleet_verify_installed_deb(olddeb);fleet_restore_cache(old)
                    rolled_back=p.returncode==0 and restored['version']==before['version'] and restored['healthy']
                    if not rolled_back:raise ValueError('Rollback health verification failed')
                except Exception as err:rollback_error=str(err)
            result={'ok':False,'error_detail':str(exc),'rolled_back':rolled_back,'rollback_error':rollback_error,'log':'\n'.join(log)}
            (backup/'result.json').write_text(json.dumps(result));(backup/'result.json').chmod(0o600)
            return result


def fleet_rollback_info(transaction):
    if not re.fullmatch('[a-f0-9]{32}',transaction):raise ValueError('Invalid rollback transaction')
    root=Path('/var/lib/pve-zfs-manager/rollbacks')/transaction
    meta=fleet_read(root/'previous.json');result=fleet_read(root/'result.json')
    return {'transaction':transaction,'previous':meta,'result':result,'current':fleet_probe()}


def fleet_rollback(request):
    fleet_quorum();lease=fleet_read(fleet_root()/'mutation-lease.json')
    if lease.get('id')!=request['lease'] or lease.get('kind')!='rollback' or lease.get('phase')!='rolling-back' or lease.get('status')!='held':raise ValueError('Rollback lease required')
    evidence=fleet_rollback_info(request['transaction'])
    if evidence['previous']!=request['previous']:raise ValueError('Previous package changed')
    root=Path('/var/lib/pve-zfs-manager/rollbacks')/request['transaction']
    fd=os.open(root/'previous.zip',os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,'rb') as f:
        m=os.fstat(f.fileno())
        if m.st_uid!=0 or m.st_mode&0o077 or m.st_size>MAX_ZIP:raise ValueError('Unsafe rollback bundle')
        data=f.read(MAX_ZIP+1)
    meta=evidence['previous']
    with tempfile.TemporaryDirectory(prefix='zfsm-rollback-') as name:
        target=Path(name);unpack(data,meta['sha256'],target)
        deb=target/('pve-zfs-manager_'+meta['version']+'_all.deb')
        if hashlib.sha256(deb.read_bytes()).hexdigest()!=meta['deb_sha256']:raise ValueError('Rollback package digest mismatch')
        p=subprocess.run(['/usr/bin/dpkg','-i',str(deb)],capture_output=True,text=True,timeout=600,env={**os.environ,'ZFSM_CLUSTER_LEASE':request['lease']})
        after=fleet_probe()
        if p.returncode or after['version']!=meta['version'] or not after['healthy']:raise ValueError('Rollback health failed: '+(p.stdout+p.stderr)[-3000:])
        fleet_verify_installed_deb(deb);fleet_restore_cache(target)
    return {'ok':True,'after':after,'rolled_back_to':meta['version']}


def fleet_main():
    try:
        if os.geteuid()!=0:raise ValueError('Root required')
        mode=sys.argv[1];request=json.loads(sys.argv[2])
        if mode=='probe':result=fleet_probe(request.get('target'))
        elif mode=='recovery-probe':
            result=fleet_probe();lease=request['lease'];result['owner_alive']=False
            if lease['owner']==result['node']:
                try:
                    statline=Path('/proc')/str(int(lease['pid']))/'stat'
                    result['owner_alive']=statline.read_text().split(') ',1)[1].split()[19]==lease['process_start']
                except FileNotFoundError:pass
            fd=os.open('/run/lock/pve-zfs-manager-fleet.lock',os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
            try:
                try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB);result['transaction_active']=False
                except BlockingIOError:result['transaction_active']=True
            finally:os.close(fd)
            for path in Path('/proc').glob('[0-9]*/cmdline'):
                try:parts=path.read_bytes().split(b'\0')
                except (FileNotFoundError,PermissionError,ProcessLookupError):continue
                if not parts:continue
                exe=Path(parts[0].decode(errors='replace')).name
                if exe in ('dpkg','apt','apt-get') or (exe=='zfs' and len(parts)>1 and parts[1] in (b'destroy',b'snapshot',b'rollback',b'set',b'inherit',b'send',b'recv',b'receive')):result['transaction_active']=True
        elif mode=='bundle':
            sha=request['sha256']
            if not re.fullmatch('[a-f0-9]{64}',sha):raise ValueError('Invalid artifact hash')
            p=Path('/var/lib/pve-zfs-manager/artifacts')/sha/'package.zip'
            fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
            with os.fdopen(fd,'rb') as f:
                m=os.fstat(f.fileno())
                if m.st_uid!=0 or m.st_mode&0o077 or m.st_size>MAX_ZIP:raise ValueError('Unsafe artifact cache')
                data=f.read(MAX_ZIP+1)
            if hashlib.sha256(data).hexdigest()!=sha:raise ValueError('Artifact integrity failure')
            result={'archive':base64.b64encode(data).decode()}
        elif mode=='rollback-info':result=fleet_rollback_info(request['transaction'])
        elif mode in ('install','rollback'):
            fd=os.open('/run/lock/pve-zfs-manager-fleet.lock',os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
            try:
                m=os.fstat(fd)
                if not stat.S_ISREG(m.st_mode) or m.st_uid!=0 or m.st_mode&0o077:raise ValueError('Unsafe target lock')
                fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
                result=fleet_install(request,sys.stdin.buffer.read(MAX_ZIP+1)) if mode=='install' else fleet_rollback(request)
            finally:os.close(fd)
        else:raise ValueError('Unknown fleet worker operation')
        print(json.dumps(result))
    except Exception as exc:
        print(json.dumps({'error':str(exc)}));raise SystemExit(1)
