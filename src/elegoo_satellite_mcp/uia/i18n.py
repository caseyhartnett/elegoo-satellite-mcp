"""Runtime multi-language UIA catalog for ELEGOO SatelLite.

Loads ELEGOO SatelLite's locally installed ``Language_*.qm`` translation packs
at runtime and auto-detects the active UI language by fingerprinting the visible
``VoxRibbonBar`` tab labels (unique across all 18 shipped packs). Provides
bidirectional translation between canonical English MCP identifiers and localized
Qt widget labels so users can run SatelLite in any supported language.
"""

from __future__ import annotations

import os
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

from elegoo_satellite_mcp.config import (
    AppConfig,
    list_language_qm_files,
    read_satellite_language_setting,
)
from elegoo_satellite_mcp.uia.qm import parse_qm_file, strip_label_colon

# Maps SatelLite's `Language_<stem>.qm` filename stem to BCP-47 language tag
QM_STEM_TO_LANG: Final[dict[str, str]] = {
    "Language_Chn": "zh-CN",
    "Language_Chn_T": "zh-TW",
    "Language_Cz": "cs",
    "Language_De": "de",
    "Language_Eng": "en",
    "Language_Fr": "fr",
    "Language_Id": "id",
    "Language_It": "it",
    "Language_Jp": "ja",
    "Language_Kr": "ko",
    "Language_Nl": "nl",
    "Language_Pl": "pl",
    "Language_Pt-pt": "pt-PT",
    "Language_Ro": "ro",
    "Language_Ru": "ru",
    "Language_Sp": "es",
    "Language_Sv": "sv",
    "Language_Tr": "tr",
}

# Maps BCP-47 language tags back to expected SatelLite .qm filename stems
LANG_TO_QM_STEM: Final[dict[str, str]] = {v.lower(): k for k, v in QM_STEM_TO_LANG.items()}

# Native display names shown in SatelLite's Preferences -> General -> Language dropdown
LANG_TO_DISPLAY_NAME: Final[dict[str, str]] = {
    "en": "English",
    "zh-cn": "中文简体",
    "fr": "Français",
    "es": "Español",
    "de": "Deutsch",
    "zh-tw": "中文繁體",
    "ja": "日本語",
    "ko": "한국어",
    "tr": "Türkçe",
    "cs": "Česko",
    "pt-pt": "Português",
    "ru": "Русский",
    "it": "Italiano",
    "nl": "Nederlands",
    "id": "Bahasa Indonesia",
    "pl": "Polski",
    "ro": "Română",
    "sv": "Svenska",
}

# Friendly English / ISO aliases -> native Preferences dropdown label
LANGUAGE_ALIASES: Final[dict[str, str]] = {
    **LANG_TO_DISPLAY_NAME,
    "zh": "中文简体",
    "chinese": "中文简体",
    "simplified chinese": "中文简体",
    "traditional chinese": "中文繁體",
    "french": "Français",
    "spanish": "Español",
    "german": "Deutsch",
    "japanese": "日本語",
    "jp": "日本語",
    "korean": "한국어",
    "kr": "한국어",
    "turkish": "Türkçe",
    "czech": "Česko",
    "cz": "Česko",
    "portuguese": "Português",
    "pt": "Português",
    "russian": "Русский",
    "italian": "Italiano",
    "dutch": "Nederlands",
    "indonesian": "Bahasa Indonesia",
    "polish": "Polski",
    "romanian": "Română",
    "swedish": "Svenska",
}

DISPLAY_NAME_TO_LANG: Final[dict[str, str]] = {
    v.lower(): k for k, v in LANG_TO_DISPLAY_NAME.items()
}


def resolve_language_display_name(query: str) -> str:
    """Resolve a language code, English name, or native label to SatelLite's dropdown label."""
    clean = query.strip()
    return LANGUAGE_ALIASES.get(clean.lower(), clean)


def load_catalog_for_language(
    lang_or_display: str,
    install_dir: Path | None,
) -> LocaleCatalog | None:
    """Load the :class:`LocaleCatalog` matching a BCP-47 tag, alias, or native display name."""
    if not install_dir:
        return None
    display = resolve_language_display_name(lang_or_display)
    lang_code = DISPLAY_NAME_TO_LANG.get(display.lower(), lang_or_display.strip().lower())
    stem = LANG_TO_QM_STEM.get(lang_code)
    if not stem:
        return None
    qm_path = install_dir / f"{stem}.qm"
    if not qm_path.is_file():
        return None
    eng_qm = install_dir / "Language_Eng.qm"
    return load_catalog_from_qm(
        qm_path,
        english_qm_path=eng_qm if eng_qm.is_file() else None,
        detection_source="preferences_switch",
    )

# Ribbon tab signature keys (verified unique across all 18 SatelLite Language_*.qm packs)
RIBBON_SIGNATURE_KEYS: Final[tuple[tuple[str, str], ...]] = (
    ("CmdTabStart", "Start"),
    ("CmdTabPrepare", "Prepare"),
    ("CmdTabPreview", "Preview"),
)

