"""Structured state and telemetry parsers for ELEGOO SatelLite UIA trees."""

from __future__ import annotations

import re
import time
from collections.abc import Mapping, Sequence
from typing import Any, Final

from elegoo_satellite_mcp.config import (
    AppConfig,
    get_pe_file_version,
    list_language_qm_files,
    read_satellite_language_setting,
)
from elegoo_satellite_mcp.types import (
    CavityCheckState,
    CavityEntry,
    LanguageSetting,
    PlateState,
    RemoteNetworkMode,
    RemotePrintDialogState,
    RemotePrintMode,
    UIAControlNode,
)
from elegoo_satellite_mcp.uia.i18n import (
    ENGLISH_CATALOG,
    SUPPORT_PARAM_CONTEXTS,
    LocaleCatalog,
    resolve_active_catalog,
)
from elegoo_satellite_mcp.uia.selectors import SATELLITE_SELECTOR_VERSION, SELECTORS
from elegoo_satellite_mcp.uia.window import (
    check_uipi_mismatch,
    ensure_restored,
    find_main_window,
    inspect_open_dialogs,
    is_interactive_desktop_accessible,
    is_process_elevated,
)

FLOAT_NUM_RE: Final[re.Pattern[str]] = re.compile(r"(-?\d+(?:[.,]\d+)*)")
DURATION_RE: Final[re.Pattern[str]] = re.compile(
    r"(?:(\d+)\s*(?:h|hr|hrs|std\.?|小时|时|時間|시간|ч|uur|godz\.?))?"
    r"\s*(?:(\d+)\s*(?:min\.?|m|分钟|分|분|мин))?"
    r"\s*(?:(\d+)\s*(?:sec\.?|sek\.?|s|秒|초|с))?",
    re.IGNORECASE,
)
COLON_DURATION_RE: Final[re.Pattern[str]] = re.compile(r"(\d+):(\d{1,2})(?::(\d{1,2}))?")
FLOAT_UNIT_RE: Final[re.Pattern[str]] = re.compile(r"(?:mm|ml|um|µm|μm|g\b|%|°|s\b)", re.IGNORECASE)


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
    is_selected: bool | None = None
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
    if ctype == "RadioButtonControl":
        try:
            is_selected = bool(ctrl.GetSelectionItemPattern().IsSelected)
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
    if is_selected is not None:
        node["is_selected"] = is_selected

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


def parse_plate_state_tree(
    root_tree: Mapping[str, Any],
    *,
    catalog: LocaleCatalog | None = None,
) -> PlateState:
    """Extract structured slicer state from a serialized UIA tree dictionary.

    This parser is pure and offline-testable against recorded JSON fixtures without
    requiring Windows or a live ELEGOO SatelLite process.

    Args:
        root_tree: Serialized root UIA control dictionary (as produced by
            :func:`serialize_uia_subtree` or ``scripts/probe_uia.py``).
        catalog: Optional :class:`~elegoo_satellite_mcp.uia.i18n.LocaleCatalog` for
            localized UI labels (defaults to English).

    Returns:
        Structured :class:`~elegoo_satellite_mcp.types.PlateState` snapshot.
    """
    cat = catalog or ENGLISH_CATALOG
    flat: list[Mapping[str, Any]] = []
    _flatten(root_tree, flat)

    title_text = str(root_tree.get("name") or "ELEGOO SatelLite")
    for n in flat:
        if n.get("automation_id") == SELECTORS.title_label_id and n.get("name"):
            title_text = str(n["name"])
            break

    project_name, has_unsaved = _parse_project_title(title_text)
    active_tab = _detect_active_tab(flat, cat)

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
        _parse_basic_info_dock(basic_dock, state, cat)

    support_dock = _find_first(root_tree, class_name=SELECTORS.support_dock_class)
    if support_dock is not None:
        state["in_support_mode"] = True
        _parse_support_dock(support_dock, state)

    mesh_tree = _find_first(root_tree, class_name=SELECTORS.mesh_tree_class)
    if mesh_tree is not None:
        _parse_mesh_tree(mesh_tree, state, cat)

    model_check = _find_first(root_tree, class_name=SELECTORS.model_check_class)
    if model_check is not None:
        state["cavity_check"] = _parse_model_check(model_check, cat)

    # 2. Parse Preview tab SliceOperationDock (overrides/fills printer, resin, layers, thickness)
    slice_dock = _find_first(root_tree, automation_id=SELECTORS.slice_dock_id)
    if slice_dock is not None:
        _parse_slice_operation_dock(slice_dock, state)

    return state


