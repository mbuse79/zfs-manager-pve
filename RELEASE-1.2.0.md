# BuMaVory ZFS Manager 1.2.0

ZFSM verwaltet individuelle Snapshot-Aufbewahrung pro VM, LXC und Dataset sowie
eine ausdrücklich freigegebene, signierte Cluster-Sollversion in der bestehenden
Proxmox-Oberfläche. Globale Aufbewahrungswerte bleiben Standards. Gast-Ausschlüsse
folgen der nativen Gastidentität und erfassen zugeordnete EFI-/TPM-Datenträger.

## Änderungen

- Serialisierte Clusterverteilung über bestehendes Proxmox-SSH-Vertrauen, mit
  Build-/Hash-/API-/Dienstprüfung, Offline-Nachlauf und gesichertem Vorpaket.
- Sechs individuelle Aufbewahrungskategorien; Speichern einer Regel löscht keine
  historischen Snapshots. Historische Bereinigung hat eine eigene Vorschau.
- Gemeinsamer Schreibschutz berücksichtigt Gastplatzierung, passive Replikate,
  native Sperren, manuelle Punkte, Holds, Klone, Bookmarks und externe Replikation.
- ZFS-RM- und Bashclub-Zsync-Adapter; wörtliche Zsync-Dienstkonfigurationen auch
  außerhalb von /etc. Zsync-Ziele und Quellketten bleiben geschützt.
- Pool-/Snapshot-Auswertung, gemeinsame Regeln, Status und Diagnose im Panel.
- Korrekturen aus RC2–RC5: aktive Tasks über Knoten-API, Registrierung des nativen
  Datacenter-Parsers vor SSH-Auswahl, reguläre Freigabe der Proxmox-Clustersperre
  auch bei Fehlern im geschützten Python-Code.

## Installation und Aktualisierung

[Versionierte Anleitung](docs/INSTALL-1.2.0.md). Vollständige ZIP und geprüften
Schnellinstaller verwenden. Für die automatisierte Clusterverteilung sind eine
separat bestätigte Signaturschlüsselregistrierung, echte Build-Validierung und
Sollversionsfreigabe erforderlich. Eine Installation allein verteilt nichts.
Bestehende Zeitpläne, Keep-Werte, Gast-Ausschlüsse und Notfallvorgaben bleiben
erhalten. Es wird kein zusätzlicher Prune-Timer eingerichtet.

## Nachweise und Grenzen

Der Betreiber bestätigte den RC5-Funktionsstand auf drei Clusterknoten als gesund
und versionsgleich sowie eine anschließende Neuinstallation auf einem weiteren
PVE-9.3.1-Knoten. Die im Test behobene verwaiste Sperre wurde kontrolliert
wiederaufgenommen. Diese Angaben beruhen auf Betreiberprotokollen.

1.2.0 übernimmt den RC5-Laufzeitcode mit neuer Release-Kennung. Das endgültige
1.2.0-Binärpaket wird neu gebaut und automatisiert geprüft; es wurde nicht erneut
auf einem PVE installiert. Live-HA/Migration, kontrollierter fehlgeschlagener
Paket-Rollback und vollständige Offline-Rettung sind dadurch nicht nachgewiesen.
Details: [RELEASE-QA.md](RELEASE-QA.md). Frühere Release-Dateien bleiben unverändert.

English: individual retention, persistent guest exclusions, signed and explicitly
approved serial cluster convergence, replication-aware write protection, metrics
and guarded recovery. The operator confirmed RC5 on a three-member cluster and
a fresh PVE 9.3.1 manager installation. Stable 1.2.0 is a versioned rebuild of
that runtime, with automated validation and no new final-binary host claim.
