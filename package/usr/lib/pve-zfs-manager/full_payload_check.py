#!/usr/bin/env python3
"""Offline review: verify complete DEB tar inventories against an exact source archive.
No package install, no network, no release authorization. Future normal generation needs review.
"""
import argparse, hashlib, io, json, pathlib, stat, subprocess, tarfile, zipfile
P=pathlib.Path
def need(ok,msg):
    if not ok: raise ValueError(msg)
def sha(b): return hashlib.sha256(b).hexdigest()
def normalized(n):
    n=n.removeprefix('./').rstrip('/')
    need(n and all(x not in ('','..','.') for x in n.split('/')) and not n.startswith('/') and '\\' not in n and not any(ord(c)<32 for c in n),'unsafe path')
    return n
def source_expect(path,generated):
    result={'data':{},'control':{}}
    with zipfile.ZipFile(path) as z:
        seen=set(); manifest={}
        for i in z.infolist():
            n=normalized(i.filename); m=i.external_attr>>16
            need(n not in seen and stat.S_ISREG(m) and stat.S_IMODE(m) in (0o644,0o755) and i.file_size<=16*1024*1024,'unsafe ZIP member')
            seen.add(n); raw=z.read(i); manifest[n]=sha(raw)
            if n.startswith('package/'):
                n=n[len('package/'):]; k='data'
                if n.startswith('DEBIAN/'):k='control';n=n[len('DEBIAN/'):]
                need(n not in result[k],'duplicate payload');result[k][n]=(stat.S_IMODE(m),raw)
        expected={}
        for row in z.read('CONTENTS.sha256').decode().splitlines():
            h,n=row.split('  ',1); need(n not in expected,'duplicate manifest');expected[n]=h
        manifest.pop('CONTENTS.sha256')
        need(expected==manifest,'source member manifest mismatch')
    for kind,name,mode,data in generated:
        need(kind in result and normalized(name)==name and name not in result[kind] and mode in (0o644,0o755),'unsafe generated payload')
        result[kind][name]=(mode,data)
    return result
def expected_dirs(files):
    d={''}
    for path in files:
        p=P(path).parent
        while str(p)!='.':d.add(p.as_posix());p=p.parent
    return d
def compare_tar(stream,expected,epoch=None):
    seen=set(); dirs=set(); files={}
    with tarfile.open(fileobj=stream,mode='r:*') as a:
        for i in a:
            n='' if i.name in ('.','./') else normalized(i.name)
            need(n not in seen and i.uid==0 and i.gid==0 and not i.pax_headers,'duplicate, non-root or extended metadata')
            seen.add(n)
            need(epoch is None or i.mtime==epoch,'mtime mismatch')
            if i.isdir():
                need(i.mode==0o755 and n in expected_dirs(expected),'unexpected directory or mode')
                dirs.add(n)
            else:
                need(i.isfile() and n in expected and i.mode==expected[n][0],'unexpected file, type or mode: '+n)
                need(i.size==len(expected[n][1]),'length differs: '+n)
                f=a.extractfile(i); raw=f.read()
                need(raw==expected[n][1],'byte mismatch: '+n)
                files[n]=sha(raw)
    need(set(files)==set(expected) and dirs==expected_dirs(expected),'inventory mismatch')
    return {'file_count':len(files),'directory_count':len(dirs),'inventory_sha256':sha(json.dumps(files,sort_keys=True,separators=(',',':')).encode())}
def check(deb,expected,epoch):
    out={}
    for kind,flag in [('data','--fsys-tarfile'),('control','--ctrl-tarfile')]:
        # RC4 and expected normal packages are small. Fail closed on oversized tar.
        proc=subprocess.Popen(['/usr/bin/dpkg-deb',flag,str(deb)],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
        try:
            raw=proc.stdout.read(64*1024*1024+1)
            need(len(raw)<=64*1024*1024,'tar cap')
            need(proc.wait(timeout=10)==0,'dpkg-deb failed')
            out[kind]=compare_tar(io.BytesIO(raw),expected[kind],epoch)
        finally:
            if proc.poll() is None:proc.kill();proc.wait()
            proc.stdout.close()
    return out
def main():
    a=argparse.ArgumentParser();a.add_argument('rc4',type=P);args=a.parse_args()
    base=args.rc4; br=(base/'BINDINGS.json').read_bytes()
    need(sha(br)=='fea504dd8e984dc653d1c0dc977c3c887dc99f6042a070643536727a37449a1a','unexpected bindings')
    b=json.loads(br)
    for name in ('pve-zfs-manager','pve-zfs-replication-manager'):
        p=b['products'][name]; src=base/p['source_archive'];deb=base/p['package']
        need(sha(src.read_bytes())==p['source_archive_sha256'] and sha(deb.read_bytes())==p['package_sha256'],'unexpected input hash')
        metadata={k:p[k] for k in ('schema','product','version','build_id','git_tree','source_sha256','channel')}
        build=(json.dumps(metadata,sort_keys=True,separators=(',',':'))+'\n').encode()
        need(sha(build)==p['build_json_sha256'],'generated BUILD hash mismatch')
        exp=source_expect(src,[('data','usr/lib/'+name+'/BUILD.json',0o644,build)])
        report=check(deb,exp,1798416000)
        print(json.dumps({'product':name,'scope':'internal RC4 only','manifest':report},sort_keys=True))
if __name__=='__main__':main()
