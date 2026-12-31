"""Structured state and telemetry parsers for ELEGOO SatelLite UIA trees."""

from __future__ import annotations

import re
import time
from collections.abc import Mapping, Sequence
from typing import Any, Final

from elegoo_satellite_mcp.config import (
    AppConfig,
    get_pe_file_version,
    read_satellite_language_setting,
)
from elegoo_satellite_mcp.types import CavityCheckState, CavityEntry, PlateState, UIAControlNode
from elegoo_satellite_mcp.uia.selectors import SATELLITE_SELECTOR_VERSION, SELECTORS
from elegoo_satellite_mcp.uia.window import (
    check_uipi_mismatch,
    ensure_restored,
    find_main_window,
    inspect_open_dialogs,
    is_interactive_desktop_accessible,
    is_process_elevated,
)

FLOAT_NUM_RE: Final[re.Pattern[str]] = re.compile(r"(-?\d+(?:\.\d+)?)")
DURATION_RE: Final[re.Pattern[str]] = re.compile(
    r"(?:(\d+)\s*h)?\s*(?:(\d+)\s*m(?:in)?)?\s*(?:(\d+)\s*s)?",
    re.IGNORECASE,
)


def serialize_uia_subtree(
    ctrl: Any,
    *,
    depth: int = 0,
    max_depth: int = 24,
    max_nodes: int = 2500,
    counter: list[int] | None = None,
) -> UIAControlNode | None:
    """Convert a live UIA ``Control`` subtree into a lightweight dictionary tree.

    Args:
        ctrl: Live ``uiautomation.Control`` root node.
        depth: Current recursion depth (defaults to ``0``).
        max_depth: Maximum depth to recurse into children.
        max_nodes: Hard ceiling on total visited nodes to keep reads bounded.
        counter: Optional single-element list tracking visited node count across calls.

    Returns:
        Serialized :class:`~elegoo_satellite_mcp.types.UIAControlNode`, or ``None``
        if the node could not be read or ``max_nodes`` was exceeded.
    """
    if counter is None:
        counter = [0]
    if counter[0] >= max_nodes:
        return None
    counter[0] += 1

    try:
        ctype = ctrl.ControlTypeName or ""
        cls = ctrl.ClassName or ""
        aid = ctrl.AutomationId or ""
        name = ctrl.Name or ""
        rect_obj = ctrl.BoundingRectangle
        rect = [rect_obj.left, rect_obj.top, rect_obj.right, rect_obj.bottom] if rect_obj else None
        enabled = bool(ctrl.IsEnabled)
        offscreen = bool(ctrl.IsOffscreen)
    except Exception:
        return None

    val: str | None = None
    toggle_state: int | None = None
    if ctype in ("ComboBoxControl", "SpinnerControl", "EditControl", "ListItemControl"):
        try:
            val_raw = ctrl.GetValuePattern().Value
            if val_raw is not None:
                val = str(val_raw)
        except Exception:
            pass
    if ctype in ("MenuItemControl", "CheckBoxControl"):
        try:
            toggle_state = int(ctrl.GetTogglePattern().ToggleState)
        except Exception:
            pass

    node: UIAControlNode = {
        "depth": depth,
        "control_type": ctype,
        "class_name": cls,
        "automation_id": aid,
        "name": name,
        "is_enabled": enabled,
        "is_offscreen": offscreen,
        "rect": rect,
    }
    if val is not None:
        node["value"] = val
    if toggle_state is not None:
        node["toggle_state"] = toggle_state

    if depth < max_depth and counter[0] < max_nodes:
        children: list[UIAControlNode] = []
        try:
            for child in ctrl.GetChildren():
                sub = serialize_uia_subtree(
                    child,
                    depth=depth + 1,
                    max_depth=max_depth,
                    max_nodes=max_nodes,
                    counter=counter,
                )
                if sub is not None:
                    children.append(sub)
        except Exception:
            pass
        if children:
            node["children"] = children
    return node


def parse_plate_state_tree(root_tree: Mapping[str, Any]) -> PlateState:
    """Extract structured slicer state from a serialized UIA tree dictionary.

    This parser is pure and offline-testable against recorded JSON fixtures without
    requiring Windows or a live ELEGOO SatelLite process.

    Args:
        root_tree: Serialized root UIA control dictionary (as produced by
            :func:`serialize_uia_subtree` or ``scripts/probe_uia.py``).

    Returns:
        Structured :class:`~elegoo_satellite_mcp.types.PlateState` snapshot.
    """
    flat: list[Mapping[str, Any]] = []
    _flatten(root_tree, flat)

    title_text = str(root_tree.get("name") or "ELEGOO SatelLite")
    for n in flat:
        if n.get("automation_id") == SELECTORS.title_label_id and n.get("name"):
            title_text = str(n["name"])
            break

    project_name, has_unsaved = _parse_project_title(title_text)
    active_tab = _detect_active_tab(flat)

    state: PlateState = {
        "window_title": title_text,
        "project_name": project_name,
        "has_unsaved_changes": has_unsaved,
        "active_tab": active_tab,
        "in_support_mode": False,
        "support_presets": [],
        "active_support_preset": None,
        "printer": None,
        "available_printers": [],
        "resin": None,
        "available_resins": [],
        "build_plate_mm": None,
        "parts": {
            "on_platform": [],
            "outside_platform": [],
            "total_count": 0,
        },
        "telemetry": {
            "volume_ml": None,
            "weight_g": None,
            "layers": None,
            "layer_thickness_um": None,
            "print_time_s": None,
            "print_time": None,
            "price": None,
        },
        "cavity_check": None,
    }

    # 1. Parse Prepare tab BasicInfoDockWidget, ElegooMeshTreeView, and WidgetModelCheck
    basic_dock = _find_first(root_tree, class_name=SELECTORS.basic_info_class)
    if basic_dock is not None:
        _parse_basic_info_dock(basic_dock, state)

    support_dock = _find_first(root_tree, class_name=SELECTORS.support_dock_class)
    if support_dock is not None:
        state["in_support_mode"] = True
        _parse_support_dock(support_dock, state)

    mesh_tree = _find_first(root_tree, class_name=SELECTORS.mesh_tree_class)
    if mesh_tree is not None:
        _parse_mesh_tree(mesh_tree, state)

    model_check = _find_first(root_tree, class_name=SELECTORS.model_check_class)
    if model_check is not None:
        state["cavity_check"] = _parse_model_check(model_check)

    # 2. Parse Preview tab SliceOperationDock (overrides/fills printer, resin, layers, thickness)
    slice_dock = _find_first(root_tree, automation_id=SELECTORS.slice_dock_id)
    if slice_dock is not None:
        _parse_slice_operation_dock(slice_dock, state)

    return state


