"""Extended Windows UIA actions for ELEGOO SatelLite prep, settings, and support panels.

Covers all floating Prepare/Support sub-panels, Collision Detection, the full
Edit Printer / Resin / Slice Parameters editor, Support Advanced Mode, and the
Device Details view.
"""

from __future__ import annotations

import time
from collections.abc import Mapping
from typing import Any

from elegoo_satellite_mcp.config import AppConfig
from elegoo_satellite_mcp.uia.actions import (
    _click_toolbar_ratio,
    _close_all_non_blocking_panels,
    _close_subpanel_if_open,
    _exit_support_mode_if_active,
    _find_all_by_class,
    _find_button_any,
    _find_by_id_suffix,
    _find_checkbox_any,
    _find_child_by_class,
    _find_text_any,
    _get_live_combo_items,
    _invoke_async,
    _list_part_tree_items,
    _match_tree_item,
    _prepare_for_dock_action,
    _require_ready_window,
    _select_combo_any,
    _select_combo_item,
    _select_radio_any,
    _switch_ribbon_tab,
    _wait_for_child_panel,
    _wait_until_no_blocking_modals,
    _walk_descendants,
)
from elegoo_satellite_mcp.uia.i18n import (
    SUPPORT_PARAM_CONTEXTS,
    LocaleCatalog,
    load_catalog_for_language,
    resolve_active_catalog,
    resolve_language_display_name,
)
from elegoo_satellite_mcp.uia.selectors import SELECTORS
from elegoo_satellite_mcp.uia.state import (
    parse_collision_check_tree,
    parse_device_detail_tree,
    parse_measure_tree,
    parse_preferences_page_tree,
    parse_repair_report_tree,
    parse_resin_calibration_tree,
    parse_slice_settings_tree,
    parse_support_advanced_tree,
    read_live_plate_state,
    serialize_uia_subtree,
)
from elegoo_satellite_mcp.uia.window import (
    ensure_restored,
    enumerate_satellite_hwnds,
    find_main_window,
    inspect_open_dialogs,
)

# ---------------------------------------------------------------------------
# Helpers for setting Qt spinners, checkboxes, radios, and edits reliably
# ---------------------------------------------------------------------------


def _set_edit_or_spinner(ctrl: Any, value: float | int | str, decimals: int = 3) -> bool:
    """Write a numeric or text value into a Qt ``VoxLineEdit`` / ``SpinnerControl``."""
    text = f"{value:.{decimals}f}" if isinstance(value, float) else str(value)
    try:
        ctrl.GetValuePattern().SetValue(text)
        return True
    except Exception:
        pass
    try:
        ctrl.Click(simulateMove=False)
        ctrl.SendKeys("{Ctrl}a" + text + "{Enter}")
        return True
    except Exception:
        return False


def _set_checkbox(ctrl: Any, desired: bool) -> bool:
    """Ensure a UIA ``CheckBoxControl`` matches ``desired`` boolean state."""
    try:
        cur = bool(int(ctrl.GetTogglePattern().ToggleState))
        if cur != desired:
            ctrl.GetTogglePattern().Toggle()
        return True
    except Exception:
        try:
            ctrl.GetInvokePattern().Invoke()
            return True
        except Exception:
            return False


def _select_target_part(
    ctrl: Any,
    part_name: str,
    *,
    catalog: LocaleCatalog | None = None,
) -> tuple[str | None, dict[str, Any] | None]:
    """Select a loaded part in ``PartListDock`` (defaults to first part when omitted)."""
    cat = catalog or resolve_active_catalog(main_ctrl=ctrl)
    dock = ctrl.Control(searchDepth=5, AutomationId=SELECTORS.part_list_dock_id)
    tree = dock.TreeControl(searchDepth=10)
    part_items = _list_part_tree_items(tree, catalog=cat) if tree.Exists(1.0, 0) else []
    if not part_items:
        return None, {"ok": False, "error": "No parts loaded on build plate."}
    target = _match_tree_item(part_items, part_name)
    if target is None:
        return None, {
            "ok": False,
            "error": f"Part '{part_name}' not found.",
            "available_parts": [n for n, _ in part_items],
        }
    target[1].Click(simulateMove=False)
    time.sleep(0.3)
    return target[0], None


def _wait_for_panel_by_class(main_ctrl: Any, class_name: str, *, timeout_s: float = 4.0) -> Any | None:
    """Poll until a depth-1 child panel matching ``class_name`` appears under ``main_ctrl``."""
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            for child in main_ctrl.GetChildren():
                if (child.ClassName or "") == class_name:
                    return child
        except Exception:
            pass
        time.sleep(0.25)
    return None


# ---------------------------------------------------------------------------
# 1. Transform Tools: Move, Rotate, Scale, Mirror
# ---------------------------------------------------------------------------


def transform_part(
    config: AppConfig,
    mode: str,
    *,
    part_name: str = "",
    x: float | None = None,
    y: float | None = None,
    z: float | None = None,
    relative: bool = False,
    place_on_plate: bool = False,
    center_on_plate: bool = False,
    clear_rotation: bool = False,
    scale_by_size_mm: bool = False,
    uniform: bool | None = None,
    scale_to_fit: bool = False,
    make_copy: bool | None = None,
    close_panel: bool = True,
) -> dict[str, Any]:
    """Run SatelLite's Move, Rotate, Scale, or Mirror transform panel on a selected part.

    Args:
        config: Application configuration used to refresh plate state.
        mode: Transform panel to operate: ``"move"``, ``"rotate"``, ``"scale"``, or ``"mirror"``.
        part_name: Optional target part name (defaults to first part on the build plate).
        x: Target X value (mm for Move/Scale size, degrees for Rotate, percent for Scale).
        y: Target Y value.
        z: Target Z value.
        relative: For ``mode="move"``, write ``x``/``y``/``z`` into relative ``dX``/``dY``/``dZ``.
        place_on_plate: For ``mode="move"``, click ``Place on Build Plate``.
        center_on_plate: For ``mode="move"``, click ``Move to Build Plate Center``.
        clear_rotation: For ``mode="rotate"``, click ``Clear Rotation``.
        scale_by_size_mm: For ``mode="scale"``, interpret ``x``/``y``/``z`` as mm sizes rather than percent.
        uniform: For ``mode="scale"``, set the ``Uniform Scale`` checkbox.
        scale_to_fit: For ``mode="scale"``, click ``Scale to Fit``.
        make_copy: For ``mode="mirror"``, set the ``Make Copy`` checkbox.
        close_panel: Close the floating transform panel after applying.

    Returns:
        Result dictionary describing applied operations and refreshed plate state.
    """
    norm_mode = mode.strip().lower()
    if norm_mode not in ("move", "rotate", "scale", "mirror"):
        return {
            "ok": False,
            "error": f"Invalid mode '{mode}'. Must be one of ('move', 'rotate', 'scale', 'mirror').",
        }

    ctrl, meta, err = _prepare_for_dock_action(exit_support=True, close_subpanels=True)
    if err:
        return err
    assert ctrl is not None and meta is not None

    selected_name, part_err = _select_target_part(ctrl, part_name)
    if part_err:
        return part_err

    panel_map = {
        "move": (SELECTORS.move_panel_id, SELECTORS.move_apply_btn_suffix),
        "rotate": (SELECTORS.rotate_panel_id, SELECTORS.rotate_apply_btn_suffix),
        "scale": (SELECTORS.scale_panel_id, SELECTORS.scale_apply_btn_suffix),
        "mirror": (SELECTORS.mirror_panel_id, SELECTORS.mirror_apply_btn_suffix),
    }
    panel_id, apply_suffix = panel_map[norm_mode]
    _click_toolbar_ratio(ctrl, SELECTORS.left_toolbar_id, norm_mode)
    panel = _wait_for_child_panel(ctrl, panel_id, timeout_s=4.0)
    if panel is None:
        return {"ok": False, "error": f"Transform panel '{norm_mode}' ({panel_id}) did not open."}

    actions_taken: list[str] = []

    if norm_mode == "move":
        if place_on_plate:
            btn = _find_by_id_suffix(panel, SELECTORS.move_place_plate_btn_suffix)
            if btn is not None:
                btn.GetInvokePattern().Invoke()
                time.sleep(0.35)
                actions_taken.append("place_on_plate")
        if center_on_plate:
            btn = _find_by_id_suffix(panel, SELECTORS.move_center_btn_suffix)
            if btn is not None:
                btn.GetInvokePattern().Invoke()
                time.sleep(0.35)
                actions_taken.append("center_on_plate")

        if any(v is not None for v in (x, y, z)):
            edits = _find_all_by_class(panel, "VoxLineEdit")
            offset = 3 if relative else 0
            for idx, val in enumerate((x, y, z)):
                if val is not None and len(edits) > offset + idx:
                    _set_edit_or_spinner(edits[offset + idx], val, decimals=3)
            apply_btn = _find_by_id_suffix(panel, apply_suffix)
            if apply_btn is not None:
                _invoke_async(apply_btn)
                _wait_until_no_blocking_modals(ctrl, meta["pid"], min_wait_s=0.45, timeout_s=20.0)
                actions_taken.append("apply_relative_move" if relative else "apply_absolute_move")

    elif norm_mode == "rotate":
        if clear_rotation:
            clr_btn = _find_by_id_suffix(panel, SELECTORS.rotate_clear_btn_suffix)
            if clr_btn is not None:
                clr_btn.GetInvokePattern().Invoke()
                time.sleep(0.35)
                actions_taken.append("clear_rotation")
        if any(v is not None for v in (x, y, z)):
            edits = _find_all_by_class(panel, "VoxLineEdit")
            for idx, val in enumerate((x, y, z)):
                if val is not None and len(edits) > idx:
                    _set_edit_or_spinner(edits[idx], val, decimals=3)
            apply_btn = _find_by_id_suffix(panel, apply_suffix)
            if apply_btn is not None:
                _invoke_async(apply_btn)
                _wait_until_no_blocking_modals(ctrl, meta["pid"], min_wait_s=0.45, timeout_s=20.0)
                actions_taken.append("apply_rotation")

    elif norm_mode == "scale":
        checkboxes = _find_all_by_class(panel, "QCheckBox")
        if uniform is not None and len(checkboxes) >= 1:
            _set_checkbox(checkboxes[0], uniform)
            time.sleep(0.15)
            actions_taken.append(f"uniform={uniform}")

        if scale_to_fit:
            fit_btn = _find_by_id_suffix(panel, SELECTORS.scale_fit_btn_suffix)
            if fit_btn is not None:
                _invoke_async(fit_btn)
                _wait_until_no_blocking_modals(ctrl, meta["pid"], min_wait_s=0.5, timeout_s=20.0)
                actions_taken.append("scale_to_fit")

        if any(v is not None for v in (x, y, z)):
            # ScaleParts has 6 interleaved VoxLineEdits: [X%, Xmm, Y%, Ymm, Z%, Zmm]
            edits = _find_all_by_class(panel, "VoxLineEdit")
            stride_offset = 1 if scale_by_size_mm else 0
            for axis_idx, val in enumerate((x, y, z)):
                slot = axis_idx * 2 + stride_offset
                if val is not None and len(edits) > slot:
                    _set_edit_or_spinner(edits[slot], val, decimals=3)
            apply_btn = _find_by_id_suffix(panel, apply_suffix)
            if apply_btn is not None:
                _invoke_async(apply_btn)
                _wait_until_no_blocking_modals(ctrl, meta["pid"], min_wait_s=0.45, timeout_s=20.0)
                actions_taken.append("apply_scale_mm" if scale_by_size_mm else "apply_scale_percent")

    elif norm_mode == "mirror":
        checkboxes = _find_all_by_class(panel, "QCheckBox")
        if make_copy is not None and len(checkboxes) >= 1:
            _set_checkbox(checkboxes[0], make_copy)
            time.sleep(0.15)
            actions_taken.append(f"make_copy={make_copy}")
        apply_btn = _find_by_id_suffix(panel, apply_suffix)
        if apply_btn is not None:
            _invoke_async(apply_btn)
            _wait_until_no_blocking_modals(ctrl, meta["pid"], min_wait_s=0.5, timeout_s=20.0)
            actions_taken.append("apply_mirror")

    if close_panel:
        _close_subpanel_if_open(ctrl, panel_id, SELECTORS.panel_close_btn_suffix)

    after = read_live_plate_state(config)
    return {
        "ok": True,
        "mode": norm_mode,
        "selected_part": selected_name,
        "actions_taken": actions_taken,
        "parts": after.get("parts"),
        "telemetry": after.get("telemetry"),
    }


# ---------------------------------------------------------------------------
# 2. Duplicate Parts (Count / Fill Platform / X-Y-Z Grid Array)
# ---------------------------------------------------------------------------


