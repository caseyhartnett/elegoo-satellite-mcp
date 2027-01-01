"""MCPServer definition and tool registrations for `elegoo-satellite-mcp`."""

from __future__ import annotations

from typing import Annotated, Any, Final

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations
from pydantic import Field

from elegoo_satellite_mcp import __version__
from elegoo_satellite_mcp.config import AppConfig
from elegoo_satellite_mcp.profiles.reader import list_local_devices, list_local_profiles
from elegoo_satellite_mcp.types import (
    BooleanOperation,
    CalibrationModelSource,
    CavityCheckType,
    DeviceListResult,
    ImportPlacement,
    LabelAlignment,
    LabelDirection,
    MeasureType,
    MergeSplitAction,
    ModelsScope,
    PartAction,
    PreferenceSection,
    ProfileListResult,
    ProfileSourceFilter,
    RemoteNetworkMode,
    RemotePrintMode,
    TransformMode,
)
from elegoo_satellite_mcp.uia.actions import (
    apply_auto_supports,
    dismiss_modal_dialog,
    export_sliced_file,
    import_model_file,
    manage_plate_parts,
    orient_and_arrange_parts,
    remote_print_sliced_file,
    run_cavity_check,
    save_project_file,
    select_printer_profile,
    select_resin_profile,
    trigger_slice,
)
from elegoo_satellite_mcp.uia.actions_extended import (
    boolean_parts,
    configure_holes_tool,
    configure_label_tool,
    configure_resin_calibration,
    cut_part,
    duplicate_part_array,
    hollow_part,
    manage_preferences,
    manage_slice_settings,
    manage_support_settings,
    measure_parts,
    merge_or_split_parts,
    read_device_details,
    repair_part_mesh,
    run_collision_check,
    transform_part,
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

READ_ONLY_ANNOTATIONS: Final[ToolAnnotations] = ToolAnnotations(
    read_only_hint=True,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=False,
)

ACTION_ANNOTATIONS: Final[ToolAnnotations] = ToolAnnotations(
    read_only_hint=False,
    destructive_hint=False,
    idempotent_hint=False,
    open_world_hint=False,
)

DESTRUCTIVE_ANNOTATIONS: Final[ToolAnnotations] = ToolAnnotations(
    read_only_hint=False,
    destructive_hint=True,
    idempotent_hint=False,
    open_world_hint=False,
)


def create_mcp_server(config: AppConfig | None = None) -> MCPServer:
    """Create and configure the ``elegoo-satellite-mcp`` :class:`MCPServer` instance.

    Registers all 41 MCP tools across three layers:
    - Layer 1A: Read-only SatelLite UIA inspection, offline profile/device search, device
      details, and screenshots.
    - Layer 1B: Modal-safe SatelLite GUI macro actions (launch, import, transform, duplicate,
      orient/arrange, hollow, holes, repair, cut, boolean, merge/split, label, measure,
      collision/cavity checks, live slice & support advanced settings, slice, export,
      remote printing, save).
    - Layer 2: Optional ``UVtoolsCmd`` offline slice inspection, analysis, repair,
      parameter patching, and format conversion.

    Args:
        config: Optional explicit configuration. Defaults to :meth:`AppConfig.load`.

    Returns:
        Configured :class:`MCPServer` ready to run over ``stdio`` or another transport.
    """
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
        """Run local SatelLite, desktop UIA, privilege, language, and UVtools diagnostics."""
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
        """Return running status, active tab, project title, and open blocking modals."""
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
        """Return a complete structured telemetry and part-list snapshot of the active plate."""
        return await uia_worker.run(read_live_plate_state, cfg, worker_timeout_s=cfg.default_timeout_s)

    @mcp.tool(
        annotations=READ_ONLY_ANNOTATIONS,
        description=(
            "Search local user and built-in ELEGOO SatelLite resin/machine `.data` profiles offline "
            "(returns exposure times, lift/retract speeds, layer thickness, and display resolution)."
        ),
    )
    async def satellite_list_profiles(
        printer_filter: Annotated[
            str,
            Field(description="Case-insensitive substring matched against printer name."),
        ] = "",
        resin_filter: Annotated[
            str,
            Field(description="Case-insensitive substring matched against profile name or resin type."),
        ] = "",
        source: Annotated[
            ProfileSourceFilter,
            Field(description="Profile source directory to scan: 'all', 'user', or 'builtin'."),
        ] = "all",
        limit: Annotated[
            int,
            Field(ge=1, le=250, description="Maximum number of matching profiles to return (1-250)."),
        ] = 40,
    ) -> ProfileListResult:
        """Search local VoxelDance `.data` resin and machine profiles offline."""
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
            "List configured LAN printers from ELEGOO SatelLite's local DeviceData/devices.json "
            "offline (returns row_index, name, brand, model, serial_number, and IP address)."
        ),
    )
    async def satellite_list_devices(
        query: Annotated[
            str,
            Field(
                description="Optional case-insensitive substring matched against printer name, model, serial number, or IP.",
            ),
        ] = "",
    ) -> DeviceListResult:
        """List configured LAN printers saved in SatelLite's local device registry."""
        return list_local_devices(appdata_dir=cfg.satellite_appdata_dir, query=query)

    @mcp.tool(
        annotations=READ_ONLY_ANNOTATIONS,
        description=(
            "Diagnostic tool: dump live Windows UIA controls from ELEGOO SatelLite filtered by "
            "name/class/AutomationId substring or UIA ControlTypeName."
        ),
    )
    async def satellite_ui_dump(
        filter_text: Annotated[
            str,
            Field(description="Case-insensitive substring matched against Name, ClassName, AutomationId, or value."),
        ] = "",
        control_type: Annotated[
            str,
            Field(description="Optional UIA ControlTypeName filter (e.g., 'ButtonControl', 'ComboBoxControl')."),
        ] = "",
        max_depth: Annotated[
            int,
            Field(ge=1, le=28, description="Maximum UIA tree depth to traverse (1-28)."),
        ] = 18,
        limit: Annotated[
            int,
            Field(ge=1, le=500, description="Maximum number of matched controls to return (1-500)."),
        ] = 150,
    ) -> dict[str, Any]:
        """Dump flattened live Windows UIA controls from ELEGOO SatelLite."""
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
    async def satellite_screenshot(
        output_path: Annotated[
            str | None,
            Field(description="Optional PNG destination path; defaults to a timestamped file in screenshot_dir."),
        ] = None,
    ) -> dict[str, Any]:
        """Capture the ELEGOO SatelLite window to a PNG file."""
        return await uia_worker.run(
            capture_window_screenshot,
            cfg,
            output_path,
            worker_timeout_s=cfg.default_timeout_s,
        )

    @mcp.tool(
        annotations=READ_ONLY_ANNOTATIONS,
        description=(
            "Read live printer details (name, brand, model, resolution, IP, SDCP protocol/firmware "
            "version, light board temp, and resin tank temp) when SatelLite's Device Details view is open."
        ),
    )
    async def satellite_device_details() -> dict[str, Any]:
        """Read printer metadata and live temperatures from SatelLite's Device Details view."""
        return await uia_worker.run(
            read_device_details,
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
        file_path: Annotated[
            str | None,
            Field(description="Optional model or project file (.stl, .3mf, .elesat) to open on startup."),
        ] = None,
        wait_ready_s: Annotated[
            float,
            Field(gt=0, description="Maximum seconds to wait for SatelLite's main ribbon UI to initialize."),
        ] = 35.0,
    ) -> dict[str, Any]:
        """Launch ELEGOO SatelLite or attach to an already-running instance."""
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
    async def satellite_dismiss_dialog(
        button_name: Annotated[
            str,
            Field(description="Optional button label to click (e.g., 'No', 'Yes', 'OK', 'Cancel'); empty closes/escapes."),
        ] = "",
    ) -> dict[str, Any]:
        """Dismiss an open SatelLite modal dialog."""
        return await uia_worker.run(
            dismiss_modal_dialog,
            button_name,
            worker_timeout_s=cfg.default_timeout_s,
        )

    @mcp.tool(
        annotations=ACTION_ANNOTATIONS,
        description="Switch the active printer profile in ELEGOO SatelLite's Prepare dock by name.",
    )
    async def satellite_select_printer(
        printer_name: Annotated[
            str,
            Field(min_length=1, description="Exact or substring name of a printer profile in the Prepare dropdown."),
        ],
    ) -> dict[str, Any]:
        """Switch the active printer profile on the Prepare tab."""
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
    async def satellite_select_resin(
        resin_name: Annotated[
            str,
            Field(min_length=1, description="Exact or substring name of a resin profile in the Prepare dropdown."),
        ],
    ) -> dict[str, Any]:
        """Switch the active resin profile on the Prepare tab."""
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
        file_path: Annotated[
            str,
            Field(min_length=1, description="Local path to the 3D model or project file to import."),
        ],
        placement: Annotated[
            ImportPlacement,
            Field(description="Model placement mode: 'auto', 'bottom', 'bottom_center', or 'original'."),
        ] = "auto",
        check_quality: Annotated[
            bool,
            Field(description="Enable SatelLite's 'Check Model Quality' option during import."),
        ] = False,
    ) -> dict[str, Any]:
        """Import a 3D model or project file onto the build plate."""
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
        action: Annotated[
            PartAction,
            Field(description="Part action: 'select', 'delete', 'duplicate', 'rename', or 'clear_all'."),
        ],
        part_name: Annotated[
            str,
            Field(description="Exact or substring name of the target part (defaults to the first part if omitted)."),
        ] = "",
        new_name: Annotated[
            str,
            Field(description="New part name (required when action='rename')."),
        ] = "",
    ) -> dict[str, Any]:
        """Manage loaded parts in SatelLite's Part List tree."""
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
            "on loaded parts, with optional spacing, Z-reserve, scope, rotation step, and centering."
        ),
    )
    async def satellite_orient_and_arrange(
        part_name: Annotated[
            str,
            Field(description="Optional part name to select first (defaults to first loaded part)."),
        ] = "",
        auto_orient: Annotated[
            bool,
            Field(description="Run Auto Bottom-Plane Orientation before arranging."),
        ] = True,
        arrange: Annotated[
            bool,
            Field(description="Run 2D Nesting plate arrangement."),
        ] = True,
        part_interval_mm: Annotated[
            float | None,
            Field(ge=0, description="Optional minimum spacing between adjacent parts in millimeters."),
        ] = None,
        border_distance_mm: Annotated[
            float | None,
            Field(ge=0, description="Optional minimum margin from the build plate edges in millimeters."),
        ] = None,
        reserved_z_mm: Annotated[
            float | None,
            Field(ge=0, description="Optional reserved Z-axis distance in millimeters."),
        ] = None,
        models_scope: Annotated[
            ModelsScope,
            Field(description="Arrange scope: 'all' (All Models) or 'selected' (Selected Models)."),
        ] = "all",
        z_rotation_step: Annotated[
            str,
            Field(description="Optional Z-axis rotation step dropdown option (e.g., 'No rotation', '20°')."),
        ] = "",
        move_to_center: Annotated[
            bool | None,
            Field(description="Optional toggle for 'Move to center after nesting'."),
        ] = None,
    ) -> dict[str, Any]:
        """Run Auto Bottom-Plane Orientation and/or 2D Nesting Arrange."""
        return await uia_worker.run(
            orient_and_arrange_parts,
            cfg,
            part_name=part_name,
            auto_orient=auto_orient,
            arrange=arrange,
            part_interval_mm=part_interval_mm,
            border_distance_mm=border_distance_mm,
            reserved_z_mm=reserved_z_mm,
            models_scope=models_scope,
            z_rotation_step=z_rotation_step,
            move_to_center=move_to_center,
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
        check_type: Annotated[
            CavityCheckType,
            Field(description="Cavity Check mode: 'Manual' or 'Auto'."),
        ] = "Manual",
        max_cavities: Annotated[
            int | None,
            Field(ge=1, description="Optional maximum cavity count threshold."),
        ] = None,
        auto_remove: Annotated[
            bool,
            Field(description="Click 'Auto remove' after cavity detection completes."),
        ] = False,
    ) -> dict[str, Any]:
        """Run Cavity Check on loaded models and return detected cavities."""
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
        preset_name: Annotated[
            str,
            Field(description="Optional exact or substring name of an EVO/Tree/custom .satsup preset."),
        ] = "",
        part_name: Annotated[
            str,
            Field(description="Optional part name to select before entering Support mode."),
        ] = "",
        clear_existing: Annotated[
            bool,
            Field(description="Delete all existing supports before generating new auto-supports."),
        ] = False,
        exit_support_mode: Annotated[
            bool,
            Field(description="Exit Support mode ('Back') after auto-support generation completes."),
        ] = True,
    ) -> dict[str, Any]:
        """Generate automatic supports using an EVO, Tree, or custom `.satsup` preset."""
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
    async def satellite_slice(
        timeout_s: Annotated[
            float,
            Field(gt=0, description="Maximum seconds to wait for slicing and Preview telemetry."),
        ] = 180.0,
    ) -> dict[str, Any]:
        """Slice the active build plate and return Preview telemetry."""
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
        output_path: Annotated[
            str,
            Field(min_length=1, description="Destination path for the exported .goo or .ctb file."),
        ],
        overwrite: Annotated[
            bool,
            Field(description="Allow overwriting an existing file at output_path."),
        ] = False,
        timeout_s: Annotated[
            float,
            Field(gt=0, description="Maximum seconds to wait for export completion."),
        ] = 120.0,
    ) -> dict[str, Any]:
        """Export the sliced file from Preview and dismiss the completion modal."""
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
        description=(
            "Open SatelLite's 'Remote printing' dialog from the Preview tab (or reuse it if already open), "
            "select a LAN or WAN printer by name/model/SN/IP/index, choose 'print_now' or 'send_only', "
            "and click 'Send to print' (or pass send=False to dry-run and check printer readiness)."
        ),
    )
    async def satellite_remote_print(
        device: Annotated[
            str,
            Field(
                description=(
                    "Target printer name, model, serial number, or IP (e.g., 'Resin One', "
                    "'Saturn 4 Ultra 16K'). Omit when only one printer is listed to auto-select it."
                ),
            ),
        ] = "",
        device_index: Annotated[
            int | None,
            Field(
                ge=0,
                description="Optional 0-based row index in the Remote Printing device table.",
            ),
        ] = None,
        mode: Annotated[
            RemotePrintMode,
            Field(description="Remote transfer mode: 'print_now' (Print now) or 'send_only' (Send file only)."),
        ] = "print_now",
        network_mode: Annotated[
            RemoteNetworkMode,
            Field(description="Device list tab to use: 'lan' (LAN devices) or 'wan' (WAN devices)."),
        ] = "lan",
        send: Annotated[
            bool,
            Field(
                description=(
                    "Click 'Send to print' after selecting the device and mode. Set False to dry-run "
                    "and inspect whether 'Send to print' is enabled (printer idle and ready)."
                ),
            ),
        ] = True,
        refresh: Annotated[
            bool,
            Field(description="Click the Remote Printing dialog's Refresh button before reading devices."),
        ] = False,
        confirm_print_prompt: Annotated[
            bool,
            Field(
                description=(
                    "Automatically confirm SatelLite's pre-print preparation prompt ('Print Now') "
                    "when mode='print_now'. Set False to pause and inspect the confirmation dialog."
                ),
            ),
        ] = True,
        overwrite_existing: Annotated[
            bool,
            Field(description="Automatically overwrite if a file with the same name already exists on the printer."),
        ] = False,
        close_dialog: Annotated[
            bool,
            Field(description="Close the Remote Printing dialog afterwards when send=False or on pre-send errors."),
        ] = True,
        timeout_s: Annotated[
            float,
            Field(gt=0, description="Maximum seconds to wait for remote file transfer/confirmation."),
        ] = 120.0,
    ) -> dict[str, Any]:
        """Select a printer in SatelLite's Remote Printing dialog and send/start the print job."""
        return await uia_worker.run(
            remote_print_sliced_file,
            cfg,
            device=device,
            device_index=device_index,
            mode=mode,
            network_mode=network_mode,
            send=send,
            refresh=refresh,
            confirm_print_prompt=confirm_print_prompt,
            overwrite_existing=overwrite_existing,
            close_dialog=close_dialog,
            timeout_s=timeout_s,
            worker_timeout_s=(timeout_s + 15.0) if send else 45.0,
        )

    @mcp.tool(
        annotations=DESTRUCTIVE_ANNOTATIONS,
        description="Save the active SatelLite project to an `.elesat` file.",
    )
    async def satellite_save_project(
        output_path: Annotated[
            str | None,
            Field(description="Optional destination .elesat path (triggers Save As); None performs in-place Save."),
        ] = None,
        overwrite: Annotated[
            bool,
            Field(description="Allow overwriting an existing .elesat file at output_path."),
        ] = False,
    ) -> dict[str, Any]:
        """Save the active SatelLite project to an `.elesat` file."""
        return await uia_worker.run(
            save_project_file,
            output_path,
            overwrite=overwrite,
            worker_timeout_s=cfg.default_timeout_s,
        )

    @mcp.tool(
        annotations=ACTION_ANNOTATIONS,
        description=(
            "Transform a loaded part via SatelLite's Move, Rotate, Scale, or Mirror panel "
            "(absolute/relative XYZ, Place on Build Plate, Center, Clear Rotation, Uniform/Fit Scale, Mirror)."
        ),
    )
    async def satellite_transform(
        mode: Annotated[
            TransformMode,
            Field(description="Transform panel mode: 'move', 'rotate', 'scale', or 'mirror'."),
        ],
        part_name: Annotated[
            str,
            Field(description="Optional part name to select first (defaults to first loaded part)."),
        ] = "",
        x: Annotated[
            float | None,
            Field(description="Target X value (mm for move/scale-size, degrees for rotate, percent for scale)."),
        ] = None,
        y: Annotated[
            float | None,
            Field(description="Target Y value (mm for move/scale-size, degrees for rotate, percent for scale)."),
        ] = None,
        z: Annotated[
            float | None,
            Field(description="Target Z value (mm for move/scale-size, degrees for rotate, percent for scale)."),
        ] = None,
        relative: Annotated[
            bool,
            Field(description="For mode='move', apply x/y/z as relative dX/dY/dZ offsets instead of absolute coordinates."),
        ] = False,
        place_on_plate: Annotated[
            bool,
            Field(description="For mode='move', click 'Place on Build Plate'."),
        ] = False,
        center_on_plate: Annotated[
            bool,
            Field(description="For mode='move', click 'Move to Build Plate Center'."),
        ] = False,
        clear_rotation: Annotated[
            bool,
            Field(description="For mode='rotate', click 'Clear Rotation' before applying new angles."),
        ] = False,
        scale_by_size_mm: Annotated[
            bool,
            Field(description="For mode='scale', interpret x/y/z as target mm sizes instead of percentages."),
        ] = False,
        uniform: Annotated[
            bool | None,
            Field(description="For mode='scale', set the 'Uniform Scale' checkbox."),
        ] = None,
        scale_to_fit: Annotated[
            bool,
            Field(description="For mode='scale', click 'Scale to Fit' to maximize within build volume."),
        ] = False,
        make_copy: Annotated[
            bool | None,
            Field(description="For mode='mirror', set the 'Make Copy' checkbox."),
        ] = None,
        close_panel: Annotated[
            bool,
            Field(description="Close the transform panel after applying."),
        ] = True,
    ) -> dict[str, Any]:
        """Run Move, Rotate, Scale, or Mirror on a loaded part."""
        return await uia_worker.run(
            transform_part,
            cfg,
            mode,
            part_name=part_name,
            x=x,
            y=y,
            z=z,
            relative=relative,
            place_on_plate=place_on_plate,
            center_on_plate=center_on_plate,
            clear_rotation=clear_rotation,
            scale_by_size_mm=scale_by_size_mm,
            uniform=uniform,
            scale_to_fit=scale_to_fit,
            make_copy=make_copy,
            close_panel=close_panel,
            worker_timeout_s=45.0,
        )

    @mcp.tool(
        annotations=ACTION_ANNOTATIONS,
        description=(
            "Duplicate a loaded part using SatelLite's Duplicate Parts panel: total copy count, "
            "'Fit in platform' auto-fill, or an X/Y/Z grid array with configurable millimeter gaps."
        ),
    )
    async def satellite_duplicate_array(
        part_name: Annotated[
            str,
            Field(description="Optional part name to select first (defaults to first loaded part)."),
        ] = "",
        total_copies: Annotated[
            int | None,
            Field(ge=1, description="Total number of copies to create."),
        ] = None,
        fit_in_platform: Annotated[
            bool | None,
            Field(description="Toggle 'Fit in platform' to auto-fill the build plate with copies."),
        ] = None,
        count_x: Annotated[
            int | None,
            Field(ge=1, description="Grid copy count along the X axis."),
        ] = None,
        count_y: Annotated[
            int | None,
            Field(ge=1, description="Grid copy count along the Y axis."),
        ] = None,
        count_z: Annotated[
            int | None,
            Field(ge=1, description="Grid copy count along the Z axis."),
        ] = None,
        gap_x_mm: Annotated[
            float | None,
            Field(ge=0, description="Spacing gap along X in millimeters."),
        ] = None,
        gap_y_mm: Annotated[
            float | None,
            Field(ge=0, description="Spacing gap along Y in millimeters."),
        ] = None,
        gap_z_mm: Annotated[
            float | None,
            Field(ge=0, description="Spacing gap along Z in millimeters."),
        ] = None,
    ) -> dict[str, Any]:
        """Duplicate a part by count, platform auto-fill, or XYZ grid array."""
        return await uia_worker.run(
            duplicate_part_array,
            cfg,
            part_name=part_name,
            total_copies=total_copies,
            fit_in_platform=fit_in_platform,
            count_x=count_x,
            count_y=count_y,
            count_z=count_z,
            gap_x_mm=gap_x_mm,
            gap_y_mm=gap_y_mm,
            gap_z_mm=gap_z_mm,
            worker_timeout_s=60.0,
        )

    @mcp.tool(
        annotations=ACTION_ANNOTATIONS,
        description=(
            "Hollow a loaded model in SatelLite with configurable wall thickness, accuracy, "
            "hollow type, and optional internal infill structure (type, dimensions, support radius)."
        ),
    )
    async def satellite_hollow(
        part_name: Annotated[
            str,
            Field(description="Optional part name to select first (defaults to first loaded part)."),
        ] = "",
        wall_thickness_mm: Annotated[
            float | None,
            Field(gt=0, description="Hollow wall thickness in millimeters (e.g., 2.0)."),
        ] = None,
        accuracy_mm: Annotated[
            float | None,
            Field(gt=0, description="Hollow mesh accuracy in millimeters."),
        ] = None,
        hollow_type: Annotated[
            str,
            Field(description="Optional Hollow type dropdown option (e.g., 'Inside Hollow')."),
        ] = "",
        infill_enabled: Annotated[
            bool | None,
            Field(description="Enable or disable internal infill structure generation."),
        ] = None,
        infill_type: Annotated[
            str,
            Field(description="Optional Fill Structure Type dropdown option (e.g., 'BCC')."),
        ] = "",
        infill_size_mm: Annotated[
            float | None,
            Field(gt=0, description="Optional Fill Structure Dimensions in millimeters."),
        ] = None,
        support_radius_mm: Annotated[
            float | None,
            Field(gt=0, description="Optional internal infill Support Radius in millimeters."),
        ] = None,
    ) -> dict[str, Any]:
        """Hollow a loaded part with optional internal lattice infill."""
        return await uia_worker.run(
            hollow_part,
            cfg,
            part_name=part_name,
            wall_thickness_mm=wall_thickness_mm,
            accuracy_mm=accuracy_mm,
            hollow_type=hollow_type,
            infill_enabled=infill_enabled,
            infill_type=infill_type,
            infill_size_mm=infill_size_mm,
            support_radius_mm=support_radius_mm,
            worker_timeout_s=110.0,
        )

    @mcp.tool(
        annotations=ACTION_ANNOTATIONS,
        description=(
            "Open and configure SatelLite's Perforator (drain holes) panel parameters "
            "(edge count, hole form, protrusion length, outer/inner radii, keep pin, remove hole)."
        ),
    )
    async def satellite_holes(
        part_name: Annotated[
            str,
            Field(description="Optional part name to select before opening Perforator."),
        ] = "",
        edge_number: Annotated[
            int | None,
            Field(ge=3, description="Polygon edge count for circular drain holes."),
        ] = None,
        hole_form: Annotated[
            str,
            Field(description="Optional Hole Form dropdown option (e.g., 'Hole')."),
        ] = "",
        protrusion_length_mm: Annotated[
            float | None,
            Field(gt=0, description="Hole depth / protrusion length in millimeters."),
        ] = None,
        outer_radius_mm: Annotated[
            float | None,
            Field(gt=0, description="Outer circle radius in millimeters."),
        ] = None,
        inner_radius_mm: Annotated[
            float | None,
            Field(gt=0, description="Inner circle radius in millimeters."),
        ] = None,
        keep_hole_pin: Annotated[
            bool | None,
            Field(description="Toggle 'Keep Hole Pin'."),
        ] = None,
        remove_hole: Annotated[
            bool | None,
            Field(description="Toggle 'Remove Hole' mode."),
        ] = None,
        apply: Annotated[
            bool,
            Field(description="Click 'OK' to commit any holes placed on the model."),
        ] = False,
        close_panel: Annotated[
            bool,
            Field(description="Close the Perforator panel after configuring/applying."),
        ] = False,
    ) -> dict[str, Any]:
        """Configure SatelLite's Perforator drain-hole panel."""
        return await uia_worker.run(
            configure_holes_tool,
            cfg,
            part_name=part_name,
            edge_number=edge_number,
            hole_form=hole_form,
            protrusion_length_mm=protrusion_length_mm,
            outer_radius_mm=outer_radius_mm,
            inner_radius_mm=inner_radius_mm,
            keep_hole_pin=keep_hole_pin,
            remove_hole=remove_hole,
            apply=apply,
            close_panel=close_panel,
            worker_timeout_s=60.0,
        )

    @mcp.tool(
        annotations=ACTION_ANNOTATIONS,
        description=(
            "Run SatelLite's Automatic Mesh Repair on a loaded part and return structured "
            "Before/After diagnostics (vertices, triangles, shells, bad edges, holes, normals, intersections)."
        ),
    )
    async def satellite_repair_mesh(
        part_name: Annotated[
            str,
            Field(description="Optional part name to select first (defaults to first loaded part)."),
        ] = "",
        apply: Annotated[
            bool,
            Field(description="Click 'OK' to apply the repair (False inspects mesh health without saving)."),
        ] = True,
    ) -> dict[str, Any]:
        """Run Automatic Mesh Repair and return Before/After mesh diagnostics."""
        return await uia_worker.run(
            repair_part_mesh,
            cfg,
            part_name=part_name,
            apply=apply,
            worker_timeout_s=75.0,
        )

    @mcp.tool(
        annotations=DESTRUCTIVE_ANNOTATIONS,
        description=(
            "Cut a loaded model along an X, Y, or Z plane using SatelLite's Cut (SectionCut) "
            "panel with configurable plane offsets, angles, original retention, and plane boundary."
        ),
    )
    async def satellite_cut(
        part_name: Annotated[
            str,
            Field(description="Optional part name to select first (defaults to first loaded part)."),
        ] = "",
        models_scope: Annotated[
            ModelsScope,
            Field(description="Cut scope: 'selected' (Selected Models) or 'all' (All Models)."),
        ] = "selected",
        axis: Annotated[
            str,
            Field(description="Primary cutting plane axis to activate: 'X', 'Y', or 'Z'."),
        ] = "Z",
        offset_x_mm: Annotated[
            float | None,
            Field(description="Cutting plane X offset in millimeters."),
        ] = None,
        offset_y_mm: Annotated[
            float | None,
            Field(description="Cutting plane Y offset in millimeters."),
        ] = None,
        offset_z_mm: Annotated[
            float | None,
            Field(description="Cutting plane Z offset in millimeters."),
        ] = None,
        angle_x_deg: Annotated[
            float | None,
            Field(description="Cutting plane X rotation angle in degrees."),
        ] = None,
        angle_y_deg: Annotated[
            float | None,
            Field(description="Cutting plane Y rotation angle in degrees."),
        ] = None,
        angle_z_deg: Annotated[
            float | None,
            Field(description="Cutting plane Z rotation angle in degrees."),
        ] = None,
        remove_original: Annotated[
            bool | None,
            Field(description="Toggle 'Remove Original Model' after cutting."),
        ] = None,
        use_boundary: Annotated[
            bool | None,
            Field(description="Toggle 'Use plane boundary' to limit the cutting plane size."),
        ] = None,
        plane_size_x_mm: Annotated[
            float | None,
            Field(gt=0, description="Cutting plane boundary X size in millimeters."),
        ] = None,
        plane_size_y_mm: Annotated[
            float | None,
            Field(gt=0, description="Cutting plane boundary Y size in millimeters."),
        ] = None,
        apply: Annotated[
            bool,
            Field(description="Click 'Apply' to execute the planar cut."),
        ] = True,
    ) -> dict[str, Any]:
        """Cut a model along an offset/angled plane using SatelLite's Cut panel."""
        return await uia_worker.run(
            cut_part,
            cfg,
            part_name=part_name,
            models_scope=models_scope,
            axis=axis,
            offset_x_mm=offset_x_mm,
            offset_y_mm=offset_y_mm,
            offset_z_mm=offset_z_mm,
            angle_x_deg=angle_x_deg,
            angle_y_deg=angle_y_deg,
            angle_z_deg=angle_z_deg,
            remove_original=remove_original,
            use_boundary=use_boundary,
            plane_size_x_mm=plane_size_x_mm,
            plane_size_y_mm=plane_size_y_mm,
            apply=apply,
            worker_timeout_s=75.0,
        )

    @mcp.tool(
        annotations=DESTRUCTIVE_ANNOTATIONS,
        description=(
            "Run a Boolean Operation ('unite', 'subtract_a_from_b', 'subtract_b_from_a', "
            "or 'intersect') between two loaded parts in SatelLite."
        ),
    )
    async def satellite_boolean(
        operation: Annotated[
            BooleanOperation,
            Field(description="Boolean operation: 'unite', 'subtract_a_from_b', 'subtract_b_from_a', or 'intersect'."),
        ],
        part_a: Annotated[
            str,
            Field(description="Name of Part A in the Boolean dropdown (defaults to current selection)."),
        ] = "",
        part_b: Annotated[
            str,
            Field(description="Name of Part B in the Boolean dropdown (defaults to current selection)."),
        ] = "",
        new_part_name: Annotated[
            str,
            Field(description="Optional output name for the resulting part."),
        ] = "",
        retain_original: Annotated[
            bool,
            Field(description="Keep the original Part A and Part B meshes after the boolean operation."),
        ] = False,
    ) -> dict[str, Any]:
        """Run a Boolean Unite, Subtract, or Intersect operation between two parts."""
        return await uia_worker.run(
            boolean_parts,
            cfg,
            operation,
            part_a=part_a,
            part_b=part_b,
            new_part_name=new_part_name,
            retain_original=retain_original,
            worker_timeout_s=75.0,
        )

    @mcp.tool(
        annotations=DESTRUCTIVE_ANNOTATIONS,
        description=(
            "Run SatelLite's Merge (combine selected models) or Split (separate disconnected "
            "mesh shells) action and confirm whether to retain the original models."
        ),
    )
    async def satellite_merge_or_split(
        action: Annotated[
            MergeSplitAction,
            Field(description="Toolbar operation: 'merge' or 'split'."),
        ],
        part_name: Annotated[
            str,
            Field(description="Optional part name to select first (recommended for 'split')."),
        ] = "",
        retain_original: Annotated[
            bool,
            Field(description="Answer 'Yes' (retain original models) vs 'No' (replace originals) in the prompt."),
        ] = False,
    ) -> dict[str, Any]:
        """Merge selected models or split a multi-shell mesh into separate parts."""
        return await uia_worker.run(
            merge_or_split_parts,
            cfg,
            action,
            part_name=part_name,
            retain_original=retain_original,
            worker_timeout_s=60.0,
        )

    @mcp.tool(
        annotations=ACTION_ANNOTATIONS,
        description=(
            "Open and configure SatelLite's Label Part panel (emboss/engrave text, font, size, "
            "bold/italic, alignment, depth, and Inside/Outside direction)."
        ),
    )
    async def satellite_label(
        part_name: Annotated[
            str,
            Field(description="Optional part name to select before opening Label Part."),
        ] = "",
        text: Annotated[
            str,
            Field(description="Label text string to enter."),
        ] = "",
        use_part_name: Annotated[
            bool,
            Field(description="Click 'Part Name' to auto-fill the label with the selected part's name."),
        ] = False,
        font: Annotated[
            str,
            Field(description="Optional font family name."),
        ] = "",
        font_size: Annotated[
            str,
            Field(description="Optional font size dropdown value."),
        ] = "",
        bold: Annotated[
            bool | None,
            Field(description="Toggle bold text formatting."),
        ] = None,
        italic: Annotated[
            bool | None,
            Field(description="Toggle italic text formatting."),
        ] = None,
        alignment: Annotated[
            LabelAlignment | None,
            Field(description="Optional horizontal alignment: 'left', 'center', or 'right'."),
        ] = None,
        depth_mm: Annotated[
            float | None,
            Field(gt=0, description="Emboss/engrave depth in millimeters."),
        ] = None,
        direction: Annotated[
            LabelDirection | None,
            Field(description="Label direction: 'Inside' (engrave) or 'Outside' (emboss)."),
        ] = None,
        apply: Annotated[
            bool,
            Field(description="Click 'Apply' to commit a positioned label."),
        ] = False,
        close_panel: Annotated[
            bool,
            Field(description="Close the Label Part panel afterwards."),
        ] = False,
    ) -> dict[str, Any]:
        """Configure SatelLite's Label Part text emboss/engrave panel."""
        return await uia_worker.run(
            configure_label_tool,
            cfg,
            part_name=part_name,
            text=text,
            use_part_name=use_part_name,
            font=font,
            font_size=font_size,
            bold=bold,
            italic=italic,
            alignment=alignment or "",
            depth_mm=depth_mm,
            direction=direction or "",
            apply=apply,
            close_panel=close_panel,
            worker_timeout_s=45.0,
        )

    @mcp.tool(
        annotations=ACTION_ANNOTATIONS,
        description=(
            "Open, configure, reset, or read live distance/coordinate measurements from "
            "SatelLite's Measures panel ('Point to Point' or 'Point to Build Plate')."
        ),
    )
    async def satellite_measure(
        measure_type: Annotated[
            MeasureType | None,
            Field(description="Optional measurement mode: 'Point to Point' or 'Point to Build Plate'."),
        ] = None,
        reset: Annotated[
            bool,
            Field(description="Click 'Reset' to clear current measurement points."),
        ] = False,
        close_panel: Annotated[
            bool,
            Field(description="Close the Measures panel after reading."),
        ] = False,
    ) -> dict[str, Any]:
        """Read or configure SatelLite's Measures panel."""
        return await uia_worker.run(
            measure_parts,
            measure_type=measure_type or "",
            reset=reset,
            close_panel=close_panel,
            worker_timeout_s=cfg.default_timeout_s,
        )

    @mcp.tool(
        annotations=ACTION_ANNOTATIONS,
        description=(
            "Run SatelLite's Collision Detection on loaded models (Manual/Auto), return "
            "detected collision groups, and optionally click 'Remove Collision'."
        ),
    )
    async def satellite_collision_check(
        detection_type: Annotated[
            CavityCheckType,
            Field(description="Detection mode: 'Manual' or 'Auto'."),
        ] = "Manual",
        remove_collisions: Annotated[
            bool,
            Field(description="Click 'Remove Collision' after detection completes."),
        ] = False,
    ) -> dict[str, Any]:
        """Run Collision Detection and optionally remove overlapping collisions."""
        return await uia_worker.run(
            run_collision_check,
            cfg,
            detection_type=detection_type,
            remove_collisions=remove_collisions,
            worker_timeout_s=75.0,
        )

    @mcp.tool(
        annotations=ACTION_ANNOTATIONS,
        description=(
            "Read and optionally update live Printer, Resin, Slice, and Advanced parameters in "
            "SatelLite's Edit Printer editor (layer height, exposure, wait times, anti-aliasing, "
            "blur, scale factors, light PWM, tolerance compensation) and click Apply."
        ),
    )
    async def satellite_slice_settings(
        updates: Annotated[
            dict[str, str | int | float] | None,
            Field(
                description=(
                    "Optional map of parameter keys to new values (e.g., {'exposure_s': 1.8, "
                    "'bottom_exposure_s': 28.0, 'layer_height_mm': 0.03, 'wait_before_cure_s': 2.0, "
                    "'anti_aliasing_level': '4'}). Omit to read current settings without modifying."
                ),
            ),
        ] = None,
        apply_changes: Annotated[
            bool,
            Field(description="Click 'Apply' to save updated settings (ignored when updates is None)."),
        ] = True,
        return_to_prepare: Annotated[
            bool,
            Field(description="Switch back to the Prepare tab after reading/saving settings."),
        ] = True,
    ) -> dict[str, Any]:
        """Read or update live Printer/Resin/Slice/Advanced settings in SatelLite."""
        return await uia_worker.run(
            manage_slice_settings,
            cfg,
            updates=updates,
            apply_changes=apply_changes,
            return_to_prepare=return_to_prepare,
            worker_timeout_s=60.0,
        )

    @mcp.tool(
        annotations=ACTION_ANNOTATIONS,
        description=(
            "Read and tune Support Advanced Mode parameters in SatelLite (Critical Angle, "
            "Support Spacing, Tip Width, Z Lift Height, Contact Points, Tree, Baseboard/Raft, "
            "Filter), click Confirm, and optionally run Generate Auto Support."
        ),
    )
    async def satellite_support_settings(
        part_name: Annotated[
            str,
            Field(description="Optional part name to select before entering Support mode."),
        ] = "",
        support_type: Annotated[
            str,
            Field(description="Optional support preset name to select in the Type dropdown."),
        ] = "",
        updates: Annotated[
            dict[str, str | int | float | bool] | None,
            Field(
                description=(
                    "Optional map of parameter labels to new values. Use bare labels for top settings "
                    "(e.g., {'Critical Angle': 45, 'Tip Width': 0.3, 'Z Lift Height': 5}) or "
                    "'Section.Label' for detailed settings (e.g., {'Baseboard.Enable Baseboard': true, "
                    "'Upper Contact Point.Model Penetration Depth': 0.08}). Omit to read all settings."
                ),
            ),
        ] = None,
        confirm: Annotated[
            bool,
            Field(description="Click 'Confirm' to save updated support settings."),
        ] = True,
        generate_after: Annotated[
            bool,
            Field(description="Run 'Generate Auto Support' immediately after confirming settings."),
        ] = False,
        exit_support_mode: Annotated[
            bool,
            Field(description="Exit Support mode ('Back') when finished."),
        ] = False,
    ) -> dict[str, Any]:
        """Read or tune Support Advanced Mode parameters and optionally generate supports."""
        return await uia_worker.run(
            manage_support_settings,
            cfg,
            part_name=part_name,
            support_type=support_type,
            updates=updates,
            confirm=confirm,
            generate_after=generate_after,
            exit_support_mode=exit_support_mode,
            worker_timeout_s=120.0,
        )

    @mcp.tool(
        annotations=ACTION_ANNOTATIONS,
        description=(
            "Read and optionally update ELEGOO SatelLite application Preferences across General "
            "(language, region, theme, unit, mm/inch auto-conversion), Display (projection mode, "
            "build plate mesh X/Y), and Advanced (large model reminder, auto repair, cavity/overlap "
            "detection, merge repair pop-ups, slice backup, 3D print history)."
        ),
    )
    async def satellite_preferences(
        section: Annotated[
            PreferenceSection,
            Field(description="Preference tab(s) to read: 'all', 'general', 'display', or 'advanced'."),
        ] = "all",
        updates: Annotated[
            dict[str, str | int | float | bool] | None,
            Field(
                description=(
                    "Optional flat map of preference keys to new values (e.g., {'theme': 'Dark', "
                    "'projection_mode': 'Perspective', 'build_plate_mesh_x_mm': 20.0, "
                    "'backup_slice_files': true}). Omit to read current preferences without saving."
                ),
            ),
        ] = None,
        save: Annotated[
            bool,
            Field(description="Click 'Save' when updates are provided (False leaves changes unsaved)."),
        ] = True,
        close_dialog: Annotated[
            bool,
            Field(description="Close the Preferences dialog via 'Cancel' when reading or not saving."),
        ] = True,
    ) -> dict[str, Any]:
        """Read or update ELEGOO SatelLite Preferences (General, Display, Advanced)."""
        return await uia_worker.run(
            manage_preferences,
            cfg,
            section=section,
            updates=updates,
            save=save,
            close_dialog=close_dialog,
            worker_timeout_s=45.0,
        )

    @mcp.tool(
        annotations=ACTION_ANNOTATIONS,
        description=(
            "Read, configure, and optionally slice SatelLite's multi-area Resin Calibration test "
            "(Select printer, Select resin, Optimal exposure time, Time step, Default vs Object List "
            "model, Number of areas, and 'Slice calibration model')."
        ),
    )
    async def satellite_resin_calibration(
        printer: Annotated[
            str,
            Field(description="Optional printer name to select in Resin Calibration (e.g., 'ELEGOO Jupiter 2')."),
        ] = "",
        resin: Annotated[
            str,
            Field(description="Optional resin profile name to select in Resin Calibration."),
        ] = "",
        optimal_exposure_s: Annotated[
            float | None,
            Field(ge=1.0, le=999.0, description="Optimal exposure time in seconds (1.0-999.0)."),
        ] = None,
        time_step_s: Annotated[
            float | None,
            Field(ge=0.1, le=2.0, description="Exposure time step per area in seconds (0.1-2.0)."),
        ] = None,
        model_source: Annotated[
            CalibrationModelSource | None,
            Field(description="Optional test model source: 'default' or 'object_list'."),
        ] = None,
        default_model: Annotated[
            str,
            Field(description="Optional default calibration test model name when the dropdown is enabled."),
        ] = "",
        area_count: Annotated[
            int | None,
            Field(ge=1, description="Optional number of exposure test areas (e.g., 4)."),
        ] = None,
        slice_model: Annotated[
            bool,
            Field(description="Click 'Slice calibration model' and wait for Preview telemetry."),
        ] = False,
        close_dialog: Annotated[
            bool,
            Field(description="Close the Resin Calibration dialog afterwards when slice_model is False."),
        ] = True,
        timeout_s: Annotated[
            float,
            Field(gt=0, description="Maximum seconds to wait for calibration slicing when slice_model is True."),
        ] = 180.0,
    ) -> dict[str, Any]:
        """Read, configure, or slice SatelLite's multi-area Resin Calibration dialog."""
        return await uia_worker.run(
            configure_resin_calibration,
            cfg,
            printer=printer,
            resin=resin,
            optimal_exposure_s=optimal_exposure_s,
            time_step_s=time_step_s,
            model_source=model_source or "",
            default_model=default_model,
            area_count=area_count,
            slice_model=slice_model,
            close_dialog=close_dialog,
            timeout_s=timeout_s,
            worker_timeout_s=(timeout_s + 15.0) if slice_model else 45.0,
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
    async def slice_inspect(
        file_path: Annotated[
            str,
            Field(min_length=1, description="Path to a sliced .goo, .ctb, or UVtools-compatible file."),
        ],
    ) -> dict[str, Any]:
        """Inspect sliced file metadata and print parameters using `--partial-mode`."""
        return await uv_runner.inspect_slice(file_path)

    @mcp.tool(
        annotations=READ_ONLY_ANNOTATIONS,
        description=(
            "Run UVtoolsCmd per-layer issue analysis on a `.goo` / `.ctb` file to detect "
            "islands, suction cups, resin traps, overhangs, empty layers, and touching bounds."
        ),
    )
    async def slice_analyze(
        file_path: Annotated[
            str,
            Field(min_length=1, description="Path to the sliced .goo or .ctb file to analyze."),
        ],
        islands: Annotated[bool, Field(description="Detect unsupported pixel islands.")] = True,
        suction_cups: Annotated[bool, Field(description="Detect enclosed suction cups.")] = True,
        resin_traps: Annotated[bool, Field(description="Detect uncured resin traps.")] = True,
        overhangs: Annotated[bool, Field(description="Detect unsupported overhangs.")] = False,
        empty_layers: Annotated[bool, Field(description="Detect blank/empty layers.")] = True,
        touching_bounds: Annotated[
            bool,
            Field(description="Detect geometry touching LCD build-plate boundaries."),
        ] = True,
        timeout_s: Annotated[
            float,
            Field(gt=0, description="Subprocess timeout in seconds for issue detection."),
        ] = 180.0,
    ) -> dict[str, Any]:
        """Analyze a sliced file for islands, suction cups, resin traps, and other layer issues."""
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
        file_path: Annotated[
            str,
            Field(min_length=1, description="Path to the source sliced .goo or .ctb file."),
        ],
        output_path: Annotated[
            str | None,
            Field(description="Optional output path (defaults to '<stem>_fixed<suffix>')."),
        ] = None,
        overwrite: Annotated[
            bool,
            Field(description="Allow overwriting output_path or repairing file_path in place."),
        ] = False,
        repair_islands: Annotated[bool, Field(description="Auto-repair detected pixel islands.")] = True,
        repair_resin_traps: Annotated[bool, Field(description="Auto-repair detected resin traps.")] = True,
        repair_suction_cups: Annotated[bool, Field(description="Auto-repair detected suction cups.")] = True,
        remove_empty_layers: Annotated[bool, Field(description="Remove empty layers from the file.")] = False,
        timeout_s: Annotated[
            float,
            Field(gt=0, description="Subprocess timeout in seconds for layer repair."),
        ] = 300.0,
    ) -> dict[str, Any]:
        """Auto-repair detected layer issues in a sliced file via `OperationRepairLayers`."""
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
        file_path: Annotated[
            str,
            Field(min_length=1, description="Path to the source sliced .goo or .ctb file."),
        ],
        properties: Annotated[
            dict[str, str | int | float],
            Field(description="Mapping of UVtools property names to new values (e.g., {'ExposureTime': 1.8})."),
        ],
        output_path: Annotated[
            str | None,
            Field(description="Optional destination path (defaults to '<stem>_patched<suffix>')."),
        ] = None,
        overwrite: Annotated[
            bool,
            Field(description="Allow overwriting output_path or patching file_path in place."),
        ] = False,
    ) -> dict[str, Any]:
        """Patch UVtools slice parameters without re-slicing in SatelLite."""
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
        file_path: Annotated[
            str,
            Field(min_length=1, description="Path to the source sliced file."),
        ],
        target_format: Annotated[
            str,
            Field(min_length=1, description="Destination MSLA format extension (e.g., 'goo', 'ctb', 'sl1', 'prz')."),
        ],
        output_path: Annotated[
            str | None,
            Field(description="Optional output path; defaults to file_path with the target extension."),
        ] = None,
    ) -> dict[str, Any]:
        """Convert a sliced resin file into another MSLA printer format."""
        return await uv_runner.convert_slice(
            file_path,
            target_format,
            output_path=output_path,
        )

    return mcp


__all__ = [
    "ACTION_ANNOTATIONS",
    "DESTRUCTIVE_ANNOTATIONS",
    "READ_ONLY_ANNOTATIONS",
    "create_mcp_server",
]
