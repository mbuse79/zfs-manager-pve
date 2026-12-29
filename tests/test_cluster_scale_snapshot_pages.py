import collections,copy,json,subprocess,sys,time,types,unittest
from unittest.mock import patch,Mock
import zfsm_capacity as C,readonly_preview as R
COUNTS={'frequent':17340,'hourly':6212,'daily':796,'weekly':236,'monthly':127,'other-name':86}
def fixture_lines():
 # Synthetic exact observed class and pool totals, no production snapshot data.
 labels=[k for k,n in COUNTS.items() for _ in range(n)];rows=[]
 for i,label in enumerate(labels):
  pool='tank' if i<17677 else 'replica';ds=pool+'/data/subvol-'+str(100+i//1600)+'-disk-0';snap=('zfs-auto-snap_'+label+'-' if label!='other-name' else 'manual-')+f'{i:06d}';rows.append(f'{ds}@{snap}\t{i+1}\t{1700000000+i}\t{i%71}')
 return sorted(rows,key=lambda x:x.split('\t',1)[0].encode())
LINES=fixture_lines();POOL=[dict(name='tank',size=1000,allocated=100,free=900,health='ONLINE',capacity_percent=10,level='normal'),dict(name='replica',size=1000,allocated=150,free=850,health='ONLINE',capacity_percent=15,level='normal')]
class Tests(unittest.TestCase):
 def rows(self,lines=LINES):return C.iter_snapshot_lines(iter(lines),require_guid=True,ordered=True)
 def test_actual_size_fixture_capacity_counts(self):
  policy={'frequent':9,'hourly':24,'daily':7,'weekly':3,'monthly':3,'yearly':2};r=C.build_report(POOL,self.rows(),policy,now=1798000000);self.assertEqual(r['total_snapshots'],24797);self.assertEqual(r['labels'],COUNTS);self.assertEqual({x['pool']:x['snapshots'] for x in r['pool_snapshot_summary']},{'tank':17677,'replica':7120});self.assertEqual(min(x['oldest_creation'] for x in r['pool_snapshot_summary']),1700000000);self.assertEqual(max(x['newest_creation'] for x in r['pool_snapshot_summary']),1700024796);self.assertEqual(r['snapshot_used_total_bytes'],sum(i%71 for i in range(24797)));self.assertFalse(r['actions_performed']);self.assertFalse(r['snapshot_used_is_reclaim_forecast']);f=next(x for x in r['retention'] if x['label']=='frequent');self.assertEqual(f['keep'],9);self.assertGreater(f['over_keep_observed'],0);self.assertFalse(f['over_keep_is_deletion_forecast'])
 def test_capacity_pagination_and_stale_usage(self):
  a=C.build_report(POOL,self.rows(),{},top_limit=4);b=C.build_report(POOL,self.rows(),{},offset=4,top_limit=4,expected=a['capacity_view_sha256']);self.assertFalse(set(x['dataset'] for x in a['top_datasets'])&set(x['dataset'] for x in b['top_datasets']));self.assertEqual(b['page']['total'],a['datasets_with_snapshots']);rows=list(LINES);bits=rows[0].split('\t');bits[-1]='999';rows[0]='\t'.join(bits)
  with self.assertRaisesRegex(C.AuditError,'inventory changed'):C.build_report(POOL,self.rows(rows),{},offset=4,top_limit=4,expected=a['capacity_view_sha256'])
 def test_capacity_binds_full_pool_inventory(self):
  baseline=C.build_report(POOL,self.rows(),{},top_limit=4);reordered=C.build_report(list(reversed(POOL)),self.rows(),{},offset=4,top_limit=4,expected=baseline["capacity_view_sha256"]);self.assertEqual(reordered["capacity_view_sha256"],baseline["capacity_view_sha256"])
  for field,value in [("allocated",900),("free",100),("health","DEGRADED"),("size",2000),("capacity_percent",90),("level","critical")]:
   changed=copy.deepcopy(POOL);changed[0][field]=value
   with self.subTest(field=field),self.assertRaisesRegex(C.AuditError,"inventory changed"):C.build_report(changed,self.rows(),{},offset=4,top_limit=4,expected=baseline["capacity_view_sha256"])
  with self.assertRaisesRegex(C.AuditError,"absent pool"):C.build_report([POOL[0]],self.rows(),{})
  with self.assertRaisesRegex(C.AuditError,"duplicate pool"):C.build_report(POOL+[POOL[0]],self.rows(),{})
 def test_snapshot_pages_exact_stable_identity_and_final_page(self):
  a=C.snapshot_page_from_rows(self.rows(),limit=200);b=C.snapshot_page_from_rows(self.rows(),offset=200,limit=200,expected=a['inventory_sha256']);self.assertEqual(a['matched_snapshots'],24797);self.assertEqual(len(a['snapshots']),200);self.assertFalse(set(x['guid'] for x in a['snapshots'])&set(x['guid'] for x in b['snapshots']));last=C.snapshot_page_from_rows(self.rows(),offset=24700,limit=200,expected=a['inventory_sha256']);self.assertEqual(len(last['snapshots']),97);self.assertIsNone(last['page']['next_offset']);self.assertFalse(last['actions_performed'])
  rows=list(LINES);bits=rows[0].split('\t');bits[-1]='999';rows[0]='\t'.join(bits);self.assertEqual(C.snapshot_page_from_rows(self.rows(rows),offset=200,limit=200,expected=a['inventory_sha256'])['inventory_sha256'],a['inventory_sha256']);bits[1]='999999';rows[0]='\t'.join(bits)
  with self.assertRaisesRegex(C.AuditError,'inventory changed'):C.snapshot_page_from_rows(self.rows(rows),offset=200,limit=200,expected=a['inventory_sha256'])
 def test_prefix_and_offset_filter_no_native_args(self):
  a=C.snapshot_page_from_rows(self.rows(),prefix='replica',limit=10);self.assertEqual(a['matched_snapshots'],7120);self.assertRaises(C.AuditError,C.snapshot_page_from_rows,self.rows(),prefix='tank',offset=10,expected=a['inventory_sha256']);self.assertEqual(a['total_snapshots'],24797);self.assertTrue(all(x['dataset'].startswith('replica/') for x in a['snapshots']));self.assertRaises(C.AuditError,C.snapshot_page_from_rows,self.rows(),offset=10);self.assertRaises(C.AuditError,C.snapshot_page_from_rows,self.rows(),prefix='tank/../x');self.assertRaises(C.AuditError,C.snapshot_page_from_rows,self.rows(),limit=201)
 def test_duplicate_order_bad_guid_and_row_limit(self):
  with self.assertRaisesRegex(C.AuditError,'strictly ordered'):list(self.rows([LINES[0],LINES[0]]))
  with self.assertRaises(C.AuditError):list(self.rows(['tank@snap\t0\t1\t1']))
  with self.assertRaisesRegex(C.AuditError,'row limit'):list(C.iter_snapshot_lines(LINES[:3],require_guid=True,ordered=True,max_rows=2))
 def producer(self,script):
  real=subprocess.Popen;procs=[]
  def launch(argv,**kw):self.assertEqual(argv,C.SNAP_COMMAND);p=real([sys.executable,'-B','-c',script],**kw);procs.append(p);return p
  return launch,procs
 def test_actual_streaming_subprocess_24797_rows(self):
  script="import sys\nfor i in range(24797): print(f'tank/data/ds@zfs-auto-snap_frequent-{i:06d}\\t{i+1}\\t{1700000000+i}\\t1')";launch,procs=self.producer(script)
  with patch.object(C.subprocess,'Popen',side_effect=launch):
   with C.native_snapshot_stream(timeout=10) as raw:r=C.build_report(POOL,C.iter_snapshot_lines(raw,require_guid=True,ordered=True),{'frequent':9});self.assertEqual(r['total_snapshots'],24797);self.assertEqual(r['snapshot_used_total_bytes'],24797)
  self.assertEqual(procs[0].poll(),0)
 def test_actual_stream_limit_timeout_and_nonzero_no_partial(self):
  for script,reason,timeout in [("print('x'*5000)",'line limit',2),("import time;time.sleep(2)",'timeout',.15),("print('tank@s\\t1\\t1\\t1');raise SystemExit(4)",'native snapshot query failed',2)]:
   with self.subTest(reason=reason):
    launch,procs=self.producer(script)
    with patch.object(C.subprocess,'Popen',side_effect=launch):
     with self.assertRaisesRegex(C.AuditError,reason):
      with C.native_snapshot_stream(timeout=timeout) as raw:C.build_report(POOL,C.iter_snapshot_lines(raw,require_guid=True,ordered=True),{})
    self.assertIsNotNone(procs[0].poll())
 def test_observed_policy_propagated_into_capacity(self):
  facts=[dict(label='frequent',configured=True,keep=9),dict(label='daily',configured=None,keep=None)];cap=Mock(return_value=dict(actions_performed=False,total_snapshots=24797));module=types.SimpleNamespace(collect_report=cap,AuditError=C.AuditError)
  with patch.dict(sys.modules,{'zfsm_capacity':module}):r=R.manager_report(lambda:{'status':'available'},lambda:facts)
  self.assertEqual(cap.call_args.kwargs['policy'],{'frequent':9,'daily':None});self.assertEqual(r['total_snapshots'],24797)
 def test_explicit_limit_failure_not_zero_or_partial(self):
  cap=Mock(side_effect=C.AuditError('limit','inventory-limit'));module=types.SimpleNamespace(collect_report=cap,AuditError=C.AuditError)
  with patch.dict(sys.modules,{'zfsm_capacity':module}):r=R.manager_report(lambda:{'status':'available'},lambda:[])
  self.assertEqual(r['availability']['reason'],'inventory-limit');self.assertIsNone(r['total_snapshots']);self.assertIsNone(r['capacity']);self.assertFalse(r['actions_performed'])
if __name__=='__main__':unittest.main(verbosity=2)
