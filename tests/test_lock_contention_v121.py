import contextlib,copy,json,os
from pathlib import Path
import pytest
import zfsm_control as ctl
import zfsm_autosnap_entry as entry
import universal


def test_real_flock_contention_is_deferred_and_lock_is_not_removed(tmp_path):
    p=tmp_path/'lock';p.write_text('preserve')
    a=os.open(p,os.O_RDWR);b=os.open(p,os.O_RDWR)
    try:
        ctl.exclusive_nonblocking(a,'fixture')
        with pytest.raises(ctl.BusyError):ctl.exclusive_nonblocking(b,'fixture')
        assert p.read_text()=='preserve'
    finally:os.close(a)
    try:ctl.exclusive_nonblocking(b,'fixture')
    finally:os.close(b)
    assert p.read_text()=='preserve'


@pytest.mark.parametrize('status,expires,error',[('held',200,ctl.BusyError),('held',50,ctl.RecoveryRequired),('recovery_required',200,ctl.RecoveryRequired)])
def test_live_busy_and_uncertain_lease_are_distinguished_without_state_write(monkeypatch,status,expires,error):
    value={'id':'a'*32,'status':status,'expires':expires};original=copy.deepcopy(value)
    class Files:
        def read(self,*args):return copy.deepcopy(value)
        def write(self,*args):pytest.fail('existing lease changed')
    monkeypatch.setattr(ctl,'quorum',lambda:None)
    with pytest.raises(error):ctl.Lease(Files(),lock=contextlib.nullcontext,clock=lambda:100).acquire('fixture')
    assert value==original


@pytest.mark.parametrize('where',['lease','integration','genuine'])
def test_reconcile_defers_only_regular_contention(monkeypatch,tmp_path,capsys,where):
    class Lease:
        @contextlib.contextmanager
        def hold(self,*args):
            if where=='lease':raise ctl.BusyError('another mutation active')
            yield {}
    @contextlib.contextmanager
    def integration():
        if where=='integration':raise ctl.BusyError('integration flock busy')
        if where=='genuine':raise ctl.ControlError('unsafe integration lock')
        yield
    installer=universal.Installer(root=tmp_path,source=Path(universal.__file__).parent,dry_system=True)
    installer.root=Path('/')
    monkeypatch.setattr(installer,'state',lambda:{'version':'fixture'})
    monkeypatch.setattr(installer,'_package_manager_busy',lambda:False)
    monkeypatch.setattr(installer,'repair',lambda:pytest.fail('busy repair executed'))
    monkeypatch.setattr(ctl,'Lease',Lease);monkeypatch.setattr(ctl,'integration_lock',integration)
    monkeypatch.setattr(universal,'Installer',lambda:installer)
    import subprocess
    monkeypatch.setattr(universal.subprocess,'run',lambda args,**kw:subprocess.CompletedProcess(args,0,stdout='install ok installed'))
    result=universal.main(['universal.py','reconcile']);output=capsys.readouterr()
    if where=='genuine':assert result==1 and 'STOPP:' in output.err
    else:assert result==0 and 'deferred' in output.out and 'PASS:' not in output.out and not output.err


def test_cron_busy_is_successful_deferral_but_dataset_errors_are_reported(monkeypatch,capsys):
    def busy(args):raise ctl.BusyError('lease active')
    monkeypatch.setattr(entry,'dispatch',busy)
    assert entry.main(['--quiet'])==0
    assert 'deferred' in capsys.readouterr().err
    monkeypatch.setattr(entry,'dispatch',lambda args:{'created':['good@snap'],'deleted':[],'errors':[{'dataset':'bad','error':'invalid properties'}]})
    assert entry.main(['--quiet'])==1
    assert 'invalid properties' in capsys.readouterr().err


def test_worker_records_live_contention_without_false_errors(monkeypatch,capsys):
    import zfsm_tick as tick,zfsm_scheduler as scheduler,zfsm_policies as policies,zfsm_guest_rules as exclusions
    class Files:
        def __init__(self,*args):pass
        def read(self,*args):return {'metrics_at':100,'fleet_at':100}
        def write(self,*args):pass
    def busy():raise ctl.BusyError('active writer')
    monkeypatch.setattr(ctl,'Files',Files);monkeypatch.setattr(tick.time,'time',lambda:100)
    monkeypatch.setattr(scheduler,'bootstrap',busy);monkeypatch.setattr(policies,'tick',busy);monkeypatch.setattr(exclusions,'reconcile',busy)
    assert tick.main()==0
    result=json.loads(capsys.readouterr().out)
    assert all(value['deferred'] and 'error' not in value for value in result.values())