# Canonical logical selector key -> (ordered (ctx, src) lookup pairs, English fallback tuple)
MESSAGE_KEY_REGISTRY: Final[dict[str, tuple[tuple[tuple[str, str], ...], tuple[str, ...]]]] = {
    # Ribbon tabs
    "tab_start": ((("CmdTabStart", "Start"),), ("Start",)),
    "tab_prepare": ((("CmdTabPrepare", "Prepare"),), ("Prepare",)),
    "tab_preview": ((("CmdTabPreview", "Preview"),), ("Preview",)),
    "tab_device": (
        (
            ("CmdManageDevice", "Manage Device"),
            ("CmdTabNetManager", "Device"),
            ("VoxNetManage", "Device"),
        ),
        ("Device",),
    ),
    # Part list tree anchors
    "tree_platform": ((("ElegooMeshTreeView", "Platform"),), ("Platform",)),
    "tree_outside": ((("ElegooMeshTreeView", "Outside"),), ("Outside",)),
    # BasicInfoDockWidget labels
    "label_printer": ((("ElegooPrepare", "Printer"),), ("Printer",)),
    "label_resin": ((("ElegooPrepare", "Resin"),), ("Resin",)),
    "label_build_plate_size": ((("ElegooPrepare", "Platform Size"),), ("Build Plate Size",)),
    "label_volume": ((("ElegooPrepare", "Volume"),), ("Volume",)),
    "label_weight": ((("ElegooPrepare", "Weight"),), ("Weight",)),
    "label_layers": ((("ElegooPrepare", "Layers"), ("DialogSlicing", "Layers")), ("Layers",)),
    "label_layer_thickness": ((("ElegooPrepare", "Thickness"),), ("Layer Thickness",)),
    "label_print_time": ((("ElegooPrepare", "Time"),), ("Print Time",)),
    "label_price": ((("ElegooPrepare", "Price"),), ("Price",)),
    "label_all_info": (
        (("ElegooPrepare", "All Info"), ("ElegooPrepare", "All info")),
        ("All Information",),
    ),
    "label_edit_printer": ((("ElegooPrepare", "Edit Printer"),), ("Edit Printer",)),
    # Cavity Check & Collision Detection
    "label_cavity_check": ((("DialogHollow", "Cavity Check"),), ("Cavity Check",)),
    "label_collision_detection": (
        (("DialogCollision", "Collision Check"),),
        ("Collision \nDetection", "Collision Detection"),
    ),
    "label_start_check": (
        (("DialogCollision", "Start Check"), ("DialogHollow", "Start Check")),
        ("Start Check",),
    ),
    "label_auto_remove": ((("DialogHollow", "Auto remove"),), ("Auto remove",)),
    "label_drilling1": ((("DialogHollow", "Drilling1"),), ("Drilling1",)),
    "label_start_detection": ((("DialogCollision", "Start Check"),), ("Start Detection",)),
    "label_remove_collision": ((("DialogCollision", "Remove Collision"),), ("Remove Collision",)),
    "option_manual": (
        (("DialogCollision", "Manual"), ("DialogHollow", "Manual")),
        ("Manual",),
    ),
    "option_auto": (
        (("DialogCollision", "Auto"), ("DialogHollow", "Auto")),
        ("Auto",),
    ),
    # Slice & Export
    "label_slice": (
        (
            ("CmdSlicePartsInSinglePlatformFrame", "Slice"),
            ("CmdResetImage", "Slice"),
            ("CmdAllSliceParts", "Slice"),
        ),
        ("Slice",),
    ),
    "label_save_slice_file": (
        (("DialogSlicing", "Save Slice File"), ("CmdExportSlice", "Save Slice File")),
        ("Save Slice File",),
    ),
    "label_remote_printing": (
        (("DialogSlicing", "Remote Printing"), ("DialogExportSlices", "Network Sending")),
        ("Remote printing", "Remote Printing"),
    ),
    "remote_device_list": (
        (("VoxNetManage", "Device List"),),
        ("Device List",),
    ),
    "remote_lan_devices": (
        (("VoxNetManage", "LAN Device List"),),
        ("LAN devices",),
    ),
    "remote_wan_devices": (
        (("VoxNetManage", "WAN Device List"),),
        ("WAN devices",),
    ),
    "remote_print_now": (
        (("VoxNetManage", "Print Directly"), ("VoxCommons", "Print Now")),
        ("Print now", "Print Now"),
    ),
    "remote_send_file_only": (
        (("VoxNetManage", "Only Send File"),),
        ("Send file only",),
    ),
    "remote_send_to_print": (
        (("VoxNetManage", "Send Print"),),
        ("Send to print",),
    ),
    "remote_send_success": (
        (
            ("VoxNetManage", "Send File Successfully"),
            ("VoxNetManage", "Send Successfully"),
            ("VoxNetManage", "File Transfer Successful"),
        ),
        ("File sent successfully", "Sent successfully", "File Transfer Completed"),
    ),
    "remote_send_failed": (
        (
            ("VoxNetManage", "Send File Failed"),
            ("VoxNetManage", "Send Failed"),
            ("VoxNetManage", "File Transfer Failed"),
        ),
        ("Failed to send file", "Failed to send", "File Transfer Failed"),
    ),
    "remote_device_busy": (
        (
            ("VoxNetManage", "The device is busy."),
            ("DialogExportSlices", "The following printing is in a non idle state and cannot send files:"),
        ),
        ("The Device is Busy", "The following printing is in a non idle state and cannot send files:"),
    ),
    "remote_overwrite_prompt": (
        (
            ("VoxNetManage", "Whether to overwrite a file with the same name in the root directory of the device?"),
            ("VoxNetManage", "File exists."),
            ("VoxNetManage", "The printer already contains a file named %1. Do you want to overwrite it?"),
        ),
        (
            "Overwrite file with the same name in the device root directory?",
            "The printer already contains a file named",
            "Overwrite it?",
        ),
    ),
    "remote_prep_prompt": (
        (
            (
                "VoxNetManage",
                "Please check the preparation work before printing to ensure that the state of the build board and release film meet the printing conditions, otherwise there is a risk of printing failure!Please click on Print Now to start the printing task.",
            ),
        ),
        ("Check the preparations before printing", "Print Now"),
    ),
    "label_estimated_print_time": (
        (("SliceGui", "Estimated print time :"),),
        ("Estimated Print Time:", "Estimated Print Time"),
    ),
    # Support Mode & Advanced Mode
    "label_advanced_mode": ((("DialogSupport", "Advanced Mode"),), ("Advanced Mode",)),
    "label_support_confirm": (
        (
            ("Elegoo", "Confirm"),
            ("VoxCommons", "Confirm"),
            ("FrameworkGui", "Confirm"),
            ("Dialog2dNest", "OK"),
        ),
        ("Confirm", "OK"),
    ),
    "label_generate_auto_support": (
        (("DialogSupport", "Generate Auto Support"),),
        ("Generate Auto Support",),
    ),
    "label_delete_all_supports": (
        (("VoxCommons", "Delete All Supports"),),
        ("Delete All Supports",),
    ),
    "label_support_back": (
        (("VoxCommons", "Back"), ("QObject", "Back"), ("NoviceGuideDialog", "Back")),
        ("Back",),
    ),
    "support_generate_internal_shell": (
        (("VoxSupportGeneration", "Generate Internal Support for Shell"),),
        ("Generate Internal Support for Shell",),
    ),
    # Support Advanced Mode section headers
    "sup_sec_base": (
        (("DialogSupport", "Base"), ("VoxSupportGeneration", "Base"), ("ScriptItem", "Base")),
        ("Base",),
    ),
    "sup_sec_reinforce_lowest": (
        (
            ("VoxSupportGeneration", "Lowest Reinforce Area"),
            ("ScriptItem", "Reinforce lowest points"),
        ),
        ("Reinforce Lowest Point Area",),
    ),
    "sup_sec_upper_contact": (
        (("VoxSupportGeneration", "Top Connection"), ("ScriptItem", "Top part connection")),
        ("Upper Contact Point",),
    ),
    "sup_sec_lower_contact": (
        (
            ("VoxSupportGeneration", "Bottom Connection"),
            ("ScriptItem", "Bottom part connection"),
        ),
        ("Lower Contact Point",),
    ),
    "sup_sec_cluster": (
        (("VoxSupportGeneration", "Cluster"), ("ScriptItem", "Cluster"), ("DialogSupport", "Cluster")),
        ("Cluster",),
    ),
    "sup_sec_build_plate_conn": (
        (("VoxSupportGeneration", "Platform Connection"),),
        ("Build Plate Connection",),
    ),
    "sup_sec_rhombus": (
        (("VoxSupportGeneration", "Diamond"), ("ScriptItem", "Diamond")),
        ("Rhombus",),
    ),
    "sup_sec_structure": (
        (
            ("VoxSupportGeneration", "Structure"),
            ("ScriptItem", "Structure"),
            ("DialogSupport", "Structure"),
        ),
        ("Structure",),
    ),
    "sup_sec_baseboard": (
        (("ScriptItem", "Baseboard"), ("DialogSupport", "Base")),
        ("Baseboard",),
    ),
    "sup_sec_filter": (
        (("DialogSupport", "Filter"), ("VoxSupportGeneration", "Filter"), ("ScriptItem", "Filter")),
        ("Filter",),
    ),
    # File Open placement options
    "placement_original": ((("FileOpenDialog", "As Is"),), ("Original",)),
    "placement_auto": ((("FileOpenDialog", "Automatic"),), ("Automatic",)),
    "placement_bottom": ((("FileOpenDialog", "On Platform"),), ("Automatic Bottom Placement",)),
    "placement_bottom_center": (
        (("FileOpenDialog", "On Platform && Center"),),
        ("Bottom Placement & Centering",),
    ),
    "import_check_quality": ((("FileOpenDialog", "Check part quality"),), ("Check Model Quality",)),
    # Part list context menu
    "ctx_copy": (
        (("CmdCopy", "Copy"), ("CmdCopyAndPaste", "Copy"), ("VoxCommons", "Copy")),
        ("Copy",),
    ),
    "ctx_rename": (
        (
            ("ElegooMeshTreeView", "Rename"),
            ("CmdRenameSlice", "Rename"),
            ("UtekCmdRename", "Rename"),
        ),
        ("Rename",),
    ),
    "ctx_delete": (
        (("ElegooMeshTreeView", "Delete"), ("CmdDeletePart", "Delete")),
        ("Delete",),
    ),
    # Common modal dialog buttons
    "btn_yes": (
        (("VoxCommons", "Yes"), ("DialogHollow", "Yes"), ("QObject", "Yes")),
        ("Yes",),
    ),
    "btn_no": (
        (("VoxCommons", "No"), ("QObject", "No"), ("DialogHollow", "No")),
        ("No",),
    ),
    "btn_ok": (
        (("VoxCommons", "OK"), ("Dialog2dNest", "OK"), ("QObject", "OK"), ("Elegoo", "Confirm")),
        ("OK", "Confirm"),
    ),
    "btn_cancel": (
        (("VoxCommons", "Cancel"), ("Elegoo", "Cancel"), ("QObject", "Cancel")),
        ("Cancel",),
    ),
    "btn_confirm": (
        (("Elegoo", "Confirm"), ("VoxCommons", "Confirm"), ("FrameworkGui", "Confirm")),
        ("Confirm", "OK"),
    ),
    # Arrange / Cut / Label / Measure / Hollow options
    "scope_selected_models": ((("DialogFreeCut", "Selected models"),), ("Selected Models",)),
    "scope_all_models": (
        (("CmdZoomtoPart", "All Models"), ("DialogFreeCut", "All models"), ("Dialog2dNest", "All Models")),
        ("All Models",),
    ),
    "arrange_move_to_center": (
        (("Dialog2dNest", "Move to center after nesting"),),
        ("Move to center after nesting",),
    ),
    "arrange_no_rotation": ((("Dialog2dNest", "No rotation"),), ("No rotation",)),
    "cut_remove_original": (
        (("DialogFreeCut", "Remove original part(s)"),),
        ("Remove Original Model",),
    ),
    "cut_use_plane_boundary": (
        (("DialogFreeCut", "Use plane boundary"),),
        ("Use plane boundary",),
    ),
    "label_dir_inside": ((("DialogLabel", "Inside"),), ("Inside",)),
    "label_dir_outside": ((("DialogLabel", "Outside"),), ("Outside",)),
    "measure_point_to_point": ((("CmdMeasurement", "Point To Point"),), ("Point to Point",)),
    "measure_point_to_plate": (
        (("CmdMeasurement", "Point To Platform"),),
        ("Point to Build Plate",),
    ),
    "measure_length": ((("DialogMeasure", "Length:"),), ("Length:",)),
    "hollow_inside": ((("DockWidgetPerf", "Inside Hollow"),), ("Inside Hollow",)),
    "hollow_outside": ((("DockWidgetPerf", "Outside Hollow"),), ("Outside Hollow",)),
    # Automatic Mesh Repair diagnostics
    "repair_vertices": ((("DialogFix", "Vertices:"),), ("Vertices:",)),
    "repair_triangles": ((("DialogFix", "Triangles:"),), ("Triangles:",)),
    "repair_mesh_shells": ((("DialogFix", "Shells:"),), ("Mesh shells:", "Mesh Shells:")),
    "repair_bad_edges": ((("DialogFix", "Bad edges:"),), ("Bad edges:", "Bad Edges:")),
    "repair_holes": ((("DialogFix", "Holes:"),), ("Holes:",)),
    "repair_incorrect_normals": (
        (("DialogFix", "Bad orientation:"),),
        ("Incorrect normals:", "Incorrect Normals:"),
    ),
    "repair_intersections": ((("DialogFix", "Intersections:"),), ("Intersections:",)),
    # Edit Printer / Slice Parameters unnamed QLabel fields
    "slice_machine_name": (
        (("VoxStart", "Machine Name"), ("PrinterSetDialog", "Machine Name :")),
        ("Machine Name",),
    ),
    "slice_notes": ((("VoxStart", "Notes"),), ("Notes",)),
    "slice_layer_height": (
        (
            ("PrinterSetDialog", "Layer Height :"),
            ("ElegooProfileWarningDialog", "Layer Thickness"),
            ("ElegooProfileWarningDialog", "Layer Height"),
            ("DialogSlicing", "Layer Height"),
        ),
        ("Layer Height",),
    ),
    "slice_bottom_layer_count": (
        (("DialogSlicing", "Bottom Layer Count"), ("PrinterSetDialog", "Bottom Layer Count :")),
        ("Bottom Layer Count",),
    ),
    "slice_transition_layers": (
        (("DialogSlicing", "Transition Layer Count"), ("DialogSlicing", "Transition Layers")),
        ("Transition Layers",),
    ),
    "slice_anti_aliasing_level": (
        (
            ("PrinterSetDialog", "Anti-aliasing Level :"),
            ("DialogSlicing", "Anti-aliasing Level"),
            ("DialogSlicing", "Anti-aliasing level"),
        ),
        ("Anti-Aliasing Level", "Anti-aliasing Level"),
    ),
    "slice_gray_level": (
        (("DialogSlicing", "Grey Level"), ("PrinterSetDialog", "Grey Level :")),
        ("Gray Level", "Grey Level"),
    ),
    "slice_image_blur_level": (
        (("DialogSlicing", "Image Blur Level"),),
        ("Image Blur Level",),
    ),
    "slice_scale_factor_x": ((("VoxStart", "Scale factor X"),), ("Scale Factor X",)),
    "slice_scale_factor_y": ((("VoxStart", "Scale factor Y"),), ("Scale Factor Y",)),
    "slice_scale_factor_z": ((("VoxStart", "Scale factor Z"),), ("Scale Factor Z",)),
    "slice_bottom_light_pwm": (
        (("PrinterSetDialog", "Bottom Light PWM :"), ("DialogSlicing", "Bottom light PWM")),
        ("Bottom Light PWM",),
    ),
    "slice_light_pwm": (
        (("PrinterSetDialog", "Light PWM :"), ("DialogSlicing", "Light PWM")),
        ("Light PWM",),
    ),
    "slice_tolerance_compensation": (
        (("PrinterSetDialog", "Tolerance compensation :"),),
        ("Tolerance Compensation",),
    ),
    # Top-left application menu (ElegooMenu) & Preferences (OptionsDialogBase)
    "menu_preference": (
        (
            ("ElegooOptionsDialog", "Preference"),
            ("FrameworkGui", "Preference"),
            ("CmdPreference", "Preference"),
        ),
        ("Preference", "Preferences"),
    ),
    "menu_resin_calibration": (
        (
            ("FrameworkGui", "Resin calibration"),
            ("CmdResinCalibration", "Resin calibration"),
            ("ResinCalibrationDialog", "Resin Calibration"),
        ),
        ("Resin calibration", "Resin Calibration"),
    ),
    "pref_tab_general": (
        (("OptionDialog", "General"), ("VoxUtility", "General"), ("Base::SettingDialog", "General")),
        ("General",),
    ),
    "pref_tab_display": (
        (("OptionDialog", "Display"), ("Base::SettingDialog", "Display")),
        ("Display",),
    ),
    "pref_tab_advanced": (
        (("OptionDialog", "Advance"), ("NoviceGuideDialog", "Senior Player")),
        ("Advanced",),
    ),
    "pref_btn_save": (
        (("ElegooOptionsDialog", "Save"), ("Base::SettingDialog", "Save")),
        ("Save",),
    ),
    "pref_btn_cancel": (
        (("ElegooOptionsDialog", "Cancel"), ("FrameworkGui", "Cancel"), ("VoxCommons", "Cancel")),
        ("Cancel",),
    ),
    "pref_theme_dark": (
        (("VoxUtility", "Dark"), ("FrameworkGui", "Dark"), ("CustomizeInitialDialog", "Dark")),
        ("Dark",),
    ),
    "pref_theme_light": (
        (("VoxUtility", "Light"), ("FrameworkGui", "Light")),
        ("Light",),
    ),
    "pref_unit_mm": (
        (("VoxUtility", "mm"),),
        ("mm",),
    ),
    "pref_unit_inches": (
        (("VoxUtility", "Inch"),),
        ("inches", "Inch"),
    ),
    "pref_proj_orthographic": (
        (("VoxUtility", "Orthographic"),),
        ("Orthographic",),
    ),
    "pref_proj_perspective": (
        (("VoxUtility", "Perspective"),),
        ("Perspective",),
    ),
    "pref_on": (
        (("VoxUtility", "On"),),
        ("On",),
    ),
    "pref_off": (
        (("VoxUtility", "Off"), ("DialogSupport", "Off")),
        ("Off",),
    ),
    "pref_adv_large_model_reminder": (
        (("VoxUtility", "Enable warning large model"),),
        ("Enable Large Model Reminder",),
    ),
    "pref_adv_auto_repair_models": (
        (("VoxUtility", "Enable repair check"),),
        ("Enable Auto Repair for Models",),
    ),
    "pref_adv_cavity_detection": (
        (("VoxUtility", "Enable cavity check "), ("VoxUtility", "Enable cavity check")),
        ("Enable Cavity Detection",),
    ),
    "pref_adv_overlapping_model_detection": (
        (("VoxUtility", "Enable collision check"),),
        ("Enable Overlapping Model Detection?", "Enable Overlapping Model Detection"),
    ),
    "pref_adv_merge_repair_popups": (
        (("VoxUtility", "Merge repair dialog"),),
        ("Merge repair pop-ups?", "Merge repair pop-ups"),
    ),
    "pref_adv_backup_slice_files": (
        (("VoxUtility", "Save project files when slicing"),),
        ("Back up slice files to folder when exporting",),
    ),
    "pref_adv_save_print_history": (
        (("VoxUtility", "Save printing record"),),
        ("Save your 3D print history",),
    ),
    # Resin Calibration dialog (VoxStart::ResinCalibrationDialog)
    "calib_select_more": (
        (("ResinCalibrationDialog", "Select more..."), ("VoxUtility", "Select more...")),
        ("Select more…", "Select more..."),
    ),
    "calib_default_model": (
        (("ResinCalibrationDialog", "DefaultModel"),),
        ("Default model",),
    ),
    "calib_object_list_model": (
        (("ResinCalibrationDialog", "Import the object list model"),),
        ("Import the model from the object list.", "Import the model from the object list"),
    ),
    "calib_slice_btn": (
        (("ResinCalibrationDialog", "Calibration Slice"),),
        ("Slice calibration model",),
    ),
}

