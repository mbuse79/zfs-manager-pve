#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Offline review. No publisher, remote lookup or production approvals."""
import subprocess, tempfile, hashlib, json, re, sys, stat, zipfile
from pathlib import Path
PRODUCTS={'pve-zfs-manager':'manager_patch.py','pve-zfs-replication-manager':'dashboard.js','installer':None}
INSTALLER_RELEASE_MEMBERS=('LICENSE','THIRD_PARTY_NOTICES.md','NOTICE-SUPPLEMENT.md','PROVENANCE.md','README.md','install.sh','installer.py','planner.py','lab.py','fixture.py','events.py','fleet_lab.py')
REPOSITORIES={'pve-zfs-manager': 'mbuse79/zfs-manager-pve', 'pve-zfs-replication-manager': 'mbuse79/zfs-replication-manager-pve'}
# Pin the independent reviewer before freezing sources. Never accept a key from the manifest.
REVIEW_KEY=b'-----BEGIN PUBLIC KEY-----\nMCowBQYDK2VwAyEA4e6qS9iMvduatsq2cWWBLCMN96sD7LoVLsTrS4SBzyk=\n-----END PUBLIC KEY-----\n'
CONTACTS={'pve-zfs-manager': 'https://github.com/mbuse79/zfs-manager-pve/issues', 'pve-zfs-replication-manager': 'https://github.com/mbuse79/zfs-replication-manager-pve/issues'}
def signature(raw,sig,key=None):
    if key is None:key=REVIEW_KEY
    need(key is not None and len(sig)==64,'independent Ed25519 approval absent')
    with tempfile.TemporaryDirectory() as t:
        p=Path(t)
        for name,data in [('review.pub',key),('manifest',raw),('approval',sig)]:
            (p/name).write_bytes(data)
        subprocess.run(['/usr/bin/openssl','pkeyutl','-verify','-pubin','-inkey','review.pub','-rawin','-in','manifest','-sigfile','approval'],cwd=t,check=True,timeout=10,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
ORIGIN='https://github.com/'
FIELDS={'product','version','commit','archive_sha256','url','contact','repository','free_public_download','source_reviewed','rights_reviewed','build_inputs_reviewed'}
def need(ok,why):
    if not ok: raise ValueError(why)
def digest(b):return hashlib.sha256(b).hexdigest()
def canonical(x):return json.dumps(x,sort_keys=True,separators=(',',':'),ensure_ascii=True).encode()
def parse(raw):
    obj=json.loads(raw)
    need(type(obj) is dict and raw==canonical(obj),'noncanonical or duplicate fields')
    return obj
def inventory(folder):
    need(folder.is_dir() and not folder.is_symlink(),'missing source')
    result={}
    for f in folder.rglob('*'):
        need(not f.is_symlink() and (f.is_file() or f.is_dir()),'unsafe source')
        if f.is_file():
            n=f.relative_to(folder).as_posix()
            need(not set(Path(n).parts)&{'.git','__pycache__','.ssh','.env'} and not n.endswith(('.deb','.pyc','.key','.pem')),'unapproved input')
            result[n]=(f,stat.S_IMODE(f.stat().st_mode))
    return result
def git_object(kind,body):
    return hashlib.sha1(kind+b' '+str(len(body)).encode()+b'\0'+body).digest()
def git_tree(folder):
    # Reconstruct only normal files and directories using Git's byte ordering.
    entries=[]
    for p in sorted(folder.iterdir(),key=lambda f:f.name.encode()+(b'/' if f.is_dir() else b'')):
        if p.is_dir():
            mode=b'40000';oid=git_tree(p)
        else:
            mode=b'100755' if p.stat().st_mode & 0o111 else b'100644'
            oid=git_object(b'blob',p.read_bytes())
        entries.append(mode+b' '+p.name.encode()+b'\0'+oid)
    return git_object(b'tree',b''.join(entries))
def git_identity(folder,commit,expected):
    need(git_object(b'commit',commit).hex()==expected,'different commit')
    need(commit.startswith(b'tree '+git_tree(folder).hex().encode()+b'\n'),'different Git tree')
def compare_tree(folder,archive):
    files=inventory(folder)
    required={'README.md','LICENSE','source_offer.py','THIRD_PARTY_NOTICES.md'}
    need(required<=files.keys(),'incomplete source')
    with zipfile.ZipFile(archive) as z:
        need(len(z.infolist())==len(files) and set(z.namelist())==set(files),'archive inventory')
        for i in z.infolist():
            f,mode=files[i.filename]
            need(i.external_attr>>16==stat.S_IFREG|mode and i.file_size==f.stat().st_size and z.read(i)==f.read_bytes(),'source drift')
def verify_structure(product,version,folder,archive,commit_bytes,c):
    compare_tree(folder,archive)
    git_identity(folder,commit_bytes,c)
    need((folder/'source_offer.py').read_bytes()==Path(__file__).read_bytes(),'generator drift')
    if product=='pve-zfs-manager' and (folder/'build_deb.sh').is_file():
        need({'debian/copyright','src/manager_patch.py','src/zfsm_cli.py','src/PVE/API2/ZFSSnapshotViewer.pm'}<=inventory(folder).keys(),'manager sources')
        need((folder/'build_deb.sh').read_text().splitlines().count("PACKAGE_VERSION='"+version+"'")==1,'manager version')
    elif PRODUCTS[product]:
        need({'build.py','copyright','package/DEBIAN/control','package/usr/lib/'+product+'/'+PRODUCTS[product]}<=inventory(folder).keys(),'missing product files')
        ctl=(folder/'package/DEBIAN/control').read_text().splitlines()
        for key,val in [('Package',product),('Version',version)]:
            need([s for s in ctl if s.startswith(key+':')]==[key+': '+val],'package binding')
        contacts=[v for v in ctl if v.startswith('Maintainer: ')]
        need(len(contacts)==1 and re.fullmatch(r'Maintainer: [^<>]+ <[A-Za-z0-9._+-]+@[A-Za-z0-9.-]+[.][a-z]{2,}>',contacts[0]) and not any(w in contacts[0].lower() for w in ('.invalid','example.','localhost','.local>','.internal>')),'unconfirmed maintainer')
    else:
        need(set(INSTALLER_RELEASE_MEMBERS)<=inventory(folder).keys(),'installer sources and notices')

def verify(m,product,version,folder,archive,sig,commit):
    need(set(m)==FIELDS and product in PRODUCTS and m['product']==product,'product or schema')
    repo=REPOSITORIES.get(product)
    need(repo and repo==m['repository'] and re.fullmatch(r'[A-Za-z0-9-]+/[A-Za-z0-9_-]+',repo),'unconfirmed repository')
    need(m['version']==version and re.fullmatch(r'[0-9]+(?:\.[0-9]+){2}(?:-[a-z]+[0-9]+)?',version),'unapproved version')
    need(all(m[k] is True for k in ('free_public_download','source_reviewed','rights_reviewed','build_inputs_reviewed')),'review incomplete')
    need(m['contact'] and CONTACTS.get(product)==m['contact']==ORIGIN+repo+'/issues','unverified public project contact')
    c=m['commit'];h=m['archive_sha256']
    need(re.fullmatch('[a-f0-9]{40}',c) and len(set(c))>6,'commit')
    need(re.fullmatch('[a-f0-9]{64}',h) and not archive.is_symlink() and digest(archive.read_bytes())==h,'archive hash')
    url=ORIGIN+repo+'/releases/download/source-'+c+'/'+product+'-'+version+'-'+h+'.zip'
    need(m['url']==url,'unapproved URL')
    verify_structure(product,version,folder,archive,commit,c)
    signature(canonical(m),sig)
    return dict(url=url,sha=h,version=version,commit=c,product=product,build=digest(canonical(m)))
def component(product,info=None):
    need(PRODUCTS.get(product),'not a GUI product')
    de="zfsLanguage.indexOf('de') === 0" if product=='pve-zfs-manager' else 'de'
    name='zfsm' if product=='pve-zfs-manager' else 'zrm'
    if info is None:
        body="""return {xtype:'component',itemId:'ITEM-source-offer',dock:'top',padding:9,
        html:de ? '<strong>Quellcode · Prüffassung</strong> — Noch kein freigegebener Download.' :
        '<strong>Source code · Review build</strong> — No approved download yet.'};"""
    else:
        # Metadata is restricted to ASCII identifiers. No HTML interpolation from APIs.
        need(info['product']==product and set(info)=={'url','sha','build','commit','version','product'},'binding')
        repo=REPOSITORIES[product]
        need(re.fullmatch(r'[0-9]+(?:\.[0-9]+){2}(?:-[a-z]+[0-9]+)?',info['version']) and
             all(re.fullmatch('[0-9a-f]{64}',info[k]) for k in ('sha','build')) and re.fullmatch('[0-9a-f]{40}',info['commit']),'unsafe metadata')
        need(info['url']==ORIGIN+repo+'/releases/download/source-'+info['commit']+'/'+product+'-'+info['version']+'-'+info['sha']+'.zip','unsafe URL')
        body="""var source=DATA;
        return {xtype:'container',itemId:'ITEM-source-offer',dock:'top',padding:9,layout:'anchor',items:[
          {xtype:'button',itemId:'ITEM-source-download',text:de?'Vollständigen Quellcode kostenlos herunterladen':'Download complete source code free of charge',
           handler:function(){window.open(source.url,'_blank','noopener,noreferrer');}},
          {xtype:'component',html:'<div style="overflow-wrap:anywhere;white-space:normal">Version '+source.version+
          ' · SHA-256 <code>'+source.sha+'</code> · Build <code>'+source.build+'</code></div>'}
        ]};""".replace('DATA',canonical(info).decode())
    return "dockedItems:[(function(de){ /* SOURCE-OFFER */\n        "+body.replace('ITEM',name)+"\n    })("+de+")],"
def inject(text,product,info=None):
    marker="itemId: 'zfsmanager-readonly'," if product=='pve-zfs-manager' else "itemId:'zrm-dashboard',iconCls:'fa fa-refresh',"
    if info is not None and '/* SOURCE-OFFER */' in text:
        template=inject(marker,product)
        need(text.count(template)==1,'review template drift')
        text=text.replace(template,marker)
    need(text.count(marker)==1 and '/* SOURCE-OFFER */' not in text,'unexpected GUI structure')
    pad='                ' if product=='pve-zfs-manager' else '        '
    return text.replace(marker,marker+'\n'+pad+component(product,info).replace('\n','\n'+pad))
def validate_release(product,version,folder,archive,manifest):
    m=parse(manifest.read_bytes())
    sig=manifest.with_name(manifest.name+'.sig')
    need(sig.is_file() and not sig.is_symlink(),'signed review missing')
    obj=manifest.with_name(manifest.name+'.commit')
    need(obj.is_file() and not obj.is_symlink(),'missing local commit evidence')
    info=verify(m,product,version,folder,archive,sig.read_bytes(),obj.read_bytes())
    if not PRODUCTS[product]:return canonical(info)
    import channels
    return inject((channels.runtime(folder,product)/PRODUCTS[product]).read_text(),product,info).encode()
if __name__=='__main__':
    sys.exit('BLOCK: standalone rendering disabled. Use the independent release gate.')
