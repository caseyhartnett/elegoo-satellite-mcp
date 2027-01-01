"""Controlled Windows UIA macro actions for ELEGOO SatelLite."""

from __future__ import annotations

import threading
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Final

from elegoo_satellite_mcp.config import AppConfig
from elegoo_satellite_mcp.profiles.reader import list_local_devices
from elegoo_satellite_mcp.types import (
    CavityCheckType,
    ImportPlacement,
    NetworkDevice,
    PartAction,
    RemoteNetworkMode,
    RemotePrintMode,
    WindowMeta,
)
from elegoo_satellite_mcp.uia.i18n import (
    ENGLISH_CATALOG,
    LocaleCatalog,
    resolve_active_catalog,
)
from elegoo_satellite_mcp.uia.qm import strip_label_colon
from elegoo_satellite_mcp.uia.selectors import SELECTORS
from elegoo_satellite_mcp.uia.state import (
    _is_platform_tree_header,
    parse_remote_print_dialog_tree,
    read_live_plate_state,
    read_live_status,
    serialize_uia_subtree,
)
from elegoo_satellite_mcp.uia.window import (
    KNOWN_MODAL_CLASSES,
    NON_BLOCKING_PANEL_CLASSES,
    check_uipi_mismatch,
    ensure_restored,
    enumerate_satellite_hwnds,
    find_main_window,
    inspect_open_dialogs,
)

SUPPORTED_IMPORT_EXTENSIONS: Final[frozenset[str]] = frozenset(
    {".stl", ".3mf", ".obj", ".ply", ".stp", ".step", ".off", ".elesat", ".goo"}
)

PLACEMENT_RADIO_MAP: Final[dict[str, str]] = {
    "original": "Original",
    "auto": "Automatic",
    "bottom": "Automatic Bottom Placement",
    "bottom_center": "Bottom Placement & Centering",
}

PLACEMENT_KEY_MAP: Final[dict[str, str]] = {
    "original": "placement_original",
    "auto": "placement_auto",
    "bottom": "placement_bottom",
    "bottom_center": "placement_bottom_center",
}


def dismiss_modal_dialog(button_name: str = "") -> dict[str, Any]:
    """Dismiss an open SatelLite modal dialog (``VoxMessageBox``, ``DialogVDTComplete``, ``#32770``).

    Args:
        button_name: Optional button label to click (canonical English such as
            ``"No"``, ``"Yes"``, ``"OK"``, or a localized label in the active UI
            language). When empty, falls back to the dialog's close button or ``Escape``.

    Returns:
        Result dictionary indicating whether a modal was dismissed and which control
        was activated.
    """
    import uiautomation as auto  # type: ignore[import-untyped]

    ctrl, meta = find_main_window()
    if ctrl is None or meta is None:
        return {"ok": False, "running": False, "error": "ELEGOO SatelLite is not running."}

    pid = meta["pid"]
    dialogs = inspect_open_dialogs(ctrl, pid)
    if not dialogs:
        return {"ok": True, "dismissed": False, "message": "No open modal dialogs found."}

    catalog = resolve_active_catalog(main_ctrl=ctrl)
    btn_candidates = catalog.button_candidates(button_name) if button_name else ()

    # 1. Check top-level modal dialogs (#32770, VoxMessageBox, etc.)
    for hw in enumerate_satellite_hwnds():
        if hw["pid"] == pid and hw["class_name"] in KNOWN_MODAL_CLASSES:
            dlg = auto.ControlFromHandle(hw["hwnd"])
            if dlg is not None:
                if btn_candidates:
                    btn, matched_lbl = _find_button_any(dlg, btn_candidates, search_depth=6)
                    if btn is not None:
                        btn.GetInvokePattern().Invoke()
                        time.sleep(0.4)
                        return {"ok": True, "dismissed": True, "dialog": hw["title"], "clicked": matched_lbl}
                dlg.SendKeys("{Esc}")
                time.sleep(0.4)
                return {"ok": True, "dismissed": True, "dialog": hw["title"], "clicked": "Escape"}

    # 2. Check Qt child WindowControls (VoxMessageBox, DialogVDTComplete, CustomInfoDialog)
    for child in ctrl.GetChildren():
        cls = child.ClassName or ""
        if cls == "MainWindowFrame" or cls in NON_BLOCKING_PANEL_CLASSES:
            continue
        if child.ControlTypeName == "WindowControl":
            if btn_candidates:
                target_btn, matched_lbl = _find_button_any(child, btn_candidates, search_depth=10)
                if target_btn is not None:
                    target_btn.GetInvokePattern().Invoke()
                    time.sleep(0.4)
                    return {"ok": True, "dismissed": True, "dialog": cls, "clicked": matched_lbl}
            # Try explicit CloseBtn (e.g., VoxNetManager::ManageDeviceDialog) before generic QPushButton
            explicit_close = _find_by_id_suffix(child, SELECTORS.remote_print_close_btn_suffix, max_depth=10)
            if explicit_close is not None:
                explicit_close.GetInvokePattern().Invoke()
                time.sleep(0.4)
                return {"ok": True, "dismissed": True, "dialog": cls, "clicked": "CloseBtn"}
            # Try titlebar close QPushButton first (e.g. DialogVDTComplete)
            close_btn = child.ButtonControl(searchDepth=7, ClassName="QPushButton")
            if close_btn.Exists(0.3, 0):
                close_btn.GetInvokePattern().Invoke()
                time.sleep(0.4)
                return {"ok": True, "dismissed": True, "dialog": cls, "clicked": "QPushButton(Close)"}
            child.SendKeys("{Esc}")
            time.sleep(0.4)
            return {"ok": True, "dismissed": True, "dialog": cls, "clicked": "Escape"}

    return {"ok": False, "error": "Unable to dismiss open modal dialog.", "dialogs": dialogs}


def select_printer_profile(config: AppConfig, printer_name: str) -> dict[str, Any]:
    """Switch the active printer profile in ``BasicInfoDockWidget``.

    Args:
        config: Application configuration used to refresh plate state after selection.
        printer_name: Exact or substring name of a printer profile present in the dropdown.

    Returns:
        Result dictionary containing the selected ``printer``, ``build_plate_mm``,
        and updated ``layer_thickness_um``.
    """
    ctrl, _meta, err = _prepare_for_dock_action(exit_support=True, close_subpanels=True, config=config)
    if err:
        return err
    return _select_basic_info_combo(
        config=config,
        main_ctrl=ctrl,
        combo_index=0,
        target_name=printer_name,
        field_label="printer",
    )


def select_resin_profile(config: AppConfig, resin_name: str) -> dict[str, Any]:
    """Switch the active resin profile in ``BasicInfoDockWidget``.

    Args:
        config: Application configuration used to refresh plate state after selection.
        resin_name: Exact or substring name of a resin profile present in the dropdown.

    Returns:
        Result dictionary containing the selected ``resin``, ``build_plate_mm``,
        and updated ``layer_thickness_um``.
    """
    ctrl, _meta, err = _prepare_for_dock_action(exit_support=True, close_subpanels=True, config=config)
    if err:
        return err
    return _select_basic_info_combo(
        config=config,
        main_ctrl=ctrl,
        combo_index=1,
        target_name=resin_name,
        field_label="resin",
    )


def import_model_file(
    config: AppConfig,
    file_path: str,
    *,
    placement: ImportPlacement | str = "auto",
    check_quality: bool = False,
) -> dict[str, Any]:
    """Import a 3D model or project (``.stl``, ``.3mf``, ``.obj``, ``.step``, ``.elesat``) onto the plate.

    Args:
        config: Application configuration used to read before/after plate state.
        file_path: Local path to the model or project file to import.
        placement: Placement radio mode (``"auto"``, ``"bottom"``, ``"bottom_center"``,
            or ``"original"``).
        check_quality: When ``True``, enables SatelLite's ``Check Model Quality``
            checkbox inside the File Open dialog.

    Returns:
        Result dictionary containing imported file path, ``parts_before``,
        ``parts_after``, ``added_parts``, and updated ``telemetry``.
    """
    resolved = Path(file_path).expanduser().resolve()
    if not resolved.is_file():
        return {"ok": False, "error": f"Model file does not exist: {resolved}"}
    if resolved.suffix.lower() not in SUPPORTED_IMPORT_EXTENSIONS:
        return {
            "ok": False,
            "error": f"Unsupported file extension '{resolved.suffix}'. Supported: {sorted(SUPPORTED_IMPORT_EXTENSIONS)}",
        }

    ctrl, meta, err = _prepare_for_dock_action(exit_support=True, close_subpanels=True, config=config)
    if err:
        return err
    assert ctrl is not None and meta is not None
    pid = meta["pid"]
    catalog = resolve_active_catalog(config, main_ctrl=ctrl)

    before_state = read_live_plate_state(config)
    parts_before = list(before_state.get("parts", {}).get("on_platform", []))

    ctrl.SetActive()
    ctrl.SetFocus()
    time.sleep(0.25)
    ctrl.SendKeys("{Ctrl}o")

    dlg = _wait_for_win32_file_dialog(pid, timeout_s=6.0)
    if dlg is None:
        # Fallback: click top Import button on left prepareFuncWidget
        _click_toolbar_ratio(ctrl, SELECTORS.left_toolbar_id, "import")
        dlg = _wait_for_win32_file_dialog(pid, timeout_s=6.0)
    if dlg is None:
        return {"ok": False, "error": "SatelLite File Open dialog (#32770) did not appear."}

    # Configure SatelLite's custom import placement options inside #32770 if present
    placement_key = PLACEMENT_KEY_MAP.get(placement.strip().lower())
    if placement_key:
        _select_radio_any(dlg, catalog.labels(placement_key), search_depth=10)

    if check_quality:
        chk = _find_checkbox_any(dlg, catalog.labels("import_check_quality"), search_depth=10)
        if chk is not None:
            try:
                if int(chk.GetTogglePattern().ToggleState) == 0:
                    chk.GetTogglePattern().Toggle()
            except Exception:
                pass

    submit_res = _fill_and_submit_file_dialog(dlg, str(resolved), is_save=False)
    if not submit_res.get("ok"):
        return submit_res

    # Poll up to 25s for file dialog to close and part count to increase
    deadline = time.time() + 25.0
    after_state: dict[str, Any] = {}
    while time.time() < deadline:
        time.sleep(0.6)
        if _wait_for_win32_file_dialog(pid, timeout_s=0.1) is not None:
            continue
        open_modals = inspect_open_dialogs(ctrl, pid)
        if open_modals:
            return {
                "ok": False,
                "error": "A modal dialog appeared during model import.",
                "dialogs": open_modals,
            }
        after_state = read_live_plate_state(config)
        parts_now = after_state.get("parts", {}).get("on_platform", [])
        if len(parts_now) > len(parts_before) or resolved.suffix.lower() in (".elesat", ".goo"):
            break

    parts_after = list(after_state.get("parts", {}).get("on_platform", []))
    added = [p for p in parts_after if p not in parts_before] or parts_after[len(parts_before) :]
    return {
        "ok": True,
        "imported_file": str(resolved),
        "placement": placement,
        "parts_before": parts_before,
        "parts_after": parts_after,
        "added_parts": added,
        "telemetry": after_state.get("telemetry"),
    }


