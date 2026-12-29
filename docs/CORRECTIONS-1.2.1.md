# ZFSM 1.2.1~test4 / Korrekturstand

Test candidate; not a new stable release. A successful package/integration check of 1.2.0 did not prove automatic snapshot creation worked.

## Test 4 – registering the installed bundle

In tests 1–3 the DEB could install successfully and pass service checks before the cache looked for an older 1.2.0 archive. Cluster registration now shares the cluster version. Both preflight and installation check the staged cache version against the verified installer before acquiring an update lease. Registration reads the saved bundle back under the lock and verifies its hash and metadata.

If a previous update still requires recovery, first review the expired lease on its owner with `zfsm control recovery-preview`. Confirm only the reviewed plan for that update. Use the complete Test 4 ZIP installer locally on the affected node. A service check alone does not establish that the matching distribution archive is present.

## Test 3: recovery preview member order

Recovery evidence now sorts member records by node name before generating and rechecking the preview digest. Previously, a different quorum member enumeration order could invalidate an immediate preview despite unchanged state. Every substantive field remains part of the digest; changed versions, health, lease state, live transactions and package audits are still checked.

For installations blocked before this update, `tools/recover_ordered_preview.py` runs the existing recovery path with ordering normalized in its own process. It requires root, the exact expected lease ID, the original owner node, explicit confirmation and healthy nodes. It obtains a new preview and rechecks immediately. It never overwrites installed source files, removes lock files, stops services or ignores changed evidence.

## Test 2: systemd templates

An unused `zsync-autorun@.service` template no longer creates a false unknown replication scope. Before ignoring templates, the live adapter reads both loaded and installed systemd service inventories, plus enabled dependency instances. Concrete instances retain their normal parsing/protection; unsupported dynamic instances and failed inventory queries still fail closed. Zsync source properties and known target protection remain unchanged. No services or replication jobs are changed. This does not promise that deleting every snapshot is allowed when a real replication chain needs protection.

## Changes / Änderungen

- Unset AutoSnap user properties are accepted only as the genuine `- / -` pair. Restoration preserves absence using `zfs inherit`; received and local values retain their own restoration semantics. The complete restoration plan is validated before writing.
- The global scheduler handles each guest/dataset group independently. A failed disk rejects its whole guest group; healthy groups continue. Partial multi-pool creation is reported without rollback, and a failed creation is never followed by pruning that group.
- Ordinary live flock/native lock or mutation-lease competition is deferred until the next existing scheduled run. Expired or uncertain leases still require evidence and recovery; this update deletes no locks and terminates no live processes to obtain a lock.
- Creation is independent of retention in individual VM, LXC and dataset rules: each category has an enabled switch, positive integer interval (1–10000), unit (minutes/hours/days/weeks/months/years), and its own keep count. Examples: every 30 minutes, keep 4; every 6 hours, keep 8. Enabled creation requires keep >= 1. Disabling creation can retain a positive count.
- Existing 30-second worker runs custom intervals. No additional cronjob or pruning service. Fixed UTC periods align to epoch boundaries; weeks begin Monday, months/years use calendar boundaries. The next worker run creates at most one snapshot group for the current period, without backfilling missed periods.
- Existing global cron intervals remain unchanged. Global retention defaults still configure counts only; free periods belong to individual rules.
- Native/ZFSMR/Bashclub replication, holds, clones, bookmarks and passive target protection remain in force. Unknown external replication is an error, not ordinary contention.
- Rollout ignores changing observation timestamps, while preserving identity, build, health, replication/activity and package-state rechecks. Live lease contention does not quarantine an untouched candidate; a failed/unknown installation still stops distribution.

## Upgrade and testing / Aktualisierung

Install the complete verified package, never overwrite installed Python files manually. Upgrade **all cluster members to this correction build before saving custom creation intervals**. Existing schema-1 rules retain their previous behavior without being rewritten by read-only checks. Saving an explicit creation schedule migrates rules to schema 2; old 1.2.0 workers intentionally reject schema 2 rather than silently ignore custom intervals. Do not downgrade workers after this migration. Keep the prior configuration backup for any separately reviewed rollback.

Saving a rule never deletes historical snapshots. Automatic pruning remains limited to the current policy generation. Historical cleanup requires its separate preview and explicit confirmation. Existing exclusions and rules are retained; installing this build does not enable new rules or emergency cleanup.

Automated fixtures and real ExtJS browser tests are not production/PVE replication validation. The operator must verify actual creation, unchanged replication and all-node convergence after installation. No lock-repair helper accompanies this correction.

## Deutsche Bedienhinweise

Unter Clusterverwaltung → Aufbewahrungsregeln lassen sich „Snapshots erstellen“, „Alle“, Zeiteinheit und „Behalten“ getrennt einstellen. Erst alle Clusterknoten aktualisieren, dann freie Zeitabstände speichern. Regel speichern löst keine rückwirkende Löschung aus. Historische Bereinigung bleibt eine getrennte, bestätigungspflichtige Aktion.
