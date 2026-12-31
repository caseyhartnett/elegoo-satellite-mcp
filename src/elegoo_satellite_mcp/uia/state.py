"""Structured state & telemetry parsers for ELEGOO SatelLite UIA trees."""

from __future__ import annotations

import re
import time
from typing import Any

from elegoo_satellite_mcp.config import (
    AppConfig,
    get_pe_file_version,
    read_satellite_language_setting,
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

FLOAT_NUM_RE = re.compile(r"(-?\d+(?:\.\d+)?)")
DURATION_RE = re.compile(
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
) -> dict[str, Any] | None:
    """Convert a live UIA `Control` into a lightweight dict tree for fast parsing."""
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

    node: dict[str, Any] = {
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
        children: list[dict[str, Any]] = []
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


def parse_plate_state_tree(root_tree: dict[str, Any]) -> dict[str, Any]:
    """Pure offline-testable parser that extracts structured slicer state from a UIA tree dict."""
    flat: list[dict[str, Any]] = []
    _flatten(root_tree, flat)

    title_text = root_tree.get("name") or "ELEGOO SatelLite"
    for n in flat:
        if n.get("automation_id") == SELECTORS.title_label_id and n.get("name"):
            title_text = n["name"]
            break

    project_name, has_unsaved = _parse_project_title(title_text)
    active_tab = _detect_active_tab(flat)

    state: dict[str, Any] = {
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


def read_live_status(config: AppConfig) -> dict[str, Any]:
    """Read running status, active tab, open modal dialogs, and UIPI/language health."""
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
    parsed = parse_plate_state_tree(shallow) if shallow else {}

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
    """Read full structured plate telemetry, printer/resin selection, parts, and cavity list."""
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
    """Diagnostic UIA control dump with optional text and ControlType filters."""
    t0 = time.perf_counter()
    ctrl, meta = find_main_window()
    if ctrl is None or meta is None:
        return {"ok": False, "running": False, "error": "ELEGOO SatelLite is not running."}

    tree = serialize_uia_subtree(ctrl, max_depth=min(max_depth, 28), max_nodes=3500)
    if tree is None:
        return {"ok": False, "running": True, "error": "Unable to read UIA control tree."}

    flat: list[dict[str, Any]] = []
    _flatten(tree, flat)

    needle = filter_text.strip().lower()
    ctype_needle = control_type.strip().lower()
    matched: list[dict[str, Any]] = []
    for node in flat:
        slim = {k: v for k, v in node.items() if k != "children"}
        if ctype_needle and ctype_needle not in slim.get("control_type", "").lower():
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
    """Comprehensive self-check for installation paths, desktop UIA, privilege, and UVtools."""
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


def _parse_basic_info_dock(dock: dict[str, Any], state: dict[str, Any]) -> None:
    nodes: list[dict[str, Any]] = []
    _flatten(dock, nodes)

    # Extract Printer and Resin VoxComboBoxes (in vertical/tree order: 1st is Printer, 2nd is Resin)
    vox_combos = [n for n in nodes if n.get("class_name") == SELECTORS.combo_box_class]
    if len(vox_combos) >= 1:
        p_combo = vox_combos[0]
        state["printer"] = p_combo.get("value") or None
        state["available_printers"] = [
            item for item in _extract_combo_items(p_combo) if item and not item.startswith("--")
        ]
    if len(vox_combos) >= 2:
        r_combo = vox_combos[1]
        state["resin"] = r_combo.get("value") or None
        state["available_resins"] = [item for item in _extract_combo_items(r_combo) if item]

    # Sequential QLabel key -> value pairing inside BasicInfoDockWidget
    text_labels = [
        (n.get("name") or "").strip()
        for n in nodes
        if n.get("control_type") == "TextControl" and (n.get("name") or "").strip()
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


def _parse_mesh_tree(mesh_tree: dict[str, Any], state: dict[str, Any]) -> None:
    """Group sibling TreeItemControls in ElegooMeshTreeView into on_platform vs outside_platform."""
    on_platform: list[str] = []
    outside_platform: list[str] = []
    section = "before"

    for child in mesh_tree.get("children", []):
        if child.get("control_type") != "TreeItemControl":
            continue
        name = (child.get("name") or "").strip()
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


def _parse_model_check(model_check: dict[str, Any]) -> dict[str, Any]:
    nodes: list[dict[str, Any]] = []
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

    cavities: list[dict[str, Any]] = []
    table = _find_first(model_check, control_type="TableControl")
    if table is not None:
        data_cells = [
            (n.get("name") or n.get("value") or "").strip()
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


def _parse_slice_operation_dock(slice_dock: dict[str, Any], state: dict[str, Any]) -> None:
    nodes: list[dict[str, Any]] = []
    _flatten(slice_dock, nodes)
    for n in nodes:
        aid = n.get("automation_id") or ""
        txt = (n.get("name") or "").strip()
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


def _parse_support_dock(support_dock: dict[str, Any], state: dict[str, Any]) -> None:
    nodes: list[dict[str, Any]] = []
    _flatten(support_dock, nodes)
    combos = [n for n in nodes if n.get("class_name") == SELECTORS.combo_box_class]
    if combos:
        state["active_support_preset"] = combos[0].get("value") or None
        state["support_presets"] = _extract_combo_items(combos[0])


def _extract_combo_items(combo_node: dict[str, Any]) -> list[str]:
    items: list[str] = []
    nodes: list[dict[str, Any]] = []
    _flatten(combo_node, nodes)
    for n in nodes:
        if n.get("control_type") == "ListItemControl":
            label = (n.get("name") or n.get("value") or "").strip()
            if label:
                items.append(label)
    return items


def _detect_active_tab(flat: list[dict[str, Any]]) -> str:
    aids = {n.get("automation_id") or "" for n in flat}
    if any(aid == SELECTORS.slice_dock_id for aid in aids):
        return SELECTORS.tab_preview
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
    # Example: "ELEGOO SatelLite - [*Unsaved project]"
    m = re.search(r"-\s*\[(\*?)([^\]]+)\]", title)
    if not m:
        return None, False
    return m.group(2).strip(), (m.group(1) == "*")


def _parse_first_float(text: str) -> float | None:
    m = FLOAT_NUM_RE.search(text.replace(",", ""))
    if not m:
        return None
    try:
        return float(m.group(1))
    except ValueError:
        return None


def parse_duration_seconds(text: str) -> int | None:
    m = DURATION_RE.fullmatch(text.strip())
    if not m or not any(m.groups()):
        return None
    hours = int(m.group(1) or 0)
    mins = int(m.group(2) or 0)
    secs = int(m.group(3) or 0)
    return hours * 3600 + mins * 60 + secs


def _flatten(node: dict[str, Any], out: list[dict[str, Any]]) -> None:
    out.append(node)
    for child in node.get("children", []):
        _flatten(child, out)


def _find_first(
    node: dict[str, Any],
    *,
    class_name: str | None = None,
    automation_id: str | None = None,
    control_type: str | None = None,
) -> dict[str, Any] | None:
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
