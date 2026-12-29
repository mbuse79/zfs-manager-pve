#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Separate public release entry point. No fetch, no upload, no signing."""
import os,sys,stat,subprocess as sp,time,tempfile,shutil,io,zipfile,tarfile,json,re
from pathlib import Path as P
HERE=P(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import source_offer as so
import channels as ch
need=so.need
# Independent, reviewed trust roots, never supplied by a caller or the bundle.
FINAL_KEY=b'-----BEGIN PUBLIC KEY-----\nMCowBQYDK2VwAyEAwuLYRIrLOQW61/3Dj+fOqLwcnOmeVEU9K8hh5cdylsM=\n-----END PUBLIC KEY-----\n'
MAINTAINERS={'pve-zfs-manager': 'BuMaVory Project <bumavory@buse.rocks>', 'pve-zfs-replication-manager': 'BuMaVory Project <bumavory@buse.rocks>'}
TOOLS=('source_offer.py','channels.py','release_gate.py','normal_payload.py','full_payload_check.py')
def regular(p):
    need(p.is_file() and not p.is_symlink() and p.stat().st_nlink==1,'missing or linked evidence')
    return p.read_bytes()
def trust():
    need(FINAL_KEY and so.REVIEW_KEY,'independent authority missing')
    keys=[]
    for key in (FINAL_KEY,so.REVIEW_KEY):
        der=sp.check_output(['/usr/bin/openssl','pkey','-pubin','-outform','DER'],input=key,timeout=10,stderr=sp.DEVNULL)
        need(len(der)==44 and der[:12]==bytes.fromhex('302a300506032b6570032100'),'expected Ed25519')
        keys.append(der)
    need(keys[0]!=keys[1],'one authority cannot approve twice')
def signed(folder,name):
    body=regular(folder/name)
    trust()
    so.signature(body,regular(folder/(name+'.sig')),FINAL_KEY)
    return so.parse(body)
def recent(record,expected,now):
    issued=record.get('issued');expires=record.get('expires')
    need(type(issued) is int and type(expires) is int and issued<=now<expires<=issued+86400,'expired or future approval')
    need(so.canonical(record)==so.canonical(dict(expected,issued=issued,expires=expires)),'evidence mismatch')
def check_identity(product,version,commit,manifest):
    need(manifest['product']==product and manifest['version']==version and manifest['commit']==commit,'wrong release identity')
    need(re.fullmatch('[a-f0-9]{40}',commit) and len(set(commit))>6,'invalid commit')
def availability(info,contact):
    return dict(purpose='anonymous-source-check-v2',product=info['product'],version=info['version'],commit=info['commit'],
        url=info['url'],archive_sha256=info['sha'],manifest_sha256=info['build'],contact=contact,
        anonymous_https=True,no_charge=True,redirects_verified=True,contact_verified=True,download_rehashed=True)
def binding(info,files,binary,distribution=None):
    return dict(purpose='final-review-v2',product=info['product'],version=info['version'],commit=info['commit'],
        source_sha256=info['sha'],manifest_sha256=info['build'],artifact_sha256=so.digest(binary),
        distribution_sha256=so.digest(distribution) if distribution is not None else None,
        rendered={name:so.digest(data) for name,data in sorted(files.items())},
        rebuilt_equal=True,privacy_reviewed=True,rights_reviewed=True,practice_passed=True,independent_review=True)
def prepare(folder,product,version,commit):
    need(product in so.PRODUCTS and folder.is_dir() and not folder.is_symlink(),'invalid evidence directory')
    src=folder/'source'
    m=so.parse(regular(folder/'release.json'))
    check_identity(product,version,commit,m)
    info=so.verify(m,product,version,src,folder/'source.zip',regular(folder/'release.json.sig'),regular(folder/'release.json.commit'))
    for name in TOOLS:
        need(regular(src/name)==regular(HERE/name),'different gate source')
    trust()
    recent(signed(folder,'availability.json'),availability(info,m['contact']),int(time.time()))
    if product!=ch.I:
        maint=MAINTAINERS.get(product)
        need(maint and re.fullmatch(r'[A-Za-z0-9 .,+-]+ <[a-zA-Z0-9._+-]+@[a-zA-Z0-9.-]+[.][a-z]+>',maint)
             and not any(x in maint.lower() for x in ('example.','.test>','.invalid>','.local>','.internal>')),'maintainer missing')
        files=ch.rendered(src,product,info)
        files['BUILD.json']=so.canonical(dict(schema=1,version=version,build_id=commit))+b'\n'
    else:files={**{name:regular(src/name) for name in so.INSTALLER_RELEASE_MEMBERS},'SOURCE-OFFER.json':so.canonical(info)}
    return info,files
def verify_payload(product,version,commit,blob,files):
    if product==ch.I:
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            seen=set()
            for item in z.infolist():
                n=item.filename
                need(n not in seen and n==P(n).as_posix() and not n.startswith('/') and '..' not in P(n).parts and '\\' not in n and stat.S_ISREG(item.external_attr>>16) and not n.lower().endswith('.deb'),'unsafe installer member')
                need(n in files and stat.S_IMODE(item.external_attr>>16)==(0o755 if n=='install.sh' else 0o644) and z.read(n)==files[n],'installer source/notice/mode drift')
                seen.add(n)
            need(seen==set(files)==set(so.INSTALLER_RELEASE_MEMBERS)|{'SOURCE-OFFER.json'} and z.testzip() is None,'installer inventory mismatch')
        return
    with tempfile.TemporaryDirectory() as temp:
        f=P(temp)/'candidate.deb';f.write_bytes(blob)
        def dpkg(*a):return sp.check_output(['/usr/bin/dpkg-deb',*a],timeout=30)
        for k,v in [('Package',product),('Version',version),('Maintainer',MAINTAINERS[product])]:
            need(dpkg('-f',f,k).decode().strip()==v,'wrong package identity')
        prefix='usr/lib/'+product+'/'
        expected={prefix+n:b for n,b in files.items()};seen=set()
        with tarfile.open(fileobj=io.BytesIO(dpkg('--fsys-tarfile',f))) as tar:
            for item in tar:
                n=item.name.removeprefix('./')
                if item.isdir() and n in ('.',''):continue
                need(n not in seen and n==P(n).as_posix() and not n.startswith('/') and '..' not in P(n).parts and (item.isdir() or item.isfile()),'ambiguous package')
                seen.add(n)
                if n in expected:need(item.isfile() and tar.extractfile(item).read()==expected[n],'channel mismatch')
                if n==prefix+'BUILD.json':
                    build=json.loads(tar.extractfile(item).read())
                    need(build.get('build_id')==commit and build.get('version')==version,'build id mismatch')
        need(set(expected)|{prefix+'BUILD.json'}<=seen,'missing channel or build')
def check(folder,product,version,commit,distribution=None):
    info,files=prepare(folder,product,version,commit)
    binary=regular(folder/('installer.zip' if product==ch.I else 'product.deb'))
    recent(signed(folder,'receipt.json' if distribution is None else 'distribution.json'),binding(info,files,binary,distribution),int(time.time()))
    verify_payload(product,version,commit,binary,files)
    if product!=ch.I:
        # Full source-to-payload binding beyond the rendered API/UI/CLI subset.
        # This draft requires the canonical package/ source, never silently accepts
        # the historical manager build script or an RC4 lab-only package.
        import normal_payload as normal
        expected=normal.expected(folder/'source',product,version,MAINTAINERS[product],commit,files)
        raw_commit=regular(folder/'release.json.commit')
        need(so.git_object(b'commit',raw_commit).hex()==commit,'wrong build epoch source')
        with tempfile.TemporaryDirectory() as temp:
            path=P(temp)/'candidate.deb'
            path.write_bytes(binary)
            normal.check(path,expected,normal.commit_epoch(raw_commit))
    return binary
def checkout_commit(root):
    env={'PATH':'/usr/bin:/bin','GIT_CONFIG_GLOBAL':'/dev/null','GIT_CONFIG_NOSYSTEM':'1','GIT_NO_LAZY_FETCH':'1'}
    return sp.check_output(['/usr/bin/git','-C',root,'rev-parse','--verify','HEAD'],env=env,text=True,timeout=10).strip()
def publish_local(folder,product,version,commit,dest):
    # Promote exactly the bytes reviewed in quarantine, never execute a supplied builder.
    data=check(folder,product,version,commit)
    need(not dest.exists() and not dest.is_symlink() and dest.parent.is_dir(),'output collision')
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        f=P(tmp)/'verified';f.write_bytes(data);os.link(f,dest)
def main(args):
    action,product,version,path=args
    need(action in ('verify','public','render'),'unknown mode')
    commit=checkout_commit(HERE)
    folder=P(path)
    if action=='verify':check(folder,product,version,commit)
    elif action=='render':
        info,files=prepare(folder,product,version,commit)
        # No package is written. Emit a bounded staging map for an independent builder.
        import base64
        sys.stdout.buffer.write(so.canonical({n:base64.b64encode(b).decode('ascii') for n,b in files.items()}))
        return
    else:
        ext='.zip' if product==ch.I else '_all.deb'
        need(re.fullmatch(r'[0-9]+(?:\.[0-9]+){2}(?:-[a-z]+[0-9]+)?',version) and product in so.PRODUCTS,'unsupported release')
        publish_local(folder,product,version,commit,HERE/(product+'_'+version+ext))
    print('Local evidence verified. No publication performed.')
if __name__=='__main__':
    try:main(sys.argv[1:])
    except Exception:sys.exit('BLOCK: public release evidence absent, stale or inconsistent')
