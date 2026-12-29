import unittest
from unittest.mock import patch
import normal_functional as F
import normal_gui_apply as G
class T(unittest.TestCase):
 def test_wrong_preimage_before_write(self):
  with patch.object(G,'hostcheck',return_value='pve'),patch.object(G.P,'locked') as lock,patch.object(G.D,'shared_lock_dir',return_value='/not-real'),patch.object(G,'entry_hashes',return_value={'manager':'a'*64}),patch.object(G,'file',return_value=b'wrong'),patch.object(G.Path,'lstat',return_value=type('Stat',(),{'st_mode':0o100644})()),patch.object(G,'atomic') as atomic:
   lock.return_value.__enter__.return_value=None
   self.assertRaises(ValueError,G.apply,['manager'],{'pve-zfs-manager':'example'},lambda _: 'wrong',verify=lambda:{'pve-zfs-manager':'example'});atomic.assert_not_called()
 def test_bad_plan_identity(self):
  self.assertRaises(ValueError,G.revert,'wrong',{})
 def test_missing_peer_no_gui_mutation(self):
  with patch.object(F,'PRODUCT','pve-zfs-manager'),patch.object(F.T,'capability_digest',return_value='f'*64),patch.object(F.T,'require_extension',return_value='a'*40),patch.object(F.D,'path_root',side_effect=FileNotFoundError):
   self.assertRaises(FileNotFoundError,F.gui_release_ids,['manager','replication'],'a'*40)
 def test_feature_capability_before_gui(self):
  with patch.object(F.T,'require_extension',side_effect=ValueError('not signed')):
   self.assertRaises(ValueError,F.main,['gui-apply','--both'])
 def test_corrupted_plan_path_rejected_before_live_hook_read(self):
  products=['manager'];ids={'pve-zfs-manager':{'commit':'a'*40,'capability_sha256':'b'*64,'entry_sha256':'c'*64}}
  plan=dict(scope='explicit-readonly-fresh-insertion',pve_version='9.3.1',products=products,scheduler_changes=False,entry_hashes={'manager':'c'*64},files={'etc/bumavory-test-unrelated':{'before':'a'*64,'after':'b'*64}},release_ids=ids,node='pve');h=G.P.digest(plan)
  result=dict(plan=h,status='read-only-gui-active',files=plan['files'],products=products)
  with patch.object(G,'hostcheck',return_value='pve'),patch.object(G.D,'shared_lock_dir',return_value='/not-real'),patch.object(G.P,'locked') as lock,patch.object(G.D,'path_root',return_value=G.Path('/not-real')),patch.object(G.P,'read',side_effect=[plan,result,{}]),patch.object(G,'entry_hashes',return_value=plan['entry_hashes']),patch.object(G,'file') as live:
   self.assertRaises(ValueError,G.revert,h,ids,lambda _: 'x',verify=lambda:ids);live.assert_not_called()
 def test_expected_regenerated_plan_requires_exact_allowlist(self):
  self.assertRaises(ValueError,G.regenerate,{'scope':'explicit-readonly-fresh-insertion'},{},{})
if __name__=='__main__':unittest.main(verbosity=2)