def manage_plate_parts(
    config: AppConfig,
    action: PartAction | str,
    *,
    part_name: str = "",
    new_name: str = "",
) -> dict[str, Any]:
    """Select, delete, duplicate, rename, or clear parts in the Part List tree.

    Args:
        config: Application configuration used to refresh plate state.
        action: Operation to execute: ``"select"``, ``"delete"``, ``"duplicate"``,
            ``"rename"``, or ``"clear_all"``.
        part_name: Exact or substring part name to target (defaults to the first part
            when omitted).
        new_name: Replacement name required when ``action="rename"``.

    Returns:
        Result dictionary with ``ok``, executed ``action``, and updated ``parts_after``.
    """
    act = action.strip().lower()
    valid_actions = ("select", "delete", "clear_all", "duplicate", "rename")
    if act not in valid_actions:
        return {"ok": False, "error": f"Invalid action '{action}'. Must be one of {valid_actions}."}

    ctrl, meta, err = _prepare_for_dock_action(exit_support=True, close_subpanels=True, config=config)
    if err:
        return err
    assert ctrl is not None and meta is not None
    catalog = resolve_active_catalog(config, main_ctrl=ctrl)

    dock = ctrl.Control(searchDepth=5, AutomationId=SELECTORS.part_list_dock_id)
    tree = dock.TreeControl(searchDepth=10)
    if not tree.Exists(1.0, 0):
        return {"ok": False, "error": "Part List tree view not found on Prepare tab."}

    part_items = _list_part_tree_items(tree, catalog=catalog)
    if not part_items:
        return {"ok": True, "action": act, "message": "Plate already has 0 parts.", "parts_after": []}

    if act == "clear_all":
        # Delete parts one-by-one via context menu or Delete key until empty
        removed: list[str] = []
        for _ in range(len(part_items) + 2):
            current = _list_part_tree_items(tree, catalog=catalog)
            if not current:
                break
            item_name, item_ctrl = current[0]
            _delete_single_tree_item(ctrl, item_ctrl, catalog=catalog)
            removed.append(item_name)
            time.sleep(0.35)
        after = read_live_plate_state(config)
        return {
            "ok": True,
            "action": "clear_all",
            "removed_parts": removed,
            "parts_after": after.get("parts"),
        }

    # Match target part (defaults to first part if single part loaded and part_name omitted)
    matched = _match_tree_item(part_items, part_name)
    if matched is None:
        return {
            "ok": False,
            "error": f"Part '{part_name}' not found on plate.",
            "available_parts": [name for name, _ in part_items],
        }
    matched_name, matched_ctrl = matched

    matched_ctrl.Click(simulateMove=False)
    time.sleep(0.3)

    if act == "select":
        return {"ok": True, "action": "select", "selected_part": matched_name}

    if act == "delete":
        _delete_single_tree_item(ctrl, matched_ctrl, catalog=catalog)
        time.sleep(0.4)
        after = read_live_plate_state(config)
        return {
            "ok": True,
            "action": "delete",
            "deleted_part": matched_name,
            "parts_after": after.get("parts"),
        }

    if act == "duplicate":
        _invoke_part_context_action(ctrl, matched_ctrl, catalog.labels("ctx_copy"))
        time.sleep(0.6)
        after = read_live_plate_state(config)
        return {
            "ok": True,
            "action": "duplicate",
            "source_part": matched_name,
            "parts_after": after.get("parts"),
        }

    if act == "rename":
        if not new_name.strip():
            return {"ok": False, "error": "new_name is required when action='rename'."}
        if not _invoke_part_context_action(ctrl, matched_ctrl, catalog.labels("ctx_rename")):
            return {"ok": False, "error": "Failed to invoke Rename on part context menu."}
        time.sleep(0.25)
        ctrl.SendKeys(new_name.strip() + "{Enter}")
        time.sleep(0.35)
        after = read_live_plate_state(config)
        return {
            "ok": True,
            "action": "rename",
            "old_name": matched_name,
            "new_name": new_name.strip(),
            "parts_after": after.get("parts"),
        }

    return {"ok": False, "error": f"Unhandled action: {act}"}


def orient_and_arrange_parts(
    config: AppConfig,
    *,
    part_name: str = "",
    auto_orient: bool = True,
    arrange: bool = True,
    part_interval_mm: float | None = None,
    border_distance_mm: float | None = None,
    reserved_z_mm: float | None = None,
    models_scope: str = "all",
    z_rotation_step: str = "",
    move_to_center: bool | None = None,
) -> dict[str, Any]:
    """Run SatelLite's Auto Bottom-Plane Orientation and/or 2D Nesting Arrange.

    Args:
        config: Application configuration used to refresh plate state.
        part_name: Optional part name to select before running orientation/nesting
            (defaults to the first loaded part when omitted).
        auto_orient: Run ``BottomPlane`` auto orientation before arranging.
        arrange: Run ``2DNesting`` plate layout arrangement.
        part_interval_mm: Optional spacing between adjacent parts in millimeters.
        border_distance_mm: Optional margin from the build plate edges in millimeters.
        reserved_z_mm: Optional reserved Z-axis distance in millimeters.
        models_scope: Arrange scope: ``"all"`` (All Models) or ``"selected"`` (Selected Models).
        z_rotation_step: Optional Z-axis rotation step dropdown value (e.g. ``"No rotation"``, ``"20°"``).
        move_to_center: Optional toggle for ``Move to center after nesting``.

    Returns:
        Result dictionary listing ``selected_part``, ``steps_executed``, updated
        ``parts``, and ``telemetry``.
    """
    ctrl, meta, err = _prepare_for_dock_action(exit_support=True, close_subpanels=True, config=config)
    if err:
        return err
    assert ctrl is not None and meta is not None
    catalog = resolve_active_catalog(config, main_ctrl=ctrl)

    dock = ctrl.Control(searchDepth=5, AutomationId=SELECTORS.part_list_dock_id)
    tree = dock.TreeControl(searchDepth=10)
    part_items = _list_part_tree_items(tree, catalog=catalog) if tree.Exists(1.0, 0) else []
    if not part_items:
        return {"ok": False, "error": "No parts loaded on build plate."}

    target = _match_tree_item(part_items, part_name)
    if target is None:
        return {
            "ok": False,
            "error": f"Part '{part_name}' not found.",
            "available_parts": [n for n, _ in part_items],
        }
    selected_name, selected_ctrl = target
    selected_ctrl.Click(simulateMove=False)
    time.sleep(0.35)

    steps_executed: list[str] = []

    if auto_orient:
        _click_toolbar_ratio(ctrl, SELECTORS.left_toolbar_id, "on_plate")
        bp_panel = _wait_for_child_panel(ctrl, SELECTORS.bottom_plane_panel_id, timeout_s=4.0)
        if bp_panel is None:
            return {"ok": False, "error": "BottomPlane orientation panel did not open."}

        auto_radio = _find_by_id_suffix(bp_panel, SELECTORS.bottom_plane_auto_radio_suffix)
        if auto_radio is not None:
            try:
                auto_radio.GetSelectionItemPattern().Select()
            except Exception:
                auto_radio.GetInvokePattern().Invoke()
            time.sleep(0.25)

        apply_btn = _find_by_id_suffix(bp_panel, SELECTORS.bottom_plane_apply_btn_suffix)
        if apply_btn is None:
            return {"ok": False, "error": "Apply button not found in BottomPlane panel."}
        _invoke_async(apply_btn)
        _wait_until_no_blocking_modals(ctrl, meta["pid"], min_wait_s=0.8, timeout_s=30.0)
        _close_subpanel_if_open(
            ctrl, SELECTORS.bottom_plane_panel_id, SELECTORS.bottom_plane_close_btn_suffix
        )
        steps_executed.append("auto_orient")

    if arrange:
        _click_toolbar_ratio(ctrl, SELECTORS.left_toolbar_id, "arrange")
        arr_panel = _wait_for_child_panel(ctrl, SELECTORS.arrange_panel_id, timeout_s=4.0)
        if arr_panel is None:
            return {"ok": False, "error": "Arrange (2DNesting) panel did not open."}

        scope_key = "scope_selected_models" if models_scope.strip().lower() == "selected" else "scope_all_models"
        _select_radio_any(arr_panel, catalog.labels(scope_key), search_depth=14)

        # Part interval, Border Distance, Reserved Z-axis Distance spinners (1st, 2nd, 3rd VoxLineEdit)
        line_edits = _find_all_by_class(arr_panel, "VoxLineEdit")
        if part_interval_mm is not None and len(line_edits) >= 1:
            try:
                line_edits[0].GetValuePattern().SetValue(f"{part_interval_mm:.3f}")
            except Exception:
                pass
        if border_distance_mm is not None and len(line_edits) >= 2:
            try:
                line_edits[1].GetValuePattern().SetValue(f"{border_distance_mm:.3f}")
            except Exception:
                pass
        if reserved_z_mm is not None and len(line_edits) >= 3:
            try:
                line_edits[2].GetValuePattern().SetValue(f"{reserved_z_mm:.3f}")
            except Exception:
                pass

        if z_rotation_step.strip():
            combos = _find_all_by_class(arr_panel, SELECTORS.combo_box_class)
            if combos:
                rot_candidates = (
                    catalog.labels("arrange_no_rotation")
                    if z_rotation_step.strip().lower() == "no rotation"
                    else catalog.translate_english_label(z_rotation_step, contexts=("Dialog2dNest",))
                )
                _select_combo_any(combos[0], rot_candidates)

        if move_to_center is not None:
            chk = _find_checkbox_any(arr_panel, catalog.labels("arrange_move_to_center"), search_depth=14)
            if chk is not None:
                try:
                    cur = bool(int(chk.GetTogglePattern().ToggleState))
                    if cur != move_to_center:
                        chk.GetTogglePattern().Toggle()
                except Exception:
                    pass

        ok_btn = _find_by_id_suffix(arr_panel, SELECTORS.arrange_confirm_btn_suffix)
        if ok_btn is None:
            return {"ok": False, "error": "Confirm OK button not found in Arrange panel."}
        _invoke_async(ok_btn)
        _wait_until_no_blocking_modals(ctrl, meta["pid"], min_wait_s=0.8, timeout_s=30.0)
        _close_subpanel_if_open(ctrl, SELECTORS.arrange_panel_id, SELECTORS.arrange_close_btn_suffix)
        steps_executed.append("arrange")

    after = read_live_plate_state(config)
    return {
        "ok": True,
        "selected_part": selected_name,
        "steps_executed": steps_executed,
        "parts": after.get("parts"),
        "telemetry": after.get("telemetry"),
    }