def duplicate_part_array(
    config: AppConfig,
    *,
    part_name: str = "",
    total_copies: int | None = None,
    fit_in_platform: bool | None = None,
    count_x: int | None = None,
    count_y: int | None = None,
    count_z: int | None = None,
    gap_x_mm: float | None = None,
    gap_y_mm: float | None = None,
    gap_z_mm: float | None = None,
) -> dict[str, Any]:
    """Duplicate a part using SatelLite's Duplicate Parts panel (count, auto-fill, or XYZ grid).

    Args:
        config: Application configuration used to refresh plate state.
        part_name: Optional target part name (defaults to first loaded part).
        total_copies: Total duplicate count in the Duplicate section.
        fit_in_platform: Toggle ``Fit in platform`` to auto-fill the build plate.
        count_x: Grid copy count along X.
        count_y: Grid copy count along Y.
        count_z: Grid copy count along Z.
        gap_x_mm: Spacing gap along X in millimeters.
        gap_y_mm: Spacing gap along Y in millimeters.
        gap_z_mm: Spacing gap along Z in millimeters.

    Returns:
        Result dictionary with updated ``parts`` and ``telemetry``.
    """
    ctrl, meta, err = _prepare_for_dock_action(exit_support=True, close_subpanels=True)
    if err:
        return err
    assert ctrl is not None and meta is not None

    selected_name, part_err = _select_target_part(ctrl, part_name)
    if part_err:
        return part_err

    _click_toolbar_ratio(ctrl, SELECTORS.left_toolbar_id, "duplicate")
    panel = _wait_for_child_panel(ctrl, SELECTORS.duplicate_panel_id, timeout_s=4.0)
    if panel is None:
        return {"ok": False, "error": "Duplicate Parts panel did not open."}

    if fit_in_platform is not None:
        chk = _find_child_by_class(panel, "VoxCheckBox", max_depth=14)
        if chk is not None:
            _set_checkbox(chk, fit_in_platform)
            time.sleep(0.2)

    # 4 VoxSpinBox controls: [Total copies, X count, Y count, Z count]
    int_spins = _find_all_by_class(panel, "VoxSpinBox")
    for idx, val in enumerate((total_copies, count_x, count_y, count_z)):
        if val is not None and len(int_spins) > idx:
            _set_edit_or_spinner(int_spins[idx], max(1, int(val)), decimals=0)

    # 3 VoxQuantitySpinBox controls: [X gap, Y gap, Z gap]
    gap_spins = _find_all_by_class(panel, "VoxQuantitySpinBox")
    for idx, gap_val in enumerate((gap_x_mm, gap_y_mm, gap_z_mm)):
        if gap_val is not None and len(gap_spins) > idx:
            _set_edit_or_spinner(gap_spins[idx], gap_val, decimals=3)

    ok_btn = _find_by_id_suffix(panel, SELECTORS.duplicate_confirm_btn_suffix)
    if ok_btn is None:
        return {"ok": False, "error": "OK button not found in Duplicate Parts panel."}

    _invoke_async(ok_btn)
    _wait_until_no_blocking_modals(ctrl, meta["pid"], min_wait_s=0.8, timeout_s=45.0)
    _close_subpanel_if_open(ctrl, SELECTORS.duplicate_panel_id, SELECTORS.panel_close_btn_suffix)

    after = read_live_plate_state(config)
    return {
        "ok": True,
        "selected_part": selected_name,
        "parts": after.get("parts"),
        "telemetry": after.get("telemetry"),
    }


# ---------------------------------------------------------------------------
# 3. Hollow Part (DialogInfill)
# ---------------------------------------------------------------------------


def hollow_part(
    config: AppConfig,
    *,
    part_name: str = "",
    wall_thickness_mm: float | None = None,
    accuracy_mm: float | None = None,
    hollow_type: str = "",
    infill_enabled: bool | None = None,
    infill_type: str = "",
    infill_size_mm: float | None = None,
    support_radius_mm: float | None = None,
) -> dict[str, Any]:
    """Hollow a loaded model using SatelLite's Hollow Part (``DialogInfill``) panel.

    Args:
        config: Application configuration used to refresh plate state.
        part_name: Optional target part name (defaults to first loaded part).
        wall_thickness_mm: Wall thickness in millimeters (e.g. ``2.0``).
        accuracy_mm: Mesh accuracy / precision in millimeters.
        hollow_type: Optional hollow type dropdown option (e.g. ``"Inside Hollow"``).
        infill_enabled: Optional toggle for internal infill structure (``useHatch``).
        infill_type: Optional fill structure type dropdown option (e.g. ``"BCC"``).
        infill_size_mm: Optional fill structure dimensions in millimeters.
        support_radius_mm: Optional internal infill support radius in millimeters.

    Returns:
        Result dictionary with updated ``parts`` and ``telemetry``.
    """
    ctrl, meta, err = _prepare_for_dock_action(exit_support=True, close_subpanels=True)
    if err:
        return err
    assert ctrl is not None and meta is not None

    selected_name, part_err = _select_target_part(ctrl, part_name)
    if part_err:
        return part_err

    _click_toolbar_ratio(ctrl, SELECTORS.top_toolbar_id, "hollow")
    panel = _wait_for_child_panel(ctrl, SELECTORS.hollow_panel_id, timeout_s=4.0)
    if panel is None:
        return {"ok": False, "error": "Hollow Part panel did not open."}

    # Top spinners: [Wall thickness, Accuracy, (infill size), (support radius)]
    spins = _find_all_by_class(panel, "VoxQuantitySpinBox")
    if wall_thickness_mm is not None and len(spins) >= 1:
        _set_edit_or_spinner(spins[0], wall_thickness_mm, decimals=3)
    if accuracy_mm is not None and len(spins) >= 2:
        _set_edit_or_spinner(spins[1], accuracy_mm, decimals=3)

    if hollow_type.strip():
        combos = _find_all_by_class(panel, SELECTORS.combo_box_class)
        if combos:
            catalog = resolve_active_catalog(config, main_ctrl=ctrl)
            ht_lower = hollow_type.strip().lower()
            if ht_lower == "inside hollow":
                ht_candidates = catalog.labels("hollow_inside")
            elif ht_lower == "outside hollow":
                ht_candidates = catalog.labels("hollow_outside")
            else:
                ht_candidates = catalog.translate_english_label(
                    hollow_type, contexts=("DockWidgetPerf", "DialogHollow", "PageHollow")
                )
            _select_combo_any(combos[0], ht_candidates)

    if infill_enabled is not None:
        chk = _find_by_id_suffix(panel, SELECTORS.hollow_infill_chk_suffix)
        if chk is not None:
            _set_checkbox(chk, infill_enabled)
            time.sleep(0.2)

    if infill_type.strip():
        combo = _find_by_id_suffix(panel, SELECTORS.hollow_infill_type_suffix)
        if combo is not None:
            _select_combo_item(combo, infill_type)

    if infill_size_mm is not None:
        size_spin = _find_by_id_suffix(panel, SELECTORS.hollow_infill_size_suffix)
        if size_spin is not None:
            _set_edit_or_spinner(size_spin, infill_size_mm, decimals=3)

    if support_radius_mm is not None:
        rad_spin = _find_by_id_suffix(panel, SELECTORS.hollow_support_radius_suffix)
        if rad_spin is not None:
            _set_edit_or_spinner(rad_spin, support_radius_mm, decimals=3)

    ok_btn = _find_by_id_suffix(panel, SELECTORS.hollow_confirm_btn_suffix)
    if ok_btn is None:
        return {"ok": False, "error": "OK button not found in Hollow Part panel."}

    _invoke_async(ok_btn)
    _wait_until_no_blocking_modals(ctrl, meta["pid"], min_wait_s=1.0, timeout_s=90.0)
    _close_subpanel_if_open(ctrl, SELECTORS.hollow_panel_id, SELECTORS.panel_close_btn_suffix)

    after = read_live_plate_state(config)
    return {
        "ok": True,
        "selected_part": selected_name,
        "parts": after.get("parts"),
        "telemetry": after.get("telemetry"),
    }


# ---------------------------------------------------------------------------
# 4. Holes / Perforator (DockWidgetPerf)
# ---------------------------------------------------------------------------


def configure_holes_tool(
    config: AppConfig,
    *,
    part_name: str = "",
    edge_number: int | None = None,
    hole_form: str = "",
    protrusion_length_mm: float | None = None,
    outer_radius_mm: float | None = None,
    inner_radius_mm: float | None = None,
    keep_hole_pin: bool | None = None,
    remove_hole: bool | None = None,
    apply: bool = False,
    close_panel: bool = False,
) -> dict[str, Any]:
    """Open and configure SatelLite's Perforator (drain holes) panel.

    Note that placing holes interactively requires clicking a surface point in the
    3D viewport; this tool prepares all hole dimensions/options and optionally
    applies or closes the panel.

    Args:
        config: Application configuration.
        part_name: Optional target part name to select first.
        edge_number: Polygon edge count for circular holes.
        hole_form: Hole form dropdown option (e.g. ``"Hole"``).
        protrusion_length_mm: Hole depth / protrusion length in mm.
        outer_radius_mm: Outer hole radius in mm.
        inner_radius_mm: Inner hole radius in mm.
        keep_hole_pin: Toggle ``Keep Hole Pin``.
        remove_hole: Toggle ``Remove Hole`` mode.
        apply: Click ``OK`` to commit any placed holes.
        close_panel: Close the Perforator panel after configuring/applying.

    Returns:
        Result dictionary confirming configured hole parameters.
    """
    ctrl, meta, err = _prepare_for_dock_action(exit_support=True, close_subpanels=False)
    if err:
        return err
    assert ctrl is not None and meta is not None

    panel = ctrl.Control(searchDepth=4, AutomationId=SELECTORS.holes_panel_id)
    selected_name: str | None = None
    if not panel.Exists(0.25, 0):
        _close_all_non_blocking_panels(ctrl)
        selected_name, part_err = _select_target_part(ctrl, part_name)
        if part_err:
            return part_err
        _click_toolbar_ratio(ctrl, SELECTORS.top_toolbar_id, "holes")
        panel = _wait_for_child_panel(ctrl, SELECTORS.holes_panel_id, timeout_s=4.0)
        if panel is None:
            return {"ok": False, "error": "Perforator (Holes) panel did not open."}

    if edge_number is not None:
        edge_spin = _find_child_by_class(panel, "QSpinBox", max_depth=14)
        if edge_spin is not None:
            _set_edit_or_spinner(edge_spin, max(3, int(edge_number)), decimals=0)

    if hole_form.strip():
        combos = _find_all_by_class(panel, SELECTORS.combo_box_class)
        if combos:
            catalog = resolve_active_catalog(config, main_ctrl=ctrl)
            _select_combo_any(
                combos[0],
                catalog.translate_english_label(hole_form, contexts=("DockWidgetPerf", "PagePerf")),
            )

    # 3 VoxQuantitySpinBox: [Protrusion Length, Radius outer circle, Radius inner circle]
    spins = _find_all_by_class(panel, "VoxQuantitySpinBox")
    for idx, val in enumerate((protrusion_length_mm, outer_radius_mm, inner_radius_mm)):
        if val is not None and len(spins) > idx:
            _set_edit_or_spinner(spins[idx], val, decimals=3)

    if keep_hole_pin is not None:
        checkboxes = _find_all_by_class(panel, "QCheckBox")
        if checkboxes:
            _set_checkbox(checkboxes[0], keep_hole_pin)

    if remove_hole is not None:
        rem_chk = _find_by_id_suffix(panel, SELECTORS.holes_remove_chk_suffix)
        if rem_chk is not None:
            _set_checkbox(rem_chk, remove_hole)

    if apply:
        ok_btn = _find_by_id_suffix(panel, SELECTORS.holes_apply_btn_suffix)
        if ok_btn is not None:
            _invoke_async(ok_btn)
            _wait_until_no_blocking_modals(ctrl, meta["pid"], min_wait_s=0.6, timeout_s=45.0)

    if close_panel:
        _close_subpanel_if_open(ctrl, SELECTORS.holes_panel_id, SELECTORS.panel_close_btn_suffix)

    after = read_live_plate_state(config)
    return {
        "ok": True,
        "selected_part": selected_name,
        "applied": apply,
        "panel_closed": close_panel,
        "telemetry": after.get("telemetry"),
    }


# ---------------------------------------------------------------------------
# 5. Automatic Mesh Repair (DialogAutoRepair)
# ---------------------------------------------------------------------------


