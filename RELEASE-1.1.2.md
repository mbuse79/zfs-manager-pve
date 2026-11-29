# BuMaVory ZFS Manager 1.1.2

Bei einer Clusterinstallation konnte ein kritischer Poolalarm nach erfolgreichem Paket-Upgrade den gesamten Knoten als fehlgeschlagen markieren und die Registrierung der geprüften Clusterkopie verhindern. 1.1.2 prüft zuerst die Integration separat und zeigt den anschließenden Kapazitätsalarm weiter an, ohne eine erfolgreiche Installation deshalb zu verwerfen. Echte Integrationsfehler und andere Prüfprobleme stoppen weiterhin. Der normale Befehl `zfsm check` behält seine bisherige Alarmsemantik.

Die Erfolgsmeldung des Web-Updaters zeigt jetzt ein Informationssymbol. Eine synthetische Strukturprüfung deckt den Versionswechsel auf PVE 9.3.1 ab. Der Betreiber meldet, dass der bisherige ZFSM-Stand das Update auf 9.3.1 überstanden hat; das ersetzt keine vollständige Live-Prüfung aller Aktionen. Neue dauerhafte Gastregeln sind noch nicht enthalten.

**Update:** ZFSM-Updates → Jetzt prüfen → Vorprüfung → Installation bestätigen. Danach Strg+F5. Alternativ die vollständige ZIP mit [versionierter Anleitung](https://github.com/mbuse79/zfs-manager-pve/blob/v1.1.2/docs/INSTALL-1.1.2.md) verwenden. Alle bisherigen Release-Dateien bleiben unverändert.

Quellen, Abhängigkeiten, Lizenzen und inneres Manifest liegen im vollständigen Paket. SHA256SUMS prüft die zusätzlichen Release-Dateien. Automatisierte Prüfungen und isolierte Browser-Fixtures sind dokumentiert; das endgültige 1.1.2-Paket ist noch nicht auf einem echten PVE installiert worden.

English: successful installation is now distinguished from critical pool capacity alerts. Integration errors still stop installation, normal CLI alarm behavior remains unchanged, the update success icon is corrected, and a synthetic PVE 9.3.1 upgrade fixture is included. Use the complete verified bundle and explicitly confirm installation. No persistent guest-identity policy is introduced.
