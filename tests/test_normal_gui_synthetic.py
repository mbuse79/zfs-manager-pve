import unittest
import normal_gui_policy as G
class T(unittest.TestCase):
 def setUp(self):
  js=b"""        // BEGIN PVE-ZFS-MANAGER-READONLY-HELPERS-v0.4.0b
        var oldHelper = true;
        // END PVE-ZFS-MANAGER-READONLY-HELPERS-v0.4.0b
        // BEGIN PVE-ZFS-MANAGER-READONLY-v1.0.0-rc9
        var oldManager = true;
        // END PVE-ZFS-MANAGER-READONLY-v1.0.0-rc9
        // BEGIN PVE-ZRM-NODE-v1
        var oldReplication = true;
        // END PVE-ZRM-NODE-v1
"""
  nodes=b"""use PVE::API2::ZFSSnapshotViewer;
use PVE::API2::ZFSReplicationManager;
path => 'zfsmanager-ro'
path => 'zfs-replication'
"""
  self.old={G.P:js,G.N:nodes,G.M:b'old manager module',G.R:b'old replication module'}
  self.hashes={k:G.sha(v) for k,v in self.old.items()}
 def test_exact_readonly_routes(self):
  new,plan=G.plan(self.old,['manager','replication'],self.hashes,'9.3.1')
  self.assertEqual(new[G.N],self.old[G.N]);self.assertFalse(plan['scheduler_changes'])
  for p in (G.M,G.R):self.assertEqual(new[p].count(b"method=>'GET'"),3 if p==G.M else 2);self.assertNotIn(b"method=>'POST'",new[p]);self.assertIn(b"['Sys.Audit']",new[p])
  self.assertIn(b'htmlEncode',new[G.P]);self.assertNotIn(b'oldManager',new[G.P]);self.assertNotIn(b'oldReplication',new[G.P])
 def test_single_product(self):
  old={k:self.old[k] for k in (G.P,G.N,G.M)};new,_=G.plan(old,['manager'],{k:G.sha(v) for k,v in old.items()},'9.3.1');self.assertIn(b'oldReplication',new[G.P])
 def test_bad_preimage(self):
  self.assertRaises(ValueError,G.plan,self.old,['manager','replication'],dict(self.hashes,**{G.P:'0'*64}),'9.3.1')
 def test_duplicate_marker(self):
  self.old[G.P]+=b'        // BEGIN PVE-ZRM-NODE-v1';self.assertRaises(ValueError,G.plan,self.old,['manager','replication'],{k:G.sha(v) for k,v in self.old.items()},'9.3.1')
if __name__=='__main__':unittest.main(verbosity=2)