def parse_repair_report_tree(
    root_tree: Mapping[str, Any],
    *,
    catalog: LocaleCatalog | None = None,
) -> dict[str, Any]:
    """Parse Before/After mesh diagnostics from a serialized ``DialogAutoRepair`` tree.

    Args:
        root_tree: Serialized UIA tree containing ``DialogAutoRepair``.
        catalog: Optional :class:`~elegoo_satellite_mcp.uia.i18n.LocaleCatalog` for
            localized diagnostic labels (defaults to English).

    Returns:
        Dictionary with ``before``, ``after``, and ``repaired_fields`` summary.
    """
    cat = catalog or ENGLISH_CATALOG
    panel = _find_first(root_tree, class_name=SELECTORS.repair_class) or root_tree
    nodes: list[Mapping[str, Any]] = []
    _flatten(panel, nodes)

    key_to_field: dict[str, str] = {
        "repair_vertices": "vertices",
        "repair_triangles": "triangles",
        "repair_mesh_shells": "mesh_shells",
        "repair_bad_edges": "bad_edges",
        "repair_holes": "holes",
        "repair_incorrect_normals": "incorrect_normals",
        "repair_intersections": "intersections",
    }
    repair_keys = tuple(key_to_field.keys())

    before: dict[str, int | None] = {}
    after: dict[str, int | None] = {}

    idx = 0
    while idx < len(nodes):
        node = nodes[idx]
        if node.get("control_type") == "TextControl":
            lbl = str(node.get("name") or "").strip()
            matched_k = cat.match_any_key(lbl, repair_keys, ignore_case=True, strip_colon=True)
            if matched_k is not None:
                field_name = key_to_field[matched_k]
                edits: list[int | None] = []
                scan = idx + 1
                while scan < len(nodes) and len(edits) < 2:
                    cand = nodes[scan]
                    if cand.get("control_type") == "TextControl":
                        cand_lbl = str(cand.get("name") or "").strip()
                        if cat.match_any_key(cand_lbl, repair_keys, ignore_case=True, strip_colon=True):
                            break
                    if cand.get("control_type") == "EditControl" and cand.get("value") is not None:
                        num = _parse_first_float(str(cand["value"]), prefer_thousands_comma=True)
                        edits.append(int(num) if num is not None else None)
                    scan += 1
                if len(edits) >= 1:
                    before[field_name] = edits[0]
                if len(edits) >= 2:
                    after[field_name] = edits[1]
        idx += 1

    repaired_fields = [k for k in before if k in after and before[k] != after[k]]
    return {
        "before": before,
        "after": after,
        "repaired_fields": repaired_fields,
    }


def parse_collision_check_tree(
    root_tree: Mapping[str, Any],
    *,
    catalog: LocaleCatalog | None = None,
) -> dict[str, Any]:
    """Parse ``Elegoo::WidgetCollisionCheck`` detection mode, status, and collision rows.

    Args:
        root_tree: Serialized UIA tree containing ``Elegoo::WidgetCollisionCheck``.
        catalog: Optional :class:`~elegoo_satellite_mcp.uia.i18n.LocaleCatalog` for
            localized labels (defaults to English).

    Returns:
        Dictionary with ``detection_type``, ``status_message``, ``collision_count``,
        and ``collisions``.
    """
    cat = catalog or ENGLISH_CATALOG
    panel = _find_first(root_tree, class_name=SELECTORS.collision_check_class) or root_tree
    nodes: list[Mapping[str, Any]] = []
    _flatten(panel, nodes)

    static_ignore_keys = (
        "label_collision_detection",
        "label_remove_collision",
        "label_start_detection",
        "label_start_check",
    )

    detection_type: str | None = None
    status_message: str | None = None
    fallback_status: str | None = None
    for n in nodes:
        if n.get("class_name") == SELECTORS.combo_box_class and n.get("value"):
            detection_type = cat.canonical_check_mode(str(n["value"]).strip())
        elif n.get("control_type") == "TextControl":
            txt = str(n.get("name") or "").strip()
            if not txt:
                continue
            if cat.match_any_key(txt, static_ignore_keys, ignore_case=True):
                continue
            if "collision" in txt.lower():
                status_message = txt
            elif txt.endswith((".", "。")) and fallback_status is None:
                fallback_status = txt

    if status_message is None:
        status_message = fallback_status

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


def parse_slice_settings_tree(
    root_tree: Mapping[str, Any],
    *,
    catalog: LocaleCatalog | None = None,
) -> dict[str, Any]:
    """Parse Printer, Resin, Slice Parameters, and Advanced settings from ``DeviceInfoWidget``.

    Args:
        root_tree: Serialized UIA tree containing ``VoxStart::DeviceInfo_Central_ParamWidget``.
        catalog: Optional :class:`~elegoo_satellite_mcp.uia.i18n.LocaleCatalog` for
            localized parameter labels (defaults to English).

    Returns:
        Structured dictionary with ``device``, ``resin``, ``parameters``, ``advanced``,
        and available ``configurations``.
    """
    cat = catalog or ENGLISH_CATALOG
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

    # Sequential localized label -> next input control matching for unnamed controls
    seq_key_map: dict[str, tuple[dict[str, Any], str, str]] = {
        "slice_machine_name": (device, "machine_name", "val"),
        "slice_notes": (device, "notes", "val"),
        "slice_layer_height": (parameters, "layer_height_mm", "float"),
        "slice_bottom_layer_count": (parameters, "bottom_layer_count", "int"),
        "slice_transition_layers": (parameters, "transition_layers", "int"),
        "slice_anti_aliasing_level": (advanced, "anti_aliasing_level", "val"),
        "slice_gray_level": (advanced, "gray_level", "val"),
        "slice_image_blur_level": (advanced, "image_blur_level", "val"),
        "slice_scale_factor_x": (advanced, "scale_factor_x", "float"),
        "slice_scale_factor_y": (advanced, "scale_factor_y", "float"),
        "slice_scale_factor_z": (advanced, "scale_factor_z", "float"),
        "slice_bottom_light_pwm": (advanced, "bottom_light_pwm", "int"),
        "slice_light_pwm": (advanced, "light_pwm", "int"),
        "slice_tolerance_compensation": (advanced, "tolerance_compensation_mm", "float"),
    }
    seq_keys = tuple(seq_key_map.keys())

    for i, n in enumerate(nodes):
        if n.get("control_type") != "TextControl":
            continue
        lbl = str(n.get("name") or "").strip()
        matched_k = cat.match_any_key(lbl, seq_keys, ignore_case=True, strip_colon=True)
        if matched_k is None:
            continue
        bucket, key, kind = seq_key_map[matched_k]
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
                    num = _parse_first_float(raw_val, prefer_thousands_comma=True)
                    bucket[key] = int(num) if num is not None else None
                break

    return {
        "device": device,
        "resin": resin,
        "parameters": parameters,
        "advanced": advanced,
        "configurations": configurations,
    }


