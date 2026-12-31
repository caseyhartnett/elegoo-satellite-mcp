# elegoo-satellite-mcp — Architecture & Verified Technical Reference

A lightweight, local **Model Context Protocol (MCP)** server for **ELEGOO SatelLite** resin printing workflows on Windows.

Instead of relying on slow, fragile screenshot-and-click loops ("Computer Use"), `elegoo-satellite-mcp` pairs **native Windows UI Automation (UIA)** against ELEGOO SatelLite's Qt 5 (`VoxelDance 4.1`) widget surface with optional **UVtools CLI (`UVtoolsCmd`)** offline `.goo` / `.ctb` analysis and patching.

---

## 1. Why This Architecture?

Closed-source resin slicers (ELEGOO SatelLite, ChiTuBox, Lychee) ship with no public developer API and no documented headless slicing CLI. Pure vision/mouse automation is slow, token-heavy, and fragile—especially in a 3D viewport.

Live inspection of **ELEGOO SatelLite `v1.0.2.43`** on Windows confirmed:

- **SatelLite is a native Qt 5 desktop application** (`Qt5Widgets.dll`, `EleCustomUI.dll`, `SubTitleVoxelDance = 4.1` in `environment/env.ini`) with an OpenGL/OpenCASCADE 3D viewport (`openglrenderer.dll`, `TKV3d.dll`). Its embedded `Qt5WebEngine` is only used for secondary cloud/account views, not the slicing UI.
- **Qt 5 exposes a rich Windows UI Automation (UIA) tree.** Dock panels (`PartListDock`, `BasicInfoDockWidget`, `ELEGOODockSupportWidget`, `WidgetModelCheck`, `SliceOperationDock`), sub-dialogs (`DockWidgetBottomPlane`, `Dialog2dNest`), ribbon tabs (`VoxRibbonBar`), and native `#32770` file dialogs expose structured UIA controls and patterns (`Invoke`, `Value`, `SelectionItem`, `Toggle`, `RangeValue`).
- **Offline `.data` profiles and `UVtoolsCmd` cover everything UIA doesn't:** Built-in and user resin/machine profiles (`resources/resin/material/*.data` and `%APPDATA%\ELEGOO SatelLite\CommonData\material\*.data`) are plain VoxelDance JSON, and exported `.goo` / `.ctb` files can be inspected in `<0.2 s` (`--partial-mode`), analyzed for islands/suction cups/resin traps, repaired (`OperationRepairLayers`), and parameter-patched via `UVtoolsCmd`.

---

## 2. Architecture (`v0.1.0` Core + `v0.2.0` LAN Roadmap)

```mermaid
flowchart LR
    Agent["AI Agent / MCP Client"] <-->|"MCP stdio (JSON-RPC)"| Server["elegoo-satellite-mcp (MCPServer)"]

    Server -->|"Layer 1: Single-Thread COM UIA Worker"| Sat["ELEGOO SatelLite (Qt 5 Desktop App)"]
    Server -->|"Offline JSON Reader"| Profiles["VoxelDance .data Profiles"]
    Sat -->|"Slice & Export"| Sliced["Sliced File (.goo / .ctb)"]

    Server -.->|"Layer 2 (Optional): UVtoolsCmd"| UV["UVtools CLI Engine"]
    UV <-->|"--partial-mode / print-issues / OperationRepairLayers / set-properties"| Sliced

    Server -.->|"Layer 3 (v0.2 Roadmap): SDCP v3"| Printer["Elegoo LAN Printer"]
```

---

## 3. Verified Technical Findings (`ELEGOO SatelLite v1.0.2.43` + `UVtoolsCmd 2.0.1`)

