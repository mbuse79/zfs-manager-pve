# ZFSM 1.2 cluster control (release candidate)

This candidate extends the native node panel at port 8006. It is not a second
portal. Automatic package distribution is **disabled** until a separately pinned
release key, a signed artifact, an installed test-node validation and an explicit
approval are present. Installing the DEB alone never approves a cluster target.

## Existing installations and migration

The existing guest-rules timer runs one worker: persistent exclusions, individual
policies, space sampling and approved cluster convergence. There is no second
prune timer. The installer and worker wrap recognized existing `zfs-auto-snapshot` cron command
paths, backing up every file, preserving timing, keep counts and disabled lines.
Unknown or competing schedules stop migration. The existing native snapshot
scheduler remains the global trigger; only its execution goes through the shared
ownership and replication barrier. Only newly tagged snapshots are pruned by the
new engine. Historical snapshots remain available for a separately confirmed
cleanup preview.

Individual rules require an additional explicit activation. Their storage is
`/etc/pve/priv/zfsm-control/retention.json`; standalone nodes use
`/var/lib/pve-zfs-manager/control`. Existing guest exclusion files and local
emergency settings are retained. The new cluster space defaults are 75% warning,
85% critical; they do not overwrite the old local emergency notification settings.
Package removal or rollback to an older version unwraps only ZFSM's exact cron
executable path, preserving subsequent edits to counts and disabled state.

## Safety and ownership

All online API snapshot/property writes, guest rules and emergency deletion use
one execution boundary. It checks quorum, current native owner and explicit
storage/config mapping; names can protect an unknown object but cannot authorize
one. It holds a cluster mutation lease, the native `pve-migrate-VMID` flock,
native guest config locks, and ZFS RM's `management.lock` when present. It refreshes
owner/config/GUID evidence after acquiring locks, and checks holds, clones,
bookmarks and transfer activity before exact deletion. Recursive deletion and
recursive rollback flags are refused. Legacy bounded ranges become a frozen
explicit list, with all dry-runs before the first deletion. A partial failure is
reported; there is no attempt to reconstruct deleted snapshots.

Native `__replicate_` snapshots, Proxmox snapshot metadata/state volumes, ZFS RM
checkpoints and independent backup targets remain protected. Passive native
replicas cannot create independent snapshots. Classification follows current
native guest placement, including HA changes. A passive property override records
its previous source/value and dataset GUID; promotion restores only an unchanged
owned override and respects explicit guest exclusions.

Guest policies use native UID plus restore time, not VMID alone. Duplicate,
missing or reused identities are rejected; ZFSM does not silently edit a guest
configuration to manufacture an identity. Dataset policies bind node plus GUID;
renaming/recreating a path cannot transfer authorization to an unrelated object.
Policy groups spanning pools run sequentially and are explicitly non-atomic.
A partial group stops further creation/pruning and requires review; completed
snapshots are reported and never silently deleted to simulate rollback. Legacy destructive guest operations
and historical cleanup still require stopped, unprotected guests. Automatic
pruning while a guest runs is limited to snapshots tagged by the current policy.

## Retention

All six integer counts must be supplied: `frequent`, `hourly`, `daily`, `weekly`,
`monthly`, `yearly`. Zero disables creation; it is not permission to delete an
entire category. Global cron counts remain defaults unless shared defaults are
explicitly saved. Custom rules use UTC calendar buckets (15 minutes/hour/day/ISO
week/month/year). The first eligible tick in a new bucket creates its snapshot.
New snapshots carry a policy generation and bucket property. A saved rule starts
a new generation: old snapshots are not automatically adopted or retrospectively
pruned merely because a count was reduced. Re-saving identical counts is a no-op.

A daily-only guest rule, for example:

```sh
zfsm control rule-save --scope vm --target 430 --keep '{"frequent":0,"hourly":0,"daily":3,"weekly":0,"monthly":0,"yearly":0}' --confirm
zfsm control activate-preview
# Inspect the task/JSON preview, then use its plan ID on that node:
zfsm control activate --plan PLAN_ID --confirm
```

The native GUI offers the same rule editor, previews and confirmation. A rule
with future snapshots enabled is shown as included even though its legacy cron
properties are suppressed to prevent a duplicate writer.

Historical cleanup is distinct:

```sh
zfsm control prune-preview --scope vm --target 430 --keep '{"frequent":0,"hourly":0,"daily":3,"weekly":0,"monthly":0,"yearly":0}'
zfsm control prune-apply --scope vm --target 430 --keep '{"frequent":0,"hourly":0,"daily":3,"weekly":0,"monthly":0,"yearly":0}' --plan PLAN_ID --confirm
```

Previews expire after five minutes, are private and single-use, and bind the
selected snapshot GUIDs and protection evidence. ZFS dry-run estimates are shown;
shared blocks mean estimates are not additive or a guaranteed amount of freed
space. A changed plan requires another preview. In this explicitly reviewed
cleanup, count zero selects all otherwise eligible automatic snapshots of that
category. Saving a rule or automatic policy pruning never does this.