def repair_part_mesh(
    config: AppConfig,
    *,
    part_name: str = "",
    apply: bool = True,
) -> dict[str, Any]:
    """Run SatelLite's Automatic Repair and return Before/After mesh diagnostics.

    Args:
        config: Application configuration used to refresh plate state.
        part_name: Optional target part name (defaults to first loaded part).
        apply: Click ``OK`` to accept the repair (``False`` inspects diagnostics and closes).

    Returns:
        Result dictionary containing ``before``, ``after``, ``repaired_fields``, and ``applied``.
    """
    ctrl, meta, err = _prepare_for_dock_action(exit_support=True, close_subpanels=True)
    if err:
        return err
    assert ctrl is not None and meta is not None

    selected_name, part_err = _select_target_part(ctrl, part_name)
    if part_err:
        return part_err

    _click_toolbar_ratio(ctrl, SELECTORS.top_toolbar_id, "repair")
    panel = _wait_for_child_panel(ctrl, SELECTORS.repair_panel_id, timeout_s=15.0)
    if panel is None:
        return {"ok": False, "error": "Automatic Repair panel did not open."}

    time.sleep(0.5)
    catalog = resolve_active_catalog(config, main_ctrl=ctrl)
    tree = serialize_uia_subtree(panel, max_depth=16, max_nodes=800)
    report = parse_repair_report_tree(tree, catalog=catalog) if tree is not None else {}

    if apply:
        ok_btn = _find_by_id_suffix(panel, SELECTORS.repair_ok_btn_suffix)
        if ok_btn is not None:
            _invoke_async(ok_btn)
            _wait_until_no_blocking_modals(ctrl, meta["pid"], min_wait_s=0.6, timeout_s=45.0)

    _close_subpanel_if_open(ctrl, SELECTORS.repair_panel_id, SELECTORS.panel_close_btn_suffix)
    after = read_live_plate_state(config)
    return {
        "ok": True,
        "selected_part": selected_name,
        "applied": apply,
        **report,
        "telemetry": after.get("telemetry"),
    }


# ---------------------------------------------------------------------------
# 6. Planar Cut (Freecut::DialogSectioncutEctype)
# ---------------------------------------------------------------------------


def cut_part(
    config: AppConfig,
    *,
    part_name: str = "",
    models_scope: str = "selected",
    axis: str = "Z",
    offset_x_mm: float | None = None,
    offset_y_mm: float | None = None,
    offset_z_mm: float | None = None,
    angle_x_deg: float | None = None,
    angle_y_deg: float | None = None,
    angle_z_deg: float | None = None,
    remove_original: bool | None = None,
    use_boundary: bool | None = None,
    plane_size_x_mm: float | None = None,
    plane_size_y_mm: float | None = None,
    apply: bool = True,
) -> dict[str, Any]:
    """Slice a model along a cutting plane using SatelLite's Cut (``SectionCut``) panel.

    Args:
        config: Application configuration used to refresh plate state.
        part_name: Optional target part name (defaults to first loaded part).
        models_scope: ``"selected"`` (Selected Models) or ``"all"`` (All Models).
        axis: Primary cutting plane axis to activate (``"X"``, ``"Y"``, or ``"Z"``).
        offset_x_mm: Cutting plane X offset in mm.
        offset_y_mm: Cutting plane Y offset in mm.
        offset_z_mm: Cutting plane Z offset in mm.
        angle_x_deg: Cutting plane X angle in degrees.
        angle_y_deg: Cutting plane Y angle in degrees.
        angle_z_deg: Cutting plane Z angle in degrees.
        remove_original: Toggle ``Remove Original Model``.
        use_boundary: Toggle ``Use plane boundary``.
        plane_size_x_mm: Cutting plane boundary width (when ``use_boundary=True``).
        plane_size_y_mm: Cutting plane boundary height (when ``use_boundary=True``).
        apply: Click ``Apply`` to perform the cut.

    Returns:
        Result dictionary with updated ``parts`` and ``telemetry``.
    """
    ctrl, meta, err = _prepare_for_dock_action(exit_support=True, close_subpanels=True)
    if err:
        return err
    assert ctrl is not None and meta is not None

    selected_name, part_err = _select_target_part(ctrl, part_name)
    if part_err:
        return part_err

    _click_toolbar_ratio(ctrl, SELECTORS.top_toolbar_id, "cut")
    panel = _wait_for_child_panel(ctrl, SELECTORS.cut_panel_id, timeout_s=4.0)
    if panel is None:
        return {"ok": False, "error": "Cut (SectionCut) panel did not open."}

    catalog = resolve_active_catalog(config, main_ctrl=ctrl)
    scope_key = "scope_all_models" if models_scope.strip().lower() == "all" else "scope_selected_models"
    _select_radio_any(panel, catalog.labels(scope_key), search_depth=14)

    axis_upper = axis.strip().upper()
    axis_suffix_map = {
        "X": SELECTORS.cut_btn_x_suffix,
        "Y": SELECTORS.cut_btn_y_suffix,
        "Z": SELECTORS.cut_btn_z_suffix,
    }
    if axis_upper in axis_suffix_map:
        axis_btn = _find_by_id_suffix(panel, axis_suffix_map[axis_upper])
        if axis_btn is not None:
            _set_checkbox(axis_btn, True)
            time.sleep(0.15)

    named_spin_updates: list[tuple[str, float | None, int]] = [
        (SELECTORS.cut_offset_x_suffix, offset_x_mm, 3),
        (SELECTORS.cut_offset_y_suffix, offset_y_mm, 3),
        (SELECTORS.cut_offset_z_suffix, offset_z_mm, 3),
        (SELECTORS.cut_angle_x_suffix, angle_x_deg, 2),
        (SELECTORS.cut_angle_y_suffix, angle_y_deg, 2),
        (SELECTORS.cut_angle_z_suffix, angle_z_deg, 2),
    ]
    for suffix, val, dec in named_spin_updates:
        if val is not None:
            sp = _find_by_id_suffix(panel, suffix)
            if sp is not None:
                _set_edit_or_spinner(sp, val, decimals=dec)

    if remove_original is not None:
        chk = _find_checkbox_any(panel, catalog.labels("cut_remove_original"), search_depth=14)
        if chk is not None:
            _set_checkbox(chk, remove_original)

    if use_boundary is not None:
        chk = _find_checkbox_any(panel, catalog.labels("cut_use_plane_boundary"), search_depth=14)
        if chk is not None:
            _set_checkbox(chk, use_boundary)
            time.sleep(0.15)

    if plane_size_x_mm is not None or plane_size_y_mm is not None:
        all_spins = _find_all_by_class(panel, "VoxQuantitySpinBox")
        # Last two VoxQuantitySpinBox controls are Cutting Plane Size X and Y
        if len(all_spins) >= 8:
            if plane_size_x_mm is not None:
                _set_edit_or_spinner(all_spins[6], plane_size_x_mm, decimals=3)
            if plane_size_y_mm is not None:
                _set_edit_or_spinner(all_spins[7], plane_size_y_mm, decimals=3)

    if apply:
        ok_btn = _find_by_id_suffix(panel, SELECTORS.cut_apply_btn_suffix)
        if ok_btn is None:
            return {"ok": False, "error": "Apply button not found in Cut panel."}
        _invoke_async(ok_btn)
        _wait_until_no_blocking_modals(ctrl, meta["pid"], min_wait_s=0.8, timeout_s=60.0)
        _close_subpanel_if_open(ctrl, SELECTORS.cut_panel_id, SELECTORS.panel_close_btn_suffix)

    after = read_live_plate_state(config)
    return {
        "ok": True,
        "selected_part": selected_name,
        "axis": axis_upper,
        "applied": apply,
        "parts": after.get("parts"),
        "telemetry": after.get("telemetry"),
    }


# ---------------------------------------------------------------------------
# 7. Boolean Operation (DialogBoolean)
# ---------------------------------------------------------------------------


def boolean_parts(
    config: AppConfig,
    operation: str,
    *,
    part_a: str = "",
    part_b: str = "",
    new_part_name: str = "",
    retain_original: bool = False,
) -> dict[str, Any]:
    """Perform a Boolean Operation (Unite, Subtract, Intersect) between two loaded parts.

    Args:
        config: Application configuration used to refresh plate state.
        operation: One of ``"unite"``, ``"subtract_a_from_b"``, ``"subtract_b_from_a"``,
            or ``"intersect"``.
        part_a: Name of Part A (defaults to current combo selection if omitted).
        part_b: Name of Part B (defaults to current combo selection if omitted).
        new_part_name: Optional name for the resulting merged/boolean part.
        retain_original: Keep the original input parts after the boolean operation.

    Returns:
        Result dictionary with updated ``parts`` and ``telemetry``.
    """
    op_map = {
        "unite": SELECTORS.boolean_unite_btn_suffix,
        "subtract_a_from_b": SELECTORS.boolean_sub_ab_btn_suffix,
        "subtract_b_from_a": SELECTORS.boolean_sub_ba_btn_suffix,
        "intersect": SELECTORS.boolean_intersect_btn_suffix,
    }
    op_key = operation.strip().lower()
    if op_key not in op_map:
        return {"ok": False, "error": f"Invalid operation '{operation}'. Must be one of {sorted(op_map)}."}

    ctrl, meta, err = _prepare_for_dock_action(exit_support=True, close_subpanels=True)
    if err:
        return err
    assert ctrl is not None and meta is not None

    _, part_err = _select_target_part(ctrl, part_a)
    if part_err:
        return part_err

    _click_toolbar_ratio(ctrl, SELECTORS.top_toolbar_id, "boolean")
    panel = _wait_for_child_panel(ctrl, SELECTORS.boolean_panel_id, timeout_s=4.0)
    if panel is None:
        return {"ok": False, "error": "Boolean Operation panel did not open."}

    combos = _find_all_by_class(panel, SELECTORS.combo_box_class)
    if part_a.strip() and len(combos) >= 1:
        if _select_combo_item(combos[0], part_a) is None:
            return {
                "ok": False,
                "error": f"Part A '{part_a}' not found in Boolean dropdown.",
                "available_parts": _get_live_combo_items(combos[0]),
            }
    if part_b.strip() and len(combos) >= 2:
        if _select_combo_item(combos[1], part_b) is None:
            return {
                "ok": False,
                "error": f"Part B '{part_b}' not found in Boolean dropdown.",
                "available_parts": _get_live_combo_items(combos[1]),
            }
    if new_part_name.strip() and len(combos) >= 3:
        edit = _find_child_by_class(combos[2], "QLineEdit", max_depth=3)
        if edit is not None:
            _set_edit_or_spinner(edit, new_part_name.strip())

    op_btn = _find_by_id_suffix(panel, op_map[op_key])
    if op_btn is not None:
        _set_checkbox(op_btn, True)
        time.sleep(0.15)

    chk = _find_child_by_class(panel, "QCheckBox", max_depth=14)
    if chk is not None:
        _set_checkbox(chk, retain_original)

    ok_btn = _find_by_id_suffix(panel, SELECTORS.boolean_apply_btn_suffix)
    if ok_btn is None:
        return {"ok": False, "error": "OK button not found in Boolean Operation panel."}

    _invoke_async(ok_btn)
    _wait_until_no_blocking_modals(ctrl, meta["pid"], min_wait_s=0.8, timeout_s=60.0)
    _close_subpanel_if_open(ctrl, SELECTORS.boolean_panel_id, SELECTORS.panel_close_btn_suffix)

    after = read_live_plate_state(config)
    return {
        "ok": True,
        "operation": op_key,
        "parts": after.get("parts"),
        "telemetry": after.get("telemetry"),
    }


# ---------------------------------------------------------------------------
# 8. Merge / Split (VoxMessageBox confirmation)
# ---------------------------------------------------------------------------


