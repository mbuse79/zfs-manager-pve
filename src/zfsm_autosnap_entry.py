#!/usr/bin/python3 -I
"""Installed additionally as zfs-auto-snapshot, retaining existing cron grammar."""
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from zfsm_scheduler import dispatch


def main(argv=None):
    from zfsm_control import BusyError
    argv=sys.argv[1:] if argv is None else argv
    try:result=dispatch(argv)
    except BusyError as exc:
        print('INFO: ZFSM AutoSnap deferred: '+str(exc),file=sys.stderr);return 0
    except Exception as exc:
        print('ZFSM guarded AutoSnap stopped: '+str(exc),file=sys.stderr);return 1
    if '--quiet' not in argv:print(json.dumps(result))
    for row in result.get('deferred_groups',[]):print('INFO: ZFSM group deferred: '+json.dumps(row),file=sys.stderr)
    for row in result.get('errors',[]):print('ZFSM group failed: '+json.dumps(row),file=sys.stderr)
    return 1 if result.get('errors') else 0


if __name__=='__main__':raise SystemExit(main())
