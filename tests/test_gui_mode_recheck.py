import unittest
from unittest.mock import patch
from types import SimpleNamespace
import normal_gui_apply as G
class T(unittest.TestCase):
 def test_mode_changed_after_confirmation_blocks_before_write(self):
  ids={'pve-zfs-manager':'fixture'};new={G.G.P:b'new-js',G.G.N:b'new-nodes',G.G.M:b'new-module'};plan={'files':{}}
  def confirm(prompt):return prompt.split()[-2]
  with patch.object(G,'hostcheck',return_value='pve'),patch.object(G.D,'shared_lock_dir',return_value='/not-real'),patch.object(G.P,'locked') as lock,patch.object(G,'entry_hashes',return_value={'manager':'a'*64}),patch.object(G,'file',return_value=b'old'),patch.object(G.G,'plan_fresh',return_value=(new,plan)),patch.object(G.Path,'lstat',side_effect=[SimpleNamespace(st_mode=0o100644),SimpleNamespace(st_mode=0o100644),SimpleNamespace(st_mode=0o100640)]),patch.object(G.os.path,'lexists',return_value=False),patch.object(G,'atomic') as atomic:
   self.assertRaisesRegex(ValueError,'preimage/mode drift',G.apply,['manager'],ids,confirm,verify=lambda:ids);atomic.assert_not_called()
if __name__=='__main__':unittest.main(verbosity=2)