def parse_repair_report_tree(root_tree: Mapping[str, Any]) -> dict[str, Any]:
    """Parse Before/After mesh diagnostics from a serialized ``DialogAutoRepair`` tree.

    Args:
        root_tree: Serialized UIA tree containing ``DialogAutoRepair``.

    Returns:
        Dictionary with ``before``, ``after``, and ``repaired_fields`` summary.
    """
    panel = _find_first(root_tree, class_name=SELECTORS.repair_class) or root_tree
    nodes: list[Mapping[str, Any]] = []
    _flatten(panel, nodes)

    label_to_key: dict[str, str] = {
        "vertices:": "vertices",
        "triangles:": "triangles",
        "mesh shells:": "mesh_shells",
        "bad edges:": "bad_edges",
        "holes:": "holes",
        "incorrect normals:": "incorrect_normals",
        "intersections:": "intersections",
    }

    before: dict[str, int | None] = {}
    after: dict[str, int | None] = {}

    idx = 0
    while idx < len(nodes):
        node = nodes[idx]
        if node.get("control_type") == "TextControl":
            lbl = str(node.get("name") or "").strip().lower()
            key = label_to_key.get(lbl)
            if key is not None:
                edits: list[int | None] = []
                scan = idx + 1
                while scan < len(nodes) and len(edits) < 2:
                    cand = nodes[scan]
                    if cand.get("control_type") == "TextControl" and str(cand.get("name") or "").strip().lower() in label_to_key:
                        break
                    if cand.get("control_type") == "EditControl" and cand.get("value") is not None:
                        num = _parse_first_float(str(cand["value"]))
                        edits.append(int(num) if num is not None else None)
                    scan += 1
                if len(edits) >= 1:
                    before[key] = edits[0]
                if len(edits) >= 2:
                    after[key] = edits[1]
        idx += 1

    repaired_fields = [k for k in before if k in after and before[k] != after[k]]
    return {
        "before": before,
        "after": after,
        "repaired_fields": repaired_fields,
    }


def parse_collision_check_tree(root_tree: Mapping[str, Any]) -> dict[str, Any]:
    """Parse ``Elegoo::WidgetCollisionCheck`` detection mode, status, and collision rows.

    Args:
        root_tree: Serialized UIA tree containing ``Elegoo::WidgetCollisionCheck``.

    Returns:
        Dictionary with ``detection_type``, ``status_message``, ``collision_count``,
        and ``collisions``.
    """
    panel = _find_first(root_tree, class_name=SELECTORS.collision_check_class) or root_tree
    nodes: list[Mapping[str, Any]] = []
    _flatten(panel, nodes)

    detection_type: str | None = None
    status_message: str | None = None
    for n in nodes:
        if n.get("class_name") == SELECTORS.combo_box_class and n.get("value"):
            detection_type = str(n["value"])
        elif n.get("control_type") == "TextControl":
            txt = str(n.get("name") or "").strip()
            if "collision" in txt.lower() and txt not in ("Collision \nDetection", "Remove Collision"):
                status_message = txt

    collisions: list[dict[str, str]] = []
    table = _find_first(panel, control_type="TableControl")
    if table is not None:
        cells = [
            str(n.get("name") or n.get("value") or "").strip()
            for n in table.get("children", [])
            if n.get("control_type") in ("DataItemControl", "CustomControl", "TextControl")
            and (n.get("name") or n.get("value"))
        ]
        for i in range(0, len(cells), 2):
            chunk = cells[i : i + 2]
            if chunk:
                collisions.append(
                    {
                        "collision_group": chunk[0],
                        "action": chunk[1] if len(chunk) > 1 else "",
                    }
                )

    return {
        "detection_type": detection_type,
        "status_message": status_message,
        "collision_count": len(collisions),
        "collisions": collisions,
    }


