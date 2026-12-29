import sys,unittest,tempfile,types,subprocess
from pathlib import Path
from unittest.mock import patch,Mock
import readonly_preview as R
class T(unittest.TestCase):
 def test_no_device_no_kernel_query(self):
  p=Path('/definitely-absent-zfs-device-for-fixture');r=Mock();out=R.probe_availability(p,r);self.assertEqual(out['reason'],'zfs-device-unavailable');r.assert_not_called()
 def test_available_and_no_pools_distinguished(self):
  d=Mock();d.lstat.return_value=types.SimpleNamespace(st_mode=0o20600);d.is_symlink.return_value=False
  for rc,out,err,expected in [(0,'tank\n','','available'),(0,'','','no-pools'),(1,'','no pools available\n','no-pools'),(1,'','permission denied','unavailable')]:
   with self.subTest(rc=rc,out=out,err=err):
    p=Mock(return_value=types.SimpleNamespace(returncode=rc,stdout=out,stderr=err));module=Mock();module.is_dir.return_value=True;self.assertEqual(R.probe_availability(d,p,module)['status'],expected);self.assertEqual(p.call_args.args[0],['/usr/sbin/zpool','list','-H','-o','name'])
 def test_static_device_without_loaded_kernel_never_calls_zpool(self):
  d=Mock();d.lstat.return_value=types.SimpleNamespace(st_mode=0o20600);d.is_symlink.return_value=False;module=Mock();module.is_dir.return_value=False;runner=Mock()
  self.assertEqual(R.probe_availability(d,runner,module)['reason'],'zfs-kernel-module-unavailable');runner.assert_not_called()
 def test_missing_yearly_not_configured_never_create(self):
  with tempfile.TemporaryDirectory() as td:
   p=Path(td)/'missing';r=Mock();rows=R.retention_facts({'yearly':p},r);self.assertEqual(rows,[dict(label='yearly',status='not-configured',keep=None,configured=False)]);r.assert_not_called();self.assertFalse(p.exists())
 def test_symlink_not_false_disabled(self):
  with tempfile.TemporaryDirectory() as td:
   p=Path(td)/'link';p.symlink_to('/dev/null');r=Mock();self.assertIsNone(R.retention_facts({'yearly':p},r)[0]['configured']);r.assert_not_called()
 def test_valid_configured_zero_distinct_from_absent(self):
  with tempfile.TemporaryDirectory() as td:
   p=Path(td)/'cron';p.write_text('fixture');self.assertEqual(R.retention_facts({'daily':p},lambda *_:0)[0],dict(label='daily',status='configured',keep=0,configured=True))
 def test_manager_no_device_and_no_pool(self):
  cap=Mock();m=types.SimpleNamespace(collect_report=cap,AuditError=ValueError)
  with patch.dict(sys.modules,{'zfsm_capacity':m}):
   for state,expect in [('unavailable',None),('no-pools',0)]:
    r=R.manager_report(lambda:{'status':state},lambda:[]);self.assertEqual(r['total_snapshots'],expect);self.assertIsNone(r['capacity']);self.assertFalse(r['actions_performed'])
  cap.assert_not_called()
 def test_manager_runtime_read_failure_not_zero(self):
  cap=Mock(side_effect=ValueError('native failure'));m=types.SimpleNamespace(collect_report=cap,AuditError=ValueError)
  with patch.dict(sys.modules,{'zfsm_capacity':m}):r=R.manager_report(lambda:{'status':'available'},lambda:[])
  self.assertEqual(r['availability']['reason'],'snapshot-query-failed');self.assertIsNone(r['total_snapshots'])
 def test_mr_no_device_no_inventory(self):
  d=Mock();run=Mock()
  with patch.dict(sys.modules,{'inventory':types.SimpleNamespace(discover_guests=d)}):r=R.mr_report(run,lambda:{'status':'unavailable'})
  self.assertIsNone(r['datasets']);self.assertFalse(r['replication_or_restore_enabled']);d.assert_not_called();run.assert_not_called()
if __name__=='__main__':unittest.main(verbosity=2)