def run_cavity_check(
    config: AppConfig,
    *,
    check_type: CavityCheckType | str = "Manual",
    max_cavities: int | None = None,
    auto_remove: bool = False,
) -> dict[str, Any]:
    """Run SatelLite's Cavity Check on the loaded plate and return detected cavities.

    Args:
        config: Application configuration used to read post-check plate state.
        check_type: Cavity check mode (``"Manual"`` or ``"Auto"``).
        max_cavities: Optional maximum cavity count limit in ``WidgetModelCheck``.
        auto_remove: When ``True``, clicks ``Auto remove`` after cavity detection.

    Returns:
        Result dictionary with ``ok``, ``auto_remove_applied``, and ``cavity_check``.
    """
    ctrl, meta, err = _prepare_for_dock_action(exit_support=True, close_subpanels=True, config=config)
    if err:
        return err
    assert ctrl is not None and meta is not None
    catalog = resolve_active_catalog(config, main_ctrl=ctrl)

    dock = ctrl.Control(searchDepth=5, AutomationId=SELECTORS.part_list_dock_id)
    if not dock.Exists(1.0, 0):
        return {"ok": False, "error": "PartListDock not visible on Prepare tab."}

    # Ensure Cavity Check sub-tab is selected
    cav_lbl = _find_text_any(dock, catalog.labels("label_cavity_check"), search_depth=16)
    if cav_lbl is not None:
        parent_tab = cav_lbl.GetParentControl()
        if parent_tab is not None:
            try:
                parent_tab.GetInvokePattern().Invoke()
                time.sleep(0.2)
            except Exception:
                pass

    model_check = _find_child_by_class(dock, SELECTORS.model_check_class, max_depth=12)
    if model_check is None:
        return {"ok": False, "error": "WidgetModelCheck panel not found in PartListDock."}

    if max_cavities is not None:
        spin = model_check.SpinnerControl(searchDepth=6)
        if spin.Exists(0.5, 0):
            try:
                spin.GetValuePattern().SetValue(str(max(1, int(max_cavities))))
            except Exception:
                pass

    if check_type:
        combo = model_check.ComboBoxControl(searchDepth=6, ClassName=SELECTORS.combo_box_class)
        if combo.Exists(0.5, 0):
            ct_lower = check_type.strip().lower()
            if ct_lower == "manual":
                mode_candidates = catalog.labels("option_manual")
            elif ct_lower == "auto":
                mode_candidates = catalog.labels("option_auto")
            else:
                mode_candidates = catalog.translate_english_label(
                    check_type, contexts=("DialogHollow", "DialogCollision")
                )
            _select_combo_any(combo, mode_candidates)

    start_lbl = _find_text_any(model_check, catalog.labels("label_start_check"), search_depth=6)
    if start_lbl is None:
        return {"ok": False, "error": "'Start Check' button not found in Cavity Check panel."}
    start_btn = start_lbl.GetParentControl()
    if start_btn is None:
        return {"ok": False, "error": "'Start Check' button parent control unavailable."}

    _invoke_async(start_btn)
    _wait_until_no_blocking_modals(ctrl, meta["pid"], min_wait_s=1.2, timeout_s=45.0)

    if auto_remove:
        rem_btn, _ = _find_button_any(model_check, catalog.labels("label_auto_remove"), search_depth=6)
        if rem_btn is not None and rem_btn.IsEnabled:
            _invoke_async(rem_btn)
            _wait_until_no_blocking_modals(ctrl, meta["pid"], min_wait_s=0.8, timeout_s=30.0)

    after = read_live_plate_state(config)
    return {
        "ok": True,
        "auto_remove_applied": auto_remove,
        "cavity_check": after.get("cavity_check"),
    }


def apply_auto_supports(
    config: AppConfig,
    *,
    preset_name: str = "",
    part_name: str = "",
    clear_existing: bool = False,
    exit_support_mode: bool = True,
) -> dict[str, Any]:
    """Open Support mode, select an EVO/Tree/``.satsup`` preset, and run auto-supports.

    Args:
        config: Application configuration used to read post-support telemetry.
        preset_name: Optional exact or substring name of a support preset to choose.
        part_name: Optional part name to select before entering Support mode.
        clear_existing: When ``True``, clicks ``Delete All Supports`` before generating.
        exit_support_mode: When ``True``, clicks ``Back`` after generation completes.

    Returns:
        Result dictionary containing selected ``preset``, ``available_presets``,
        ``exited_support_mode``, and updated ``telemetry``.
    """
    ctrl, meta, err = _prepare_for_dock_action(exit_support=False, close_subpanels=True, config=config)
    if err:
        return err
    assert ctrl is not None and meta is not None
    catalog = resolve_active_catalog(config, main_ctrl=ctrl)

    dock = ctrl.Control(searchDepth=5, AutomationId=SELECTORS.part_list_dock_id)
    sup_dock = _find_child_by_class(dock, SELECTORS.support_dock_class, max_depth=10)

    # If not yet in Support Mode, select target part and click top toolbar Support button
    if sup_dock is None:
        tree = dock.TreeControl(searchDepth=10)
        items = _list_part_tree_items(tree, catalog=catalog) if tree.Exists(0.8, 0) else []
        if not items:
            return {"ok": False, "error": "No parts loaded on build plate to support."}
        target = _match_tree_item(items, part_name)
        if target is None:
            return {
                "ok": False,
                "error": f"Part '{part_name}' not found.",
                "available_parts": [n for n, _ in items],
            }
        target[1].Click(simulateMove=False)
        time.sleep(0.35)

        _click_toolbar_ratio(ctrl, SELECTORS.top_toolbar_id, "support")
        deadline = time.time() + 5.0
        while time.time() < deadline:
            time.sleep(0.35)
            sup_dock = _find_child_by_class(dock, SELECTORS.support_dock_class, max_depth=10)
            if sup_dock is not None:
                break

    if sup_dock is None:
        return {"ok": False, "error": "Support panel (ELEGOODockSupportWidget) did not open."}

    if clear_existing:
        del_all, _ = _find_button_any(sup_dock, catalog.labels("label_delete_all_supports"), search_depth=10)
        if del_all is not None and del_all.IsEnabled:
            _invoke_async(del_all)
            _wait_until_no_blocking_modals(ctrl, meta["pid"], min_wait_s=0.6, timeout_s=20.0)

    # Select support script preset if requested
    combos = _find_all_by_class(sup_dock, SELECTORS.combo_box_class)
    selected_preset: str | None = None
    available_presets: list[str] = []
    if combos:
        preset_combo = combos[0]
        available_presets = _get_live_combo_items(preset_combo)
        if preset_name.strip():
            matched_opt = _select_combo_item(preset_combo, preset_name)
            if matched_opt is None:
                return {
                    "ok": False,
                    "error": f"Support preset '{preset_name}' not found.",
                    "available_presets": available_presets,
                }
            selected_preset = matched_opt
            time.sleep(0.3)
        else:
            try:
                selected_preset = str(preset_combo.GetValuePattern().Value or "")
            except Exception:
                selected_preset = None

    gen_btn, _ = _find_button_any(sup_dock, catalog.labels("label_generate_auto_support"), search_depth=10)
    if gen_btn is None:
        return {"ok": False, "error": "'Generate Auto Support' button not found in Support panel."}

    _invoke_async(gen_btn)
    _wait_until_no_blocking_modals(ctrl, meta["pid"], min_wait_s=1.5, timeout_s=90.0)

    if exit_support_mode:
        _exit_support_mode_if_active(ctrl, catalog=catalog)

    after = read_live_plate_state(config)
    return {
        "ok": True,
        "preset": selected_preset,
        "available_presets": available_presets,
        "exited_support_mode": exit_support_mode,
        "telemetry": after.get("telemetry"),
    }


def trigger_slice(config: AppConfig, *, timeout_s: float | None = None) -> dict[str, Any]:
    """Trigger ``Slice`` on the ``Prepare`` tab and wait until ``Preview`` telemetry is ready.

    Args:
        config: Application configuration providing the default ``slice_timeout_s``.
        timeout_s: Optional override for the maximum seconds to wait for slicing.

    Returns:
        Result dictionary with ``ok``, ``slice_elapsed_s``, ``active_tab``,
        ``printer``, ``resin``, and post-slice ``telemetry``.
    """
    ctrl, meta, err = _prepare_for_dock_action(exit_support=True, close_subpanels=True, config=config)
    if err:
        return err
    assert ctrl is not None and meta is not None
    catalog = resolve_active_catalog(config, main_ctrl=ctrl)

    before = read_live_plate_state(config)
    if not before.get("parts", {}).get("on_platform"):
        return {
            "ok": False,
            "error": "Cannot slice an empty build plate (0 parts under build platform).",
            "parts": before.get("parts"),
        }

    dock = ctrl.Control(searchDepth=5, AutomationId=SELECTORS.part_list_dock_id)
    slice_btn, _ = _find_button_any(dock, catalog.labels("label_slice"), search_depth=12)
    if slice_btn is None:
        # Structural fallback: bottom-most ElegooPushButton in PartListDock
        push_btns = [
            c
            for c in _walk_descendants(dock, max_depth=12)
            if c.ControlTypeName == "ButtonControl" and (c.ClassName or "") == SELECTORS.push_button_class
        ]
        if push_btns:
            slice_btn = push_btns[-1]
    if slice_btn is None:
        return {"ok": False, "error": "'Slice' button not found on Prepare tab."}

    t0 = time.perf_counter()
    _invoke_async(slice_btn)

    max_wait = timeout_s or config.slice_timeout_s
    deadline = time.time() + max_wait
    while time.time() < deadline:
        time.sleep(0.75)
        dialogs = inspect_open_dialogs(ctrl, meta["pid"])
        for d in dialogs:
            if d.get("kind") in ("error_report", "message_box"):
                return {
                    "ok": False,
                    "error": "Modal dialog interrupted slicing.",
                    "dialogs": dialogs,
                }
        slice_dock = ctrl.Control(searchDepth=5, AutomationId=SELECTORS.slice_dock_id)
        if slice_dock.Exists(0.2, 0) and not dialogs:
            time.sleep(0.5)
            after = read_live_plate_state(config)
            if (after.get("telemetry", {}).get("layers") or 0) > 0:
                return {
                    "ok": True,
                    "slice_elapsed_s": round(time.perf_counter() - t0, 2),
                    "active_tab": after.get("active_tab"),
                    "printer": after.get("printer"),
                    "resin": after.get("resin"),
                    "telemetry": after.get("telemetry"),
                }

    return {"ok": False, "error": f"Timed out after {max_wait}s waiting for slicing to complete."}


