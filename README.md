# elegoo-satellite-mcp

A lightweight, local **Model Context Protocol (MCP)** server for **ELEGOO SatelLite** resin 3D printing workflows on Windows.

Instead of slow, fragile screenshot-and-mouse-click loops, `elegoo-satellite-mcp` connects directly to **ELEGOO SatelLite's** native Qt 5 Windows UI Automation (UIA) tree for fast structured JSON telemetry and macro preparation workflows—paired with optional [**UVtools**](https://github.com/sn4k3/UVtools) (`UVtoolsCmd`) CLI tools for sub-second `.goo` / `.ctb` header inspection, per-layer island/suction-cup detection, repair, and exposure patching.

---

## Highlights

- **Fast Structured State (`<250 ms`):** Read active printer, resin profile, build volume, loaded parts (`Platform # 1` vs `Outside`), resin volume (`ml`), weight (`g`), layer count, print time, cost, and cavity check results as clean JSON.
- **Macro Plate-Prep Automation:** Import `.stl`/`.3mf`/`.obj`/`.step` models, switch printer/resin profiles, run built-in **Auto Bottom-Plane Orientation** and **2D Nesting Arrange**, apply **EVO / Tree / custom `.satsup` Auto-Supports**, run **Cavity Checks**, **Slice**, and **Export `.goo` / `.ctb`**.
- **Modal-Safe Windows UIA Engine:** Dedicated single-thread COM worker with automatic UIPI privilege-mismatch checks, DPI-aware window handling, and modal guards for startup restore prompts (`VoxMessageBox`) and post-export dialogs (`DialogVDTComplete`).
- **Optional UVtools Integration (`UVtoolsCmd`):** Inspect 16K `.goo` headers in `<0.2 s` via `--partial-mode`, detect islands / suction cups / resin traps / overhangs, auto-repair layers (`OperationRepairLayers`), convert formats, and patch exposure/lift/wait times without reopening the slicer.
- **Zero Proprietary Bloat:** Pure MIT open-source Python (`mcp`, `uiautomation`, `pillow`, `pyyaml`)—bundles zero Elegoo binaries or proprietary files.

---

## Prerequisites

