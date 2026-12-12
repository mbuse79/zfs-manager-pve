#!/bin/bash
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
# Version 1.2.0 release candidate build; automatic rollout is approval-gated.
PACKAGE_VERSION='1.2.0~rc3'
PACKAGE_FILE="pve-zfs-manager_${PACKAGE_VERSION}_all.deb"
# Passing packaging checks is not a legal provenance/redistribution clearance.

# PUBLIC RELEASE GATES. A legal open-source release must have an approved
# LICENSE, copyright/third-party attribution, and reachable maintainer.
# No changes are made to the host or build files before these checks succeed.
MAINTAINER_NAME="${ZFSM_MAINTAINER_NAME:-BuMaVory ZFS Manager Maintainers}"
MAINTAINER_EMAIL="${ZFSM_MAINTAINER_EMAIL:-}"
if [[ ! "$MAINTAINER_EMAIL" =~ ^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$ ]] ||
   [[ "$MAINTAINER_EMAIL" == *.invalid ]] || [[ "$MAINTAINER_EMAIL" == *example.* ]]; then
  echo "STOP: Set ZFSM_MAINTAINER_EMAIL to a real, authorized and reachable contact." >&2
  exit 2
fi
if [[ ! "$MAINTAINER_NAME" =~ ^[A-Za-z0-9_.\ ,+-]+$ ]]; then
  echo "STOP: Invalid ZFSM_MAINTAINER_NAME; use a simple package maintainer name." >&2
  exit 2
fi
if [[ ! -s "$HERE/LICENSE" ]] || [[ ! -s "$HERE/debian/copyright" ]]; then
  echo 'STOP: Approved LICENSE and Debian copyright file are required before packaging.' >&2
  exit 2
fi
DOCS="$HERE"
BUILD="$HERE/_deb_build"
rm -rf "$BUILD"
mkdir -p "$BUILD/lib/systemd/system" "$BUILD/DEBIAN" "$BUILD/usr/lib/pve-zfs-manager/libexec" "$BUILD/usr/lib/pve-zfs-manager/PVE/API2" "$BUILD/usr/sbin" "$BUILD/usr/share/doc/pve-zfs-manager"
cp "$HERE/systemd/"*.service "$HERE/systemd/"*.timer "$HERE/systemd/"*.path "$BUILD/lib/systemd/system/"
# Activate a read-only alert monitor; automatic deletion stays disabled until explicit opt-in.

