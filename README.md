# pve-zfs-manager 1.2.3-rc4 · PRIVATE next cluster-scale read-only candidate

Project idea, requirements and leadership: Matthias Buse. OpenAI Codex and Tüftel assisted software development. Existing copyright, AGPL-3.0-only and third-party licenses remain; see LICENSE, copyright, THIRD_PARTY_NOTICES.md, NOTICE-SUPPLEMENT.md, PROVENANCE.md and NORMAL-CURRENT-SCOPE.md. This source descends the exact independently reviewed published read-only Preview commit; unavailable historical private ancestry is not invented.

## Default and explicit scope

Normal PVE 9.3.1 fresh package installation is inactive and read-only. `zfsm source-offer` and `zfsm capacity` expose local information; unavailable or not-configured is explicit. No cron jobs, PVE hooks or automatic timer are installed. Prior tagged-scratch manual writer entrypoints are disabled in this candidate and cannot inherit new extension authority.

The separate `zfsm-local` entrypoint is wired for explicit local root owned-filesystem creation, snapshots, full send/receive to an absent same-pool target, verified same-lineage incremental receive, non-destructive restore-to-new and finite opt-in recurring local snapshot/incremental jobs. Each managed operation rebinds positive creation/snapshot receipt origin, exact dataset GUID, pool, local quota and native scheduler/storage scope. No forced receive, recursive destruction, remote/cluster/production guest operations or general legacy adoption. Retention planning is included but **automatic pruning is not enabled**; destructive in-place restore remains disabled. Optional explicit signed read-only GUI apply/revert is wired only for exact clean upstream PVE 9.3.1 files; fresh install never applies it automatically. The developer acceptance evidence and exact limits are documented separately in NEXT-LOCAL-OWNED-SCOPE.md.

A new independently signed extension release capability binds the complete exact source, artifact and final-review identity; without it the functional entrypoint blocks. Local administrator approval additionally binds each manual operation or finite recurring job. Extension capability is a separate exact signed release asset; it is never issued by the source or builder itself.

## Source-first build

`build.py --build <verified-evidence-directory> <private-output.deb>` verifies independent complete corresponding source, source availability, exact Git identity and canonical payload before building. `build.py --public <verified-evidence-directory>` promotes only independently reviewed exact artifact. No keys, URLs or approval manufactured. Normal package depends on no automatic snapshot engine; `zfsutils-linux` is optional and not bundled.

## Lifecycle

Fresh install only on supported clean PVE 9.3.1; broader upgrade/migration remains separately controlled. Existing legacy products require independently reviewed exact preimage/rollback planning. Configure/remove never delete user data, snapshots or replica chains, or enable automatic jobs. An active/transitioning/queued own local schedule blocks removal. Explicit future-stop requires exact timer and inactive service identity; in-flight work is never interrupted by stop.

Source-first local-owned functional Preview, not an unrestricted production release. The published read-only Preview stays independently available and unchanged. New source/release and extension signatures, final exact binary acceptance and independent review remain prerequisites for public active functionality.

Private successor: explicit retention planning/single-snapshot prune and non-destructive restore planning/verification are described in NEXT-RETENTION-RESTORE.md. No new public capability is issued.

Private cluster-scale inventory and monitor freshness successor: see NEXT-CLUSTER-SCALE-READONLY.md.
