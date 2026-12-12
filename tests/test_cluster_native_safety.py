import copy
import pytest
from zfsm_control import ControlError
import zfsm_replication as native
import zfsm_safety as safety

DS='rpool/data/vm-430-disk-0'

def evidence(node='pve2',owner='pve2'):
    return {'node':node,'resources':[{'type':'qemu','vmid':430,'node':owner,'status':'running'}],
        'configs':[{'dataset':DS,'guest':'vm','vmid':430,'node':owner,'can_create':True,'can_delete':False,'state':'running','protected':False,'pve_snapshots':['before-upgrade'],'fingerprint':'known'}],
        'native_jobs':[{'id':'430-0','vmid':430,'target':'pve4','type':'local'}],
        'datasets':[{'name':DS,'type':'volume','guid':'4300'}],'tasks':[],'transfers':[],'external':[],'generated_at':1}


def test_active_and_passive_opnsense_ha_owner():
    assert native.classify(DS,evidence())['role']=='active'
    passive=evidence('pve4')
    assert native.classify(DS,passive)['role']=='passive-native'
    for action in ('snapshot','enable','delete','rollback'):
        with pytest.raises(ControlError):native.check(DS,action,passive,'zfs-auto-snap_daily-fixture')
    assert native.check(DS,'exclude',passive,allow_passive_exclude=True)['role']=='passive-native'
    moved=evidence('pve4','pve4');moved['native_jobs'][0]['target']='pve2'
    assert native.classify(DS,moved)['role']=='active'
    assert native.classify(DS,{**moved,'node':'pve2'})['role']=='passive-native'


def test_replication_manual_state_and_unknown_protected():
    e=evidence()
    for sn in ('__replicate_430-0_123__','before-upgrade'):
        with pytest.raises(ControlError):native.check(DS,'snapshot',e,sn)
    e['datasets'].append({'name':'rpool/data/vm-430-state-before-upgrade','guid':'55'})
    with pytest.raises(ControlError):native.check('rpool/data/vm-430-state-before-upgrade','snapshot',e,'auto')
    e['configs']=[]
    assert native.classify(DS,e)['role']=='unknown-guest'
    with pytest.raises(ControlError):native.check(DS,'snapshot',e,'auto')


@pytest.mark.parametrize('kind',['vzdump','qmigrate','replication','move_disk','restore'])
def test_active_native_operations_block(kind):
    e=evidence();e['tasks']=[{'type':kind,'id':'430'}]
    with pytest.raises(ControlError):native.check(DS,'snapshot',e,'auto')


def test_transfer_external_overlap_and_ambiguous_owner():
    e=evidence();e['transfers']=[{'pid':1,'kind':'receive'}]
    with pytest.raises(ControlError):native.check(DS,'snapshot',e,'auto')
    e=evidence();e['external']=['zsync.service'];e['configs'][0].update(state='stopped',can_delete=True)
    with pytest.raises(ControlError):native.check(DS,'delete',e,'zfs-auto-snap_daily-old')
    e=evidence();e['configs'].append({**e['configs'][0],'node':'pve4'})
    assert native.classify(DS,e)['role']=='ambiguous'


@pytest.mark.parametrize('args',[
    ['destroy','-r',DS],['rollback','-r',DS+'@old'],['destroy',DS],
    ['set','mountpoint=/tmp',DS],['snapshot','-r',DS+'@new'],
    ['snapshot','-o','arbitrary=value',DS+'@new'],['inherit','mountpoint',DS],
])
def test_no_recursive_or_arbitrary_commands(args):
    with pytest.raises(ControlError):safety.operands(args)


def test_exact_exclusion_grammar():
    action,targets=safety.operands(['set',*[p+'=false' for p in safety.PROPS],DS])
    assert action=='exclude' and targets==[(DS,None)]
    assert safety.operands(['snapshot','-o','org.bumavory:zfsm-policy=abc',DS+'@zfs-auto-snap_daily-new'])[0]=='snapshot'


def test_bounded_range_expands_to_explicit_frozen_targets():
    calls=[]
    def run(args):calls.append(args);return DS+'@a\t1\n'+DS+'@b\t2\n'+DS+'@c\t3\n'
    assert safety.expand_range(['destroy',DS+'@a%b'],run)==['destroy',DS+'@a',DS+'@b']
    assert len(calls)==1 and calls[0][1]=='list'