def parse_support_advanced_tree(
    root_tree: Mapping[str, Any],
    *,
    catalog: LocaleCatalog | None = None,
) -> dict[str, Any]:
    """Parse Support Advanced Mode parameters from ``Elegoo::DialogSupportParamInTabPrepare``.

    Section headers and parameter names are normalized back to canonical English keys
    when a non-English :class:`LocaleCatalog` is active so MCP clients receive a
    consistent schema across all 18 UI languages.

    Args:
        root_tree: Serialized UIA tree containing ``Elegoo::DialogSupportParamInTabPrepare``.
        catalog: Optional :class:`~elegoo_satellite_mcp.uia.i18n.LocaleCatalog`.

    Returns:
        Dictionary with ``support_type``, quick ``settings``, and per-section
        ``sections`` parameter maps.
    """
    cat = catalog or ENGLISH_CATALOG
    panel = _find_first(root_tree, class_name=SELECTORS.support_advanced_class) or root_tree
    nodes: list[Mapping[str, Any]] = []
    _flatten(panel, nodes)

    support_type: str | None = None
    settings: dict[str, Any] = {}
    sections: dict[str, dict[str, Any]] = {}

    type_labels = {lbl.lower() for lbl in cat.translate_english_label("Type", contexts=SUPPORT_PARAM_CONTEXTS)}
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
                canonical_sec = cat.canonical_support_section(ch_name)
                if canonical_sec is not None:
                    current_section = canonical_sec
                    sections.setdefault(current_section, {})
                    break
            continue

        if cls != "VoxLabel" or not name or name.lower() in type_labels:
            continue

        # Special case: top quick-settings checkbox precedes its VoxLabel
        if not in_detail and cat.matches(name, "support_generate_internal_shell", ignore_case=True):
            if i > 0 and nodes[i - 1].get("control_type") == "CheckBoxControl":
                settings["Generate Internal Support for Shell"] = bool(nodes[i - 1].get("toggle_state"))
            continue

        canonical_name = cat.to_english_label(name, contexts=SUPPORT_PARAM_CONTEXTS)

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
                target_bucket[canonical_name] = val if val is not None else str(cand["value"]).strip()
                break
            if cand_type == "ComboBoxControl" and cand.get("value") is not None:
                target_bucket[canonical_name] = str(cand["value"]).strip()
                break
            if cand_type == "CheckBoxControl" and cand_cls != "ElegooPushButton":
                target_bucket[canonical_name] = bool(cand.get("toggle_state"))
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


def parse_remote_print_dialog_tree(root_tree: Mapping[str, Any]) -> RemotePrintDialogState:
    """Parse live state from SatelLite's ``VoxNetManager::ManageDeviceDialog`` tree.

    Args:
        root_tree: Serialized UIA tree containing ``VoxNetManager::ManageDeviceDialog``.

    Returns:
        Structured :class:`~elegoo_satellite_mcp.types.RemotePrintDialogState` snapshot.
    """
    dlg = _find_first(root_tree, class_name=SELECTORS.remote_print_dialog_class)
    if dlg is None:
        return {
            "open": False,
            "network_mode": None,
            "print_mode": None,
            "search_query": "",
            "visible_row_count": 0,
            "all_selected": False,
            "selection_active": False,
            "send_enabled": False,
            "send_button_label": "",
        }

    nodes: list[Mapping[str, Any]] = []
    _flatten(dlg, nodes)

    network_mode: RemoteNetworkMode | None = None
    print_mode: RemotePrintMode | None = None
    search_query = ""
    all_selected = False
    selection_active = False
    send_enabled = False
    send_button_label = ""

    for n in nodes:
        aid = str(n.get("automation_id") or "")
        if aid.endswith(SELECTORS.remote_print_lan_btn_suffix):
            if n.get("toggle_state") == 1:
                network_mode = "lan"
        elif aid.endswith(SELECTORS.remote_print_wan_btn_suffix):
            if n.get("toggle_state") == 1:
                network_mode = "wan"
        elif aid.endswith(SELECTORS.remote_print_print_now_suffix):
            if n.get("is_selected"):
                print_mode = "print_now"
        elif aid.endswith(SELECTORS.remote_print_send_only_suffix):
            if n.get("is_selected"):
                print_mode = "send_only"
        elif aid.endswith(SELECTORS.remote_print_search_edit_suffix):
            search_query = str(n.get("value") or "")
        elif aid.endswith(SELECTORS.remote_print_all_chk_suffix):
            all_selected = bool(n.get("toggle_state"))
        elif aid.endswith(SELECTORS.remote_print_del_btn_suffix):
            selection_active = bool(n.get("is_enabled"))
        elif aid.endswith(SELECTORS.remote_print_send_btn_suffix):
            send_enabled = bool(n.get("is_enabled"))
            send_button_label = str(n.get("name") or "").strip()

    visible_row_count = 0
    table = _find_first(dlg, class_name=SELECTORS.remote_print_table_class)
    if table is not None:
        data_items = [
            ch for ch in table.get("children", []) if ch.get("control_type") == "DataItemControl"
        ]
        row_bands: set[tuple[int, int]] = set()
        for item in data_items:
            rect = item.get("rect")
            if isinstance(rect, list) and len(rect) == 4 and rect[3] > rect[1]:
                row_bands.add((int(rect[1]), int(rect[3])))
        if row_bands:
            visible_row_count = len(row_bands)
        elif data_items:
            # Fallback for synthetic fixtures without bounding rects
            visible_row_count = max(1, len({str(i.get("row", idx)) for idx, i in enumerate(data_items)}))

    return {
        "open": True,
        "network_mode": network_mode,
        "print_mode": print_mode,
        "search_query": search_query,
        "visible_row_count": visible_row_count,
        "all_selected": all_selected,
        "selection_active": selection_active,
        "send_enabled": send_enabled,
        "send_button_label": send_button_label,
    }


