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
    _find_by_id_suffix,
    _find_child_by_class,
    _get_live_combo_items,
    _invoke_async,
    _list_part_tree_items,
    _match_tree_item,
    _prepare_for_dock_action,
    _require_ready_window,
    _select_combo_item,
    _switch_ribbon_tab,
    _wait_for_child_panel,
    _wait_until_no_blocking_modals,
    _walk_descendants,
)
from elegoo_satellite_mcp.uia.selectors import SELECTORS
from elegoo_satellite_mcp.uia.state import (
    parse_collision_check_tree,
    parse_device_detail_tree,
    parse_measure_tree,
    parse_repair_report_tree,
    parse_slice_settings_tree,
    parse_support_advanced_tree,
    read_live_plate_state,
    serialize_uia_subtree,
)
from elegoo_satellite_mcp.uia.window import find_main_window, inspect_open_dialogs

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


def _select_radio_by_name(panel: Any, label: str) -> bool:
    """Select a ``RadioButtonControl`` by exact display name inside ``panel``."""
    radio = panel.RadioButtonControl(searchDepth=14, Name=label)
    if not radio.Exists(0.35, 0):
        return False
    try:
        radio.GetSelectionItemPattern().Select()
        return True
    except Exception:
        try:
            radio.GetInvokePattern().Invoke()
            return True
        except Exception:
            return False


def _select_target_part(ctrl: Any, part_name: str) -> tuple[str | None, dict[str, Any] | None]:
    """Select a loaded part in ``PartListDock`` (defaults to first part when omitted)."""
    dock = ctrl.Control(searchDepth=5, AutomationId=SELECTORS.part_list_dock_id)
    tree = dock.TreeControl(searchDepth=10)
    part_items = _list_part_tree_items(tree) if tree.Exists(1.0, 0) else []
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
            _select_combo_item(combos[0], hollow_type)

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
            _select_combo_item(combos[0], hole_form)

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
    tree = serialize_uia_subtree(panel, max_depth=16, max_nodes=800)
    report = parse_repair_report_tree(tree) if tree is not None else {}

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

    scope_label = "All Models" if models_scope.strip().lower() == "all" else "Selected Models"
    _select_radio_by_name(panel, scope_label)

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
        chk = panel.CheckBoxControl(searchDepth=14, Name="Remove Original Model")
        if chk.Exists(0.3, 0):
            _set_checkbox(chk, remove_original)

    if use_boundary is not None:
        chk = panel.CheckBoxControl(searchDepth=14, Name="Use plane boundary")
        if chk.Exists(0.3, 0):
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

    _click_toolbar_ratio(ctrl, SELECTORS.top_toolbar_id, act)
    msg_box = _wait_for_panel_by_class(ctrl, SELECTORS.message_box_class, timeout_s=4.0)
    clicked_button = ""
    if msg_box is not None:
        target_btn_name = "Yes" if retain_original else "No"
        btn = msg_box.ButtonControl(searchDepth=10, Name=target_btn_name)
        if btn.Exists(0.5, 0):
            _invoke_async(btn)
            clicked_button = target_btn_name
        else:
            ok_btn = msg_box.ButtonControl(searchDepth=10, Name="OK")
            if ok_btn.Exists(0.3, 0):
                _invoke_async(ok_btn)
                clicked_button = "OK"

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
        dir_label = "Outside" if direction.strip().lower() == "outside" else "Inside"
        _select_radio_by_name(panel, dir_label)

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

    if measure_type.strip():
        combo = _find_by_id_suffix(panel, SELECTORS.measure_type_combo_suffix)
        if combo is not None:
            _select_combo_item(combo, measure_type)
            time.sleep(0.2)

    if reset:
        rst_btn = _find_by_id_suffix(panel, SELECTORS.measure_reset_btn_suffix)
        if rst_btn is not None:
            rst_btn.GetInvokePattern().Invoke()
            time.sleep(0.2)

    tree = serialize_uia_subtree(panel, max_depth=16, max_nodes=400)
    reading = parse_measure_tree(tree) if tree is not None else {}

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
    ctrl, meta, err = _prepare_for_dock_action(exit_support=True, close_subpanels=True)
    if err:
        return err
    assert ctrl is not None and meta is not None

    dock = ctrl.Control(searchDepth=5, AutomationId=SELECTORS.part_list_dock_id)
    if not dock.Exists(1.0, 0):
        return {"ok": False, "error": "PartListDock not visible on Prepare tab."}

    # Activate the Collision Detection sub-tab inside WidgetModelCheck
    col_lbl = dock.TextControl(searchDepth=18, Name=SELECTORS.label_collision_detection)
    if col_lbl.Exists(0.5, 0):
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
            _select_combo_item(combo, detection_type)
            time.sleep(0.15)

    start_lbl = col_widget.TextControl(searchDepth=8, Name=SELECTORS.label_start_detection)
    if not start_lbl.Exists(0.5, 0):
        return {"ok": False, "error": "'Start Detection' button not found in Collision Detection panel."}
    start_btn = start_lbl.GetParentControl()
    if start_btn is None:
        return {"ok": False, "error": "'Start Detection' parent button unavailable."}

    _invoke_async(start_btn)
    _wait_until_no_blocking_modals(ctrl, meta["pid"], min_wait_s=1.0, timeout_s=45.0)

    if remove_collisions:
        rem_btn = col_widget.ButtonControl(searchDepth=8, Name=SELECTORS.label_remove_collision)
        if rem_btn.Exists(0.5, 0) and rem_btn.IsEnabled:
            _invoke_async(rem_btn)
            _wait_until_no_blocking_modals(ctrl, meta["pid"], min_wait_s=0.8, timeout_s=30.0)

    tree = serialize_uia_subtree(col_widget, max_depth=12, max_nodes=400)
    parsed = parse_collision_check_tree(tree) if tree is not None else {}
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
    "machine_name": ("Machine Name", "edit", -1),
    "notes": ("Notes", "edit", -1),
    "layer_height_mm": ("Layer Height", "spin", 3),
    "bottom_layer_count": ("Bottom Layer Count", "spin", 0),
    "transition_layers": ("Transition Layers", "spin", 0),
    "anti_aliasing_level": ("Anti-Aliasing Level", "combo", -1),
    "gray_level": ("Gray Level", "combo", -1),
    "image_blur_level": ("Image Blur Level", "combo", -1),
    "scale_factor_x": ("Scale Factor X", "spin", 4),
    "scale_factor_y": ("Scale Factor Y", "spin", 4),
    "scale_factor_z": ("Scale Factor Z", "spin", 4),
    "bottom_light_pwm": ("Bottom Light PWM", "spin", 0),
    "light_pwm": ("Light PWM", "spin", 0),
    "tolerance_compensation_mm": ("Tolerance Compensation", "spin", 3),
}