### Key Windows UIA Engineering Constraints Solved
1. **`uiautomation` stdout silencing:** Python's `uiautomation` package writes timeout/diagnostic logs directly to `sys.stdout` and `@AutomationLog.txt` by default, which would corrupt an MCP `stdio` JSON-RPC stream. `uia/worker.py` disables file logging and silences `Logger.Write` at thread init.
2. **Single-thread COM isolation:** All `IUIAutomation` calls execute on a dedicated `ThreadPoolExecutor(max_workers=1)` thread with `UIAutomationInitializerInThread()`, isolating COM state from `asyncio`.
3. **Kernel-level `EnumWindows` lookup:** Enumerating `GetRootControl().GetChildren()` via UIA COM throws `COMError(-2147220991)` (`UIA_E_ELEMENTNOTAVAILABLE`) whenever a transient splash/tooltip window closes mid-scan. `uia/window.py` uses Win32 `EnumWindows` first and binds `ControlFromHandle(hwnd)` only on matched SatelLite windows.
4. **Qt child modal guards:** SatelLite mounts modal dialogs (`VoxMessageBox`, `DialogVDTComplete`, `CustomInfoDialog`) as `depth=1` `WindowControl` children of `WindowClass` rather than top-level desktop windows. Switching ribbon tabs while `DialogVDTComplete` is open crashes SatelLite—so every action enforces a pre-action modal guard, and `satellite_export` automatically closes `DialogVDTComplete` before returning.
5. **Flat `ElegooMeshTreeView` items:** Qt's `QTreeView` UIA bridge exposes loaded parts as flat sibling `TreeItemControl`s ordered between `"Platform # 1"` and `"Outside"` rather than nested children of `"Platform # 1"`.
6. **Floating `QQuickWidget` toolbars -> native `QtWidgets` sub-panels:** The floating left (`prepareFuncWidget`) and top (`centreFuncWgt`) icon strips are `Base::VoxQuickWidget` (`QQuickWidget`) strips without exposed QML child nodes, but clicking their icons opens 100% native `QtWidgets` UIA panels (`MainWidget.MainWindow.BottomPlane`, `MainWidget.MainWindow.2DNesting`, and `ELEGOO::ELEGOODockSupportWidget`).
7. **`UVtoolsCmd` CLI behavior:** `UVtoolsCmd` `2.x` returns exit code `1` on successful commands, requires global flags (`--no-progress`) *before* the subcommand, requires `--partial-mode` on `print-properties` to avoid decoding 16K layer bitmaps into RAM, and requires `-p DetectIssues=true` when invoking `run <file> OperationRepairLayers` in a stateless CLI session.

---

## 4. Repository Layout

```text
elegoo-satellite-mcp/
├── CONCEPT.md                      # Architecture & verified technical reference
├── README.md                       # Public quickstart, MCP client configs, tool reference
├── CONTRIBUTING.md                 # Selector maintenance workflow with probe_uia.py
├── LICENSE                         # MIT
├── pyproject.toml                  # Package metadata & `elegoo-satellite-mcp` console script
├── src/
│   └── elegoo_satellite_mcp/
│       ├── cli.py                  # `stdio` MCP server entrypoint + `--doctor` diagnostics
│       ├── config.py               # Path auto-discovery & environment variable overrides
│       ├── server.py               # MCPServer (v2) registration + ToolAnnotations
│       ├── profiles/
│       │   └── reader.py           # Offline VoxelDance `.data` resin/machine profile reader
│       ├── uia/
│       │   ├── worker.py           # Single-thread COM UIA executor + stdout guard
│       │   ├── selectors.py        # Versioned UIA selector map (SatelLite v1.0.2.x)
│       │   ├── window.py           # Win32 EnumWindows, UIPI check, modal guard, screenshots
│       │   ├── state.py            # Telemetry, active tab, part tree, support & cavity parsers
│       │   └── actions.py          # Launch, import, profiles, orient/arrange, support, slice, export
│       └── uvtools/
│           ├── runner.py           # Async UVtoolsCmd runner (inspect, analyze, fix, patch, convert)
│           └── parsers.py          # Plain-text property & layer-issue parsers
├── scripts/
│   └── probe_uia.py                # Read-only UIA snapshotter with PII/path scrubbing
└── tests/
    ├── fixtures/                   # Sanitized UIA tree & synthetic `sample_cube.stl`
    ├── test_mcp_server.py          # Real MCP stdio JSON-RPC framing & tool schema test
    ├── test_profile_reader.py
    ├── test_uia_parsers.py
    ├── test_uvtools_parsers.py
    └── test_live_smoke.py          # Opt-in live Windows end-to-end smoke test (`pytest -m live`)
```