# Canonical English section header name -> logical key
SUPPORT_SECTION_KEYS: Final[tuple[tuple[str, str], ...]] = (
    ("Base", "sup_sec_base"),
    ("Reinforce Lowest Point Area", "sup_sec_reinforce_lowest"),
    ("Upper Contact Point", "sup_sec_upper_contact"),
    ("Lower Contact Point", "sup_sec_lower_contact"),
    ("Cluster", "sup_sec_cluster"),
    ("Build Plate Connection", "sup_sec_build_plate_conn"),
    ("Rhombus", "sup_sec_rhombus"),
    ("Structure", "sup_sec_structure"),
    ("Baseboard", "sup_sec_baseboard"),
    ("Filter", "sup_sec_filter"),
)

# Qt contexts used for Support Advanced Mode dynamic parameter labels
SUPPORT_PARAM_CONTEXTS: Final[tuple[str, ...]] = (
    "ScriptItem",
    "VoxSupportGeneration",
    "DialogSupport",
)

# Canonical modal button aliases -> logical key
BUTTON_CANONICAL_KEYS: Final[dict[str, str]] = {
    "yes": "btn_yes",
    "no": "btn_no",
    "ok": "btn_ok",
    "cancel": "btn_cancel",
    "confirm": "btn_confirm",
    "print now": "remote_print_now",
}