def merge_or_split_parts(
    config: AppConfig,
    action: str,
    *,
    part_name: str = "",
    retain_original: bool = False,
) -> dict[str, Any]:
    """Run SatelLite's ``Merge`` or ``Split`` toolbar action and answer its confirmation box.

    Args:
        config: Application configuration used to refresh plate state.
        action: ``"merge"`` (merge selected models) or ``"split"`` (split shells into separate parts).
        part_name: Optional part name to select first (useful for ``split``).
        retain_original: Click ``Yes`` (retain original) vs ``No`` (replace original) in
            SatelLite's ``VoxMessageBox`` confirmation dialog.

    Returns:
        Result dictionary with updated ``parts`` and ``telemetry``.
    """
    act = action.strip().lower()
    if act not in ("merge", "split"):
        return {"ok": False, "error": f"Invalid action '{action}'. Must be 'merge' or 'split'."}

    ctrl, meta, err = _prepare_for_dock_action(exit_support=True, close_subpanels=True)
    if err:
        return err
    assert ctrl is not None and meta is not None

    if part_name.strip() or act == "split":
        _, part_err = _select_target_part(ctrl, part_name)
        if part_err:
            return part_err

    catalog = resolve_active_catalog(config, main_ctrl=ctrl)
    _click_toolbar_ratio(ctrl, SELECTORS.top_toolbar_id, act)
    msg_box = _wait_for_panel_by_class(ctrl, SELECTORS.message_box_class, timeout_s=4.0)
    clicked_button = ""
    if msg_box is not None:
        target_key = "btn_yes" if retain_original else "btn_no"
        btn, matched_lbl = _find_button_any(msg_box, catalog.labels(target_key), search_depth=10)
        if btn is not None:
            _invoke_async(btn)
            clicked_button = matched_lbl
        else:
            ok_btn, ok_lbl = _find_button_any(msg_box, catalog.labels("btn_ok"), search_depth=10)
            if ok_btn is not None:
                _invoke_async(ok_btn)
                clicked_button = ok_lbl

    _wait_until_no_blocking_modals(ctrl, meta["pid"], min_wait_s=0.8, timeout_s=45.0)
    after = read_live_plate_state(config)
    return {
        "ok": True,
        "action": act,
        "retain_original": retain_original,
        "confirmed_button": clicked_button,
        "parts": after.get("parts"),
        "telemetry": after.get("telemetry"),
    }


# ---------------------------------------------------------------------------
# 9. Label Part (DialogWidgetLabeling)
# ---------------------------------------------------------------------------


def configure_label_tool(
    config: AppConfig,
    *,
    part_name: str = "",
    text: str = "",
    use_part_name: bool = False,
    font: str = "",
    font_size: str = "",
    bold: bool | None = None,
    italic: bool | None = None,
    alignment: str = "",
    depth_mm: float | None = None,
    direction: str = "",
    apply: bool = False,
    close_panel: bool = False,
) -> dict[str, Any]:
    """Open and configure SatelLite's Label Part (emboss/engrave text) panel.

    Args:
        config: Application configuration.
        part_name: Optional target part name to select first.
        text: Label text string to write into the text editor.
        use_part_name: Click ``Part Name`` to populate the label with the active part name.
        font: Optional font family name in the Font dropdown.
        font_size: Optional font size value in the Font Size dropdown.
        bold: Toggle Bold formatting button.
        italic: Toggle Italic formatting button.
        alignment: Optional text alignment: ``"left"``, ``"center"``, or ``"right"``.
        depth_mm: Emboss/engrave depth in millimeters.
        direction: ``"Inside"`` (engrave) or ``"Outside"`` (emboss).
        apply: Click ``Apply`` to commit a positioned label.
        close_panel: Close the Label Part panel afterwards.

    Returns:
        Result dictionary confirming configured label options.
    """
    ctrl, meta, err = _prepare_for_dock_action(exit_support=True, close_subpanels=False)
    if err:
        return err
    assert ctrl is not None and meta is not None

    panel = ctrl.Control(searchDepth=4, AutomationId=SELECTORS.label_panel_id)
    selected_name: str | None = None
    if not panel.Exists(0.25, 0):
        _close_all_non_blocking_panels(ctrl)
        selected_name, part_err = _select_target_part(ctrl, part_name)
        if part_err:
            return part_err
        _click_toolbar_ratio(ctrl, SELECTORS.top_toolbar_id, "label")
        panel = _wait_for_child_panel(ctrl, SELECTORS.label_panel_id, timeout_s=4.0)
        if panel is None:
            return {"ok": False, "error": "Label Part panel did not open."}

    if use_part_name:
        pn_btn = _find_by_id_suffix(panel, SELECTORS.label_part_name_btn_suffix)
        if pn_btn is not None:
            pn_btn.GetInvokePattern().Invoke()
            time.sleep(0.2)
    elif text:
        text_edit = _find_child_by_class(panel, "QTextEdit", max_depth=14)
        if text_edit is not None:
            _set_edit_or_spinner(text_edit, text)

    combos = _find_all_by_class(panel, SELECTORS.combo_box_class)
    if font.strip() and len(combos) >= 1:
        _select_combo_item(combos[0], font)
    if font_size.strip() and len(combos) >= 2:
        _select_combo_item(combos[1], font_size)

    if bold is not None:
        b_btn = _find_by_id_suffix(panel, SELECTORS.label_bold_btn_suffix)
        if b_btn is not None:
            _set_checkbox(b_btn, bold)
    if italic is not None:
        i_btn = _find_by_id_suffix(panel, SELECTORS.label_italic_btn_suffix)
        if i_btn is not None:
            _set_checkbox(i_btn, italic)

    align_map = {
        "left": SELECTORS.label_left_btn_suffix,
        "center": SELECTORS.label_center_btn_suffix,
        "right": SELECTORS.label_right_btn_suffix,
    }
    if alignment.strip().lower() in align_map:
        al_btn = _find_by_id_suffix(panel, align_map[alignment.strip().lower()])
        if al_btn is not None:
            _set_checkbox(al_btn, True)

    if depth_mm is not None:
        spin = _find_child_by_class(panel, "VoxQuantitySpinBox", max_depth=14)
        if spin is not None:
            _set_edit_or_spinner(spin, depth_mm, decimals=3)

    if direction.strip():
        catalog = resolve_active_catalog(config, main_ctrl=ctrl)
        dir_key = "label_dir_outside" if direction.strip().lower() == "outside" else "label_dir_inside"
        _select_radio_any(panel, catalog.labels(dir_key), search_depth=14)

    if apply:
        ok_btn = _find_by_id_suffix(panel, SELECTORS.label_confirm_btn_suffix)
        if ok_btn is not None:
            _invoke_async(ok_btn)
            _wait_until_no_blocking_modals(ctrl, meta["pid"], min_wait_s=0.6, timeout_s=30.0)

    if close_panel:
        _close_subpanel_if_open(ctrl, SELECTORS.label_panel_id, SELECTORS.panel_close_btn_suffix)

    after = read_live_plate_state(config)
    return {
        "ok": True,
        "selected_part": selected_name,
        "applied": apply,
        "panel_closed": close_panel,
        "telemetry": after.get("telemetry"),
    }


# ---------------------------------------------------------------------------
# 10. Measure Tool (DockWidgetMeasurement)
# ---------------------------------------------------------------------------


def measure_parts(
    *,
    measure_type: str = "",
    reset: bool = False,
    close_panel: bool = False,
) -> dict[str, Any]:
    """Open, configure, or read measurements from SatelLite's Measures panel.

    Args:
        measure_type: Optional measurement mode (``"Point to Point"`` or ``"Point to Build Plate"``).
        reset: Click ``Reset`` to clear the active measurement points.
        close_panel: Close the Measures panel after reading.

    Returns:
        Result dictionary containing parsed ``measure_type``, ``length``, ``deltas``,
        ``p1``, and ``p2``.
    """
    ctrl, meta, err = _prepare_for_dock_action(exit_support=True, close_subpanels=False)
    if err:
        return err
    assert ctrl is not None and meta is not None

    panel = ctrl.Control(searchDepth=4, AutomationId=SELECTORS.measure_panel_id)
    if not panel.Exists(0.25, 0):
        _close_all_non_blocking_panels(ctrl)
        _click_toolbar_ratio(ctrl, SELECTORS.left_toolbar_id, "measure")
        panel = _wait_for_child_panel(ctrl, SELECTORS.measure_panel_id, timeout_s=4.0)
        if panel is None:
            return {"ok": False, "error": "Measures panel did not open."}

    catalog = resolve_active_catalog(main_ctrl=ctrl)
    if measure_type.strip():
        combo = _find_by_id_suffix(panel, SELECTORS.measure_type_combo_suffix)
        if combo is not None:
            mt_lower = measure_type.strip().lower()
            if mt_lower == "point to point":
                mt_candidates = catalog.labels("measure_point_to_point")
            elif mt_lower == "point to build plate":
                mt_candidates = catalog.labels("measure_point_to_plate")
            else:
                mt_candidates = catalog.translate_english_label(
                    measure_type, contexts=("CmdMeasurement", "DialogMeasure")
                )
            _select_combo_any(combo, mt_candidates)
            time.sleep(0.2)

    if reset:
        rst_btn = _find_by_id_suffix(panel, SELECTORS.measure_reset_btn_suffix)
        if rst_btn is not None:
            rst_btn.GetInvokePattern().Invoke()
            time.sleep(0.2)

    tree = serialize_uia_subtree(panel, max_depth=16, max_nodes=400)
    reading = parse_measure_tree(tree, catalog=catalog) if tree is not None else {}

    if close_panel:
        _close_subpanel_if_open(ctrl, SELECTORS.measure_panel_id, SELECTORS.panel_close_btn_suffix)

    return {
        "ok": True,
        "panel_closed": close_panel,
        **reading,
    }


# ---------------------------------------------------------------------------
# 11. Collision Detection (Elegoo::WidgetCollisionCheck)
# ---------------------------------------------------------------------------


def run_collision_check(
    config: AppConfig,
    *,
    detection_type: str = "Manual",
    remove_collisions: bool = False,
) -> dict[str, Any]:
    """Run SatelLite's Collision Detection check and optionally remove collisions.

    Args:
        config: Application configuration.
        detection_type: Detection mode dropdown value (``"Manual"`` or ``"Auto"``).
        remove_collisions: Click ``Remove Collision`` after detection completes.

    Returns:
        Result dictionary with ``collision_check`` results and updated ``parts``.
    """
    ctrl, meta, err = _prepare_for_dock_action(exit_support=True, close_subpanels=True, config=config)
    if err:
        return err
    assert ctrl is not None and meta is not None
    catalog = resolve_active_catalog(config, main_ctrl=ctrl)

    dock = ctrl.Control(searchDepth=5, AutomationId=SELECTORS.part_list_dock_id)
    if not dock.Exists(1.0, 0):
        return {"ok": False, "error": "PartListDock not visible on Prepare tab."}

    # Activate the Collision Detection sub-tab inside WidgetModelCheck
    col_lbl = _find_text_any(dock, catalog.labels("label_collision_detection"), search_depth=18)
    if col_lbl is not None:
        parent_tab = col_lbl.GetParentControl()
        if parent_tab is not None:
            try:
                if int(parent_tab.GetTogglePattern().ToggleState) == 0:
                    parent_tab.GetTogglePattern().Toggle()
                time.sleep(0.25)
            except Exception:
                try:
                    parent_tab.GetInvokePattern().Invoke()
                    time.sleep(0.25)
                except Exception:
                    pass

    col_widget = _find_child_by_class(dock, SELECTORS.collision_check_class, max_depth=16)
    if col_widget is None:
        return {"ok": False, "error": "WidgetCollisionCheck panel not found in PartListDock."}

    if detection_type.strip():
        combo = _find_child_by_class(col_widget, SELECTORS.combo_box_class, max_depth=8)
        if combo is not None:
            dt_lower = detection_type.strip().lower()
            if dt_lower == "manual":
                dt_candidates = catalog.labels("option_manual")
            elif dt_lower == "auto":
                dt_candidates = catalog.labels("option_auto")
            else:
                dt_candidates = catalog.translate_english_label(
                    detection_type, contexts=("DialogCollision", "DialogHollow")
                )
            _select_combo_any(combo, dt_candidates)
            time.sleep(0.15)

    start_lbl = _find_text_any(col_widget, catalog.labels("label_start_detection"), search_depth=8)
    if start_lbl is None:
        return {"ok": False, "error": "'Start Detection' button not found in Collision Detection panel."}
    start_btn = start_lbl.GetParentControl()
    if start_btn is None:
        return {"ok": False, "error": "'Start Detection' parent button unavailable."}

    _invoke_async(start_btn)
    _wait_until_no_blocking_modals(ctrl, meta["pid"], min_wait_s=1.0, timeout_s=45.0)

    if remove_collisions:
        rem_btn, _ = _find_button_any(col_widget, catalog.labels("label_remove_collision"), search_depth=8)
        if rem_btn is not None and rem_btn.IsEnabled:
            _invoke_async(rem_btn)
            _wait_until_no_blocking_modals(ctrl, meta["pid"], min_wait_s=0.8, timeout_s=30.0)

    tree = serialize_uia_subtree(col_widget, max_depth=12, max_nodes=400)
    parsed = parse_collision_check_tree(tree, catalog=catalog) if tree is not None else {}
    after = read_live_plate_state(config)
    return {
        "ok": True,
        "remove_collisions_applied": remove_collisions,
        "collision_check": parsed,
        "parts": after.get("parts"),
    }


# ---------------------------------------------------------------------------
# 12. Live Printer / Resin / Slice Parameters Editor (Edit Printer)
# ---------------------------------------------------------------------------

