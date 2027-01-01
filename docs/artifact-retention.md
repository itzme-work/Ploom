# Safe artifact cleanup

Daily 04:23 UTC on main is inventory only. Actions → Safe artifact cleanup → Run workflow with blank inputs also creates a compact inventory.json (3 days). Each row includes size, UTC dates, workflow, source version, commit, reason and possible replacement. Version comes from tauri.conf.json and may differ from multi-version outputs.

Only the repository owner can request manual deletion. Review a successful complete Dry Run on the current main SHA within 24 hours. Enter its workflow run ID, one to three exact eligible artifact IDs separated by commas and DELETE. Re-runs, automatic jobs and other confirmations are rejected. The job reloads that run's report, compares the entire eligible set with a fresh scan before each deletion, and checks both artifacts and runs. After any error stop and review a fresh inventory. GitHub provides no atomic dependency-check-and-delete operation. Avoid concurrent changes. Deleted IDs cannot be restored.

Only older successful Foundation push debug archives beyond three days are considered. Another successful run must retain the same platform, version, branch, SHA, byte count and exact SHA-256 ZIP digest for at least another day and no less than the original expiry. Different ZIPs remain protected even if the enclosed applications might be identical. PR packages, unknowns, referenced artifacts, incomplete runs, releases and reusable engine materials are excluded. Missing permissions, incomplete refs or API errors block deletion.

GitHub reports separate read permissions for repository variables (actions_variables) and environment variables (environments). GitHub's vars context cannot prove completeness across environments. The optional PLOOM_VARIABLES_READ fallback only reads repository variables. A Ploom-only fine-grained token with Variables read cannot resolve a denied environment scan. Do not provision a broader PAT or attach release environments to cleanup. Until both APIs are accessible, keep deletion blocked. No variable values are logged or included in reports.

Retention for new outputs is 1 day for disposable intermediates (none currently uploaded separately), 3 for Foundation debug and cleanup reports, and 14 for official installers, support files and verified-release. Preserve the 7-day engine fixture window until backup and reuse are validated. Private rehearsal outputs retain their existing 3-day window. verified-release is consumed by release, recheck-signed-android, libbox, subscription-migration and update-pair. Do not remove it based on file overlap. Changes do not extend existing expirations.

## Migration fixtures

GitHub expiration still applies to protected IDs. Archive required ZIPs before expiry using the Actions download button, keeping the original bytes, run, commit, digest, signature and build materials together. Store two verified copies in existing owner-controlled storage, one offline. Do not expose private test APKs. No storage service is provisioned here. For new baselines take the backup immediately on promotion. Never rely on the default three-day debug lifetime.

For 0.3.1 see [signed run](https://github.com/itzme-work/Ploom/actions/runs/53028544822) and [emulator run](https://github.com/itzme-work/Ploom/actions/runs/53028069730). GitHub-reported ZIP digests follow. These are integrity references, not verification of publisher identity.

|Artifact ID|Name|Expires UTC|SHA-256|
|---|---|---|---|
|18355553593|verified-release|2027-01-03T20:04:04Z|7c41739134ff614610654e7dede07e012062b0c4fe181d7cbf1fff1123457002|
|18357250907|official-support-Linux|2027-01-14T20:02:53Z|8a83ce164740a8c199eb62a2a3a038e543b5a8256febc45f1bc094b276c40f03|
|18356062608|official-Linux|2027-01-14T20:02:50Z|14841bdb845a347a0f28a8142b7d4c27910f2d5889f03a2cebca6614d579a049|
|18355748410|official-support-Windows|2027-01-14T20:02:44Z|bbe97f6cfc63d29b0a67a482540903b406c64f246efc14b17237a0a03bb65245|
|18357116503|official-Windows|2027-01-14T20:02:42Z|c0b4bc9a4b7d3cd7160cc814f000833378d6c1ed9025827afaaa0fef751f53ea|
|18355404439|emulator-apk|2027-01-07T20:00:26Z|68522ff2e84689b94c3c9791315c74cd99dceacf925868a2009f307fc315a936|

Restore from the verified original ZIP in a trusted owner-controlled job. Check its digest before extraction, recheck the pinned installer hash or APK signing certificate and package identity, then upload a new Actions artifact. Pin its new ID, run and ZIP digest through review, preserving original payload checks. If a matching official published release already exists, use only its identical verified payload. Never silently substitute a rebuild, publish a fixture or mark a missing migration as passed.
