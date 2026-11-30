"""PVE removed ZFSM's block; retained ZRM pure lookup must survive reinsertion."""
import tempfile
from pathlib import Path
import pytest
from universal import Installer, InstallError, JS_INSERT
from test_installer import SRC_GUI,SRC_NODES

LOOKUP="me.items.findIndex(function (item) {return item.itemId === 'zfsmanager-readonly';})"
ZRM='''        // BEGIN PVE-ZRM-NODE-v1
        (function () {
            var panel={xtype:'panel',title:'ZFS Replication Manager',itemId:'zrm-dashboard'};
            var index=me.items.findIndex(function (item) {return item.itemId === 'zfsmanager-readonly';});
            if(index>=0) {me.items.splice(index+1,0,panel);} else {
                var system=me.items.findIndex(function(item) {return item.xtype === 'proxmoxNodeServiceView';});
                me.items.splice(system>=0 ? system : me.items.length,0,panel);
            }
        }());
        // END PVE-ZRM-NODE-v1
'''

def fixture(tmp_path):
    inst=Installer(root=tmp_path,source=Path(__file__).resolve().parents[1]/'src',test_version='pve-manager/9.3.1/fixture',dry_system=True)
    for path,content in [(inst.gui,SRC_GUI),(inst.nodes,SRC_NODES)]:
        path.parent.mkdir(parents=True,exist_ok=True);path.write_text(content)
    inst.install()
    external=SRC_GUI.replace('    },\n});',ZRM+'        me.callParent();\n    },\n});',1)
    assert ZRM in external
    inst.gui.write_text(external)
    return inst,external


def test_reinsert_missing_manager_preserves_neighbor_and_roundtrip(tmp_path):
    inst,external=fixture(tmp_path)
    before=inst.gui.read_bytes(),inst.nodes.read_bytes()
    assert inst.classify()==('clean','present')
    inst.check()
    assert before==(inst.gui.read_bytes(),inst.nodes.read_bytes())
    inst.install()
    assert inst.gui.read_text().count(JS_INSERT)==1
    assert inst.gui.read_text().replace(JS_INSERT,'',1)==external
    assert ZRM in inst.gui.read_text()
    inst.status()
    inst.uninstall()
    assert inst.gui.read_text()==external


@pytest.mark.parametrize('alter',[
    lambda s:s.replace(LOOKUP,LOOKUP+';'+LOOKUP),
    lambda s:s.replace("item.itemId === 'zfsmanager-readonly'","item.itemId !== 'zfsmanager-readonly'"),
    lambda s:s.replace('// BEGIN PVE-ZRM-NODE-v1','// UNKNOWN BEGIN'),
    lambda s:s.replace('// END PVE-ZRM-NODE-v1','// UNKNOWN END'),
    lambda s:s+'\n// BEGIN PVE-ZFS-MANAGER-unknown\n',
    lambda s:s+'\nconst other="zfsmanager-readonly";\n',
    lambda s:s+ZRM,
])
def test_damaged_or_additional_fragments_still_stop(tmp_path,alter):
    inst,external=fixture(tmp_path);inst.gui.write_text(alter(external))
    before=inst.gui.read_bytes()
    with pytest.raises(InstallError):inst.install()
    assert inst.gui.read_bytes()==before


def test_lookup_outside_node_scope_still_stops(tmp_path):
    inst,_=fixture(tmp_path);inst.gui.write_text(SRC_GUI+ZRM)
    with pytest.raises(InstallError):inst.classify()


def test_registration_and_owned_modules_required(tmp_path):
    inst,_=fixture(tmp_path)
    inst.api.write_text('unrelated module')
    with pytest.raises(InstallError):inst.classify()
    inst.api.write_bytes(inst.expected()[0]);inst.state_file.unlink()
    with pytest.raises(InstallError):inst.classify()


def test_changed_backend_hash_cannot_authorize_missing_gui_adoption(tmp_path):
    inst,_=fixture(tmp_path)
    inst.api.write_bytes(inst.api.read_bytes()+b'\n# unrelated local changes\n')
    with pytest.raises(InstallError):inst.classify()
