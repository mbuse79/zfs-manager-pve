#!/usr/bin/python3 -I
"""Installed additionally as zfs-auto-snapshot, retaining existing cron grammar."""
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from zfsm_scheduler import dispatch

if __name__=='__main__':
    try:
        result=dispatch(sys.argv[1:])
        if '--quiet' not in sys.argv:print(json.dumps(result))
    except Exception as exc:
        print('ZFSM guarded AutoSnap stopped: '+str(exc),file=sys.stderr)
        raise SystemExit(1)
