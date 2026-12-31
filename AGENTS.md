# Ploom

Ploom is a client for third-party subscriptions. No VPN service, account or telemetry.
Read [0.3.1 status](docs/experience-0.3.1.md) and only relevant modules before editing.

- apps/client/src/main.tsx connects the shared React UI to Tauri. store.ts persists non-secret preferences. subscriptions/ contains parser and crypto workers, vault, manager and screens. Preserve RU/EN and the four styles.
- apps/client/src-tauri/src contains the Rust IPC and Windows proxy lifecycle. apps/client/android contains Kotlin/Java overlays applied by prepare.py after Android init. Edit source overlays, never generated projects. scripts/libbox and scripts/windows-core build pinned sing-box. See NOTICE and LICENSES before distributing.
- In apps/client run npm ci, npm run dev, npm run build, npm run lint, npm test, npx playwright test. On Windows run cargo test --locked --manifest-path src-tauri/Cargo.toml. Use .github/workflows/libbox.yml for builds including the engine. A plain frontend build does not exercise VPN.
- Use synthetic fixtures. Never log clipboard contents, subscription URLs or credentials. Preserve Keystore/DPAPI, allowlists, URL and signature validation. No privileged WebView. Do not commit secrets, binaries or private test data.
- Limit CI to changed components. Run emulator matrix for critical engine changes or manual acceptance. Reuse artifacts while valid. Record failed, skipped and physical tests separately. Do not count TUN creation alone as connectivity.
- Signing only on reviewed main via protected Publish Ploom, Build only. Do not expose signing secrets to PRs, change permanent keys, merge or publish without owner approval. All 0.x releases are Beta. Windows TUN is experimental in 0.3.2.

## 0.3.2 Beta
See docs/windows-tun-0.3.2.md. Keep UAC restricted to the pinned helper in scripts/windows-core/helper. No Wintun DLL in artifacts. The installed tun-ui challenge uses an isolated route. Never report global DNS, IPv6 or standard-user UAC as proven by it. Default to one Android VPN emulator for shared UI changes. Use the complete matrix for native Android changes and manual acceptance. Run the archived 0.3.1 baseline only after digest verification. Never install a PR APK over a production-signed library.
