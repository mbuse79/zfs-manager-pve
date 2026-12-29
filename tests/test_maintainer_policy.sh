#!/usr/bin/env bash
set -Eeuo pipefail
source "$(dirname "$0")/normal_maintainer_functions.sh"
q=$(mktemp -d)
trap 'rm -rf -- "$q"' EXIT
mkdir -p "$q/usr/share/pve-manager/js" "$q/usr/share/perl5/PVE/API2" "$q/var/lib" "$q/usr/lib"
printf 'stock GUI fixture\n' > "$q/usr/share/pve-manager/js/pvemanagerlib.js"
printf 'stock API fixture\n' > "$q/usr/share/perl5/PVE/API2/Nodes.pm"
ver='pve-manager/9.3.1/synthetic'
bad_unit=''
bad_type=''
pveversion(){ printf '%s\n' "$ver"; }
systemctl(){
  [[ $# = 4 && $1 = show && $2 = --property=LoadState && $3 = --value ]] || return 99
  if [[ "$4" == "$bad_unit" ]]; then
    [[ "$bad_type" != error ]] || return 1
    printf '%s\n' "$bad_type"
  else printf '%s\n' not-found; fi
}
n=0
pass(){ n=$((n+1)); printf 'PASS %s\n' "$1"; }
ok(){ local name=$1;shift;if "$@";then pass "$name";else echo "FAIL $name";exit 1;fi; }
reject(){ local name=$1;shift;if "$@";then echo "FAIL accepted $name";exit 1;else pass "$name";fi; }
M=pve-zfs-manager; R=pve-zfs-replication-manager
ok manager_fresh normal_fresh "$q" "$M" install ''
ok mr_fresh normal_fresh "$q" "$R" install ''
reject upgrade_rejected normal_fresh "$q" "$M" upgrade 1.2.0
reject reinstall_old_rejected normal_fresh "$q" "$R" install 0.8.0
ver='pve-manager/9.3.2/synthetic'; reject untested_version normal_fresh "$q" "$M" install ''; ver='pve-manager/9.3.1/synthetic'
mkdir "$q/var/lib/$M";reject old_manager_state normal_fresh "$q" "$M" install '';rmdir "$q/var/lib/$M"
ln -s /nonexistent "$q/usr/lib/$R";reject dangling_link normal_fresh "$q" "$R" install '';rm "$q/usr/lib/$R"
printf 'PVE-ZRM-NODE-v1\n' >> "$q/usr/share/pve-manager/js/pvemanagerlib.js"
reject mr_unknown_hook normal_fresh "$q" "$R" install ''
reject removal_active_hook normal_remove "$q" "$R" remove
printf 'stock GUI fixture\n' > "$q/usr/share/pve-manager/js/pvemanagerlib.js"
bad_unit='pve-zfs-manager-emergency.timer';bad_type=loaded;reject existing_unit normal_fresh "$q" "$M" install ''
bad_type=masked;reject masked_unit normal_fresh "$q" "$M" install ''
bad_type=error;reject unknown_unit_state normal_fresh "$q" "$M" install '';bad_unit=''
ok configure_inactive normal_configure configure ''
reject configure_upgrade normal_configure configure 1.2.0
ok manager_remove_inactive normal_remove "$q" "$M" remove
ok mr_remove_inactive normal_remove "$q" "$R" remove
mkdir "$q/var/lib/$R";printf 'fixture' > "$q/var/lib/$R/integration.json"
reject registered_mr_removal normal_remove "$q" "$R" remove
ok postremove_preserves_state normal_postremove
[[ -f "$q/var/lib/$R/integration.json" ]] && pass private_state_preserved
reject unknown_remove normal_remove "$q" "$R" upgrade
printf 'ALL %s normal lifecycle shell tests PASS\n' "$n"
