"""Generates forge/catalog.json (the single source of truth that `forge` reads).

    python forge/make_catalog.py

Edit this file, not catalog.json, then rerun it and commit both. Pinned SHA-256 values were taken over TLS on
the dates noted in each item's pin_note.
"""
import json
from pathlib import Path
items = {}
def kiwix(i, path, name, title, cat, gb, lic, com):
    items[i] = {"kind": "kiwix", "path": path, "name": name, "title": title, "category": cat,
                "approx_gb": gb, "licence": lic, "commercial": com}
def ollama(i, model, tag, title, gb, lic, com, note=None):
    items[i] = {"kind": "ollama", "model": model, "tag": tag, "title": title, "category": "ai",
                "approx_gb": gb, "licence": lic, "commercial": com}
    if note: items[i]["note"] = note
def http(i, url, dest, title, cat, gb, lic, com, version, **integ):
    items[i] = {"kind": "http", "url": url, "dest": dest, "title": title, "category": cat, "approx_gb": gb,
                "licence": lic, "commercial": com, "version": version, **integ}
BYSA = "CC BY-SA 4.0 (attribution + share-alike)"
MIXED = "Mixed: each document keeps its original licence (see ZIM metadata)"
USGOV = "US Government work, mostly public domain (check individual distribution statements)"
GUT = "Public domain in the USA + Project Gutenberg licence/trademark terms"
# --- survival core
kiwix("zimgit-post-disaster", "other", "zimgit-post-disaster_en", "Post-disaster resource library", "survival", 0.615, MIXED, "check")
kiwix("zimgit-water", "other", "zimgit-water_en", "Water: sourcing, treatment, sanitation", "survival", 0.02, MIXED, "check")
kiwix("zimgit-knots", "other", "zimgit-knots_en", "Knots", "survival", 0.027, MIXED, "check")
kiwix("zimgit-medicine", "other", "zimgit-medicine_en", "Medicine field library", "medical", 0.067, MIXED, "check")
kiwix("zimgit-food-preparation", "other", "zimgit-food-preparation_en", "Food preparation and preservation", "survival", 0.093, MIXED, "check")
kiwix("appropedia", "other", "appropedia_en_all_maxi", "Appropedia: appropriate technology and sustainability", "survival", 0.555, BYSA, "yes")
kiwix("cd3wd", "zimit", "cd3wdproject.org_en_all", "CD3WD: collected documents on development and appropriate tech", "survival", 0.546, MIXED, "check")
kiwix("ready-gov", "zimit", "ready.gov_en_all", "Ready.gov emergency preparedness", "survival", 1.9, USGOV, "check")
kiwix("energypedia", "other", "energypedia_en_all_maxi", "Energypedia: off-grid energy, solar, biogas", "survival", 0.763, BYSA, "yes")
kiwix("gardenology", "other", "gardenology.org_en_all", "Gardenology plant encyclopedia", "survival", 0.107, "Check site licence", "check")
kiwix("armypubs", "zimit", "armypubs_en_all", "US Army publications (field manuals incl. survival, first aid)", "survival", 7.7, USGOV, "check")
kiwix("trueprepper", "other", "trueprepper.com_en_all", "TruePrepper preparedness articles", "survival", 1.3, "Copyrighted website mirror: personal reference only", "no")
kiwix("survivorlibrary", "zimit", "survivorlibrary.com_en_all", "Survivor Library: pre-industrial technology books", "survival", 205, "Mostly public-domain scans; check per document", "check")
# --- medical
kiwix("wikipedia-medicine", "wikipedia", "wikipedia_en_medicine_maxi", "Wikipedia: medicine (with images)", "medical", 1.7, BYSA, "yes")
kiwix("mdwiki", "other", "mdwiki_en_all_maxi", "WikiProjectMed medical encyclopedia", "medical", 2.1, BYSA, "yes")
kiwix("medlineplus", "zimit", "medlineplus.gov_en_all", "MedlinePlus (US NLM)", "medical", 1.8, "US Government site containing licensed third-party content", "no")
kiwix("cdc-travel", "zimit", "wwwnc.cdc.gov_en_all", "CDC travel health and disease notes", "medical", 0.17, USGOV, "check")
kiwix("nhs-medicines", "zimit", "nhs.uk_en_medicines", "NHS medicines A-Z", "medical", 0.016, "UK Open Government Licence (check)", "check")
kiwix("irp-military-medicine", "zimit", "irp.fas.org_en_military-medicine", "Military medicine manuals (FAS IRP)", "medical", 0.062, USGOV, "check")
kiwix("librepathology", "other", "librepathology_en_all_maxi", "Libre Pathology", "medical", 0.091, "Check site licence", "check")
kiwix("libretexts-med", "libretexts", "libretexts.org_en_med", "LibreTexts medicine", "medical", 1.1, "Mostly CC BY-NC-SA", "no")
# --- knowledge
kiwix("wikipedia-en-100", "wikipedia", "wikipedia_en_100", "Wikipedia: 100 popular articles (tiny, test)", "test", 0.3, BYSA, "yes")
kiwix("wikipedia-top", "wikipedia", "wikipedia_en_top_maxi", "Wikipedia: top articles with images", "knowledge", 6.5, BYSA, "yes")
kiwix("wikipedia-nopic", "wikipedia", "wikipedia_en_all_nopic", "Wikipedia: every article, no images", "knowledge", 49, BYSA, "yes")
kiwix("wikipedia-maxi", "wikipedia", "wikipedia_en_all_maxi", "Wikipedia: every article with images", "knowledge", 119, BYSA, "yes")
kiwix("wikibooks", "wikibooks", "wikibooks_en_all_maxi", "Wikibooks: open textbooks and manuals", "knowledge", 4.4, BYSA, "yes")
kiwix("wikivoyage", "wikivoyage", "wikivoyage_en_all_maxi", "Wikivoyage travel guide", "knowledge", 1.0, BYSA, "yes")
kiwix("wiktionary", "wiktionary", "wiktionary_en_all_nopic", "Wiktionary dictionary", "knowledge", 14, BYSA, "yes")
kiwix("wikiversity", "wikiversity", "wikiversity_en_all_maxi", "Wikiversity learning resources", "education", 2.0, BYSA, "yes")
kiwix("wikispecies", "other", "wikispecies_en_all_maxi", "Wikispecies taxonomy", "knowledge", 3.3, BYSA, "yes")
kiwix("worldfactbook", "other", "theworldfactbook_en_all", "CIA World Factbook", "reference", 0.388, USGOV, "yes")
kiwix("osm-wiki", "other", "openstreetmap-wiki_en_all_nopic", "OpenStreetMap wiki (map editing and tagging)", "reference", 0.509, BYSA, "yes")
# --- technical / repair
kiwix("ifixit", "ifixit", "ifixit_en_all", "iFixit repair guides", "technical", 3.3, "CC BY-NC-SA 3.0", "no")
for site, gb, title in [("outdoors", 0.135, "Great Outdoors"), ("ham", 0.074, "Amateur Radio"), ("mechanics", 0.326, "Motor Vehicle Maintenance & Repair"),
                        ("diy", 1.9, "Home Improvement"), ("electronics", 4.0, "Electrical Engineering"), ("3dprinting", 0.115, "3D Printing"),
                        ("gardening", 0.89, "Gardening & Landscaping"), ("cooking", 0.227, "Seasoned Advice (cooking)"), ("homebrew", 0.036, "Homebrewing"),
                        ("engineering", 0.247, "Engineering"), ("raspberrypi", 0.285, "Raspberry Pi"), ("arduino", 0.248, "Arduino"),
                        ("woodworking", 0.102, "Woodworking"), ("sustainability", 0.026, "Sustainable Living"), ("bicycles", 0.476, "Bicycles"),
                        ("chemistry", 0.401, "Chemistry"), ("biology", 0.405, "Biology"), ("physics", 1.7, "Physics"),
                        ("earthscience", 0.127, "Earth Science"), ("medicalsciences", 0.058, "Medical Sciences"), ("security", 0.419, "Information Security"),
                        ("pets", 0.083, "Pets"), ("parenting", 0.057, "Parenting")]:
    cat = "medical" if site == "medicalsciences" else "technical"
    kiwix(f"se-{site}", "stack_exchange", f"{site}.stackexchange.com_en_all", f"Stack Exchange: {title}", cat, gb, BYSA, "yes")
