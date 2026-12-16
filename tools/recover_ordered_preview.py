#!/usr/bin/env python3
"""One-shot recovery using installed guards; canonicalize node order only.

For older runtimes with order-sensitive recovery previews. Does not overwrite
installed files, delete locks, stop services or bypass state/transaction checks.
"""
import argparse
import json
import os
from pathlib import Path
import re
import sys


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--expected-lease',required=True)
    parser.add_argument('--confirm',action='store_true',required=True)
    args=parser.parse_args(argv)
    if os.geteuid()!=0 or not re.fullmatch('[a-f0-9]{32}',args.expected_lease):raise ValueError('Root and exact expected lease ID required')
    sys.path.insert(0,'/usr/lib/pve-zfs-manager')
    import zfsm_control as ctl
    import zfsm_fleet as fleet
    original=fleet.recovery_evidence
    def ordered():
        evidence=original()  # All original quorum, expiry, process, package and transaction checks.
        if evidence['lease']['id']!=args.expected_lease:raise ctl.ControlError('Expected lease changed')
        if evidence['lease']['owner']!=ctl.node_name():raise ctl.ControlError('Run on the original lease owner')
        nodes=evidence['nodes']
        if not nodes or any(row.get('healthy') is not True for row in nodes):raise ctl.ControlError('All recovery nodes must be healthy')
        if len({row['node'] for row in nodes})!=len(nodes):raise ctl.ControlError('Duplicate recovery node')
        return {**evidence,'nodes':sorted(nodes,key=lambda row:row['node'])}
    # Only this helper process changes the function binding. The installed
    # recover() still performs a fresh evidence read, consumes the exact plan,
    # acquires the native lock, rechecks the lease and writes its normal audit.
    fleet.recovery_evidence=ordered
    try:
        plan=fleet.recovery_preview()
        print(json.dumps({'preview':plan},ensure_ascii=False),flush=True)
        result=fleet.recover(plan['plan'])
        print(json.dumps({'recovered':result},ensure_ascii=False),flush=True)
    finally:fleet.recovery_evidence=original
    return 0


if __name__=='__main__':
    try:raise SystemExit(main())
    except Exception as exc:
        print('STOP: '+str(exc),file=sys.stderr);raise SystemExit(1)
