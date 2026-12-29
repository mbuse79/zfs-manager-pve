# SPDX-License-Identifier: AGPL-3.0-only
# Proposal for independently reviewed normal fresh/read-only package.
# Normal source preview uses fresh-only inactive lifecycle; actual public binary requires independently verified source/release evidence.
# root argument is used only inside functions for private fixtures. The future
# maintainer entrypoints below bind it literally to / and product at build time.
normal_block(){ printf '%s\n' "BLOCK: $*" >&2; return 1; }
normal_absent(){
    local root=$1 path=$2
    [ ! -e "$root$path" ] && [ ! -L "$root$path" ] || normal_block "existing or linked path $path"
}
normal_regular(){
    local root=$1 path=$2
    [ -f "$root$path" ] && [ ! -L "$root$path" ] || normal_block "missing or linked PVE source $path"
}
normal_no_markers(){
    local root=$1 product=$2 gui=/usr/share/pve-manager/js/pvemanagerlib.js nodes=/usr/share/perl5/PVE/API2/Nodes.pm pattern rc
    normal_regular "$root" "$gui" || return 1
    normal_regular "$root" "$nodes" || return 1
    case "$product" in
      pve-zfs-manager) pattern='PVE-ZFS-MANAGER|ZFSSnapshotViewer|zfsmanager-ro' ;;
      pve-zfs-replication-manager) pattern='PVE-ZRM-|ZFSReplicationManager|zfs-replication|zrm-dashboard' ;;
      *) normal_block 'invalid product'; return 1 ;;
    esac
    rc=0; grep -Eq "$pattern" "$root$gui" "$root$nodes" || rc=$?
    [ "$rc" = 1 ] || normal_block 'integration markers exist or could not be inspected'
}
normal_no_owned_units(){
    local product=$1 service state
    case "$product" in
      pve-zfs-manager)
        set -- pve-zfs-manager-emergency.service pve-zfs-manager-emergency.timer pve-zfs-manager-guest-rules.service pve-zfs-manager-guest-rules.timer pve-zfs-manager-reconcile.path pve-zfs-manager-reconcile.service pve-zfs-manager-reconcile.timer pve-zfs-manager-update-check.service pve-zfs-manager-update-check.timer ;;
      pve-zfs-replication-manager)
        set -- pve-zrm-guest-sets.service pve-zrm-guest-sets.timer pve-zrm-monitor.service pve-zrm-monitor.timer pve-zrm-reconcile.path pve-zrm-reconcile.service pve-zrm-reconcile.timer ;;
      *) normal_block 'invalid product'; return 1 ;;
    esac
    for service in "$@"; do
        # A known absent unit is not the same as inactive/disabled/masked.
        state=$(systemctl show --property=LoadState --value "$service") || return 1
        [ "$state" = not-found ] || { normal_block "existing or unknown unit $service"; return 1; }
    done
}
normal_fresh(){
    local root=$1 product=$2 operation=$3 old=$4 version path
    [ "$operation" = install ] && [ -z "$old" ] || { normal_block 'only fresh inactive install; migration requires separately reviewed plan'; return 1; }
    version=$(pveversion) || { normal_block 'PVE version unavailable'; return 1; }
    case "$version" in pve-manager/9.3.1/*) ;; *) normal_block 'normal candidate only PVE 9.3.1 pending independent live validation'; return 1;; esac
    normal_no_markers "$root" "$product" || return 1
    normal_no_owned_units "$product" || return 1
    case "$product" in
      pve-zfs-manager)
        set -- /usr/lib/pve-zfs-manager /usr/sbin/zfsm /usr/sbin/zfsm-manual /usr/sbin/pve-zfs-manager /usr/sbin/pve-zfs-manager-admin /usr/share/perl5/PVE/API2/ZFSSnapshotViewer.pm /usr/local/libexec/pve-zfs-manager /var/lib/pve-zfs-manager /etc/pve-zfs-manager /etc/cron.d/pve-zfs-manager-yearly ;;
      pve-zfs-replication-manager)
        set -- /usr/lib/pve-zfs-replication-manager /usr/sbin/zrm /usr/sbin/zrm-manual /usr/sbin/zrm-manual-replication /usr/sbin/pve-zrm /usr/share/perl5/PVE/API2/ZFSReplicationManager.pm /var/lib/pve-zfs-replication-manager /etc/pve-zfs-replication-manager ;;
      *) normal_block 'invalid product'; return 1 ;;
    esac
    for path in "$@"; do normal_absent "$root" "$path" || return 1; done
}
normal_configure(){
    [ "$1" = configure ] || return 0
    [ -z "$2" ] || { normal_block 'upgrade configure not supported'; return 1; }
    printf '%s\n' 'Normal source payload inactive. No PVE integration or automatic jobs enabled.'
}
normal_remove(){
    local root=$1 product=$2 operation=$3 path
    case "$operation" in remove|purge) ;; upgrade|deconfigure|failed-upgrade) normal_block 'normal upgrade/deconfigure not reviewed'; return 1 ;; *) normal_block 'unknown removal action'; return 1 ;; esac
    normal_no_markers "$root" "$product" || return 1
    normal_no_owned_units "$product" || return 1
    case "$product" in
      pve-zfs-manager) set -- /usr/share/perl5/PVE/API2/ZFSSnapshotViewer.pm /usr/local/libexec/pve-zfs-manager/guest_policy.py /var/lib/pve-zfs-manager/state.json /etc/cron.d/pve-zfs-manager-yearly ;;
      pve-zfs-replication-manager) set -- /usr/share/perl5/PVE/API2/ZFSReplicationManager.pm /var/lib/pve-zfs-replication-manager/integration.json ;;
      *) normal_block 'invalid product'; return 1 ;;
    esac
    for path in "$@"; do normal_absent "$root" "$path" || return 1; done
    printf '%s\n' 'Only package files may be removed; backups, snapshots, user policies and datasets remain untouched.'
}
normal_postremove(){ printf '%s\n' 'No host cleanup. Private state retained.'; }
