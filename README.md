<div align="center">

# Bambu Studio Plate Bridge

**Copy and paste entire build plates between two Bambu Studio windows — in two clicks.**

[![Windows 10/11](https://img.shields.io/badge/Windows-10%20%2F%2011%20(64--bit)-0078D6?logo=windows&logoColor=white)](https://github.com/icelanderus/bambu-studio-plate-bridge/releases)
[![Bambu Studio](https://img.shields.io/badge/Bambu%20Studio-Compatible-00AE42)](https://bambulab.com/en/download/studio)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Release](https://img.shields.io/github/v/release/icelanderus/bambu-studio-plate-bridge?color=00AE42)](https://github.com/icelanderus/bambu-studio-plate-bridge/releases)

[Download Latest Release](https://github.com/icelanderus/bambu-studio-plate-bridge/releases/latest) · [MakerWorld (@LLiyaTsiprio)](https://makerworld.com/en/@LLiyaTsiprio) · [LinkedIn (Ilya Tsuprun)](https://www.linkedin.com/in/ilya-tsuprun/)

<br/>

![Bambu Studio Plate Bridge Demo](assets/demo.gif)

### Multi-Plate → Multi-Plate (Visual Thumbnail Picker)

![Bambu Studio Plate Bridge Multi-Plate Picker Demo](assets/demo-multiplate.gif)

</div>

---

## Why This Exists

Bambu Studio lets you copy individual objects between windows (`Ctrl+C` / `Ctrl+V`), which often loses plate layout, exact bed positions, modifiers, multi-part assemblies, or plate-level metadata.

**Bambu Studio Plate Bridge** adds a sleek, lightweight floating toolbar (`Copy Plate | Paste Plate | Clear`) right over the active Bambu Studio window so you can copy an **entire build plate** from Window 1 and paste it straight into Window 2 — preserving **100% of your objects, coordinates, multi-color painting, modifiers, assemblies, and plate settings**.

---

## Features

- **True 100% plate cloning** — Preserves 3D meshes, transforms/coordinates, multi-color painting (`paint_color`), modifiers, negative parts, assemblies, **outer brim & differing global print overrides** (brim, supports, infill, walls, speeds) without altering the target's other plates.
- **Painted brim ears, variable layer height & custom G-code** — Remaps object ordinals cleanly across `Metadata/brim_ear_points.txt` (with automatic v0 → v1 format upgrade), `Metadata/layer_heights_profile.txt`, and `Metadata/custom_gcode_per_layer.xml`.
- **Automatic filament & material cloning** — Copies missing filaments, colors, and materials (e.g. **TPU**, PETG, custom PLA colors) into the target project's `project_settings.config`, resizing flush matrices and remapping object/part extruder slots automatically.
- **Up to 50× faster on heavy `.3mf` files + live loading bar** — Uses zero-recompression raw ZIP entry copying (merging into a 106 MB 15-plate project takes ~0.4 seconds!) paired with an animated green progress bar, live elapsed timer, and large-file indicator right under the floating toolbar.
- **Instant in-place refresh (`Ctrl+O`)** — Reloads the updated `.3mf` directly inside Window 2 without closing Bambu Studio, without a splash screen, and without spawning extra windows.
- **Works with saved `.3mf` AND unsaved `* Untitled` windows** — Even if Window 2 was opened from a raw `.stl` and hasn't been saved as `.3mf` yet, Bambu Studio Plate Bridge automatically saves it to a temporary `.3mf`, merges the copied plate cleanly, and refreshes Window 2 in place.
- **Visual multi-plate picker** — When copying from a project with multiple plates, a visual thumbnail picker lets you choose exactly which plate to copy.
- **Accurate Bambu `N × N` grid placement** — Automatically computes Bambu Studio's dynamic plate grid (`ceil(sqrt(plates))`) and re-aligns coordinates when crossing grid boundaries (e.g., 4 → 5 plates).
- **Zero mesh/ID collisions** — Remaps all object IDs, sub-model mesh IDs, UUIDs, and `.rels` links globally across `3D/Objects/*.model` so distinct models never overwrite each other.
- **Built-in `Clear` button** — Wipe the copied plate clipboard and thumbnail cache right from the floating bar (or tray menu).
- **Smart elevation handling** — Automatically detects if Bambu Studio is running as Administrator and offers a 1-click elevated restart so Windows UIPI never silently blocks it.
- **Automatic backups** — Saves a timestamped `.bak` copy of the target `.3mf` before every paste (`Tray Icon → Open Backups Folder`).
- **100% portable & open source** — No installer, no registry edits, zero third-party Python packages. Full source code included (`BambuStudioPlateBridge.cs` + `plate_engine.py`).

---

## Quick Start

### Requirements

- **Windows 10 / 11** (64-bit)
- **Bambu Studio**
- **Python 3** installed and available as `python` in `PATH` *(uses Python standard library only — no `pip install` needed)*

### Install & Run (30 seconds)

1. Download **`BambuStudioPlateBridge_v2.1.zip`** from the [Latest Release](https://github.com/icelanderus/bambu-studio-plate-bridge/releases/latest) and unzip it into any folder.
2. Double-click **`BambuStudioPlateBridge.exe`**.
   > **Note on Windows SmartScreen:** Because this is an unsigned open-source community tool, Windows may show a SmartScreen prompt on first launch. Click **More info → Run anyway**, or inspect the source code and run `build.bat` to compile `BambuStudioPlateBridge.exe` yourself.
3. Open two **Bambu Studio** windows:
   - In **Window 1**, click **`Copy Plate`** *(pick a plate if the project has multiple)*.
   - Switch to **Window 2** and click **`Paste Plate`**.
   - Done! Window 2 refreshes in place with your newly pasted plate.

*(Drag the toolbar by the `⋮⋮` handle to reposition it anywhere over Bambu Studio.)*

---

## How It Works

Bambu Studio Plate Bridge combines two lightweight components:

| Component | Role |
|---|---|
| **`BambuStudioPlateBridge.exe`** *(C# / WPF)* | Floats a dark-mode toolbar over the active Bambu Studio window, resolves the open `.3mf` path via Bambu Studio's per-PID temp workspace (`%TEMP%\bamboo_model\...\origin.txt`), command line, and `BambuStudio.conf`, auto-saves dirty or `* Untitled` projects, invokes the merger, and refreshes the target window in place via `Ctrl+O`. |
| **`plate_engine.py`** *(Python 3 stdlib)* | Surgically inspects, extracts, and merges `.3mf` archives — normalizing plate origins, remapping global object/sub-model IDs and UUIDs across `3D/Objects/*.model`, updating `3D/3dmodel.model`, `3D/_rels/3dmodel.model.rels`, `Metadata/model_settings.config`, and plate thumbnails atomically after backing up the target file. |

---

## System Tray Menu

Right-click the Bambu Studio Plate Bridge icon in the Windows system tray to:

- **Clear Plate Clipboard** — Clear the copied plate and thumbnail cache
- **Open Backups Folder** — Open `%TEMP%\BambuPlateBridge\backups`
- **Restart as Administrator** — Shown automatically if needed when Bambu Studio runs elevated
- **About** — Open `About.txt`
- **Exit Bambu Studio Plate Bridge** — Close the app

---

## Building from Source

No Visual Studio required — Windows already ships with the .NET Framework C# compiler (`csc.exe`). Just double-click **`build.bat`** to compile `BambuStudioPlateBridge.exe` from `BambuStudioPlateBridge.cs`.

---

## FAQ

- **Will it overwrite my target `.3mf` without a backup?**
  No — before every paste, a timestamped backup is saved to `%TEMP%\BambuPlateBridge\backups` (accessible via **Tray → Open Backups Folder**).
- **Why did it ask to restart as Administrator?**
  If Bambu Studio was launched as Administrator (common right after an update), Windows UIPI blocks normal-privilege apps from sending `Ctrl+S` / `Ctrl+O`. Clicking **Yes** elevates Bambu Studio Plate Bridge to match.
- **Does it work with OrcaSlicer?**
  Currently it tracks `bambu-studio.exe`, though the `.3mf` engine (`plate_engine.py`) uses standard Bambu/Orca 3MF structure — PRs adding OrcaSlicer support are very welcome!

---

## Credits

Created, designed, and tested by **Ilya Tsuprun** using AI coding tools.

- **MakerWorld**: [https://makerworld.com/en/@LLiyaTsiprio](https://makerworld.com/en/@LLiyaTsiprio)
- **LinkedIn**: [https://www.linkedin.com/in/ilya-tsuprun/](https://www.linkedin.com/in/ilya-tsuprun/)
- **License**: [MIT](LICENSE)

> *Disclaimer: This is an independent, unofficial community tool and is not affiliated with, endorsed by, or sponsored by Bambu Lab. "Bambu Studio" is a trademark of Bambu Lab.*