def _dedupe_preserve_order(items: Iterable[str]) -> tuple[str, ...]:
    """Deduplicate non-empty strings while preserving order."""
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return tuple(out)


def _norm_key(text: str) -> str:
    """Normalize a label for case- and colon-insensitive lookup."""
    return strip_label_colon(text).lower()


@dataclass(frozen=True)
class LocaleCatalog:
    """Bidirectional translation catalog for a single active ELEGOO SatelLite UI locale.

    Attributes:
        language: Detected BCP-47 language code (e.g. ``"en"``, ``"fr"``, ``"de"``, ``"zh-CN"``).
        qm_path: Path to the loaded ``Language_*.qm`` file, or ``None`` for built-in English.
        detection_source: How the locale was selected (``"live_ribbon"``, ``"local_ini"``,
            ``"env_override"``, or ``"default_en"``).
        messages: Active ``(context, source_text) -> translated_text`` mapping.
        english_messages: Reference ``Language_Eng.qm`` mapping used to bridge dynamic
            English labels (such as Support Advanced Mode parameter names) to the active
            locale and back.
    """

    language: str = "en"
    qm_path: Path | None = None
    detection_source: str = "default_en"
    messages: Mapping[tuple[str, str], str] = field(default_factory=dict)
    english_messages: Mapping[tuple[str, str], str] = field(default_factory=dict)

    # Cached reverse/forward lookup tables derived from messages + english_messages
    _eng_to_keys: dict[str, list[tuple[str, str]]] = field(init=False, repr=False)
    _loc_to_eng: dict[tuple[str, str], str] = field(init=False, repr=False)
    _loc_any_to_eng: dict[str, str] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        """Build forward and reverse lookup indices between English and active locale labels."""
        eng_to_keys: dict[str, list[tuple[str, str]]] = {}
        loc_to_eng: dict[tuple[str, str], str] = {}
        loc_any_to_eng: dict[str, str] = {}

        if self.english_messages:
            for (ctx, src), eng_val in self.english_messages.items():
                eng_norm = _norm_key(eng_val)
                if eng_norm:
                    eng_to_keys.setdefault(eng_norm, []).append((ctx, src))
                src_norm = _norm_key(src)
                if src_norm and src_norm != eng_norm:
                    eng_to_keys.setdefault(src_norm, []).append((ctx, src))

                loc_val = self.messages.get((ctx, src))
                if loc_val:
                    loc_norm = _norm_key(loc_val)
                    if loc_norm:
                        loc_to_eng.setdefault((ctx, loc_norm), eng_val)
                        loc_any_to_eng.setdefault(loc_norm, eng_val)
        elif self.messages:
            # No separate Language_Eng.qm provided (e.g. synthetic test fixture):
            # bridge directly from source_text -> active translation and back.
            for (ctx, src), loc_val in self.messages.items():
                src_norm = _norm_key(src)
                if src_norm:
                    eng_to_keys.setdefault(src_norm, []).append((ctx, src))
                loc_norm = _norm_key(loc_val)
                if loc_norm:
                    loc_to_eng.setdefault((ctx, loc_norm), src)
                    loc_any_to_eng.setdefault(loc_norm, src)

        object.__setattr__(self, "_eng_to_keys", eng_to_keys)
        object.__setattr__(self, "_loc_to_eng", loc_to_eng)
        object.__setattr__(self, "_loc_any_to_eng", loc_any_to_eng)

    @property
    def is_english(self) -> bool:
        """Return ``True`` when this catalog represents English."""
        return self.language.lower().startswith("en")

    @property
    def catalog_loaded(self) -> bool:
        """Return ``True`` when a ``.qm`` message map is loaded or built-in English is used."""
        return bool(self.messages) or self.is_english

    def labels(self, key: str, *, include_stripped_colon: bool = False) -> tuple[str, ...]:
        """Return ordered candidate UI labels for a registered logical selector ``key``.

        Active-locale translations appear first, followed by English fallback labels
        so partially untranslated Qt strings continue to match seamlessly.

        Args:
            key: Logical key from :data:`MESSAGE_KEY_REGISTRY`.
            include_stripped_colon: When ``True``, also include variants with trailing
                ``:`` / ``：`` removed (useful for ``DeviceInfo_Central_ParamWidget``).

        Returns:
            Deduplicated tuple of candidate UI strings.
        """
        spec = MESSAGE_KEY_REGISTRY.get(key)
        if spec is None:
            return (key,)
        qm_keys, fallbacks = spec
        candidates: list[str] = []
        for qk in qm_keys:
            tr = self.messages.get(qk)
            if tr:
                candidates.append(tr)
                if include_stripped_colon:
                    stripped = strip_label_colon(tr)
                    if stripped and stripped != tr:
                        candidates.append(stripped)
        for fb in fallbacks:
            candidates.append(fb)
            if include_stripped_colon:
                stripped = strip_label_colon(fb)
                if stripped and stripped != fb:
                    candidates.append(stripped)
        return _dedupe_preserve_order(candidates)

    def matches(
        self,
        text: str,
        key: str,
        *,
        ignore_case: bool = False,
        strip_colon: bool = False,
    ) -> bool:
        """Check whether a live UI label ``text`` matches logical key ``key``.

        Also handles Qt-elided ``QLabel`` text ending with ``…`` (U+2026) or ``...``
        when a long translated label is truncated to fit a fixed widget width.
        """
        target = strip_label_colon(text) if strip_colon else text.strip()
        if ignore_case:
            target = target.lower()
        elided_prefix = ""
        if target.endswith("…"):
            elided_prefix = target[:-1].strip()
        elif target.endswith("...") and len(target) > 6:
            elided_prefix = target[:-3].strip()

        for cand in self.labels(key, include_stripped_colon=strip_colon):
            c_norm = strip_label_colon(cand) if strip_colon else cand.strip()
            if ignore_case:
                c_norm = c_norm.lower()
            if target == c_norm:
                return True
            if len(elided_prefix) >= 6 and c_norm.startswith(elided_prefix):
                return True
        return False

    def match_any_key(
        self,
        text: str,
        keys: Sequence[str],
        *,
        ignore_case: bool = False,
        strip_colon: bool = False,
    ) -> str | None:
        """Return the first logical key in ``keys`` matching ``text``, or ``None``."""
        for key in keys:
            if self.matches(text, key, ignore_case=ignore_case, strip_colon=strip_colon):
                return key
        return None

    def translate_english_label(
        self,
        label: str,
        *,
        contexts: Sequence[str] = (),
        include_original: bool = True,
    ) -> tuple[str, ...]:
        """Translate a dynamic English UI label into candidate active-locale labels.

        Uses ``Language_Eng.qm`` (when loaded) to bridge from an English display label
        to its Qt ``(context, source)`` key(s) and then looks up the active locale's
        translation. Always preserves ``label`` itself when ``include_original=True``
        so users can also pass already-localized labels (e.g., French or German).

        Args:
            label: Canonical English label or user-supplied localized label.
            contexts: Optional preferred Qt context names (prioritized when multiple
                contexts share the same English label).
            include_original: Include ``label`` as a candidate fallback.

        Returns:
            Deduplicated tuple of candidate UI strings.
        """
        candidates: list[str] = []
        norm = _norm_key(label)
        keys = self._eng_to_keys.get(norm, [])
        if keys:
            if contexts:
                ctx_rank = {c: idx for idx, c in enumerate(contexts)}
                preferred = [k for k in keys if k[0] in ctx_rank]
                preferred.sort(key=lambda k: ctx_rank[k[0]])
                others = [k for k in keys if k[0] not in ctx_rank]
                ordered_keys = preferred + others
            else:
                ordered_keys = keys

            for qk in ordered_keys:
                tr = self.messages.get(qk)
                if tr:
                    candidates.append(tr)
                    stripped = strip_label_colon(tr)
                    if stripped and stripped != tr:
                        candidates.append(stripped)

        if include_original and label.strip():
            candidates.append(label.strip())
        return _dedupe_preserve_order(candidates)

    def to_english_label(
        self,
        localized_text: str,
        *,
        contexts: Sequence[str] = (),
    ) -> str:
        """Reverse-map a localized Qt UI label back to its canonical English label.

        Args:
            localized_text: Label read from a live UIA control.
            contexts: Optional preferred Qt contexts to disambiguate identical strings.

        Returns:
            Canonical English display string when found, otherwise ``localized_text``.
        """
        stripped = localized_text.strip()
        if not stripped or self.is_english:
            return stripped
        norm = _norm_key(stripped)
        for ctx in contexts:
            hit = self._loc_to_eng.get((ctx, norm))
            if hit:
                return hit
        exact = self._loc_any_to_eng.get(norm)
        if exact:
            return exact

        # Handle Qt-elided labels (e.g. "Nombre de couches inférieu…")
        if norm.endswith("…"):
            prefix = norm[:-1].strip()
            if len(prefix) >= 6:
                for ctx in contexts:
                    for (k_ctx, k_loc), eng_val in self._loc_to_eng.items():
                        if k_ctx == ctx and k_loc.startswith(prefix):
                            return eng_val
                for k_loc, eng_val in self._loc_any_to_eng.items():
                    if k_loc.startswith(prefix):
                        return eng_val
        return stripped

    def button_candidates(self, button_name: str) -> tuple[str, ...]:
        """Expand a canonical or localized modal button name into candidate UI labels.

        For example, ``"No"`` in French expands to ``("Non", "No")``, while passing
        ``"Non"`` directly returns ``("Non",)`` so localized input works unchanged.

        Args:
            button_name: Requested modal button label.

        Returns:
            Candidate button labels to match against live UIA controls.
        """
        clean = button_name.strip()
        if not clean:
            return ()
        canonical_key = BUTTON_CANONICAL_KEYS.get(clean.lower())
        if canonical_key is not None:
            return _dedupe_preserve_order((*self.labels(canonical_key), clean))
        return self.translate_english_label(clean, include_original=True)

    def ribbon_tab_labels(self) -> dict[str, tuple[str, ...]]:
        """Return canonical tab name -> candidate localized tab labels."""
        return {
            "Start": self.labels("tab_start"),
            "Prepare": self.labels("tab_prepare"),
            "Preview": self.labels("tab_preview"),
            "Device": self.labels("tab_device"),
        }

    def canonical_tab_name(self, tab_label: str) -> str | None:
        """Map a localized ribbon tab label back to ``Start|Prepare|Preview|Device``."""
        clean = tab_label.strip()
        for canonical, key in (
            ("Start", "tab_start"),
            ("Prepare", "tab_prepare"),
            ("Preview", "tab_preview"),
            ("Device", "tab_device"),
        ):
            if self.matches(clean, key, ignore_case=True):
                return canonical
        return None

    def canonical_support_section(self, label: str) -> str | None:
        """Map a localized Support Advanced Mode section header to its canonical English name."""
        clean = label.strip()
        for canonical, key in SUPPORT_SECTION_KEYS:
            if self.matches(clean, key, ignore_case=True):
                return canonical
        return None

    def canonical_check_mode(self, value: str | None) -> str | None:
        """Normalize localized ``Manual``/``Auto`` dropdown values to canonical English."""
        if not value:
            return value
        if self.matches(value, "option_manual", ignore_case=True):
            return "Manual"
        if self.matches(value, "option_auto", ignore_case=True):
            return "Auto"
        return value

    def canonical_measure_type(self, value: str | None) -> str | None:
        """Normalize localized Measure Type dropdown values to canonical English."""
        if not value:
            return value
        if self.matches(value, "measure_point_to_point", ignore_case=True):
            return "Point to Point"
        if self.matches(value, "measure_point_to_plate", ignore_case=True):
            return "Point to Build Plate"
        return value


