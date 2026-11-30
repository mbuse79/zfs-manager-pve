# Verified release API fixture

ZFSSnapshotViewer-1.1.1.pm.gz contains the unmodified API file extracted from
pve-zfs-manager_1.1.1_all.deb, publicly released at:
https://github.com/mbuse79/zfs-manager-pve/releases/tag/v1.1.1

The same bytes are present in the verified 1.1.2 release DEB. SHA256 of the
**decompressed** API file:
`a9bd3284e010e993c58bff5853d40fc6b492f509a0dde42ebb50fbcab9f3c544`

This is project source under AGPL-3.0-only, covered by the repository LICENSE.
The fixture is data for regression tests, not an installed backend or a new
release. Tests assert the full digest before reproducing the stale-state case;
any modification to these API bytes must still be rejected by that exception.
