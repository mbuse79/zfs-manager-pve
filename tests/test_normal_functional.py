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
if __name__=='__main__':unittest.main(verbosity=2)