def parse_measure_tree(
    root_tree: Mapping[str, Any],
    *,
    catalog: LocaleCatalog | None = None,
) -> dict[str, Any]:
    """Parse measurement readings from a serialized ``DockWidgetMeasurement`` tree.

    Args:
        root_tree: Serialized UIA tree containing ``DockWidgetMeasurement``.
        catalog: Optional :class:`~elegoo_satellite_mcp.uia.i18n.LocaleCatalog`.

    Returns:
        Dictionary with ``measure_type``, ``length``, ``deltas``, ``p1``, and ``p2``.
    """
    cat = catalog or ENGLISH_CATALOG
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
            measure_type = cat.canonical_measure_type(str(n["value"]).strip())
        elif ctype == "TextControl":
            txt = str(n.get("name") or "").strip()
            if cat.matches(txt, "measure_length", ignore_case=True, strip_colon=True) and i + 1 < len(nodes):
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


def _combo_list_items(combo_node: Mapping[str, Any], *, current_value: str | None = None) -> list[str]:
    """Extract non-empty ``ListItemControl`` names from a serialized combo box subtree."""
    nodes: list[Mapping[str, Any]] = []
    _flatten(combo_node, nodes)
    items: list[str] = []
    if current_value and current_value.strip():
        items.append(current_value.strip())
    for n in nodes:
        if n.get("control_type") == "ListItemControl":
            nm = str(n.get("name") or "").strip()
            if nm and nm not in items:
                items.append(nm)
    return items