## Cluster distribution and artifact trust

Read-only native discovery identifies existing, new and returning members. SSH
uses Proxmox's existing keys, HostKeyAlias and strict known-host checking. After a
strict cluster cache refresh, native replication.network (otherwise
migration.network) is passed to `PVE::SSHInfo::get_ssh_info`. This keeps address
selection inside Proxmox, including a configured routed/Fabric network. No keys,
credentials, DNS fallbacks, storage config, native replication jobs or network
configuration are created or changed by ZFSM.

A signed release attestation names the Debian version, source build ID, full
archive/DEB hashes and installed runtime hashes. Ed25519 verification uses a
separately root-pinned public-key fingerprint. A key shipped in a candidate is
not automatically trusted. A checksum alone is not a signature.

Example CLI workflow (files are staged by root; do not use a development key for
production):

```sh
zfsm control trust --key /var/lib/pve-zfs-manager/inbox/release.pub --fingerprint VERIFIED_FINGERPRINT --confirm
zfsm control stage --archive /var/lib/pve-zfs-manager/inbox/package.zip --manifest /var/lib/pve-zfs-manager/inbox/release.json --signature /var/lib/pve-zfs-manager/inbox/release.sig --confirm
# Save the returned receipt as inbox/receipt.json. Install/test that exact
# candidate manually on a test node before the next two operations.
zfsm control validate --receipt /var/lib/pve-zfs-manager/inbox/receipt.json --target TEST_NODE --confirm
zfsm control approve --receipt /var/lib/pve-zfs-manager/inbox/receipt.json --confirm
zfsm control align --dry-run
zfsm control align --confirm
```

After approval, the existing worker converges at five-minute intervals, at most
one package change per invocation, serialized across coordinators; explicit
alignment also runs serially. Offline members are deferred and new members are
included on a later pass. A newer installed version is preserved. Same-version
build/hash drift is diagnosed and repaired using the approved exact artifact.

Before an update, the complete previous root-registered distribution and native
configuration evidence are backed up. A failed update attempts only that exact
previous verified package. Rollback validates its installed runtime and API/
service health and restores its distribution cache. It never uses apt repair,
force flags, general upgrades or VM/CT restarts. A failed artifact is quarantined.
A lost connection is an unknown outcome, not proof of failure: its lease remains
blocked until explicit, expired-lease recovery checks all nodes, owner PID/start
identity and active transactions. No silent lease stealing occurs.

```sh
zfsm control recovery-preview
zfsm control recover --plan PLAN_ID --confirm
# After diagnosing a quarantined failure and revalidating its test node:
zfsm control retry-preview
zfsm control retry --plan PLAN_ID --confirm
zfsm control rollback-preview --target NODE --transaction TRANSACTION_ID
zfsm control rollback --target NODE --transaction TRANSACTION_ID --plan PLAN_ID --confirm
```

An operator rollback disables automatic convergence of the rejected target.
Updating an older installation requires a verified previous full bundle; a
version string alone is not enough to promise an automatic rollback.

## Inventory, metrics and diagnosis

```sh
zfsm control status
zfsm control rules
zfsm control replication
zfsm control space
zfsm control space-config --warning 75 --critical 85 --forecast-hours 24 --confirm
zfsm control diagnose
```

Space samples show used, snapshot-used, classified replica-used, reservation,
refreservation, available, pool health, growth and a two-sample linear forecast.
No forecast is fabricated before enough history exists. Parent and child `used`
values overlap; do not sum them. Unknown classifications and unreachable nodes
are visible, not reported as healthy. The GUI uses a shared cached overview and
background refresh tasks; opening it never starts deployment or cleanup.

API routes below `/nodes/{node}/zfsmanager-ro`:

* `GET control-status`: cached overview, approval, rules and lease.
* `POST control-action`: the documented CLI operations as background PVE tasks;
  fixed argument names, root-staged inbox paths for artifact files, explicit
  mutation confirmation and separate destructive previews.

Critical control actions require root@pam; API tokens are refused. There are no
arbitrary executable or shell-command parameters. Other installed nodes can use
the shared target and verified package copies. Logs and private previews stay
root-owned; audit retention is bounded to 10,000 owned records. Configuration and
snapshot contents are not exported by the cross-project adapters.

## Validation boundary

Automated tests isolate Proxmox API/SSH/systemd/ZFS. Real ExtJS browser tests
exercise DE/EN, escaping, read-only opening and confirmations. These are not a
claim that real HA fencing, a live transfer failure or an actual cluster upgrade
has been tested. Candidate host validation must cover native replication,
sequential installation, returning nodes, drift, failed-update rollback, migration
and HA placement before production approval. Unknown external configurations or
schemas fail closed and need review; neither ZFSMR nor Bashclub jobs are edited.
