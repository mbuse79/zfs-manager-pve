import os
import pytest
from pathlib import Path
import zfsm_scheduler as s
import zfsm_control as ctl


def test_standard_debian_command_shapes_and_disabled_rules(tmp_path,monkeypatch):
    root=tmp_path;frequent=root/'etc/cron.d/zfs-auto-snapshot';hourly=root/'etc/cron.hourly/zfs-auto-snapshot'
    frequent.parent.mkdir(parents=True);hourly.parent.mkdir(parents=True)
    frequent.write_text('PATH="/usr/bin:/bin:/usr/sbin:/sbin"\n*/15 * * * * root which zfs-auto-snapshot > /dev/null || exit 0 ; zfs-auto-snapshot --quiet --syslog --label=frequent --keep=4 //\n')
    hourly.write_text('#!/bin/sh\nwhich zfs-auto-snapshot > /dev/null || exit 0\n# PVE-ZFS-MANAGER-DISABLED exec zfs-auto-snapshot --quiet --syslog --label=hourly --keep=24 //\n')
    # Ownership is independently verified under fakeroot; this fixture tests
    # command migration against exact Debian invocation shapes, no cron writes.
    original=Path.lstat
    def root_stat(path):
        st=original(path);values=list(st);values[4]=0;return os.stat_result(values)
    monkeypatch.setattr(Path,'lstat',root_stat)
    monkeypatch.setattr(s.audit,'discover',lambda **kw:{'autosnap':{'duplicate_labels':[]},'other_cleanup_cron':[],'other_cleanup_units':[]})
    rows=s.schedule_changes(root)
    assert len(rows)==2
    assert all('--keep=' in r['after'] and s.WRAPPER+' --quiet' in r['after'] for r in rows)
    assert 'which zfs-auto-snapshot' in rows[0]['after']+rows[1]['after']
    assert hourly.read_text().startswith('#!/bin/sh') and s.WRAPPER not in hourly.read_text()
    assert any('# PVE-ZFS-MANAGER-DISABLED exec '+s.WRAPPER in r['after'] for r in rows)


def test_global_scheduler_rejects_recursive_and_unrecognized_arguments():
    assert s.invocation(['--quiet','--syslog','--label=daily','--keep=10','//']).keep==10
    for argv in (['--label=daily','--keep=10','-r','rpool'],['--label=manual','--keep=10','//']):
        with pytest.raises(SystemExit):s.invocation(argv)


def test_guarded_cron_rejects_shell_suffix_or_unsupported_options_before_edit():
    assert s.validate_cron_arguments(['--quiet','--label=daily','--keep=10','//'])['--keep']==10
    for tokens in (['--label=daily','--keep=10','//',';','another-command'],['--label=daily','--keep=10','--skip-scrub','//'],['--label=daily','--keep=10','--keep=20','//']):
        with pytest.raises(ctl.ControlError):s.validate_cron_arguments(tokens)


def test_global_pruning_skips_zsync_source_and_continues_other_dataset(monkeypatch):
    from contextlib import contextmanager
    source='rpool/data/source';other='rpool/data/ordinary';generation='a'*32;deleted=[]
    ev={'datasets':[{'name':source,'guid':'1'},{'name':other,'guid':'2'}], 'external':[],
        'external_adapter':{'unknown':[],'scopes':[{'kind':'source','dataset':source,'product':'bashclub-zsync'}]}}
    class Files:
        def __init__(self,*args):pass
        def read(self,*args):return {'enabled':True,'generation':generation,'saved_at':1}
    class Lease:
        @contextmanager
        def hold(self,*args):yield self
    monkeypatch.setattr(ctl,'Files',Files);monkeypatch.setattr(ctl,'Lease',Lease)
    monkeypatch.setattr(s.native,'evidence',lambda:ev)
    monkeypatch.setattr(s.native,'classify',lambda ds,ev:{'role':'host-data'})
    monkeypatch.setattr(s.policies,'load',lambda:{'defaults':None})
    monkeypatch.setattr(s.policies,'policy_for',lambda *args:None)
    monkeypatch.setattr(s.policies,'properties',lambda ds:{k:{'value':'true'} for k in s.safety.PROPS})
    monkeypatch.setattr(s.policies,'bucket',lambda *args:'slot')
    monkeypatch.setattr(s.policies,'snapshot_rows',lambda ds:[{'name':ds+'@old','generation':generation,'bucket':'daily:slot'}])
    monkeypatch.setattr(s.policies,'automatic_prune',lambda rows,rule:rows)
    monkeypatch.setattr(s.safety,'execute',lambda args,**kw:deleted.append(args))
    result=s.dispatch(['--label=daily','--keep=1','//'])
    assert deleted==[['destroy',other+'@old']]
    assert result=={'created':[],'deleted':[other+'@old']}