cp "$HERE/src/"*.py "$BUILD/usr/lib/pve-zfs-manager/"
cp "$HERE/src/zfsm_autosnap_entry.py" "$BUILD/usr/lib/pve-zfs-manager/zfs-auto-snapshot"
cp "$HERE/src/libexec/guest_policy.py" "$HERE/src/libexec/guest_policy_rc9.py" "$HERE/src/libexec/guest_policy_v1_10.py" "$BUILD/usr/lib/pve-zfs-manager/libexec/"
cp "$HERE/src/PVE/API2/ZFSSnapshotViewer_rc9.pm" "$BUILD/usr/lib/pve-zfs-manager/PVE/API2/"
cp "$HERE/src/PVE/API2/ZFSSnapshotViewer_rc6.pm" "$BUILD/usr/lib/pve-zfs-manager/PVE/API2/"
cp "$HERE/src/PVE/API2/ZFSSnapshotViewer_rc8r2.pm" "$BUILD/usr/lib/pve-zfs-manager/PVE/API2/"
cp "$HERE/src/PVE/API2/ZFSSnapshotViewer_rc7.pm" "$BUILD/usr/lib/pve-zfs-manager/PVE/API2/"
cp "$HERE/src/PVE/API2/ZFSSnapshotViewer_v1_6.pm" "$HERE/src/PVE/API2/ZFSSnapshotViewer_v1_5.pm" "$HERE/src/PVE/API2/ZFSSnapshotViewer_v1_4.pm" "$BUILD/usr/lib/pve-zfs-manager/PVE/API2/"
cp "$HERE/src/PVE/API2/ZFSSnapshotViewer.pm" "$BUILD/usr/lib/pve-zfs-manager/PVE/API2/"
cp "$DOCS/README.md" "$DOCS/CHANGELOG.md" "$DOCS/RELEASE_NOTES.md" "$DOCS/INSTALL.md" "$DOCS/SECURITY.md" "$DOCS/TRADEMARK.md" "$DOCS/THIRD_PARTY_NOTICES.md" "$DOCS/RELEASE-QA.md" "$DOCS/LICENSING-REVIEW.md" "$DOCS/INSTALL-DE.md" "$DOCS/RELEASE_NOTES-DE.md" "$BUILD/usr/share/doc/pve-zfs-manager/"
cp "$DOCS/EMERGENCY-34-DE.md" "$BUILD/usr/share/doc/pve-zfs-manager/"
cp "$DOCS/BENACHRICHTIGUNGEN-34-RC2-DE.md" "$BUILD/usr/share/doc/pve-zfs-manager/"
cp "$DOCS/POOLALARME-34-RC4-DE.md" "$DOCS/AUTOSNAP-34-RC5-DE.md" "$BUILD/usr/share/doc/pve-zfs-manager/"
cp "$DOCS/HOSTPRUEFUNG-34-RC6-DE.md" "$BUILD/usr/share/doc/pve-zfs-manager/"
cp "$DOCS/CODE-PROVENANCE-REVIEW.md" "$DOCS/MAINTAINER.md" "$DOCS/INSTALL.de.md" "$DOCS/PACKAGE-STATUS.md" "$BUILD/usr/share/doc/pve-zfs-manager/"
cp "$DOCS/RC9-TESTANLEITUNG-DE.md" "$DOCS/RC9-AENDERUNGEN-DE.md" "$BUILD/usr/share/doc/pve-zfs-manager/"
cp "$HERE/docs/CLUSTER-CONTROL.md" "$HERE/docs/CROSS-PROJECT-SAFETY.md" "$BUILD/usr/share/doc/pve-zfs-manager/"
cp "$HERE/docs/UPDATES.md" "$HERE/docs/GUEST-SNAPSHOT-CONTROLS.md" "$HERE/docs/PERSISTENT-GUEST-EXCLUSIONS.md" "$BUILD/usr/share/doc/pve-zfs-manager/"
cp "$HERE/docs/CLUSTER-INSTALL.md" "$HERE/docs/INSTALL-1.1.2.md" "$BUILD/usr/share/doc/pve-zfs-manager/"
cp "$DOCS/LICENSE" "$BUILD/usr/share/doc/pve-zfs-manager/LICENSE"
cp "$HERE/debian/copyright" "$BUILD/usr/share/doc/pve-zfs-manager/copyright"
cat > "$BUILD/DEBIAN/control" <<EOF
Package: pve-zfs-manager
Version: ${PACKAGE_VERSION}
Section: admin
Priority: optional
Architecture: all
Maintainer: ${MAINTAINER_NAME} <${MAINTAINER_EMAIL}>
Depends: python3, perl, pve-manager (>= 9.0), pve-manager (<< 10), zfsutils-linux, zfs-auto-snapshot, openssl
Description: ZFS Manager integration for Proxmox VE (community release)
 Integrated ZFS status and guarded snapshot management in the
 Proxmox node UI at port 8006. Uses structural compatibility checks for supported PVE 9.x layouts.
 This package patches known GUI/API hooks with guarded rollback.
 Unofficial community software; validate independently before production use.
EOF
cat > "$BUILD/DEBIAN/preinst" <<'EOF'
#!/bin/sh
set -e
case "$1" in
  install|upgrade)
    if ! command -v pveversion >/dev/null 2>&1; then
      echo 'STOPP: Proxmox VE wurde nicht gefunden.' >&2; exit 1
    fi
    case "$(pveversion)" in
      pve-manager/9.*) : ;;
      *) echo 'STOPP: Nicht unterstützte Proxmox-Hauptversion.' >&2; exit 1 ;;
    esac
    ;;
esac
exit 0
EOF
cat > "$BUILD/DEBIAN/postinst" <<'EOF'
#!/bin/sh
set -e
case "$1" in
  configure)
    python3 /usr/lib/pve-zfs-manager/universal.py install
    python3 -c 'import sys;sys.path.insert(0,"/usr/lib/pve-zfs-manager");import zfsm_scheduler;zfsm_scheduler.bootstrap()'
    systemctl daemon-reload
    systemctl enable --now pve-zfs-manager-reconcile.path pve-zfs-manager-reconcile.timer
    systemctl enable --now pve-zfs-manager-emergency.timer pve-zfs-manager-update-check.timer pve-zfs-manager-guest-rules.timer
    ;;
