import unittest
from unittest.mock import patch
import normal_functional as F
import normal_gui_apply as G
class T(unittest.TestCase):
 def test_wrong_preimage_before_write(self):
  with patch.object(G,'hostcheck',return_value='pve'),patch.object(G.P,'locked') as lock,patch.object(G.D,'shared_lock_dir',return_value='/not-real'),patch.object(G,'file',return_value=b'wrong'),patch.object(G,'atomic') as atomic:
   lock.return_value.__enter__.return_value=None
   self.assertRaises(ValueError,G.apply,['manager'],{'pve-zfs-manager':'example'},lambda _: 'wrong');atomic.assert_not_called()
 def test_bad_plan_identity(self):
  self.assertRaises(ValueError,G.revert,'wrong',{})
 def test_missing_peer_no_gui_mutation(self):
  with patch.object(F,'PRODUCT','pve-zfs-manager'),patch.object(F.T,'capability_digest',return_value='f'*64),patch.object(F.D,'path_root',side_effect=FileNotFoundError):
   self.assertRaises(FileNotFoundError,F.gui_release_ids,['manager','replication'],'a'*40)
 def test_feature_capability_before_gui(self):
  with patch.object(F.T,'require_extension',side_effect=ValueError('not signed')):
   self.assertRaises(ValueError,F.main,['gui-apply','--both'])
if __name__=='__main__':unittest.main(verbosity=2)
