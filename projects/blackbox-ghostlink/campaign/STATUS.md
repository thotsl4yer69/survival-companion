# STATUS — 2026-11-26

Ladder: 1 Written · 2 Runs here · 3 CI green · 4 Bench-verified · 5 Field-verified · 6 Soak-verified

## S1 FORGE — level 4 on the owner's Windows desktop (USB SSD and Orin still to do); CI green on Windows + Linux, independently reviewed

| Test | Result | Level | Evidence |
|---|---|---|---|
| F1 init | PASS | 2 | `VaultTests`; real exFAT detected as `exfat` behind FUSE; FAT32 refused |
| F2 path rules | PASS | 2 | reserved names incl. COM0/COM¹/CONIN$, Windows characters, trailing dot/space, length, file- and folder-level case collisions vs plan and existing records |
| F3 plan | PASS | 2 | `LiveUpstreamTests` + live `plan --profile scout` (23 of 24 resolved; Geofabrik is unreachable from the sandbox); exit codes 0/1/3 tested |
| F4 integrity | PASS | 2 | upstream SHA-256 / MD5 (Geofabrik only) / pinned (kiwix-tools), labelled in `vault.json` + `PROVENANCE.tsv`; the review's integrity sweep found no wrong file ever promoted |
| F5 resume under faults | PASS | 2 | drops, **TCP resets, read timeouts, trickle watchdog**, bad mirrors rotate, Range ignored, corrupt piece, wrong Content-Range, 503/429 storms |
| F6 resume across restarts | PASS | 2 | give-up-then-rerun; kill -9 with and without pieces; resumes from a verified/durable offset |
| F7 clean failure | PASS | 2 | 404 everywhere, size change, real ENOSPC (exit 4), ENOSPC on the index write, OS errors reported without traceback |
| F8 Ollama store | PASS | 2 | automated live test: real Ollama 0.40.17 lists, embeds and generates from Forge-written models on exFAT; also from a read-only mount |
| F9 Kiwix | PASS | 2 | automated live test: real kiwix-serve 3.8.2 from the Vault, article and full-text search |
| F10 manifest | PASS | 2 | coreutils `sha256sum -c` (unit and live) |
| F11 verify | PASS | 2 | flip / truncate / missing / untracked / runtime cache / quick; **read-only Vault**; flagged damage repaired by the next `fetch`; `--deep` |
| F12 lock | PASS | 2 | in-process and cross-process (exit 5); a read-only Vault is reported, not crashed |
| F13 exFAT | PASS | 2 | 65 exFAT test variants + live tests on a real `mkfs.exfat` volume; survived an unclean unmount |
| F14 portability | PASS | 3 | GitHub Actions run 45387702948: windows-latest × Python 3.9/3.12 (incl. `forge.cmd` smoke test), ubuntu-24.04 × 3.9, ubuntu-latest × 3.12, full suite; locally Python 3.9.25 and 3.13; stdlib only; pyflakes clean |
| F15 no regressions | PASS | 2 | Forge added no v0.4.0 changes. 0.4.1 (owner-approved app fixes) changes 10 of the 53 released files, all re-hashed in `SHA256SUMS`; suite 269 OK |
| F16 owner desktop | PASS | 4 | 2026-11-25, Windows 11 Pro, Python 3.12, internal NVMe (NTFS): `fetch --profile scout` 24/24 items (24.5 GB, ~5–6 MiB/s, incl. Geofabrik MD5), `verify --strict` PASS (33 files, 85 s); Vault Ollama 0.40.17 served qwen3:4b via Vulkan on an RX 550; kiwix-serve 3.8.1 served 16 ZIMs with full-text search |

Independent review (Phase 5): 1 high, 6 medium and 9 low defects found, **all fixed** with regression tests `r1`–`r16`. The reviewer's own attack scripts were re-run against the fixed code and no longer reproduce.

### Not yet verified, and how to verify

1. **USB SSD (exFAT) from the desktop (level 4).** The desktop itself is done (F16) on its internal NTFS drive. Still to do: a Vault on the exFAT USB SSD the Orin will use (`forge\forge.cmd init <SSD>:\BLACKBOX`, `fetch --profile scout`, `verify --strict`).
2. **Orin (level 4).** Run `sha256sum -c --quiet MANIFEST.sha256 && echo VAULT OK`, then README section 2. `ollama run qwen3:4b` must answer.
   - Unverified: whether `zstd` is preinstalled on JetPack 6 (if not, `sudo apt install zstd` while online), and the udisks exFAT mount permissions for the Ollama service user.
3. **Geofabrik maps:** verified live on the desktop (F16: `maps-victoria-osm`, upstream MD5).
4. **Large-file timing:** resume re-reads the partial download before continuing (a few minutes per resume on a 119 GB ZIM); not yet timed on the real SSD.

## Pre-existing v0.4.0 defect (still open in 0.4.1)

- The offline pack ships only the Ollama JetPack overlay, which has no `ollama` binary. Forge's `rt-ollama-arm64` fixes this for the Vault; `offline/catalog.json` should get the same fix in a v0.5 release.

## Decisions

- 2026-11-24: owner approved `TARGET.md` (S1 to S6) and pushing to branch `forge-v0.5` (public for now; the owner may make the repo private later).
- 2026-11-26: owner approved fixing the app and the Windows defects on `forge-v0.5` (0.4.1: assistant budget for thinking models, question search, 17 Windows test failures, `.gitattributes`; full suite now on Windows in CI).
- Still open: merging to `main` and cutting a release ZIP (needs the `offline/catalog.json` Ollama fix; `blackbox-ghostlink-ci.yml` on `main` still checks parity with the v0.4.0 ZIP).
- 2026-11-26: the S2 knowledge, S3 ARMORY and S4 maps work from the 2026-11-24/25 session, never pushed, was rebuilt by replaying that session's recorded edits (commit `b3aacd5`; every patch assert passed). The suite passes, and the cited-answer path now handles thinking models.
- S4 maps: the map panel and `tests/browser_map.py` (M4) are in, but that test has not yet passed on real hardware. S5 (Meshtastic AI gateway) and S6 (power testing) have not been started.
- Next slice: S2 FIELD-KNOWLEDGE. Planned route: Kiwix search for HTML ZIMs plus a Forge-built PDF text index for zimgit-style collections (REGISTER S2-K2).