- **OS:** Windows 10 or Windows 11 (interactive desktop session)
- **Slicer:** [ELEGOO SatelLite](https://www.elegoo.com/) installed locally (verified on `v1.0.2.43`, English UI)
- **Runtime:** [`uv`](https://docs.astral.sh/uv/) (recommended) or Python 3.11–3.14
- **Optional (Layer 2 Slice Analysis):** [UVtools](https://github.com/sn4k3/UVtools) (`UVtoolsCmd.exe` auto-detected on `PATH` or `C:\Program Files\UVtools\UVtoolsCmd.exe`)

---

## Quickstart

### 1. Run Environment Self-Check (`--doctor`)

From a clone of this repository (or via `uvx` once published):

```powershell
uv run elegoo-satellite-mcp --doctor
```

`--doctor` verifies interactive Windows desktop access, locates `ELEGOO SatelLite.exe`, `%APPDATA%\ELEGOO SatelLite`, and `UVtoolsCmd.exe`, and checks for Administrator privilege mismatches or non-English UI settings.

### 2. Configure Your MCP Client

#### Claude Desktop / Antigravity / Cursor (`mcpServers` JSON)

If running from a local clone:

```json
{
  "mcpServers": {
    "elegoo-satellite": {
      "command": "uv",
      "args": [
        "--directory",
        "E:/elegoo-satellite-mcp",
        "run",
        "elegoo-satellite-mcp"
      ]
    }
  }
}
```

Or once installed globally with `uv tool install .` (or via `uvx`):

```json
{
  "mcpServers": {
    "elegoo-satellite": {
      "command": "uvx",
      "args": ["elegoo-satellite-mcp"]
    }
  }
}
```

#### VS Code (`.vscode/mcp.json`)

```json
{
  "servers": {
    "elegoo-satellite": {
      "type": "stdio",
      "command": "uv",
      "args": ["--directory", "E:/elegoo-satellite-mcp", "run", "elegoo-satellite-mcp"]
    }
  }
}
```

---

## Available MCP Tools (23 Tools)

### Layer 1A — SatelLite Read-Only & Diagnostics
| Tool | Description |
|---|---|
| `satellite_doctor` | Environment health check (desktop UIA, SatelLite exe/version, UIPI privilege match, UI language, UVtools). |
| `satellite_status` | Check if SatelLite is running, PID/HWND, active tab (`Start`/`Prepare`/`Preview`/`Device`), project title, and open modal dialogs. |
| `satellite_plate_state` | Full JSON snapshot: printer, resin, dropdown options, build plate size, loaded parts, volume/weight/layers/time/price, support presets, and cavity list. |
| `satellite_list_profiles` | Search local user and built-in VoxelDance `.data` resin/printer profiles offline (exposure, lift/retract, layer height, resolution). |
| `satellite_ui_dump` | Diagnostic UIA control tree dumper with text and `ControlTypeName` filters. |
| `satellite_screenshot` | Capture the SatelLite window to a PNG file for visual verification of 3D orientation/supports. |

### Layer 1B — Controlled SatelLite GUI Actions
| Tool | Description |
|---|---|
| `satellite_launch` | Launch `ELEGOO SatelLite.exe` (optionally with an initial model/project path) and wait until ready. |
| `satellite_dismiss_dialog` | Click a named button (`"No"`, `"Yes"`, `"OK"`, `"Cancel"`) or dismiss an open modal dialog. |
| `satellite_select_printer` | Switch the active printer profile on the `Prepare` tab. |
| `satellite_select_resin` | Switch the active resin profile on the `Prepare` tab. |
| `satellite_import_model` | Import `.stl`, `.3mf`, `.obj`, `.step`, `.ply`, or `.elesat` with placement mode (`auto`, `bottom`, `bottom_center`, `original`). |
| `satellite_manage_parts` | `select`, `delete`, `duplicate`, `rename`, or `clear_all` parts in the Part List tree. |
| `satellite_orient_and_arrange` | Run Auto Bottom-Plane Orientation (`BottomPlane`) and/or 2D Nesting (`2DNesting`) with configurable spacing. |
| `satellite_cavity_check` | Run Cavity Check (`Manual`/`Auto`, `max_cavities`, optional `auto_remove`) and read detected cavities. |
| `satellite_apply_supports` | Open Support module, select an EVO / Tree / custom `.satsup` preset, and run `Generate Auto Support`. |
| `satellite_slice` | Trigger `Slice`, wait for `Preview` tab completion, and return post-slice telemetry. |
| `satellite_export` | Export `.goo` / `.ctb` via `Save Slice File` and automatically close `DialogVDTComplete`. |
| `satellite_save_project` | Save the current project as an `.elesat` file. |

### Layer 2 — Optional UVtools CLI (`UVtoolsCmd`)
| Tool | Description |
|---|---|
| `slice_inspect` | Fast `--partial-mode` `.goo` / `.ctb` header and parameter inspection (`<1 s` even on 16K files). |
| `slice_analyze` | Detect islands, suction cups, resin traps, overhangs, empty layers, and touching bounds with layer numbers. |
| `slice_fix` | Run `OperationRepairLayers` (`DetectIssues=true`) to auto-repair islands, resin traps, and suction cups (`<stem>_fixed.goo`). |
| `slice_patch_params` | Update `ExposureTime`, `BottomExposureTime`, `LiftHeight`, `WaitTimeBeforeCure`, etc. on a `.goo` / `.ctb` copy. |
| `slice_convert` | Convert sliced files between MSLA formats (`goo`, `ctb`, `sl1`, `prz`, etc.). |

---

## Configuration (Environment Variables)

All paths auto-discover standard Windows installs; override only if installed in custom locations:

| Variable | Default | Purpose |
|---|---|---|
| `SATELLITE_EXE` | `C:\Program Files\ELEGOO SatelLite\ELEGOO SatelLite.exe` | Path to `ELEGOO SatelLite.exe` |
| `SATELLITE_APPDATA` | `%APPDATA%\ELEGOO SatelLite` | User SatelLite data/profile directory |
| `UVTOOLS_CMD` | `C:\Program Files\UVtools\UVtoolsCmd.exe` (or `PATH`) | Path to `UVtoolsCmd.exe` |
| `SATELLITE_SCREENSHOT_DIR` | `%TEMP%\elegoo-satellite-mcp\screenshots` | Default output folder for `satellite_screenshot` |
| `SATELLITE_TIMEOUT_S` | `30` | Default per-action UIA timeout in seconds |
| `SATELLITE_SLICE_TIMEOUT_S` | `180` | Default maximum wait time for `satellite_slice` |

---

## Known Boundaries & Roadmap

- **English UI in `v0.1.0`:** SatelLite ships 17 `.qm` translation packs; `v0.1.0` selectors target English UI (`local_index=1`) and `satellite_doctor` warns if another language is active.
- **No 3D Pixel Sculpting:** Manual individual support-tip dragging inside the OpenGL viewport stays human-in-the-loop; the MCP automates preset-driven EVO/Tree support generation and offline `UVtoolsCmd` verification.
- **Privilege Level Match:** Run ELEGOO SatelLite and your MCP host at the same Windows privilege level (both standard user). Windows UIPI blocks UIA invocations from standard-user processes into Administrator windows.
- **`v0.2.0` Roadmap:** Optional local LAN printer discovery, telemetry, and `.goo` upload over Elegoo **SDCP v3** (Saturn 4 Ultra / 16K, Mars 5 Ultra, Jupiter 2).

---

## License

Released under the [MIT License](LICENSE). This is an independent community project and is not affiliated with or endorsed by ELEGOO or VoxelDance.