def _open_edit_printer_page(main_ctrl: Any) -> Any | None:
    """Ensure ``VoxStart::DeviceInfo_Central_ParamWidget`` is open via Prepare's ActionComboBox."""
    existing = _find_child_by_class(main_ctrl, SELECTORS.device_info_param_class, max_depth=14)
    if existing is not None:
        return existing

    _switch_ribbon_tab(main_ctrl, SELECTORS.tab_prepare)
    _exit_support_mode_if_active(main_ctrl)
    _close_all_non_blocking_panels(main_ctrl)

    dock = main_ctrl.Control(searchDepth=5, AutomationId=SELECTORS.part_list_dock_id)
    basic = _find_child_by_class(dock, SELECTORS.basic_info_class, max_depth=12)
    if basic is None:
        return None
    action_combo = _find_child_by_class(basic, SELECTORS.action_combo_class, max_depth=8)
    if action_combo is None:
        return None

    chosen = _select_combo_item(action_combo, "Edit Printer")
    if chosen is None:
        try:
            action_combo.Click(simulateMove=False)
            time.sleep(0.35)
            chosen = _select_combo_item(action_combo, "Edit Printer")
            if chosen is None:
                # Qt popup menus/lists may mount directly under main_ctrl
                for candidate in _walk_descendants(main_ctrl, max_depth=4):
                    if candidate.ControlTypeName in ("ListItemControl", "MenuItemControl"):
                        if (candidate.Name or "").strip().lower() == "edit printer":
                            try:
                                candidate.GetSelectionItemPattern().Select()
                            except Exception:
                                candidate.GetInvokePattern().Invoke()
                            chosen = "Edit Printer"
                            break
        except Exception:
            pass

    deadline = time.time() + 4.0
    while time.time() < deadline:
        time.sleep(0.3)
        page = _find_child_by_class(main_ctrl, SELECTORS.device_info_param_class, max_depth=14)
        if page is not None:
            return page

    # Fallback: switch to Start tab and activate the Device sidebar view
    _switch_ribbon_tab(main_ctrl, SELECTORS.tab_start)
    dev_btn = _find_by_id_suffix(main_ctrl, ".buttonSelectDevice", max_depth=12)
    if dev_btn is not None:
        try:
            _set_checkbox(dev_btn, True)
            time.sleep(0.5)
        except Exception:
            pass
    return _find_child_by_class(main_ctrl, SELECTORS.device_info_param_class, max_depth=14)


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
    _ = config
    ctrl, meta, err = _require_ready_window()
    if err:
        return err
    assert ctrl is not None and meta is not None

    page = _open_edit_printer_page(ctrl)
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
                lbl_text, kind, dec = SLICE_PARAM_LABEL_MAP[key]
                matched = False
                for idx, node in enumerate(descendants):
                    if node.ControlTypeName == "TextControl" and (node.Name or "").strip() == lbl_text:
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
    parsed = parse_slice_settings_tree(tree) if tree is not None else {}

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
        _switch_ribbon_tab(ctrl, SELECTORS.tab_prepare)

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
) -> tuple[Any | None, Any | None, dict[str, Any] | None]:
    """Ensure Support Mode and ``Elegoo::DialogSupportParamInTabPrepare`` are open."""
    adv_panel = _wait_for_panel_by_class(ctrl, SELECTORS.support_advanced_class, timeout_s=0.3)
    dock = ctrl.Control(searchDepth=5, AutomationId=SELECTORS.part_list_dock_id)
    sup_dock = _find_child_by_class(dock, SELECTORS.support_dock_class, max_depth=10) if dock.Exists(0.5, 0) else None
    if adv_panel is not None:
        return adv_panel, sup_dock, None

    _switch_ribbon_tab(ctrl, SELECTORS.tab_prepare)
    _close_all_non_blocking_panels(ctrl)
    dock = ctrl.Control(searchDepth=5, AutomationId=SELECTORS.part_list_dock_id)
    sup_dock = _find_child_by_class(dock, SELECTORS.support_dock_class, max_depth=10)

    if sup_dock is None:
        _, part_err = _select_target_part(ctrl, part_name)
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

    adv_btn = sup_dock.ButtonControl(searchDepth=10, Name=SELECTORS.label_advanced_mode)
    if not adv_btn.Exists(1.0, 0):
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

    Keys in ``updates`` can match either a top-level setting label (e.g.
    ``"Critical Angle"``, ``"Support Spacing"``, ``"Tip Width"``, ``"Z Lift Height"``,
    ``"Generate Internal Support for Shell"``) or a section-qualified label
    (e.g. ``"Baseboard.Enable Baseboard"``, ``"Baseboard.Baseboard Height"``,
    ``"Upper Contact Point.Model Penetration Depth"``, ``"Filter.Filter Short Supports"``).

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

    adv_panel, sup_dock, open_err = _ensure_support_advanced_open(ctrl, part_name=part_name)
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

        # Index every (section_lower, label_lower) -> (control, kind)
        indexed: list[tuple[str, str, Any, str]] = []
        current_section = ""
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
                        if ch_name in section_headers:
                            current_section = ch_name
                            break
                except Exception:
                    pass
                continue
            if cls != "VoxLabel" or not name or name == "Type":
                continue

            if not in_detail and name == "Generate Internal Support for Shell":
                if i > 0 and descendants[i - 1].ControlTypeName == "CheckBoxControl":
                    indexed.append(("", name.lower(), descendants[i - 1], "checkbox"))
                continue

            for cand in descendants[i + 1 : i + 6]:
                try:
                    cand_cls = cand.ClassName or ""
                    cand_type = cand.ControlTypeName or ""
                except Exception:
                    continue
                if cand_cls == "VoxLabel":
                    break
                if cand_type == "SpinnerControl":
                    indexed.append((current_section.lower() if in_detail else "", name.lower(), cand, "spinner"))
                    break
                if cand_type == "ComboBoxControl":
                    indexed.append((current_section.lower() if in_detail else "", name.lower(), cand, "combo"))
                    break
                if cand_type == "CheckBoxControl" and cand_cls != "ElegooPushButton":
                    indexed.append((current_section.lower() if in_detail else "", name.lower(), cand, "checkbox"))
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
                    if (not sec_needle or entry[0] == sec_needle)
                    and (entry[1] == lbl_needle or entry[1].startswith(lbl_needle))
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
                ok = _select_combo_item(target_ctrl, str(raw_val)) is not None
            elif kind == "spinner":
                val_num = int(raw_val) if isinstance(raw_val, int) and not isinstance(raw_val, bool) else float(raw_val)
                ok = _set_edit_or_spinner(target_ctrl, val_num, decimals=0 if isinstance(val_num, int) else 3)
            if ok:
                applied_keys.append(raw_key)
            else:
                unknown_keys.append(raw_key)

    time.sleep(0.2)
    tree = serialize_uia_subtree(adv_panel, max_depth=24, max_nodes=3000)
    parsed = parse_support_advanced_tree(tree) if tree is not None else {}

    confirmed = False
    if confirm and (updates or support_type.strip() or generate_after):
        confirm_btn = adv_panel.ButtonControl(searchDepth=14, Name=SELECTORS.label_support_confirm)
        if confirm_btn.Exists(0.5, 0):
            _invoke_async(confirm_btn)
            _wait_until_no_blocking_modals(ctrl, meta["pid"], min_wait_s=0.5, timeout_s=20.0)
            confirmed = True
    else:
        _close_all_non_blocking_panels(ctrl)

    generated = False
    if generate_after and sup_dock is not None:
        gen_btn = sup_dock.ButtonControl(searchDepth=10, Name=SELECTORS.label_generate_auto_support)
        if gen_btn.Exists(0.8, 0):
            _invoke_async(gen_btn)
            _wait_until_no_blocking_modals(ctrl, meta["pid"], min_wait_s=1.5, timeout_s=90.0)
            generated = True

    if exit_support_mode:
        _exit_support_mode_if_active(ctrl)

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


__all__ = [
    "SLICE_PARAM_AID_MAP",
    "SLICE_PARAM_LABEL_MAP",
    "boolean_parts",
    "configure_holes_tool",
    "configure_label_tool",
    "cut_part",
    "duplicate_part_array",
    "hollow_part",
    "manage_slice_settings",
    "manage_support_settings",
    "measure_parts",
    "merge_or_split_parts",
    "read_device_details",
    "repair_part_mesh",
    "run_collision_check",
    "transform_part",
]
