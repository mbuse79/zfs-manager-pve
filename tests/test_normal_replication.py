import argparse,copy,json,tempfile,unittest,uuid
from pathlib import Path
from unittest.mock import patch
import normal_replication as R,normal_policy as P
SRC='repltest/bumavory-manual-source';DST='repltest/bumavory-manual-target';LABEL='bumavory-manual-first';NOW=1798502400
class T(unittest.TestCase):
 def setUp(self):
  self.ds={SRC:'2','repltest/other':'3'};self.state=dict(node='fixture',boot_id=str(uuid.uuid4()),observed_at=NOW,pve_version='9.3.1',quorum='standalone-verified',members={'fixture':True},pools={'repltest':{'guid':'1','health':'ONLINE'}},tasks=[],pbs={'state':'idle','observed_at':NOW},replication={'state':'idle','next_due':None,'failures':0,'observed_at':NOW},snapshot_jobs={'state':'idle','next_due':None,'failures':0,'observed_at':NOW},scheduler_sources={k:{'observed_at':NOW,'state':'verified-paused','identity_sha256':'a'*64} for k in ('legacy_cron','legacy_periodic','systemd_timers','systemd_paths','native_replication','external_jobs')},snapshot_inventory={SRC+'@'+LABEL:'4','repltest/other@old':'5'},dataset={'name':SRC,'guid':'2','pool_guid':'1','type':'filesystem','readonly':False,'encrypted':False,'snapshots':{LABEL:'4'}});self.calls=[]
 def collect(self,d):self.assertEqual(d,SRC);return copy.deepcopy(self.state)
 def datasets(self):return dict(self.ds)
 def estimate(self,*a):return 1024
 def storage(self,*a):return 'b'*64
 def kernel(self,s,l,t,dry,n):
  self.assertEqual((s,l,t,n),(SRC,LABEL,DST,1024));self.calls.append(dry)
  if not dry:self.ds[DST]='6';self.state['snapshot_inventory'][DST+'@'+LABEL]='4'
  return {'bytes':1024,'stream_sha256':'a'*64,'dry_run':dry}
 def plan(self):return R.proposed(SRC,LABEL,DST,self.collect,self.datasets,self.estimate,self.storage)
 def test_no_destructive_or_recursive_argv(self):
  for dry in (True,False):
   send,receive=R.argv_for(SRC,LABEL,DST,dry);self.assertEqual(send,[R.ZFS,'send',SRC+'@'+LABEL]);self.assertEqual(receive[-1],DST)
   self.assertEqual('-n' in receive,dry);self.assertNotIn('-F',receive);self.assertNotIn('-R',send);self.assertNotIn('-r',send);self.assertNotIn('-d',receive);self.assertNotIn('-e',receive)
 def test_default_native_target_scope_passes_read_runner(self):
  # The actual VM111 receive reached this callback and exposed the missing argument; explicit regression.
  with patch.object(R.D,'scoped',return_value='7') as scope:
   self.assertEqual(R.native_target_scope(DST),'7');scope.assert_called_once_with(DST,R.D.read_cmd)
 def test_scope_and_overwrite_rejections(self):
  for s,l,t in [(SRC,LABEL,SRC),(SRC,LABEL,'rpool/bumavory-manual-target'),(SRC,'-R',DST),(SRC,LABEL,'repltest/data'),(SRC,LABEL,DST+'/child')]:
   with self.subTest(s=s,l=l,t=t),self.assertRaises(ValueError):R.require_scope(s,l,t)
  self.ds[DST]='8'
  with patch.object(R.time,'time',return_value=NOW),self.assertRaises(ValueError):self.plan()
 def test_target_storage_binding_drift(self):
  with patch.object(R.time,'time',return_value=NOW):
   hashes=iter(['b'*64,'c'*64]);
   with self.assertRaises(ValueError):R.proposed(SRC,LABEL,DST,self.collect,self.datasets,self.estimate,lambda *a:next(hashes))
 def test_snapshot_lineage_and_size(self):
  with patch.object(R.time,'time',return_value=NOW):
   e=self.plan();self.assertEqual(e['snapshot_guid'],'4')
   with self.assertRaises(ValueError):R.proposed(SRC,LABEL,DST,self.collect,self.datasets,lambda *a:R.MAX_BYTES+1,self.storage)
   self.state['snapshot_inventory'][SRC+'@'+LABEL]='9'
   with self.assertRaises(ValueError):self.plan()
 def test_dryrun_no_target_then_actual_and_no_replay(self):
  with tempfile.TemporaryDirectory() as td,patch.object(R.time,'time',return_value=NOW),patch('builtins.print'):
   q=Path(td);kw=dict(collect=self.collect,datasets=self.datasets,estimate=self.estimate,kernel=self.kernel,target_scope=lambda t:self.ds[t],storage=self.storage);commit='synthetic-internal-only'
   R._transaction(argparse.Namespace(command='plan',source=SRC,label=LABEL,target=DST),commit,q,**kw);ident=next(q.glob('*.replication.plan.json')).name.split('.')[0]
   with self.assertRaises(ValueError):R._transaction(argparse.Namespace(command='approve',plan=ident),commit,q,confirm=lambda _: 'wrong',**kw)
   R._transaction(argparse.Namespace(command='approve',plan=ident),commit,q,confirm=lambda _:ident,**kw)
   R._transaction(argparse.Namespace(command='apply',plan=ident),commit,q,**kw);self.assertEqual(self.calls,[True,False]);self.assertEqual(self.ds[DST],'6')
   r=P.read(q,ident+'.replication.result.json');self.assertEqual(r['snapshot_guid'],'4');self.assertEqual(r['status'],'full-send-complete')
   with self.assertRaises(ValueError):R._transaction(argparse.Namespace(command='apply',plan=ident),commit,q,**kw)
   self.assertEqual(self.calls,[True,False])
 def test_post_other_guid_drift(self):
  before=self.collect(SRC);ds=self.datasets();self.kernel(SRC,LABEL,DST,False,1024);self.state['snapshot_inventory']['repltest/other@old']='9'
  with patch.object(R.time,'time',return_value=NOW),self.assertRaises(ValueError):R.verify_post(before,self.collect(SRC),SRC,DST,LABEL,ds,self.datasets())
 def test_dryrun_mutation_blocks_real_receive(self):
  with tempfile.TemporaryDirectory() as td,patch.object(R.time,'time',return_value=NOW),patch('builtins.print'):
   q=Path(td);kw=dict(collect=self.collect,datasets=self.datasets,estimate=self.estimate,target_scope=lambda t:self.ds[t],storage=self.storage);commit='synthetic-internal-only'
   def bad(s,l,t,dry,n):self.calls.append(dry);self.ds[DST]='6';return {'bytes':1024,'stream_sha256':'a'*64,'dry_run':dry}
   R._transaction(argparse.Namespace(command='plan',source=SRC,label=LABEL,target=DST),commit,q,kernel=bad,**kw);ident=next(q.glob('*.replication.plan.json')).name.split('.')[0]
   R._transaction(argparse.Namespace(command='approve',plan=ident),commit,q,kernel=bad,confirm=lambda _:ident,**kw)
   with self.assertRaises(ValueError):R._transaction(argparse.Namespace(command='apply',plan=ident),commit,q,kernel=bad,**kw)
   self.assertEqual(self.calls,[True])
if __name__=='__main__':unittest.main(verbosity=2)
