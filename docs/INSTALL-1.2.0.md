# ZFSM 1.2.0 — Installation / upgrade

## Deutsch

Auf dem ausgewählten PVE-9-Knoten als root ausführen. Unterstützte Paketarchitektur
für mitgelieferte Abhängigkeiten: amd64/all. Der Installer prüft die tatsächliche
GUI-/API-Struktur, Paketverwaltung und Snapshot-Zeitpläne. Er erzwingt keine
allgemeinen System-Upgrades, Paketreparatur oder unbekannte Anpassungen.

```bash
ZFSM_DIR=$(mktemp -d /tmp/zfsm-1.2.0.XXXXXX) && wget -O "$ZFSM_DIR/quick-install-1.2.0.sh" 'https://github.com/mbuse79/zfs-manager-pve/releases/download/v1.2.0/quick-install-1.2.0.sh' && wget -O "$ZFSM_DIR/SHA256SUMS" 'https://github.com/mbuse79/zfs-manager-pve/releases/download/v1.2.0/SHA256SUMS' && (cd "$ZFSM_DIR" && sha256sum --check --ignore-missing SHA256SUMS) && bash "$ZFSM_DIR/quick-install-1.2.0.sh" --check-only --lang de && bash "$ZFSM_DIR/quick-install-1.2.0.sh" --lang de && zfsm version --lang de && zfsm check --integration-only --lang de && zfsm services --lang de
```

Danach Browser mit Strg+F5 neu laden. Der Schnellinstaller prüft die echte
Ed25519-Signatur mit festem [Release-Schlüsselfingerabdruck](RELEASE-SIGNING-KEY.md),
den Bootstrap-Hash, die vollständige ZIP und ihr inneres Manifest vor Ausführung.
Er registriert keinen Cluster-Vertrauensschlüssel und genehmigt keine Verteilung.
`--download-only` lädt nur die geprüfte vollständige ZIP. Eine nackte DEB-Installation
registriert keine vollständige Cluster-Verteilungskopie.

Bestehende Zeitpläne, Keep-Werte und deaktivierte Einträge bleiben erhalten.
Erkannte AutoSnap-Aufrufe werden nach Sicherung durch den gemeinsamen Schutz
geleitet. Unbekannte oder konkurrierende Zeitpläne stoppen die Migration.
Individuelle Regeln und automatische Clusterverteilung werden separat nach
Vorschau bzw. Artefakt-/Build-Validierung aktiviert; Anleitung:
[CLUSTER-CONTROL.md](CLUSTER-CONTROL.md). Die neue Veröffentlichung ersetzt keine
bestehende RC-Sollversionsfreigabe und keinen bereits gepinnten Testschlüssel.
Gast-Ausschlüsse bleiben wirksam. Historische Snapshots werden nicht allein durch
Installation oder Speichern einer Regel gelöscht. Bei STOP zuerst Diagnose und
Paketstatus prüfen, keine force-Optionen oder manuelle Sperrdateilöschung.

## English

Run the versioned complete-bundle installer as root on the intended PVE 9 node;
use --lang en for English CLI output. Check-only first, then install and inspect
integration/services. The installer verifies the signed release and pinned
bootstrap before execution, keeps existing settings, and does not import cluster
trust or approve automatic rollout. The complete ZIP is needed for distribution.
Review the separate policy/cluster activation workflow and reload with Ctrl+F5.
