#!/usr/bin/env python3
"""Fixed-path entry point: ignore environment and user Python import paths."""
import sys
from pathlib import Path

# Python -I intentionally omits the script directory; only the installed,
# package-owned runtime is added, never cwd or caller supplied PYTHONPATH.
sys.path.insert(0,str(Path(__file__).resolve().parent))
from zfsm_safety import main
from zfsm_control import BusyError

if __name__=='__main__':
    try:raise SystemExit(main())
    except BusyError as exc:
        print('INFO: ZFSM mutation deferred: '+str(exc),file=sys.stderr);raise SystemExit(75)
    except Exception as exc:
        print('ZFSM safety stop: '+str(exc),file=sys.stderr)
        raise SystemExit(1)