def export_sliced_file(
    config: AppConfig,
    output_path: str,
    *,
    overwrite: bool = False,
    timeout_s: float = 120.0,
) -> dict[str, Any]:
    """Export the sliced ``.goo`` / ``.ctb`` from ``Preview`` and close ``DialogVDTComplete``.

    Closing ``DialogVDTComplete`` automatically prevents a known SatelLite crash when
    subsequent actions switch ribbon tabs while the completion modal is still open.

    Args:
        config: Application configuration (reserved for consistency across actions).
        output_path: Destination filesystem path for the exported slice file.
        overwrite: Allow replacing an existing file at ``output_path``.
        timeout_s: Maximum seconds to wait for export completion.

    Returns:
        Result dictionary with ``ok``, ``output_path``, ``size_bytes``,
        ``estimated_print_time``, ``completion_modal_dismissed``, and timing.
    """
    _ = config
    dest = Path(output_path).expanduser().resolve()
    if dest.exists() and not overwrite:
        return {
            "ok": False,
            "error": f"Output file already exists (pass overwrite=True to replace): {dest}",
        }

    ctrl, meta, err = _require_ready_window()
    if err:
        return err
    assert ctrl is not None and meta is not None
    pid = meta["pid"]
    catalog = resolve_active_catalog(config, main_ctrl=ctrl)

    # Ensure Preview tab SliceOperationDock is active
    slice_dock = ctrl.Control(searchDepth=5, AutomationId=SELECTORS.slice_dock_id)
    if not slice_dock.Exists(0.5, 0):
        _switch_ribbon_tab(ctrl, SELECTORS.tab_preview, catalog=catalog)
        slice_dock = ctrl.Control(searchDepth=5, AutomationId=SELECTORS.slice_dock_id)

    save_btn = ctrl.ButtonControl(searchDepth=14, AutomationId=SELECTORS.save_slice_btn_id)
    if not save_btn.Exists(0.5, 0) and slice_dock.Exists(0.5, 0):
        found_btn, _ = _find_button_any(
            slice_dock, catalog.labels("label_save_slice_file"), search_depth=12
        )
        if found_btn is not None:
            save_btn = found_btn
    if not save_btn.Exists(0.5, 0) or not save_btn.IsEnabled:
        return {
            "ok": False,
            "error": "'Save Slice File' button is not available. Run satellite_slice first.",
        }

    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and overwrite:
        dest.unlink()

    _invoke_async(save_btn)
    dlg = _wait_for_win32_file_dialog(pid, timeout_s=8.0)
    if dlg is None:
        return {"ok": False, "error": "'Save Slice File' Win32 dialog (#32770) did not open."}

    submit_res = _fill_and_submit_file_dialog(dlg, str(dest), is_save=True)
    if not submit_res.get("ok"):
        return submit_res

    # Wait for .goo/.ctb file to finish writing AND close DialogVDTComplete modal cleanly!
    t0 = time.perf_counter()
    deadline = time.time() + timeout_s
    est_print_time: str | None = None
    modal_closed = False

    while time.time() < deadline:
        time.sleep(0.5)
        complete_dlg = ctrl.WindowControl(searchDepth=3, ClassName=SELECTORS.export_complete_class)
        if complete_dlg.Exists(0.2, 0):
            est_print_time = _extract_export_dialog_print_time(complete_dlg, catalog=catalog)
            close_btn = complete_dlg.ButtonControl(searchDepth=7, ClassName="QPushButton")
            if close_btn.Exists(0.3, 0):
                close_btn.GetInvokePattern().Invoke()
            else:
                complete_dlg.SendKeys("{Esc}")
            modal_closed = True
            time.sleep(0.4)
            break

    # Wait briefly if disk flush finishes right after modal appears
    if not dest.is_file() or dest.stat().st_size == 0:
        for _ in range(10):
            if dest.is_file() and dest.stat().st_size > 0:
                break
            time.sleep(0.3)

    if not dest.is_file() or dest.stat().st_size == 0:
        return {
            "ok": False,
            "error": f"Export did not produce a non-empty file at {dest}.",
            "dialogs": inspect_open_dialogs(ctrl, pid),
        }

    return {
        "ok": True,
        "output_path": str(dest),
        "size_bytes": dest.stat().st_size,
        "estimated_print_time": est_print_time,
        "completion_modal_dismissed": modal_closed,
        "export_elapsed_s": round(time.perf_counter() - t0, 2),
    }


