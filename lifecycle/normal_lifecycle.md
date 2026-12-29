# Normal installation proposal (not enabled in this proof)
The proof package's actual preinst remains an unconditional fail-closed block.
A reviewed future normal source revision may package the separate fresh-only
preinst below, after independent source/availability/build and normal PVE
acceptance. No old lab gate is weakened. RC5 runtime guards remain byte-identical.
Installing the normal payload must be inert: no PVE patching, no systemctl
daemon-reload, no service installation/enable/start, no cron edits or config
migrations. Existing unit definitions remain documentation-only.
- Fresh install: verified supported PVE 9.3.1, no existing product paths,
  integration or owned units. Unknown/old installation -> refuse.
- Configure: no host operations. Explicit local admin plan/review/activation
  is a separate, later reviewed entrypoint. A release must include honest
  read-only status/help and disabled functionality disclosure.
- Upgrade: refuse until an exact independently tested migration compatibility
  table and existing integration/datasets/configuration preimages exist.
- Remove/purge: refuse active integration/owned units; require explicit
  deactivation after a reviewed migration plan. Never remove backups,
  user policies, datasets, snapshots or replica chains.
- Each actual mutation requires separate local root opt-in, a fresh verified
  collector for quorum, member/node/pool GUIDs, PBS idle, replica and snapshot
  scheduler state, and exact scope. The synthetic implementation proves a
  single named **snapshot creation** only; no recursive operation, deletion,
  rollback, receive, inheritance/property set, automatic dispatch or retries.
- A real adapter must be code-reviewed, tested against actual PVE APIs and
  coordinator locks, enforce local root and verified signed release evidence,
  and preserve atomic CAS/receipt semantics; never trust a request body or
  environment variable for the evidence. No live adapter exists here.
