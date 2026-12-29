import unittest,sys
# Exact reviewed published modules are the dependency; no mutation/network.
import normal_incremental as I
class T(unittest.TestCase):
 def setUp(self):self.s='tank/bumavory-manual-a';self.t='tank/bumavory-manual-b';self.b='bumavory-manual-old';self.n='bumavory-manual-new'
 def test_exact_arguments(self):
  a,b=I.argv_for(self.s,self.t,self.b,self.n,False);self.assertEqual(a,['/usr/sbin/zfs','send','-i',self.s+'@'+self.b,self.s+'@'+self.n]);self.assertEqual(b,['/usr/sbin/zfs','receive','-u',self.t])
  _,dry=I.argv_for(self.s,self.t,self.b,self.n,True);self.assertEqual(dry,['/usr/sbin/zfs','receive','-u','-n','-v',self.t])
 def test_estimate(self):
  self.assertEqual(I.parse_estimate('incremental\t'+self.s+'@'+self.b+'\t'+self.s+'@'+self.n+'\t33904\nsize\t33904\n','',self.s,self.b,self.n),33904)
 def test_invalid_estimate(self):
  for x in ['full\tx\t1\nsize\t1','incremental\t'+self.b+'\t'+self.s+'@'+self.n+'\t999999999\nsize\t999999999','incremental\twrong\t'+self.s+'@'+self.n+'\t10\nsize\t10','incremental\t'+self.b+'\t'+self.s+'@'+self.n+'\t10\nsize\t9']:
   self.assertRaises(ValueError,I.parse_estimate,x,'',self.s,self.b,self.n)
 def test_wrong_scope(self):
  for target in (self.s,'tank/data','pool2/bumavory-manual-b'):self.assertRaises(ValueError,I.argv_for,self.s,target,self.b,self.n,False)
  self.assertRaises(ValueError,I.argv_for,self.s,self.t,self.b,self.b,False)
if __name__=='__main__':unittest.main(verbosity=2)