SLICE_PARAM_AID_MAP: dict[str, tuple[str, int]] = {
    "brand": ("lineEditResinBrand", -1),
    "resin_type": ("_resinTypeLabel", -1),
    "resin_name": ("lineEditResinNameText", -1),
    "color": ("lineEditResinColor", -1),
    "density_g_cm3": ("_resinDenistyValue", 3),
    "price": ("_resinCostUnitValue", 3),
    "bottom_exposure_s": ("Bottom Exposure Time", 2),
    "bottom_wait_before_cure_s": ("Bottom wait before cure", 2),
    "bottom_wait_before_release_s": ("Bottom wait before incline", 2),
    "bottom_wait_after_release_s": ("Bottom wait after incline", 2),
    "exposure_s": ("Exposure Time", 2),
    "wait_before_cure_s": ("Wait before cure", 2),
    "wait_before_release_s": ("Wait before incline", 2),
    "wait_after_release_s": ("Wait after incline", 2),
}

SLICE_PARAM_LABEL_MAP: dict[str, tuple[str, str, int]] = {
    "machine_name": ("slice_machine_name", "edit", -1),
    "notes": ("slice_notes", "edit", -1),
    "layer_height_mm": ("slice_layer_height", "spin", 3),
    "bottom_layer_count": ("slice_bottom_layer_count", "spin", 0),
    "transition_layers": ("slice_transition_layers", "spin", 0),
    "anti_aliasing_level": ("slice_anti_aliasing_level", "combo", -1),
    "gray_level": ("slice_gray_level", "combo", -1),
    "image_blur_level": ("slice_image_blur_level", "combo", -1),
    "scale_factor_x": ("slice_scale_factor_x", "spin", 4),
    "scale_factor_y": ("slice_scale_factor_y", "spin", 4),
    "scale_factor_z": ("slice_scale_factor_z", "spin", 4),
    "bottom_light_pwm": ("slice_bottom_light_pwm", "spin", 0),
    "light_pwm": ("slice_light_pwm", "spin", 0),
    "tolerance_compensation_mm": ("slice_tolerance_compensation", "spin", 3),
}


def _open_edit_printer_page(
    main_ctrl: Any,
    *,
    catalog: LocaleCatalog | None = None,
) -> Any | None:
    """Ensure ``VoxStart::DeviceInfo_Central_ParamWidget`` is open via Prepare's ActionComboBox."""
    probe = main_ctrl.Control(searchDepth=14, ClassName=SELECTORS.device_info_param_class)
    if probe.Exists(0.2, 0):
        return probe

    cat = catalog or resolve_active_catalog(main_ctrl=main_ctrl)
    _switch_ribbon_tab(main_ctrl, SELECTORS.tab_prepare, catalog=cat)
    _exit_support_mode_if_active(main_ctrl, catalog=cat)
    _close_all_non_blocking_panels(main_ctrl)

    dock = main_ctrl.Control(searchDepth=5, AutomationId=SELECTORS.part_list_dock_id)
    basic = _find_child_by_class(dock, SELECTORS.basic_info_class, max_depth=12)
    if basic is None:
        return None
    action_combo = _find_child_by_class(basic, SELECTORS.action_combo_class, max_depth=8)
    if action_combo is None:
        return None

    edit_labels = cat.labels("label_edit_printer")
    edit_labels_lower = {lbl.lower() for lbl in edit_labels}
    try:
        main_ctrl.SetActive()
        time.sleep(0.15)
        action_combo.Click(simulateMove=False)
        time.sleep(0.4)
        clicked = False
        for item in _walk_descendants(action_combo, max_depth=4):
            if item.ControlTypeName == "ListItemControl" and (item.Name or "").strip().lower() in edit_labels_lower:
                item.Click(simulateMove=False)
                clicked = True
                break
        if not clicked:
            # Qt popup menus/lists may mount directly under main_ctrl
            for candidate in _walk_descendants(main_ctrl, max_depth=4):
                if candidate.ControlTypeName in ("ListItemControl", "MenuItemControl"):
                    if (candidate.Name or "").strip().lower() in edit_labels_lower:
                        try:
                            candidate.Click(simulateMove=False)
                        except Exception:
                            candidate.GetInvokePattern().Invoke()
                        clicked = True
                        break
        if not clicked:
            _select_combo_any(action_combo, edit_labels)
    except Exception:
        _select_combo_any(action_combo, edit_labels)

    deadline = time.time() + 4.0
    while time.time() < deadline:
        time.sleep(0.3)
        page = main_ctrl.Control(searchDepth=14, ClassName=SELECTORS.device_info_param_class)
        if page.Exists(0.25, 0):
            return page

    # Fallback: switch to Start tab and activate the Device sidebar view
    _switch_ribbon_tab(main_ctrl, SELECTORS.tab_start, catalog=cat)
    dev_btn = _find_by_id_suffix(main_ctrl, ".buttonSelectDevice", max_depth=12)
    if dev_btn is not None:
        try:
            _set_checkbox(dev_btn, True)
            time.sleep(0.5)
        except Exception:
            pass
    page = main_ctrl.Control(searchDepth=14, ClassName=SELECTORS.device_info_param_class)
    return page if page.Exists(0.5, 0) else None


def manage_slice_settings(
    config: AppConfig,
    *,
    updates: Mapping[str, Any] | None = None,
    apply_changes: bool = True,
    return_to_prepare: bool = True,
) -> dict[str, Any]:
    """Read and optionally update live Printer, Resin, Slice, and Advanced parameters.

    Opens SatelLite's ``Edit Printer`` configuration editor (or uses it if already open),
    reads all active parameters, applies any key-value entries in ``updates``, clicks
    ``Apply`` (or ``Cancel``/``Back`` when read-only), and returns cleanly to ``Prepare``.

    Args:
        config: Application configuration.
        updates: Optional mapping of parameter names (e.g. ``{"exposure_s": 1.8,
            "bottom_exposure_s": 28.0, "layer_height_mm": 0.03, "wait_before_cure_s": 2.0,
            "anti_aliasing_level": "4"}``) to update.
        apply_changes: Click ``Apply`` when ``updates`` is provided.
        return_to_prepare: Switch back to the ``Prepare`` tab before returning.

    Returns:
        Result dictionary with ``settings``, ``applied_keys``, ``unknown_keys``, and ``saved``.
    """
    ctrl, meta, err = _require_ready_window()
    if err:
        return err
    assert ctrl is not None and meta is not None
    catalog = resolve_active_catalog(config, main_ctrl=ctrl)

    page = _open_edit_printer_page(ctrl, catalog=catalog)
    if page is None:
        return {
            "ok": False,
            "error": (
                "Could not open SatelLite's Edit Printer / Slice Settings page "
                "(VoxStart::DeviceInfo_Central_ParamWidget)."
            ),
        }

    applied_keys: list[str] = []
    unknown_keys: list[str] = []

    if updates:
        descendants = _walk_descendants(page, max_depth=8)
        for raw_key, raw_val in updates.items():
            key = raw_key.strip().lower()
            if key in SLICE_PARAM_AID_MAP:
                tail_id, dec = SLICE_PARAM_AID_MAP[key]
                target_ctrl = next(
                    (c for c in descendants if (c.AutomationId or "").split(".")[-1] == tail_id),
                    None,
                )
                if target_ctrl is not None:
                    val_to_set = raw_val if dec < 0 else (int(raw_val) if dec == 0 else float(raw_val))
                    if _set_edit_or_spinner(target_ctrl, val_to_set, decimals=max(0, dec)):
                        applied_keys.append(key)
                    continue
            elif key in SLICE_PARAM_LABEL_MAP:
                msg_key, kind, dec = SLICE_PARAM_LABEL_MAP[key]
                matched = False
                for idx, node in enumerate(descendants):
                    if node.ControlTypeName == "TextControl" and catalog.matches(
                        (node.Name or "").strip(), msg_key, ignore_case=True, strip_colon=True
                    ):
                        for cand in descendants[idx + 1 : idx + 6]:
                            ctype = cand.ControlTypeName
                            if kind == "combo" and ctype == "ComboBoxControl":
                                if _select_combo_item(cand, str(raw_val)) is not None:
                                    applied_keys.append(key)
                                    matched = True
                                break
                            if kind in ("spin", "edit") and ctype in ("SpinnerControl", "EditControl"):
                                val_to_set = (
                                    raw_val if dec < 0 else (int(raw_val) if dec == 0 else float(raw_val))
                                )
                                if _set_edit_or_spinner(cand, val_to_set, decimals=max(0, dec)):
                                    applied_keys.append(key)
                                    matched = True
                                break
                        break
                if matched:
                    continue
            unknown_keys.append(raw_key)

    time.sleep(0.2)
    device_widget = _find_child_by_class(ctrl, SELECTORS.device_info_widget_class, max_depth=12)
    tree = serialize_uia_subtree(device_widget or page, max_depth=12, max_nodes=900)
    parsed = parse_slice_settings_tree(tree, catalog=catalog) if tree is not None else {}

    saved = False
    if updates and apply_changes and applied_keys:
        apply_btn = _find_by_id_suffix(ctrl, SELECTORS.device_info_apply_btn_suffix, max_depth=14)
        if apply_btn is not None:
            _invoke_async(apply_btn)
            _wait_until_no_blocking_modals(ctrl, meta["pid"], min_wait_s=0.6, timeout_s=20.0)
            saved = True
    elif return_to_prepare:
        back_btn = _find_by_id_suffix(ctrl, SELECTORS.device_info_back_btn_suffix, max_depth=14)
        if back_btn is not None:
            try:
                back_btn.GetInvokePattern().Invoke()
                time.sleep(0.4)
            except Exception:
                pass

    if return_to_prepare:
        _switch_ribbon_tab(ctrl, SELECTORS.tab_prepare, catalog=catalog)

    return {
        "ok": True,
        "saved": saved,
        "applied_keys": applied_keys,
        "unknown_keys": unknown_keys,
        "supported_keys": sorted(set(SLICE_PARAM_AID_MAP) | set(SLICE_PARAM_LABEL_MAP)),
        "settings": parsed,
    }


# ---------------------------------------------------------------------------
# 13. Support Advanced Mode (Elegoo::DialogSupportParamInTabPrepare)
# ---------------------------------------------------------------------------


def _ensure_support_advanced_open(
    ctrl: Any,
    *,
    part_name: str = "",
    catalog: LocaleCatalog | None = None,
) -> tuple[Any | None, Any | None, dict[str, Any] | None]:
    """Ensure Support Mode and ``Elegoo::DialogSupportParamInTabPrepare`` are open."""
    cat = catalog or resolve_active_catalog(main_ctrl=ctrl)
    adv_panel = _wait_for_panel_by_class(ctrl, SELECTORS.support_advanced_class, timeout_s=0.3)
    dock = ctrl.Control(searchDepth=5, AutomationId=SELECTORS.part_list_dock_id)
    sup_dock = _find_child_by_class(dock, SELECTORS.support_dock_class, max_depth=10) if dock.Exists(0.5, 0) else None
    if adv_panel is not None:
        return adv_panel, sup_dock, None

    _switch_ribbon_tab(ctrl, SELECTORS.tab_prepare, catalog=cat)
    _close_all_non_blocking_panels(ctrl)
    dock = ctrl.Control(searchDepth=5, AutomationId=SELECTORS.part_list_dock_id)
    sup_dock = _find_child_by_class(dock, SELECTORS.support_dock_class, max_depth=10)

    if sup_dock is None:
        _, part_err = _select_target_part(ctrl, part_name, catalog=cat)
        if part_err:
            return None, None, part_err
        _click_toolbar_ratio(ctrl, SELECTORS.top_toolbar_id, "support")
        deadline = time.time() + 5.0
        while time.time() < deadline:
            time.sleep(0.3)
            sup_dock = _find_child_by_class(dock, SELECTORS.support_dock_class, max_depth=10)
            if sup_dock is not None:
                break

    if sup_dock is None:
        return None, None, {"ok": False, "error": "Support dock (ELEGOODockSupportWidget) did not open."}

    adv_btn, _ = _find_button_any(sup_dock, cat.labels("label_advanced_mode"), search_depth=10)
    if adv_btn is None:
        return None, sup_dock, {"ok": False, "error": "'Advanced Mode' button not found in Support panel."}
    adv_btn.GetInvokePattern().Invoke()
    adv_panel = _wait_for_panel_by_class(ctrl, SELECTORS.support_advanced_class, timeout_s=5.0)
    if adv_panel is None:
        return None, sup_dock, {"ok": False, "error": "Support Advanced Mode panel did not open."}
    return adv_panel, sup_dock, None