kiwix("se-unix", "stack_exchange", "unix.stackexchange.com_en_all", "Stack Exchange: Unix & Linux", "technical", 1.2, BYSA, "yes")
kiwix("openwrt", "zimit", "openwrt.org_en_all", "OpenWrt router documentation", "technical", 0.496, BYSA, "yes")
kiwix("mdn", "zimit", "developer.mozilla.org_en_all", "MDN web docs", "technical", 0.56, BYSA, "yes")
kiwix("archwiki", "other", "archlinux_en_all_maxi", "ArchWiki Linux reference", "technical", 0.037, "GNU FDL 1.3", "yes")
kiwix("python-docs", "zimit", "docs.python.org_en_all", "Python documentation", "technical", 3.6, "PSF documentation licence", "yes")
kiwix("opsec-bible", "zimit", "privacydefence.org_en_opsecbible", "OPSEC Bible (privacy and anonymity)", "technical", 0.166, "Check site licence", "check")
# --- education
kiwix("phet", "phet", "phet_en_all", "PhET interactive science simulations", "education", 0.11, "CC BY 4.0", "yes")
for sub, gb, title in [("chem", 2.0, "chemistry"), ("eng", 0.647, "engineering"), ("bio", 2.1, "biology"), ("phys", 0.534, "physics")]:
    kiwix(f"libretexts-{sub}", "libretexts", f"libretexts.org_en_{sub}", f"LibreTexts {title}", "education", gb, "Mostly CC BY-NC-SA", "no")