def parse_slice_settings_tree(root_tree: Mapping[str, Any]) -> dict[str, Any]:
    """Parse Printer, Resin, Slice Parameters, and Advanced settings from ``DeviceInfoWidget``.

    Args:
        root_tree: Serialized UIA tree containing ``VoxStart::DeviceInfo_Central_ParamWidget``.

    Returns:
        Structured dictionary with ``device``, ``resin``, ``parameters``, ``advanced``,
        and available ``configurations``.
    """
    configurations: list[str] = []
    left_bar = _find_first(root_tree, class_name="VoxStart::DeviceInfo_LeftBarWidget")
    if left_bar is not None:
        left_nodes: list[Mapping[str, Any]] = []
        _flatten(left_bar, left_nodes)
        for n in left_nodes:
            aid = str(n.get("automation_id") or "")
            if aid.endswith(".nameLabel") and n.get("name"):
                configurations.append(str(n["name"]).strip())

    param_widget = _find_first(root_tree, class_name=SELECTORS.device_info_param_class) or root_tree
    nodes: list[Mapping[str, Any]] = []
    _flatten(param_widget, nodes)

    device: dict[str, Any] = {}
    resin: dict[str, Any] = {}
    parameters: dict[str, Any] = {}
    advanced: dict[str, Any] = {}

    # Direct AutomationId matches first (unambiguous across bottom vs normal sections)
    aid_map: dict[str, tuple[dict[str, Any], str, str]] = {
        "_ed_type": (device, "machine_type", "text"),
        "lineEditResinBrand": (resin, "brand", "val"),
        "_resinTypeLabel": (resin, "resin_type", "val"),
        "lineEditResinNameText": (resin, "resin_name", "val"),
        "lineEditResinColor": (resin, "color", "val"),
        "_resinDenistyValue": (resin, "density_g_cm3", "float"),
        "_resinCostUnitValue": (resin, "price", "float"),
        "Bottom Exposure Time": (parameters, "bottom_exposure_s", "float"),
        "Bottom wait before cure": (parameters, "bottom_wait_before_cure_s", "float"),
        "Bottom wait before incline": (parameters, "bottom_wait_before_release_s", "float"),
        "Bottom wait after incline": (parameters, "bottom_wait_after_release_s", "float"),
        "Exposure Time": (parameters, "exposure_s", "float"),
        "Wait before cure": (parameters, "wait_before_cure_s", "float"),
        "Wait before incline": (parameters, "wait_before_release_s", "float"),
        "Wait after incline": (parameters, "wait_after_release_s", "float"),
    }

    cost_units: list[str] = []
    for n in nodes:
        aid = str(n.get("automation_id") or "")
        tail = aid.split(".")[-1] if aid else ""
        if tail == "_cbx_CostUnit" and n.get("value"):
            cost_units.append(str(n["value"]).strip())
            continue
        spec = aid_map.get(tail)
        if spec is None:
            continue
        bucket, key, kind = spec
        if kind == "text":
            bucket[key] = str(n.get("name") or "").strip()
        elif kind == "val":
            bucket[key] = str(n.get("value") or "").strip()
        elif kind == "float":
            bucket[key] = _parse_first_float(str(n.get("value") or ""))

    if len(cost_units) >= 1:
        resin["currency"] = cost_units[0]
    if len(cost_units) >= 2:
        resin["price_unit"] = cost_units[1]

    # Sequential label -> next input control matching for unnamed controls
    seq_map: dict[str, tuple[dict[str, Any], str, str]] = {
        "Machine Name": (device, "machine_name", "val"),
        "Notes": (device, "notes", "val"),
        "Layer Height": (parameters, "layer_height_mm", "float"),
        "Bottom Layer Count": (parameters, "bottom_layer_count", "int"),
        "Transition Layers": (parameters, "transition_layers", "int"),
        "Anti-Aliasing Level": (advanced, "anti_aliasing_level", "val"),
        "Gray Level": (advanced, "gray_level", "val"),
        "Image Blur Level": (advanced, "image_blur_level", "val"),
        "Scale Factor X": (advanced, "scale_factor_x", "float"),
        "Scale Factor Y": (advanced, "scale_factor_y", "float"),
        "Scale Factor Z": (advanced, "scale_factor_z", "float"),
        "Bottom Light PWM": (advanced, "bottom_light_pwm", "int"),
        "Light PWM": (advanced, "light_pwm", "int"),
        "Tolerance Compensation": (advanced, "tolerance_compensation_mm", "float"),
    }

    for i, n in enumerate(nodes):
        if n.get("control_type") != "TextControl":
            continue
        lbl = str(n.get("name") or "").strip()
        if lbl not in seq_map:
            continue
        bucket, key, kind = seq_map[lbl]
        if key in bucket:
            continue
        for j in range(i + 1, min(i + 6, len(nodes))):
            cand = nodes[j]
            ctype = cand.get("control_type")
            if ctype in ("EditControl", "SpinnerControl", "ComboBoxControl"):
                raw_val = str(cand.get("value") or "").strip()
                if kind == "val":
                    bucket[key] = raw_val
                elif kind == "float":
                    bucket[key] = _parse_first_float(raw_val)
                elif kind == "int":
                    num = _parse_first_float(raw_val)
                    bucket[key] = int(num) if num is not None else None
                break

    return {
        "device": device,
        "resin": resin,
        "parameters": parameters,
        "advanced": advanced,
        "configurations": configurations,
    }


