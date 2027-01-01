"""Shared type aliases and TypedDict structures for `elegoo_satellite_mcp`.

Centralizes structured payload contracts returned by configuration discovery,
offline profile readers, Windows UI Automation (UIA) parsers, and UVtools CLI
wrappers. All types are compatible with Python 3.11+.
"""

from __future__ import annotations

from typing import Any, Literal, NotRequired, TypeAlias, TypedDict

# ---------------------------------------------------------------------------
# Literal domain aliases
# ---------------------------------------------------------------------------

ProfileSourceFilter: TypeAlias = Literal["all", "user", "builtin"]
"""Allowed source filters when listing local `.data` resin/printer profiles."""

ProfileOrigin: TypeAlias = Literal["user", "builtin"]
"""Origin of a parsed `.data` profile (user AppData vs. SatelLite install dir)."""

ImportPlacement: TypeAlias = Literal["auto", "bottom", "bottom_center", "original"]
"""Supported model placement radio modes in SatelLite's File Open dialog."""

PartAction: TypeAlias = Literal["select", "delete", "duplicate", "rename", "clear_all"]
"""Supported operations on items in SatelLite's Part List tree."""

CavityCheckType: TypeAlias = Literal["Manual", "Auto"]
"""Supported check modes in SatelLite's Cavity Check and Collision Detection panels."""

TransformMode: TypeAlias = Literal["move", "rotate", "scale", "mirror"]
"""Supported transform tool panels on SatelLite's left Prepare toolbar."""

ModelsScope: TypeAlias = Literal["all", "selected"]
"""Model selection scope used by Arrange and Cut panels."""

BooleanOperation: TypeAlias = Literal[
    "unite",
    "subtract_a_from_b",
    "subtract_b_from_a",
    "intersect",
]
"""Supported boolean operations in SatelLite's Boolean Operation panel."""

MergeSplitAction: TypeAlias = Literal["merge", "split"]
"""Supported mesh combine/separate actions on SatelLite's top Prepare toolbar."""

LabelAlignment: TypeAlias = Literal["left", "center", "right"]
"""Horizontal text alignment options in SatelLite's Label Part panel."""

LabelDirection: TypeAlias = Literal["Inside", "Outside"]
"""Emboss/engrave direction options in SatelLite's Label Part panel."""

MeasureType: TypeAlias = Literal["Point to Point", "Point to Build Plate"]
"""Supported measurement modes in SatelLite's Measures panel."""

PreferenceSection: TypeAlias = Literal["all", "general", "display", "advanced"]
"""Preference sections available in SatelLite's ElegooOptionsDialog."""

CalibrationModelSource: TypeAlias = Literal["default", "object_list"]
"""Model source radio options in SatelLite's Resin Calibration dialog."""

RemotePrintMode: TypeAlias = Literal["print_now", "send_only"]
"""Transfer action modes in SatelLite's Remote Printing dialog."""

RemoteNetworkMode: TypeAlias = Literal["lan", "wan"]
"""Device list tabs in SatelLite's Remote Printing dialog."""

ScalarValue: TypeAlias = bool | int | float | str
"""Coerced scalar value parsed from UVtools plain-text key-value output."""

IssueBucket: TypeAlias = Literal[
    "islands",
    "suction_cups",
    "resin_traps",
    "overhangs",
    "empty_layers",
    "touching_bounds",
    "other",
]
"""Canonical issue categories extracted from `UVtoolsCmd print-issues`."""


# ---------------------------------------------------------------------------
# Configuration & environment types
# ---------------------------------------------------------------------------


class LanguageSetting(TypedDict):
    """Result of detecting ELEGOO SatelLite's active UI language and ``.qm`` catalog."""

    detected: bool
    local_index: str | None
    language: str
    is_english: NotRequired[bool]
    qm_file: NotRequired[str | None]
    catalog_loaded: NotRequired[bool]
    detection_source: NotRequired[str]
    available_qm_packs: NotRequired[int]
    error: NotRequired[str]


# ---------------------------------------------------------------------------
# Profile reader types
# ---------------------------------------------------------------------------


class ResolutionPx(TypedDict):
    """Printer LCD/DLP display resolution in pixels."""

    x: int | None
    y: int | None


class PixelSizeUm(TypedDict):
    """Printer display XY pixel pitch in micrometers."""

    x: float | None
    y: float | None


class MaterialProfile(TypedDict):
    """Normalized metadata parsed from a VoxelDance/SatelLite `.data` file."""

    id: str
    source: ProfileOrigin
    profile_name: str
    printer_name: str
    brand: str
    resin_type: str
    color_hex: str | None
    layer_thickness_mm: float | None
    layer_thickness_um: float | None
    exposure_s: float | None
    bottom_exposure_s: float | None
    bottom_layers: int | None
    transition_layers: int | None
    lift_distance_mm: float | None
    bottom_lift_distance_mm: float | None
    lift_speed_mm_min: float | None
    retract_speed_mm_min: float | None
    light_off_delay_s: float | None
    density_g_cm3: float | None
    cost_per_unit: float | None
    resolution_px: ResolutionPx
    pixel_size_um: PixelSizeUm


class ProfileListResult(TypedDict):
    """Response payload returned by `list_local_profiles`."""

    total_scanned: int
    matched_count: int
    returned_count: int
    profiles: list[MaterialProfile]


class NetworkDevice(TypedDict):
    """Configured LAN printer entry parsed from SatelLite's `DeviceData/devices.json`."""

    row_index: int
    serial_number: str
    name: str
    brand: str
    model: str
    ip: str
    device_id: str


