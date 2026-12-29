import sys,unittest,copy,json,tempfile,os
from pathlib import Path
from unittest.mock import patch,Mock
sys.path.insert(0,str(Path(__file__).parent))
import normal_dispatch as D, normal_policy as P, readonly_preview as R
PRODUCT='pve-zfs-manager';DS='repltest/bumavory-manual-fixture';LABEL='bumavory-manual-test'
def props(**overrides):
 values={'guid':('7','-'),'type':('filesystem','-'),'readonly':('off','default'),'encryption':('off','default'),'origin':('-','-'),
 'canmount':('off','local'),'mountpoint':('none','local'),'mounted':('no','-'),'refquota':('67108864','local'),'com.sun:auto-snapshot':('false','local'),'org.bumavory:manual-managed':('on','local')}
 values.update(overrides)
 return ''.join(k+'\t'+v+'\t'+s+'\n' for k,(v,s) in values.items())
def scope_runner(data=props(),children=DS+'\n'):
 def runner(cmd):
  if cmd[0]==D.ZFS and cmd[1]=='get':return data
  if cmd==[D.ZFS,'list','-H','-o','name','-r',DS]:return children
  raise AssertionError(cmd)
 return runner
class AdapterTest(unittest.TestCase):
 def test_valid_local_scratch(self):self.assertEqual(D.scoped(DS,scope_runner()),'7')
 def test_invalid_scratch_names(self):
  for name in ('rpool/data/subvol-1','repltest','repltest/../bumavory-manual-fixture','repltest/bumavory-manual-a/child','repltest/bumavory-manual-a@old','-r'):
   with self.subTest(name=name),self.assertRaises(ValueError):D.scoped(name,scope_runner())
 def test_explicit_tag_and_scope(self):
  for key,val in [('org.bumavory:manual-managed',('on','inherited from repltest')),('com.sun:auto-snapshot',('true','local')),('mountpoint',('/mnt/mydata','local')),('mounted',('yes','-')),('canmount',('on','local')),('refquota',('0','local')),('refquota',('1073741825','local')),('origin',('other@parent','-')),('type',('volume','-')),('guid',('bad','-')),('readonly',('on','local')),('encryption',('aes-256-gcm','local'))]:
   with self.subTest(key=key,value=val),self.assertRaises(ValueError):D.scoped(DS,scope_runner(props(**{key:val})))
 def test_native_mounted_source_rejected(self):
  for mounted in [DS,DS+'@old',DS+'/child']:
   with self.subTest(mounted=mounted),self.assertRaises(ValueError):D.scoped(DS,scope_runner(),mounts=lambda:[mounted])
 def test_storage_overlap_and_target_reference(self):
  good='dir: local\n path /var/lib/vz\nzfspool: local-zfs\n pool rpool/data\n';target='repltest/bumavory-manual-other'
  self.assertTrue(P.valid_digest(D.storage_scope(good,DS,target)))
  for owner in (DS,target,'repltest',target+'/child'):
   with self.subTest(owner=owner),self.assertRaises(ValueError):D.storage_scope(good+'zfspool: extra\n pool '+owner+'\n',DS,target)
 def test_children_block(self):
  with self.assertRaises(ValueError):D.scoped(DS,scope_runner(children=DS+'\n'+DS+'/child\n'))
 def test_snapshot_only_exact_kernel_argv(self):
  with patch.object(D.subprocess,'run') as r:
   D.snapshot_only([D.ZFS,'snapshot',DS+'@'+LABEL],DS,LABEL);r.assert_called_once();self.assertEqual(r.call_args.args[0],[D.ZFS,'snapshot',DS+'@'+LABEL]);self.assertNotIn('shell',r.call_args.kwargs)
 def test_never_other_kernel_mutation(self):
  for a in [[D.ZFS,'destroy',DS+'@'+LABEL],[D.ZFS,'rollback',DS+'@'+LABEL],[D.ZFS,'snapshot','-r',DS+'@'+LABEL],[D.ZFS,'snapshot','rpool/data@x'],['/usr/bin/zfs','snapshot',DS+'@'+LABEL]]:
   with self.subTest(a=a),patch.object(D.subprocess,'run') as r,self.assertRaises(ValueError):D.snapshot_only(a,DS,LABEL)
   r.assert_not_called()
 def test_release_and_tty_before_dispatch(self):
  with patch.object(D,'require_release',side_effect=ValueError('independent authority missing')),patch.object(D,'state_dir') as st,patch.object(D,'collector') as co,patch.object(D,'snapshot_only') as z,self.assertRaises(ValueError):D.run_dispatch(PRODUCT,Mock(command='plan'))
  st.assert_not_called();co.assert_not_called();z.assert_not_called()
 def test_nonroot_nontty(self):
  with patch.object(D.os,'geteuid',return_value=1000),self.assertRaises(ValueError):D.get_root()
  with patch.object(D.os,'geteuid',return_value=0),patch.object(D.sys.stdin,'isatty',return_value=False),self.assertRaises(ValueError):D.get_root()
 def test_unit_known_paused_or_absent(self):
  for load,active in [('loaded','inactive'),('not-found','inactive')]:
   result=D.unit_fact(lambda a:f'LoadState={load}\nActiveState={active}\nUnitFileState=enabled\n','cron.service');self.assertEqual(result['LoadState'],load)
 def test_unit_unknown_active_rejected(self):
  for raw in ['LoadState=loaded\nActiveState=active\nUnitFileState=enabled\n','LoadState=masked\nActiveState=inactive\nUnitFileState=masked\n','LoadState=not-found\nActiveState=active\nUnitFileState=\n','ActiveState=inactive\n','LoadState=loaded\nLoadState=loaded\nActiveState=inactive\nUnitFileState=enabled\n']:
   with self.subTest(raw=raw),self.assertRaises(ValueError):D.unit_fact(lambda a:raw,'cron.service')
 def test_collector_commands_are_readonly(self):
  bad=[[D.ZFS,'destroy',DS],[D.ZPOOL,'export','repltest'],[D.PVE,'create','/cluster/backup'],[D.SYSTEM,'stop','cron.service'],['/bin/sh','-c','true']]
  for a in bad:
   with self.subTest(a=a),patch.object(D.subprocess,'run') as r,self.assertRaises(ValueError):D.read_cmd(a)
   r.assert_not_called()
 def test_dispatch_transaction_synthetic_no_release_claim(self):
  # The admission function is mocked ONLY for internal unit testing; it is not an approval.
  import uuid,argparse
  now=1798502400
  facts=dict(node='fixture',boot_id=str(uuid.uuid4()),observed_at=now,pve_version='9.3.1',quorum='standalone-verified',members={'fixture':True},pools={'repltest':{'guid':'1','health':'ONLINE'}},tasks=[],pbs={'state':'idle','observed_at':now},replication={'state':'idle','next_due':None,'failures':0,'observed_at':now},snapshot_jobs={'state':'idle','next_due':None,'failures':0,'observed_at':now},scheduler_sources={k:{'observed_at':now,'state':'verified-paused','identity_sha256':'a'*64} for k in ('legacy_cron','legacy_periodic','systemd_timers','systemd_paths','native_replication','external_jobs')},snapshot_inventory={'repltest/other@old':'8'},dataset={'name':DS,'guid':'2','pool_guid':'1','type':'filesystem','readonly':False,'encrypted':False,'snapshots':{}})
  with tempfile.TemporaryDirectory() as td,patch.object(D,'require_release',return_value='synthetic-internal-test-identity'),patch.object(D,'state_dir',return_value=Path(td)),patch.object(D,'shared_lock_dir',return_value=Path(td)/'shared'),patch.object(D.time,'time',return_value=now),patch.object(D,'collector',side_effect=lambda d:copy.deepcopy(facts)),patch('builtins.print'):
   (Path(td)/'shared').mkdir(mode=0o700)
   D.run_dispatch(PRODUCT,argparse.Namespace(command='plan',dataset=DS,label=LABEL));ident=next(Path(td).glob('*.plan.json')).name.split('.')[0]
   with patch('builtins.input',return_value='wrong'),self.assertRaises(ValueError):D.run_dispatch(PRODUCT,argparse.Namespace(command='approve',plan=ident))
   with patch('builtins.input',return_value=ident):D.run_dispatch(PRODUCT,argparse.Namespace(command='approve',plan=ident))
   def snapshot(argv,dataset,label):
    self.assertEqual(argv,[D.ZFS,'snapshot',DS+'@'+LABEL]);self.assertEqual(dataset,DS);self.assertEqual(label,LABEL)
    facts['dataset']['snapshots'][LABEL]='9';facts['snapshot_inventory'][DS+'@'+LABEL]='9'
   facts['snapshot_inventory']['repltest/other@old']='10'
   with patch.object(D,'snapshot_only') as call,self.assertRaises(ValueError):D.run_dispatch(PRODUCT,argparse.Namespace(command='apply',plan=ident))
   call.assert_not_called();facts['snapshot_inventory']['repltest/other@old']='8'
   with patch.object(D,'snapshot_only',side_effect=snapshot) as call:
    D.run_dispatch(PRODUCT,argparse.Namespace(command='apply',plan=ident));self.assertEqual(call.call_count,1)
    with self.assertRaises(ValueError):D.run_dispatch(PRODUCT,argparse.Namespace(command='apply',plan=ident))
    self.assertEqual(call.call_count,1)
   self.assertEqual(P.read(Path(td),ident+'.result.json')['status'],'manual-snapshot-complete')
 def test_preview_mutation_not_exposed(self):
  for p in R.PRODUCTS:
   for command in ('snapshot','repair','status','restore','backup','replicate','update'):
    with self.subTest(product=p,command=command),self.assertRaises(SystemExit):R.main(p,[command])
 def test_readonly_preview_root_and_source(self):
  with patch.object(R.os,'geteuid',return_value=1000),self.assertRaises(ValueError):R.main(R.PRODUCTS[0],['capacity'])
  with patch.object(R.os,'geteuid',return_value=1000),patch('builtins.print') as pr:
   self.assertEqual(R.main(R.PRODUCTS[1],['source-offer']),0);self.assertEqual(json.loads(pr.call_args.args[0])['status'],'review-only')
 def test_preview_read_allowlist(self):
  with patch.object(R.subprocess,'run') as r,self.assertRaises(ValueError):R.bounded_read([D.ZFS,'destroy',DS]);r.assert_not_called()
if __name__=='__main__':unittest.main(verbosity=2)