esac
exit 0
EOF
cat > "$BUILD/DEBIAN/prerm" <<'EOF'
#!/bin/sh
set -e
case "$1" in
  remove)
    python3 -c 'import sys;sys.path.insert(0,"/usr/lib/pve-zfs-manager");import zfsm_scheduler;zfsm_scheduler.unwrap_for_removal()'
    systemctl disable --now pve-zfs-manager-reconcile.path pve-zfs-manager-reconcile.timer pve-zfs-manager-emergency.timer pve-zfs-manager-update-check.timer pve-zfs-manager-guest-rules.timer || true
    systemctl stop pve-zfs-manager-reconcile.service pve-zfs-manager-update-check.service pve-zfs-manager-guest-rules.service || true
    python3 /usr/lib/pve-zfs-manager/universal.py uninstall
    ;;
  upgrade)
    if dpkg --compare-versions "$2" lt '1.2.0~rc3'; then
      python3 -c 'import sys;sys.path.insert(0,"/usr/lib/pve-zfs-manager");import zfsm_scheduler;zfsm_scheduler.unwrap_for_removal()'
    fi
    ;;
  deconfigure) : ;;
esac
exit 0
EOF
cat > "$BUILD/DEBIAN/postrm" <<'EOF'
#!/bin/sh
set -e
# Never delete private backups, admin policies, or existing snapshots.
case "$1" in remove|purge) systemctl daemon-reload || true ;; esac
# Cleanup of user-specific data requires a separate explicit request.
exit 0
EOF
cat > "$BUILD/usr/sbin/zfsm" <<'EOF'
#!/bin/sh
exec python3 /usr/lib/pve-zfs-manager/zfsm_cli.py "$@"
EOF
cat > "$BUILD/usr/sbin/pve-zfs-manager-admin" <<'EOF'
#!/bin/sh
exec python3 /usr/lib/pve-zfs-manager/adminctl.py "$@"
EOF
cat > "$BUILD/usr/sbin/pve-zfs-manager" <<'EOF'
#!/bin/sh
if [ "$#" -ne 1 ]; then
  echo 'Aufruf: pve-zfs-manager [--]check|install|status|repair|repair-force|reconcile|uninstall|rollback' >&2
  exit 2
fi
case "$1" in
  --check|--install|--status|--repair|--reconcile|--uninstall|--rollback)
    exec python3 /usr/lib/pve-zfs-manager/universal.py "${1#--}" ;;
  *) exec python3 /usr/lib/pve-zfs-manager/universal.py "$1" ;;
esac
EOF
chmod 755 "$BUILD/DEBIAN/preinst" "$BUILD/DEBIAN/postinst" "$BUILD/DEBIAN/prerm" "$BUILD/DEBIAN/postrm" "$BUILD/usr/sbin/pve-zfs-manager" "$BUILD/usr/sbin/pve-zfs-manager-admin" "$BUILD/usr/sbin/zfsm"
find "$BUILD/usr/lib/pve-zfs-manager" -type f -exec chmod 644 '{}' +
chmod 755 "$BUILD/usr/lib/pve-zfs-manager/zfs-auto-snapshot"
chmod 755 "$BUILD/usr/lib/pve-zfs-manager/universal.py" "$BUILD/usr/lib/pve-zfs-manager/adminctl.py"
find "$BUILD" -type d -exec chmod g-s {} +
find "$BUILD" -type d -exec chmod 0755 {} +
# A source commit is a build identity, independent of the Debian version.
ZFSM_BUILD_ID="${ZFSM_BUILD_ID:-$(git -C "$HERE" rev-parse HEAD)}"
export ZFSM_BUILD_ID PACKAGE_VERSION BUILD
python3 - <<'PYBUILD'
import json,os,re
from pathlib import Path
build_id=os.environ['ZFSM_BUILD_ID']
if not re.fullmatch('[a-f0-9]{40,64}',build_id):raise SystemExit('Invalid source build identity')
path=Path(os.environ['BUILD'])/'usr/lib/pve-zfs-manager/BUILD.json'
path.write_text(json.dumps({'schema':1,'version':os.environ['PACKAGE_VERSION'],'build_id':build_id},sort_keys=True)+'\n')
path.chmod(0o644)
PYBUILD
dpkg-deb --root-owner-group --build "$BUILD" "$HERE/$PACKAGE_FILE"
echo '===== Kontrollinformationen ====='
dpkg-deb -I "$HERE/$PACKAGE_FILE" | head -50
