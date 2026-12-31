"""MCPServer definition and tool registrations for elegoo-satellite-mcp."""

from __future__ import annotations

from typing import Any, Literal

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from elegoo_satellite_mcp import __version__
from elegoo_satellite_mcp.config import AppConfig
from elegoo_satellite_mcp.profiles.reader import list_local_profiles
from elegoo_satellite_mcp.uia.actions import (
    apply_auto_supports,
    dismiss_modal_dialog,
    export_sliced_file,
    import_model_file,
    manage_plate_parts,
    orient_and_arrange_parts,
    run_cavity_check,
    save_project_file,
    select_printer_profile,
    select_resin_profile,
    trigger_slice,
)
from elegoo_satellite_mcp.uia.state import (
    collect_doctor_report,
    dump_live_ui_controls,
    read_live_plate_state,
    read_live_status,
)
from elegoo_satellite_mcp.uia.window import capture_window_screenshot, launch_satellite_process
from elegoo_satellite_mcp.uia.worker import get_uia_worker
from elegoo_satellite_mcp.uvtools.runner import UVtoolsRunner

READ_ONLY_ANNOTATIONS = ToolAnnotations(
    read_only_hint=True,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=False,
)

ACTION_ANNOTATIONS = ToolAnnotations(
    read_only_hint=False,
    destructive_hint=False,
    idempotent_hint=False,
    open_world_hint=False,
)

DESTRUCTIVE_ANNOTATIONS = ToolAnnotations(
    read_only_hint=False,
    destructive_hint=True,
    idempotent_hint=False,
    open_world_hint=False,
)