def remote_print_sliced_file(
    config: AppConfig,
    *,
    device: str = "",
    device_index: int | None = None,
    mode: RemotePrintMode | str = "print_now",
    network_mode: RemoteNetworkMode | str = "lan",
    send: bool = True,
    refresh: bool = False,
    confirm_print_prompt: bool = True,
    overwrite_existing: bool = False,
    close_dialog: bool = True,
    timeout_s: float = 120.0,
) -> dict[str, Any]:
    """Open SatelLite's ``Remote printing`` dialog, select a printer, and send/print over LAN or WAN.

    Attaches seamlessly if ``VoxNetManager::ManageDeviceDialog`` is already open; otherwise
    switches to the ``Preview`` tab and invokes ``NetworkSendingBtn`` (``Remote printing``).

    Args:
        config: Application configuration used to locate ``DeviceData/devices.json`` and catalogs.
        device: Target printer name, model, serial number, or IP address. When omitted and
            exactly one device is listed, that device is selected automatically.
        device_index: Optional 0-based row index in the Remote Printing device table.
        mode: Transfer action radio button: ``"print_now"`` (``Print now``) or
            ``"send_only"`` (``Send file only``).
        network_mode: Device list tab: ``"lan"`` (``LAN devices``) or ``"wan"`` (``WAN devices``).
        send: When ``True``, clicks ``Send to print`` after selecting the device and mode.
            When ``False``, performs a dry-run inspection and returns whether ``Send to print``
            is enabled (i.e., the printer is idle and ready).
        refresh: When ``True``, clicks the dialog's Refresh button before reading/selecting rows.
        confirm_print_prompt: When ``True`` and SatelLite displays the pre-print preparation
            confirmation modal (``Print Now``), confirms it automatically.
        overwrite_existing: When ``True``, confirms overwrite prompts if a file with the same
            name already exists on the printer.
        close_dialog: Close ``ManageDeviceDialog`` when ``send=False`` or when a pre-send
            error occurs on a dialog opened by this call.
        timeout_s: Maximum seconds to wait for transfer/confirmation after clicking Send.

    Returns:
        Structured result dictionary detailing selection state, readiness, transfer status,
        and any dialogs encountered.
    """
    mode_norm = mode.strip().lower()
    if mode_norm not in ("print_now", "send_only"):
        return {
            "ok": False,
            "error": f"Invalid mode '{mode}'. Must be 'print_now' or 'send_only'.",
        }
    net_norm = network_mode.strip().lower()
    if net_norm not in ("lan", "wan"):
        return {
            "ok": False,
            "error": f"Invalid network_mode '{network_mode}'. Must be 'lan' or 'wan'.",
        }
    if device_index is not None and device_index < 0:
        return {"ok": False, "error": "device_index must be >= 0."}

    ctrl, meta = find_main_window()
    if ctrl is None or meta is None:
        return {"ok": False, "running": False, "error": "ELEGOO SatelLite is not running."}

    uipi = check_uipi_mismatch(meta["pid"])
    if uipi:
        return {"ok": False, "error": uipi}

    ensure_restored(meta["hwnd"])
    pid = meta["pid"]
    catalog = resolve_active_catalog(config, main_ctrl=ctrl)

    open_modals = inspect_open_dialogs(ctrl, pid)
    blocking_other = [
        d for d in open_modals if d.get("class_name") != SELECTORS.remote_print_dialog_class
    ]
    if blocking_other:
        return {
            "ok": False,
            "error": (
                "A blocking modal dialog is currently open in ELEGOO SatelLite. "
                "Inspect `dialogs` and call `satellite_dismiss_dialog` first."
            ),
            "dialogs": blocking_other,
        }

    known_devices = list_local_devices(appdata_dir=config.satellite_appdata_dir)["devices"]
    dlg = _find_remote_print_dialog(ctrl)
    opened_by_call = False

    if dlg is None:
        slice_dock = ctrl.Control(searchDepth=5, AutomationId=SELECTORS.slice_dock_id)
        if not slice_dock.Exists(0.5, 0):
            _switch_ribbon_tab(ctrl, SELECTORS.tab_preview, catalog=catalog)
            slice_dock = ctrl.Control(searchDepth=5, AutomationId=SELECTORS.slice_dock_id)

        remote_btn = ctrl.ButtonControl(searchDepth=14, AutomationId=SELECTORS.remote_print_btn_id)
        if not remote_btn.Exists(0.4, 0) and slice_dock.Exists(0.5, 0):
            by_suffix = _find_by_id_suffix(
                slice_dock, SELECTORS.remote_print_btn_suffix, max_depth=12
            )
            if by_suffix is not None:
                remote_btn = by_suffix
            else:
                found_btn, _ = _find_button_any(
                    slice_dock, catalog.labels("label_remote_printing"), search_depth=12
                )
                if found_btn is not None:
                    remote_btn = found_btn

        if not remote_btn.Exists(0.4, 0):
            return {
                "ok": False,
                "error": "'Remote printing' button is not available. Run satellite_slice first.",
            }

        tips_text = ""
        if slice_dock.Exists(0.3, 0):
            tips_ctrl = _find_by_id_suffix(
                slice_dock, SELECTORS.remote_print_tips_suffix, max_depth=12
            )
            if tips_ctrl is not None:
                tips_text = (tips_ctrl.Name or "").strip()

        if not remote_btn.IsEnabled:
            detail = f" ({tips_text})" if tips_text else ""
            return {
                "ok": False,
                "error": f"'Remote printing' button is disabled on Preview tab{detail}.",
                "tips": tips_text or None,
            }

        _invoke_async(remote_btn)
        opened_by_call = True
        deadline = time.time() + 8.0
        while time.time() < deadline:
            time.sleep(0.3)
            dlg = _find_remote_print_dialog(ctrl)
            if dlg is not None:
                break
            err_modals = [
                d
                for d in inspect_open_dialogs(ctrl, pid)
                if d.get("class_name") != SELECTORS.remote_print_dialog_class
            ]
            if err_modals:
                return {
                    "ok": False,
                    "error": "A modal dialog appeared instead of the Remote Printing window.",
                    "dialogs": err_modals,
                }

        if dlg is None:
            return {
                "ok": False,
                "error": "Remote Printing dialog (VoxNetManager::ManageDeviceDialog) did not open.",
            }

    # 1. Switch LAN/WAN mode tab if requested
    mode_suffix = (
        SELECTORS.remote_print_lan_btn_suffix
        if net_norm == "lan"
        else SELECTORS.remote_print_wan_btn_suffix
    )
    mode_tab_btn = _find_by_id_suffix(dlg, mode_suffix, max_depth=12)
    if mode_tab_btn is not None:
        try:
            if int(mode_tab_btn.GetTogglePattern().ToggleState) != 1:
                mode_tab_btn.GetInvokePattern().Invoke()
                time.sleep(0.5)
        except Exception:
            try:
                mode_tab_btn.Click(simulateMove=False)
                time.sleep(0.5)
            except Exception:
                pass

    # 2. Optional refresh
    if refresh:
        refresh_btn = _find_by_id_suffix(dlg, SELECTORS.remote_print_refresh_btn_suffix, max_depth=12)
        if refresh_btn is not None and refresh_btn.IsEnabled:
            try:
                refresh_btn.GetInvokePattern().Invoke()
                time.sleep(1.5)
            except Exception:
                pass

    # 3. Clear search filter and any pre-existing row selections
    search_edit = _find_by_id_suffix(dlg, SELECTORS.remote_print_search_edit_suffix, max_depth=14)
    if search_edit is not None:
        try:
            if search_edit.GetValuePattern().Value:
                search_edit.GetValuePattern().SetValue("")
                time.sleep(0.25)
        except Exception:
            pass

    _clear_remote_device_selection(dlg)

    table = _find_child_by_class(dlg, SELECTORS.remote_print_table_class, max_depth=12)
    if table is None:
        return {
            "ok": False,
            "error": "Device list table (VoxNetManager::DeviceListTableView) not found in Remote Printing dialog.",
        }

    rows = _get_remote_device_table_rows(table)
    total_visible_rows = len(rows)

    def _maybe_close_dialog(force_clear: bool = True) -> bool:
        if force_clear:
            _clear_remote_device_selection(dlg)
            if search_edit is not None:
                try:
                    search_edit.GetValuePattern().SetValue("")
                except Exception:
                    pass
        if close_dialog:
            return _close_remote_print_dialog(dlg)
        return False

    if total_visible_rows == 0:
        closed = _maybe_close_dialog(force_clear=False)
        return {
            "ok": False,
            "sent": False,
            "error": f"No devices found in Remote Printing ({net_norm.upper()}) list.",
            "network_mode": net_norm,
            "visible_row_count": 0,
            "dialog_open": not closed,
            "known_devices": known_devices,
        }

    # 4. Resolve and select the target device row
    selected_device_meta: NetworkDevice | None = None
    target_cell: Any | None = None

    if device_index is not None:
        if device_index >= total_visible_rows:
            closed = _maybe_close_dialog(force_clear=False)
            return {
                "ok": False,
                "sent": False,
                "error": (
                    f"device_index={device_index} is out of range for {total_visible_rows} visible "
                    f"{net_norm.upper()} device(s)."
                ),
                "visible_row_count": total_visible_rows,
                "dialog_open": not closed,
                "known_devices": known_devices,
            }
        target_cell = rows[device_index][0]
        if net_norm == "lan" and device_index < len(known_devices):
            selected_device_meta = known_devices[device_index]
    elif device.strip():
        matched_known = _match_known_device(known_devices, device) if net_norm == "lan" else None
        if matched_known is not None:
            selected_device_meta = matched_known
            if search_edit is not None and matched_known["name"]:
                try:
                    search_edit.GetValuePattern().SetValue(matched_known["name"])
                    time.sleep(0.3)
                    filtered_rows = _get_remote_device_table_rows(table)
                    if len(filtered_rows) == 1:
                        target_cell = filtered_rows[0][0]
                    else:
                        search_edit.GetValuePattern().SetValue("")
                        time.sleep(0.25)
                        rows = _get_remote_device_table_rows(table)
                except Exception:
                    pass
            if target_cell is None and matched_known["row_index"] < len(rows):
                target_cell = rows[matched_known["row_index"]][0]
        else:
            if search_edit is None:
                closed = _maybe_close_dialog(force_clear=False)
                return {
                    "ok": False,
                    "sent": False,
                    "error": f"Device '{device}' not found in devices.json and search input is unavailable.",
                    "dialog_open": not closed,
                    "known_devices": known_devices,
                }
            search_edit.GetValuePattern().SetValue(device.strip())
            time.sleep(0.35)
            filtered_rows = _get_remote_device_table_rows(table)
            if len(filtered_rows) == 1:
                target_cell = filtered_rows[0][0]
            else:
                try:
                    search_edit.GetValuePattern().SetValue("")
                    time.sleep(0.2)
                except Exception:
                    pass
                closed = _maybe_close_dialog(force_clear=False)
                if len(filtered_rows) == 0:
                    msg = f"No printer matching '{device}' found in Remote Printing ({net_norm.upper()}) list."
                else:
                    msg = (
                        f"Multiple printers ({len(filtered_rows)}) matched '{device}'. "
                        "Specify a more specific name, serial number, IP, or device_index."
                    )
                return {
                    "ok": False,
                    "sent": False,
                    "error": msg,
                    "network_mode": net_norm,
                    "visible_row_count": total_visible_rows,
                    "dialog_open": not closed,
                    "known_devices": known_devices,
                }
    elif total_visible_rows == 1:
        target_cell = rows[0][0]
        if net_norm == "lan" and known_devices:
            selected_device_meta = known_devices[0]
    else:
        if send:
            closed = _maybe_close_dialog(force_clear=False)
            return {
                "ok": False,
                "sent": False,
                "error": (
                    f"Multiple printers ({total_visible_rows}) are listed. Specify `device` "
                    "(name, model, serial number, or IP) or `device_index` to choose a target."
                ),
                "network_mode": net_norm,
                "visible_row_count": total_visible_rows,
                "dialog_open": not closed,
                "known_devices": known_devices,
            }

    # Click target device row checkbox if resolved
    if target_cell is not None:
        target_cell.Click(simulateMove=False)
        time.sleep(0.35)
        del_btn = _find_by_id_suffix(dlg, SELECTORS.remote_print_del_btn_suffix, max_depth=12)
        if del_btn is not None and not del_btn.IsEnabled:
            target_cell.Click(simulateMove=False)
            time.sleep(0.35)

    # 5. Select Print now vs Send file only radio button
    radio_suffix = (
        SELECTORS.remote_print_print_now_suffix
        if mode_norm == "print_now"
        else SELECTORS.remote_print_send_only_suffix
    )
    mode_radio = _find_by_id_suffix(dlg, radio_suffix, max_depth=12)
    if mode_radio is not None:
        try:
            mode_radio.GetSelectionItemPattern().Select()
        except Exception:
            try:
                mode_radio.GetInvokePattern().Invoke()
            except Exception:
                pass
        time.sleep(0.25)

    # Read structured dialog state
    tree = serialize_uia_subtree(dlg, max_depth=12, max_nodes=450)
    dialog_state = parse_remote_print_dialog_tree(tree) if tree is not None else {}

    # 6. Dry-run inspection path (send=False)
    if not send:
        closed = _maybe_close_dialog(force_clear=True) if close_dialog else False
        return {
            "ok": True,
            "sent": False,
            "network_mode": net_norm,
            "print_mode": mode_norm,
            "selected_device": selected_device_meta,
            "printer_ready": bool(dialog_state.get("send_enabled")),
            "dialog_open": not closed,
            "dialog_state": dialog_state,
            "known_devices": known_devices,
        }

    # 7. Verify Send to print button is enabled before invoking
    send_btn = _find_by_id_suffix(dlg, SELECTORS.remote_print_send_btn_suffix, max_depth=12)
    if send_btn is None:
        return {
            "ok": False,
            "sent": False,
            "error": "'Send to print' button (SendFileBtn) not found in Remote Printing dialog.",
            "dialog_state": dialog_state,
        }

    if not send_btn.IsEnabled:
        closed = _maybe_close_dialog(force_clear=True) if (close_dialog and opened_by_call) else False
        if not closed:
            _clear_remote_device_selection(dlg)
            if search_edit is not None:
                try:
                    search_edit.GetValuePattern().SetValue("")
                except Exception:
                    pass
        return {
            "ok": False,
            "sent": False,
            "error": (
                "Selected printer cannot receive a print job right now ('Send to print' is disabled). "
                "The printer may be busy/printing, offline, or incompatible with the sliced printer profile."
            ),
            "network_mode": net_norm,
            "print_mode": mode_norm,
            "selected_device": selected_device_meta,
            "printer_ready": False,
            "dialog_open": not closed,
            "dialog_state": dialog_state,
            "known_devices": known_devices,
        }

    # 8. Invoke Send to print and monitor transfer / confirmation dialogs
    t0 = time.perf_counter()
    _invoke_async(send_btn)

    print_prompt_confirmed = False
    overwrite_confirmed = False
    deadline = time.time() + max(5.0, timeout_s)

    while time.time() < deadline:
        time.sleep(0.5)
        modal_outcome = _handle_remote_print_modals(
            ctrl,
            pid,
            catalog=catalog,
            confirm_print_prompt=confirm_print_prompt,
            overwrite_existing=overwrite_existing,
        )
        action_taken = modal_outcome.get("action")
        if action_taken == "confirmed_print_prompt":
            print_prompt_confirmed = True
            continue
        if action_taken == "confirmed_overwrite":
            overwrite_confirmed = True
            continue
        if action_taken == "completed":
            return {
                "ok": True,
                "sent": True,
                "transfer_status": "completed",
                "network_mode": net_norm,
                "print_mode": mode_norm,
                "selected_device": selected_device_meta,
                "print_prompt_confirmed": print_prompt_confirmed,
                "overwrite_confirmed": overwrite_confirmed,
                "dialog_closed": _find_remote_print_dialog(ctrl) is None,
                "message": modal_outcome.get("message"),
                "elapsed_s": round(time.perf_counter() - t0, 2),
            }
        if action_taken in ("awaiting_confirmation", "error"):
            return {
                "ok": action_taken == "awaiting_confirmation",
                "sent": False,
                "awaiting_confirmation": action_taken == "awaiting_confirmation",
                "error": modal_outcome.get("error"),
                "message": modal_outcome.get("message"),
                "network_mode": net_norm,
                "print_mode": mode_norm,
                "selected_device": selected_device_meta,
                "dialogs": modal_outcome.get("dialogs"),
                "elapsed_s": round(time.perf_counter() - t0, 2),
            }

        # Check if ManageDeviceDialog closed after sending
        if _find_remote_print_dialog(ctrl) is None:
            time.sleep(0.8)
            post_outcome = _handle_remote_print_modals(
                ctrl,
                pid,
                catalog=catalog,
                confirm_print_prompt=confirm_print_prompt,
                overwrite_existing=overwrite_existing,
            )
            post_act = post_outcome.get("action")
            if post_act == "confirmed_print_prompt":
                print_prompt_confirmed = True
            elif post_act == "confirmed_overwrite":
                overwrite_confirmed = True
            elif post_act in ("awaiting_confirmation", "error"):
                return {
                    "ok": post_act == "awaiting_confirmation",
                    "sent": False,
                    "awaiting_confirmation": post_act == "awaiting_confirmation",
                    "error": post_outcome.get("error"),
                    "message": post_outcome.get("message"),
                    "network_mode": net_norm,
                    "print_mode": mode_norm,
                    "selected_device": selected_device_meta,
                    "dialogs": post_outcome.get("dialogs"),
                    "elapsed_s": round(time.perf_counter() - t0, 2),
                }

            live_status = read_live_status(config)
            return {
                "ok": True,
                "sent": True,
                "transfer_status": "completed" if post_act == "completed" else "sent",
                "network_mode": net_norm,
                "print_mode": mode_norm,
                "selected_device": selected_device_meta,
                "print_prompt_confirmed": print_prompt_confirmed,
                "overwrite_confirmed": overwrite_confirmed,
                "dialog_closed": True,
                "active_tab": live_status.get("active_tab"),
                "elapsed_s": round(time.perf_counter() - t0, 2),
            }

    return {
        "ok": False,
        "sent": True,
        "error": f"Timed out after {timeout_s}s waiting for remote print transfer to finish.",
        "network_mode": net_norm,
        "print_mode": mode_norm,
        "selected_device": selected_device_meta,
        "dialog_open": _find_remote_print_dialog(ctrl) is not None,
        "dialogs": inspect_open_dialogs(ctrl, pid),
    }