for code, gb, title in [("s", 4.2, "agriculture"), ("t", 12, "technology"), ("r", 1.9, "medicine"), ("q", 17, "science"),
                        ("u", 1.2, "military science"), ("v", 1.3, "naval science and navigation")]:
    kiwix(f"gutenberg-{code}", "gutenberg", f"gutenberg_en_lcc-{code}", f"Project Gutenberg: {title} (LCC {code.upper()})",
          "medical" if code == "r" else "education", gb, GUT, "yes")
kiwix("khanacademy", "other", "khanacademy_en_all", "Khan Academy (2023 snapshot)", "education", 168, "CC BY-NC-SA 3.0", "no")
# --- AI (Ollama native store)
ollama("ai-qwen3-4b-instruct", "qwen3", "4b-instruct-2507-q4_K_M",
       "Qwen3 4B Instruct 2507 (default answer model: answers straight away, no thinking phase)", 2.5, "Apache-2.0", "yes")
ollama("ai-qwen3-4b", "qwen3", "4b", "Qwen3 4B thinking (reasons before answering: better on hard questions, much slower)",
       2.5, "Apache-2.0", "yes")
ollama("ai-nomic-embed", "nomic-embed-text", "latest", "nomic-embed-text embeddings (document search)", 0.27, "Apache-2.0", "yes")
ollama("ai-qwen3-1.7b", "qwen3", "1.7b", "Qwen3 1.7B (fast fallback)", 1.36, "Apache-2.0", "yes")
ollama("ai-qwen3-8b", "qwen3", "8b", "Qwen3 8B (desktop, or Orin on demand)", 5.2, "Apache-2.0", "yes")
ollama("ai-qwen3.5-4b", "qwen3.5", "4b", "Qwen3.5 4B with vision", 3.3, "Check model card", "check")
ollama("ai-gemma4-e4b", "gemma4", "e4b", "Gemma 4 E4B (vision; 6.6 GB, desktop recommended)", 6.6, "Gemma terms (check model card)", "check")
ollama("ai-all-minilm", "all-minilm", "22m", "all-MiniLM 22M embeddings (tiny, test)", 0.046, "Apache-2.0", "yes")
ollama("ai-smollm2-135m", "smollm2", "135m", "SmolLM2 135M (tiny, test)", 0.27, "Apache-2.0", "yes")
items["gguf-qwen2.5-1.5b"] = {"kind": "huggingface", "repo": "Qwen/Qwen2.5-1.5B-Instruct-GGUF", "file": "qwen2.5-1.5b-instruct-q4_k_m.gguf",
    "title": "Qwen2.5 1.5B GGUF (v0.4.0 activate.py / llama.cpp)", "category": "ai", "approx_gb": 1.1, "licence": "Apache-2.0", "commercial": "yes"}
items["gguf-smollm2-135m"] = {"kind": "huggingface", "repo": "bartowski/SmolLM2-135M-Instruct-GGUF", "file": "SmolLM2-135M-Instruct-Q2_K.gguf",
    "title": "SmolLM2 135M GGUF (tiny, test)", "category": "test", "approx_gb": 0.088, "licence": "Apache-2.0", "commercial": "yes"}
