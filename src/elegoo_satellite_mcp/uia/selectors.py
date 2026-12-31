"""Versioned Windows UIA selector registry for ELEGOO SatelLite (v1.0.2.x / VoxelDance 4.1).

Isolating all AutomationIds, ClassNames, English labels, and toolbar ratios in one file
allows contributors to support future SatelLite releases with a 1-file update using
`scripts/probe_uia.py`.
"""

from __future__ import annotations

from dataclasses import dataclass

SATELLITE_SELECTOR_VERSION = "1.0.2.x"


@dataclass(frozen=True)
class SatelLiteSelectors:
    """Verified UIA identifiers for ELEGOO SatelLite v1.0.2.43."""

    # Top-level & core containers
    main_window_class: str = "WindowClass"
    main_frame_id: str = "MainWidget"
    title_bar_id: str = "MainWidget.MianWindowTitlebar"
    title_label_id: str = "MainWidget.MianWindowTitlebar.TitleContent"
    ribbon_bar_id: str = "MainWidget.MainWindow.VoxRibbonBar"

    # Ribbon tab action names
    tab_start: str = "Start"
    tab_prepare: str = "Prepare"
    tab_preview: str = "Preview"
    tab_device: str = "Device"
    ribbon_tabs: tuple[str, ...] = ("Start", "Prepare", "Preview", "Device")

    # Prepare tab docks & widgets
    part_list_dock_id: str = "MainWidget.MainWindow.PartListDock"
    basic_info_class: str = "ELEGOO::BasicInfoDockWidget"
    support_dock_class: str = "ELEGOO::ELEGOODockSupportWidget"
    mesh_tree_class: str = "ELEGOO::ElegooMeshTreeView"
    model_check_class: str = "Elegoo::WidgetModelCheck"
    combo_box_class: str = "VoxComboBox"
    push_button_class: str = "ElegooPushButton"

    # Prepare tool sub-panels (DockWidgetBottomPlane, Dialog2dNest)
    bottom_plane_panel_id: str = "MainWidget.MainWindow.BottomPlane"
    bottom_plane_class: str = "DockWidgetBottomPlane"
    bottom_plane_auto_radio_suffix: str = ".widgetMain.ratioBtn_AutoMode"
    bottom_plane_apply_btn_suffix: str = ".widgetMain.apply"
    bottom_plane_close_btn_suffix: str = ".widgetTitle.ButtonClose"

    arrange_panel_id: str = "MainWidget.MainWindow.2DNesting"
    arrange_class: str = "Dialog2dNest"
    arrange_confirm_btn_suffix: str = ".widgetMain.confirm"
    arrange_close_btn_suffix: str = ".widgetTitle.ButtonClose"

    # Support mode buttons inside ELEGOODockSupportWidget
    label_generate_auto_support: str = "Generate Auto Support"
    label_delete_all_supports: str = "Delete All Supports"
    label_support_back: str = "Back"

    # Floating QQuickWidget toolbars on Prepare tab
    left_toolbar_id: str = "MainWidget.MainWindow.prepareFuncWidget"
    top_toolbar_id: str = "MainWidget.centreFuncWgt"

    # Part List tree anchor items
    tree_platform_prefix: str = "Platform #"
    tree_outside_label: str = "Outside"

    # English display labels inside BasicInfoDockWidget & WidgetModelCheck
    label_printer: str = "Printer"
    label_resin: str = "Resin"
    label_build_plate_size: str = "Build Plate Size"
    label_volume: str = "Volume"
    label_weight: str = "Weight"
    label_layers: str = "Layers"
    label_layer_thickness: str = "Layer Thickness"
    label_print_time: str = "Print Time"
    label_price: str = "Price"
    label_all_info: str = "All Information"
    label_cavity_check: str = "Cavity Check"
    label_collision_detection: str = "Collision \nDetection"
    label_start_check: str = "Start Check"
    label_auto_remove: str = "Auto remove"
    label_drilling1: str = "Drilling1"
    label_slice: str = "Slice"

    # Preview tab SliceOperationDock AutomationIds (language-independent!)
    slice_dock_id: str = "MainWidget.MainWindow.SliceOperationDock"
    preview_device_text_suffix: str = ".AllProjectWidget.DeviceTextLabel"
    preview_resin_text_suffix: str = ".AllProjectWidget.ResinTextLabel"
    preview_layers_text_suffix: str = ".AllProjectWidget.LayerCountTextLabel"
    preview_thickness_text_suffix: str = ".AllProjectWidget.LayerThicknessTextLabel"
    preview_all_info_btn_suffix: str = ".AllProjectWidget.AllProjectExpansionBtn"
    save_slice_btn_id: str = (
        "MainWidget.MainWindow.SliceOperationDock.SliceOperationDock."
        "DIALOGSCROLLAREA.qt_scrollarea_viewport.ScrollViewportDock."
        "SettingsWidget.widgetButtons.SaveSliceFileBtn"
    )
    save_slice_btn_label: str = "Save Slice File"

    # Modal dialogs
    export_complete_dialog_id: str = "MainWidget.MainWindow.DlgVDTComplete"
    export_complete_class: str = "DialogVDTComplete"
    message_box_id: str = "MainWidget.MainWindow.MessageBoxDialog"
    message_box_class: str = "VoxMessageBox"
    error_report_dialog_id: str = "MainWidget.MainWindow.CustomReportDialog"
    error_report_class: str = "CustomInfoDialog"
    context_menu_class: str = "UtekMenu"
    win32_file_dialog_class: str = "#32770"

    # Relative click centers (x_ratio, y_ratio) on `prepareFuncWidget` (left vertical bar)
    # Verified visually against 1280x720 and 3440x1400 captures.
    left_tool_ratios: tuple[tuple[str, float, float], ...] = (
        ("import", 0.38, 0.072),
        ("on_plate", 0.38, 0.200),
        ("move", 0.38, 0.305),
        ("rotate", 0.38, 0.412),
        ("scale", 0.38, 0.518),
        ("mirror", 0.38, 0.623),
        ("duplicate", 0.38, 0.728),
        ("arrange", 0.38, 0.835),
        ("measure", 0.38, 0.941),
    )

    # Relative click centers (x_ratio, y_ratio) on `centreFuncWgt` (top horizontal bar)
    top_tool_ratios: tuple[tuple[str, float, float], ...] = (
        ("hollow", 0.084, 0.28),
        ("holes", 0.188, 0.28),
        ("repair", 0.292, 0.28),
        ("support", 0.396, 0.28),
        ("label", 0.500, 0.28),
        ("boolean", 0.604, 0.28),
        ("cut", 0.708, 0.28),
        ("merge", 0.812, 0.28),
        ("split", 0.916, 0.28),
    )


SELECTORS = SatelLiteSelectors()