def parse_support_advanced_tree(root_tree: Mapping[str, Any]) -> dict[str, Any]:
    """Parse Support Advanced Mode parameters from ``Elegoo::DialogSupportParamInTabPrepare``.

    Args:
        root_tree: Serialized UIA tree containing ``Elegoo::DialogSupportParamInTabPrepare``.

    Returns:
        Dictionary with ``support_type``, quick ``settings``, and per-section
        ``sections`` parameter maps.
    """
    panel = _find_first(root_tree, class_name=SELECTORS.support_advanced_class) or root_tree
    nodes: list[Mapping[str, Any]] = []
    _flatten(panel, nodes)

    support_type: str | None = None
    settings: dict[str, Any] = {}
    sections: dict[str, dict[str, Any]] = {}

    section_headers = {
        "Base",
        "Reinforce Lowest Point Area",
        "Upper Contact Point",
        "Lower Contact Point",
        "Cluster",
        "Build Plate Connection",
        "Rhombus",
        "Structure",
        "Baseboard",
        "Filter",
    }

    current_section: str | None = None
    in_detail = False

    for i, n in enumerate(nodes):
        cls = str(n.get("class_name") or "")
        ctype = str(n.get("control_type") or "")
        name = str(n.get("name") or "").strip()

        if cls == "Elegoo::SupportParamDetailWidget":
            in_detail = True
            continue

        if not in_detail and cls == SELECTORS.combo_box_class and n.get("value") and support_type is None:
            support_type = str(n["value"]).strip()
            continue

        # Detect collapsible section headers inside SupportParamDetailWidget
        if in_detail and cls == "ElegooPushButton" and ctype == "CheckBoxControl":
            for ch in n.get("children", []):
                ch_name = str(ch.get("name") or "").strip()
                if ch_name in section_headers:
                    current_section = ch_name
                    sections.setdefault(current_section, {})
                    break
            continue

        if cls != "VoxLabel" or not name or name == "Type":
            continue

        # Special case: top quick-settings checkbox precedes its VoxLabel
        if not in_detail and name == "Generate Internal Support for Shell":
            if i > 0 and nodes[i - 1].get("control_type") == "CheckBoxControl":
                settings[name] = bool(nodes[i - 1].get("toggle_state"))
            continue

        # Look ahead for the associated Spinner / ComboBox / CheckBox
        target_bucket = sections.setdefault(current_section or "General", {}) if in_detail else settings
        for j in range(i + 1, min(i + 6, len(nodes))):
            cand = nodes[j]
            cand_cls = str(cand.get("class_name") or "")
            cand_type = str(cand.get("control_type") or "")
            if cand_cls == "VoxLabel":
                break
            if cand_type == "SpinnerControl" and cand.get("value") is not None:
                val = _parse_first_float(str(cand["value"]))
                target_bucket[name] = val if val is not None else str(cand["value"]).strip()
                break
            if cand_type == "ComboBoxControl" and cand.get("value") is not None:
                target_bucket[name] = str(cand["value"]).strip()
                break
            if cand_type == "CheckBoxControl" and cand_cls != "ElegooPushButton":
                target_bucket[name] = bool(cand.get("toggle_state"))
                break

    return {
        "support_type": support_type,
        "settings": settings,
        "sections": sections,
    }


def parse_device_detail_tree(root_tree: Mapping[str, Any]) -> dict[str, Any]:
    """Parse printer details from ``VoxNetManager::DeviceDetailWidget`` on the Device tab.

    Args:
        root_tree: Serialized UIA tree containing ``VoxNetManager::DeviceDetailWidget``.

    Returns:
        Dictionary of printer metadata and live temperatures, or ``{"open": False}``
        if the detail view is not present.
    """
    detail = _find_first(root_tree, class_name=SELECTORS.device_detail_class)
    if detail is None:
        return {"open": False}

    nodes: list[Mapping[str, Any]] = []
    _flatten(detail, nodes)

    field_map: dict[str, str] = {
        "NameText": "name",
        "BrandText": "brand",
        "TypeText": "type",
        "ExposureResolutionText": "resolution",
        "SerialNumberText": "serial_number",
        "DeviceIPText": "device_ip",
        "ProtocolVersionText": "protocol_version",
        "FirmwareVersionText": "firmware_version",
        "TempOfUVLEDText": "light_board_temp",
        "TempOfResinText": "resin_tank_temp",
    }

    result: dict[str, Any] = {"open": True}
    for n in nodes:
        aid = str(n.get("automation_id") or "")
        tail = aid.split(".")[-1] if aid else ""
        key = field_map.get(tail)
        if key is None:
            continue
        raw = str(n.get("value") if n.get("value") is not None else n.get("name") or "").strip()
        result[key] = raw
    return result


def parse_measure_tree(root_tree: Mapping[str, Any]) -> dict[str, Any]:
    """Parse measurement readings from a serialized ``DockWidgetMeasurement`` tree.

    Args:
        root_tree: Serialized UIA tree containing ``DockWidgetMeasurement``.

    Returns:
        Dictionary with ``measure_type``, ``length``, ``deltas``, ``p1``, and ``p2``.
    """
    panel = _find_first(root_tree, class_name=SELECTORS.measure_class) or root_tree
    nodes: list[Mapping[str, Any]] = []
    _flatten(panel, nodes)

    measure_type: str | None = None
    length: str | None = None
    deltas: str | None = None
    p1: str | None = None
    p2: str | None = None

    for i, n in enumerate(nodes):
        ctype = n.get("control_type")
        if ctype == "ComboBoxControl" and n.get("value"):
            measure_type = str(n["value"]).strip()
        elif ctype == "TextControl":
            txt = str(n.get("name") or "").strip()
            if txt == "Length:" and i + 1 < len(nodes):
                length = str(nodes[i + 1].get("name") or "").strip()
            elif txt.startswith("DX:"):
                deltas = txt
            elif txt.startswith("P1:"):
                p1 = txt.removeprefix("P1:").strip()
            elif txt.startswith("P2:"):
                p2 = txt.removeprefix("P2:").strip()

    return {
        "measure_type": measure_type,
        "length": length,
        "deltas": deltas,
        "p1": p1,
        "p2": p2,
    }


