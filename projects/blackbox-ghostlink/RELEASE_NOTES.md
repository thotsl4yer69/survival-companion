# BLACKBOX + GHOSTLINK v0.5.2 — unreleased (branch `forge-v0.5`)

**Map, Receiver and a bigger ARMORY (0.5.2)**
- **One map.** Every PMTiles map in the Vault is stacked into one seamless map (world, Australia, Victoria): the most detailed one wins wherever it has tiles, so there is nothing to switch. Dark and light styles.
- **Offline place search** (`places.py`): towns, suburbs, streets, rivers, peaks, parks and services are read once from the Vault's own maps into a local index (about 4 minutes for Victoria on the PC, in the background) and searched with SQLite FTS5. Street abbreviations work ("hargreaves st"), and coordinates in decimal or degrees-minutes-seconds jump straight there. New: `GET /api/places?q=` and `/api/places/status`.
- **Nearest help:** one tap lists the nearest hospital or clinic, pharmacy, police, fire station, drinking water, fuel, shelter or camp, food shop or toilets, with straight-line distance and compass direction from your position or the map centre (`GET /api/places?near=`).
- **Your position** from the computer's location service, or set by hand (click the map, "I am here"); distances to waypoints use it. A pointer readout gives latitude/longitude and the MGA2020 grid reference (UTM elsewhere), checked against PROJ to the millimetre. A measuring tool adds up a line. Waypoints: Show on map, delete from the map, save any search result as a waypoint. The schematic coordinate plot only appears when a Vault has no map.
- **Receiver** (new page, `sdr.py`): plug in a USB RTL-SDR and listen in the browser. It finds the dongle and says exactly what is missing (tools, plugged in, the one-time WinUSB driver with Zadig on Windows, the TV-tuner driver on Linux, another program holding it). Listen to UHF CB (all 80 channels, emergency 5 and 35 marked), marine 16/67, air band and FM broadcast with volume, squelch, gain and ppm correction; record to WAV; save favourite channels; sweep a band (FM, UHF CB, marine, air, 2 m, 70 cm) and tune the strongest channels from the spectrum; track aircraft from their ADS-B broadcasts (decoder checked against the published test frames) in a table and on the map; list 433 MHz weather and other sensors with rtl_433. Receive only. Windows tools come from the Vault (Forge items `rt-rtlsdr-windows`, Osmocom build that drives the RTL-SDR Blog V4, and `rt-rtl433-windows`); the Orin installer adds `rtl-sdr`, `rtl-433` and keeps the dongle off the DVB-T driver.
- **ARMORY: 37 parts** (from 13): sturdier mast clamp (V-groove saddle for any pole, tie tunnels, tapered rib, nut boss, screw holes), pipe clip (filleted roots, chamfered mouth, countersunk screws), guy-line tensioner (chamfered holes), tent stake (tapered ridge, thick head, pull hole), finger splint (chamfered, rounded vents); new SMA bulkhead plate and bracket, wire dipole centre, end insulator, USB dongle mast holder (RTL-SDR), cable comb, cable winder, project box (base and lid), ration scoop (exact level volume), bottle hanger, tarp toggle, line cleat, tent pole repair sleeve, zipper pull, accessory clip, hex key T-handle, door wedge, wall hook, battery caddy, map romer (1:25 000 and 1:50 000), pill box, and for food and shelter a hand-line fishing reel, slip float, netting needle with mesh gauge and a door bar bracket (two hold a 90 × 45 timber across an inward-opening door). Every part and piece has a preview on its card before anything is built (`armory/previews`, kept current by a test), with its size; Customise shows a live preview and warns when a size will not fit a printer. Previews are anti-aliased with outlines.
- **Carried from the PC:** uncommitted work found in the PC's clone (signed telemetry over TLS, the answer entailment check, data freshness, launcher isolation, complete-inventory SHA256SUMS) is committed as found; the tests it broke now pass.

