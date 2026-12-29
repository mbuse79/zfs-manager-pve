import copy,time,tempfile,unittest,uuid,os,json,hashlib
from pathlib import Path
import normal_lifecycle as n
NOW=1798502400
D='tank/data/test'
L='bumavory-manual-fixture'
P='pve-zfs-manager'
def state():
 return dict(node='fixture',boot_id=str(uuid.uuid4()),observed_at=NOW,pve_version='9.3.1',quorum=True,
   members={'fixture':True},pools={'tank':{'guid':'1','health':'ONLINE'}},tasks=[],pbs={'state':'idle','observed_at':NOW},
   replication={'state':'idle','next_due':NOW+600,'failures':0,'observed_at':NOW},
   snapshot_jobs={'state':'idle','next_due':None,'failures':0,'observed_at':NOW},
   scheduler_sources={k:{'observed_at':NOW,'state':'verified-paused','identity_sha256':'a'*64} for k in ('legacy_cron','legacy_periodic','systemd_timers','systemd_paths','native_replication','external_jobs')},
   snapshot_inventory={D+'@existing':'3','tank/other@legacy':'8'},
   dataset={'name':D,'guid':'2','pool_guid':'1','type':'filesystem','readonly':False,'encrypted':False,'snapshots':{'existing':'3'}})
def setpath(s,keys,value):
 for key in keys[:-1]:s=s[key]
 s[keys[-1]]=value