ENGLISH_CATALOG: Final[LocaleCatalog] = LocaleCatalog(
    language="en",
    qm_path=None,
    detection_source="default_en",
    messages={},
    english_messages={},
)

# Cache for constructed LocaleCatalog instances keyed by (qm_path, eng_qm_path, source)
_CATALOG_CACHE: dict[tuple[Path | None, Path | None, str], LocaleCatalog] = {}


def language_tag_for_qm(qm_path: Path) -> str:
    """Derive a BCP-47 language tag from a SatelLite ``Language_*.qm`` filename."""
    stem = qm_path.stem
    if stem in QM_STEM_TO_LANG:
        return QM_STEM_TO_LANG[stem]
    return stem.removeprefix("Language_").lower() or "unknown"


def load_catalog_from_qm(
    qm_path: Path,
    *,
    english_qm_path: Path | None = None,
    detection_source: str = "qm_file",
) -> LocaleCatalog:
    """Load and cache a :class:`LocaleCatalog` from a local ``Language_*.qm`` file.

    Args:
        qm_path: Path to the active ``Language_*.qm`` binary.
        english_qm_path: Optional path to ``Language_Eng.qm`` for dynamic English bridging.
        detection_source: Provenance label recorded on the returned catalog.

    Returns:
        Populated :class:`LocaleCatalog` instance.
    """
    resolved = qm_path.expanduser().resolve()
    eng_resolved = english_qm_path.expanduser().resolve() if english_qm_path else None
    cache_key = (resolved, eng_resolved, detection_source)
    cached = _CATALOG_CACHE.get(cache_key)
    if cached is not None:
        return cached

    messages = parse_qm_file(resolved)
    if eng_resolved is not None and eng_resolved == resolved:
        eng_messages = messages
    elif eng_resolved is not None and eng_resolved.is_file():
        eng_messages = parse_qm_file(eng_resolved)
    else:
        eng_messages = {}

    # Also merge Qt standard translations (qtbase_<lang>.qm / qt_<lang>.qm) for standard buttons
    lang_tag = language_tag_for_qm(resolved)
    merged = _merge_qt_standard_translations(resolved.parent, lang_tag, messages)

    catalog = LocaleCatalog(
        language=lang_tag,
        qm_path=resolved,
        detection_source=detection_source,
        messages=merged,
        english_messages=eng_messages,
    )
    _CATALOG_CACHE[cache_key] = catalog
    return catalog


