# pve-zfs-manager 1.2.3-rc4 · read-only scale preview

Project idea, requirements and leadership: Matthias Buse. OpenAI Codex and Tüftel assisted software development. Existing copyright, AGPL-3.0-only and third-party licenses remain; see LICENSE, copyright, THIRD_PARTY_NOTICES.md, NOTICE-SUPPLEMENT.md, PROVENANCE.md and NORMAL-CURRENT-SCOPE.md. This source descends the exact independently reviewed published read-only Preview commit; unavailable historical private ancestry is not invented.

## Default and explicit scope

Normal PVE 9.3.1 fresh package installation is inactive and read-only. `zfsm source-offer` and `zfsm capacity` expose local information; unavailable or not-configured is explicit. No cron jobs, PVE hooks or automatic timer are installed. Prior tagged-scratch manual writer entrypoints are disabled in this candidate and cannot inherit new extension authority.

The Manager adds distinct bounded snapshot/capacity page GET routes with Sys.Audit and a manually triggered read-only page viewer. Legacy full-array remains explicitly limited to 10,000 rows. The new viewer is not automatically registered on install.

The inherited `zfsm-local` implementation is dormant in this read-only scale preview. No newly signed local-write or GUI-activation extension capability is distributed for this candidate. Without an extension bound to the exact source/artifact/final-review identity, the functional entrypoint blocks. Do not reuse previous extension evidence. No automatic snapshot, pruning, replication, restore, scheduler, remote or cluster writer capability is being released here. The separately published functional preview retains its own exact tested scope.

## Source-first build

The canonical `release_gate.py` is the explicit version-bound verification/promotion entry point. After independent source review, signed exact source manifest, public source availability and actual repeat build, run `python3 -B release_gate.py verify pve-zfs-manager 1.2.3-rc4 <verified-evidence-directory>`. Only after exact rendered binary practical acceptance and separate final review may `python3 -B release_gate.py public pve-zfs-manager 1.2.3-rc4 <verified-evidence-directory>` promote the reviewed bytes locally. This command does not upload anything. The historical build.py wrapper is not the final public-promotion entrypoint. No keys, URLs or evidence manufactured. Normal package depends on no automatic snapshot engine; zfsutils-linux is optional and not bundled.

## Lifecycle

Fresh install only on supported clean PVE 9.3.1; broader upgrade/migration remains separately controlled. Existing legacy products require independently reviewed exact preimage/rollback planning. Configure/remove never delete user data, snapshots or replica chains, or enable automatic jobs. An active/transitioning/queued own local schedule blocks removal. Explicit future-stop requires exact timer and inactive service identity; in-flight work is never interrupted by stop.

Read-only scale preview, not an unrestricted production release or legacy in-place upgrade. Existing read-only and functional previews stay independently available and unchanged.

Inherited development scope: NEXT-RETENTION-RESTORE.md describes dormant successor work, not authorization for this preview.

Cluster-scale inventory and monitor freshness preview: see NEXT-CLUSTER-SCALE-READONLY.md.