class Test(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
  (self.root/'SYNTHETIC-FIXTURE').write_text('bumavory-normal-fixture-v1\n')
  self.s=state();self.calls=[]
 def tearDown(self):self.tmp.cleanup()
 def plan(self):return n.create_plan(self.root,P,D,L,self.s,NOW)
 def approved(self):
  h=self.plan();n.approve(self.root,h,h,NOW);return h
 def collect(self):return copy.deepcopy(self.s)
 def executor(self,argv):
  self.assertEqual(argv,('/usr/sbin/zfs','snapshot',D+'@'+L));self.calls.append(argv)
  self.s['dataset']['snapshots'][L]='4';self.s['snapshot_inventory'][D+'@'+L]='4'
 def test_exact_snapshot_and_no_replay(self):
  h=self.approved();self.assertEqual(n.apply(self.root,h,self.collect,self.executor,NOW),'4')
  self.assertEqual(len(self.calls),1)
  self.assertEqual(self.s['dataset']['snapshots']['existing'],'3')
  with self.assertRaises((ValueError,FileExistsError)):n.apply(self.root,h,self.collect,self.executor,NOW)
  self.assertEqual(len(self.calls),1)
 def test_invalid_facts(self):
  cases=[
   (('observed_at',),NOW-61), (('observed_at',),NOW+1),(('pve_version',),'9.3.2'),(('quorum',),False),
   (('members','fixture'),False),(('pools','tank','health'),'DEGRADED'),(('tasks',),['vzdump']),
   (('tasks',),['unknown']), (('pbs','state'),'unknown'),(('pbs','observed_at'),NOW-61),
   (('replication','next_due'),NOW+90),(('replication','failures'),1),(('snapshot_jobs','state'),'running'),
   (('snapshot_jobs','observed_at'),NOW+1),(('dataset','guid'),'bad'),(('dataset','pool_guid'),'99'),
   (('dataset','readonly'),True),(('dataset','encrypted'),True),(('dataset','snapshots'),{L:'4'}),
   (('dataset','snapshots'),{'old':'1','other':'1'}),
  ]
  for keys,value in cases:
   with self.subTest(keys=keys,value=value):
    bad=copy.deepcopy(self.s);setpath(bad,keys,value)
    with self.assertRaises((ValueError,TypeError)):n.preflight(bad,P,D,L,NOW)
 def test_invalid_scope(self):
  for d,l in [('tank/../test',L),(D,'-r'),(D,'manual'),(D+'@old',L),('tank',L),('tank/data/../../other',L)]:
   with self.subTest(d=d,l=l):
    with self.assertRaises(ValueError):n.preflight(self.s,P,d,l,NOW)
 def test_expiry_and_confirmation(self):
  h=self.plan()
  with self.assertRaises(ValueError):n.approve(self.root,h,'yes',NOW)
  with self.assertRaises(ValueError):n.approve(self.root,h,h,NOW+61)
  n.approve(self.root,h,h,NOW)
  with self.assertRaises(ValueError):n.apply(self.root,h,self.collect,self.executor,NOW+61)
  self.assertFalse(self.calls)
 def test_drift_preimage(self):
  h=self.approved(); self.s['dataset']['snapshots']['new']='5'
  with self.assertRaises(ValueError):n.apply(self.root,h,self.collect,self.executor,NOW)
  self.assertFalse(self.calls)
 def test_drift_membership(self):
  h=self.approved();self.s['members']['new']=True
  with self.assertRaises(ValueError):n.apply(self.root,h,self.collect,self.executor,NOW)
  self.assertFalse(self.calls)
 def test_failure_consumed(self):
  h=self.approved()
  def fail(argv):self.calls.append(argv);raise RuntimeError('fixture failure')
  with self.assertRaises(RuntimeError):n.apply(self.root,h,self.collect,fail,NOW)
  self.assertEqual(len(self.calls),1)
  self.assertEqual(n.read(self.root/'lifecycle',h+'.result.json')['status'],'ambiguous-do-not-retry-or-delete')
  with self.assertRaises(ValueError):n.apply(self.root,h,self.collect,self.executor,NOW)
  self.assertEqual(len(self.calls),1)
 def test_postimage_preserves_old(self):
  h=self.approved()
  def malicious(argv):self.executor(argv);del self.s['dataset']['snapshots']['existing']
  with self.assertRaises(ValueError):n.apply(self.root,h,self.collect,malicious,NOW)
  self.assertEqual(len(self.calls),1)
 def test_post_safety_drift(self):
  h=self.approved()
  def bad(argv):self.executor(argv);self.s['quorum']=False
  with self.assertRaises(ValueError):n.apply(self.root,h,self.collect,bad,NOW)
  self.assertEqual(len(self.calls),1)
 def test_legacy_scheduler_sources(self):
  for src in self.s['scheduler_sources']:
   for field,val in [('state','active'),('state','unknown'),('observed_at',NOW-61),('identity_sha256','bad')]:
    with self.subTest(source=src,field=field):
     bad=copy.deepcopy(self.s);bad['scheduler_sources'][src][field]=val
     with self.assertRaises(ValueError):n.preflight(bad,P,D,L,NOW)
  bad=copy.deepcopy(self.s);del bad['scheduler_sources']['legacy_cron']
  with self.assertRaises(ValueError):n.preflight(bad,P,D,L,NOW)
 def test_equal_count_unrelated_snapshot_drift(self):
  h=self.approved();del self.s['snapshot_inventory']['tank/other@legacy'];self.s['snapshot_inventory']['tank/other@new']='9'
  with self.assertRaises(ValueError):n.apply(self.root,h,self.collect,self.executor,NOW)
  self.assertFalse(self.calls)
 def test_equal_count_unrelated_guid_post_drift(self):
  h=self.approved()
  def drift(argv):self.executor(argv);self.s['snapshot_inventory']['tank/other@legacy']='9'
  with self.assertRaises(ValueError):n.apply(self.root,h,self.collect,drift,NOW)
  self.assertEqual(len(self.calls),1)
 def test_mismatch_scoped_and_global(self):
  self.s['snapshot_inventory'][D+'@existing']='7'
  with self.assertRaises(ValueError):n.preflight(self.s,P,D,L,NOW)
 def test_scheduler_config_digest_drift(self):
  h=self.approved();self.s['scheduler_sources']['systemd_paths']['identity_sha256']='b'*64
  with self.assertRaises(ValueError):n.apply(self.root,h,self.collect,self.executor,NOW)
  self.assertFalse(self.calls)
 def test_no_production_root(self):
  with self.assertRaises(ValueError):n.fixture_root('/')
  with tempfile.TemporaryDirectory() as td:
   with self.assertRaises(ValueError):n.fixture_root(td)
 def test_symlink_receipt(self):
  h=self.plan(); q=self.root/'lifecycle'
  (q/(h+'.permit.json')).symlink_to('/dev/null')
  with self.assertRaises(FileExistsError):n.approve(self.root,h,h,NOW)
 def test_integration_exact_rollback(self):
  sub=self.root/'integration';sub.mkdir(); a=sub/'gui';b=sub/'api';a.write_bytes(b'old1');b.write_bytes(b'old2')
  c={'integration/gui':(b'old1',b'new1'),'integration/api':(b'old2',b'new2')}
  plan={k:dict(before=hashlib.sha256(v[0]).hexdigest(),after=hashlib.sha256(v[1]).hexdigest()) for k,v in c.items()}
  with self.assertRaises(ValueError):n.transactional_fixture(self.root,c,'wrong')
  with self.assertRaises(RuntimeError):n.transactional_fixture(self.root,c,n.digest(plan),fail_after=1)
  self.assertEqual((a.read_bytes(),b.read_bytes()),(b'old1',b'old2'))
 def test_integration_success_and_drift(self):
  sub=self.root/'integration';sub.mkdir(); a=sub/'gui';a.write_bytes(b'old')
  c={'integration/gui':(b'old',b'new')}
  p={'integration/gui':{'before':hashlib.sha256(b'old').hexdigest(),'after':hashlib.sha256(b'new').hexdigest()}}
  n.transactional_fixture(self.root,c,n.digest(p));self.assertEqual(a.read_bytes(),b'new')
  with self.assertRaises(ValueError):n.transactional_fixture(self.root,c,n.digest(p))
 def test_integration_scope_and_symlink(self):
  sub=self.root/'integration';sub.mkdir();(sub/'target').symlink_to('/dev/null')
  for path in ('/etc/pve','integration/../outside','integration/target'):
   with self.subTest(path=path):
    with self.assertRaises((ValueError,FileNotFoundError)):n.transactional_fixture(self.root,{path:(b'a',b'b')},'bad')
if __name__=='__main__':unittest.main(verbosity=2)
