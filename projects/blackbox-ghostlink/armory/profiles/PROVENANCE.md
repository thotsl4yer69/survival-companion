# Printer profiles

Flattened copies of OrcaSlicer system presets (each `inherits` chain merged into one file) for the owner's two printers, 0.4 mm nozzle, 0.20 mm standard process, PLA and PETG. Vendoring them means any installed OrcaSlicer 2.x slices with identical settings, on Windows or Linux.

- Source: https://github.com/OrcaSlicer/OrcaSlicer tag `v2.5.2`, commit `f92a7c065c5718b8ef1baac1cd704df2911238f4` (2026-11-21), `resources/profiles/Flashforge` and `resources/profiles/Anycubic`.
- Licence: AGPL-3.0, as part of OrcaSlicer. These files are configuration data from that project; keep this note with them.
- Regenerate: `git clone --depth 1 -b v2.5.2 https://github.com/OrcaSlicer/OrcaSlicer` then `python armory/build.py profiles --orca-src OrcaSlicer`.
- Verified: OrcaSlicer 2.5.2 CLI sliced test parts with these files for both printers; the G-code reports `printer_model = Flashforge Adventurer 5M` and `printer_model = Anycubic Kobra S1`.
