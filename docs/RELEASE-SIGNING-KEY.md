# ZFSM 1.2.0 release verification key

Ed25519 public key: release asset `release.pub`. SHA256 of its DER encoding:

```text
2ec7e347402d02d370d2d6318070a5adfef9d084ea073a57713c82bf3408068f
```

The versioned installer pins this fingerprint to verify the signed release
manifest before bootstrapping. This is a separate release key from the RC test
key. Its private key is not distributed. Verify the fingerprint through an
independently trusted source before registering cluster trust.

Installing a package does not import, replace or rotate the cluster trust key
and does not approve an automatic cluster target. Existing RC approvals remain
unchanged. For fleet distribution, root explicitly pins the release key, stages
the signed bundle, validates the exact installed release and approves its target
as described in [CLUSTER-CONTROL.md](CLUSTER-CONTROL.md). Old signatures do not
verify under a newly pinned key; approve the new target as one planned operation.
Stable local GUI updates remain an explicitly confirmed HTTPS/checksum workflow.