def detect_catalog_from_ribbon_labels(
    ribbon_labels: Sequence[str],
    install_dir: Path | None,
) -> LocaleCatalog | None:
    """Identify the active ``Language_*.qm`` pack by matching visible ``VoxRibbonBar`` tabs.

    Comparing the first 3 ribbon tabs (``Start``, ``Prepare``, ``Preview``) against
    all installed ``Language_*.qm`` files yields an exact match across all 18 packs
    without depending on ``local.ini`` numeric indices.

    Args:
        ribbon_labels: Ordered non-empty labels from ``VoxRibbonBar`` ``MenuItemControl``s.
        install_dir: ELEGOO SatelLite installation directory containing ``Language_*.qm``.

    Returns:
        Matched :class:`LocaleCatalog`, or ``None`` if no pack matched.
    """
    if not install_dir or len(ribbon_labels) < 3:
        return None
    observed = tuple(lbl.strip() for lbl in ribbon_labels[:3])
    if not all(observed):
        return None

    qm_files = list_language_qm_files(install_dir)
    if not qm_files:
        return None
    eng_qm = install_dir / "Language_Eng.qm"
    eng_path = eng_qm if eng_qm.is_file() else None

    best_match: tuple[int, Path] | None = None
    for qm_path in qm_files:
        msgs = parse_qm_file(qm_path)
        sig = tuple(msgs.get(k, "").strip() for k in RIBBON_SIGNATURE_KEYS)
        if sig == observed:
            return load_catalog_from_qm(
                qm_path,
                english_qm_path=eng_path,
                detection_source="live_ribbon",
            )
        # Allow 2-of-3 match fallback in case one tab label changes in a future SatelLite build
        score = sum(1 for a, b in zip(sig, observed, strict=True) if a and a.lower() == b.lower())
        if score >= 2 and (best_match is None or score > best_match[0]):
            best_match = (score, qm_path)

    if best_match is not None:
        return load_catalog_from_qm(
            best_match[1],
            english_qm_path=eng_path,
            detection_source="live_ribbon",
        )
    return None


