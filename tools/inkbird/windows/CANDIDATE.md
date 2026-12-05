# Windows 1.0.3 release candidate

Task 20: the new supervisor requires a locally approved commit and digest. The existing live manifest and installed 1.0.2 remain unchanged.

The Inkbird Windows candidate qualification workflow builds an isolated 1.0.3 ZIP on both hosted Windows and Linux, executes the extracted candidate self-test, and independently verifies that their bytes and SHA-256 match. Download the Windows candidate artifact from a successful run. This artifact is not a production auto-update; do not run the packaged installer against the live collector without a reviewed maintenance/rollback plan.

A future approved release must retain the same ZIP bytes and digest, publish under an immutable reviewed source commit with the matching manifest, and explicitly install the updated supervisor before enabling future pinned releases. Do not publish a higher version at the existing floating main URL while legacy supervisors may still auto-update. No physical install or actual Bluetooth acceptance is implied by hosted Windows tests.
