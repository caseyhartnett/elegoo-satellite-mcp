# elegoo-satellite-mcp

A local **Model Context Protocol (MCP)** server for **ELEGOO SatelLite** resin 3D printing workflows on Windows.

`elegoo-satellite-mcp` connects directly to ELEGOO SatelLite's native Qt 5 Windows UI Automation (UIA) tree to expose structured JSON telemetry and repeatable plate-preparation actions. It also integrates with [UVtools](https://github.com/sn4k3/UVtools) (`UVtoolsCmd`) for fast `.goo` and `.ctb` header inspection, per-layer issue analysis, automatic layer repair, and exposure patching.

## Features

- **Structured plate telemetry (`<250 ms`):** Read active printer and resin profiles, build volume, loaded parts (`Platform # 1` vs `Outside`), resin volume (`ml`), weight (`g`), layer count, print time, cost, and cavity check results as JSON.
- **Plate preparation automation:** Import `.stl`, `.3mf`, `.obj`, `.step`, `.ply`, and `.elesat` files; switch printer and resin profiles; run **Auto Bottom-Plane Orientation** and **2D Nesting Arrange**; apply **EVO**, **Tree**, or custom `.satsup` auto-supports; run cavity and collision checks; slice; and export `.goo` or `.ctb` files.
- **Modal-safe Windows UIA worker:** Runs UIA calls on a dedicated single-thread COM worker with UIPI privilege-mismatch detection, DPI-aware window handling, and modal guards for startup restore prompts (`VoxMessageBox`) and post-export dialogs (`DialogVDTComplete`).
- **Optional UVtools CLI integration (`UVtoolsCmd`):** Inspect 16K `.goo` headers in under `0.2 s` using `--partial-mode`, detect islands, suction cups, resin traps, and overhangs, auto-repair layers (`OperationRepairLayers`), convert formats, and patch exposure, lift, or wait times without reopening the slicer.
- **MIT-licensed pure Python:** Depends only on `mcp`, `uiautomation`, `pillow`, and `pyyaml`. Contains no Elegoo binaries or proprietary files.

## Prerequisites