def manage_support_settings(
    config: AppConfig,
    *,
    part_name: str = "",
    support_type: str = "",
    updates: Mapping[str, Any] | None = None,
    confirm: bool = True,
    generate_after: bool = False,
    exit_support_mode: bool = False,
) -> dict[str, Any]:
    """Read and tune Support Advanced Mode parameters (``DialogSupportParamInTabPrepare``).

    Keys in ``updates`` can match either canonical English labels or the active UI
    language's localized labels, optionally qualified by section name (e.g.
    ``"Baseboard.Enable Baseboard"``, ``"Critical Angle"``, or localized equivalents).

    Args:
        config: Application configuration.
        part_name: Optional part name to select before entering Support mode.
        support_type: Optional support preset name in the ``Type`` dropdown.
        updates: Optional mapping of support parameter names to new numeric, bool, or string values.
        confirm: Click ``Confirm`` inside Advanced Mode to save edits.
        generate_after: Run ``Generate Auto Support`` after confirming settings.
        exit_support_mode: Exit Support mode (``Back``) when finished.

    Returns:
        Result dictionary with ``applied_keys``, ``unknown_keys``, full ``support_settings``,
        and optional updated ``telemetry``.
    """
    ctrl, meta, err = _require_ready_window()
    if err:
        return err
    assert ctrl is not None and meta is not None
    catalog = resolve_active_catalog(config, main_ctrl=ctrl)

    adv_panel, sup_dock, open_err = _ensure_support_advanced_open(
        ctrl, part_name=part_name, catalog=catalog
    )
    if open_err or adv_panel is None:
        return open_err or {"ok": False, "error": "Unable to open Support Advanced Mode."}

    applied_keys: list[str] = []
    unknown_keys: list[str] = []

    if support_type.strip():
        top_combos = _find_all_by_class(adv_panel, SELECTORS.combo_box_class, max_depth=18)
        if top_combos:
            chosen = _select_combo_item(top_combos[0], support_type)
            if chosen is not None:
                applied_keys.append(f"support_type={chosen}")
                time.sleep(0.35)
            else:
                unknown_keys.append(f"support_type:{support_type}")

    if updates:
        descendants = _walk_descendants(adv_panel, max_depth=22)
        type_labels = {
            lbl.lower()
            for lbl in catalog.translate_english_label("Type", contexts=SUPPORT_PARAM_CONTEXTS)
        }

        # Index every control under both canonical English and raw localized (section, label) names
        indexed: list[tuple[set[str], set[str], Any, str]] = []
        current_sec_names: set[str] = set()
        in_detail = False
        for i, node in enumerate(descendants):
            try:
                cls = node.ClassName or ""
                ctype = node.ControlTypeName or ""
                name = (node.Name or "").strip()
            except Exception:
                continue

            if cls == "Elegoo::SupportParamDetailWidget":
                in_detail = True
                continue
            if in_detail and cls == "ElegooPushButton" and ctype == "CheckBoxControl":
                try:
                    for ch in node.GetChildren():
                        ch_name = (ch.Name or "").strip()
                        canonical_sec = catalog.canonical_support_section(ch_name)
                        if canonical_sec is not None:
                            current_sec_names = {canonical_sec.lower(), ch_name.lower()}
                            break
                except Exception:
                    pass
                continue
            if cls != "VoxLabel" or not name or name.lower() in type_labels:
                continue

            if not in_detail and catalog.matches(
                name, "support_generate_internal_shell", ignore_case=True
            ):
                if i > 0 and descendants[i - 1].ControlTypeName == "CheckBoxControl":
                    indexed.append(
                        (
                            {""},
                            {"generate internal support for shell", name.lower()},
                            descendants[i - 1],
                            "checkbox",
                        )
                    )
                continue

            canonical_lbl = catalog.to_english_label(name, contexts=SUPPORT_PARAM_CONTEXTS)
            lbl_names = {canonical_lbl.lower(), name.lower()}
            sec_names = set(current_sec_names) if in_detail else {""}

            for cand in descendants[i + 1 : i + 6]:
                try:
                    cand_cls = cand.ClassName or ""
                    cand_type = cand.ControlTypeName or ""
                except Exception:
                    continue
                if cand_cls == "VoxLabel":
                    break
                if cand_type == "SpinnerControl":
                    indexed.append((sec_names, lbl_names, cand, "spinner"))
                    break
                if cand_type == "ComboBoxControl":
                    indexed.append((sec_names, lbl_names, cand, "combo"))
                    break
                if cand_type == "CheckBoxControl" and cand_cls != "ElegooPushButton":
                    indexed.append((sec_names, lbl_names, cand, "checkbox"))
                    break

        for raw_key, raw_val in updates.items():
            if "." in raw_key:
                sec_part, lbl_part = raw_key.split(".", 1)
                sec_needle = sec_part.strip().lower()
                lbl_needle = lbl_part.strip().lower()
            else:
                sec_needle = ""
                lbl_needle = raw_key.strip().lower()

            match_entry = next(
                (
                    entry
                    for entry in indexed
                    if (not sec_needle or sec_needle in entry[0])
                    and any(lbl == lbl_needle or lbl.startswith(lbl_needle) for lbl in entry[1])
                ),
                None,
            )
            if match_entry is None:
                unknown_keys.append(raw_key)
                continue

            _, _, target_ctrl, kind = match_entry
            ok = False
            if kind == "checkbox":
                ok = _set_checkbox(target_ctrl, bool(raw_val))
            elif kind == "combo":
                combo_cands = catalog.translate_english_label(
                    str(raw_val), contexts=SUPPORT_PARAM_CONTEXTS
                )
                ok = _select_combo_any(target_ctrl, combo_cands) is not None
            elif kind == "spinner":
                val_num = int(raw_val) if isinstance(raw_val, int) and not isinstance(raw_val, bool) else float(raw_val)
                ok = _set_edit_or_spinner(target_ctrl, val_num, decimals=0 if isinstance(val_num, int) else 3)
            if ok:
                applied_keys.append(raw_key)
            else:
                unknown_keys.append(raw_key)

    time.sleep(0.2)
    tree = serialize_uia_subtree(adv_panel, max_depth=24, max_nodes=3000)
    parsed = parse_support_advanced_tree(tree, catalog=catalog) if tree is not None else {}

    confirmed = False
    if confirm and (updates or support_type.strip() or generate_after):
        confirm_btn, _ = _find_button_any(
            adv_panel, catalog.labels("label_support_confirm"), search_depth=14
        )
        if confirm_btn is not None:
            _invoke_async(confirm_btn)
            _wait_until_no_blocking_modals(ctrl, meta["pid"], min_wait_s=0.5, timeout_s=20.0)
            confirmed = True
    else:
        _close_all_non_blocking_panels(ctrl)

    generated = False
    if generate_after and sup_dock is not None:
        gen_btn, _ = _find_button_any(
            sup_dock, catalog.labels("label_generate_auto_support"), search_depth=10
        )
        if gen_btn is not None:
            _invoke_async(gen_btn)
            _wait_until_no_blocking_modals(ctrl, meta["pid"], min_wait_s=1.5, timeout_s=90.0)
            generated = True

    if exit_support_mode:
        _exit_support_mode_if_active(ctrl, catalog=catalog)

    after = read_live_plate_state(config)
    return {
        "ok": True,
        "confirmed": confirmed,
        "generated_supports": generated,
        "applied_keys": applied_keys,
        "unknown_keys": unknown_keys,
        "support_settings": parsed,
        "telemetry": after.get("telemetry"),
    }


# ---------------------------------------------------------------------------
# 14. Device Details View (VoxNetManager::DeviceDetailWidget)
# ---------------------------------------------------------------------------


def read_device_details() -> dict[str, Any]:
    """Read live printer metadata and temperatures from SatelLite's Device Details panel.

    Requires the ``Device`` tab's ``Device Details`` view (``VoxNetManager::DeviceDetailWidget``)
    to be open in SatelLite.

    Returns:
        Result dictionary with ``ok``, ``open``, and device metadata/temperature fields.
    """
    ctrl, meta = find_main_window()
    if ctrl is None or meta is None:
        return {"ok": False, "running": False, "error": "ELEGOO SatelLite is not running."}

    dialogs = inspect_open_dialogs(ctrl, meta["pid"])
    detail = _find_child_by_class(ctrl, SELECTORS.device_detail_class, max_depth=14)
    if detail is None:
        return {
            "ok": True,
            "open": False,
            "dialogs": dialogs,
            "hint": "Open SatelLite's Device tab and click 'View' on a printer to expose Device Details.",
        }

    tree = serialize_uia_subtree(detail, max_depth=10, max_nodes=300)
    parsed = parse_device_detail_tree(tree) if tree is not None else {"open": False}
    return {
        "ok": True,
        "dialogs": dialogs,
        **parsed,
    }


# ---------------------------------------------------------------------------
# 15. Top-Left Application Menu (ElegooMenu), Preferences, & Resin Calibration
# ---------------------------------------------------------------------------

PREFERENCE_GENERAL_KEYS: tuple[str, ...] = (
    "language",
    "region",
    "theme",
    "unit",
    "auto_convert_mm_to_inches",
    "auto_convert_mm_to_inches_max",
    "auto_convert_inches_to_mm",
    "auto_convert_inches_to_mm_max",
)

PREFERENCE_DISPLAY_KEYS: tuple[str, ...] = (
    "projection_mode",
    "build_plate_mesh_x_mm",
    "build_plate_mesh_y_mm",
)

PREFERENCE_ADVANCED_KEYS: tuple[str, ...] = (
    "large_model_reminder",
    "auto_repair_models",
    "cavity_detection",
    "overlapping_model_detection",
    "merge_repair_popups",
    "backup_slice_files",
    "save_print_history",
)

ALL_PREFERENCE_KEYS: tuple[str, ...] = (
    *PREFERENCE_GENERAL_KEYS,
    *PREFERENCE_DISPLAY_KEYS,
    *PREFERENCE_ADVANCED_KEYS,
)


def _select_virtualized_combo_item(combo_ctrl: Any, target_name: str) -> str | None:
    """Select an item from a Qt ``VoxComboBox`` whose popup list is virtualized (e.g. 18 languages).

    Expands the popup, checks the top page (``{Home}``) and bottom page (``{End}``),
    and clicks the matching ``ListItemControl`` so Qt fires ``activated`` reliably.
    """
    needle = target_name.strip().lower()
    if not needle:
        return None
    try:
        current = str(combo_ctrl.GetValuePattern().Value or "").strip()
        if current.lower() == needle:
            return current
    except Exception:
        pass

    try:
        combo_ctrl.Click(simulateMove=False)
        time.sleep(0.3)
    except Exception:
        return _select_combo_item(combo_ctrl, target_name)

    for nav_key in ("{Home}", "{End}"):
        try:
            combo_ctrl.SendKeys(nav_key)
            time.sleep(0.2)
        except Exception:
            pass
        items = [
            c
            for c in _walk_descendants(combo_ctrl, max_depth=4)
            if c.ControlTypeName == "ListItemControl" and (c.Name or "").strip()
        ]
        exact = next((c for c in items if (c.Name or "").strip().lower() == needle), None)
        if exact is None:
            exact = next((c for c in items if needle in (c.Name or "").strip().lower()), None)
        if exact is not None:
            chosen = (exact.Name or "").strip()
            # On the {Home} page, the last item may sit half-clipped at the bottom viewport edge;
            # verify the combo value actually updated and fall through to {End} if not.
            try:
                exact.Click(simulateMove=False)
                time.sleep(0.25)
            except Exception:
                try:
                    exact.GetSelectionItemPattern().Select()
                    time.sleep(0.25)
                except Exception:
                    pass
            try:
                now_val = str(combo_ctrl.GetValuePattern().Value or "").strip().lower()
                if now_val == chosen.lower():
                    return chosen
            except Exception:
                return chosen
            # Re-open popup for the {End} pass so the target item scrolls cleanly into view
            try:
                combo_ctrl.Click(simulateMove=False)
                time.sleep(0.3)
            except Exception:
                pass

    try:
        combo_ctrl.SendKeys("{Esc}")
    except Exception:
        pass
    return None


def _select_radio_ctrl(ctrl: Any) -> bool:
    """Select a Qt ``QRadioButton`` UIA control reliably."""
    try:
        ctrl.GetSelectionItemPattern().Select()
        return True
    except Exception:
        pass
    try:
        ctrl.GetInvokePattern().Invoke()
        return True
    except Exception:
        pass
    try:
        ctrl.Click(simulateMove=False)
        return True
    except Exception:
        return False


