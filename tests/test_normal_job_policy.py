import copy,unittest
import normal_job_policy as J
class T(unittest.TestCase):
 def setUp(self):
  self.source=dict(dataset='tank/bumavory-manual-a',guid='11',pool_guid='99',creation_receipt='a'*64,quota_bytes=64*1024*1024,owner='normal-local-opt-in-v1')
  self.target=dict(self.source,dataset='tank/bumavory-manual-b',guid='22')
  self.job=dict(schema=1,mode='local-snapshot-incremental',enabled=True,source=self.source,target=self.target,interval_seconds=900,start_utc=1798547200,end_utc=1798550800,max_runs=4,keep=1,approval_sha256='b'*64,release_capability_sha256='c'*64)
  self.state=dict(job_sha256=J.digest(self.job),next_index=0,last_status='never',last_slot=None,inflight=False)
 def test_due(self):self.assertEqual(J.due(self.job,self.state,self.job['start_utc'])['actions'],['snapshot','incremental'])
 def test_disabled_default(self):
  self.job['enabled']=False;self.state['job_sha256']=J.digest(self.job);self.assertEqual(J.due(self.job,self.state,self.job['start_utc'])['actions'],[])
 def test_no_catchup(self):self.assertEqual(J.due(self.job,self.state,self.job['start_utc']+60)['status'],'missed-no-catchup')
 def test_future(self):self.assertEqual(J.due(self.job,self.state,self.job['start_utc']-1)['status'],'not-due')
 def test_inflight(self):
  self.state['inflight']=True;self.assertEqual(J.due(self.job,self.state,self.job['start_utc'])['actions'],[])
 def test_ambiguity_fails_closed(self):
  self.state['last_status']='ambiguous';self.assertEqual(J.due(self.job,self.state,self.job['start_utc'])['status'],'blocked-requires-review')
 def test_expired_or_max(self):
  self.assertEqual(J.due(self.job,self.state,self.job['end_utc'])['status'],'finished');self.state['next_index']=4;self.assertEqual(J.due(self.job,self.state,self.job['start_utc'])['status'],'finished')
 def test_replay(self):
  self.state['last_slot']=self.job['start_utc'];self.assertRaises(ValueError,J.due,self.job,self.state,self.job['start_utc'])
 def test_bad_scope(self):
  self.source['dataset']='tank/data';self.assertRaises(ValueError,J.validate,self.job)
 def test_unknown_fields(self):
  self.job['shell']='x';self.assertRaises(ValueError,J.validate,self.job)
 def test_no_same_target(self):
  self.job['target']=self.source;self.assertRaises(ValueError,J.validate,self.job)
 def test_no_unsafe_interval(self):
  self.job['interval_seconds']=1;self.assertRaises(ValueError,J.validate,self.job)
 def records(self):
  return [dict(dataset_guid='11',label='bumavory-manual-old',snapshot_guid='101',created_utc=1,receipt_sha256='d'*64,owned=True),dict(dataset_guid='11',label='bumavory-manual-new',snapshot_guid='102',created_utc=2,receipt_sha256='e'*64,owned=True)]
 def test_retention_positive(self):
  r=self.records();a=J.retention(self.job,r,{'bumavory-manual-old':'101','bumavory-manual-new':'102','unowned':'999'},{'102'},set(),set());self.assertEqual(len(a),1);self.assertEqual(a[0]['snapshot_guid'],'101');self.assertNotIn('-r',a[0]['argv'])
 def test_retention_no_common(self):
  self.assertRaises(ValueError,J.retention,self.job,self.records(),{'bumavory-manual-old':'101','bumavory-manual-new':'102'},{'101'},set(),set())
 def test_retention_held(self):
  self.assertRaises(ValueError,J.retention,self.job,self.records(),{'bumavory-manual-old':'101','bumavory-manual-new':'102'},{'102'},{'101'},set())
 def test_retention_clone(self):
  self.assertRaises(ValueError,J.retention,self.job,self.records(),{'bumavory-manual-old':'101','bumavory-manual-new':'102'},{'102'},set(),{'101'})
 def test_retention_guid_mismatch(self):
  self.assertRaises(ValueError,J.retention,self.job,self.records(),{'bumavory-manual-old':'999','bumavory-manual-new':'102'},{'102'},set(),set())
 def test_restore_latest(self):
  r=self.records()[1];p=dict(dataset=self.source['dataset'],dataset_guid='11',snapshot=r['label'],snapshot_guid='102',preimage_sha='f'*64,argv=['/usr/sbin/zfs','rollback',self.source['dataset']+'@'+r['label']])
  self.assertEqual(J.restore(self.source,r,[('bumavory-manual-old','101'),('bumavory-manual-new','102')],set(),set(),'f'*64,J.digest(p)),p)
 def test_restore_nonlatest_and_wrong_confirmation(self):
  old,new=self.records();self.assertRaises(ValueError,J.restore,self.source,old,[(old['label'],'101'),(new['label'],'102')],set(),set(),'f'*64,'x');self.assertRaises(ValueError,J.restore,self.source,new,[(new['label'],'102')],set(),set(),'f'*64,'x')
if __name__=='__main__':unittest.main(verbosity=2)
