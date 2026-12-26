# Shizuri Driver Updater — releases

Finished builds of Shizuri Driver Updater. The app checks this repository's latest release for updates
and installs them with one click (each download is verified against the SHA-256 in `latest.json`).

Source code is private.

## Data files

- `knowledge.json` — Shizuri's driver database. **Copyright (c) 2026 Shizuri Software. All rights reserved.**
  It is proprietary and provided solely for use by Shizuri Driver Updater; copying, redistributing or
  reusing it, in whole or in part, without written permission is prohibited.
- `msblock.json` — a reformatted copy of Microsoft's public recommended driver block rules
  (https://aka.ms/VulnerableDriverBlockList), refreshed daily. That data belongs to Microsoft.

- `baddrivers.json` — known-bad driver versions (Plus blocklist). Curated; each entry needs a public source.

## Gaming setup check

Shizuri checks settings that quietly cost gaming performance and that Windows never mentions:

- **Refresh rate** — a monitor running below the highest rate it supports at the current resolution (e.g. a 144 Hz monitor left at 60 Hz).
- **Monitor on the motherboard** — a screen plugged into the processor's built-in graphics on a desktop with a graphics card.
- **PCIe lanes** — a graphics card connected with fewer lanes than it supports.
- **Resizable BAR** (NVIDIA) — off in the BIOS.
- **RAM speed** — memory running below the speed printed on the kit because XMP/EXPO is off.
- **Power plan** — Power saver, or "Best power efficiency" on a desktop.
- **Game Mode** and **hardware-accelerated GPU scheduling**.

Findings are free and don't affect the health score. Fixes Windows can make itself (refresh rate, power plan, Game Mode, GPU scheduling) are one click in Shizuri Plus and can be undone in History. BIOS settings get step-by-step guidance.

## Game runtimes and launch errors

Shizuri flags a game runtime only when there's evidence it's needed: Windows recorded a game failing to start because one of its files was missing (e.g. "MSVCP140.dll was not found"), or an installed Steam game ships that runtime and it isn't installed. Visual C++ 2015–2022 is always checked, since nearly every current game needs it.

Covered: Visual C++ 2005–2022, the DirectX End-User Runtime (June 2010 files), XNA 4.0, legacy PhysX and OpenAL. Installs use winget with the official Microsoft or NVIDIA packages, which winget verifies by hash. Shizuri never offers Flash, Silverlight or Java browser plugins.