# --- runtimes
OL = "https://github.com/ollama/ollama/releases/download/v0.40.17/"
for i, asset, dest, title, gb in [("rt-ollama-arm64", "ollama-linux-arm64.tar.zst", "runtimes/linux-arm64/ollama-linux-arm64-v0.40.17.tar.zst", "Ollama 0.40.17 base for ARM64 (the Orin needs this AND the JetPack 6 overlay)", 1.6),
                                  ("rt-ollama-jetpack6", "ollama-linux-arm64-jetpack6.tar.zst", "runtimes/linux-arm64-jetpack6/ollama-linux-arm64-jetpack6-v0.40.17.tar.zst", "Ollama 0.40.17 JetPack 6 CUDA overlay (extract after rt-ollama-arm64)", 0.28),
                                  ("rt-ollama-windows", "ollama-windows-amd64.zip", "runtimes/windows-amd64/ollama-windows-amd64-v0.40.17.zip", "Ollama 0.40.17 for Windows (portable zip)", 1.6),
                                  ("rt-ollama-linux-amd64", "ollama-linux-amd64.tar.zst", "runtimes/linux-amd64/ollama-linux-amd64-v0.40.17.tar.zst", "Ollama 0.40.17 for x86-64 Linux", 1.55)]:
    http(i, OL + asset, dest, title, "runtime", gb, "MIT", "yes", "v0.40.17", sha256_list_url=OL + "sha256sum.txt", sha256_list_name="./" + asset)
KT = "https://download.kiwix.org/release/kiwix-tools/"
PIN = "Pinned 2026-11-24 from download.kiwix.org over TLS; Kiwix publishes no checksum for tool releases"
for i, asset, dest, sha, size, title in [
    ("rt-kiwix-aarch64", "kiwix-tools_linux-aarch64-3.8.2.tar.gz", "runtimes/linux-arm64/kiwix-tools_linux-aarch64-3.8.2.tar.gz", "a9898fc5363437327350db669bbc03dcc7ecfd498dae727d7184bebe77019514", 20507463, "kiwix-serve 3.8.2 for the Orin (ARM64)"),
    ("rt-kiwix-windows", "kiwix-tools_win-x86_64-3.8.1.zip", "runtimes/windows-amd64/kiwix-tools_win-x86_64-3.8.1.zip", "fcd01ed2b93e9a68632c7863c83b9f66bf64406a66357be1df7b8b75596f3e45", 18301924, "kiwix-serve 3.8.1 for Windows"),
    ("rt-kiwix-linux-x86_64", "kiwix-tools_linux-x86_64-3.8.2.tar.gz", "runtimes/linux-amd64/kiwix-tools_linux-x86_64-3.8.2.tar.gz", "b0ae98dd344aa0469a15ab42feff6d5aafb79541a82fb4e2647c74b073123815", 21661067, "kiwix-serve 3.8.2 for x86-64 Linux")]:
    http(i, KT + asset, dest, title, "runtime", round(size / 1e9, 3), "GPL-3.0-or-later", "yes", asset.rsplit("-", 1)[1].split(".t")[0].split(".z")[0], sha256=sha, size=size, pin_note=PIN)
# --- offline vector maps: regions cut out of the Protomaps daily planet build with go-pmtiles
def pmtiles(i, bbox, maxzoom, dest, title, gb, minzoom=0):
    items[i] = {"kind": "pmtiles", "bbox": bbox, "maxzoom": maxzoom, "minzoom": minzoom, "dest": dest, "title": title,
                "category": "maps", "approx_gb": gb, "commercial": "yes",
                "licence": "ODbL 1.0 (c) OpenStreetMap contributors; Natural Earth (public domain); Protomaps basemap schema (BSD-3-Clause)"}
