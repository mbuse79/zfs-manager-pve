import unittest
from unittest.mock import patch
import normal_functional as F
import test_normal_job_policy as fixture
class T(unittest.TestCase):
 def setUp(self):t=fixture.T();t.setUp();self.job=t.job
 def test_finite_calendar(self):
  c=F.calendar(self.job);self.assertEqual(len(c),4);self.assertTrue(all(x.endswith(' UTC') for x in c));self.assertEqual(len(set(c)),4)
 def test_disabled_no_activation(self):
  self.job['enabled']=False
  with patch.object(F.sp,'run') as r:
   self.assertRaises(ValueError,F.activate,self.job,'f'*40);r.assert_not_called()
 def test_bad_confirmation(self):
  self.assertRaises(ValueError,F.exact_confirm,{'scope':'test'},lambda _: 'wrong')
 def test_feature_capability_before_operation(self):
  with patch.object(F.T,'require_extension',side_effect=ValueError('not signed')) as a,patch.object(F,'create_owned') as c:
   self.assertRaises(ValueError,F.main,['create-owned','tank/bumavory-manual-test','1']);a.assert_called_once();c.assert_not_called()
 def test_bad_jobid(self):
  with patch.object(F.T,'require_extension',return_value='f'*40),patch.object(F,'read') as r:
   self.assertRaises(ValueError,F.main,['scheduled-run','../../etc/passwd']);r.assert_not_called()
class Ownership(unittest.TestCase):
 def setUp(self):
  t=fixture.T();t.setUp();self.row=t.source
 def test_same_name_replaced_rejected_before_collector(self):
  with patch.object(F,'owner_row',return_value=self.row),patch.object(F.D,'scoped',return_value='987'),patch.object(F.D,'read_cmd') as read,patch.object(F.D,'collector') as collector:
   self.assertRaises(ValueError,F.native_owner_fast,self.row);read.assert_not_called();collector.assert_not_called()
 def test_changed_quota_rejected(self):
  def read(a):
   if a[0]==F.D.ZPOOL:return self.row['pool_guid']+'\n'
   return 'guid\t'+self.row['guid']+'\t-\nrefquota\t1073741824\tlocal\n'
  with patch.object(F,'owner_row',return_value=self.row),patch.object(F.D,'scoped',return_value=self.row['guid']),patch.object(F.D,'read_cmd',side_effect=read):
   self.assertRaises(ValueError,F.native_owner_fast,self.row)
 def test_collector_replacement_rejected(self):
  with patch.object(F,'native_owner_fast',return_value=self.row['guid']):
   self.assertRaises(ValueError,F.native_owner,self.row,lambda _: {'dataset':{'name':self.row['dataset'],'guid':'987','pool_guid':self.row['pool_guid']}})
 def test_missing_owned_snapshot_record_rejected(self):
  from pathlib import Path
  with patch.object(F,'dirs',return_value=Path('/not-real')),patch.object(F,'safe_dir',side_effect=lambda p:p),patch.object(F,'read',side_effect=FileNotFoundError):
   self.assertRaises(FileNotFoundError,F.positive_snapshot,self.row,'bumavory-manual-unrecorded')
 def test_old_scheduled_owner_new_guid_rejected(self):
  t=fixture.T();t.setUp();job=t.job
  changed=dict(job['source'],guid='987',creation_receipt='e'*64)
  with patch.object(F,'owner_row',return_value=changed),patch.object(F,'native_owner') as native:
   self.assertRaises(ValueError,F.scheduled_owner,job,job['source']['dataset']);native.assert_not_called()
 def test_old_scheduled_owner_changed_receipt_rejected(self):
  t=fixture.T();t.setUp();job=t.job
  changed=dict(job['target'],creation_receipt='f'*64)
  with patch.object(F,'owner_row',return_value=changed),patch.object(F,'native_owner') as native:
   self.assertRaises(ValueError,F.scheduled_owner,job,job['target']['dataset']);native.assert_not_called()
 def test_old_writer_is_blocked(self):
  self.assertRaisesRegex(ValueError,'legacy manual writer disabled',F.D.require_release,'pve-zfs-manager')

if __name__=='__main__':unittest.main(verbosity=2)
