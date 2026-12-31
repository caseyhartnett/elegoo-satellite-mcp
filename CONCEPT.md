# Architecture and technical reference

`elegoo-satellite-mcp` is a local **Model Context Protocol (MCP)** server for **ELEGOO SatelLite** resin printing workflows on Windows.

It combines native **Windows UI Automation (UIA)** over ELEGOO SatelLite's Qt 5 (`VoxelDance 4.1`) widget tree with optional **UVtools CLI (`UVtoolsCmd`)** offline `.goo` and `.ctb` analysis and patching.

## Why this architecture

Closed-source resin slicers (ELEGOO SatelLite, ChiTuBox, Lychee) provide neither a public developer API nor a documented headless slicing CLI. Vision-and-mouse automation is slow, token-heavy, and unreliable in a 3D viewport.

Inspection of **ELEGOO SatelLite `v1.0.2.43`** on Windows confirmed three properties that make a UIA plus CLI design practical:

- **Native Qt 5 desktop UI:** SatelLite uses `Qt5Widgets.dll`, `EleCustomUI.dll`, and `SubTitleVoxelDance = 4.1` (from `environment/env.ini`), with an OpenGL/OpenCASCADE 3D viewport (`openglrenderer.dll`, `TKV3d.dll`). Its embedded `Qt5WebEngine` is used only for secondary cloud and account views, not the slicing workflow.
- **Structured Windows UIA tree:** Dock panels (`PartListDock`, `BasicInfoDockWidget`, `ELEGOODockSupportWidget`, `WidgetModelCheck`, `SliceOperationDock`), sub-dialogs (`DockWidgetBottomPlane`, `Dialog2dNest`), ribbon tabs (`VoxRibbonBar`), and native `#32770` file dialogs expose UIA controls and patterns (`Invoke`, `Value`, `SelectionItem`, `Toggle`, `RangeValue`).
- **Offline profiles and slice binaries:** Built-in and user resin/machine profiles (`resources/resin/material/*.data` and `%APPDATA%\ELEGOO SatelLite\CommonData\material\*.data`) are plain VoxelDance JSON. Exported `.goo` and `.ctb` files can be inspected in under `0.2 s` (`--partial-mode`), analyzed for islands, suction cups, and resin traps, repaired (`OperationRepairLayers`), and parameter-patched through `UVtoolsCmd`.

## System architecture

The diagram below covers the `v0.1.0` core layers and the planned `v0.2.0` LAN layer:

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

## Technical findings (ELEGOO SatelLite `v1.0.2.43` and `UVtoolsCmd 2.0.1`)

The implementation accounts for the following Windows UIA, Qt 5, and `UVtoolsCmd` behaviors observed during testing:

