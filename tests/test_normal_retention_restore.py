import copy,tempfile,time,unittest,uuid
from pathlib import Path
from unittest.mock import patch,Mock
import normal_retention as A, normal_functional as F, normal_policy as P
class Tests(unittest.TestCase):
 def setUp(self):
  self.name='tank/bumavory-manual-a';self.row=dict(dataset=self.name,guid='11',pool_guid='99',creation_receipt='a'*64,quota_bytes=67108864,owner='normal-local-opt-in-v1');self.a='bumavory-manual-old';self.b='bumavory-manual-new';self.c='unknown';self.labels=[self.a,self.b,self.c];self.facts={k:dict(guid=str(i+101),txg=i+12,users=0,clones='-',deferred=False) for i,k in enumerate(self.labels)};self.rec={k:dict(dataset_guid='11',label=k,snapshot_guid=self.facts[k]['guid'],created_utc=1,receipt_sha256='e'*64,owned=True) for k in [self.a,self.b]};self.inv={self.name+'@'+k:v['guid'] for k,v in self.facts.items()};self.ds={self.name:'11','tank':'99'};self.bm={};self.boot=str(uuid.uuid4());self.scheduler='a'*64
 def native(self,name):
  self.assertEqual(name,self.name);now=int(time.time());return dict(node='fixture',boot_id=self.boot,observed_at=now,pve_version='9.3.1',quorum='standalone-verified',members={'fixture':True},pools={'tank':{'guid':'99','health':'ONLINE'}},tasks=[],pbs={'state':'idle','observed_at':now},replication={'state':'idle','next_due':None,'failures':0,'observed_at':now},snapshot_jobs={'state':'idle','next_due':None,'failures':0,'observed_at':now},scheduler_sources={k:{'observed_at':now,'state':'verified-paused','identity_sha256':self.scheduler} for k in ('legacy_cron','legacy_periodic','systemd_timers','systemd_paths','native_replication','external_jobs')},snapshot_inventory=copy.deepcopy(self.inv),dataset=dict(name=name,guid='11',pool_guid='99',type='filesystem',readonly=False,encrypted=False,snapshots={k:v['guid'] for k,v in self.facts.items()}))
 def propose(self,keep=1):return A.proposal(self.row,keep,'pve-zfs-manager',self.native,lambda r,l,s:copy.deepcopy(self.rec[l]),lambda n,l:l in self.rec,snapshot=lambda k:copy.deepcopy(self.facts[k.split('@')[1]]),bookmarks=lambda:dict(self.bm),datasets=lambda:dict(self.ds))
 def plan(self):return P.digest(A.plan_for(self.propose(),self.a,'f'*40,'pve-zfs-manager'))
 def test_keep_unknown_and_newest(self):
  r=self.propose();self.assertEqual(r['candidates'],[self.a]);self.assertIn('not-positively-owned',r['protected'][self.c]);self.assertIn('keep/newest',r['protected'][self.b]);self.assertEqual(self.propose(2)['candidates'],[])
 def test_native_txg_not_receipt_clock(self):
  self.rec[self.a]['created_utc']=99999;self.assertEqual(self.propose()['candidates'],[self.a])
 def test_all_shared_lineages_protected(self):
  self.inv['tank/foreign@same']='101';self.inv['tank/foreign@new']='102';r=self.propose();self.assertEqual(r['candidates'],[]);self.assertIn('shared-lineage',r['protected'][self.a]);self.assertIn('shared-lineage',r['protected'][self.b])
 def peers(self,unknown=False,diverged=False):
  peer='tank/bumavory-manual-peer';row=dict(self.row,dataset=peer,guid='22',creation_receipt='a'*64)
  # Remove unknown live head so exact owned common head is latest on both.
  self.facts.pop(self.c,None);self.inv.pop(self.name+'@'+self.c,None);self.inv[peer+'@'+self.a]='101';self.inv[peer+'@'+self.b]='102';facts={k:copy.deepcopy(self.facts[k]) for k in (self.a,self.b)};proof=dict(self.rec[self.b],dataset_guid='22')
  if diverged:self.inv[peer+'@foreign']='999';facts['foreign']=dict(guid='999',txg=99,users=0,clones='-',deferred=False)
  return {peer:dict(row=row,snapshots={k:v['guid'] for k,v in facts.items()},latest='foreign' if diverged else self.b,positive_latest=None if unknown or diverged else proof,facts=facts,guard='f'*64)}
 def test_explicit_peer_newest_common_allows_old_only(self):
  p=self.peers();r=A.select(self.row,1,self.facts,self.rec,self.inv,self.bm,p);self.assertEqual(r['candidates'],[self.a]);self.assertIn('shared-lineage',r['protected'][self.b])
 def test_unknown_peer_and_diverged_head_never_pruned(self):
  for unknown,diverged in [(True,False),(False,True)]:
   with self.subTest(unknown=unknown,diverged=diverged):
    p=self.peers(unknown,diverged);self.assertEqual(A.select(self.row,1,self.facts,self.rec,self.inv,self.bm,p)['candidates'],[])
 def test_additional_unknown_peer_still_protects(self):
  p=self.peers();self.inv['tank/external@old']='101';self.assertEqual(A.select(self.row,1,self.facts,self.rec,self.inv,self.bm,p)['candidates'],[])
 def test_incomplete_or_replaced_peer_inventory_fails(self):
  p=self.peers();entry=next(iter(p.values()));entry['snapshots'][self.a]='999';self.assertRaises(ValueError,A.select,self.row,1,self.facts,self.rec,self.inv,self.bm,p)
 def test_declared_peer_changed_approval_blocks(self):
  p=self.peers();defp=lambda: A.proposal(self.row,1,'pve-zfs-manager',self.native,lambda r,l,s:copy.deepcopy(self.rec[l]),lambda n,l:l in self.rec,snapshot=lambda k:copy.deepcopy(self.facts[k.split('@')[1]]),bookmarks=lambda:{},datasets=lambda:dict(self.ds),peers=lambda:copy.deepcopy(p))
  self.ds[next(iter(p))]='22';h=P.digest(A.plan_for(defp(),self.a,'f'*40,'pve-zfs-manager'))
  with tempfile.TemporaryDirectory() as d:
   k=Mock()
   def confirm(_):next(iter(p.values()))['guard']='e'*64;return h
   self.assertRaises(ValueError,A.apply,Path(d),'pve-zfs-manager','f'*40,self.a,h,defp,confirm,k);k.assert_not_called()
 def test_bookmark_protected(self):
  self.bm['tank/foreign#base']='101';self.assertIn('bookmark-lineage',self.propose()['protected'][self.a])
 def test_hold_clone_deferred_protected(self):
  for k,v,why in [('users',1,'held'),('clones','tank/clone','cloned'),('deferred',True,'deferred-destroy')]:
   with self.subTest(k=k):
    old=self.facts[self.a][k];self.facts[self.a][k]=v;self.assertIn(why,self.propose()['protected'][self.a]);self.facts[self.a][k]=old
 def test_unknown_only_never_pruned(self):
  self.rec.clear();self.assertEqual(self.propose()['candidates'],[])
 def test_bad_record_not_silently_adopted(self):
  self.rec[self.a]['snapshot_guid']='999';self.assertRaises(ValueError,self.propose)
 def test_same_txg_unknown_order_fails_closed(self):
  self.facts[self.b]['txg']=self.facts[self.a]['txg'];self.assertRaises(ValueError,self.propose)
 def test_no_unsafe_keep(self):
  for k in [0,97,True]:self.assertRaises(ValueError,self.propose,k)
 def test_native_parser_exact(self):
  f=A.native_snapshot(self.name+'@'+self.a,lambda _: 'guid\t101\ncreatetxg\t12\nuserrefs\t0\nclones\t-\ndefer_destroy\toff\n');self.assertEqual(f,self.facts[self.a]);self.assertRaises(ValueError,A.native_snapshot,'x',lambda _: 'guid\t101\nuserrefs\t0\n')
 def test_native_bookmark_parser(self):
  self.assertEqual(A.native_bookmarks(lambda _: 'tank#base\t101\n'),{'tank#base':'101'});self.assertEqual(A.native_bookmarks(lambda _: ''),{});self.assertRaises(ValueError,A.native_bookmarks,lambda _: 'tank@base\t101\n')
 def mutate(self,argv,n):
  self.assertEqual(argv,[F.D.ZFS,'destroy',self.name+'@'+self.a]);self.assertEqual(n,self.name+'@'+self.a);del self.inv[n];del self.facts[self.a];del self.rec[self.a]
 def test_exact_run_receipt_and_tombstone(self):
  with tempfile.TemporaryDirectory() as d:
   q=Path(d);h=self.plan();result=A.apply(q,'pve-zfs-manager','f'*40,self.a,h,self.propose,lambda _:h,kernel=self.mutate);self.assertEqual(result['status'],'owned-single-snapshot-pruned');self.assertEqual(result['proof_retained'],'e'*64);self.assertTrue((q/(h+'.intent.json')).exists());self.assertEqual(P.read(q,h+'.result.json'),result);self.assertRaises(ValueError,A.apply,q,'pve-zfs-manager','f'*40,self.a,h,self.propose,lambda _:h,kernel=lambda *_:self.fail('replayed'))
 def test_changed_approval_blocks_kernel(self):
  with tempfile.TemporaryDirectory() as d:
   q=Path(d);h=self.plan();kernel=Mock()
   def confirm(_):self.bm['tank#base']='101';return h
   self.assertRaises(ValueError,A.apply,q,'pve-zfs-manager','f'*40,self.a,h,self.propose,confirm,kernel);kernel.assert_not_called();self.assertFalse(list(q.iterdir()))
 def test_wrong_digest_blocks_kernel(self):
  with tempfile.TemporaryDirectory() as d:
   k=Mock();self.assertRaises(ValueError,A.apply,Path(d),'pve-zfs-manager','f'*40,self.a,'0'*64,self.propose,lambda _:'0'*64,k);k.assert_not_called()
 def test_ambiguous_never_retry(self):
  with tempfile.TemporaryDirectory() as d:
   q=Path(d);h=self.plan();k=Mock(side_effect=RuntimeError('unknown result'));self.assertRaises(RuntimeError,A.apply,q,'pve-zfs-manager','f'*40,self.a,h,self.propose,lambda _:h,k);self.assertEqual(P.read(q,h+'.result.json')['status'],'ambiguous-do-not-retry-or-delete');self.assertRaises(ValueError,A.apply,q,'pve-zfs-manager','f'*40,self.a,h,self.propose,lambda _:h,k);k.assert_called_once()
 def test_ambiguous_new_plan_same_guid_never_retry(self):
  with tempfile.TemporaryDirectory() as d:
   q=Path(d);h=self.plan();k=Mock(side_effect=RuntimeError('unknown result'));self.assertRaises(RuntimeError,A.apply,q,'pve-zfs-manager','f'*40,self.a,h,self.propose,lambda _:h,k)
   self.scheduler='d'*64;new=self.plan();self.assertNotEqual(h,new)
   self.assertRaisesRegex(ValueError,'never retry',A.apply,q,'pve-zfs-replication-manager','f'*40,self.a,P.digest(A.plan_for(self.propose(),self.a,'f'*40,'pve-zfs-replication-manager')),self.propose,lambda _:new,k);k.assert_called_once()
 def test_release_revalidation_after_tty_blocks(self):
  with tempfile.TemporaryDirectory() as d:
   q=Path(d);h=self.plan();k=Mock();v=Mock(side_effect=ValueError('capability changed'))
   self.assertRaises(ValueError,A.apply,q,'pve-zfs-manager','f'*40,self.a,h,self.propose,lambda _:h,k,verify=v);v.assert_called_once();k.assert_not_called();self.assertFalse(list(q.iterdir()))
 def test_final_collector_crosses_expiry_no_consume(self):
  with tempfile.TemporaryDirectory() as d:
   q=Path(d);h=self.plan();k=Mock();now=[100];calls=[0]
   def collect():
    calls[0]+=1
    if calls[0]==3:now[0]+=P.WINDOW
    return self.propose()
   self.assertRaisesRegex(ValueError,'expired during final collector',A.apply,q,'pve-zfs-manager','f'*40,self.a,h,collect,lambda _:h,k,clock=lambda:now[0]);k.assert_not_called();self.assertFalse(list(q.iterdir()))
 def test_expiry_after_durable_consume_no_kernel(self):
  with tempfile.TemporaryDirectory() as d:
   q=Path(d);h=self.plan();k=Mock();calls=[0]
   def clock():
    calls[0]+=1;return 100 if calls[0]<7 else 100+P.WINDOW
   self.assertRaisesRegex(ValueError,'expired before kernel',A.apply,q,'pve-zfs-manager','f'*40,self.a,h,self.propose,lambda _:h,k,clock=clock);k.assert_not_called();self.assertEqual(P.read(q,h+'.result.json')['status'],'blocked-before-kernel-expired-no-retry');self.assertEqual(len(list(q.glob('*.operation.json'))),1)
 def test_post_other_scheduler_drift_ambiguous(self):
  with tempfile.TemporaryDirectory() as d:
   q=Path(d);h=self.plan()
   def attack(*args):self.mutate(*args);self.scheduler='b'*64
   self.assertRaises(ValueError,A.apply,q,'pve-zfs-manager','f'*40,self.a,h,self.propose,lambda _:h,attack);self.assertEqual(P.read(q,h+'.result.json')['status'],'ambiguous-do-not-retry-or-delete')
 def test_kernel_never_force(self):
  with patch.object(A.sp,'run') as k:
   n=self.name+'@'+self.a
   for argv in ([F.D.ZFS,'destroy','-r',n],[F.D.ZFS,'destroy','-d',n],[F.D.ZFS,'rollback',n]):self.assertRaises(ValueError,A.exact_kernel,argv,n)
   k.assert_not_called();A.exact_kernel([F.D.ZFS,'destroy',n],n);k.assert_called_once()
 def test_entry_gate_before_new_commands(self):
  for argv,fn in [(['retention-plan',self.name,'1'],'retention_view'),(['retention-prune-one',self.name,'1',self.a,'a'*64],'retention_view'),(['restore-plan',self.name,self.a,'tank/bumavory-manual-b'],'restore_preview'),(['restore-verify',self.name,self.a,'tank/bumavory-manual-b'],'restore_verify')]:
   with patch.object(F.T,'require_extension',side_effect=ValueError('not signed')) as gate,patch.object(F,fn) as action:
    self.assertRaises(ValueError,F.main,argv);gate.assert_called_once();action.assert_not_called()
 def test_restore_plan_no_receive(self):
  t='tank/bumavory-manual-b';body=dict(source_guid='11',snapshot_guid='101',estimate=1024)
  with tempfile.TemporaryDirectory() as d,patch.object(F.D,'shared_lock_dir',return_value=Path(d)),patch.object(F,'owner',return_value=self.row),patch.object(F.R,'proposed',return_value=body) as p,patch.object(F.R,'stream') as k:
   ans=F.restore_preview(self.name,self.a,t,'f'*40);self.assertEqual(ans['status'],'restore-to-new-target-plan-only');self.assertFalse(ans['overwrites']);p.assert_called_once();k.assert_not_called()
 def test_restore_positive_and_mismatch(self):
  target=dict(self.row,dataset='tank/bumavory-manual-b',guid='22',creation_receipt='b'*64);ra=self.rec[self.a];rb=dict(ra,dataset_guid='22',receipt_sha256='c'*64);receipt=dict(status='full-send-complete',dry_run=dict(stream_sha256='d'*64,bytes=1024,dry_run=True),stream=dict(stream_sha256='d'*64,bytes=1024,dry_run=False));creation=dict(kind='full-send-new-target',receipt=receipt);proof=dict(kind='full-send',receipt=receipt)
  with tempfile.TemporaryDirectory() as d,patch.object(F.D,'shared_lock_dir',return_value=Path(d)),patch.object(F,'owner',side_effect=lambda n:self.row if n==self.name else target),patch.object(F,'native_owner',return_value={}),patch.object(F,'positive_snapshot',side_effect=lambda r,*_: ra if r==self.row else rb),patch.object(F,'dirs',return_value=Path(d)),patch.object(F,'safe_dir',side_effect=lambda p:p),patch.object(F,'read',side_effect=lambda p:creation if p.parent.name=='creation-proofs' else proof):
   out=F.restore_verify(self.name,self.a,target['dataset']);self.assertEqual(out['snapshot_guid'],'101');self.assertFalse(out['guest_restore']);rb['snapshot_guid']='999';self.assertRaises(ValueError,F.restore_verify,self.name,self.a,target['dataset']);rb['snapshot_guid']='101';proof['receipt']=dict(receipt,stream=dict(receipt['stream'],stream_sha256='0'*64));self.assertRaises(ValueError,F.restore_verify,self.name,self.a,target['dataset'])
if __name__=='__main__':unittest.main(verbosity=2)
