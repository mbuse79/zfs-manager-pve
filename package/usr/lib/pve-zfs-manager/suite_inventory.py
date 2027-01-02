required="0.2.0~rc1"
pinned={'usr/lib/bumavory-zfs-inventory/cli.py': '3e7e9411f14fe98dc1d77c99456dbfbd77c3fea7d707ef185b5d800eae2097e9', 'usr/lib/bumavory-zfs-inventory/identity.json': 'a339b92b10b535a7109fc0631b17e8f89b7ec9db0dccd7db87fdaf50020575d1', 'usr/lib/bumavory-zfs-inventory/recurring_policy.py': 'cd3ed502fe4daf713292eb2d68cbd44b499a09c0eda364a077b76a11172185ab', 'usr/lib/bumavory-zfs-inventory/streams.py': '8624a0b0563d475ebf2edc1a2f3122e332406b8167f4e360793dac92558ecf2e', 'usr/lib/bumavory-zfs-inventory/summary.py': 'd3b2e9b79a4b08e899bacadf35d23e19b2bda0535443c74fd445b79139b65947', 'usr/sbin/bumavory-zfs-inventory': 'c9604c6a34a1d2258e92ac4f00c8bfc0397c29d89cc483b4511fc6e58b4ca945'}
# SPDX-License-Identifier: AGPL-3.0-only
import sys,os,stat,subprocess as sp,hashlib,json
from pathlib import Path as P
def blocked(why):
 print(json.dumps(dict(status='blocked',reason=why,write_authority=False)),file=sys.stderr)
 raise SystemExit(2)
def main():
 try:
  pkg='bumavory-zfs-inventory'
  state=sp.check_output(['/usr/bin/dpkg-query','-W','-f=${Status} ${Version}',pkg],timeout=4,stderr=sp.DEVNULL).decode()
  if state!='install ok installed '+required:blocked('optional-package-missing-or-incompatible')
  for name,digest in pinned.items():
   p=P('/')/name;s=p.lstat()
   if p.resolve()!=p or s.st_nlink!=1 or not stat.S_ISREG(s.st_mode) or s.st_uid or s.st_mode&0o022 or hashlib.sha256(p.read_bytes()).hexdigest()!=digest:blocked('inventory-drift')
 except (OSError,sp.SubprocessError):blocked('optional-package-unavailable')
 os.execv('/usr/sbin/'+pkg,[pkg,*sys.argv[1:]])
if __name__=='__main__':main()
