import unittest
import normal_schedule_state as S
import test_normal_job_policy as fixture
class State(unittest.TestCase):
 def setUp(self):
  t=fixture.T();t.setUp();self.job=t.job;self.state=dict(t.state,claim=None,receipt=None);self.now=self.job['start_utc']
 def test_once_then_next(self):
  a,d=S.transition(self.job,self.state,self.now,'reserve');self.assertTrue(a['inflight']);self.assertEqual(d['status'],'due-explicit-authorized-slot')
  b,e=S.transition(self.job,a,self.now,'reserve');self.assertEqual(b,a);self.assertEqual(e['actions'],[])
  c,_=S.transition(self.job,b,self.now+30,'complete',claim=d['claim'],status='complete',receipt='d'*64);self.assertEqual(c['next_index'],1)
  z,f=S.transition(self.job,c,self.now+900,'reserve');self.assertTrue(z['inflight']);self.assertNotEqual(f['claim'],d['claim'])
 def test_ambiguous_stays_blocked(self):
  a,d=S.transition(self.job,self.state,self.now,'reserve');b,_=S.transition(self.job,a,self.now+10,'complete',claim=d['claim'],status='ambiguous',receipt='e'*64)
  z,d=S.transition(self.job,b,self.now+900,'reserve');self.assertEqual(z,b);self.assertEqual(d['actions'],[])
 def test_wrong_completion(self):
  a,d=S.transition(self.job,self.state,self.now,'reserve');self.assertRaises(ValueError,S.transition,self.job,a,self.now,'complete',claim='wrong',status='complete',receipt='f'*64)
 def test_missed_never_runs(self):
  a,d=S.transition(self.job,self.state,self.now+60,'reserve');self.assertEqual(d['actions'],[]);self.assertEqual(a['next_index'],1)
if __name__=='__main__':unittest.main(verbosity=2)
