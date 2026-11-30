# Fubuki Driver Updater — releases

Finished builds of Fubuki Driver Updater. The app checks this repository's latest release for updates
and installs them with one click (each download is verified against the SHA-256 in `latest.json`).

Source code is private.

## Data files

- `knowledge.json` — Fubuki's driver database. **Copyright (c) 2026 Fubuki Works. All rights reserved.**
  It is proprietary and provided solely for use by Fubuki Driver Updater; copying, redistributing or
  reusing it, in whole or in part, without written permission is prohibited.
- `msblock.json` — a reformatted copy of Microsoft's public recommended driver block rules
  (https://aka.ms/VulnerableDriverBlockList), refreshed daily. That data belongs to Microsoft.

- `baddrivers.json` — known-bad driver versions (Plus blocklist). Curated; each entry needs a public source.