def read_live_status(config: AppConfig) -> dict[str, Any]:
    """Read SatelLite running status, active tab, open modals, and UIPI/language health.

    Args:
        config: Application configuration with discovered SatelLite paths.

    Returns:
        Dictionary describing process status, active ribbon tab, open modal dialogs,
        and any configuration or privilege warnings.
    """
    t0 = time.perf_counter()
    ctrl, meta = find_main_window()
    lang_info = read_satellite_language_setting(config.satellite_appdata_dir)
    sat_version = get_pe_file_version(config.satellite_exe)

    if ctrl is None or meta is None:
        return {
            "running": False,
            "installed": config.satellite_exe is not None,
            "satellite_exe": str(config.satellite_exe) if config.satellite_exe else None,
            "satellite_version": sat_version,
            "language": lang_info,
            "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
        }

    dialogs = inspect_open_dialogs(ctrl, meta["pid"])
    uipi_warning = check_uipi_mismatch(meta["pid"])

    # Fast shallow snapshot (depth 7) to determine active tab and project title
    shallow = serialize_uia_subtree(ctrl, max_depth=7, max_nodes=300)
    parsed: PlateState | dict[str, Any] = parse_plate_state_tree(shallow) if shallow else {}

    warnings: list[str] = []
    if uipi_warning:
        warnings.append(uipi_warning)
    if lang_info.get("detected") and not lang_info.get("is_english", True):
        warnings.append(
            f"SatelLite UI language appears to be '{lang_info.get('language')}'. "
            "English UI is recommended for v0.1 selector compatibility."
        )
    for dlg in dialogs:
        if dlg.get("kind") == "error_report":
            warnings.append("ELEGOO SatelLite Error Report dialog is open; SatelLite needs to be restarted.")

    return {
        "running": True,
        "pid": meta["pid"],
        "hwnd": meta["hwnd"],
        "is_minimized": meta["is_minimized"],
        "window_title": parsed.get("window_title", meta["title"]),
        "project_name": parsed.get("project_name"),
        "has_unsaved_changes": parsed.get("has_unsaved_changes", False),
        "active_tab": parsed.get("active_tab"),
        "dialogs": dialogs,
        "has_blocking_dialog": len(dialogs) > 0,
        "satellite_version": sat_version,
        "selector_version": SATELLITE_SELECTOR_VERSION,
        "language": lang_info,
        "warnings": warnings,
        "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
    }


def read_live_plate_state(config: AppConfig) -> dict[str, Any]:
    """Read full structured plate telemetry, profiles, loaded parts, and cavity results.

    Automatically restores the SatelLite window if minimized and expands the
    ``All Information`` telemetry section on the ``Prepare`` tab when collapsed.

    Args:
        config: Application configuration (reserved for future state hooks).

    Returns:
        Dictionary merging ``ok``, ``running``, ``pid``, ``dialogs``, ``elapsed_ms``,
        and all :class:`~elegoo_satellite_mcp.types.PlateState` fields.
    """
    _ = config
    t0 = time.perf_counter()
    ctrl, meta = find_main_window()
    if ctrl is None or meta is None:
        return {"ok": False, "running": False, "error": "ELEGOO SatelLite is not running."}

    ensure_restored(meta["hwnd"])
    dialogs = inspect_open_dialogs(ctrl, meta["pid"])

    # If the All Information section on Prepare tab is collapsed (Volume label missing), expand it
    tree = serialize_uia_subtree(ctrl, max_depth=24, max_nodes=2500)
    if tree is None:
        return {"ok": False, "running": True, "error": "Failed to read SatelLite UIA tree."}

    parsed = parse_plate_state_tree(tree)
    if (
        parsed["active_tab"] == SELECTORS.tab_prepare
        and parsed["telemetry"]["volume_ml"] is None
        and not dialogs
    ):
        if _try_expand_all_information(ctrl):
            tree = serialize_uia_subtree(ctrl, max_depth=24, max_nodes=2500)
            if tree is not None:
                parsed = parse_plate_state_tree(tree)

    return {
        "ok": True,
        "running": True,
        "pid": meta["pid"],
        "dialogs": dialogs,
        "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
        **parsed,
    }


