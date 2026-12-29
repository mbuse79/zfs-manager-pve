import unittest
from unittest.mock import patch
import normal_functional as F
class T(unittest.TestCase):
 def setUp(self):
  self.runner=['/usr/bin/python3','-IB','/usr/lib/pve-zfs-manager/normal_functional.py','scheduled-run','a'*64]
  self.raw='{ path=/usr/bin/python3 ; argv[]='+' '.join(self.runner)+' ; ignore_errors=no ; start_time=[n/a] ; stop_time=[n/a] ; pid=0 ; code=(null) ; status=0/0 }'
 def test_exact_native_runner_format(self):F.exact_runner(self.raw,self.runner,'oneshot')
 def test_appended_runner(self):self.assertRaises(ValueError,F.exact_runner,self.raw+' '+self.raw,self.runner,'oneshot')
 def test_wrong_runner(self):self.assertRaises(ValueError,F.exact_runner,self.raw.replace('scheduled-run','other-run'),self.runner,'oneshot')
 def test_wrong_type(self):self.assertRaises(ValueError,F.exact_runner,self.raw,self.runner,'simple')
 def test_inactive_stop_identity(self):
  service=dict(LoadState='loaded',ActiveState='inactive',MainPID='0',Transient='yes',ExecStart=self.raw,Type='oneshot')
  with patch.object(F,'timer_definition',return_value={'Unit':'u.service'}),patch.object(F,'unit_query',return_value=service),patch.object(F.sp,'check_output',return_value=''):
   self.assertEqual(F.inactive_schedule('u',['calendar'],self.runner)['service'],service)
 def test_queued_stop_refused(self):
  service=dict(LoadState='loaded',ActiveState='inactive',MainPID='0',Transient='yes',ExecStart=self.raw,Type='oneshot')
  with patch.object(F,'timer_definition',return_value={'Unit':'u.service'}),patch.object(F,'unit_query',return_value=service),patch.object(F.sp,'check_output',return_value='10 u.service start waiting'):
   self.assertRaises(ValueError,F.inactive_schedule,'u',['calendar'],self.runner)
if __name__=='__main__':unittest.main(verbosity=2)
