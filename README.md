# BuMaVory ZFS Manager for Proxmox VE — 1.2.0

Manage pools, VM/LXC snapshots and retention in the existing Proxmox node interface
on port 8006. Independent community software, not a Proxmox product.

[Deutsch](README.de.md) · **[Download 1.2.0](https://github.com/mbuse79/zfs-manager-pve/releases/tag/v1.2.0)** · **[Install / upgrade](docs/INSTALL-1.2.0.md)** · [Cluster guide](docs/CLUSTER-INSTALL.md)

> **New: signed functional previews** — [ZFS Manager 1.2.2-rc1](https://github.com/mbuse79/zfs-manager-pve/releases/tag/functional-preview-1.2.2-rc1) · [Replication Manager 0.9.1-rc1](https://github.com/mbuse79/zfs-replication-manager-pve/releases/tag/functional-preview-0.9.1-rc1). Standalone clean PVE 9.3.1 test systems only; inactive by default, explicit signed local opt-in. No cluster/production use or legacy upgrade.

> **Separate read-only CLI previews for clean, non-production PVE 9.3.1 test systems:** [ZFS Manager 1.2.1-rc6](https://github.com/mbuse79/zfs-manager-pve/releases/tag/preview-1.2.1-rc6) · [Replication Manager 0.9.0-rc6](https://github.com/mbuse79/zfs-replication-manager-pve/releases/tag/preview-0.9.0-rc6). Installable DEBs with signed review metadata; fresh installation/removal tested. Not an upgrade for 1.2.0 or existing installations; no GUI integration, automatic schedules or write/restore activation. The stable 1.2.0 instructions below remain unchanged.
>
> **Deutsch:** Separate Nur-Lese-Kommandozeilen-Vorschauen für frische PVE-9.3.1-Testsysteme. Keine Aktualisierung vorhandener Installationen, keine GUI-Integration, keine automatischen Jobs und keine Schreib-/Restore-Freigabe. Stabile Version 1.2.0 siehe unten. [Kompatibilitätsbericht / compatibility report](https://github.com/mbuse79/zfs-manager-pve/issues/new?template=compatibility_report.yml).


1.2.0 adds individual retention, persistent guest exclusions, signed and approved cluster convergence, replication-aware safeguards and space metrics. The operator confirmed its RC5 runtime on three cluster nodes and a fresh PVE 9.3.1 installation. [Release details](RELEASE-1.2.0.md).

[![Regression CI](https://github.com/mbuse79/zfs-manager-pve/actions/workflows/regression.yml/badge.svg)](https://github.com/mbuse79/zfs-manager-pve/actions/workflows/regression.yml)

![Version 1.1 panel: pools, grouped snapshots and retention; labelled sample data](docs/media/overview-en.png)

*Actual panel code with sample data in an isolated browser, not a production-host screenshot.*
**[Watch/download the two-minute interface tour](docs/media/zfsm-1.1-demo-en.mp4)** · [German subtitles](docs/media/zfsm-1.1-demo.de.srt)

| What you want to inspect | Where to find it |
| --- | --- |
| Pool usage and fragmentation | Separate CAP/FRAG overview and collapsible technical details |
| Guest disks and snapshots | Grouped VMs/LXC view plus a separate dataset tab |
| Existing AutoSnap retention | Per-dataset keep values, observed totals and reviewed changes |
| Another cluster node | Explicit selection, preflight and confirmed installation |

<details>
<summary>Cluster selection screenshot (sample data)</summary>

![Optional cluster installation: explicit node selection and an offline node blocked](docs/media/cluster-en.png)

</details>

Available in 1.1.1: [per-guest AutoSnap exclusion and delete-all snapshots](docs/GUEST-SNAPSHOT-CONTROLS.md). Also: [daily stable update checks and confirmed installation](docs/UPDATES.md). The dataset default view hides replication internals; Show all restores the complete inventory.

## Cluster control and retention

Individual VM/LXC rules follow native guest identity; dataset rules bind node and
GUID. Global counts remain defaults. Saving a rule never retrospectively prunes
historical points; historical cleanup has its own expiring preview.

Automatic convergence requires a separately pinned Ed25519 key, signed complete
artifact, real installed-build/API/service validation and explicit approval. It
uses existing native SSH trust, updates serially and defers offline members.
Unknown outcomes block the shared lease until reviewed recovery.
[Cluster control](docs/CLUSTER-CONTROL.md) · [replication contracts](docs/CROSS-PROJECT-SAFETY.md).

Automated and operator evidence, including remaining real-host limits, is
documented in [RELEASE-QA.md](RELEASE-QA.md). The final stable binary is a versioned
rebuild of RC5, not a new independent host test.

## Installation and upgrade

Use the **complete release ZIP** and verified `bootstrap-1.2.0.sh`, or extract the ZIP
and run `bash install-local.sh --check-only --lang en` before installation.
[Full instructions and checksum verification](docs/INSTALL-1.2.0.md).
A bare DEB does not register the cluster distribution bundle. Use the full ZIP for
cluster deployment. Newer manager versions are never intentionally downgraded.
For archived sources, follow the versioned guide; the quick installer on `main`
can change after the release.

PVE 9.x without minor/patch confirmation; actual structural checks remain required.
PVE 8/10 are not enabled. Bundled additional dependencies target amd64/all.
No general system/Proxmox upgrades, automatic package repair, or unsupported
snapshot-backend replacement. Existing per-node settings and schedules are kept.

## Feedback and compatibility reports

[Report a bug](https://github.com/mbuse79/zfs-manager-pve/issues/new?template=bug_report.yml) ·
[Request a feature](https://github.com/mbuse79/zfs-manager-pve/issues/new?template=feature_request.yml) ·
[Share a PVE compatibility report](https://github.com/mbuse79/zfs-manager-pve/issues/new?template=compatibility_report.yml).
German and English are welcome. Include plugin/PVE versions, installation method,
what you actually tested and a redacted error. Report vulnerabilities privately
through [Security](SECURITY.md).

## Safety and licensing

Deletion/rollback retain preview, authorization and confirmations. Multi-disk and
multi-node operations are not atomic. Failed rollout stops; only the backed-up verified previous package can be
restored. Inspect uncertain targets before retrying. Emergency cleanup defaults
to OFF; existing explicitly enabled settings remain. Existing AutoSnap retention
can delete older automatic snapshots at scheduled runs. Keep independent backups.

Project contributions: [AGPL-3.0-only](LICENSE). Third-party rights remain separate;
see [notices](THIRD_PARTY_NOTICES.md) and [scoped provenance review](CODE-PROVENANCE-REVIEW.md).
Maintainer: [BuMaVory Project](mailto:bumavory@buse.rocks).