class DeviceListResult(TypedDict):
    """Response payload returned by `list_local_devices`."""

    devices_file: str | None
    device_count: int
    devices: list[NetworkDevice]


class RemotePrintDialogState(TypedDict):
    """Structured state parsed from SatelLite's `VoxNetManager::ManageDeviceDialog`."""

    open: bool
    network_mode: RemoteNetworkMode | None
    print_mode: RemotePrintMode | None
    search_query: str
    visible_row_count: int
    all_selected: bool
    selection_active: bool
    send_enabled: bool
    send_button_label: str


# ---------------------------------------------------------------------------
# Windows UIA window, dialog, and plate state types
# ---------------------------------------------------------------------------


class WindowMeta(TypedDict):
    """Win32 metadata for a discovered visible ELEGOO SatelLite window."""

    hwnd: int
    pid: int
    class_name: str
    title: str
    process_name: str
    is_minimized: bool


class DialogInfo(TypedDict):
    """Summary of an open modal dialog owned by ELEGOO SatelLite."""

    kind: str
    class_name: str
    title: str
    buttons: list[str]
    hwnd: NotRequired[int]
    automation_id: NotRequired[str]
    text: NotRequired[str]


class UIAControlNode(TypedDict):
    """Serialized representation of a Windows UIA control subtree node."""

    depth: int
    control_type: str
    class_name: str
    automation_id: str
    name: str
    is_enabled: bool
    is_offscreen: bool
    rect: list[int] | None
    value: NotRequired[str]
    toggle_state: NotRequired[int]
    is_selected: NotRequired[bool]
    children: NotRequired[list[UIAControlNode]]


class PlateParts(TypedDict):
    """Parts loaded in SatelLite's `ElegooMeshTreeView` grouped by platform placement."""

    on_platform: list[str]
    outside_platform: list[str]
    total_count: int


class PlateTelemetry(TypedDict):
    """Print telemetry extracted from SatelLite's Prepare or Preview dock."""

    volume_ml: float | None
    weight_g: float | None
    layers: int | None
    layer_thickness_um: float | None
    print_time_s: int | None
    print_time: str | None
    price: str | None


class CavityEntry(TypedDict):
    """Single detected cavity row from SatelLite's `WidgetModelCheck` table."""

    name: str
    volume: str
    closed: str
    drilling: str


class CavityCheckState(TypedDict):
    """Configuration and detected cavities from SatelLite's Cavity Check panel."""

    max_cavity_number: int | None
    check_type: str | None
    cavity_count: int
    cavities: list[CavityEntry]


class PlateState(TypedDict):
    """Structured slicer state parsed from an ELEGOO SatelLite UIA tree."""

    window_title: str
    project_name: str | None
    has_unsaved_changes: bool
    active_tab: str
    in_support_mode: bool
    support_presets: list[str]
    active_support_preset: str | None
    printer: str | None
    available_printers: list[str]
    resin: str | None
    available_resins: list[str]
    build_plate_mm: dict[str, float] | None
    parts: PlateParts
    telemetry: PlateTelemetry
    cavity_check: CavityCheckState | None


# ---------------------------------------------------------------------------
# UVtools parser & runner types
# ---------------------------------------------------------------------------


class SlicePropertiesResult(TypedDict):
    """Structured output parsed from `UVtoolsCmd print-properties`."""

    summary: dict[str, Any]
    properties: dict[str, ScalarValue]
    extra_lines: list[str]


class SliceIssueEntry(TypedDict):
    """Single detected layer issue reported by `UVtoolsCmd print-issues`."""

    detail: str
    layer: NotRequired[int]


class SliceIssuesResult(TypedDict):
    """Categorized issue report parsed from `UVtoolsCmd print-issues`."""

    has_issues: bool
    total_issues: int
    counts: dict[IssueBucket, int]
    issues: dict[IssueBucket, list[SliceIssueEntry]]
    raw_preview: list[str]


class UVtoolsCommandResult(TypedDict):
    """Raw subprocess execution result returned by `UVtoolsRunner.exec_cmd`."""

    ok: bool
    available: bool
    exit_code: NotRequired[int | None]
    elapsed_ms: NotRequired[float]
    stdout: NotRequired[str]
    stderr: NotRequired[str]
    error: NotRequired[str]
    install_hint: NotRequired[str]
    command: NotRequired[list[str]]


__all__ = [
    "BooleanOperation",
    "CalibrationModelSource",
    "CavityCheckState",
    "CavityCheckType",
    "CavityEntry",
    "DeviceListResult",
    "DialogInfo",
    "ImportPlacement",
    "IssueBucket",
    "LabelAlignment",
    "LabelDirection",
    "LanguageSetting",
    "MaterialProfile",
    "MeasureType",
    "MergeSplitAction",
    "ModelsScope",
    "NetworkDevice",
    "PartAction",
    "PixelSizeUm",
    "PlateParts",
    "PlateState",
    "PlateTelemetry",
    "PreferenceSection",
    "ProfileListResult",
    "ProfileOrigin",
    "ProfileSourceFilter",
    "RemoteNetworkMode",
    "RemotePrintDialogState",
    "RemotePrintMode",
    "ResolutionPx",
    "ScalarValue",
    "SliceIssueEntry",
    "SliceIssuesResult",
    "SlicePropertiesResult",
    "TransformMode",
    "UIAControlNode",
    "UVtoolsCommandResult",
    "WindowMeta",
]