def extract_live_ribbon_labels(main_ctrl: Any) -> list[str]:
    """Read the first four ribbon tab ``MenuItemControl`` labels from a live SatelLite window."""
    try:
        ribbon = main_ctrl.Control(searchDepth=5, AutomationId="MainWidget.MainWindow.VoxRibbonBar")
        if not ribbon.Exists(0.6, 0):
            return []
        labels: list[str] = []
        for child in ribbon.GetChildren():
            if (child.ControlTypeName or "") == "MenuItemControl" and (child.ClassName or "") == "QAction":
                name = (child.Name or "").strip()
                if name:
                    labels.append(name)
                if len(labels) >= 4:
                    break
        return labels
    except Exception:
        return []


def resolve_active_catalog(
    config: AppConfig | None = None,
    *,
    main_ctrl: Any | None = None,
    ribbon_labels: Sequence[str] | None = None,
) -> LocaleCatalog:
    r"""Resolve the active :class:`LocaleCatalog` using env override, live ribbon, or ``local.ini``.

    Resolution order:
        1. ``SATELLITE_LANGUAGE_QM`` environment variable (explicit `.qm` path override).
        2. Live UIA ``VoxRibbonBar`` fingerprinting against installed ``Language_*.qm`` packs.
        3. ``%APPDATA%\\ELEGOO SatelLite\\local.ini`` ``local_index`` mapping.
        4. Built-in :data:`ENGLISH_CATALOG` (backed by ``Language_Eng.qm`` when available).

    Args:
        config: Optional :class:`AppConfig` (loaded automatically when omitted).
        main_ctrl: Optional live UIA main window control for ribbon fingerprinting.
        ribbon_labels: Optional pre-extracted ribbon tab labels.

    Returns:
        Resolved :class:`LocaleCatalog` (never ``None``).
    """
    cfg = config or AppConfig.load()
    install_dir = cfg.satellite_install_dir
    eng_qm = (install_dir / "Language_Eng.qm") if install_dir else None
    eng_path = eng_qm if (eng_qm is not None and eng_qm.is_file()) else None

    # 1. Explicit environment override
    env_qm = os.environ.get("SATELLITE_LANGUAGE_QM", "").strip()
    if env_qm:
        candidate = Path(env_qm).expanduser()
        if not candidate.is_file() and install_dir is not None:
            candidate = install_dir / env_qm
        if candidate.is_file():
            return load_catalog_from_qm(
                candidate,
                english_qm_path=eng_path,
                detection_source="env_override",
            )

    # 2. Live ribbon tab fingerprinting (works for all 18 languages automatically)
    labels_to_check = list(ribbon_labels) if ribbon_labels is not None else []
    if not labels_to_check and main_ctrl is not None:
        labels_to_check = extract_live_ribbon_labels(main_ctrl)
    if labels_to_check and install_dir is not None:
        detected = detect_catalog_from_ribbon_labels(labels_to_check, install_dir)
        if detected is not None:
            return detected

    # 3. Offline fallback via local.ini
    lang_info = read_satellite_language_setting(cfg.satellite_appdata_dir)
    if lang_info.get("detected") and install_dir is not None:
        lang_code = str(lang_info.get("language") or "").lower()
        stem = LANG_TO_QM_STEM.get(lang_code)
        if stem:
            qm_file = install_dir / f"{stem}.qm"
            if qm_file.is_file():
                return load_catalog_from_qm(
                    qm_file,
                    english_qm_path=eng_path,
                    detection_source="local_ini",
                )

    # 4. Default English catalog (backed by Language_Eng.qm if present)
    if eng_path is not None:
        return load_catalog_from_qm(
            eng_path,
            english_qm_path=eng_path,
            detection_source="default_en",
        )
    return ENGLISH_CATALOG


