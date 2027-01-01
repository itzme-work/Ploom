# Safe artifact cleanup

Daily 04:23 UTC on main. The default is read-only. Actions → Safe artifact cleanup → Run workflow with both inputs blank produces inventory.json (3 days). Each record includes size in bytes, UTC dates, workflow, commit, source version, reason and possible replacement. Source version is from tauri.conf.json at the run commit, not a claim about every binary in a multi-version bundle.

Review only eligible IDs. A candidate must be a successful Foundation push debug installer older than three days with a newer successful package for the same branch, platform and version. This is supersession, not a claim of byte equality. Review for remaining diagnostic or external needs. Other artifacts stay protected. Changes to main, incomplete pagination, missing refs, API limits and failed dependency checks prevent deletion. GitHub has no atomic dependency check plus DELETE. Avoid approving IDs during concurrent migration changes. Deleted debug packages cannot be recovered by ID.

The default workflow token may lack repository Variables read. A 403 leaves all rows blocked. If needed, the owner can supply a fine-grained token scoped to Ploom with Variables read only as Actions secret PLOOM_VARIABLES_READ. No write access needed for this token. Never paste it in a workflow input or report. No secrets or variables are modified by the workflow.

After the owner reviews a complete Dry Run, only itzme-work on main can enter up to 10 comma-separated IDs and type DELETE (one run) or DELETE AND SCHEDULE (same list only). Each run deletes at most three. The schedule accepts only the latest successful owner dispatch on the same main SHA with that explicit opt-in. A blank manual dispatch or new commit disables it. Each deletion repeats the inventory and dependency checks and fetches the exact artifact and replacement plus both run statuses. No bulk delete or retry on API error. Recheck after any partial run.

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
