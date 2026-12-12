import contextlib,os,stat,tempfile
from pathlib import Path
import pytest
import zfsm_control as c

ROOT=Path(__file__).resolve().parents[1]

@pytest.mark.skipif(os.geteuid()!=0,reason='Root-owned control fixture: run with fakeroot')
def test_control_files_owner_modes_and_symlinks():
    with tempfile.TemporaryDirectory(prefix='.control-test-',dir=ROOT) as folder:
        files=c.Files(Path(folder)/'control');files.write('state.json',{'schema':1})
        path=files.path('state.json');assert stat.S_IMODE(path.stat().st_mode)==0o600
        assert files.read('state.json')=={'schema':1}
        path.chmod(0o644)
        with pytest.raises(c.ControlError,match='Unsafe control file'):files.read('state.json')
        path.unlink();path.symlink_to(Path(folder)/'outside')
        with pytest.raises(c.ControlError,match='Symlink'):files.write('state.json',{})
        for name in ('../outside','/etc/passwd','invalid/child'):
            with pytest.raises(c.ControlError):files.path(name)


@pytest.mark.skipif(os.geteuid()!=0,reason='Root-owned control fixture: run with fakeroot')
def test_real_persistent_lease_blocks_second_coordinator_even_after_expiry(monkeypatch):
    monkeypatch.setattr(c,'quorum',lambda:{'standalone':True})
    with tempfile.TemporaryDirectory(prefix='.lease-test-',dir=ROOT) as folder:
        files=c.Files(Path(folder)/'control');now=[100]
        one=c.Lease(files,lock=contextlib.nullcontext,clock=lambda:now[0])
        two=c.Lease(files,lock=contextlib.nullcontext,clock=lambda:now[0])
        lease=one.acquire('deploy',['node-a']);now[0]=100000
        with pytest.raises(c.ControlError,match='busy or recovery'):two.acquire('deploy',['node-b'])
        one.phase(lease['id'],'installing');one.release(lease['id'],'connection lost')
        assert files.read('mutation-lease.json')['status']=='recovery_required'
        with pytest.raises(c.ControlError):two.acquire('zfs')