def save_project_file(
    output_path: str | None = None,
    *,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Save the active SatelLite project as an ``.elesat`` file.

    Args:
        output_path: Destination path for Save As (appends ``.elesat`` if missing).
            When ``None``, triggers in-place save (``Ctrl+S``) for an already-saved project.
        overwrite: Allow replacing an existing file at ``output_path``.

    Returns:
        Result dictionary with ``ok``, ``output_path``, and ``size_bytes``.
    """
    ctrl, meta, err = _require_ready_window()
    if err:
        return err
    assert ctrl is not None and meta is not None
    pid = meta["pid"]

    dest: Path | None = None
    if output_path:
        dest = Path(output_path).expanduser().resolve()
        if dest.suffix.lower() != ".elesat":
            dest = dest.with_suffix(".elesat")
        if dest.exists() and not overwrite:
            return {
                "ok": False,
                "error": f"Project file already exists (pass overwrite=True): {dest}",
            }
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists() and overwrite:
            dest.unlink()

    ctrl.SetActive()
    ctrl.SetFocus()
    time.sleep(0.2)
    # Ctrl+Shift+S opens Save As when output_path is specified; Ctrl+S saves in-place or opens Save
    ctrl.SendKeys("{Ctrl}{Shift}s" if dest is not None else "{Ctrl}s")

    dlg = _wait_for_win32_file_dialog(pid, timeout_s=4.0)
    if dlg is not None:
        if dest is None:
            dlg.SendKeys("{Esc}")
            return {
                "ok": False,
                "error": "Project has not been saved before; provide output_path (e.g. 'project.elesat').",
            }
        sub = _fill_and_submit_file_dialog(dlg, str(dest), is_save=True)
        if not sub.get("ok"):
            return sub
        for _ in range(20):
            time.sleep(0.3)
            if dest.is_file() and dest.stat().st_size > 0:
                break

    return {
        "ok": True,
        "output_path": str(dest) if dest else None,
        "size_bytes": dest.stat().st_size if (dest and dest.is_file()) else None,
    }


# ---------------------------------------------------------------------------
# Internal UIA helpers
# ---------------------------------------------------------------------------


def _require_ready_window() -> tuple[Any | None, WindowMeta | None, dict[str, Any] | None]:
    """Locate SatelLite's main window and enforce UIPI, restore, and modal safety guards."""
    ctrl, meta = find_main_window()
    if ctrl is None or meta is None:
        return None, None, {"ok": False, "running": False, "error": "ELEGOO SatelLite is not running."}

    uipi = check_uipi_mismatch(meta["pid"])
    if uipi:
        return None, None, {"ok": False, "error": uipi}

    ensure_restored(meta["hwnd"])
    dialogs = inspect_open_dialogs(ctrl, meta["pid"])
    if dialogs:
        return (
            None,
            None,
            {
                "ok": False,
                "error": (
                    "A blocking modal dialog is currently open in ELEGOO SatelLite. "
                    "Inspect `dialogs` and call `satellite_dismiss_dialog` first."
                ),
                "dialogs": dialogs,
            },
        )
    return ctrl, meta, None


def _prepare_for_dock_action(
    *,
    exit_support: bool,
    close_subpanels: bool,
    config: AppConfig | None = None,
) -> tuple[Any | None, WindowMeta | None, dict[str, Any] | None]:
    """Ensure SatelLite is ready on the ``Prepare`` tab with conflicting sub-panels closed."""
    ctrl, meta, err = _require_ready_window()
    if err:
        return None, None, err
    assert ctrl is not None

    catalog = resolve_active_catalog(config, main_ctrl=ctrl)
    _switch_ribbon_tab(ctrl, SELECTORS.tab_prepare, catalog=catalog)
    if exit_support:
        _exit_support_mode_if_active(ctrl, catalog=catalog)
    if close_subpanels:
        _close_all_non_blocking_panels(ctrl)
    return ctrl, meta, None


def _close_all_non_blocking_panels(main_ctrl: Any) -> None:
    """Close any open floating Prepare or Support tool panels."""
    try:
        children = list(main_ctrl.GetChildren())
    except Exception:
        return
    for child in children:
        try:
            cls = child.ClassName or ""
        except Exception:
            continue
        if cls not in NON_BLOCKING_PANEL_CLASSES:
            continue
        close_btn = _find_by_id_suffix(child, SELECTORS.panel_close_btn_suffix)
        if close_btn is None:
            close_btn = child.ButtonControl(searchDepth=12, ClassName="QPushButton")
        if close_btn is not None and getattr(close_btn, "Exists", lambda *_: True)(0.15, 0):
            try:
                close_btn.GetInvokePattern().Invoke()
                time.sleep(0.25)
                continue
            except Exception:
                pass
        try:
            child.SendKeys("{Esc}")
            time.sleep(0.2)
        except Exception:
            pass


def _switch_ribbon_tab(
    main_ctrl: Any,
    tab_name: str,
    *,
    catalog: LocaleCatalog | None = None,
) -> bool:
    """Activate a canonical ribbon tab (``Start``, ``Prepare``, ``Preview``, or ``Device``).

    Matches localized ribbon tab labels first and falls back to positional index
    (``0..3`` among ``QAction`` ``MenuItemControl`` children) for full language
    independence.
    """
    ribbon = main_ctrl.Control(searchDepth=5, AutomationId=SELECTORS.ribbon_bar_id)
    if not ribbon.Exists(1.0, 0):
        return False

    cat = catalog or resolve_active_catalog(main_ctrl=main_ctrl)
    candidates = cat.ribbon_tab_labels().get(tab_name, (tab_name,))

    item: Any | None = None
    for cand in candidates:
        probe = ribbon.MenuItemControl(searchDepth=2, Name=cand)
        if probe.Exists(0.2, 0):
            item = probe
            break

    # Positional fallback: Start=0, Prepare=1, Preview=2, Device=3
    if item is None and tab_name in SELECTORS.ribbon_tabs:
        target_idx = SELECTORS.ribbon_tabs.index(tab_name)
        try:
            qactions = [
                c
                for c in ribbon.GetChildren()
                if (c.ControlTypeName or "") == "MenuItemControl" and (c.ClassName or "") == "QAction"
            ]
            if len(qactions) > target_idx:
                item = qactions[target_idx]
        except Exception:
            item = None

    if item is None:
        return False
    try:
        if int(item.GetTogglePattern().ToggleState) == 1:
            return True
    except Exception:
        pass
    item.GetInvokePattern().Invoke()
    time.sleep(0.5)
    return True


def _exit_support_mode_if_active(
    main_ctrl: Any,
    *,
    catalog: LocaleCatalog | None = None,
) -> bool:
    """Click ``Back`` inside ``ELEGOODockSupportWidget`` when Support mode is open."""
    dock = main_ctrl.Control(searchDepth=5, AutomationId=SELECTORS.part_list_dock_id)
    if not dock.Exists(0.5, 0):
        return False
    sup = _find_child_by_class(dock, SELECTORS.support_dock_class, max_depth=10)
    if sup is None:
        return False
    cat = catalog or resolve_active_catalog(main_ctrl=main_ctrl)
    back_labels = cat.labels("label_support_back")
    back_lbl = _find_text_any(sup, back_labels, search_depth=8)
    if back_lbl is not None:
        back_btn = back_lbl.GetParentControl()
        if back_btn is not None:
            back_btn.GetInvokePattern().Invoke()
            time.sleep(0.5)
            return True
    back_btn, _ = _find_button_any(sup, back_labels, search_depth=8)
    if back_btn is not None:
        back_btn.GetInvokePattern().Invoke()
        time.sleep(0.5)
        return True
    return False


def _select_basic_info_combo(
    *,
    config: AppConfig,
    main_ctrl: Any,
    combo_index: int,
    target_name: str,
    field_label: str,
) -> dict[str, Any]:
    """Select an option from the Printer (index 0) or Resin (index 1) ``VoxComboBox``."""
    dock = main_ctrl.Control(searchDepth=5, AutomationId=SELECTORS.part_list_dock_id)
    basic = _find_child_by_class(dock, SELECTORS.basic_info_class, max_depth=12)
    if basic is None:
        return {"ok": False, "error": "BasicInfoDockWidget not found on Prepare tab."}

    combos = _find_all_by_class(basic, SELECTORS.combo_box_class)
    if len(combos) <= combo_index:
        return {"ok": False, "error": f"{field_label.title()} VoxComboBox not found."}

    combo = combos[combo_index]
    available = [opt for opt in _get_live_combo_items(combo) if opt and not opt.startswith("--")]
    chosen = _select_combo_item(combo, target_name)
    if chosen is None:
        return {
            "ok": False,
            "error": f"No {field_label} profile matching '{target_name}' found in SatelLite dropdown.",
            f"available_{field_label}s": available,
        }

    time.sleep(0.5)
    after = read_live_plate_state(config)
    return {
        "ok": True,
        field_label: after.get(field_label) or chosen,
        "build_plate_mm": after.get("build_plate_mm"),
        "layer_thickness_um": after.get("telemetry", {}).get("layer_thickness_um"),
    }


def _get_live_combo_items(combo_ctrl: Any) -> list[str]:
    """Return non-empty option labels currently exposed under a live ``VoxComboBox``."""
    out: list[str] = []
    for child in _walk_descendants(combo_ctrl, max_depth=4):
        if child.ControlTypeName == "ListItemControl":
            label = (child.Name or "").strip()
            if label:
                out.append(label)
    return out


def _select_combo_any(combo_ctrl: Any, queries: Sequence[str]) -> str | None:
    """Select the first matching combo box item from an ordered list of candidate labels."""
    clean_queries = [q.strip().lower() for q in queries if q and q.strip()]
    if not clean_queries:
        return None
    items = [
        c
        for c in _walk_descendants(combo_ctrl, max_depth=4)
        if c.ControlTypeName == "ListItemControl"
        and (c.Name or "").strip()
        and not (c.Name or "").strip().startswith("--")
    ]

    target_ctrl = None
    for needle in clean_queries:
        for item in items:
            if (item.Name or "").strip().lower() == needle:
                target_ctrl = item
                break
        if target_ctrl is not None:
            break
    if target_ctrl is None:
        for needle in clean_queries:
            for item in items:
                if needle in (item.Name or "").strip().lower():
                    target_ctrl = item
                    break
            if target_ctrl is not None:
                break
    if target_ctrl is None:
        return None

    chosen_name = (target_ctrl.Name or "").strip()
    try:
        target_ctrl.GetSelectionItemPattern().Select()
    except Exception:
        target_ctrl.GetInvokePattern().Invoke()
    return chosen_name


def _select_combo_item(combo_ctrl: Any, query: str) -> str | None:
    """Select a combo box item by exact case-insensitive match, falling back to substring."""
    return _select_combo_any(combo_ctrl, (query,))


def _find_button_any(
    parent: Any,
    labels: Sequence[str],
    *,
    search_depth: int = 10,
) -> tuple[Any | None, str]:
    """Find the first ``ButtonControl`` matching any candidate label in ``labels``."""
    for lbl in labels:
        btn = parent.ButtonControl(searchDepth=search_depth, Name=lbl)
        if btn.Exists(0.2, 0):
            return btn, lbl
    return None, ""


def _find_text_any(
    parent: Any,
    labels: Sequence[str],
    *,
    search_depth: int = 10,
) -> Any | None:
    """Find the first ``TextControl`` matching any candidate label in ``labels``."""
    for lbl in labels:
        txt = parent.TextControl(searchDepth=search_depth, Name=lbl)
        if txt.Exists(0.2, 0):
            return txt
    return None


def _find_checkbox_any(
    parent: Any,
    labels: Sequence[str],
    *,
    search_depth: int = 14,
) -> Any | None:
    """Find the first ``CheckBoxControl`` matching any candidate label in ``labels``."""
    for lbl in labels:
        chk = parent.CheckBoxControl(searchDepth=search_depth, Name=lbl)
        if chk.Exists(0.2, 0):
            return chk
    return None


def _select_radio_any(
    parent: Any,
    labels: Sequence[str],
    *,
    search_depth: int = 14,
) -> bool:
    """Select the first ``RadioButtonControl`` matching any candidate label in ``labels``."""
    for lbl in labels:
        radio = parent.RadioButtonControl(searchDepth=search_depth, Name=lbl)
        if radio.Exists(0.2, 0):
            try:
                radio.GetSelectionItemPattern().Select()
                return True
            except Exception:
                try:
                    radio.GetInvokePattern().Invoke()
                    return True
                except Exception:
                    pass
    return False


def _invoke_async(ctrl: Any) -> None:
    """Run UIA ``InvokePattern.Invoke()`` on a daemon thread so modal slots never block."""
    import uiautomation as auto  # type: ignore[import-untyped]

    def _runner() -> None:
        with auto.UIAutomationInitializerInThread():
            try:
                ctrl.GetInvokePattern().Invoke()
            except Exception:
                pass

    threading.Thread(target=_runner, daemon=True).start()


def _wait_for_win32_file_dialog(pid: int, *, timeout_s: float) -> Any | None:
    """Poll for a native ``#32770`` Open/Save dialog owned by ``pid`` until ``timeout_s``."""
    import uiautomation as auto  # type: ignore[import-untyped]

    deadline = time.time() + timeout_s
    while time.time() < deadline:
        for meta in enumerate_satellite_hwnds():
            if meta["pid"] == pid and meta["class_name"] == SELECTORS.win32_file_dialog_class:
                try:
                    return auto.ControlFromHandle(meta["hwnd"])
                except Exception:
                    continue
        time.sleep(0.25)
    return None


def _fill_and_submit_file_dialog(dlg: Any, file_path: str, *, is_save: bool) -> dict[str, Any]:
    """Populate the filename edit box in a Win32 ``#32770`` dialog and submit it."""
    edit = dlg.EditControl(searchDepth=7, AutomationId="1001" if is_save else "1148")
    if not edit.Exists(0.4, 0):
        edit = dlg.EditControl(searchDepth=7, AutomationId="1148" if is_save else "1001")
    if not edit.Exists(0.4, 0):
        # Language-independent Win32 Edit control inside the filename ComboBox
        edit = dlg.EditControl(searchDepth=7, ClassName="Edit")
    if not edit.Exists(0.4, 0):
        edit = dlg.EditControl(searchDepth=7, Name="File name:")
    if not edit.Exists(0.4, 0):
        dlg.SendKeys("{Esc}")
        return {"ok": False, "error": "Filename EditControl not found in Win32 file dialog."}

    edit.GetValuePattern().SetValue(file_path)
    time.sleep(0.25)

    # Note: In IFileOpenDialog, IDOK ('1') is a SplitButtonControl with ClassName='Button'
    ok_btn = dlg.Control(searchDepth=3, ClassName="Button", AutomationId="1")
    if ok_btn.Exists(0.4, 0) and ok_btn.ControlTypeName == "ButtonControl":
        try:
            ok_btn.GetInvokePattern().Invoke()
            return {"ok": True}
        except Exception:
            pass

    edit.SetFocus()
    edit.SendKeys("{Enter}")
    return {"ok": True}


def _click_toolbar_ratio(main_ctrl: Any, toolbar_id: str, tool_key: str) -> bool:
    """Click a floating ``QQuickWidget`` toolbar icon by its verified relative coordinates."""
    import uiautomation as auto  # type: ignore[import-untyped]

    ratios = (
        SELECTORS.left_tool_ratios if toolbar_id == SELECTORS.left_toolbar_id else SELECTORS.top_tool_ratios
    )
    match = next(((rx, ry) for key, rx, ry in ratios if key == tool_key), None)
    if match is None:
        return False

    bar = main_ctrl.Control(searchDepth=5, AutomationId=toolbar_id)
    if not bar.Exists(1.0, 0):
        return False
    rect = bar.BoundingRectangle
    width = rect.right - rect.left
    height = rect.bottom - rect.top
    if width <= 20 or height <= 20:
        return False

    main_ctrl.SetActive()
    time.sleep(0.15)
    x = int(rect.left + width * match[0])
    y = int(rect.top + height * match[1])
    auto.Click(x, y)
    return True


def _list_part_tree_items(
    tree_ctrl: Any,
    *,
    catalog: LocaleCatalog | None = None,
) -> list[tuple[str, Any]]:
    """Return ``(part_name, tree_item_control)`` pairs excluding platform section headers."""
    cat = catalog or ENGLISH_CATALOG
    items: list[tuple[str, Any]] = []
    for child in tree_ctrl.GetChildren():
        if child.ControlTypeName != "TreeItemControl":
            continue
        name = (child.Name or "").strip()
        if not name or _is_platform_tree_header(name, cat) or cat.matches(name, "tree_outside"):
            continue
        items.append((name, child))
    return items


def _match_tree_item(
    items: Sequence[tuple[str, Any]],
    part_name: str,
) -> tuple[str, Any] | None:
    """Match a part by exact name, substring, or first item when ``part_name`` is empty."""
    needle = part_name.strip().lower()
    if not needle:
        return items[0] if items else None
    for name, ctrl in items:
        if name.lower() == needle:
            return name, ctrl
    for name, ctrl in items:
        if needle in name.lower():
            return name, ctrl
    return None


def _invoke_part_context_action(
    main_ctrl: Any,
    item_ctrl: Any,
    action_label: str | Sequence[str],
    *,
    async_invoke: bool = False,
) -> bool:
    """Right-click a Part List item and invoke a named action from SatelLite's ``UtekMenu``."""
    labels = (action_label,) if isinstance(action_label, str) else tuple(action_label)
    item_ctrl.RightClick(simulateMove=False)
    time.sleep(0.35)
    for child in main_ctrl.GetChildren():
        if child.ClassName == SELECTORS.context_menu_class:
            for lbl in labels:
                mi = child.MenuItemControl(searchDepth=3, Name=lbl)
                if mi.Exists(0.25, 0):
                    if async_invoke:
                        _invoke_async(mi)
                    else:
                        mi.GetInvokePattern().Invoke()
                    return True
    # Also check top-level popup menu windows owned by SatelLite PID
    import uiautomation as auto  # type: ignore[import-untyped]

    for hw in enumerate_satellite_hwnds():
        if hw["class_name"] == SELECTORS.context_menu_class:
            menu = auto.ControlFromHandle(hw["hwnd"])
            if menu is not None:
                for lbl in labels:
                    mi = menu.MenuItemControl(searchDepth=3, Name=lbl)
                    if mi.Exists(0.25, 0):
                        if async_invoke:
                            _invoke_async(mi)
                        else:
                            mi.GetInvokePattern().Invoke()
                        return True
    main_ctrl.SendKeys("{Esc}")
    return False


def _delete_single_tree_item(
    main_ctrl: Any,
    item_ctrl: Any,
    *,
    catalog: LocaleCatalog | None = None,
) -> None:
    """Delete one part via context menu or ``Delete`` key, confirming any delete dialog."""
    cat = catalog or resolve_active_catalog(main_ctrl=main_ctrl)
    if not _invoke_part_context_action(
        main_ctrl, item_ctrl, cat.labels("ctx_delete"), async_invoke=True
    ):
        item_ctrl.Click(simulateMove=False)
        time.sleep(0.15)
        main_ctrl.SendKeys("{Del}")

    # Confirm DialogDeleteParts / MessageBoxDialog if deleting a supported model prompts confirmation
    time.sleep(0.35)
    confirm_labels = (
        *cat.labels("btn_yes"),
        *cat.labels("btn_ok"),
        *cat.labels("btn_confirm"),
        *cat.labels("ctx_delete"),
    )
    for child in main_ctrl.GetChildren():
        if child.ClassName in ("DialogDeleteParts", "VoxMessageBox"):
            btn, _ = _find_button_any(child, confirm_labels, search_depth=10)
            if btn is not None:
                btn.GetInvokePattern().Invoke()
                time.sleep(0.3)
                return


def _wait_for_child_panel(main_ctrl: Any, panel_id: str, *, timeout_s: float) -> Any | None:
    """Poll until a child tool panel matching ``panel_id`` appears under ``main_ctrl``."""
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        panel = main_ctrl.Control(searchDepth=4, AutomationId=panel_id)
        if panel.Exists(0.2, 0):
            return panel
        time.sleep(0.25)
    return None


def _close_subpanel_if_open(main_ctrl: Any, panel_id: str, close_suffix: str) -> None:
    """Close a floating Prepare tool panel (e.g., ``BottomPlane`` or ``2DNesting``) if visible."""
    panel = main_ctrl.Control(searchDepth=4, AutomationId=panel_id)
    if not panel.Exists(0.15, 0):
        return
    close_btn = _find_by_id_suffix(panel, close_suffix)
    if close_btn is not None:
        try:
            close_btn.GetInvokePattern().Invoke()
            time.sleep(0.25)
            return
        except Exception:
            pass
    panel.SendKeys("{Esc}")
    time.sleep(0.2)


def _wait_until_no_blocking_modals(
    main_ctrl: Any,
    pid: int,
    *,
    min_wait_s: float,
    timeout_s: float,
) -> None:
    """Wait ``min_wait_s`` and then poll until no blocking progress/modal dialogs remain."""
    time.sleep(min_wait_s)
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if not inspect_open_dialogs(main_ctrl, pid):
            return
        time.sleep(0.4)


def _extract_export_dialog_print_time(
    complete_dlg: Any,
    *,
    catalog: LocaleCatalog | None = None,
) -> str | None:
    """Extract the estimated print time string shown inside ``DialogVDTComplete``."""
    cat = catalog or ENGLISH_CATALOG
    labels = [
        (c.Name or "").strip()
        for c in _walk_descendants(complete_dlg, max_depth=8)
        if c.ControlTypeName == "TextControl" and (c.Name or "").strip()
    ]
    candidates = [
        strip_label_colon(lbl).lower()
        for lbl in cat.labels("label_estimated_print_time", include_stripped_colon=True)
    ]
    for idx, text in enumerate(labels[:-1]):
        norm = strip_label_colon(text).lower()
        if any(cand and cand in norm for cand in candidates):
            return labels[idx + 1]
    return None


def _walk_descendants(root_ctrl: Any, *, max_depth: int, _depth: int = 0) -> list[Any]:
    """Collect descendant UIA controls beneath ``root_ctrl`` up to ``max_depth``."""
    out: list[Any] = []
    if _depth > max_depth:
        return out
    try:
        children = root_ctrl.GetChildren()
    except Exception:
        return out
    for c in children:
        out.append(c)
        if _depth < max_depth:
            out.extend(_walk_descendants(c, max_depth=max_depth, _depth=_depth + 1))
    return out


def _find_child_by_class(root_ctrl: Any, class_name: str, *, max_depth: int) -> Any | None:
    """Return the first descendant UIA control whose ``ClassName`` equals ``class_name``."""
    for c in _walk_descendants(root_ctrl, max_depth=max_depth):
        try:
            if c.ClassName == class_name:
                return c
        except Exception:
            continue
    return None


def _find_all_by_class(root_ctrl: Any, class_name: str, *, max_depth: int = 16) -> list[Any]:
    """Return all descendant UIA controls whose ``ClassName`` equals ``class_name``."""
    matches: list[Any] = []
    for c in _walk_descendants(root_ctrl, max_depth=max_depth):
        try:
            if c.ClassName == class_name:
                matches.append(c)
        except Exception:
            continue
    return matches


def _find_remote_print_dialog(main_ctrl: Any) -> Any | None:
    """Locate an open ``VoxNetManager::ManageDeviceDialog`` under ``main_ctrl`` or top-level."""
    import uiautomation as auto  # type: ignore[import-untyped]

    dlg = main_ctrl.WindowControl(searchDepth=3, ClassName=SELECTORS.remote_print_dialog_class)
    if dlg.Exists(0.15, 0):
        return dlg
    for hw in enumerate_satellite_hwnds():
        if hw["class_name"] == SELECTORS.remote_print_dialog_class:
            try:
                ctrl = auto.ControlFromHandle(hw["hwnd"])
                if ctrl is not None:
                    return ctrl
            except Exception:
                continue
    return None


def _close_remote_print_dialog(dlg: Any) -> bool:
    """Close ``VoxNetManager::ManageDeviceDialog`` via its ``CloseBtn`` or Escape."""
    close_btn = _find_by_id_suffix(dlg, SELECTORS.remote_print_close_btn_suffix, max_depth=12)
    if close_btn is not None:
        try:
            close_btn.GetInvokePattern().Invoke()
            time.sleep(0.35)
            return True
        except Exception:
            pass
    try:
        dlg.SendKeys("{Esc}")
        time.sleep(0.35)
        return True
    except Exception:
        return False


def _clear_remote_device_selection(dlg: Any) -> None:
    """Uncheck any currently selected rows in ``VoxNetManager::ManageDeviceDialog``."""
    del_btn = _find_by_id_suffix(dlg, SELECTORS.remote_print_del_btn_suffix, max_depth=12)
    all_chk = _find_by_id_suffix(dlg, SELECTORS.remote_print_all_chk_suffix, max_depth=12)
    if del_btn is None or not del_btn.IsEnabled or all_chk is None:
        return
    try:
        state = int(all_chk.GetTogglePattern().ToggleState)
        if state == 1:
            all_chk.GetTogglePattern().Toggle()
            time.sleep(0.25)
        else:
            # Partial selection: toggle All ON then OFF to guarantee 0 checked rows
            all_chk.GetTogglePattern().Toggle()
            time.sleep(0.2)
            all_chk.GetTogglePattern().Toggle()
            time.sleep(0.25)
    except Exception:
        pass


def _get_remote_device_table_rows(table_ctrl: Any) -> list[list[Any]]:
    """Group ``DataItemControl`` cells inside ``DeviceListTableView`` into ordered rows."""
    rows_map: dict[int, list[tuple[int, Any]]] = {}
    try:
        children = table_ctrl.GetChildren()
    except Exception:
        return []
    for ch in children:
        try:
            if ch.ControlTypeName != "DataItemControl":
                continue
            gi = ch.GetGridItemPattern()
            rows_map.setdefault(int(gi.Row), []).append((int(gi.Column), ch))
        except Exception:
            continue
    return [
        [cell for _, cell in sorted(rows_map[r], key=lambda item: item[0])]
        for r in sorted(rows_map)
    ]


def _match_known_device(devices: Sequence[NetworkDevice], query: str) -> NetworkDevice | None:
    """Match a device query against ``devices.json`` entries by exact then substring match."""
    needle = query.strip().lower()
    if not needle:
        return None
    fields = ("name", "serial_number", "ip", "device_id", "model")
    for dev in devices:
        for field in fields:
            if dev[field].lower() == needle:
                return dev
    matches = [
        dev for dev in devices if any(needle in dev[field].lower() for field in fields)
    ]
    return matches[0] if len(matches) == 1 else None


def _text_matches_any(haystack: str, candidates: Sequence[str]) -> bool:
    """Return ``True`` if any non-empty candidate substring appears case-insensitively in ``haystack``."""
    low = haystack.lower()
    for cand in candidates:
        clean = cand.strip().lower()
        if not clean:
            continue
        # Strip Qt printf placeholders like %1 before matching
        prefix = clean.split("%1", 1)[0].strip()
        if prefix and prefix in low:
            return True
    return False


def _handle_remote_print_modals(
    main_ctrl: Any,
    pid: int,
    *,
    catalog: LocaleCatalog,
    confirm_print_prompt: bool,
    overwrite_existing: bool,
) -> dict[str, Any]:
    """Inspect and handle confirmation, overwrite, success, or error modals during remote print."""
    other_modals = [
        d
        for d in inspect_open_dialogs(main_ctrl, pid)
        if d.get("class_name") != SELECTORS.remote_print_dialog_class
    ]
    if not other_modals:
        return {"action": "none"}

    modal = other_modals[0]
    body_text = " ".join(
        part for part in (modal.get("title", ""), modal.get("text", "")) if part
    ).strip()
    buttons = modal.get("buttons", [])
    buttons_lower = {b.strip().lower() for b in buttons}

    # 1. Success toast / completion dialog
    if _text_matches_any(body_text, catalog.labels("remote_send_success")):
        ok_labels = (*catalog.labels("btn_ok"), *catalog.labels("btn_confirm"))
        _click_child_modal_button(main_ctrl, ok_labels)
        return {"action": "completed", "message": body_text}

    # 2. Overwrite existing file prompt
    if _text_matches_any(body_text, catalog.labels("remote_overwrite_prompt")) or "overwrite" in body_text.lower():
        if overwrite_existing:
            yes_labels = (
                *catalog.labels("btn_yes"),
                *catalog.labels("btn_ok"),
                *catalog.labels("btn_confirm"),
            )
            if _click_child_modal_button(main_ctrl, yes_labels):
                return {"action": "confirmed_overwrite"}
        return {
            "action": "error",
            "error": (
                "A file with the same name already exists on the printer. "
                "Pass overwrite_existing=True to overwrite or dismiss the dialog manually."
            ),
            "dialogs": other_modals,
        }

    # 3. Pre-print preparation confirmation prompt ("Print Now")
    print_now_labels = catalog.labels("remote_print_now")
    has_print_now_btn = any(lbl.lower() in buttons_lower for lbl in print_now_labels)
    is_prep_prompt = has_print_now_btn or _text_matches_any(
        body_text, catalog.labels("remote_prep_prompt")
    )
    if is_prep_prompt:
        if confirm_print_prompt:
            confirm_labels = (
                *print_now_labels,
                *catalog.labels("btn_ok"),
                *catalog.labels("btn_yes"),
                *catalog.labels("btn_confirm"),
            )
            if _click_child_modal_button(main_ctrl, confirm_labels):
                return {"action": "confirmed_print_prompt"}
        return {
            "action": "awaiting_confirmation",
            "message": (
                "SatelLite is awaiting pre-print confirmation. Confirm the build plate and "
                "release film are ready, then call satellite_dismiss_dialog(button_name='Print Now')."
            ),
            "dialogs": other_modals,
        }

    # 4. Any error, busy, or unexpected modal
    return {
        "action": "error",
        "error": f"Remote printing was interrupted by a dialog: {body_text or modal.get('class_name')}",
        "dialogs": other_modals,
    }


def _click_child_modal_button(main_ctrl: Any, candidate_labels: Sequence[str]) -> bool:
    """Click the first matching button inside an open non-ManageDeviceDialog modal."""
    import uiautomation as auto  # type: ignore[import-untyped]

    for child in main_ctrl.GetChildren():
        try:
            cls = child.ClassName or ""
            if (
                cls == "MainWindowFrame"
                or cls in NON_BLOCKING_PANEL_CLASSES
                or cls == SELECTORS.remote_print_dialog_class
            ):
                continue
            if child.ControlTypeName == "WindowControl":
                btn, _ = _find_button_any(child, candidate_labels, search_depth=10)
                if btn is not None and btn.IsEnabled:
                    btn.GetInvokePattern().Invoke()
                    time.sleep(0.4)
                    return True
        except Exception:
            continue

    # Fallback: check top-level modal windows owned by SatelLite (excluding ManageDeviceDialog)
    for hw in enumerate_satellite_hwnds():
        if hw["class_name"] in KNOWN_MODAL_CLASSES and hw["class_name"] != SELECTORS.remote_print_dialog_class:
            try:
                dlg = auto.ControlFromHandle(hw["hwnd"])
                if dlg is not None:
                    btn, _ = _find_button_any(dlg, candidate_labels, search_depth=8)
                    if btn is not None and btn.IsEnabled:
                        btn.GetInvokePattern().Invoke()
                        time.sleep(0.4)
                        return True
            except Exception:
                continue
    return False


def _find_by_id_suffix(root_ctrl: Any, suffix: str, *, max_depth: int = 16) -> Any | None:
    """Return the first descendant UIA control whose ``AutomationId`` ends with ``suffix``."""
    for c in _walk_descendants(root_ctrl, max_depth=max_depth):
        try:
            if (c.AutomationId or "").endswith(suffix):
                return c
        except Exception:
            continue
    return None


__all__ = [
    "PLACEMENT_KEY_MAP",
    "PLACEMENT_RADIO_MAP",
    "SUPPORTED_IMPORT_EXTENSIONS",
    "apply_auto_supports",
    "dismiss_modal_dialog",
    "export_sliced_file",
    "import_model_file",
    "manage_plate_parts",
    "orient_and_arrange_parts",
    "remote_print_sliced_file",
    "run_cavity_check",
    "save_project_file",
    "select_printer_profile",
    "select_resin_profile",
    "trigger_slice",
]
