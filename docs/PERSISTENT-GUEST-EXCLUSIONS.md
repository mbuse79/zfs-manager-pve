# Persistent guest exclusions / Dauerhafte Gast-Ausschlüsse

Development after 1.1.2. Not included in existing release downloads.
Entwicklungsstand nach 1.1.2, noch nicht in vorhandenen Downloads enthalten.

## Verhalten

Bei **AutoSnap ausschließen** prüft die signierte Vorschau zusätzlich die neue
Proxmox-Gastidentität (`meta` mit `uid` und `rtime`). Ist sie verfügbar und im
Cluster eindeutig, weist der Bestätigungsdialog auf den dauerhaften Ausschluss hin.
Nach den bestätigten Dataset-Änderungen wird die Regel in
`/etc/pve/priv/zfsm-guest-exclusions.json` gespeichert. Sie ist nur für root lesbar
und wird durch pmxcfs innerhalb desselben Clusters verteilt. Eine Proxmox-Domänensperre
serialisiert Regeländerungen; der Vorschautoken bindet Identität, Konfiguration,
Datenträger und bisherigen Regelstand. Die Regel ist kein VMID-Schlüssel.

Ein neuer Timer prüft auf jedem aktualisierten Knoten 30 Sekunden nach dem letzten
Abgleich erneut. Ausschließlich ausdrücklich gespeicherte Ausschlüsse können
`com.sun:auto-snapshot` und alle sechs Intervall-Eigenschaften auf `false` setzen.
Der Abgleich erstellt oder löscht keine Snapshots und schaltet nichts automatisch
ein. Ohne gespeicherte Regeln ist er ein No-op. Bestehende Ausschlüsse werden nicht
automatisch als dauerhafte Regeln importiert. Für einen bereits ausgeschlossenen
Gast den AutoSnap-Dialog öffnen, **Dauerhaft ausgeschlossen lassen** wählen und
die neue Vorschau bestätigen. Dabei müssen die Intervalle nicht zwischenzeitlich
eingeschaltet werden.

**Es besteht eine Verzögerung:** Nach Hinzufügen oder Migration eines Datenträgers
kann vor dem nächsten Abgleich noch ein automatischer Snapshot entstehen. Bereits
laufende AutoSnap-Aufträge werden nicht abgebrochen. Der Dialog nennt diese Grenze.
Der Timer ist keine vorgelagerte Sperre für fremde Snapshot-Aufträge.

**AutoSnap einschalten** entfernt nach bestätigter Änderung der aktuellen Datenträger
den dauerhaften Ausschluss dieser Identität. Wie bisher werden auf den aktuellen
Datenträgern alle Intervalle ausdrücklich `true`, nicht frühere Werte restauriert.
Ehemalige, nicht mehr zugeordnete Datenträger werden weder geändert noch gelöscht;
auf ihnen vorhandene `false`-Werte bleiben erhalten. Andere Dataset-Einstellungen,
Zeitpläne und Replikationsregeln werden nicht kopiert oder umgeschrieben.

## Grenzen und Fehler

- Fehlt eine gültige Identität, bleibt die bisherige Aktion für aktuelle Datenträger
  erhalten. Dann weiterhin nach Änderungen erneut anwenden; der Dialog nennt dies.
- Doppelte Identitäten (auch auf Gästen ohne ZFS), fehlendes Quorum, widersprüchliche
  Zuordnung oder gesperrte/geschützte Gäste verhindern die automatische Änderung.
- Der Abgleich prüft den aktuellen lokalen Besitzer sowie Config-Fingerprint erneut
  direkt vor jedem ZFS-Schreiben. Er teilt die lokale Gast-Sperre mit den API-Aktionen.
- Die Registrierung `rtime` muss zur gespeicherten Regel passen. Restore, Import oder
  neue Registrierung mit geändertem rtime übernehmen keine alte Regel automatisch.
  Nach Prüfung erneut bestätigen. Eine Migration innerhalb desselben Clusters mit
  erhaltener Identität kann die Regel auf dem aktualisierten Zielknoten anwenden.