def parse_preferences_page_tree(
    root_tree: Mapping[str, Any],
    *,
    catalog: LocaleCatalog | None = None,
) -> dict[str, Any]:
    """Parse the active page of SatelLite's ``ElegooOptionsDialog`` (Preferences).

    Handles all three pages mounted inside the dialog's ``QStackedWidget``:
    ``General`` (``OptionsPageGeneralBase``), ``Display`` (``OptionsDisplayPageBase``),
    and ``Advanced`` (``OptionsDialogPage``).

    Args:
        root_tree: Serialized UIA tree containing ``OptionsDialogBase`` or one of its pages.
        catalog: Optional :class:`~elegoo_satellite_mcp.uia.i18n.LocaleCatalog`.

    Returns:
        Dictionary with ``section`` (``"general"``, ``"display"``, ``"advanced"``, or
        ``"unknown"``) and ``values`` for the active page.
    """
    cat = catalog or ENGLISH_CATALOG
    dialog = _find_first(root_tree, class_name=SELECTORS.preferences_dialog_class) or root_tree

    general_page = _find_first(dialog, class_name=SELECTORS.preferences_general_page_class)
    if general_page is not None:
        nodes: list[Mapping[str, Any]] = []
        _flatten(general_page, nodes)
        combos = [n for n in nodes if n.get("class_name") == SELECTORS.combo_box_class]
        radios = [n for n in nodes if n.get("control_type") == "RadioButtonControl"]
        checkboxes = [
            n
            for n in nodes
            if n.get("control_type") == "CheckBoxControl" and n.get("class_name") == "QCheckBox"
        ]
        spinners = [n for n in nodes if n.get("class_name") == "VoxQuantitySpinBox"]

        language = str(combos[0].get("value") or "").strip() if len(combos) >= 1 else None
        region = str(combos[1].get("value") or "").strip() if len(combos) >= 2 else None

        theme: str | None = None
        unit: str | None = None
        for idx, r in enumerate(radios):
            if not r.get("is_selected"):
                continue
            r_name = str(r.get("name") or "").strip()
            if cat.matches(r_name, "pref_theme_dark", ignore_case=True):
                theme = "Dark"
            elif cat.matches(r_name, "pref_theme_light", ignore_case=True):
                theme = "Light"
            elif cat.matches(r_name, "pref_unit_mm", ignore_case=True):
                unit = "mm"
            elif cat.matches(r_name, "pref_unit_inches", ignore_case=True):
                unit = "inches"
            elif idx == 0:
                theme = "Dark"
            elif idx == 1:
                theme = "Light"
            elif idx == 2:
                unit = "mm"
            elif idx == 3:
                unit = "inches"

        values: dict[str, Any] = {
            "language": language,
            "available_languages": _combo_list_items(combos[0], current_value=language)
            if len(combos) >= 1
            else [],
            "region": region,
            "available_regions": _combo_list_items(combos[1], current_value=region)
            if len(combos) >= 2
            else [],
            "theme": theme,
            "unit": unit,
            "auto_convert_mm_to_inches": bool(checkboxes[0].get("toggle_state"))
            if len(checkboxes) >= 1
            else None,
            "auto_convert_mm_to_inches_max": _parse_first_float(str(spinners[0].get("value") or ""))
            if len(spinners) >= 1
            else None,
            "auto_convert_inches_to_mm": bool(checkboxes[1].get("toggle_state"))
            if len(checkboxes) >= 2
            else None,
            "auto_convert_inches_to_mm_max": _parse_first_float(str(spinners[1].get("value") or ""))
            if len(spinners) >= 2
            else None,
        }
        return {"section": "general", "values": values}

    display_page = _find_first(dialog, class_name=SELECTORS.preferences_display_page_class)
    if display_page is not None:
        nodes = []
        _flatten(display_page, nodes)
        radios = [n for n in nodes if n.get("control_type") == "RadioButtonControl"]
        spinners = [n for n in nodes if n.get("class_name") == "VoxQuantitySpinBox"]

        projection_mode: str | None = None
        for idx, r in enumerate(radios):
            if not r.get("is_selected"):
                continue
            r_name = str(r.get("name") or "").strip()
            if cat.matches(r_name, "pref_proj_orthographic", ignore_case=True):
                projection_mode = "Orthographic"
            elif cat.matches(r_name, "pref_proj_perspective", ignore_case=True):
                projection_mode = "Perspective"
            elif idx == 0:
                projection_mode = "Orthographic"
            elif idx == 1:
                projection_mode = "Perspective"

        return {
            "section": "display",
            "values": {
                "projection_mode": projection_mode,
                "build_plate_mesh_x_mm": _parse_first_float(str(spinners[0].get("value") or ""))
                if len(spinners) >= 1
                else None,
                "build_plate_mesh_y_mm": _parse_first_float(str(spinners[1].get("value") or ""))
                if len(spinners) >= 2
                else None,
            },
        }

    advanced_page = _find_first(dialog, class_name=SELECTORS.preferences_advanced_page_class)
    if advanced_page is not None:
        nodes = []
        _flatten(advanced_page, nodes)
        adv_key_specs: tuple[tuple[str, str], ...] = (
            ("pref_adv_large_model_reminder", "large_model_reminder"),
            ("pref_adv_auto_repair_models", "auto_repair_models"),
            ("pref_adv_cavity_detection", "cavity_detection"),
            ("pref_adv_overlapping_model_detection", "overlapping_model_detection"),
            ("pref_adv_merge_repair_popups", "merge_repair_popups"),
            ("pref_adv_backup_slice_files", "backup_slice_files"),
            ("pref_adv_save_print_history", "save_print_history"),
        )
        adv_msg_keys = tuple(k for k, _ in adv_key_specs)
        adv_msg_to_field = dict(adv_key_specs)
        adv_values: dict[str, bool | None] = {}

        for idx, n in enumerate(nodes):
            if n.get("control_type") != "TextControl":
                continue
            lbl = str(n.get("name") or "").strip()
            matched_k = cat.match_any_key(lbl, adv_msg_keys, ignore_case=True)
            if matched_k is None:
                continue
            field_name = adv_msg_to_field[matched_k]
            pair: list[Mapping[str, Any]] = []
            for cand in nodes[idx + 1 : idx + 6]:
                if cand.get("control_type") == "TextControl":
                    break
                if cand.get("control_type") == "RadioButtonControl":
                    pair.append(cand)
                    if len(pair) == 2:
                        break
            if len(pair) >= 2:
                adv_values[field_name] = bool(pair[0].get("is_selected"))

        # Positional fallback for any keys not matched by label
        all_radios = [n for n in nodes if n.get("control_type") == "RadioButtonControl"]
        for pair_idx, (_, field_name) in enumerate(adv_key_specs):
            if field_name not in adv_values and len(all_radios) >= (pair_idx + 1) * 2:
                adv_values[field_name] = bool(all_radios[pair_idx * 2].get("is_selected"))

        return {"section": "advanced", "values": adv_values}

    return {"section": "unknown", "values": {}}


