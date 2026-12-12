"""Read-only Proxmox guest identity parsing; never create or infer an identity."""
import re
from pathlib import Path


def identity(options):
    values={}
    for member in options.get('meta','').split(','):
        if '=' not in member:continue
        key,value=member.strip().split('=',1)
        if key in ('uid','rtime'):
            if key in values:return None
            values[key]=value
    uid,rtime=values.get('uid',''),values.get('rtime','')
    if not re.fullmatch(r'[a-z2-7]{20}',uid) or not re.fullmatch(r'[0-9]{1,15}',rtime):return None
    return {'uid':uid,'rtime':rtime}


def cluster_identities(root=Path('/etc/pve/nodes')):
    """Include guests without ZFS disks when detecting duplicate identities."""
    index={}
    for node in root.iterdir():
        if not node.is_dir():continue
        for kind,subdir in [('vm','qemu-server'),('lxc','lxc')]:
            for path in (node/subdir).glob('*.conf'):
                if not re.fullmatch(r'[1-9][0-9]{1,8}\.conf',path.name):continue
                ident=config_identity(path)
                if ident:index.setdefault(ident['uid'],[]).append({**ident,'guest':kind,'vmid':int(path.stem),'node':node.name})
    return index


def config_identity(path):
    raw=path.read_text()
    if len(raw)>512000:raise ValueError('Guest config too large')
    options={}
    for line in raw.splitlines():
        if line.startswith('['):break
        if ':' in line and not line.lstrip().startswith('#'):
            key,value=line.split(':',1)
            if key.strip()=='meta' and 'meta' in options:return None
            options[key.strip()]=value.strip()
    return identity(options)
