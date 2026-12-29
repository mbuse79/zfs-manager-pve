# Herkunft und Drittkomponenten · Ergänzung für den Prüfstand 2.3 RC3

Die folgenden Hinweise ergänzen die mitgelieferten Originaltexte. Sie ändern deren Lizenzbedingungen nicht.

## BuMaVory

Für eigene Beiträge nennen die Projekte AGPL-3.0-only. Die Quellen führen die BuMaVory ZFS Manager contributors, die BuMaVory ZFS Replication Manager contributors und die BuMaVory project contributors mit ihren jeweiligen Urheberhinweisen. Für die ZFS-Manager-Basis siehe [Lizenz und Herkunft](https://github.com/mbuse79/zfs-manager-pve/blob/f286c2ef920cfacbdfabc1015c37ee098115cb45/debian/copyright).

Im Produktquellarchiv bezeichnet `src/` in älteren Hinweisen den jeweiligen Laufzeitquellbaum unter `package/usr/lib/pve-zfs-manager/` oder `package/usr/lib/pve-zfs-replication-manager/`. Die Paketdokumentation liegt unter `package/usr/share/doc/` im jeweiligen Produktordner. Die historische Beschreibung des RC9-Komplettarchivs mit zusätzlichen Debian-Abhängigkeiten bezieht sich auf ein früheres Archiv. Die hier geprüften zwei RC3-Pakete enthalten weder das unzip-DEB noch das Debian-DEB zfs-auto-snapshot. Der gleichnamige Einstieg im ZFS Manager ist eigener Python-Code.

Der Replication Manager nutzt Beiträge aus [ZFS Manager, Stand f286c2e](https://github.com/mbuse79/zfs-manager-pve/tree/f286c2ef920cfacbdfabc1015c37ee098115cb45/src). Dazu zählen die Kapazitätsauswertung, Gastregeln, begrenzte Funktionen für die Oberflächenintegration und Anzeigehilfen. Das Verzeichnis der historischen Hashes liegt bei der Paketdokumentation als `upstream-sources.json`. Die eigenen Integrations- und API-Module wurden weiterentwickelt. Verwaltungsfunktionen verwenden auch geschützte Schreibzugriffe. Der ZFS Manager übernimmt umgekehrt Verfahren aus dem Replication Manager für Sperren und die Kontrolle der Integration. Die jeweiligen Ursprünge stehen in den produktbezogenen Herkunftshinweisen.

## Bashclub-zsync

Copyright 2024–2026 Thorsten Spille gemäß dem mitgelieferten Urhebervermerk. Der Replication Manager enthält den [unveränderten Skriptstand](https://github.com/bashclub/zsync/blob/8a1ff3046d2eedeae46b8140ebabfdbf774d1756/bashclub-zsync/usr/bin/bashclub-zsync), den [GPL-Lizenztext](https://github.com/bashclub/zsync/blob/8a1ff3046d2eedeae46b8140ebabfdbf774d1756/LICENSE) und den [vollständigen Urhebervermerk einschließlich der früheren MIT-Anteile](https://github.com/bashclub/zsync/blob/8a1ff3046d2eedeae46b8140ebabfdbf774d1756/packaging/copyright). Der Skriptstand trägt GPL-3.0-or-later. Die ursprünglichen MIT-Hinweise bleiben erhalten. Alle drei Dateien stehen im Ordner `engine_payload/` des MR-Laufzeitquellbaums. Die Projektlizenz ersetzt diese Hinweise nicht.

## Proxmox und weitere Abhängigkeiten

Proxmox VE und seine Oberflächenbibliotheken sind externe Komponenten. Für die geprüften Versionen von pve-manager nennen die [Lizenzangaben zu 9.2.25](https://github.com/proxmox/pve-manager/blob/88a31f5fd94aab6d5eee08662568aeb481ef0ee6/debian/copyright) und [zu 9.3.1](https://github.com/proxmox/pve-manager/blob/4cbab754a7da645d3da52ceb5f5276f03d38a126/debian/copyright) Proxmox Server Solutions GmbH und AGPL-3+. Die Integration erkennt kurze Strukturausschnitte aus der [Knotenansicht](https://github.com/proxmox/pve-manager/blob/4cbab754a7da645d3da52ceb5f5276f03d38a126/www/manager6/node/Config.js#L170-L173) und der [API-Registrierung](https://github.com/proxmox/pve-manager/blob/4cbab754a7da645d3da52ceb5f5276f03d38a126/PVE/API2/Nodes.pm#L221-L222). Bei einer Integration auf einem Host werden dessen Dateien verändert. Die vollständigen Hostdateien und ExtJS werden nicht als eigene Quellen beansprucht. Das Projekt ist kein offizielles Produkt von Proxmox.

OpenZFS, Python, Perl, systemd und Debian-Werkzeuge sind externe Laufzeit- oder Bauabhängigkeiten. Deren eigene Bedingungen bleiben bestehen. Die Anerkennung von Mitwirkenden ist keine Übertragung von Rechten.
