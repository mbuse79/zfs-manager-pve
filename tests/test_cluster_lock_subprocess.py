"""Exercise the real Perl pipe lifecycle, without a Proxmox filesystem."""
from pathlib import Path
import pytest
import zfsm_control as ctl


@pytest.mark.parametrize('body_error',[False,True])
def test_native_holder_released_even_when_python_body_raises(tmp_path,monkeypatch,body_error):
    pve=tmp_path/'PVE';pve.mkdir();marker=tmp_path/'held'
    (pve/'Cluster.pm').write_text('''package PVE::Cluster;use strict;use warnings;
sub cfs_update {} sub cfs_lock_domain {
 my ($name,$timeout,$code)=@_;open(my $f,'>',$ENV{TEST_MARKER}) or die $!;close($f);
 eval {$code->()};my $err=$@;unlink($ENV{TEST_MARKER}) or die $!;$@=$err;
} 1;''')
    monkeypatch.setattr(ctl,'ENV',{**ctl.ENV,'PERL5LIB':str(tmp_path),'TEST_MARKER':str(marker)})
    monkeypatch.setattr(ctl.os,'geteuid',lambda:0)
    exists=Path.exists
    monkeypatch.setattr(Path,'exists',lambda p:True if str(p)=='/etc/pve/corosync.conf' else exists(p))
    def work():
        with ctl.cluster_lock():
            assert marker.is_file()
            if body_error:raise ValueError('protected body failed')
    if body_error:
        with pytest.raises(ValueError,match='protected body failed'):work()
    else:work()
    assert not marker.exists(),'native callback cleanup must run, not SIGKILL'


def test_native_lock_error_is_visible_and_body_never_runs(tmp_path,monkeypatch):
    pve=tmp_path/'PVE';pve.mkdir()
    (pve/'Cluster.pm').write_text('package PVE::Cluster;sub cfs_update {} sub cfs_lock_domain {$@="cfs-lock request timeout\\n";}1;')
    monkeypatch.setattr(ctl,'ENV',{**ctl.ENV,'PERL5LIB':str(tmp_path)})
    monkeypatch.setattr(ctl.os,'geteuid',lambda:0)
    exists=Path.exists
    monkeypatch.setattr(Path,'exists',lambda p:True if str(p)=='/etc/pve/corosync.conf' else exists(p))
    with pytest.raises(ctl.ControlError,match='Cluster lock unavailable'):
        with ctl.cluster_lock():pytest.fail('unacquired lock body entered')


@pytest.mark.parametrize('message,expected',[('lock request timeout',ctl.BusyError),('no quorum: lock request timeout',ctl.ControlError),('permission denied',ctl.ControlError)])
def test_native_busy_is_distinguished_from_quorum_or_permission_failure(tmp_path,monkeypatch,message,expected):
    pve=tmp_path/'PVE';pve.mkdir()
    (pve/'Cluster.pm').write_text('package PVE::Cluster;sub cfs_update {} sub cfs_lock_domain {$@="'+message+'\\n";}1;')
    monkeypatch.setattr(ctl,'ENV',{**ctl.ENV,'PERL5LIB':str(tmp_path)})
    monkeypatch.setattr(ctl.os,'geteuid',lambda:0)
    exists=Path.exists
    monkeypatch.setattr(Path,'exists',lambda p:True if str(p)=='/etc/pve/corosync.conf' else exists(p))
    with pytest.raises(expected) as caught:
        with ctl.cluster_lock():pytest.fail('unacquired lock body entered')
    assert type(caught.value) is expected
