"""Public 1.2 installer verifies actual Ed25519 signatures before bootstrap."""
import hashlib,io,json,subprocess
from pathlib import Path
import pytest
ROOT=Path(__file__).resolve().parents[1]


@pytest.mark.parametrize('case',['valid-check','valid-install','wrong-key','tampered-manifest','tampered-bootstrap','http','valid-download','tampered-zip'])
def test_release_signature_and_bootstrap_chain(tmp_path,monkeypatch,capsys,case):
    script=(ROOT/'quick-install-1.2.0.sh').read_text();code=script.split("<<'PYQUICK'\n",1)[1].rsplit('\nPYQUICK',1)[0]
    ns={'__name__':'fixture'};exec(compile(code,'quick-install','exec'),ns)
    key=tmp_path/'key';pub=tmp_path/'pub';manifest=tmp_path/'manifest';sig=tmp_path/'sig'
    real_run=subprocess.run
    real_run(['openssl','genpkey','-algorithm','ED25519','-out',str(key)],check=True,capture_output=True)
    real_run(['openssl','pkey','-in',str(key),'-pubout','-out',str(pub)],check=True,capture_output=True)
    der=subprocess.check_output(['openssl','pkey','-pubin','-in',str(pub),'-outform','DER'])
    ns['KEY_PIN']=hashlib.sha256(der).hexdigest() if case!='wrong-key' else '0'*64
    archive=b'fixture archive'
    archive_sha=hashlib.sha256(archive).hexdigest() if case in ('valid-download','tampered-zip') else 'b'*64
    meta={'version':'1.2.0','validated':True,'build_id':'a'*40,'archive_sha256':archive_sha}
    manifest.write_text(json.dumps(meta))
    real_run(['openssl','pkeyutl','-sign','-inkey',str(key),'-rawin','-in',str(manifest),'-out',str(sig)],check=True,capture_output=True)
    boot=(ROOT/'bootstrap-1.2.0.sh').read_bytes()
    blobs={'release.pub':pub.read_bytes(),'release.json':manifest.read_bytes()+(b' ' if case=='tampered-manifest' else b''),'release.sig':sig.read_bytes(),'bootstrap-1.2.0.sh':b'modified' if case=='tampered-bootstrap' else boot,'BuMaVory-ZFS-Manager-1.2.0.zip':b'modified' if case=='tampered-zip' else archive}
    class Response(io.BytesIO):
        url='http://invalid' if case=='http' else 'https://fixture.invalid/release'
    monkeypatch.setattr(ns['urllib'].request,'urlopen',lambda url,**kw:Response(blobs[url.rsplit('/',1)[1]]))
    monkeypatch.setattr(ns['os'],'geteuid',lambda:0)
    calls=[]
    def run(args,**kw):
        if args[0]=='/usr/bin/openssl':return real_run(args,**kw)
        calls.append(args)
        if args[0]=='pveversion':return subprocess.CompletedProcess(args,0,stdout='pve-manager/9.3.1/fixture')
        assert args[0]=='bash' and Path(args[1]).read_bytes()==boot
        assert args[2:4]==[ns['ZIP_URL'],'b'*64]
        return subprocess.CompletedProcess(args,0)
    monkeypatch.setattr(ns['subprocess'],'run',run)
    if case=='valid-download':
        assert ns['main'](['--download-only'])==0
        downloaded=Path(capsys.readouterr().out.strip().splitlines()[-1])
        assert downloaded.read_bytes()==archive
        downloaded.unlink()
        assert len(calls)==1
    elif case.startswith('valid'):

        assert ns['main'](['--lang','en']+(['--check-only'] if case=='valid-check' else []))==0
        assert ('--check-only' in calls[-1])==(case=='valid-check')
    else:
        with pytest.raises((ValueError,subprocess.CalledProcessError)):ns['main'](['--download-only'] if case=='tampered-zip' else ['--check-only'])
        assert len(calls)==1


def test_default_and_versioned_entry_identical():
    assert (ROOT/'quick-install.sh').read_bytes()==(ROOT/'quick-install-1.2.0.sh').read_bytes()