def dump_live_ui_controls(
    *,
    filter_text: str = "",
    control_type: str = "",
    max_depth: int = 18,
    limit: int = 150,
) -> dict[str, Any]:
    """Dump flattened live Windows UIA controls for selector debugging and diagnostics.

    Args:
        filter_text: Optional case-insensitive substring matched against control
            ``name``, ``class_name``, ``automation_id``, or ``value``.
        control_type: Optional case-insensitive substring matched against
            ``ControlTypeName`` (e.g. ``"ButtonControl"``).
        max_depth: Maximum UIA tree traversal depth (clamped to ``28``).
        limit: Maximum number of matched controls returned (clamped to ``1..500``).

    Returns:
        Result dictionary with scan statistics and matched control summaries.
    """
    t0 = time.perf_counter()
    ctrl, meta = find_main_window()
    if ctrl is None or meta is None:
        return {"ok": False, "running": False, "error": "ELEGOO SatelLite is not running."}

    tree = serialize_uia_subtree(ctrl, max_depth=min(max_depth, 28), max_nodes=3500)
    if tree is None:
        return {"ok": False, "running": True, "error": "Unable to read UIA control tree."}

    flat: list[Mapping[str, Any]] = []
    _flatten(tree, flat)

    needle = filter_text.strip().lower()
    ctype_needle = control_type.strip().lower()
    matched: list[dict[str, Any]] = []
    for node in flat:
        slim = {k: v for k, v in node.items() if k != "children"}
        if ctype_needle and ctype_needle not in str(slim.get("control_type", "")).lower():
            continue
        if needle:
            hay = " ".join(
                str(slim.get(field) or "") for field in ("name", "class_name", "automation_id", "value")
            ).lower()
            if needle not in hay:
                continue
        elif not (slim.get("name") or slim.get("automation_id") or slim.get("value")):
            continue
        matched.append(slim)

    capped = matched[: max(1, min(limit, 500))]
    return {
        "ok": True,
        "pid": meta["pid"],
        "total_controls_scanned": len(flat),
        "matched_count": len(matched),
        "returned_count": len(capped),
        "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
        "controls": capped,
    }


def collect_doctor_report(config: AppConfig, uvtools_version: str | None = None) -> dict[str, Any]:
    """Run a comprehensive environment self-check for SatelLite UIA and UVtools.

    Args:
        config: Resolved local application configuration.
        uvtools_version: Optional version string previously queried from ``UVtoolsCmd``.

    Returns:
        Health report containing boolean ``healthy``, individual ``checks``,
        discovered ``environment`` paths, ``live_satellite`` status, and ``issues``.
    """
    desktop_ok = is_interactive_desktop_accessible()
    lang_info = read_satellite_language_setting(config.satellite_appdata_dir)
    sat_version = get_pe_file_version(config.satellite_exe)
    mcp_elevated = is_process_elevated(None)

    status: dict[str, Any] = {"running": False}
    if desktop_ok:
        status = read_live_status(config)

    checks = {
        "windows_interactive_desktop": desktop_ok,
        "satellite_executable_found": config.satellite_exe is not None,
        "satellite_appdata_found": config.satellite_appdata_dir is not None,
        "satellite_english_ui": bool(lang_info.get("is_english", True)),
        "uvtools_executable_found": config.uvtools_cmd is not None,
        "no_uipi_privilege_mismatch": not any("Administrator" in w for w in status.get("warnings", [])),
    }

    issues: list[str] = []
    if not desktop_ok:
        issues.append(
            "Interactive Windows desktop is not accessible (0 top-level windows visible). "
            "Run elegoo-satellite-mcp in an interactive desktop user session, not Session 0 or an isolated sandbox."
        )
    if config.satellite_exe is None:
        issues.append(
            "ELEGOO SatelLite.exe was not found in standard paths. Install ELEGOO SatelLite or set SATELLITE_EXE."
        )
    if not checks["satellite_english_ui"]:
        issues.append(
            f"SatelLite UI language is set to '{lang_info.get('language')}'. Switch SatelLite to English for v0.1 UIA selectors."
        )
    issues.extend(status.get("warnings", []))

    return {
        "healthy": (
            checks["windows_interactive_desktop"]
            and checks["satellite_executable_found"]
            and checks["no_uipi_privilege_mismatch"]
        ),
        "checks": checks,
        "environment": {
            "satellite_exe": str(config.satellite_exe) if config.satellite_exe else None,
            "satellite_version": sat_version,
            "satellite_appdata_dir": (
                str(config.satellite_appdata_dir) if config.satellite_appdata_dir else None
            ),
            "uvtools_cmd": str(config.uvtools_cmd) if config.uvtools_cmd else None,
            "uvtools_version": uvtools_version,
            "mcp_process_elevated": mcp_elevated,
            "selector_version": SATELLITE_SELECTOR_VERSION,
        },
        "live_satellite": {
            "running": status.get("running", False),
            "pid": status.get("pid"),
            "active_tab": status.get("active_tab"),
            "dialogs": status.get("dialogs", []),
        },
        "issues": issues,
    }


def _try_expand_all_information(main_ctrl: Any) -> bool:
    """Click the ``All Information`` toggle inside ``PartListDock`` if collapsed."""
    try:
        dock = main_ctrl.Control(searchDepth=5, AutomationId=SELECTORS.part_list_dock_id)
        if not dock.Exists(0.5, 0):
            return False
        lbl = dock.TextControl(searchDepth=16, Name=SELECTORS.label_all_info)
        if lbl.Exists(0.5, 0):
            btn = lbl.GetParentControl()
            if btn is not None:
                btn.GetInvokePattern().Invoke()
                time.sleep(0.25)
                return True
    except Exception:
        pass
    return False


