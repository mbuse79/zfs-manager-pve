#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Separate extension capability after exact signed installed release verification.
No authority is generated here. Existing normal CLI admission remains unchanged.
"""
import json, os
from pathlib import Path
import normal_dispatch as D, normal_policy as P
FEATURES=frozenset(('local-owned-create','local-restore-new','local-owned-incremental','local-owned-retention','local-latest-restore','local-recurring-snapshot','legacy-readonly-gui-conversion'))
def require_extension(product,feature,*,interactive=True):
 P.need(feature in FEATURES,'unknown extension')
 # Existing release verifier must retain its exact full-payload comparison and distinct
 # source/final signatures. Only a separate verified scheduler service may use the
 # noninteractive parameter; this module exposes no executable entrypoint.
 P.need(os.geteuid()==0,'root required')
 if interactive:D.get_root()
 commit=D.require_release(product,interactive=interactive)
 import release_gate as gate, source_offer as so
 e=D.path_root(Path('/var/lib')/product/'normal-release-evidence',directory=True)
 for name in ('extension-release.json','extension-release.json.sig'):D.path_root(e/name)
 body=gate.signed(e,'extension-release.json');runtime=gate.regular(e/'runtime-release.json')
 features=body.get('features');P.need(type(features) is list and features==sorted(set(features)) and set(features)<=FEATURES and feature in features,'feature not independently released')
 expected=dict(purpose='normal-local-owned-extension-v1',product=product,commit=commit,runtime_capability_sha256=so.digest(runtime),features=features,scope='standalone-explicit-new-owned-filesystems-only')
 P.need(body==expected,'separate exact extension release capability absent or different')
 return commit

def capability_digest(product):
 import source_offer as so
 e=D.path_root(Path('/var/lib')/product/'normal-release-evidence',directory=True)
 return so.digest(D.path_root(e/'extension-release.json').read_bytes())
