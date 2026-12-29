import copy
import pytest
import zfsm_control as ctl
import zfsm_policies as p
import zfsm_safety as safety
from test_cluster_native_safety import DS,evidence


def rows(values):return '\n'.join(k+'\t'+v['value']+'\t'+v['source'] for k,v in values.items())


def test_unset_properties_are_preserved_as_absence():
    expected={k:{'value':'-','source':'-'} for k in safety.PROPS}
    assert p.properties(DS,run=lambda args:rows(expected))==expected
    assert p.restoration_commands(DS,expected)==[['inherit',k,DS] for k in safety.PROPS]


@pytest.mark.parametrize('bad',[{'value':'-','source':'local'},{'value':'true','source':'-'},{'value':'yes','source':'local'},{'value':'false','source':'inherited from ../invalid'}])
def test_invalid_property_pairs_are_rejected(bad):
    values={k:{'value':'-','source':'-'} for k in safety.PROPS};values[safety.PROPS[-1]]=bad
    with pytest.raises(ctl.ControlError):p.properties(DS,run=lambda args:rows(values))


@pytest.mark.parametrize('shape',['duplicate','missing'])
def test_incomplete_or_duplicate_inventory_still_rejected(shape):
    raw=rows({k:{'value':'-','source':'-'} for k in safety.PROPS})
    if shape=='duplicate':raw+='\n'+safety.PROPS[0]+'\t-\t-'
    else:raw='\n'.join(raw.splitlines()[:-1])
    with pytest.raises(ctl.ControlError):p.properties(DS,run=lambda args:raw)


def test_restore_validates_entire_original_state_before_first_write(monkeypatch):
    ev=evidence();ev['datasets'][0]['guid']='4300'
    before={k:{'value':'-','source':'-'} for k in safety.PROPS}
    before[safety.PROPS[0]]={'value':'true','source':'local'}
    before[safety.PROPS[1]]={'value':'false','source':'received'}
    old={'dataset':DS,'guid':'4300','role':'passive-native','state':'suppressed','before':copy.deepcopy(before)}
    writes=[];commands=[]
    class Files:
        def read(self,*args):return old
        def write(self,*args):writes.append(args)
    import zfsm_guest_rules as exclusions
    monkeypatch.setattr(exclusions,'load',lambda:{})
    monkeypatch.setattr(p,'properties',lambda ds,run:{k:{'value':'false','source':'local'} for k in safety.PROPS})
    monkeypatch.setattr(safety,'execute',lambda args,**kw:commands.append(args))
    old['before'][safety.PROPS[-1]]={'value':'-','source':'local'}
    with pytest.raises(ctl.ControlError):p.restore_promoted(DS,ev,lease={},files=Files())
    assert not commands and not writes and old['state']=='suppressed'
    old['before']=before
    assert p.restore_promoted(DS,ev,lease={},files=Files())
    assert commands[:2]==[['set',safety.PROPS[0]+'=true',DS],['inherit','-S',safety.PROPS[1],DS]]
    assert commands[2:]==[['inherit',k,DS] for k in safety.PROPS[2:]]
    assert old['state']=='restored'