**Answers, Guides and a new look (0.5.1, second round on the owner's PC)**
- **Answers come from the right sources.** Checked against 16 field questions on the owner's Scout Vault (`tools/eval_retrieval.py`): article text drops site chrome (Ready.gov banners and menus; Stack Exchange votes, user cards and comments); translated copies and tag listings are skipped; exact title lookups bring in the article named for the subject ("hypothermia" -> Hypothermia, "CPR" -> Cardiopulmonary resuscitation); duplicates across collections are removed; instructions and reference text rank above forum threads and storytelling. Search time on the RX 550 dropped from 5-8 s to about 3 s.
- **Quoted lines are quotable:** no questions, forum chatter or vote counts, no sentence twice, no split at "p. 86".
- **Faster written answers:** Qwen3 4B Instruct 2507 (no thinking phase) is the Scout answer model and first choice, and the model reads only the part of each source that answers (700 characters each).
- **Guides:** the library by topic (water, first aid, health, fire, shelter, food, power, radio, navigation, vehicles, sanitation, knots, disasters): the reference articles named for it, the manuals and books that deal with it most, starter questions, and every document A to Z with a filter. New: `GET /api/guides`, `/api/guides/<topic>`, `/api/documents`.
- **New look:** a dark eucalypt theme for night use, hi-vis amber only for actions, Atkinson Hyperlegible Next for reading under stress (OFL, bundled) and Barlow Condensed for titles; a readiness band on Today that reads All clear / Check soon / Act now; sentence case everywhere; pages grouped in the side bar; on a phone, a bottom bar (Today, Ask, Guides, Stockpile, More).

**Dashboard and answers (0.5.1)**
- **Answers no longer make you wait for the model.** Ask quotes the best matching sentences within seconds, then the chosen local model writes its answer in the background from the same numbered sources and replaces the quote. A progress strip shows the phase (loading, reasoning, writing), elapsed time, tokens and how long the last answer took, with Cancel. Cancelling closes the connection to Ollama, so generation stops instead of holding the GPU for minutes. New: `POST/GET/DELETE /api/ask/jobs` (README).
- **Model choice** replaces the "use the local model" checkbox: quoted passages only, or quotes then any installed answer model (remembered in the browser). `/api/ask` also takes `model`; unknown or embedding-only models are refused.
- **Cleaner results.** Passages below 45 % of the best match (20 % with keywords only) are dropped; lower-ranked passages are only quoted when they share two of the question's words. Cited sources come first, the rest fold into "N more passages searched, not cited". Passages and local notes render their Markdown (headings, lists, bold, links) instead of showing raw `**` and `#`; notes open in a reader over the page instead of replacing the answer. The quoted and model answers share one search (5-minute cache), so source numbers stay the same.
- **Command deck.** The slogan banner is replaced by *Needs attention* (expired or expiring supplies, supplies below minimum, messages to review, services down, each with a button to the page) and an Ask box. Metrics are compact; recent notes and waypoints follow. On a phone the attention list comes first.
- **ARMORY builds from the app.** When the Vault has no built parts, a *Build parts now* button renders every part with OpenSCAD (and slices G-code when OrcaSlicer is installed) into the Vault in the background, with progress. If it can't, it says why in plain words: OpenSCAD missing, Vault read-only, or Forge busy. New: `GET/POST /api/armory/build`.
- **Ollama cloud models are never used.** Recent Ollama lists cloud models (`…:cloud`, `…-cloud`) beside local ones; a question sent to one would leave the machine. They are left out of the model list, the default choice and `/api/assistant`.
- **Empty map page** lists the catalogue maps (size and item id) and the exact `forge fetch` command for this Vault.
- Small fixes: the WAITING TO SEND caption ran two lines together ("reviewReleased"); the phone tab strip now fades at the edge and scrolls the chosen tab into view; page titles no longer include the menu glyph; the supply quantity box and power results used inline styles that the page's own security policy blocked (unstyled since 0.3.1).


**New**
- **FORGE** (S1): builds a verified, resumable Vault on the Windows desktop; see `forge/README.md`.
- **Cited answers from the offline library** (S2, `library.py`): kiwix-serve full-text search over the Vault's ZIMs plus `forge index` for PDFs and your own documents. Answers come from a local model and are checked sentence by sentence against their sources; when they fail, the best passages are quoted instead. Signed source links open the cited article. `blackbox_up.py` verifies and starts kiwix-serve, Ollama and the app from the Vault on Windows or the Orin.
- **ARMORY** (S3, `armory/`): 13 parametric survival parts with OrcaSlicer profiles for the Flashforge AD5M and Anycubic Kobra S1, and custom sizes rendered on demand.
- **Offline vector maps** (S4): PMTiles extracts from Forge, MapLibre map panel with waypoints and click-to-pick. Everything is served from the Vault.

S2–S4 were rebuilt from the 2026-11-25 session's recorded edits; see the commit message of `b3aacd5`.

**Thinking models in cited answers**
- The library no longer forces `think: false`. The Vault's `qwen3:4b` is a thinking-only build that ignores it and reasoned inside the answer, which then failed the citation checks. Reasoning is now left to the model and kept apart from the answer (also cut-off `<think>` blocks). The same budget settings as below apply. A reply that used its whole budget reasoning says so and quotes the passages instead.
- `blackbox_up.py` starts the Vault's Ollama with `OLLAMA_NO_CLOUD=1` and its own home folder, so it never contacts ollama.com and never touches the user's `~/.ollama`.

**Local assistant (`/api/assistant`, first fixed as 0.4.1)**
- Thinking models (Qwen3, the Vault's default) now get a real output budget: `num_predict` 2048 instead of 400, an 8192-token context and a 600 s timeout, all adjustable (`BLACKBOX_OLLAMA_NUM_PREDICT`, `_NUM_CTX`, `_TIMEOUT`, `_THINK`; see README). In 0.4.0 Qwen3 spent all 400 tokens reasoning, so every answer came back blank.
- Reasoning is kept out of the answer (Ollama's `thinking` field, or inline `<think>` blocks). A reply that ran out of budget is marked incomplete and says which setting to raise, instead of being blank.
- Reference search takes plain questions. 0.4.0 required every word ("how", "do", "I"…) to appear, so "How do I make water safe to drink?" found nothing. Stop words are now dropped, the remaining terms are OR-ed and ranked (bm25), 3+ letter terms match as prefixes, and questions up to the assistant's 500-character limit are accepted (search alone allowed 120).
- The browser shows that the model is working and blocks double submits. Timeouts report "unreachable or too slow" (also Python 3.9 `socket.timeout`).

**Windows (the 17 v0.4.0 tests that failed on Windows now pass there)**
- `offline/prepare.py`: nested asset names were all rejected on Windows (`str(Path('a/b'))` is `a\b`). Names are now checked as POSIX paths; drive-style names (`C:x`) are rejected.
- `offline/render_map.py` and `validate_map`: SQLite handles are closed before renaming or deleting (Windows locks open files).
- MBTiles are opened through `Path.as_uri()`, which is correct for Windows drive paths.
- Oversized request bodies (up to 1 MiB) are read and discarded before the 400, so clients get the error instead of a connection reset.
- The radio ownership lock works on Windows (msvcrt), so GHOSTLINK can own a Meshtastic node on a Windows desktop. Two servers still cannot share one outbox.
- Test portability: backup check without reopening an open temporary file; radio lock tests run on Windows.
- Repository `.gitattributes`: LF for everything (CRLF for `.cmd`/`.bat`), so a Windows clone no longer fails `tools/verify_integrity.py`.

Physical hardware and RF operation remain unverified.

---

See [docs/RELEASE_0.4.0.md](docs/RELEASE_0.4.0.md) for the current v0.4.0 build. The v0.3.1 notes below remain as historical audit context.

---

# BLACKBOX + GHOSTLINK v0.3.1 — reviewed software baseline

Review fixes incorporated before merge to `main`:
- Local MBTiles raster tiles now render under the browser Content Security Policy (`blob:` image sources).
- Radio crash recovery runs only at exclusive radio server startup, not during `backup`, `check` or `reindex`.
- A POSIX cross-process radio ownership lock prevents two active radio-owning servers from sharing the same outbox.
- Both local Ollama generation and the local Ollama hardware probe disable inherited HTTP proxies and outbound redirects.
- Added targeted regression tests for each review issue.

**Physical hardware and RF operation remain unverified.** This is software-ready only.

---

# BLACKBOX + GHOSTLINK v0.3.0 (prior release) — source-audited release

**Release date:** 2026-11-15 (Australia/Melbourne)  
**Release classification:** local-first software prototype with testable hardware adapters, **not field-certified**.

## What changed since v0.2.2

- **Crash-safe radio outbox:** persist uncertain send status before calling the Meshtastic serial API. Any interrupted, failed or pre-reboot queued delivery becomes manual-review only. No silent retransmission.
- **Fresh-message policy:** release requires an active serial bridge; a pending release expires after 120 seconds if not submitted. Operator must explicitly re-release if appropriate.
- **Persistent inbound deduplication:** uniqueness for sender plus packet ID in SQLite, including migration of old duplicate entries.
- **Home Assistant transport hardening:** numeric private IP or localhost only, redirects forbidden, proxies disabled, 1 MB response size cap and malformed attribute handling.
- **Private storage:** owner-only POSIX modes for SQLite databases and backups even when started outside systemd.
- **Knowledge index correctness:** deleted files disappear; unchanged documents retain original updated timestamps.
- **Safer client state:** clearing authentication actually removes browser session token; UI radio release button appears only when serial bridge reports connected; map object URLs are generation-checked.
- **Installer idempotence:** the knowledge folder no longer nests on repeat deployment.
- **ESP32 firmware:** finite HTTP connection and read timeouts; firmware remains uncompiled on target hardware.
- **Release verification:** exact per-file SHA-256 manifest and an offline integrity verification script. Release-builder excludes databases, local secrets, cache files and outdated screenshots.
- **Full source audit:** `docs/CODE_AUDIT_2026-11-15.md` and upstream references record every source asset and outstanding physical acceptance gate.

## Verification evidence

- **82 Python automated tests passed** on a clean local suite (HTTP, persistence, backup, security, migration, fake radio, map conversion and mesh integrity).
- Branch-aware test coverage: **85%** for `app.py` and `radio_bridge.py` combined. This does not measure JavaScript, firmware, CAD fit or the physical radio.
- `node --check app.js` and `python3 -m compileall` passed.
- `bash -n deploy/install_jetson.sh` passed.
- Three CAD STLs rebuilt using OpenSCAD, matched the shipped mesh volumes and dimensions, and passed trimesh watertight checks.
- Browser-based v0.3.0 test was attempted but blocked by managed Chromium `URLBlocklist: ["*"]`; previous v0.2.2 UI tests are historical evidence only, not current browser proof.
- Archive ZIP and per-file SHA-256 checks are verified after packing.

## Not verified

The Jetson remote agent was offline during this build. No Orin systemd deployment, physical LoRa send/receive, ACK, ESP32 firmware compilation/flash, live Home Assistant request, locally accelerated AI model, actual MBTiles map, measured battery power runtime or printed casing fit was performed. Never count code tests as these hardware gates.

## Security and safety boundary

Loopback-only is the default. LAN HTTP has **no TLS** and must never be exposed to an untrusted network or forwarded to the public internet. Radio serial submission never proves message delivery. Do not rely on this prototype as a substitute for emergency services, certified alarms, paper maps, verified charging/battery equipment or approved communications hardware. Australian RF operation must satisfy current ACMA rules for the actual device and antenna.
