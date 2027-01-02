# SPDX-License-Identifier: AGPL-3.0-only
from pathlib import Path as P
import os,shutil,tempfile,subprocess,sys
HERE=P(__file__).resolve().parent
os.environ['SOURCE_DATE_EPOCH']='1798898400'
def build(root,out):
 with tempfile.TemporaryDirectory() as t:
  stage=P(t)/'package';shutil.copytree(root,stage)
  for p in (stage,*stage.rglob('*')):os.utime(p,(1798898400,1798898400))
  values={}
  for line in (stage/'DEBIAN/control').read_text().splitlines():
   if ': ' in line: k,v=line.split(': ',1);values[k]=v
  out.mkdir(parents=True,exist_ok=True)
  subprocess.run(['dpkg-deb','--root-owner-group','-Zxz','-b',stage,out/(values['Package']+'_'+values['Version']+'_all.deb')],check=True)
if __name__=='__main__':build(P(sys.argv[1]),P(sys.argv[2]))