def _parse_basic_info_dock(dock: Mapping[str, Any], state: PlateState) -> None:
    """Populate printer, resin, build plate dimensions, and telemetry from ``BasicInfoDockWidget``."""
    nodes: list[Mapping[str, Any]] = []
    _flatten(dock, nodes)

    # Extract Printer and Resin VoxComboBoxes (in vertical/tree order: 1st is Printer, 2nd is Resin)
    vox_combos = [n for n in nodes if n.get("class_name") == SELECTORS.combo_box_class]
    if len(vox_combos) >= 1:
        p_combo = vox_combos[0]
        state["printer"] = str(p_combo["value"]) if p_combo.get("value") else None
        state["available_printers"] = [
            item for item in _extract_combo_items(p_combo) if item and not item.startswith("--")
        ]
    if len(vox_combos) >= 2:
        r_combo = vox_combos[1]
        state["resin"] = str(r_combo["value"]) if r_combo.get("value") else None
        state["available_resins"] = [item for item in _extract_combo_items(r_combo) if item]

    # Sequential QLabel key -> value pairing inside BasicInfoDockWidget
    text_labels = [
        str(n.get("name") or "").strip()
        for n in nodes
        if n.get("control_type") == "TextControl" and str(n.get("name") or "").strip()
    ]

    plate_xyz: dict[str, float] = {}
    idx = 0
    while idx < len(text_labels) - 1:
        cur = text_labels[idx]
        nxt = text_labels[idx + 1]
        if cur in ("X", "Y", "Z") and "mm" in nxt:
            num = _parse_first_float(nxt)
            if num is not None:
                plate_xyz[cur.lower()] = num
            idx += 2
            continue
        if cur == SELECTORS.label_volume:
            state["telemetry"]["volume_ml"] = _parse_first_float(nxt)
            idx += 2
            continue
        if cur == SELECTORS.label_weight:
            state["telemetry"]["weight_g"] = _parse_first_float(nxt)
            idx += 2
            continue
        if cur == SELECTORS.label_layers:
            val_f = _parse_first_float(nxt)
            state["telemetry"]["layers"] = int(val_f) if val_f is not None else None
            idx += 2
            continue
        if cur == SELECTORS.label_layer_thickness:
            state["telemetry"]["layer_thickness_um"] = _parse_first_float(nxt)
            idx += 2
            continue
        if cur == SELECTORS.label_print_time:
            state["telemetry"]["print_time"] = nxt
            state["telemetry"]["print_time_s"] = parse_duration_seconds(nxt)
            idx += 2
            continue
        if cur == SELECTORS.label_price:
            state["telemetry"]["price"] = nxt
            idx += 2
            continue
        idx += 1

    if plate_xyz:
        state["build_plate_mm"] = plate_xyz


def _parse_mesh_tree(mesh_tree: Mapping[str, Any], state: PlateState) -> None:
    """Group flat sibling ``TreeItemControl`` entries into ``on_platform`` vs ``outside_platform``."""
    on_platform: list[str] = []
    outside_platform: list[str] = []
    section = "before"

    for child in mesh_tree.get("children", []):
        if child.get("control_type") != "TreeItemControl":
            continue
        name = str(child.get("name") or "").strip()
        if not name:
            continue
        if name.startswith(SELECTORS.tree_platform_prefix):
            section = "on_platform"
            continue
        if name == SELECTORS.tree_outside_label:
            section = "outside"
            continue
        if section == "on_platform":
            on_platform.append(name)
        elif section == "outside":
            outside_platform.append(name)
        else:
            on_platform.append(name)

    state["parts"] = {
        "on_platform": on_platform,
        "outside_platform": outside_platform,
        "total_count": len(on_platform) + len(outside_platform),
    }


def _parse_model_check(model_check: Mapping[str, Any]) -> CavityCheckState:
    """Parse ``WidgetModelCheck`` configuration and the 4-column cavity results table."""
    nodes: list[Mapping[str, Any]] = []
    _flatten(model_check, nodes)

    max_cavities: int | None = None
    check_type: str | None = None
    for n in nodes:
        if n.get("control_type") == "SpinnerControl" and n.get("value") is not None:
            val_f = _parse_first_float(str(n["value"]))
            if val_f is not None:
                max_cavities = int(val_f)
        elif n.get("class_name") == SELECTORS.combo_box_class and n.get("value"):
            check_type = str(n["value"])

    cavities: list[CavityEntry] = []
    table = _find_first(model_check, control_type="TableControl")
    if table is not None:
        data_cells = [
            str(n.get("name") or n.get("value") or "").strip()
            for n in table.get("children", [])
            if n.get("control_type") in ("DataItemControl", "CustomControl", "TextControl")
            and (n.get("name") or n.get("value"))
        ]
        # Each cavity row has 4 columns: Cavity List, Volume, Closed, Drilling
        for i in range(0, len(data_cells), 4):
            chunk = data_cells[i : i + 4]
            if len(chunk) == 4:
                cavities.append(
                    {
                        "name": chunk[0],
                        "volume": chunk[1],
                        "closed": chunk[2],
                        "drilling": chunk[3],
                    }
                )

    return {
        "max_cavity_number": max_cavities,
        "check_type": check_type,
        "cavity_count": len(cavities),
        "cavities": cavities,
    }


