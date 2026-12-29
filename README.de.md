# BuMaVory ZFS Manager für Proxmox VE — 1.2.0

Pools, VM-/LXC-Snapshots und Aufbewahrung in der vorhandenen Proxmox-Oberfläche
auf Port 8006 verwalten. Unabhängiges Community-Projekt.

[English](README.md) · **[Version 1.2.0 herunterladen](https://github.com/mbuse79/zfs-manager-pve/releases/tag/v1.2.0)** · **[Installieren / aktualisieren](docs/INSTALL-1.2.0.md)** · [Clusteranleitung](docs/CLUSTER-INSTALL.md)

> **Neu: signierte Funktionsvorschauen** — [ZFS Manager 1.2.2-rc1](https://github.com/mbuse79/zfs-manager-pve/releases/tag/functional-preview-1.2.2-rc1) · [Replication Manager 0.9.1-rc1](https://github.com/mbuse79/zfs-replication-manager-pve/releases/tag/functional-preview-0.9.1-rc1). Nur eigenständige, saubere PVE-9.3.1-Testsysteme; standardmäßig inaktiv, ausdrücklich signierte lokale Freigabe. Kein Cluster-/Produktiveinsatz oder Upgrade von Altversionen.

> **Separate Nur-Lese-Kommandozeilen-Vorschauen für frische, nicht produktive PVE-9.3.1-Testsysteme:** [ZFS Manager 1.2.1-rc6](https://github.com/mbuse79/zfs-manager-pve/releases/tag/preview-1.2.1-rc6) · [Replication Manager 0.9.0-rc6](https://github.com/mbuse79/zfs-replication-manager-pve/releases/tag/preview-0.9.0-rc6). Installierbare DEBs mit signierten Prüfnachweisen; Neuinstallation und Entfernung getestet.
>
> Keine Aktualisierung von 1.2.0 oder anderen bestehenden Installationen, keine GUI-Integration, keine automatischen Jobs und keine Schreib-/Restore-Freigabe. Die Anleitung für die stabile Version 1.2.0 bleibt unverändert. [Kompatibilitätsbericht](https://github.com/mbuse79/zfs-manager-pve/issues/new?template=compatibility_report.yml).


1.2.0 ergänzt individuelle Aufbewahrung, dauerhafte Gast-Ausschlüsse, signierte und bestätigte Clusterverteilung, Replikationsschutz und Speicherauswertung. Der Betreiber bestätigte den RC5-Funktionsstand auf drei Clusterknoten und bei einer Neuinstallation auf PVE 9.3.1. [Versionshinweise](RELEASE-1.2.0.md).

[![Regression CI](https://github.com/mbuse79/zfs-manager-pve/actions/workflows/regression.yml/badge.svg)](https://github.com/mbuse79/zfs-manager-pve/actions/workflows/regression.yml)

![Oberfläche 1.1 mit Poolübersicht, gruppierten Snapshots und Aufbewahrung; gekennzeichnete Testdaten](docs/media/overview-de.png)

*Echter Panelcode mit Testdaten in einem isolierten Browser, kein Produktivhost-Screenshot.*
**[Zweiminütigen Oberflächenrundgang ansehen/herunterladen](docs/media/zfsm-1.1-demo-en.mp4)** · [Deutsche Untertitel](docs/media/zfsm-1.1-demo.de.srt)

| Was du prüfen möchtest | Wo du es findest |
| --- | --- |
| Poolbelegung und Fragmentierung | Getrennte CAP-/FRAG-Übersicht und einklappbare Details |
| Gast-Datenträger und Snapshots | Gruppierte VMs-/LXC-Ansicht und separater Dataset-Tab |
| Bestehende AutoSnap-Aufbewahrung | Vorgaben je Dataset, beobachtete Gesamtzahl und bestätigte Änderungen |
| Weitere Clusterknoten | Bewusste Auswahl, Vorprüfung und bestätigte Installation |

<details>
<summary>Cluster-Knotenauswahl ansehen (Testdaten)</summary>

![Optionale Clusterinstallation mit ausdrücklicher Knotenauswahl und gesperrtem Offline-Knoten](docs/media/cluster-de.png)

</details>

Neu in 1.1.1: [AutoSnap-Ausschluss je Gast und alle Gast-Snapshots löschen](docs/GUEST-SNAPSHOT-CONTROLS.md). Außerdem: [tägliche Updateprüfung mit bestätigter Installation](docs/UPDATES.md). Die Dataset-Standardansicht blendet Replikationsbereiche aus; Alle anzeigen zeigt den vollständigen Bestand.

## Clusterverwaltung und Aufbewahrung

Individuelle VM-/LXC-Regeln folgen der nativen Gastidentität; Dataset-Regeln sind
an Knoten und GUID gebunden. Globale Zahlen bleiben Standardwerte. Das Speichern
einer Regel bereinigt keine historischen Punkte; dafür gibt es eine eigene
zeitlich begrenzte Vorschau.

Automatischer Versionsabgleich benötigt einen separat bestätigten Ed25519-Schlüssel,
ein signiertes vollständiges Paket, echte Build-/API-/Dienstprüfung und eine
ausdrückliche Freigabe. Die Verteilung erfolgt nacheinander über bestehendes
Proxmox-SSH-Vertrauen; Offline-Knoten folgen später. Unklare Ausgänge sperren
weitere Änderungen bis zur geprüften Wiederaufnahme.
[Clusterverwaltung](docs/CLUSTER-CONTROL.md) · [Replikationsverträge](docs/CROSS-PROJECT-SAFETY.md).

Automatisierte und vom Betreiber bestätigte Nachweise mit offenen Hostprüfungen:
[RELEASE-QA.md](RELEASE-QA.md). Das endgültige stabile Paket ist ein neu
gekennzeichneter RC5-Build und wurde nicht erneut auf einem Host installiert.

## Installation und Upgrade

Die **vollständige Release-ZIP** mit geprüftem `bootstrap-1.2.0.sh` verwenden oder
entpacken und zunächst `bash install-local.sh --check-only --lang de` ausführen.
[Anleitung und Prüfsummenprüfung](docs/INSTALL-1.2.0.md).
Eine reine DEB-Installation registriert keine Cluster-Verteilungskopie. Für die
Clusterfunktion deshalb die vollständige ZIP verwenden. Neuere Paketversionen
werden nicht absichtlich herabgestuft. Bei Quellarchiven gilt die versionierte
Anleitung; der Schnellinstaller auf `main` kann nach dem Release geändert werden.

PVE 9.x ohne Minor-/Patch-Rückfrage; echte Strukturprüfungen bleiben erforderlich.
Keine Freigabe für PVE 8/10. Zusätzliche gebündelte Abhängigkeiten für amd64/all.
Keine allgemeinen System-/Proxmox-Upgrades, automatische Paketreparatur oder
stille Ersetzung nicht unterstützter Snapshot-Programme. Einstellungen und
individuelle Zeitpläne bleiben auf jedem Knoten erhalten.

## Rückmeldungen und Kompatibilitätsberichte

[Fehler melden](https://github.com/mbuse79/zfs-manager-pve/issues/new?template=bug_report.yml) ·
[Funktion wünschen](https://github.com/mbuse79/zfs-manager-pve/issues/new?template=feature_request.yml) ·
[PVE-Erfahrung teilen](https://github.com/mbuse79/zfs-manager-pve/issues/new?template=compatibility_report.yml).
Deutsch und Englisch sind willkommen. Plugin-/PVE-Version, Installationsweg,
tatsächlich geprüfte Schritte und anonymisierte Fehlermeldung angeben.
Sicherheitslücken bitte vertraulich gemäß [Sicherheitsrichtlinie](SECURITY.md) melden.

## Sicherheit und Lizenz

Vorschau, Berechtigungen und Bestätigungen vor Löschen/Rollback bleiben erhalten.
Mehrere Datenträger/Knoten werden nicht atomar verändert. Ein Verteilungsfehler
stoppt weitere Installationen; unklare Zielzustände vor Wiederholung prüfen.
Automatische Notfallbereinigung standardmäßig AUS, vorhandene ausdrückliche
Aktivierungen bleiben erhalten. Die bestehende AutoSnap-Aufbewahrung kann bei
Zeitplanläufen ältere automatische Snapshots entfernen. Unabhängige Backups behalten.

Eigene Beiträge: [AGPL-3.0-only](LICENSE); fremde Rechte bleiben getrennt.
[Drittanbieterhinweise](THIRD_PARTY_NOTICES.md) · [Herkunftsvergleich](CODE-PROVENANCE-REVIEW.md).
Kontakt: [BuMaVory Project](mailto:bumavory@buse.rocks).