- **OS:** Windows 10 or Windows 11 (interactive desktop session)
- **Slicer:** [ELEGOO SatelLite](https://www.elegoo.com/) installed locally (verified on `v1.0.2.43`; automatic runtime support for all 18 UI languages via local `Language_*.qm` packs)
- **Runtime:** [`uv`](https://docs.astral.sh/uv/) (recommended) or Python 3.11 to 3.14
- **Optional (Layer 2 slice analysis):** [UVtools](https://github.com/sn4k3/UVtools) (`UVtoolsCmd.exe` auto-detected on `PATH` or at `C:\Program Files\UVtools\UVtoolsCmd.exe`)

## Quickstart

### 1. Verify the environment

From a local clone of this repository, run the self-check:

```powershell
uv run elegoo-satellite-mcp --doctor
```

`--doctor` verifies interactive Windows desktop access, locates `ELEGOO SatelLite.exe`, `%APPDATA%\ELEGOO SatelLite`, and `UVtoolsCmd.exe`, detects the active UI language and `.qm` translation catalog, and checks for Administrator privilege mismatches.

### 2. Configure your MCP client

#### Claude Desktop, Antigravity, or Cursor (`mcpServers` JSON)

If you are running from a local clone, point `uv` at your repository directory:

```json
{
  "mcpServers": {
    "elegoo-satellite": {
      "command": "uv",
      "args": [
        "--directory",
        "C:/path/to/elegoo-satellite-mcp",
        "run",
        "elegoo-satellite-mcp"
      ]
    }
  }
}
```

If you installed the package globally with `uv tool install .` (or once published via `uvx`):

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
      "args": ["--directory", "C:/path/to/elegoo-satellite-mcp", "run", "elegoo-satellite-mcp"]
    }
  }
}
```

## Available tools (41)

### Layer 1A: Read-only inspection and diagnostics

| Tool | Description |
|---|---|
| `satellite_doctor` | Check desktop UIA access, SatelLite executable and version, UIPI privilege match, UI language, and UVtools availability. |
| `satellite_status` | Report whether SatelLite is running, along with PID/HWND, active tab (`Start`, `Prepare`, `Preview`, `Device`), project title, and open modal dialogs. |
| `satellite_plate_state` | Return a JSON snapshot of the active printer, resin, dropdown options, build plate size, loaded parts, volume, weight, layers, time, price, support presets, and cavity list. |
| `satellite_list_profiles` | Search local user and built-in VoxelDance `.data` resin and printer profiles offline (exposure, lift/retract, layer height, resolution). |
| `satellite_list_devices` | List configured LAN printers offline from SatelLite's `DeviceData/devices.json` (name, model, serial number, IP, and table row order). |
| `satellite_device_details` | Read printer metadata and UV LED / resin tank temperatures when SatelLite's **Device Details** view is open. |
| `satellite_ui_dump` | Dump live UIA controls with text and `ControlTypeName` filters for diagnostics. |
| `satellite_screenshot` | Capture the SatelLite window to a PNG file to inspect 3D orientation or support placement. |

### Layer 1B: SatelLite GUI actions

| Tool | Description |
|---|---|
| `satellite_launch` | Launch `ELEGOO SatelLite.exe` (optionally with an initial model or project file) and wait until ready. |
| `satellite_dismiss_dialog` | Click a named button (`No`, `Yes`, `OK`, `Cancel`) or close an open modal dialog. |
| `satellite_select_printer` | Switch the active printer profile on the **Prepare** tab. |
| `satellite_select_resin` | Switch the active resin profile on the **Prepare** tab. |
| `satellite_import_model` | Import `.stl`, `.3mf`, `.obj`, `.step`, `.ply`, or `.elesat` files with a placement mode (`auto`, `bottom`, `bottom_center`, `original`). |
| `satellite_manage_parts` | Run `select`, `delete`, `duplicate`, `rename`, or `clear_all` on parts in the Part List tree. |
| `satellite_transform` | Move (absolute or relative XYZ, Place on Build Plate, Center), rotate (XYZ, Clear Rotation), scale (% or mm, Uniform, Scale to Fit), or mirror a part. |
| `satellite_duplicate_array` | Duplicate parts by total copy count, **Fit in platform** auto-fill, or an X/Y/Z grid array with millimeter gaps. |
| `satellite_orient_and_arrange` | Run Auto Bottom-Plane Orientation (`BottomPlane`) and/or 2D Nesting (`2DNesting`) with spacing, Z-reserve, scope, rotation step, and centering options. |
| `satellite_hollow` | Hollow a loaded part with configurable wall thickness, accuracy, hollow type, and internal lattice infill. |
| `satellite_holes` | Configure the **Perforator** (drain holes) panel (edge count, hole form, protrusion length, outer/inner radii, pin and remove options). |
| `satellite_repair_mesh` | Run **Automatic Mesh Repair** and return before/after counts (vertices, triangles, shells, bad edges, holes, normals, intersections). |
| `satellite_cut` | Perform a planar cut along X, Y, or Z with configurable offsets, angles, original removal, and cutting plane boundary. |
| `satellite_boolean` | Run `unite`, `subtract_a_from_b`, `subtract_b_from_a`, or `intersect` between two loaded parts. |
| `satellite_merge_or_split` | Merge selected models or split multi-shell meshes into separate parts (with `retain_original` handling). |
| `satellite_label` | Configure the **Label Part** emboss/engrave tool (text, font, size, bold/italic, alignment, depth, Inside/Outside). |
| `satellite_measure` | Open, configure, reset, or read distance, delta, and point measurements from the **Measures** panel. |
| `satellite_cavity_check` | Run **Cavity Check** (`Manual` or `Auto`, `max_cavities`, optional `auto_remove`) and return detected cavities. |
| `satellite_collision_check` | Run **Collision Detection** (`Manual` or `Auto`), return collision groups, and optionally click **Remove Collision**. |
| `satellite_slice_settings` | Read and update Printer, Resin, Slice, and Advanced parameters in **Edit Printer** (layer height, exposure, wait times, anti-aliasing, blur, scale, PWM, tolerance). |
| `satellite_support_settings` | Read and update Support **Advanced Mode** parameters (Critical Angle, Spacing, Tip Width, Z Lift, Contact Points, Tree, Baseboard/Raft, Filter) and optionally generate supports. |
| `satellite_preferences` | Read and update SatelLite **Preferences** across **General** (language, region, theme, unit, auto-convert), **Display** (projection mode, build plate mesh), and **Advanced** (repair/cavity/overlap toggles, backup, print history). |
| `satellite_resin_calibration` | Read, configure, and optionally slice SatelLite's multi-area **Resin calibration** test (printer, resin, optimal exposure time, time step, default/object-list model, area count). |
| `satellite_apply_supports` | Open the Support module, select an EVO, Tree, or custom `.satsup` preset, and run **Generate Auto Support**. |
| `satellite_slice` | Trigger **Slice**, wait for the **Preview** tab to finish loading, and return post-slice telemetry. |
| `satellite_export` | Export `.goo` or `.ctb` files via **Save Slice File** and close `DialogVDTComplete` automatically. |
| `satellite_remote_print` | Open **Remote printing** (`ManageDeviceDialog`), select a LAN or WAN printer by name/model/SN/IP/index, choose **Print now** or **Send file only**, and click **Send to print** (or dry-run with `send=False`). |
| `satellite_save_project` | Save the current project as an `.elesat` file. |

### Layer 2: UVtools CLI (`UVtoolsCmd`, optional)

| Tool | Description |
|---|---|
| `slice_inspect` | Inspect `.goo` or `.ctb` headers and print parameters in under 1 second via `--partial-mode` (including 16K files). |
| `slice_analyze` | Detect islands, suction cups, resin traps, overhangs, empty layers, and touching bounds with layer numbers. |
| `slice_fix` | Run `OperationRepairLayers` (`DetectIssues=true`) to auto-repair islands, resin traps, and suction cups (`<stem>_fixed.goo`). |
| `slice_patch_params` | Update `ExposureTime`, `BottomExposureTime`, `LiftHeight`, `WaitTimeBeforeCure`, and related fields on a `.goo` or `.ctb` copy. |
| `slice_convert` | Convert sliced files between MSLA formats (`goo`, `ctb`, `sl1`, `prz`, and others supported by UVtools). |

## Configuration

Standard Windows install paths are detected automatically. Set environment variables only when overriding defaults:

| Variable | Default | Purpose |
|---|---|---|
| `SATELLITE_EXE` | `C:\Program Files\ELEGOO SatelLite\ELEGOO SatelLite.exe` | Path to `ELEGOO SatelLite.exe` |
| `SATELLITE_APPDATA` | `%APPDATA%\ELEGOO SatelLite` | User SatelLite data and profile directory |
| `UVTOOLS_CMD` | `C:\Program Files\UVtools\UVtoolsCmd.exe` (or `PATH`) | Path to `UVtoolsCmd.exe` |
| `SATELLITE_SCREENSHOT_DIR` | `%TEMP%\elegoo-satellite-mcp\screenshots` | Default output folder for `satellite_screenshot` |
| `SATELLITE_LANGUAGE_QM` | *(auto-detected)* | Optional path or filename override for a `Language_*.qm` pack |
| `SATELLITE_TIMEOUT_S` | `30` | Default per-action UIA timeout in seconds |
| `SATELLITE_SLICE_TIMEOUT_S` | `180` | Default maximum wait time for `satellite_slice` in seconds |

## Limitations and roadmap

- **All 18 SatelLite UI languages supported at runtime:** `elegoo-satellite-mcp` reads the user's locally installed `Language_*.qm` packs at runtime (no Elegoo translation files are bundled in this repo) and auto-detects the active UI language by fingerprinting `VoxRibbonBar` tabs. Both canonical English and localized inputs are accepted across tools.
- **No manual 3D viewport sculpting:** Dragging individual support tips in the OpenGL viewport remains manual. This server focuses on preset-driven EVO/Tree support generation and offline `UVtoolsCmd` verification.
- **Matching Windows privilege levels:** Run ELEGOO SatelLite and your MCP client at the same privilege level (both as a standard user). Windows UIPI blocks UIA calls from a standard-user process into an elevated Administrator window.
- **`v0.2.0` roadmap:** Optional local LAN printer discovery, status telemetry, and `.goo` upload over Elegoo **SDCP v3** (Saturn 4 Ultra / 16K, Mars 5 Ultra, Jupiter 2).

## Documentation

- [CONCEPT.md](CONCEPT.md): System architecture, verified UIA/CLI findings, and repository layout.
- [CONTRIBUTING.md](CONTRIBUTING.md): Local development setup, test commands, and UIA selector maintenance.

## License

Released under the [MIT License](LICENSE). This is an independent community project and is not affiliated with or endorsed by ELEGOO or VoxelDance.
