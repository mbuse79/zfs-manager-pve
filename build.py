#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import release_gate as gate,normal_payload as normal
if __name__!='__main__':raise SystemExit('BLOCK: source-first build entrypoint only')
try:
    if len(sys.argv)==4 and sys.argv[1]=='--build':
        normal.prepare_and_build(gate,Path(sys.argv[2]),'pve-zfs-manager','1.2.3-rc1',Path(sys.argv[3]))
    elif len(sys.argv)==3 and sys.argv[1]=='--public':gate.main(['public','pve-zfs-manager','1.2.3-rc1',sys.argv[2]])
    else:raise ValueError('verified evidence and destination required')
except Exception as exc:raise SystemExit('BLOCK: '+str(exc))
