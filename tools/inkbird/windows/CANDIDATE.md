# Windows 1.0.3 release candidate

Task 20: the new supervisor requires a locally approved commit and digest. The existing live manifest and installed 1.0.2 remain unchanged.

The Inkbird Windows candidate qualification workflow builds an isolated 1.0.3 ZIP on both hosted Windows and Linux, executes the extracted candidate self-test, and independently verifies that their bytes and SHA-256 match. Download the Windows candidate artifact from a successful run. This artifact is not a production auto-update; do not run the packaged installer against the live collector without a reviewed maintenance/rollback plan.

A future approved release must retain the same ZIP bytes and digest, publish under an immutable reviewed source commit with the matching manifest, and explicitly install the updated supervisor before enabling future pinned releases. Do not publish a higher version at the existing floating main URL while legacy supervisors may still auto-update. No physical install or actual Bluetooth acceptance is implied by hosted Windows tests.


## 15 December 2026 direct-upload candidate

A new isolated 1.0.3 candidate was built from `af82449` with the signed Cloudflare direct
uploader included (`direct_upload.py` and the updated backup collector). SHA-256:
`2e36b97d4aefba7ba3c999041fd0c020e4c98b00e09379e08c08d0907117121d`.
Two local builds were byte-identical and the extracted self-test passed 35 tests on
macOS; hosted Windows/Linux candidate qualification was not available in this session.
The live manifest and installed Windows 1.0.2 remain unchanged. Owner-approved release,
ThinkPad install, `provision-direct`, Worker `THINKPAD_PUBLIC` binding and physical
failover acceptance remain outstanding.