def _find_top_level_or_child_dialog(
    main_ctrl: Any,
    pid: int,
    *,
    class_name: str,
    automation_id: str = "",
) -> Any | None:
    """Locate a SatelLite modal dialog or popup menu as a child or top-level window."""
    import uiautomation as auto  # type: ignore[import-untyped]

    try:
        for child in main_ctrl.GetChildren():
            cls = child.ClassName or ""
            aid = child.AutomationId or ""
            if cls == class_name or (automation_id and aid == automation_id):
                return child
    except Exception:
        pass

    for hw in enumerate_satellite_hwnds():
        if hw["pid"] != pid:
            continue
        try:
            win = auto.ControlFromHandle(hw["hwnd"])
            if win is None:
                continue
            cls = win.ClassName or ""
            aid = win.AutomationId or ""
            if cls == class_name or (automation_id and aid == automation_id):
                return win
        except Exception:
            continue
    return None


def _open_app_menu_action(
    main_ctrl: Any,
    pid: int,
    item_key: str,
    *,
    catalog: LocaleCatalog,
) -> bool:
    """Open SatelLite's top-left ``ElegooMenu`` and invoke the menu item for ``item_key``."""
    menu = _find_top_level_or_child_dialog(
        main_ctrl,
        pid,
        class_name=SELECTORS.app_menu_class,
        automation_id=SELECTORS.app_menu_id,
    )
    if menu is None:
        title_bar = main_ctrl.Control(searchDepth=5, AutomationId=SELECTORS.title_bar_id)
        if not title_bar.Exists(1.0, 0):
            return False
        qa_buttons = _find_all_by_class(
            title_bar, SELECTORS.quick_access_btn_class, max_depth=8
        )
        visible_btns: list[tuple[int, Any]] = []
        for btn in qa_buttons:
            try:
                rect = btn.BoundingRectangle
                if rect and (rect.right - rect.left) > 4 and (rect.bottom - rect.top) > 4:
                    visible_btns.append((int(rect.left), btn))
            except Exception:
                continue
        visible_btns.sort(key=lambda item: item[0])
        if len(visible_btns) < 2:
            return False

        # Index 1 (second left-to-right button in VoxRibbonQuickAccessBar) opens ElegooMenu
        menu_btn = visible_btns[1][1]
        try:
            main_ctrl.SetActive()
            time.sleep(0.15)
        except Exception:
            pass
        try:
            menu_btn.Click(simulateMove=False)
        except Exception:
            _invoke_async(menu_btn)

        deadline = time.time() + 3.0
        while time.time() < deadline:
            menu = _find_top_level_or_child_dialog(
                main_ctrl,
                pid,
                class_name=SELECTORS.app_menu_class,
                automation_id=SELECTORS.app_menu_id,
            )
            if menu is not None:
                break
            time.sleep(0.15)

    if menu is None:
        return False

    candidates = [lbl.lower() for lbl in catalog.labels(item_key)]
    try:
        for child in menu.GetChildren():
            if child.ControlTypeName != "MenuItemControl":
                continue
            name = (child.Name or "").strip().lower()
            if name in candidates:
                try:
                    child.Click(simulateMove=False)
                except Exception:
                    _invoke_async(child)
                return True
    except Exception:
        pass

    try:
        menu.SendKeys("{Esc}")
    except Exception:
        pass
    return False


def _switch_preferences_tab(
    dlg: Any,
    section: str,
    *,
    catalog: LocaleCatalog,
) -> Any | None:
    """Activate the General, Display, or Advanced tab inside ``ElegooOptionsDialog``."""
    page_spec = {
        "general": ("pref_tab_general", SELECTORS.preferences_general_page_class, 0),
        "display": ("pref_tab_display", SELECTORS.preferences_display_page_class, 1),
        "advanced": ("pref_tab_advanced", SELECTORS.preferences_advanced_page_class, 2),
    }[section]
    tab_key, page_class, fallback_idx = page_spec

    existing_page = _find_child_by_class(dlg, page_class, max_depth=12)
    if existing_page is not None:
        return existing_page

    tab_btns = [
        c
        for c in _find_all_by_class(dlg, SELECTORS.push_button_class, max_depth=12)
        if (c.ControlTypeName or "") == "CheckBoxControl"
    ]
    target_btn: Any | None = None
    for btn in tab_btns:
        try:
            for ch in btn.GetChildren():
                if catalog.matches((ch.Name or "").strip(), tab_key, ignore_case=True):
                    target_btn = btn
                    break
        except Exception:
            continue
        if target_btn is not None:
            break
    if target_btn is None and len(tab_btns) > fallback_idx:
        target_btn = tab_btns[fallback_idx]

    if target_btn is not None:
        try:
            if int(target_btn.GetTogglePattern().ToggleState) == 0:
                target_btn.GetTogglePattern().Toggle()
        except Exception:
            try:
                target_btn.GetInvokePattern().Invoke()
            except Exception:
                try:
                    target_btn.Click(simulateMove=False)
                except Exception:
                    pass

    deadline = time.time() + 2.5
    while time.time() < deadline:
        page = _find_child_by_class(dlg, page_class, max_depth=12)
        if page is not None:
            return page
        time.sleep(0.15)
    return None


def _close_modal_dialog(dlg: Any, main_ctrl: Any, pid: int, *, dialog_class: str) -> None:
    """Close an open Preferences or Resin Calibration dialog cleanly."""
    try:
        close_btn = dlg.ButtonControl(searchDepth=10, ClassName="QPushButton")
        if close_btn.Exists(0.3, 0):
            try:
                close_btn.Click(simulateMove=False)
            except Exception:
                _invoke_async(close_btn)
            deadline = time.time() + 2.0
            while time.time() < deadline:
                if _find_top_level_or_child_dialog(main_ctrl, pid, class_name=dialog_class) is None:
                    return
                time.sleep(0.15)
    except Exception:
        pass
    try:
        dlg.SendKeys("{Esc}")
        time.sleep(0.25)
    except Exception:
        pass


def manage_preferences(
    config: AppConfig,
    *,
    section: str = "all",
    updates: Mapping[str, Any] | None = None,
    save: bool = True,
    close_dialog: bool = True,
) -> dict[str, Any]:
    """Read and optionally update ELEGOO SatelLite Preferences (General, Display, Advanced).

    Opens SatelLite's ``Preference`` dialog (``OptionsDialogBase``) from the top-left
    application menu (or attaches if already open), reads the requested section(s),
    applies any provided ``updates``, and clicks ``Save`` or ``Cancel`` before returning.

    Args:
        config: Application configuration.
        section: Section to read: ``"all"``, ``"general"``, ``"display"``, or ``"advanced"``.
        updates: Optional flat mapping of preference keys to new values (e.g.
            ``{"theme": "Dark", "projection_mode": "Perspective", "backup_slice_files": True}``).
        save: Click ``Save`` when ``updates`` were applied (``False`` leaves changes unsaved).
        close_dialog: Close the Preferences dialog via ``Cancel`` when not saving.

    Returns:
        Result dictionary with ``saved``, ``applied_keys``, ``unknown_keys``,
        ``supported_keys``, and ``preferences`` grouped by section.
    """
    norm_section = section.strip().lower()
    if norm_section not in ("all", "general", "display", "advanced"):
        return {
            "ok": False,
            "error": f"Invalid section '{section}'. Must be one of ('all', 'general', 'display', 'advanced').",
        }

    ctrl, meta = find_main_window()
    if ctrl is None or meta is None:
        return {"ok": False, "running": False, "error": "ELEGOO SatelLite is not running."}
    ensure_restored(meta["hwnd"])
    pid = meta["pid"]
    catalog = resolve_active_catalog(config, main_ctrl=ctrl)

    dlg = _find_top_level_or_child_dialog(
        ctrl,
        pid,
        class_name=SELECTORS.preferences_dialog_class,
        automation_id=SELECTORS.preferences_dialog_id,
    )
    if dlg is None:
        dialogs = inspect_open_dialogs(ctrl, pid)
        if dialogs:
            return {
                "ok": False,
                "error": "A blocking modal dialog is currently open in ELEGOO SatelLite.",
                "dialogs": dialogs,
            }
        if not _open_app_menu_action(ctrl, pid, "menu_preference", catalog=catalog):
            return {
                "ok": False,
                "error": "Could not open the top-left application menu to launch Preferences.",
            }
        deadline = time.time() + 4.0
        while time.time() < deadline:
            dlg = _find_top_level_or_child_dialog(
                ctrl,
                pid,
                class_name=SELECTORS.preferences_dialog_class,
                automation_id=SELECTORS.preferences_dialog_id,
            )
            if dlg is not None:
                break
            time.sleep(0.2)
    if dlg is None:
        return {"ok": False, "error": "Preferences dialog (OptionsDialogBase) did not open."}

    norm_updates: dict[str, Any] = {}
    unknown_keys: list[str] = []
    if updates:
        valid_set = set(ALL_PREFERENCE_KEYS)
        for raw_k, raw_v in updates.items():
            k = raw_k.strip().lower()
            if k in valid_set:
                norm_updates[k] = raw_v
            else:
                unknown_keys.append(raw_k)

    # Determine which sections to visit
    if norm_section == "all":
        sections_to_visit = ["general", "display", "advanced"]
    else:
        sections_to_visit = [norm_section]
        if any(k in PREFERENCE_GENERAL_KEYS for k in norm_updates) and "general" not in sections_to_visit:
            sections_to_visit.append("general")
        if any(k in PREFERENCE_DISPLAY_KEYS for k in norm_updates) and "display" not in sections_to_visit:
            sections_to_visit.append("display")
        if any(k in PREFERENCE_ADVANCED_KEYS for k in norm_updates) and "advanced" not in sections_to_visit:
            sections_to_visit.append("advanced")

    applied_keys: list[str] = []
    preferences: dict[str, dict[str, Any]] = {}

    for sec in sections_to_visit:
        page = _switch_preferences_tab(dlg, sec, catalog=catalog)
        if page is None:
            continue

        if sec == "general" and norm_updates:
            combos = _find_all_by_class(page, SELECTORS.combo_box_class, max_depth=10)
            radios = _find_all_by_class(page, "QRadioButton", max_depth=10)
            checkboxes = _find_all_by_class(page, "QCheckBox", max_depth=10)
            spinners = _find_all_by_class(page, "VoxQuantitySpinBox", max_depth=10)

            if "language" in norm_updates and len(combos) >= 1:
                desired_lang = resolve_language_display_name(str(norm_updates["language"]))
                chosen_lang = _select_virtualized_combo_item(combos[0], desired_lang)
                if chosen_lang is not None:
                    applied_keys.append("language")
                    # SatelLite re-translates OptionsDialogBase immediately on language change!
                    new_cat = load_catalog_for_language(chosen_lang, config.satellite_install_dir)
                    if new_cat is not None:
                        catalog = new_cat
                    time.sleep(0.25)
            if "region" in norm_updates and len(combos) >= 2:
                if _select_combo_item(combos[1], str(norm_updates["region"])) is not None:
                    applied_keys.append("region")
            if "theme" in norm_updates and len(radios) >= 2:
                t_val = str(norm_updates["theme"]).strip().lower()
                if t_val == "dark" and _select_radio_ctrl(radios[0]):
                    applied_keys.append("theme")
                elif t_val == "light" and _select_radio_ctrl(radios[1]):
                    applied_keys.append("theme")
            if "unit" in norm_updates and len(radios) >= 4:
                u_val = str(norm_updates["unit"]).strip().lower()
                if u_val == "mm" and _select_radio_ctrl(radios[2]):
                    applied_keys.append("unit")
                elif u_val in ("inch", "inches") and _select_radio_ctrl(radios[3]):
                    applied_keys.append("unit")
            if "auto_convert_mm_to_inches" in norm_updates and len(checkboxes) >= 1:
                if _set_checkbox(checkboxes[0], bool(norm_updates["auto_convert_mm_to_inches"])):
                    applied_keys.append("auto_convert_mm_to_inches")
            if "auto_convert_mm_to_inches_max" in norm_updates and len(spinners) >= 1:
                if _set_edit_or_spinner(spinners[0], float(norm_updates["auto_convert_mm_to_inches_max"]), decimals=3):
                    applied_keys.append("auto_convert_mm_to_inches_max")
            if "auto_convert_inches_to_mm" in norm_updates and len(checkboxes) >= 2:
                if _set_checkbox(checkboxes[1], bool(norm_updates["auto_convert_inches_to_mm"])):
                    applied_keys.append("auto_convert_inches_to_mm")
            if "auto_convert_inches_to_mm_max" in norm_updates and len(spinners) >= 2:
                if _set_edit_or_spinner(spinners[1], float(norm_updates["auto_convert_inches_to_mm_max"]), decimals=3):
                    applied_keys.append("auto_convert_inches_to_mm_max")

        elif sec == "display" and norm_updates:
            radios = _find_all_by_class(page, "QRadioButton", max_depth=10)
            spinners = _find_all_by_class(page, "VoxQuantitySpinBox", max_depth=10)

            if "projection_mode" in norm_updates and len(radios) >= 2:
                p_val = str(norm_updates["projection_mode"]).strip().lower()
                if p_val == "orthographic" and _select_radio_ctrl(radios[0]):
                    applied_keys.append("projection_mode")
                elif p_val == "perspective" and _select_radio_ctrl(radios[1]):
                    applied_keys.append("projection_mode")
            if "build_plate_mesh_x_mm" in norm_updates and len(spinners) >= 1:
                if _set_edit_or_spinner(spinners[0], float(norm_updates["build_plate_mesh_x_mm"]), decimals=3):
                    applied_keys.append("build_plate_mesh_x_mm")
            if "build_plate_mesh_y_mm" in norm_updates and len(spinners) >= 2:
                if _set_edit_or_spinner(spinners[1], float(norm_updates["build_plate_mesh_y_mm"]), decimals=3):
                    applied_keys.append("build_plate_mesh_y_mm")

        elif sec == "advanced" and norm_updates:
            radios = _find_all_by_class(page, "QRadioButton", max_depth=10)
            for pair_idx, field_name in enumerate(PREFERENCE_ADVANCED_KEYS):
                if field_name not in norm_updates:
                    continue
                if len(radios) >= (pair_idx + 1) * 2:
                    desired_on = bool(norm_updates[field_name])
                    target_radio = radios[pair_idx * 2] if desired_on else radios[pair_idx * 2 + 1]
                    if _select_radio_ctrl(target_radio):
                        applied_keys.append(field_name)

        time.sleep(0.15)
        page_tree = serialize_uia_subtree(dlg, max_depth=12, max_nodes=600)
        if page_tree is not None:
            parsed_page = parse_preferences_page_tree(page_tree, catalog=catalog)
            preferences[sec] = parsed_page.get("values", {})

    saved = False
    if norm_updates and save and applied_keys:
        save_btn, _ = _find_button_any(dlg, catalog.labels("pref_btn_save"), search_depth=10)
        if save_btn is None:
            # Structural fallback: bottom-right ElegooPushButton inside OptionsDialogBase is Save
            footer_btns = [
                b
                for b in _find_all_by_class(dlg, SELECTORS.push_button_class, max_depth=10)
                if (b.ControlTypeName or "") == "ButtonControl"
            ]
            if footer_btns:
                save_btn = footer_btns[-1]
        if save_btn is not None:
            try:
                save_btn.Click(simulateMove=False)
            except Exception:
                _invoke_async(save_btn)
            deadline = time.time() + 4.0
            while time.time() < deadline:
                if (
                    _find_top_level_or_child_dialog(
                        ctrl,
                        pid,
                        class_name=SELECTORS.preferences_dialog_class,
                        automation_id=SELECTORS.preferences_dialog_id,
                    )
                    is None
                ):
                    break
                time.sleep(0.15)
            saved = True
    elif close_dialog:
        cancel_btn, _ = _find_button_any(dlg, catalog.labels("pref_btn_cancel"), search_depth=10)
        if cancel_btn is not None:
            try:
                cancel_btn.Click(simulateMove=False)
            except Exception:
                _invoke_async(cancel_btn)
            time.sleep(0.3)
        else:
            _close_modal_dialog(dlg, ctrl, pid, dialog_class=SELECTORS.preferences_dialog_class)

    return {
        "ok": True,
        "saved": saved,
        "applied_keys": applied_keys,
        "unknown_keys": unknown_keys,
        "supported_keys": sorted(ALL_PREFERENCE_KEYS),
        "preferences": preferences,
        "dialogs": inspect_open_dialogs(ctrl, pid),
    }


