import json,re,subprocess,unittest
from pathlib import Path
from zfsm_capacity import snapshot_page_from_rows,build_report
ROOT=Path(__file__).resolve().parents[1]
LIB=ROOT/'package/usr/lib/pve-zfs-manager'
PYTHON=LIB/'manager_patch.py'
class Paging(unittest.TestCase):
 def setUp(self):
  self.source=PYTHON.read_text();self.model=self.source.split('// BEGIN ZFSM BOUNDED READ-ONLY PAGE MODEL',1)[1].split('// END ZFSM BOUNDED READ-ONLY PAGE MODEL',1)[0].split('\n',1)[1]
 def js(self,*fixtures):
  js=self.model+'\nconst cases='+json.dumps(fixtures)+';\nfor(const c of cases){const r=zfsmPageModel(c.data,c.kind,c.req); if((r!==null)!==c.ok)throw Error(JSON.stringify(c.req)); if(r&&r.rows.length>200)throw Error("unbounded");}\n'
  subprocess.run(['node','-e',js],check=True,capture_output=True,text=True,timeout=10)
 def test_24797_exact_token_partial_snapshot_page(self):
  rows=[dict(dataset='tank/a' if i<10000 else 'tank/b',snapshot=f's{i:05}',guid=str(i+1),creation=1700000000,used=i) for i in range(24797)]
  wrap=lambda p:dict(product='pve-zfs-manager',mode='read-only-source-preview',actions_performed=False,availability={'status':'available'},total_snapshots=p['total_snapshots'],snapshot_page=p)
  p1=snapshot_page_from_rows(rows,limit=50,prefix='tank/a')
  p2=snapshot_page_from_rows(rows,offset=50,limit=50,prefix='tank/a',expected=p1['page']['expected_sha256'])
  a=dict(offset=0,limit=50,dataset='tank/a',token=None,identity=None);b=dict(a,offset=50,token=p1['page']['expected_sha256'],identity=p1['inventory_sha256'])
  self.js(dict(data=wrap(p1),kind='snapshots',req=a,ok=True),dict(data=wrap(p2),kind='snapshots',req=b,ok=True),dict(data=wrap(p2),kind='snapshots',req=dict(b,token='e'*64),ok=False),dict(data=wrap(p2),kind='snapshots',req=dict(b,dataset='tank/b'),ok=False),dict(data=wrap(p2),kind='snapshots',req=dict(b,identity='e'*64),ok=False))
  self.assertEqual(p1['total_snapshots'],24797);self.assertEqual(len(p1['snapshots']),50)
 def test_capacity_page_response_or_errors(self):
  rows=[dict(dataset=f'tank/d{i}',snapshot='s',guid=str(i+1),creation=1700000000,used=i) for i in range(70)]
  pools=[dict(name='tank',size=1000,allocated=200,free=800,health='ONLINE',capacity_percent=20.0,level='normal')]
  policy={k:None for k in ('frequent','hourly','daily','weekly','monthly','yearly')}
  p1=build_report(pools,rows,policy,top_limit=50,offset=0)
  p2=build_report(pools,rows,policy,top_limit=50,offset=50,expected=p1['page']['expected_sha256'])
  wrap=lambda p:dict(product='pve-zfs-manager',mode='read-only-source-preview',actions_performed=False,availability={'status':'available'},total_snapshots=p['total_snapshots'],capacity=p)
  a=dict(offset=0,limit=50,dataset='',token=None,identity=None);b=dict(a,offset=50,token=p1['page']['expected_sha256'],identity=p1['capacity_view_sha256'])
  fail=dict(wrap(p1),availability={'status':'unavailable'})
  altered=dict(p2,page=dict(p2['page'],next_offset=51))
  self.js(dict(data=wrap(p1),kind='capacity',req=a,ok=True),dict(data=wrap(p2),kind='capacity',req=b,ok=True),dict(data=fail,kind='capacity',req=a,ok=False),dict(data=wrap(altered),kind='capacity',req=b,ok=False))
 def test_contract_legacy_unchanged_and_manual_only(self):
  api=(LIB/'PVE/API2/ZFSSnapshotViewer.pm').read_text();region=api.split('# Additional explicitly paged read-only endpoints.',1)[1].split("name => 'snapshots'",1)[0]
  self.assertIn("method=>'GET'",region);self.assertIn("['Sys.Audit']",region);self.assertIn("'-IB', '/usr/lib/pve-zfs-manager/readonly_preview.py'",region);self.assertIn('2_000_000',region);self.assertIn('alarm(35)',region)
  self.assertIn('if @rows >= 10_000',api)
  section=self.source.split('var pageState=',1)[1].split('var renderCapacity',1)[0]
  self.assertNotIn('state.snapshots',section);self.assertNotIn('zfsmBatch',section);self.assertNotIn("method:'POST'",section);self.assertNotIn('setInterval',section);self.assertIn('expected_sha256',section);self.assertIn('pageState.serial',section)
 def test_full_generated_javascript_syntax(self):
  import manager_patch
  subprocess.run(['node','--check'],input=manager_patch.BLOCK,text=True,capture_output=True,check=True,timeout=10)