def _parse_slice_operation_dock(slice_dock: Mapping[str, Any], state: PlateState) -> None:
    """Update printer, resin, layer count, and layer thickness from Preview's ``SliceOperationDock``."""
    nodes: list[Mapping[str, Any]] = []
    _flatten(slice_dock, nodes)
    for n in nodes:
        aid = str(n.get("automation_id") or "")
        txt = str(n.get("name") or "").strip()
        if not aid or not txt:
            continue
        if aid.endswith(SELECTORS.preview_device_text_suffix):
            state["printer"] = txt
        elif aid.endswith(SELECTORS.preview_resin_text_suffix):
            state["resin"] = txt
        elif aid.endswith(SELECTORS.preview_layers_text_suffix):
            val_f = _parse_first_float(txt)
            if val_f is not None:
                state["telemetry"]["layers"] = int(val_f)
        elif aid.endswith(SELECTORS.preview_thickness_text_suffix):
            state["telemetry"]["layer_thickness_um"] = _parse_first_float(txt)


def _parse_support_dock(support_dock: Mapping[str, Any], state: PlateState) -> None:
    """Extract the active support preset and dropdown options from ``ELEGOODockSupportWidget``."""
    nodes: list[Mapping[str, Any]] = []
    _flatten(support_dock, nodes)
    combos = [n for n in nodes if n.get("class_name") == SELECTORS.combo_box_class]
    if combos:
        state["active_support_preset"] = str(combos[0]["value"]) if combos[0].get("value") else None
        state["support_presets"] = _extract_combo_items(combos[0])


def _extract_combo_items(combo_node: Mapping[str, Any]) -> list[str]:
    """Return non-empty ``ListItemControl`` labels nested beneath a serialized combo box."""
    items: list[str] = []
    nodes: list[Mapping[str, Any]] = []
    _flatten(combo_node, nodes)
    for n in nodes:
        if n.get("control_type") == "ListItemControl":
            label = str(n.get("name") or n.get("value") or "").strip()
            if label:
                items.append(label)
    return items


def _detect_active_tab(flat: Sequence[Mapping[str, Any]]) -> str:
    """Infer the active SatelLite ribbon tab from visible docks or toggled ribbon items."""
    aids = {str(n.get("automation_id") or "") for n in flat}
    if any(aid == SELECTORS.slice_dock_id for aid in aids):
        return SELECTORS.tab_preview
    if any("VoxNetManagerMainWidget" in aid for aid in aids):
        return SELECTORS.tab_device
    if any("voxStartMainWidget" in aid for aid in aids):
        return SELECTORS.tab_start
    if any(aid == SELECTORS.part_list_dock_id for aid in aids):
        return SELECTORS.tab_prepare
    for n in flat:
        if (
            n.get("control_type") == "MenuItemControl"
            and n.get("name") in SELECTORS.ribbon_tabs
            and n.get("toggle_state") == 1
        ):
            return str(n["name"])
    return "unknown"


def _parse_project_title(title: str) -> tuple[str | None, bool]:
    """Parse ``(project_name, has_unsaved_changes)`` from SatelLite's window title bar."""
    # Example: "ELEGOO SatelLite - [*Unsaved project]"
    m = re.search(r"-\s*\[(\*?)([^\]]+)\]", title)
    if not m:
        return None, False
    return m.group(2).strip(), (m.group(1) == "*")


def _parse_first_float(text: str) -> float | None:
    """Extract the first decimal or integer number from a display string."""
    m = FLOAT_NUM_RE.search(text.replace(",", ""))
    if not m:
        return None
    try:
        return float(m.group(1))
    except ValueError:
        return None


def parse_duration_seconds(text: str) -> int | None:
    """Parse a SatelLite duration string (e.g., ``'1h42m15s'`` or ``'0h29min42s'``) into seconds.

    Args:
        text: Human-readable print duration label from SatelLite.

    Returns:
        Total duration in whole seconds, or ``None`` if ``text`` does not match.
    """
    m = DURATION_RE.fullmatch(text.strip())
    if not m or not any(m.groups()):
        return None
    hours = int(m.group(1) or 0)
    mins = int(m.group(2) or 0)
    secs = int(m.group(3) or 0)
    return hours * 3600 + mins * 60 + secs


def _flatten(node: Mapping[str, Any], out: list[Mapping[str, Any]]) -> None:
    """Append ``node`` and all recursive descendants to ``out`` in pre-order."""
    out.append(node)
    for child in node.get("children", []):
        _flatten(child, out)


def _find_first(
    node: Mapping[str, Any],
    *,
    class_name: str | None = None,
    automation_id: str | None = None,
    control_type: str | None = None,
) -> Mapping[str, Any] | None:
    """Return the first node in ``node`` matching all non-``None`` selector criteria."""
    if (
        (class_name is None or node.get("class_name") == class_name)
        and (automation_id is None or node.get("automation_id") == automation_id)
        and (control_type is None or node.get("control_type") == control_type)
    ):
        return node
    for child in node.get("children", []):
        found = _find_first(
            child,
            class_name=class_name,
            automation_id=automation_id,
            control_type=control_type,
        )
        if found is not None:
            return found
    return None


__all__ = [
    "DURATION_RE",
    "FLOAT_NUM_RE",
    "collect_doctor_report",
    "dump_live_ui_controls",
    "parse_collision_check_tree",
    "parse_device_detail_tree",
    "parse_duration_seconds",
    "parse_measure_tree",
    "parse_plate_state_tree",
    "parse_repair_report_tree",
    "parse_slice_settings_tree",
    "parse_support_advanced_tree",
    "read_live_plate_state",
    "read_live_status",
    "serialize_uia_subtree",
]
