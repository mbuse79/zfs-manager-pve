"""Real PVE task endpoint contract: source is node-only, finished rows coexist."""
import json
import pytest
import zfsm_replication as native
from zfsm_control import ControlError


def test_queries_all_online_nodes_and_ignores_finished_tasks(monkeypatch):
    calls=[]
    def command(args):
        calls.append(args)
        assert args[2].startswith('/nodes/') and args[3:7]==['--source','active','--limit','10001']
        node=args[2].split('/')[2]
        return json.dumps([{'type':'qmigrate','id':'430','node':node},
                           {'type':'vzdump','id':'430','endtime':123}])
    monkeypatch.setattr(native,'command',command)
    rows=native.active_tasks({'nodes':[{'name':'node-a','online':True},{'name':'node-b','online':True},{'name':'node-c','online':False}]})
    assert [r['node'] for r in rows]==['node-a','node-b']
    assert len(calls)==2
    assert native.busy({'tasks':rows},430)


def test_unavailable_online_node_blocks_instead_of_skipping(monkeypatch):
    def command(args):raise ControlError('node unavailable')
    monkeypatch.setattr(native,'command',command)
    with pytest.raises(ControlError,match='unavailable'):native.active_tasks({'nodes':[{'name':'node-a','online':True}]})


@pytest.mark.parametrize('rows',[{},[{}],[{'type':'qmigrate','node':'other'}],[{'type':'qmigrate'}]*10001])
def test_invalid_or_truncated_task_response_blocks(monkeypatch,rows):
    monkeypatch.setattr(native,'command',lambda args:json.dumps(rows))
    with pytest.raises(ControlError):native.active_tasks({'nodes':[{'name':'node-a','online':True}]})


@pytest.mark.parametrize('nodes',[[],[{'name':'../tasks','online':True}],[{'name':'same','online':False}]*2])
def test_invalid_native_membership_rejected(monkeypatch,nodes):
    monkeypatch.setattr(native,'command',lambda args:pytest.fail('invalid member queried'))
    with pytest.raises(ControlError):native.active_tasks({'nodes':nodes})