def configure_resin_calibration(
    config: AppConfig,
    *,
    printer: str = "",
    resin: str = "",
    optimal_exposure_s: float | None = None,
    time_step_s: float | None = None,
    model_source: str = "",
    default_model: str = "",
    area_count: int | None = None,
    slice_model: bool = False,
    close_dialog: bool = True,
    timeout_s: float = 180.0,
) -> dict[str, Any]:
    """Read, configure, and optionally slice SatelLite's multi-area Resin Calibration test.

    Opens ``Resin calibration`` (``VoxStart::ResinCalibrationDialog``) from the top-left
    application menu (or attaches if already open), reads supported printers/resins/areas,
    updates any requested exposure/model/area fields, and optionally clicks
    ``Slice calibration model``.

    Args:
        config: Application configuration.
        printer: Optional printer name to select in ``Select printer``.
        resin: Optional resin name to select in ``Select resin``.
        optimal_exposure_s: Optional ``Optimal exposure time`` in seconds (``1.0..999.0``).
        time_step_s: Optional ``Time step`` in seconds (``0.1..2.0``).
        model_source: Optional model source radio: ``"default"`` or ``"object_list"``.
        default_model: Optional default test model filename (when the dropdown is enabled).
        area_count: Optional ``Number of areas`` dropdown value (e.g. ``4``).
        slice_model: Click ``Slice calibration model`` and wait for slicing/Preview.
        close_dialog: Close the dialog afterwards when ``slice_model=False``.
        timeout_s: Maximum seconds to wait when ``slice_model=True``.

    Returns:
        Result dictionary with ``applied_fields``, ``sliced``, parsed ``calibration``
        configuration, and post-slice ``telemetry`` / ``dialogs`` when applicable.
    """
    ctrl, meta = find_main_window()
    if ctrl is None or meta is None:
        return {"ok": False, "running": False, "error": "ELEGOO SatelLite is not running."}
    ensure_restored(meta["hwnd"])
    pid = meta["pid"]
    catalog = resolve_active_catalog(config, main_ctrl=ctrl)

    dlg = _find_top_level_or_child_dialog(
        ctrl,
        pid,
        class_name=SELECTORS.resin_calibration_dialog_class,
        automation_id=SELECTORS.resin_calibration_dialog_id,
    )
    if dlg is None:
        dialogs = inspect_open_dialogs(ctrl, pid)
        if dialogs:
            return {
                "ok": False,
                "error": "A blocking modal dialog is currently open in ELEGOO SatelLite.",
                "dialogs": dialogs,
            }
        if not _open_app_menu_action(ctrl, pid, "menu_resin_calibration", catalog=catalog):
            return {
                "ok": False,
                "error": "Could not open the top-left application menu to launch Resin calibration.",
            }
        deadline = time.time() + 4.0
        while time.time() < deadline:
            dlg = _find_top_level_or_child_dialog(
                ctrl,
                pid,
                class_name=SELECTORS.resin_calibration_dialog_class,
                automation_id=SELECTORS.resin_calibration_dialog_id,
            )
            if dlg is not None:
                break
            open_modals = inspect_open_dialogs(ctrl, pid)
            if any(d.get("kind") == "message_box" for d in open_modals):
                return {
                    "ok": False,
                    "error": "A confirmation dialog appeared before Resin Calibration opened.",
                    "dialogs": open_modals,
                }
            time.sleep(0.2)
    if dlg is None:
        return {
            "ok": False,
            "error": "Resin calibration dialog (VoxStart::ResinCalibrationDialog) did not open.",
        }

    applied_fields: list[str] = []
    combos = _find_all_by_class(dlg, SELECTORS.combo_box_class, max_depth=12)
    spinners = _find_all_by_class(dlg, "VoxQuantitySpinBox", max_depth=12)
    radios = _find_all_by_class(dlg, "QRadioButton", max_depth=12)

    if printer.strip() and len(combos) >= 1:
        chosen = _select_combo_item(combos[0], printer)
        if chosen is None:
            return {
                "ok": False,
                "error": f"Printer '{printer}' not available in Resin Calibration.",
                "available_printers": _get_live_combo_items(combos[0]),
            }
        applied_fields.append("printer")
        time.sleep(0.25)

    if resin.strip() and len(combos) >= 2:
        chosen = _select_combo_item(combos[1], resin)
        if chosen is None:
            return {
                "ok": False,
                "error": f"Resin '{resin}' not available in Resin Calibration.",
                "available_resins": [
                    x
                    for x in _get_live_combo_items(combos[1])
                    if not catalog.matches(x, "calib_select_more", ignore_case=True)
                ],
            }
        applied_fields.append("resin")
        time.sleep(0.2)

    if optimal_exposure_s is not None and len(spinners) >= 1:
        if _set_edit_or_spinner(spinners[0], float(optimal_exposure_s), decimals=2):
            applied_fields.append("optimal_exposure_s")

    if time_step_s is not None and len(spinners) >= 2:
        if _set_edit_or_spinner(spinners[1], float(time_step_s), decimals=2):
            applied_fields.append("time_step_s")

    if model_source.strip():
        src_norm = model_source.strip().lower()
        if src_norm == "default" and len(radios) >= 1:
            if _select_radio_ctrl(radios[0]):
                applied_fields.append("model_source")
        elif src_norm == "object_list" and len(radios) >= 2:
            if not radios[1].IsEnabled:
                return {
                    "ok": False,
                    "error": "'Import the model from the object list' is disabled because no models are loaded on the build plate.",
                }
            if _select_radio_ctrl(radios[1]):
                applied_fields.append("model_source")
        else:
            return {
                "ok": False,
                "error": f"Invalid model_source '{model_source}'. Must be 'default' or 'object_list'.",
            }

    if default_model.strip() and len(combos) >= 3 and combos[2].IsEnabled:
        if _select_combo_item(combos[2], default_model) is not None:
            applied_fields.append("default_model")

    if area_count is not None and len(combos) >= 4:
        chosen = _select_combo_item(combos[3], str(int(area_count)))
        if chosen is None:
            return {
                "ok": False,
                "error": f"Area count '{area_count}' not available in Resin Calibration.",
                "available_area_counts": _get_live_combo_items(combos[3]),
            }
        applied_fields.append("area_count")

    time.sleep(0.15)
    tree = serialize_uia_subtree(dlg, max_depth=14, max_nodes=600)
    parsed = parse_resin_calibration_tree(tree, catalog=catalog) if tree is not None else {}

    sliced = False
    if slice_model:
        slice_btn, _ = _find_button_any(dlg, catalog.labels("calib_slice_btn"), search_depth=12)
        if slice_btn is None:
            return {
                "ok": False,
                "error": "'Slice calibration model' button not found in Resin Calibration dialog.",
                "calibration": parsed,
            }
        _invoke_async(slice_btn)
        deadline = time.time() + timeout_s
        time.sleep(0.8)
        while time.time() < deadline:
            open_modals = inspect_open_dialogs(ctrl, pid)
            if any(d.get("kind") == "message_box" for d in open_modals):
                return {
                    "ok": False,
                    "error": "A confirmation dialog appeared while starting Resin Calibration slice.",
                    "dialogs": open_modals,
                    "calibration": parsed,
                }
            if not open_modals:
                state_now = read_live_plate_state(config)
                if state_now.get("active_tab") == "Preview":
                    sliced = True
                    return {
                        "ok": True,
                        "sliced": True,
                        "applied_fields": applied_fields,
                        "calibration": parsed,
                        "active_tab": state_now.get("active_tab"),
                        "telemetry": state_now.get("telemetry"),
                        "dialogs": [],
                    }
            time.sleep(0.5)
        return {
            "ok": False,
            "error": f"Timed out after {timeout_s}s waiting for Resin Calibration slicing to finish.",
            "calibration": parsed,
            "dialogs": inspect_open_dialogs(ctrl, pid),
        }

    if close_dialog:
        _close_modal_dialog(dlg, ctrl, pid, dialog_class=SELECTORS.resin_calibration_dialog_class)

    return {
        "ok": True,
        "sliced": sliced,
        "applied_fields": applied_fields,
        "calibration": parsed,
        "dialogs": inspect_open_dialogs(ctrl, pid),
    }


__all__ = [
    "ALL_PREFERENCE_KEYS",
    "PREFERENCE_ADVANCED_KEYS",
    "PREFERENCE_DISPLAY_KEYS",
    "PREFERENCE_GENERAL_KEYS",
    "SLICE_PARAM_AID_MAP",
    "SLICE_PARAM_LABEL_MAP",
    "boolean_parts",
    "configure_holes_tool",
    "configure_label_tool",
    "configure_resin_calibration",
    "cut_part",
    "duplicate_part_array",
    "hollow_part",
    "manage_preferences",
    "manage_slice_settings",
    "manage_support_settings",
    "measure_parts",
    "merge_or_split_parts",
    "read_device_details",
    "repair_part_mesh",
    "run_collision_check",
    "transform_part",
]
