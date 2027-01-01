# Ploom

Ploom is a client for third-party subscriptions. No VPN service, account or telemetry.
Read [0.3.1 status](docs/experience-0.3.1.md) and only relevant modules before editing.

## Actions storage
- Retain temporary intermediates for 1 day, debug packages and test reports for 3, permanently signed installers and release support bundles for 14. Use separate pinned backups for migration fixtures. See docs/artifact-retention.md.
- Inventory all pages before cleanup. Never delete by age or name alone. Protect open PRs, unfinished jobs, unknowns, referenced runs, reusable builds, signatures, source and license bundles. Incomplete dependency data blocks deletion.
- Schedule is read-only. Only the owner can manually approve up to three exact matching IDs from a complete Dry Run under 24 hours old. Never purge caches, runs, tags or releases as part of cleanup.

## Development
- apps/client/src/main.tsx connects the shared React UI to Tauri. store.ts persists non-secret preferences. subscriptions/ contains parser and crypto workers, vault, manager and screens. Preserve RU/EN and the four styles.
- apps/client/src-tauri/src contains the Rust IPC and Windows proxy lifecycle. apps/client/android contains Kotlin/Java overlays applied by prepare.py after Android init. Edit source overlays, never generated projects. scripts/libbox and scripts/windows-core build pinned sing-box. See NOTICE and LICENSES before distributing.
- In apps/client run npm ci, npm run dev, npm run build, npm run lint, npm test, npx playwright test. On Windows run cargo test --locked --manifest-path src-tauri/Cargo.toml. Use .github/workflows/libbox.yml for builds including the engine. A plain frontend build does not exercise VPN.
- Use synthetic fixtures. Never log clipboard contents, subscription URLs or credentials. Preserve Keystore/DPAPI, allowlists, URL and signature validation. No privileged WebView. Do not commit secrets, binaries or private test data.
- Limit CI to changed components. Run emulator matrix for critical engine changes or manual acceptance. Reuse artifacts while valid. Record failed, skipped and physical tests separately. Do not count TUN creation alone as connectivity.
- Signing only on reviewed main via protected Publish Ploom, Build only. Do not expose signing secrets to PRs, change permanent keys, merge or publish without owner approval. All 0.x releases are Beta. Windows TUN is scheduled for 0.3.2.
