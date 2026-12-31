# Contributing to `elegoo-satellite-mcp`

This guide covers local development setup, test and lint commands, and updating Windows UI Automation (UIA) selectors when ELEGOO SatelLite changes.

## Local development setup

Requirements:

- Windows 10 or Windows 11 (x64)
- [`uv`](https://docs.astral.sh/uv/)
- **ELEGOO SatelLite** (required for live UIA probing and smoke tests)
- *(Optional)* [UVtools](https://github.com/sn4k3/UVtools) (`UVtoolsCmd.exe`) for slice inspection and repair tests

Clone the repository and install dependencies:

```powershell
git clone <repository-url>
cd elegoo-satellite-mcp
uv sync
```

## Running tests and linting

Run Ruff (which enforces lint rules, type annotations, and Google-style docstrings) and the offline unit and MCP `stdio` framing tests (no SatelLite installation required):

```powershell
uv run ruff check src tests scripts
uv run pytest -m "not live" -v
```

To run the end-to-end smoke test against an interactive Windows desktop with ELEGOO SatelLite installed:

```powershell
uv run pytest -m live -v
```

## Updating UIA selectors for a new SatelLite release

All Windows UIA identifiers (`AutomationId`, `ClassName`, English labels, and toolbar ratios) live in `src/elegoo_satellite_mcp/uia/selectors.py`.

When an ELEGOO SatelLite update renames or moves a widget:

1. Open ELEGOO SatelLite to the screen or panel you want to inspect.
2. Run the read-only UIA probe utility (it scrubs Windows usernames, user paths, and email addresses automatically):
   ```powershell
   uv run python scripts/probe_uia.py --output tmp/uia_snapshot.json
   uv run python scripts/probe_uia.py --filter-name Slice
   ```
3. Compare the `automation_id`, `class_name`, and `name` fields against `src/elegoo_satellite_mcp/uia/selectors.py`.
4. Add or update the sanitized JSON fixture in `tests/fixtures/` and its corresponding parser test in `tests/test_uia_parsers.py`. Verify that no personal paths or account names remain in any committed fixture.

## Licensing and asset policy

This repository is MIT-licensed. **Never commit proprietary Elegoo binaries, DLLs, `.data` profiles, `.satsup` scripts, or copyrighted 3D models.** Keep test fixtures minimal and synthetic (such as `tests/fixtures/sample_cube.stl`).
