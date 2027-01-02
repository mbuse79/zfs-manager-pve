#!/usr/bin/python3 -I
"""Installed additionally as zfs-auto-snapshot, retaining existing cron grammar."""
import json
from pathlib import Path
import sys
import time
sys.path.insert(0,str(Path(__file__).resolve().parent))
from zfsm_scheduler import dispatch


def main(argv=None):
    from zfsm_control import BusyError
    argv = sys.argv[1:] if argv is None else argv
    start = time.monotonic()

    def report(status, **counts):
        if '--syslog' in argv:
            import syslog
            label = next((a.split('=', 1)[1] for a in argv if a.startswith('--label=')), None)
            if label is None and '--label' in argv:
                label = next(iter(argv[argv.index('--label')+1:]), None)
            syslog.openlog('zfsm-autosnap')
            syslog.syslog(syslog.LOG_WARNING if status != 'complete' else syslog.LOG_INFO,
                          json.dumps(dict(label=label, status=status,
                                          seconds=round(time.monotonic()-start, 1), **counts)))

    try:
        result = dispatch(argv)
    except BusyError as exc:
        report('deferred')
        print('INFO: ZFSM AutoSnap deferred: '+str(exc), file=sys.stderr)
        return 0
    except Exception as exc:
        report('failed')
        print('ZFSM guarded AutoSnap stopped: '+str(exc), file=sys.stderr)
        return 1
    errors = result.get('errors', [])
    deferred = result.get('deferred_groups', [])
    report('failed' if errors else 'deferred' if deferred else 'complete',
           created=len(result['created']), deleted=len(result['deleted']),
           errors=len(errors), deferred=len(deferred), retry_rounds=result.get('retry_rounds',0))
    if '--quiet' not in argv:
        print(json.dumps(result))
    for row in deferred:
        print('INFO: ZFSM group deferred: '+json.dumps(row), file=sys.stderr)
    for row in errors:
        print('ZFSM group failed: '+json.dumps(row), file=sys.stderr)
    return 1 if errors else 0


if __name__=='__main__':raise SystemExit(main())