- Alle Zielknoten benötigen diese Funktion. Ältere Knoten können die Identität verlieren
  und haben keinen Abgleich. Kein Versprechen für gemischte Alt-/Neu-Cluster.
- Multi-Disk-Aktionen bleiben nicht atomar. Bei Fehler stoppen, abgeschlossene und
  unklare Änderungen anhand der Meldung prüfen. Ein Fehler beim Speichern nach
  Dataset-Änderungen wird ausdrücklich gemeldet; kein stiller Rollback.
- Regeln für entfernte oder neu registrierte Gäste bleiben inaktiv gespeichert.
  Es gibt keine automatische Bereinigung oder Übertragung in andere Cluster.

## Diagnose (lesend)

`zfsm guest-rules status --lang de` zeigt gespeicherte Regeln und Anwendbarkeit.
`zfsm services --lang de` enthält den Gast-Ausschluss-Timer.
`journalctl -u pve-zfs-manager-guest-rules.service --no-pager` zeigt Abgleich und Fehler.

Automatisierte Fixtures prüfen Identitätsformat, Mehrdeutigkeit, neue Datenträger,
VMID-Wechsel, neue Registrierung, Quorum-Sperre, veränderte Vorschau, Rechte,
Symlinks und bestätigte API-/Perl-Taint-Pfade. Tests ersetzen nicht die noch
notwendige reale pmxcfs-/Migrationsprüfung auf einem entbehrlichen PVE-9.3-Testgast.

## English

A confirmed guest exclusion with an available unique Proxmox identity also saves
an explicit cluster-shared exclusion. Root-only reconciliation periodically applies
false properties to verified current local ZFS disks. It never enables intervals,
creates snapshots or deletes data. There can be a delay before new disks are excluded.
Explicit enabling removes the rule; former disks retain existing properties.
Missing identity keeps the existing current-disk behavior. Duplicate identities,
registration changes, unavailable quorum or changed/protected ownership stop writes.
Updated target nodes are required; real pmxcfs/migration validation remains pending.

## Installer compatibility / Installer-Kompatibilität

Wenn ein PVE-Paketwechsel den ZFSM-GUI-Block entfernt hat, aber der separat
markierte ZRM-Block mit genau einem bekannten reinen Menüverweis verbleibt,
kann eine registrierte Installation ZFSM erneut einfügen. ZRM bleibt bytegleich.
Bei veraltetem API-Zustandshash ist ausschließlich die bytegenau bekannte API
der veröffentlichten Versionen 1.1.1/1.1.2 zusätzlich anerkannt; die Gast-Policy
muss weiter ihrem Zustandshash entsprechen. Jede API-Abweichung vom bekannten
Vollhash bleibt gesperrt. Die komprimierte Regression-Fixture enthält genau den
verifizierten API-Paketinhalt dieser Releases (Projektlizenz AGPL-3.0-only).
Registrierungs- und Backend-Eigentumsnachweis, eindeutige Blockgrenzen im
Knotenbereich und Menüstruktur bleiben Pflicht. Zusätzliche oder abweichende
ZFSM-Fragmente werden weiter abgelehnt; kein pauschales Ersetzen der Proxmox-GUI.

Die Entwicklungserweiterung für `vm-<VMID>-disk-efivars` ist auf die EFI-Rolle
und dieselbe Gast-ID begrenzt. Der vorher bytegleiche Resolver hat dafür eine
explizit geprüfte Grammatik-/Rollenerweiterung; alle übrigen historischen Bytes
werden weiter gegen die unveränderte RC8-Prüfsumme geprüft. Bereits gespeicherte
Gast-Ausschlüsse können nach dem Update auch die neu erkannte EFI-Disk erfassen.
Ohne gespeicherte Regel ist weiterhin eine bewusste Gast-Ausschlussaktion nötig.