1. **`uiautomation` stdout silencing:** Python's `uiautomation` package writes timeout and diagnostic logs to `sys.stdout` and `@AutomationLog.txt` by default, which corrupts an MCP `stdio` JSON-RPC stream. `uia/worker.py` disables file logging and silences `Logger.Write` during thread initialization.
2. **Single-thread COM isolation:** All `IUIAutomation` calls run on a dedicated `ThreadPoolExecutor(max_workers=1)` thread initialized with `UIAutomationInitializerInThread()`, isolating COM apartment state from `asyncio`.
3. **Win32 `EnumWindows` lookup:** Enumerating `GetRootControl().GetChildren()` through UIA COM throws `COMError(-2147220991)` (`UIA_E_ELEMENTNOTAVAILABLE`) whenever a transient splash screen or tooltip closes mid-scan. `uia/window.py` enumerates handles with Win32 `EnumWindows` first and binds `ControlFromHandle(hwnd)` only on matched SatelLite windows.
4. **Qt child modal guards:** SatelLite mounts modal dialogs (`VoxMessageBox`, `DialogVDTComplete`, `CustomInfoDialog`) as `depth=1` `WindowControl` children of `WindowClass` rather than top-level desktop windows. Switching ribbon tabs while `DialogVDTComplete` is open crashes SatelLite. Every action runs a pre-action modal guard, and `satellite_export` closes `DialogVDTComplete` automatically before returning.
5. **Flat `ElegooMeshTreeView` items:** Qt's `QTreeView` UIA bridge exposes loaded parts as flat sibling `TreeItemControl` items ordered between `"Platform # 1"` and `"Outside"`, rather than nested children of `"Platform # 1"`.
6. **Floating `QQuickWidget` toolbars open native `QtWidgets` panels:** The floating left (`prepareFuncWidget`) and top (`centreFuncWgt`) icon strips are `Base::VoxQuickWidget` (`QQuickWidget`) controls without exposed QML child nodes, but clicking their icons opens native `QtWidgets` UIA panels across the entire toolbar (`DockWidgetBottomPlane`, `DockWidgetTranslationPart`, `DockWidgetRotatePart`, `DockWidgetScalePart`, `DockWidgetMirrorPart`, `DockWidgetDuplicatePart`, `Dialog2dNest`, `DockWidgetMeasurement`, `DialogInfill`, `DockWidgetPerf`, `DialogAutoRepair`, `ELEGOO::ELEGOODockSupportWidget`, `Elegoo::DialogSupportParamInTabPrepare`, `DialogWidgetLabeling`, `DialogBoolean`, and `Freecut::DialogSectioncutEctype`).
7. **Single-tree settings editors:** Both **Edit Printer** (`VoxStart::DeviceInfo_Central_ParamWidget`) and Support **Advanced Mode** (`Elegoo::DialogSupportParamInTabPrepare`) mount all sections and parameters in one scrollable UIA tree. This allows structured read and write access to all slice parameters and 45+ advanced support settings without scrolling.
8. **Runtime Qt `.qm` localization across all 18 UI languages:** SatelLite ships 18 `Language_*.qm` binaries in its install root, each containing all 6,257 `(context, source) -> translation` records with 18/18 unique 3-tab `VoxRibbonBar` signatures (`CmdTabStart`, `CmdTabPrepare`, `CmdTabPreview`). `uia/qm.py` and `uia/i18n.py` parse the locally installed `.qm` packs at runtime using only Python stdlib (`struct`), fingerprint the active language automatically, resolve selectors bidirectionally, and handle European decimal commas and CJK punctuation without bundling any Elegoo translation files.
9. **`UVtoolsCmd` CLI quirks:** `UVtoolsCmd` `2.x` returns exit code `1` on successful commands, requires global flags (`--no-progress`) *before* the subcommand, requires `--partial-mode` on `print-properties` to avoid decoding 16K layer bitmaps into RAM, and requires `-p DetectIssues=true` when running `run <file> OperationRepairLayers` in a stateless CLI invocation.

## Repository layout

```text
elegoo-satellite-mcp/
├── CONCEPT.md                      # Architecture and technical reference
├── README.md                       # Quickstart, MCP client configs, tool reference
├── CONTRIBUTING.md                 # Local setup, tests, and UIA selector maintenance
├── LICENSE                         # MIT
├── pyproject.toml                  # Package metadata and `elegoo-satellite-mcp` script
├── src/
│   └── elegoo_satellite_mcp/
│       ├── cli.py                  # `stdio` MCP server entrypoint and `--doctor` diagnostics
│       ├── config.py               # Path auto-discovery and environment variable overrides
│       ├── server.py               # MCPServer (v2) tool registration and ToolAnnotations
│       ├── types.py                # Shared Literal aliases and TypedDict response schemas
│       ├── profiles/
│       │   └── reader.py           # Offline VoxelDance `.data` resin/machine profile reader
│       ├── uia/
│       │   ├── worker.py           # Single-thread COM UIA executor and stdout guard
│       │   ├── qm.py               # Pure-Python Qt .qm binary translation parser
│       │   ├── i18n.py             # Runtime 18-language LocaleCatalog and ribbon fingerprinting
│       │   ├── selectors.py        # Versioned UIA selector map (SatelLite v1.0.2.x)
│       │   ├── window.py           # Win32 EnumWindows, UIPI check, modal guard, screenshots
│       │   ├── state.py            # Telemetry, active tab, part tree, settings, support, and cavity parsers
│       │   ├── actions.py          # Core actions: launch, import, profiles, orient/arrange, support, slice, export
│       │   └── actions_extended.py # Extended panels: transform, duplicate, hollow, repair, cut, boolean, settings, support adv
│       └── uvtools/
│           ├── runner.py           # Async UVtoolsCmd runner (inspect, analyze, fix, patch, convert)
│           └── parsers.py          # Plain-text property and layer-issue parsers
├── scripts/
│   └── probe_uia.py                # Read-only UIA snapshotter with PII/path scrubbing
└── tests/
    ├── fixtures/                   # Sanitized UIA tree and synthetic `sample_cube.stl`
    ├── test_i18n.py                # Pure-Python .qm parser, ribbon fingerprinting, and multi-language parser tests
    ├── test_mcp_server.py          # MCP stdio JSON-RPC framing and tool schema tests
    ├── test_profile_reader.py
    ├── test_uia_parsers.py
    ├── test_uvtools_parsers.py
    └── test_live_smoke.py          # Opt-in live Windows end-to-end smoke test (`pytest -m live`)
```