def parse_resin_calibration_tree(
    root_tree: Mapping[str, Any],
    *,
    catalog: LocaleCatalog | None = None,
) -> dict[str, Any]:
    """Parse printer, resin, exposure, model, and area fields from ``ResinCalibrationDialog``.

    Args:
        root_tree: Serialized UIA tree containing ``VoxStart::ResinCalibrationDialog``.
        catalog: Optional :class:`~elegoo_satellite_mcp.uia.i18n.LocaleCatalog`.

    Returns:
        Structured dictionary describing the current Resin Calibration configuration
        and supported printer/resin/area options.
    """
    cat = catalog or ENGLISH_CATALOG
    dialog = _find_first(root_tree, class_name=SELECTORS.resin_calibration_dialog_class) or root_tree
    nodes: list[Mapping[str, Any]] = []
    _flatten(dialog, nodes)

    combos = [n for n in nodes if n.get("class_name") == SELECTORS.combo_box_class]
    spinners = [n for n in nodes if n.get("class_name") == "VoxQuantitySpinBox"]
    radios = [n for n in nodes if n.get("control_type") == "RadioButtonControl"]

    printer = str(combos[0].get("value") or "").strip() if len(combos) >= 1 else None
    available_printers = _combo_list_items(combos[0]) if len(combos) >= 1 else []

    resin = str(combos[1].get("value") or "").strip() if len(combos) >= 2 else None
    raw_resins = _combo_list_items(combos[1]) if len(combos) >= 2 else []
    available_resins = [
        item for item in raw_resins if not cat.matches(item, "calib_select_more", ignore_case=True)
    ]

    default_model = str(combos[2].get("value") or "").strip() if len(combos) >= 3 else None
    available_default_models = _combo_list_items(combos[2]) if len(combos) >= 3 else []
    default_model_enabled = bool(combos[2].get("is_enabled", False)) if len(combos) >= 3 else False

    area_raw = str(combos[3].get("value") or "").strip() if len(combos) >= 4 else ""
    area_num = _parse_first_float(area_raw)
    area_count = int(area_num) if area_num is not None else None
    raw_areas = _combo_list_items(combos[3]) if len(combos) >= 4 else []
    available_area_counts: list[int] = []
    for item in raw_areas:
        num = _parse_first_float(item)
        if num is not None:
            available_area_counts.append(int(num))

    optimal_exposure_s = (
        _parse_first_float(str(spinners[0].get("value") or "")) if len(spinners) >= 1 else None
    )
    time_step_s = (
        _parse_first_float(str(spinners[1].get("value") or "")) if len(spinners) >= 2 else None
    )

    model_source: str | None = None
    object_list_enabled = False
    if len(radios) >= 1 and radios[0].get("is_selected"):
        model_source = "default"
    if len(radios) >= 2:
        object_list_enabled = bool(radios[1].get("is_enabled", False))
        if radios[1].get("is_selected"):
            model_source = "object_list"

    return {
        "printer": printer,
        "available_printers": available_printers,
        "resin": resin,
        "available_resins": available_resins,
        "optimal_exposure_s": optimal_exposure_s,
        "time_step_s": time_step_s,
        "model_source": model_source,
        "default_model": default_model,
        "default_model_enabled": default_model_enabled,
        "available_default_models": available_default_models,
        "object_list_enabled": object_list_enabled,
        "area_count": area_count,
        "available_area_counts": available_area_counts,
    }