def _merge_qt_standard_translations(
    install_dir: Path,
    lang_tag: str,
    primary: Mapping[tuple[str, str], str],
) -> dict[tuple[str, str], str]:
    """Merge standard Qt ``qtbase_<lang>.qm`` / ``qt_<lang>.qm`` entries without overwriting primary."""
    merged = dict(primary)
    translations_dir = install_dir / "translations"
    if not translations_dir.is_dir():
        return merged

    qt_suffixes = [lang_tag.replace("-", "_"), lang_tag.split("-")[0]]
    for suffix in qt_suffixes:
        for prefix in ("qtbase_", "qt_"):
            cand = translations_dir / f"{prefix}{suffix}.qm"
            if cand.is_file():
                extra = parse_qm_file(cand)
                for k, v in extra.items():
                    merged.setdefault(k, v)
                break
    return merged


def clear_catalog_cache() -> None:
    """Clear the cached :class:`LocaleCatalog` instances."""
    _CATALOG_CACHE.clear()


__all__ = [
    "BUTTON_CANONICAL_KEYS",
    "DISPLAY_NAME_TO_LANG",
    "ENGLISH_CATALOG",
    "LANGUAGE_ALIASES",
    "LANG_TO_DISPLAY_NAME",
    "LANG_TO_QM_STEM",
    "MESSAGE_KEY_REGISTRY",
    "QM_STEM_TO_LANG",
    "RIBBON_SIGNATURE_KEYS",
    "SUPPORT_PARAM_CONTEXTS",
    "SUPPORT_SECTION_KEYS",
    "LocaleCatalog",
    "clear_catalog_cache",
    "detect_catalog_from_ribbon_labels",
    "extract_live_ribbon_labels",
    "language_tag_for_qm",
    "load_catalog_for_language",
    "load_catalog_from_qm",
    "resolve_active_catalog",
    "resolve_language_display_name",
]