pmtiles("map-world-z6", [-180, -85, 180, 85], 6, "maps/world-z6.pmtiles", "World overview map (zoom 0-6)", 0.045)
pmtiles("map-australia-z10", [112.9, -43.7, 153.7, -10.6], 10, "maps/australia-z10.pmtiles", "Australia map to town level (zoom 0-10)", 0.055)
pmtiles("map-victoria-z15", [140.95, -39.2, 150.0, -33.98], 15, "maps/victoria-z15.pmtiles", "Victoria street map with buildings and paths (zoom 0-15)", 0.53)
pmtiles("map-bendigo-test", [144.20, -36.82, 144.36, -36.70], 14, "maps/bendigo-test.pmtiles", "Bendigo test map (zoom 0-14, ~2 MB)", 0.002)
PM = "https://github.com/protomaps/go-pmtiles/releases/download/v1.31.2/"
PMPIN = "Pinned 2026-11-25 from GitHub over TLS; go-pmtiles publishes no checksum file for v1.31.2"
for i, asset, dest, sha, size, title in [
    ("rt-pmtiles-windows", "go-pmtiles_1.31.2_Windows_x86_64.zip", "runtimes/windows-amd64/go-pmtiles_1.31.2_Windows_x86_64.zip", "a658baa4d7e55020aef6ca17bd9ff9faa1582671266b36f58c52db0ac8e785a1", 17842310, "go-pmtiles 1.31.2 for Windows (map extracts)"),
    ("rt-pmtiles-linux-x86_64", "go-pmtiles_1.31.2_Linux_x86_64.tar.gz", "runtimes/linux-amd64/go-pmtiles_1.31.2_Linux_x86_64.tar.gz", "3ed7dbf4ec2e6dfe5e25b6f70d1ffc932729f93c86db353bf514dd71010a312f", 17444324, "go-pmtiles 1.31.2 for x86-64 Linux"),
    ("rt-pmtiles-arm64", "go-pmtiles_1.31.2_Linux_arm64.tar.gz", "runtimes/linux-arm64/go-pmtiles_1.31.2_Linux_arm64.tar.gz", "f8bd47e7ea866863489cad588fbaf2f31f42e5821f7a03f009b3769f05801cb1", 15779781, "go-pmtiles 1.31.2 for the Orin (ARM64)")]:
    http(i, PM + asset, dest, title, "runtime", round(size / 1e9, 3), "BSD-3-Clause", "yes", "1.31.2", sha256=sha, size=size, pin_note=PMPIN)
# --- the Receiver page: RTL-SDR tools for Windows (on the Orin they come from apt: rtl-sdr, rtl-433)
OSMO = "https://ftp.osmocom.org/binaries/windows/rtl-sdr/"
http("rt-rtlsdr-windows", OSMO + "rtl-sdr-64bit-20261018.zip", "runtimes/windows-amd64/rtl-sdr-64bit-20261018.zip",
     "RTL-SDR tools for Windows: rtl_fm, rtl_power, rtl_adsb, rtl_test (Osmocom weekly build 2026-10-18; drives the RTL-SDR Blog V3 and V4)",
     "runtime", 0.0004, "GPL-2.0-or-later (Osmocom rtl-sdr); LGPL-2.1-or-later (libusb)", "yes", "20261018",
     sha256="e83ef0dfca15ef1789d8909526582dd591a212b3a3bcf045ca1253a0e737ed30", size=393478,
     pin_note="Pinned 2026-11-30 from ftp.osmocom.org over TLS; Osmocom publishes no checksum file. Weekly builds are "
              "pruned eventually: when this one goes, pin a newer rtl-sdr-64bit-YYYYMMDD.zip")
R433 = "https://github.com/merbanan/rtl_433/releases/download/25.12/"
http("rt-rtl433-windows", R433 + "rtl_433-win-x64-25.12.zip", "runtimes/windows-amd64/rtl_433-win-x64-25.12.zip",
     "rtl_433 25.12 for Windows (decodes 433 MHz weather stations and sensors)", "runtime", 0.002, "GPL-2.0-or-later", "yes", "25.12",
     sha256="ed42651d2a2a94f6419f7675955bd65449d8247e27822c65c363595b715b7de6", size=1806689,
     pin_note="SHA-256 is GitHub's own release-asset digest, read from api.github.com over TLS on 2026-11-30")
# --- raw OpenStreetMap data (for your own routing/rendering tools)
GF = "https://download.geofabrik.de/australia-oceania/"
http("maps-victoria-osm", GF + "australia/victoria-latest.osm.pbf", "maps/osm/victoria-latest.osm.pbf", "OpenStreetMap Victoria extract (source for offline maps)", "maps", 0.3,
     "ODbL 1.0 (c) OpenStreetMap contributors", "yes", "latest", md5_url=GF + "australia/victoria-latest.osm.pbf.md5")
