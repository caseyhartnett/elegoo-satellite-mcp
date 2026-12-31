# Contributing to `elegoo-satellite-mcp`

Thank you for helping make **ELEGOO SatelLite** easier to automate and integrate with AI workflows!

## Local Development Setup

Requirements:
- Windows 10/11 (x64)
- [`uv`](https://docs.astral.sh/uv/)
- **ELEGOO SatelLite** (for live UIA probing/smoke tests)
- *(Optional)* [**UVtools**](https://github.com/sn4k3/UVtools) (`UVtoolsCmd.exe`) for slice inspection/repair tests

```powershell
git clone https://github.com/<your-org>/elegoo-satellite-mcp.git
cd elegoo-satellite-mcp
uv sync
```

## Running Tests & Linting

Offline unit + MCP `stdio` JSON-RPC framing tests (no SatelLite installation required):

```powershell
uv run ruff check src tests scripts
uv run pytest -m "not live" -v
```

Live end-to-end smoke test against an interactive Windows desktop with ELEGOO SatelLite installed:

```powershell
uv run pytest -m live -v
```

## Updating UIA Selectors for a New ELEGOO SatelLite Release

All Windows UI Automation (UIA) identifiers (`AutomationId`, `ClassName`, English labels, and toolbar ratios) live in a single file: `src/elegoo_satellite_mcp/uia/selectors.py`.

When Elegoo ships a SatelLite update that renames or moves a widget:

1. Open ELEGOO SatelLite to the screen or panel you want to inspect.
2. Run the read-only UIA probe utility (automatically scrubs Windows usernames, paths, and email addresses):
   ```powershell
   uv run python scripts/probe_uia.py --output tmp/uia_snapshot.json
   uv run python scripts/probe_uia.py --filter-name Slice
   ```
3. Compare the `automation_id`, `class_name`, and `name` fields against `src/elegoo_satellite_mcp/uia/selectors.py`.
4. Add or update the unit test fixture in `tests/test_uia_parsers.py` (double-check that no personal paths or account names remain in any committed JSON fixture).

## Licensing & Asset Policy

This repository is MIT-licensed. **Never commit proprietary Elegoo binaries, DLLs, `.data` profiles, `.satsup` scripts, or copyrighted 3D models.** Keep test fixtures minimal and synthetic (like `tests/fixtures/sample_cube.stl`).
