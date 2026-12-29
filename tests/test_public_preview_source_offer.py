PRODUCT='pve-zfs-manager'
VERSION='1.2.1-rc6'
import json,sys,unittest,subprocess,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT));import channels as ch,source_offer as so
class T(unittest.TestCase):
 def test_active_preview_template_review(self):
  p=PRODUCT;lib=ROOT/'package/usr/lib'/p;out=ch.preview((lib/'readonly_preview.py').read_text(),p,None);self.assertIn("'status': 'review-only'",out);self.assertNotIn('source_url',out)
 def test_active_preview_verified_metadata_render(self):
  # Pure renderer fixture; no signature, approval, network call or public availability claim.
  p=PRODUCT;lib=ROOT/'package/usr/lib'/p;c='0123456789abcdef0123456789abcdef01234567';h='a'*64;v=VERSION;url='https://github.com/'+so.REPOSITORIES[p]+'/releases/download/source-'+c+'/'+p+'-'+v+'-'+h+'.zip';info={'product':p,'version':v,'commit':c,'sha':h,'build':'b'*64,'url':url};out=ch.preview((lib/'readonly_preview.py').read_text(),p,info)
  with tempfile.TemporaryDirectory() as td:
   x=Path(td)/p;x.mkdir();(x/'readonly_preview.py').write_text(out);r=json.loads(subprocess.check_output([sys.executable,'-B',str(x/'readonly_preview.py'),'source-offer'],text=True));self.assertEqual(r['source_url'],url);self.assertEqual(r['source_sha256'],h);self.assertEqual(r['commit'],c);self.assertEqual(r['status'],'available');self.assertEqual(r['scope'],'local-owned-functional-preview');self.assertFalse(r['full_release'])
if __name__=='__main__':unittest.main(verbosity=2)