http("maps-australia-osm", GF + "australia-latest.osm.pbf", "maps/osm/australia-latest.osm.pbf", "OpenStreetMap Australia extract", "maps", 0.9,
     "ODbL 1.0 (c) OpenStreetMap contributors", "yes", "latest", md5_url=GF + "australia-latest.osm.pbf.md5")
profiles = {
 "test": {"title": "Tiny proof set (~0.8 GB): two small ZIMs, two models, a 2 MB map, kiwix-serve and go-pmtiles", "items": [
   "zimgit-water", "wikipedia-en-100", "ai-all-minilm", "ai-smollm2-135m", "gguf-smollm2-135m", "rt-kiwix-linux-x86_64", "rt-kiwix-windows",
   "map-bendigo-test", "rt-pmtiles-linux-x86_64", "rt-pmtiles-windows"]},
 "lab-linux": {"title": "x86-64 Linux runtimes for testing a Vault on a Linux PC", "items": ["rt-ollama-linux-amd64", "rt-kiwix-linux-x86_64", "rt-pmtiles-linux-x86_64"]},
 "scout": {"title": "Grab-and-go survival core (~25 GB): survival + medical libraries, repair, Qwen3 4B Instruct, runtimes for Orin and Windows", "items": [
   "zimgit-post-disaster", "zimgit-water", "zimgit-knots", "zimgit-medicine", "zimgit-food-preparation", "appropedia", "cd3wd", "ready-gov",
   "wikipedia-medicine", "mdwiki", "wikipedia-top", "ifixit", "se-outdoors", "se-ham", "se-mechanics", "worldfactbook",
   "ai-qwen3-4b-instruct", "ai-nomic-embed", "rt-ollama-arm64", "rt-ollama-jetpack6", "rt-ollama-windows", "rt-kiwix-aarch64", "rt-kiwix-windows",
   "rt-pmtiles-windows", "rt-pmtiles-arm64", "map-world-z6", "map-australia-z10", "map-victoria-z15",
   "rt-rtlsdr-windows", "rt-rtl433-windows"]},
 "field": {"title": "Full field library (~140 GB, includes scout): all of Wikipedia (text), manuals, Stack Exchange, Gutenberg agriculture/tech/medicine, extra models", "extends": ["scout"], "items": [
   "wikipedia-nopic", "wikibooks", "wikivoyage", "energypedia", "gardenology", "armypubs", "irp-military-medicine", "medlineplus", "cdc-travel",
   "nhs-medicines", "librepathology", "libretexts-med", "se-diy", "se-electronics", "se-3dprinting", "se-gardening", "se-cooking", "se-homebrew",
   "se-engineering", "se-raspberrypi", "se-arduino", "se-woodworking", "se-sustainability", "se-bicycles", "se-chemistry", "se-biology",
   "se-physics", "se-earthscience", "se-medicalsciences", "se-security", "se-pets", "se-parenting", "osm-wiki", "openwrt", "mdn", "archwiki",
   "opsec-bible", "phet", "libretexts-chem", "libretexts-eng", "libretexts-bio", "libretexts-phys", "gutenberg-s", "gutenberg-t", "gutenberg-r",
   "trueprepper", "ai-qwen3-4b", "ai-qwen3-1.7b", "ai-qwen3-8b", "gguf-qwen2.5-1.5b", "maps-victoria-osm"]},
 "maximum": {"title": "Everything (~690 GB, needs a 1 TB drive): Wikipedia with images, Survivor Library, Khan Academy, vision models", "extends": ["field"], "items": [
   "wikipedia-maxi", "survivorlibrary", "wiktionary", "wikiversity", "wikispecies", "gutenberg-q", "gutenberg-u", "gutenberg-v", "khanacademy",
   "python-docs", "se-unix", "ai-qwen3.5-4b", "ai-gemma4-e4b", "maps-australia-osm"]},
}
out = {"schema": 2, "description": "BLACKBOX Forge catalogue. Sizes are approximate; 'forge plan' resolves exact files, sizes and checksums live.",
       "items": dict(sorted(items.items())), "profiles": profiles}
(Path(__file__).resolve().parent / "catalog.json").write_text(json.dumps(out, indent=2) + "\n")
print(len(items), "items")
