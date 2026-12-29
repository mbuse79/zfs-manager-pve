import contextlib
import pytest
import zfsm_control as ctl
import zfsm_policies as p
import zfsm_scheduler as s


def setup(monkeypatch,guest=False):
    members=['apool/data/disk-a','bpool/data/disk-b'] if guest else ['apool/data/bad']
    other='zpool/data/good'
    ev={'datasets':[{'name':name,'guid':str(i+1)} for i,name in enumerate(members+[other])],'external':[]}
    class Files:
        def __init__(self,*args):pass
        def read(self,*args):return {'enabled':True,'generation':'a'*32,'saved_at':0}
    class Lease:
        @contextlib.contextmanager
        def hold(self,*args):yield {'id':'b'*32}
    monkeypatch.setattr(ctl,'Files',Files);monkeypatch.setattr(ctl,'Lease',Lease);monkeypatch.setattr(ctl,'audit',lambda *args:None)
    monkeypatch.setattr(s.native,'evidence',lambda:ev)
    monkeypatch.setattr(s.native,'classify',lambda name,ev:{'role':'active','guest':'vm','vmid':430} if guest and name in members else {'role':'host-data'})
    monkeypatch.setattr(p,'load',lambda:{'defaults':None});monkeypatch.setattr(p,'policy_for',lambda *args:None)
    monkeypatch.setattr(p,'properties',lambda name:{k:{'value':'-','source':'-'} for k in s.safety.PROPS})
    monkeypatch.setattr(p,'snapshot_rows',lambda *args:[])
    return members,other


def test_property_failure_skips_whole_guest_and_continues_other_group(monkeypatch):
    members,other=setup(monkeypatch,guest=True);commands=[]
    def properties(name):
        if name==members[-1]:raise ctl.ControlError('invalid property inventory')
        return {k:{'value':'-','source':'-'} for k in s.safety.PROPS}
    monkeypatch.setattr(p,'properties',properties)
    monkeypatch.setattr(s.safety,'execute',lambda args,**kw:commands.append(args))
    result=s.dispatch(['--label=daily','--keep=3','//'])
    assert len(result['errors'])==1 and result['errors'][0]['datasets']==members
    assert len(commands)==1 and commands[0][-1].startswith(other+'@')
    assert len(result['created'])==1 and not result['deleted']


@pytest.mark.parametrize('failure',['inventory','creation','retention','busy'])
def test_bad_group_does_not_stop_later_group(monkeypatch,failure):
    members,other=setup(monkeypatch);bad=members[0];commands=[];reads={}
    def inventory(name):
        reads[name]=reads.get(name,0)+1
        if name==bad and ((failure=='inventory') or (failure=='retention' and reads[name]>1)):raise ctl.ControlError('broken dataset')
        return []
    def execute(args,**kw):
        if args[-1].startswith(bad+'@'):
            if failure=='creation':raise ctl.ControlError('create failed')
            if failure=='busy':raise ctl.BusyError('migration active')
        commands.append(args)
    monkeypatch.setattr(p,'snapshot_rows',inventory);monkeypatch.setattr(s.safety,'execute',execute)
    result=s.dispatch(['--label=daily','--keep=3','//'])
    assert any(target.startswith(other+'@') for target in result['created'])
    assert all(c[0]=='snapshot' for c in commands)
    if failure=='busy':assert result['deferred_groups'] and not result.get('errors')
    else:assert result['errors']


def test_partial_multi_pool_group_reports_known_completed_and_continues(monkeypatch):
    members,other=setup(monkeypatch,guest=True);commands=[]
    def execute(args,**kw):
        commands.append(args)
        if args[-1].startswith(members[1]+'@'):raise ctl.ControlError('second pool unavailable')
    monkeypatch.setattr(s.safety,'execute',execute)
    result=s.dispatch(['--label=daily','--keep=3','//'])
    assert any(t.startswith(members[0]+'@') for t in result['created'])
    assert any(t.startswith(other+'@') for t in result['created'])
    assert len(result['errors'])==1 and result['errors'][0]['phase']=='creation'
    assert all(c[0]=='snapshot' for c in commands)