def create_mcp_server(config: AppConfig | None = None) -> MCPServer:
    """Create and configure the `elegoo-satellite-mcp` MCPServer instance."""
    cfg = config or AppConfig.load()
    uia_worker = get_uia_worker()
    uv_runner = UVtoolsRunner(cfg)

    mcp = MCPServer(
        name="elegoo-satellite-mcp",
        title="ELEGOO SatelLite MCP",
        version=__version__,
        instructions=(
            "Controls and inspects ELEGOO SatelLite on Windows via native Windows UI Automation "
            "(UIA) and analyzes/patches exported .goo/.ctb slice files via UVtoolsCmd. "
            "Call `satellite_status` or `satellite_plate_state` first before invoking GUI actions. "
            "If `dialogs` is non-empty, inspect the blocking modal and dismiss it with "
            "`satellite_dismiss_dialog` before running other GUI actions."
        ),
    )

    # ------------------------------------------------------------------
    # Layer 1A: SatelLite Read-Only Inspection & Diagnostics
    # ------------------------------------------------------------------

    @mcp.tool(
        annotations=READ_ONLY_ANNOTATIONS,
        description=(
            "Run environment and installation health checks for ELEGOO SatelLite, "
            "Windows interactive desktop UIA, privilege (UIPI) match, UI language, and UVtoolsCmd."
        ),
    )
    async def satellite_doctor() -> dict[str, Any]:
        uv_ver = await uv_runner.get_version()
        return await uia_worker.run(
            collect_doctor_report,
            cfg,
            uv_ver,
            worker_timeout_s=cfg.default_timeout_s,
        )

    @mcp.tool(
        annotations=READ_ONLY_ANNOTATIONS,
        description=(
            "Check whether ELEGOO SatelLite is running and report its PID, active ribbon tab "
            "(Start/Prepare/Preview/Device), project name, unsaved changes, and any open modal dialogs."
        ),
    )
    async def satellite_status() -> dict[str, Any]:
        return await uia_worker.run(read_live_status, cfg, worker_timeout_s=cfg.default_timeout_s)

    @mcp.tool(
        annotations=READ_ONLY_ANNOTATIONS,
        description=(
            "Read structured JSON state from ELEGOO SatelLite: active printer, resin, available "
            "dropdown profiles, build plate dimensions (mm), loaded parts (on platform vs outside), "
            "telemetry (volume_ml, weight_g, layers, layer_thickness_um, print_time, price), "
            "support mode presets, and cavity check results."
        ),
    )
    async def satellite_plate_state() -> dict[str, Any]:
        return await uia_worker.run(read_live_plate_state, cfg, worker_timeout_s=cfg.default_timeout_s)

    @mcp.tool(
        annotations=READ_ONLY_ANNOTATIONS,
        description=(
            "Search local user and built-in ELEGOO SatelLite resin/machine `.data` profiles offline "
            "(returns exposure times, lift/retract speeds, layer thickness, and display resolution)."
        ),
    )
    async def satellite_list_profiles(
        printer_filter: str = "",
        resin_filter: str = "",
        source: Literal["all", "user", "builtin"] = "all",
        limit: int = 40,
    ) -> dict[str, Any]:
        return list_local_profiles(
            install_dir=cfg.satellite_install_dir,
            appdata_dir=cfg.satellite_appdata_dir,
            printer_filter=printer_filter,
            resin_filter=resin_filter,
            source_filter=source,
            limit=limit,
        )

    @mcp.tool(
        annotations=READ_ONLY_ANNOTATIONS,
        description=(
            "Diagnostic tool: dump live Windows UIA controls from ELEGOO SatelLite filtered by "
            "name/class/AutomationId substring or UIA ControlTypeName."
        ),
    )
    async def satellite_ui_dump(
        filter_text: str = "",
        control_type: str = "",
        max_depth: int = 18,
        limit: int = 150,
    ) -> dict[str, Any]:
        return await uia_worker.run(
            dump_live_ui_controls,
            filter_text=filter_text,
            control_type=control_type,
            max_depth=max_depth,
            limit=limit,
            worker_timeout_s=cfg.default_timeout_s,
        )

    @mcp.tool(
        annotations=READ_ONLY_ANNOTATIONS,
        description=(
            "Visual escape hatch: capture the ELEGOO SatelLite window to a PNG file for "
            "visual verification of 3D orientation or support placement."
        ),
    )
    async def satellite_screenshot(output_path: str | None = None) -> dict[str, Any]:
        return await uia_worker.run(
            capture_window_screenshot,
            cfg,
            output_path,
            worker_timeout_s=cfg.default_timeout_s,
        )

    # ------------------------------------------------------------------
    # Layer 1B: Controlled SatelLite GUI Actions
    # ------------------------------------------------------------------

    @mcp.tool(
        annotations=ACTION_ANNOTATIONS,
        description=(
            "Launch ELEGOO SatelLite (or attach if already running) and wait until its main UI is ready. "
            "Optionally pass an initial `.stl`, `.3mf`, or `.elesat` file path."
        ),
    )
    async def satellite_launch(
        file_path: str | None = None,
        wait_ready_s: float = 35.0,
    ) -> dict[str, Any]:
        return await uia_worker.run(
            launch_satellite_process,
            cfg,
            file_path=file_path,
            wait_ready_s=wait_ready_s,
            worker_timeout_s=wait_ready_s + 10.0,
        )

    @mcp.tool(
        annotations=ACTION_ANNOTATIONS,
        description=(
            "Dismiss an open SatelLite modal dialog (such as a startup restore prompt or export toast) "
            "by clicking a named button (e.g. 'No', 'Yes', 'OK', 'Cancel') or closing/escaping it."
        ),
    )
    async def satellite_dismiss_dialog(button_name: str = "") -> dict[str, Any]:
        return await uia_worker.run(
            dismiss_modal_dialog,
            button_name,
            worker_timeout_s=cfg.default_timeout_s,
        )

    @mcp.tool(
        annotations=ACTION_ANNOTATIONS,
        description="Switch the active printer profile in ELEGOO SatelLite's Prepare dock by name.",
    )
    async def satellite_select_printer(printer_name: str) -> dict[str, Any]:
        return await uia_worker.run(
            select_printer_profile,
            cfg,
            printer_name,
            worker_timeout_s=cfg.default_timeout_s,
        )

    @mcp.tool(
        annotations=ACTION_ANNOTATIONS,
        description="Switch the active resin profile in ELEGOO SatelLite's Prepare dock by name.",
    )
    async def satellite_select_resin(resin_name: str) -> dict[str, Any]:
        return await uia_worker.run(
            select_resin_profile,
            cfg,
            resin_name,
            worker_timeout_s=cfg.default_timeout_s,
        )

    @mcp.tool(
        annotations=ACTION_ANNOTATIONS,
        description=(
            "Import a 3D model or project (`.stl`, `.3mf`, `.obj`, `.step`, `.ply`, `.elesat`) "
            "onto the build plate, with optional placement mode ('auto', 'bottom', 'bottom_center', 'original')."
        ),
    )
    async def satellite_import_model(
        file_path: str,
        placement: Literal["auto", "bottom", "bottom_center", "original"] = "auto",
        check_quality: bool = False,
    ) -> dict[str, Any]:
        return await uia_worker.run(
            import_model_file,
            cfg,
            file_path,
            placement=placement,
            check_quality=check_quality,
            worker_timeout_s=45.0,
        )

    @mcp.tool(
        annotations=DESTRUCTIVE_ANNOTATIONS,
        description=(
            "Manage loaded parts in the Part List tree: 'select', 'delete', 'duplicate', 'rename', "
            "or 'clear_all' parts on the build plate."
        ),
    )
    async def satellite_manage_parts(
        action: Literal["select", "delete", "duplicate", "rename", "clear_all"],
        part_name: str = "",
        new_name: str = "",
    ) -> dict[str, Any]:
        return await uia_worker.run(
            manage_plate_parts,
            cfg,
            action,
            part_name=part_name,
            new_name=new_name,
            worker_timeout_s=cfg.default_timeout_s,
        )

    @mcp.tool(
        annotations=ACTION_ANNOTATIONS,
        description=(
            "Run SatelLite's built-in Auto Bottom-Plane Orientation and/or 2D Nesting Arrange "
            "on loaded parts, with optional part spacing and border distance in mm."
        ),
    )
    async def satellite_orient_and_arrange(
        part_name: str = "",
        auto_orient: bool = True,
        arrange: bool = True,
        part_interval_mm: float | None = None,
        border_distance_mm: float | None = None,
    ) -> dict[str, Any]:
        return await uia_worker.run(
            orient_and_arrange_parts,
            cfg,
            part_name=part_name,
            auto_orient=auto_orient,
            arrange=arrange,
            part_interval_mm=part_interval_mm,
            border_distance_mm=border_distance_mm,
            worker_timeout_s=60.0,
        )

    @mcp.tool(
        annotations=ACTION_ANNOTATIONS,
        description=(
            "Run SatelLite's Cavity Check on the loaded models and return the Cavity List table "
            "(optionally running 'Auto remove' after detection)."
        ),
    )
    async def satellite_cavity_check(
        check_type: Literal["Manual", "Auto"] = "Manual",
        max_cavities: int | None = None,
        auto_remove: bool = False,
    ) -> dict[str, Any]:
        return await uia_worker.run(
            run_cavity_check,
            cfg,
            check_type=check_type,
            max_cavities=max_cavities,
            auto_remove=auto_remove,
            worker_timeout_s=90.0,
        )

    @mcp.tool(
        annotations=ACTION_ANNOTATIONS,
        description=(
            "Open SatelLite's Support module, optionally select an EVO/Tree/custom `.satsup` "
            "support preset by name, and run 'Generate Auto Support'."
        ),
    )
    async def satellite_apply_supports(
        preset_name: str = "",
        part_name: str = "",
        clear_existing: bool = False,
        exit_support_mode: bool = True,
    ) -> dict[str, Any]:
        return await uia_worker.run(
            apply_auto_supports,
            cfg,
            preset_name=preset_name,
            part_name=part_name,
            clear_existing=clear_existing,
            exit_support_mode=exit_support_mode,
            worker_timeout_s=120.0,
        )

    @mcp.tool(
        annotations=ACTION_ANNOTATIONS,
        description=(
            "Trigger 'Slice' in ELEGOO SatelLite, wait for slicing to finish and switch to the "
            "Preview tab, and return layer count, thickness, printer, and resin telemetry."
        ),
    )
    async def satellite_slice(timeout_s: float = 180.0) -> dict[str, Any]:
        return await uia_worker.run(
            trigger_slice,
            cfg,
            timeout_s=timeout_s,
            worker_timeout_s=timeout_s + 15.0,
        )

    @mcp.tool(
        annotations=DESTRUCTIVE_ANNOTATIONS,
        description=(
            "Export the sliced `.goo` or `.ctb` file from SatelLite's Preview tab to `output_path` "
            "and automatically close the post-export completion modal."
        ),
    )
    async def satellite_export(
        output_path: str,
        overwrite: bool = False,
        timeout_s: float = 120.0,
    ) -> dict[str, Any]:
        return await uia_worker.run(
            export_sliced_file,
            cfg,
            output_path,
            overwrite=overwrite,
            timeout_s=timeout_s,
            worker_timeout_s=timeout_s + 15.0,
        )

    @mcp.tool(
        annotations=DESTRUCTIVE_ANNOTATIONS,
        description="Save the active SatelLite project to an `.elesat` file.",
    )
    async def satellite_save_project(
        output_path: str | None = None,
        overwrite: bool = False,
    ) -> dict[str, Any]:
        return await uia_worker.run(
            save_project_file,
            output_path,
            overwrite=overwrite,
            worker_timeout_s=cfg.default_timeout_s,
        )

    # ------------------------------------------------------------------
    # Layer 2 (Optional): UVtools CLI (`UVtoolsCmd`) Slice Analysis & Patching
    # ------------------------------------------------------------------

    @mcp.tool(
        annotations=READ_ONLY_ANNOTATIONS,
        description=(
            "Read `.goo` / `.ctb` sliced file metadata and exposure/lift/wait parameters in <1s "
            "using UVtoolsCmd `--partial-mode`."
        ),
    )
    async def slice_inspect(file_path: str) -> dict[str, Any]:
        return await uv_runner.inspect_slice(file_path)

    @mcp.tool(
        annotations=READ_ONLY_ANNOTATIONS,
        description=(
            "Run UVtoolsCmd per-layer issue analysis on a `.goo` / `.ctb` file to detect "
            "islands, suction cups, resin traps, overhangs, empty layers, and touching bounds."
        ),
    )
    async def slice_analyze(
        file_path: str,
        islands: bool = True,
        suction_cups: bool = True,
        resin_traps: bool = True,
        overhangs: bool = False,
        empty_layers: bool = True,
        touching_bounds: bool = True,
        timeout_s: float = 180.0,
    ) -> dict[str, Any]:
        return await uv_runner.analyze_slice(
            file_path,
            islands=islands,
            suction_cups=suction_cups,
            resin_traps=resin_traps,
            overhangs=overhangs,
            empty_layers=empty_layers,
            touching_bounds=touching_bounds,
            timeout_s=timeout_s,
        )

    @mcp.tool(
        annotations=DESTRUCTIVE_ANNOTATIONS,
        description=(
            "Auto-repair islands, resin traps, suction cups, and empty layers on a sliced "
            "`.goo` / `.ctb` file using UVtoolsCmd `OperationRepairLayers` (writes `<stem>_fixed` by default)."
        ),
    )
    async def slice_fix(
        file_path: str,
        output_path: str | None = None,
        overwrite: bool = False,
        repair_islands: bool = True,
        repair_resin_traps: bool = True,
        repair_suction_cups: bool = True,
        remove_empty_layers: bool = False,
        timeout_s: float = 300.0,
    ) -> dict[str, Any]:
        return await uv_runner.fix_slice(
            file_path,
            output_path=output_path,
            overwrite=overwrite,
            repair_islands=repair_islands,
            repair_resin_traps=repair_resin_traps,
            repair_suction_cups=repair_suction_cups,
            remove_empty_layers=remove_empty_layers,
            timeout_s=timeout_s,
        )

    @mcp.tool(
        annotations=DESTRUCTIVE_ANNOTATIONS,
        description=(
            "Patch exposure, bottom exposure, lift/retract speeds, wait times, or light PWM "
            "directly on a `.goo` / `.ctb` file via UVtoolsCmd without reopening the slicer."
        ),
    )
    async def slice_patch_params(
        file_path: str,
        properties: dict[str, str | int | float],
        output_path: str | None = None,
        overwrite: bool = False,
    ) -> dict[str, Any]:
        return await uv_runner.patch_params(
            file_path,
            properties,
            output_path=output_path,
            overwrite=overwrite,
        )

    @mcp.tool(
        annotations=DESTRUCTIVE_ANNOTATIONS,
        description="Convert a sliced resin file between MSLA formats (e.g., `goo`, `ctb`, `sl1`, `prz`).",
    )
    async def slice_convert(
        file_path: str,
        target_format: str,
        output_path: str | None = None,
    ) -> dict[str, Any]:
        return await uv_runner.convert_slice(
            file_path,
            target_format,
            output_path=output_path,
        )

    return mcp
