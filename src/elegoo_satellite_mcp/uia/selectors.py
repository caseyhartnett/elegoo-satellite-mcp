"""Versioned Windows UIA selector registry for ELEGOO SatelLite (v1.0.2.x / VoxelDance 4.1).

Isolating all ``AutomationId`` values, Qt ``ClassName`` identifiers, canonical English
fallback labels, and floating ``QQuickWidget`` toolbar ratios in one module lets
contributors update support for future SatelLite releases in a single file using
``scripts/probe_uia.py``. Runtime localization across all 18 SatelLite UI languages is
handled by :mod:`elegoo_satellite_mcp.uia.i18n`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

SATELLITE_SELECTOR_VERSION: Final[str] = "1.0.2.x"


@dataclass(frozen=True)
class SatelLiteSelectors:
    """Verified UIA identifiers and toolbar ratios for ELEGOO SatelLite v1.0.2.43.

    Attributes:
        main_window_class: Top-level Win32 class name for SatelLite's main window.
        ribbon_tabs: Canonical English ribbon tab names in left-to-right order.
        left_tool_ratios: ``(tool_key, x_ratio, y_ratio)`` click targets relative to
            the floating ``prepareFuncWidget`` vertical toolbar bounding box.
        top_tool_ratios: ``(tool_key, x_ratio, y_ratio)`` click targets relative to
            the floating ``centreFuncWgt`` horizontal toolbar bounding box.
    """

    # Top-level & core containers
    main_window_class: str = "WindowClass"
    main_frame_id: str = "MainWidget"
    title_bar_id: str = "MainWidget.MianWindowTitlebar"
    title_label_id: str = "MainWidget.MianWindowTitlebar.TitleContent"
    quick_access_btn_class: str = "VoxRibbonToolButtonQuickAccess"
    ribbon_bar_id: str = "MainWidget.MainWindow.VoxRibbonBar"

    # Top-left application menu (ElegooMenu), Preferences, and Resin Calibration dialogs
    app_menu_id: str = "MainWidget.MainWindow.preference"
    app_menu_class: str = "ElegooMenu"
    preferences_dialog_id: str = "MainWidget.MainWindow.ElegooOptionsDialog"
    preferences_dialog_class: str = "OptionsDialogBase"
    preferences_general_page_class: str = "OptionsPageGeneralBase"
    preferences_display_page_class: str = "OptionsDisplayPageBase"
    preferences_advanced_page_class: str = "OptionsDialogPage"
    resin_calibration_dialog_id: str = "MainWidget.MainWindow.ResinCalibrationDialog"
    resin_calibration_dialog_class: str = "VoxStart::ResinCalibrationDialog"

    # Ribbon tab action names
    tab_start: str = "Start"
    tab_prepare: str = "Prepare"
    tab_preview: str = "Preview"
    tab_device: str = "Device"
    ribbon_tabs: tuple[str, ...] = ("Start", "Prepare", "Preview", "Device")

    # Prepare tab docks & widgets
    part_list_dock_id: str = "MainWidget.MainWindow.PartListDock"
    basic_info_class: str = "ELEGOO::BasicInfoDockWidget"
    action_combo_class: str = "ELEGOO::ActionComboBox"
    support_dock_class: str = "ELEGOO::ELEGOODockSupportWidget"
    mesh_tree_class: str = "ELEGOO::ElegooMeshTreeView"
    model_check_class: str = "Elegoo::WidgetModelCheck"
    collision_check_class: str = "Elegoo::WidgetCollisionCheck"
    combo_box_class: str = "VoxComboBox"
    push_button_class: str = "ElegooPushButton"

    # Common floating sub-panel close button suffix
    panel_close_btn_suffix: str = ".widgetTitle.ButtonClose"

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

    # Transform sub-panels (Move, Rotate, Scale, Mirror, Duplicate, Measure)
    move_panel_id: str = "MainWidget.MainWindow.TranslateParts"
    move_class: str = "DockWidgetTranslationPart"
    move_apply_btn_suffix: str = ".widgetMain.apply"
    move_place_plate_btn_suffix: str = ".widgetMain.pb_platfrom"
    move_center_btn_suffix: str = ".widgetMain.pb_center"

    rotate_panel_id: str = "MainWidget.MainWindow.RotateParts"
    rotate_class: str = "DockWidgetRotatePart"
    rotate_clear_btn_suffix: str = ".widgetMain.buttonClearRotation"
    rotate_apply_btn_suffix: str = ".widgetMain.apply"

    scale_panel_id: str = "MainWidget.MainWindow.ScaleParts"
    scale_class: str = "DockWidgetScalePart"
    scale_fit_btn_suffix: str = ".widgetMain.scale2Fit"
    scale_apply_btn_suffix: str = ".widgetMain.apply"

    mirror_panel_id: str = "MainWidget.MainWindow.MirrorParts"
    mirror_class: str = "DockWidgetMirrorPart"
    mirror_apply_btn_suffix: str = ".widgetMain.apply"

    duplicate_panel_id: str = "MainWidget.MainWindow.DuplicateParts"
    duplicate_class: str = "DockWidgetDuplicatePart"
    duplicate_confirm_btn_suffix: str = ".widgetMain.confirm"

    measure_panel_id: str = "MainWidget.MainWindow.DialogMeasureParts"
    measure_class: str = "DockWidgetMeasurement"
    measure_type_combo_suffix: str = ".widgetMain.widgetWrap.comboBoxType"
    measure_reset_btn_suffix: str = ".widgetMain.clear_Info"
    measure_apply_btn_suffix: str = ".widgetMain.dcancel_Info"

    # Top-toolbar mesh prep sub-panels (Hollow, Holes/Perforator, Repair, Label, Boolean, Cut)
    hollow_panel_id: str = "MainWidget.MainWindow.HollowParts"
    hollow_class: str = "DialogInfill"
    hollow_infill_chk_suffix: str = ".widgetMain.wgt_fill.useHatch"
    hollow_infill_type_suffix: str = ".widgetMain.wgt_fill.widgetWrap.cbx_structType"
    hollow_infill_size_suffix: str = ".val_size"
    hollow_support_radius_suffix: str = ".ld_radio"
    hollow_confirm_btn_suffix: str = ".widgetMain.confirm"

    holes_panel_id: str = "MainWidget.MainWindow.dockPerf"
    holes_class: str = "DockWidgetPerf"
    holes_remove_chk_suffix: str = ".widgetMain.widgetRemoveHole.checkBoxRemoveHole"
    holes_apply_btn_suffix: str = ".widgetMain.apply"

    repair_panel_id: str = "MainWidget.MainWindow.AutomaticFix"
    repair_class: str = "DialogAutoRepair"
    repair_ok_btn_suffix: str = ".widgetMain.buttonOk"

    label_panel_id: str = "MainWidget.MainWindow.LabelingDialog"
    label_class: str = "DialogWidgetLabeling"
    label_part_name_btn_suffix: str = ".widgetMain.pb_partName"
    label_bold_btn_suffix: str = ".widgetMain.widgetFontButton.BoldBtn"
    label_italic_btn_suffix: str = ".widgetMain.widgetFontButton.ItalicBtn"
    label_left_btn_suffix: str = ".widgetMain.widgetFontButton.LeftBtn"
    label_center_btn_suffix: str = ".widgetMain.widgetFontButton.CenterBtn"
    label_right_btn_suffix: str = ".widgetMain.widgetFontButton.RightBtn"
    label_confirm_btn_suffix: str = ".widgetMain.confirm"

    boolean_panel_id: str = "MainWidget.MainWindow.DialogBoolean"
    boolean_class: str = "DialogBoolean"
    boolean_switch_btn_suffix: str = ".widgetMain.switchBtn"
    boolean_unite_btn_suffix: str = ".widgetMain.UniteBtn"
    boolean_sub_ab_btn_suffix: str = ".widgetMain.SubtractAFromBBtn"
    boolean_sub_ba_btn_suffix: str = ".widgetMain.SubtractBFromABtn"
    boolean_intersect_btn_suffix: str = ".widgetMain.IntersectBtn"
    boolean_apply_btn_suffix: str = ".widgetMain.pb_apply"

    cut_panel_id: str = "MainWidget.MainWindow.SectionCut"
    cut_class: str = "Freecut::DialogSectioncutEctype"
    cut_btn_x_suffix: str = ".widgetMain.transWdg.widgetLeft.bt_X"
    cut_btn_y_suffix: str = ".widgetMain.transWdg.widgetLeft.bt_Y"
    cut_btn_z_suffix: str = ".widgetMain.transWdg.widgetLeft.bt_Z"
    cut_offset_x_suffix: str = ".le_cX"
    cut_offset_y_suffix: str = ".le_cY"
    cut_offset_z_suffix: str = ".le_cZ"
    cut_angle_x_suffix: str = ".le_angleX"
    cut_angle_y_suffix: str = ".le_angleY"
    cut_angle_z_suffix: str = ".le_angleZ"
    cut_reset_btn_suffix: str = ".widgetMain.transWdg.reset"
    cut_apply_btn_suffix: str = ".widgetMain.transWdg.pb_ok"

    # Support mode & Advanced Mode (Elegoo::DialogSupportParamInTabPrepare)
    support_advanced_class: str = "Elegoo::DialogSupportParamInTabPrepare"
    label_advanced_mode: str = "Advanced Mode"
    label_support_confirm: str = "Confirm"
    label_generate_auto_support: str = "Generate Auto Support"
    label_delete_all_supports: str = "Delete All Supports"
    label_support_back: str = "Back"

    # Edit Printer / Resin / Slice Parameters page (Start -> DeviceInfoWidget)
    device_info_param_class: str = "VoxStart::DeviceInfo_Central_ParamWidget"
    device_info_widget_class: str = "VoxStart::DeviceInfoWidget"
    device_info_apply_btn_suffix: str = ".buttonApply"
    device_info_cancel_btn_suffix: str = ".buttonCancel"
    device_info_back_btn_suffix: str = ".buttonBack"

    # Device tab (VoxNetManager)
    net_manager_main_class: str = "VoxNetManager::MainWidget"
    device_detail_class: str = "VoxNetManager::DeviceDetailWidget"

    # Collision Detection labels inside Elegoo::WidgetCollisionCheck
    label_start_detection: str = "Start Detection"
    label_remove_collision: str = "Remove Collision"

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
    remote_print_btn_id: str = (
        "MainWidget.MainWindow.SliceOperationDock.SliceOperationDock."
        "DIALOGSCROLLAREA.qt_scrollarea_viewport.ScrollViewportDock."
        "SettingsWidget.widgetButtons.NetworkSendingBtn"
    )
    remote_print_btn_suffix: str = ".widgetButtons.NetworkSendingBtn"
    remote_print_tips_suffix: str = ".widgetButtons.LabelNetWorkSendingTips"
    remote_print_btn_label: str = "Remote printing"

    # Remote Printing device selection modal (VoxNetManager::ManageDeviceDialog)
    remote_print_dialog_id: str = "MainWidget.MainWindow.ManageDeviceDialog"
    remote_print_dialog_class: str = "VoxNetManager::ManageDeviceDialog"
    remote_print_refresh_btn_suffix: str = ".DeviceInfoWidgetBarWidget.RefreshBtn"
    remote_print_close_btn_suffix: str = ".DeviceInfoWidgetBarWidget.CloseBtn"
    remote_print_lan_btn_suffix: str = ".ModelBtnWidget.LanModeBtn"
    remote_print_wan_btn_suffix: str = ".ModelBtnWidget.WanModeBtn"
    remote_print_all_chk_suffix: str = ".OptionWidget.AllCheckBox"
    remote_print_del_btn_suffix: str = ".OptionWidget.DelBtn"
    remote_print_search_edit_suffix: str = ".widgetMainElegooWidgetSearch.m_lineEditSearch"
    remote_print_search_clear_suffix: str = ".widgetMainElegooWidgetSearch.pushButtonRight"
    remote_print_table_class: str = "VoxNetManager::DeviceListTableView"
    remote_print_table_suffix: str = ".DeviceDisplayModelStackedWidget.DeviceListTableView"
    remote_print_print_now_suffix: str = ".AddDeviceWidget.PrintRBtn"
    remote_print_send_only_suffix: str = ".AddDeviceWidget.SendFileRBtn"
    remote_print_send_btn_suffix: str = ".AddDeviceWidget.SendFileBtn"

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


SELECTORS: Final[SatelLiteSelectors] = SatelLiteSelectors()

__all__ = ["SATELLITE_SELECTOR_VERSION", "SELECTORS", "SatelLiteSelectors"]