def _build_language_report(
    config: AppConfig,
    *,
    catalog: LocaleCatalog | None = None,
) -> LanguageSetting:
    """Combine ``local.ini``, installed ``.qm`` count, and live catalog detection metadata."""
    ini_info = read_satellite_language_setting(config.satellite_appdata_dir)
    qm_count = len(list_language_qm_files(config.satellite_install_dir))

    report: LanguageSetting = dict(ini_info)  # type: ignore[assignment]
    report["available_qm_packs"] = qm_count
    if catalog is not None:
        report["detected"] = True
        report["language"] = catalog.language
        report["is_english"] = catalog.is_english
        report["qm_file"] = str(catalog.qm_path) if catalog.qm_path else None
        report["catalog_loaded"] = catalog.catalog_loaded
        report["detection_source"] = catalog.detection_source
    else:
        report["qm_file"] = None
        report["catalog_loaded"] = bool(ini_info.get("is_english", True)) or qm_count > 0
    return report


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
    sat_version = get_pe_file_version(config.satellite_exe)

    if ctrl is None or meta is None:
        lang_info = _build_language_report(config)
        return {
            "running": False,
            "installed": config.satellite_exe is not None,
            "satellite_exe": str(config.satellite_exe) if config.satellite_exe else None,
            "satellite_version": sat_version,
            "language": lang_info,
            "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
        }

    catalog = resolve_active_catalog(config, main_ctrl=ctrl)
    lang_info = _build_language_report(config, catalog=catalog)
    dialogs = inspect_open_dialogs(ctrl, meta["pid"])
    uipi_warning = check_uipi_mismatch(meta["pid"])

    # Fast shallow snapshot (depth 7) to determine active tab and project title
    shallow = serialize_uia_subtree(ctrl, max_depth=7, max_nodes=300)
    parsed: PlateState | dict[str, Any] = (
        parse_plate_state_tree(shallow, catalog=catalog) if shallow else {}
    )

    warnings: list[str] = []
    if uipi_warning:
        warnings.append(uipi_warning)
    if not catalog.is_english and not catalog.catalog_loaded:
        warnings.append(
            f"SatelLite UI language is '{catalog.language}', but no matching Language_*.qm "
            "translation pack could be loaded. Set SATELLITE_LANGUAGE_QM or switch UI language."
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
        config: Application configuration used for ``.qm`` catalog discovery.

    Returns:
        Dictionary merging ``ok``, ``running``, ``pid``, ``dialogs``, ``elapsed_ms``,
        and all :class:`~elegoo_satellite_mcp.types.PlateState` fields.
    """
    t0 = time.perf_counter()
    ctrl, meta = find_main_window()
    if ctrl is None or meta is None:
        return {"ok": False, "running": False, "error": "ELEGOO SatelLite is not running."}

    ensure_restored(meta["hwnd"])
    catalog = resolve_active_catalog(config, main_ctrl=ctrl)
    dialogs = inspect_open_dialogs(ctrl, meta["pid"])

    # If the All Information section on Prepare tab is collapsed (Volume label missing), expand it
    tree = serialize_uia_subtree(ctrl, max_depth=24, max_nodes=2500)
    if tree is None:
        return {"ok": False, "running": True, "error": "Failed to read SatelLite UIA tree."}

    parsed = parse_plate_state_tree(tree, catalog=catalog)
    if (
        parsed["active_tab"] == SELECTORS.tab_prepare
        and parsed["telemetry"]["volume_ml"] is None
        and not dialogs
    ):
        if _try_expand_all_information(ctrl, catalog):
            tree = serialize_uia_subtree(ctrl, max_depth=24, max_nodes=2500)
            if tree is not None:
                parsed = parse_plate_state_tree(tree, catalog=catalog)

    return {
        "ok": True,
        "running": True,
        "pid": meta["pid"],
        "language": catalog.language,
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
    sat_version = get_pe_file_version(config.satellite_exe)
    mcp_elevated = is_process_elevated(None)

    status: dict[str, Any] = {"running": False}
    if desktop_ok:
        status = read_live_status(config)

    lang_info: LanguageSetting = status.get("language") or _build_language_report(config)
    lang_supported = bool(lang_info.get("is_english", True) or lang_info.get("catalog_loaded", False))

    checks = {
        "windows_interactive_desktop": desktop_ok,
        "satellite_executable_found": config.satellite_exe is not None,
        "satellite_appdata_found": config.satellite_appdata_dir is not None,
        "satellite_language_supported": lang_supported,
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
    if not lang_supported:
        issues.append(
            f"SatelLite UI language is '{lang_info.get('language')}', and no matching Language_*.qm "
            "translation pack was found in the install directory."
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
            "language": lang_info,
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


def _try_expand_all_information(main_ctrl: Any, catalog: LocaleCatalog | None = None) -> bool:
    """Click the ``All Information`` toggle inside ``PartListDock`` if collapsed."""
    cat = catalog or ENGLISH_CATALOG
    try:
        dock = main_ctrl.Control(searchDepth=5, AutomationId=SELECTORS.part_list_dock_id)
        if not dock.Exists(0.5, 0):
            return False
        for candidate in cat.labels("label_all_info"):
            lbl = dock.TextControl(searchDepth=16, Name=candidate)
            if lbl.Exists(0.25, 0):
                btn = lbl.GetParentControl()
                if btn is not None:
                    btn.GetInvokePattern().Invoke()
                    time.sleep(0.25)
                    return True
    except Exception:
        pass
    return False


def _parse_basic_info_dock(
    dock: Mapping[str, Any],
    state: PlateState,
    catalog: LocaleCatalog,
) -> None:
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
        if cur in ("X", "Y", "Z") and "mm" in nxt.lower():
            num = _parse_first_float(nxt)
            if num is not None:
                plate_xyz[cur.lower()] = num
            idx += 2
            continue
        if catalog.matches(cur, "label_volume", strip_colon=True):
            state["telemetry"]["volume_ml"] = _parse_first_float(nxt)
            idx += 2
            continue
        if catalog.matches(cur, "label_weight", strip_colon=True):
            state["telemetry"]["weight_g"] = _parse_first_float(nxt)
            idx += 2
            continue
        if catalog.matches(cur, "label_layers", strip_colon=True):
            val_f = _parse_first_float(nxt, prefer_thousands_comma=True)
            state["telemetry"]["layers"] = int(val_f) if val_f is not None else None
            idx += 2
            continue
        if catalog.matches(cur, "label_layer_thickness", strip_colon=True):
            state["telemetry"]["layer_thickness_um"] = _parse_first_float(nxt)
            idx += 2
            continue
        if catalog.matches(cur, "label_print_time", strip_colon=True):
            state["telemetry"]["print_time"] = nxt
            state["telemetry"]["print_time_s"] = parse_duration_seconds(nxt)
            idx += 2
            continue
        if catalog.matches(cur, "label_price", strip_colon=True):
            state["telemetry"]["price"] = nxt
            idx += 2
            continue
        idx += 1

    if plate_xyz:
        state["build_plate_mm"] = plate_xyz


def _is_platform_tree_header(name: str, catalog: LocaleCatalog) -> bool:
    """Return ``True`` when a ``ElegooMeshTreeView`` item is a build-plate header (e.g. ``Platform # 1``)."""
    clean = name.strip()
    if clean.startswith(SELECTORS.tree_platform_prefix):
        return True
    if "#" in clean:
        for prefix in catalog.labels("tree_platform"):
            if clean.startswith(prefix):
                return True
    return False


def _parse_mesh_tree(
    mesh_tree: Mapping[str, Any],
    state: PlateState,
    catalog: LocaleCatalog,
) -> None:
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
        if _is_platform_tree_header(name, catalog):
            section = "on_platform"
            continue
        if catalog.matches(name, "tree_outside"):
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


def _parse_model_check(
    model_check: Mapping[str, Any],
    catalog: LocaleCatalog,
) -> CavityCheckState:
    """Parse ``WidgetModelCheck`` configuration and the 4-column cavity results table."""
    nodes: list[Mapping[str, Any]] = []
    _flatten(model_check, nodes)

    max_cavities: int | None = None
    check_type: str | None = None
    for n in nodes:
        if n.get("control_type") == "SpinnerControl" and n.get("value") is not None:
            val_f = _parse_first_float(str(n["value"]), prefer_thousands_comma=True)
            if val_f is not None:
                max_cavities = int(val_f)
        elif n.get("class_name") == SELECTORS.combo_box_class and n.get("value"):
            check_type = catalog.canonical_check_mode(str(n["value"]).strip())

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


def _detect_active_tab(
    flat: Sequence[Mapping[str, Any]],
    catalog: LocaleCatalog | None = None,
) -> str:
    """Infer the active SatelLite ribbon tab from visible docks or toggled ribbon items."""
    cat = catalog or ENGLISH_CATALOG
    aids = {str(n.get("automation_id") or "") for n in flat}
    if any(aid == SELECTORS.slice_dock_id for aid in aids):
        return SELECTORS.tab_preview
    if any("VoxNetManagerMainWidget" in aid for aid in aids):
        return SELECTORS.tab_device
    if any("voxStartMainWidget" in aid for aid in aids):
        return SELECTORS.tab_start
    if any(aid == SELECTORS.part_list_dock_id for aid in aids):
        return SELECTORS.tab_prepare

    # Language-independent fallback: match toggled ribbon MenuItemControl by catalog or position
    ribbon_items = [
        n
        for n in flat
        if n.get("control_type") == "MenuItemControl" and (n.get("class_name") or "QAction") == "QAction"
    ]
    for idx, n in enumerate(ribbon_items):
        if n.get("toggle_state") != 1:
            continue
        canonical = cat.canonical_tab_name(str(n.get("name") or ""))
        if canonical is not None:
            return canonical
        if idx < len(SELECTORS.ribbon_tabs):
            return SELECTORS.ribbon_tabs[idx]
    return "unknown"


def _parse_project_title(title: str) -> tuple[str | None, bool]:
    """Parse ``(project_name, has_unsaved_changes)`` from SatelLite's window title bar."""
    # Example: "ELEGOO SatelLite - [*Unsaved project]"
    m = re.search(r"-\s*\[(\*?)([^\]]+)\]", title)
    if not m:
        return None, False
    return m.group(2).strip(), (m.group(1) == "*")


def _parse_first_float(text: str, *, prefer_thousands_comma: bool = False) -> float | None:
    """Extract the first decimal or integer number, supporting both ``.`` and European ``,`` decimals."""
    m = FLOAT_NUM_RE.search(text)
    if not m:
        return None
    raw = m.group(1)
    has_dot = "." in raw
    has_comma = "," in raw
    if has_dot and has_comma:
        # Whichever separator appears last is the decimal separator
        if raw.rfind(",") > raw.rfind("."):
            normalized = raw.replace(".", "").replace(",", ".")
        else:
            normalized = raw.replace(",", "")
    elif has_comma:
        if raw.count(",") > 1:
            normalized = raw.replace(",", "")
        else:
            left, right = raw.split(",", 1)
            has_float_unit = bool(FLOAT_UNIT_RE.search(text))
            if (
                prefer_thousands_comma
                and not has_float_unit
                and len(right) == 3
                and left.lstrip("-") != "0"
            ):
                normalized = raw.replace(",", "")
            else:
                normalized = raw.replace(",", ".")
    else:
        normalized = raw
    try:
        return float(normalized)
    except ValueError:
        return None


def parse_duration_seconds(text: str) -> int | None:
    """Parse a SatelLite duration string (e.g., ``'1h42m15s'``, ``'0h29min42s'``, ``'1小时42分15秒'``) into seconds.

    Args:
        text: Human-readable print duration label from SatelLite.

    Returns:
        Total duration in whole seconds, or ``None`` if ``text`` does not match.
    """
    stripped = text.strip()
    if not stripped:
        return None
    m = DURATION_RE.fullmatch(stripped)
    if m and any(m.groups()):
        hours = int(m.group(1) or 0)
        mins = int(m.group(2) or 0)
        secs = int(m.group(3) or 0)
        return hours * 3600 + mins * 60 + secs

    cm = COLON_DURATION_RE.fullmatch(stripped)
    if cm:
        if cm.group(3) is not None:
            return int(cm.group(1)) * 3600 + int(cm.group(2)) * 60 + int(cm.group(3))
        return int(cm.group(1)) * 60 + int(cm.group(2))
    return None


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
    "parse_preferences_page_tree",
    "parse_remote_print_dialog_tree",
    "parse_repair_report_tree",
    "parse_resin_calibration_tree",
    "parse_slice_settings_tree",
    "parse_support_advanced_tree",
    "read_live_plate_state",
    "read_live_status",
    "serialize_uia_subtree",
]
