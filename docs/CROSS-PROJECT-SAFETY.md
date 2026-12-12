# Replication integration contracts

The ZFSMR adapter was compared with the supplied ZFS RM 0.9.0~preview4 source
archive (SHA256 `2e4e6cda8de8569719bf639b9243ad5850d64d648e301a74c81a9645e05931d2`).
The running development LXC was not accessed. Later local changes require a
contract review; they are not assumed to be the published source.

Observed contracts: schema-1 `definitions/*.json`, matching `managed/*.json`,
`guest-sets/*/zrm-set-*.json`, `org.bumavory:zrm-owner`, private root state under
`/var/lib/pve-zfs-replication-manager`, and the `management.lock` flock held by
initial/repeat transfers, capture, restore and retention. ZFSM independently reads
only required fields and never imports or executes ZFS RM code. Missing/unknown
records are protection errors, not an empty inventory.

The inspected reconcile protocol uses `zfs-rm-installer.lock`,
`pve-zrm-integration.lock` and Debian's package locks. ZFSM joins the integration
flocks without modifying ZFS RM's files or native replication jobs. Native PVE
config and migration locks additionally protect guest operations.

The Bashclub adapter uses the public `bashclub/zsync` contract: root configurations
under `/etc/bashclub`, a literal target and tag (default `bashclub:zsync`), inherited
ZFS selection values, target namespaces, source holds and bookmarks. Configurations
are parsed as data; shell expansion/substitution is refused. Custom tags are read
only when established by a known local configuration. Unknown external inventory
or overlapping native/source replication blocks destructive automation. ZFSM
never removes a Bashclub bookmark, releases its holds or rewrites its jobs.

Native PVE replication status uses the pure config/state readers. In particular,
`PVE::ReplicationState::job_status` and the corresponding status route can reconcile
`replication.cfg`; they are not used by ZFSM's read-only inventory.

ZFS RM uses separate job/set snapshot labels. With its management lock held,
unrelated ZFSM automatic labels may be pruned after the usual metadata/hold/clone
checks; RM labels and source rollback stay protected. Generic Bashclub source
chains remain protected because their remote snapshot filters can include the
same daily/hourly labels as ZFSM.


RC3 reads literal `ExecStart=/absolute/bashclub-zsync -c /absolute/file.conf`
(or `zsync`) from root-owned systemd services, including configurations outside
`/etc`. Unit precedence is respected. Drop-ins, extra commands, shell wrappers,
dynamic arguments, remote source modes and execution-environment changes block
verification. Neither unit nor shell configuration is executed; only scope keys
are exported. One verified service never authorizes other unverified services.
Generic Zsync source chains remain protected, including labels selected by its
`snapshot_filter`; automatic pruning skips those sources and continues for other
datasets. Replication targets and their descendants cannot become host-data
snapshot targets. Existing schedules, counts, exclusions and Zsync files are not
rewritten by this adapter.
