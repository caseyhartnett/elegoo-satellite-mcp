"""Unit tests for the pure-Python Qt ``.qm`` parser and runtime UIA i18n catalog."""

from __future__ import annotations

from pathlib import Path

import pytest

from elegoo_satellite_mcp.uia.i18n import (
    ENGLISH_CATALOG,
    SUPPORT_PARAM_CONTEXTS,
    LocaleCatalog,
    clear_catalog_cache,
    detect_catalog_from_ribbon_labels,
    load_catalog_for_language,
    load_catalog_from_qm,
    resolve_language_display_name,
)
from elegoo_satellite_mcp.uia.qm import (
    build_qm_bytes,
    clear_qm_cache,
    parse_qm_bytes,
    parse_qm_file,
    strip_label_colon,
    unescape_qt_text,
)
from elegoo_satellite_mcp.uia.state import (
    _parse_first_float,
    parse_collision_check_tree,
    parse_duration_seconds,
    parse_measure_tree,
    parse_plate_state_tree,
    parse_repair_report_tree,
    parse_slice_settings_tree,
    parse_support_advanced_tree,
)


def test_qm_roundtrip_and_qt_normalization() -> None:
    entries = {
        ("CmdTabPrepare", "Prepare"): "Préparer",
        ("FileOpenDialog", "On Platform && Center"): "Centrage && placement en bas",
        ("DialogFix", "Vertices:"): "顶点数：",
    }
    blob = build_qm_bytes(entries)
    parsed = parse_qm_bytes(blob)

    assert parsed[("CmdTabPrepare", "Prepare")] == "Préparer"
    assert parsed[("FileOpenDialog", "On Platform && Center")] == "Centrage & placement en bas"
    assert parsed[("DialogFix", "Vertices:")] == "顶点数："
    assert unescape_qt_text("A && B") == "A & B"
    assert strip_label_colon("顶点数：") == "顶点数"
    assert strip_label_colon("Vertices: ") == "Vertices"


def test_qm_invalid_bytes_raise_value_error() -> None:
    with pytest.raises(ValueError, match="Invalid Qt .qm header"):
        parse_qm_bytes(b"not a qm file")


def test_ribbon_fingerprinting_and_bidirectional_catalog(tmp_path: Path) -> None:
    clear_qm_cache()
    clear_catalog_cache()

    eng_entries = {
        ("CmdTabStart", "Start"): "Start",
        ("CmdTabPrepare", "Prepare"): "Prepare",
        ("CmdTabPreview", "Preview"): "Preview",
        ("CmdManageDevice", "Manage Device"): "Device",
        ("ScriptItem", "Critical Angle"): "Critical Angle",
        ("ScriptItem", "Baseboard"): "Baseboard",
        ("ScriptItem", "Enable Baseboard"): "Enable Baseboard",
        ("VoxCommons", "No"): "No",
    }
    fr_entries = {
        ("CmdTabStart", "Start"): "Démarrer",
        ("CmdTabPrepare", "Prepare"): "Préparer",
        ("CmdTabPreview", "Preview"): "Aperçu",
        ("CmdManageDevice", "Manage Device"): "Appareil",
        ("ScriptItem", "Critical Angle"): "Angle critique",
        ("ScriptItem", "Baseboard"): "Socle",
        ("ScriptItem", "Enable Baseboard"): "Activer le socle",
        ("VoxCommons", "No"): "Non",
    }
    de_entries = {
        ("CmdTabStart", "Start"): "Start",
        ("CmdTabPrepare", "Prepare"): "Vorbereiten",
        ("CmdTabPreview", "Preview"): "Vorschau",
        ("CmdManageDevice", "Manage Device"): "Gerät",
        ("ScriptItem", "Critical Angle"): "Kritischer Winkel",
        ("ScriptItem", "Baseboard"): "Sockelleiste",
        ("ScriptItem", "Enable Baseboard"): "Sockelleiste aktivieren",
        ("VoxCommons", "No"): "Nein",
    }

    (tmp_path / "Language_Eng.qm").write_bytes(build_qm_bytes(eng_entries))
    (tmp_path / "Language_Fr.qm").write_bytes(build_qm_bytes(fr_entries))
    (tmp_path / "Language_De.qm").write_bytes(build_qm_bytes(de_entries))

    fr_cat = detect_catalog_from_ribbon_labels(["Démarrer", "Préparer", "Aperçu"], tmp_path)
    assert fr_cat is not None
    assert fr_cat.language == "fr"
    assert fr_cat.detection_source == "live_ribbon"
    assert fr_cat.catalog_loaded is True
    assert fr_cat.canonical_tab_name("Préparer") == "Prepare"
    assert fr_cat.button_candidates("No")[0] == "Non"
    assert "Non" in fr_cat.button_candidates("Non")
    assert fr_cat.translate_english_label("Critical Angle", contexts=SUPPORT_PARAM_CONTEXTS)[0] == "Angle critique"
    assert fr_cat.to_english_label("Angle critique", contexts=SUPPORT_PARAM_CONTEXTS) == "Critical Angle"

    de_cat = detect_catalog_from_ribbon_labels(["Start", "Vorbereiten", "Vorschau"], tmp_path)
    assert de_cat is not None
    assert de_cat.language == "de"
    assert de_cat.button_candidates("No")[0] == "Nein"

    # Also verify cached file reader handles missing files cleanly
    assert parse_qm_file(tmp_path / "nonexistent.qm") == {}


def test_locale_aware_number_and_duration_parsing() -> None:
    # European decimal commas with units and decimals
    assert _parse_first_float("14,250 ml") == 14.25
    assert _parse_first_float("211,680 mm") == 211.68
    assert _parse_first_float("1.234,56 ml") == 1234.56
    assert _parse_first_float("1,234.56 ml") == 1234.56
    assert _parse_first_float("0,050") == 0.05
    # Integer fields with thousands separator
    assert _parse_first_float("1,250", prefer_thousands_comma=True) == 1250.0
    assert _parse_first_float("840", prefer_thousands_comma=True) == 840.0

    # Localized durations
    assert parse_duration_seconds("1h42m15s") == 6135
    assert parse_duration_seconds("0h29min42s") == 1782
    assert parse_duration_seconds("1小时42分15秒") == 6135
    assert parse_duration_seconds("2Std. 10Min. 5Sek.") == 7805
    assert parse_duration_seconds("01:30:05") == 5405


def test_parse_french_and_chinese_uia_trees(tmp_path: Path) -> None:
    clear_qm_cache()
    clear_catalog_cache()

    eng_qm = tmp_path / "Language_Eng.qm"
    fr_qm = tmp_path / "Language_Fr.qm"
    zh_qm = tmp_path / "Language_Chn.qm"

    eng_qm.write_bytes(
        build_qm_bytes(
            {
                ("CmdTabStart", "Start"): "Start",
                ("CmdTabPrepare", "Prepare"): "Prepare",
                ("CmdTabPreview", "Preview"): "Preview",
                ("ElegooPrepare", "Volume"): "Volume",
                ("ElegooPrepare", "Weight"): "Weight",
                ("ElegooPrepare", "Layers"): "Layers",
                ("ElegooPrepare", "Thickness"): "Layer Thickness",
                ("ElegooPrepare", "Time"): "Print Time",
                ("ElegooPrepare", "Price"): "Price",
                ("ElegooMeshTreeView", "Platform"): "Platform",
                ("ElegooMeshTreeView", "Outside"): "Outside",
                ("DialogHollow", "Manual"): "Manual",
                ("DialogCollision", "Auto"): "Auto",
                ("DialogCollision", "Collision Check"): "Collision \nDetection",
                ("DialogCollision", "Remove Collision"): "Remove Collision",
                ("DialogFix", "Vertices:"): "Vertices:",
                ("DialogFix", "Bad orientation:"): "Incorrect normals:",
                ("DialogMeasure", "Length:"): "Length:",
                ("CmdMeasurement", "Point To Point"): "Point to Point",
                ("VoxStart", "Machine Name"): "Machine Name",
                ("DialogSlicing", "Bottom Layer Count"): "Bottom Layer Count",
                ("PrinterSetDialog", "Tolerance compensation :"): "Tolerance Compensation:",
                ("ScriptItem", "Baseboard"): "Baseboard",
                ("ScriptItem", "Critical Angle"): "Critical Angle",
                ("ScriptItem", "Enable Baseboard"): "Enable Baseboard",
                ("VoxSupportGeneration", "Generate Internal Support for Shell"): (
                    "Generate Internal Support for Shell"
                ),
            }
        )
    )
    fr_qm.write_bytes(
        build_qm_bytes(
            {
                ("CmdTabStart", "Start"): "Démarrer",
                ("CmdTabPrepare", "Prepare"): "Préparer",
                ("CmdTabPreview", "Preview"): "Aperçu",
                ("ElegooPrepare", "Volume"): "Volume",
                ("ElegooPrepare", "Weight"): "Poids",
                ("ElegooPrepare", "Layers"): "Couches",
                ("ElegooPrepare", "Thickness"): "Épaisseur de couche",
                ("ElegooPrepare", "Time"): "Durée d'impression",
                ("ElegooPrepare", "Price"): "Prix",
                ("ElegooMeshTreeView", "Platform"): "Plateforme",
                ("ElegooMeshTreeView", "Outside"): "Extérieur",
                ("DialogHollow", "Manual"): "Manuel",
                ("DialogCollision", "Auto"): "Auto",
                ("DialogCollision", "Collision Check"): "Détection de collision",
                ("DialogCollision", "Remove Collision"): "Supprimer collision",
                ("DialogFix", "Vertices:"): "Sommets :",
                ("DialogFix", "Bad orientation:"): "Normales incorrectes :",
                ("DialogMeasure", "Length:"): "Longueur :",
                ("CmdMeasurement", "Point To Point"): "Point à point",
                ("VoxStart", "Machine Name"): "Nom de la machine",
                ("DialogSlicing", "Bottom Layer Count"): "Nombre de couches inférieures",
                ("PrinterSetDialog", "Tolerance compensation :"): "Compensation de tolérance :",
                ("ScriptItem", "Baseboard"): "Socle",
                ("ScriptItem", "Critical Angle"): "Angle critique",
                ("ScriptItem", "Enable Baseboard"): "Activer le socle",
                ("VoxSupportGeneration", "Generate Internal Support for Shell"): (
                    "Générer un support interne pour la coque"
                ),
            }
        )
    )
    zh_qm.write_bytes(
        build_qm_bytes(
            {
                ("ElegooPrepare", "Volume"): "体积",
                ("ElegooPrepare", "Weight"): "重量",
                ("ElegooPrepare", "Layers"): "层",
                ("ElegooPrepare", "Thickness"): "层厚",
                ("ElegooPrepare", "Time"): "打印时间",
                ("ElegooPrepare", "Price"): "价格",
                ("ElegooMeshTreeView", "Platform"): "构建板",
                ("ElegooMeshTreeView", "Outside"): "构建板外",
                ("DialogFix", "Vertices:"): "顶点数：",
                ("DialogFix", "Bad orientation:"): "错误法向：",
            }
        )
    )

    fr_cat = load_catalog_from_qm(fr_qm, english_qm_path=eng_qm)
    zh_cat = load_catalog_from_qm(zh_qm, english_qm_path=eng_qm)

    # 1. French plate tree with European decimal commas
    fr_plate_tree = {
        "name": "ELEGOO SatelLite",
        "control_type": "WindowControl",
        "children": [
            {
                "control_type": "MenuItemControl",
                "class_name": "QAction",
                "name": "Démarrer",
                "toggle_state": 0,
            },
            {
                "control_type": "MenuItemControl",
                "class_name": "QAction",
                "name": "Préparer",
                "toggle_state": 1,
            },
            {
                "control_type": "GroupControl",
                "class_name": "ELEGOO::BasicInfoDockWidget",
                "children": [
                    {"control_type": "TextControl", "name": "X"},
                    {"control_type": "TextControl", "name": "211,680 mm"},
                    {"control_type": "TextControl", "name": "Volume"},
                    {"control_type": "TextControl", "name": "14,250 ml"},
                    {"control_type": "TextControl", "name": "Poids"},
                    {"control_type": "TextControl", "name": "16,388 g"},
                    {"control_type": "TextControl", "name": "Couches"},
                    {"control_type": "TextControl", "name": "840"},
                    {"control_type": "TextControl", "name": "Épaisseur de couche"},
                    {"control_type": "TextControl", "name": "50um"},
                    {"control_type": "TextControl", "name": "Durée d'impression"},
                    {"control_type": "TextControl", "name": "1h42m15s"},
                    {"control_type": "TextControl", "name": "Prix"},
                    {"control_type": "TextControl", "name": "€0,49"},
                ],
            },
            {
                "control_type": "TreeControl",
                "class_name": "ELEGOO::ElegooMeshTreeView",
                "children": [
                    {"control_type": "TreeItemControl", "name": "Plateforme # 1"},
                    {"control_type": "TreeItemControl", "name": "piece_a"},
                    {"control_type": "TreeItemControl", "name": "Extérieur"},
                    {"control_type": "TreeItemControl", "name": "piece_b"},
                ],
            },
            {
                "control_type": "GroupControl",
                "class_name": "Elegoo::WidgetModelCheck",
                "children": [
                    {"control_type": "ComboBoxControl", "class_name": "VoxComboBox", "value": "Manuel"},
                ],
            },
        ],
    }

    parsed_fr = parse_plate_state_tree(fr_plate_tree, catalog=fr_cat)
    assert parsed_fr["active_tab"] == "Prepare"
    assert parsed_fr["build_plate_mm"] == {"x": 211.68}
    assert parsed_fr["telemetry"]["volume_ml"] == 14.25
    assert parsed_fr["telemetry"]["weight_g"] == 16.388
    assert parsed_fr["telemetry"]["layers"] == 840
    assert parsed_fr["telemetry"]["layer_thickness_um"] == 50.0
    assert parsed_fr["telemetry"]["print_time_s"] == 6135
    assert parsed_fr["telemetry"]["price"] == "€0,49"
    assert parsed_fr["parts"] == {
        "on_platform": ["piece_a"],
        "outside_platform": ["piece_b"],
        "total_count": 2,
    }
    assert parsed_fr["cavity_check"] is not None
    assert parsed_fr["cavity_check"]["check_type"] == "Manual"

    # 2. Chinese repair report with full-width colons
    zh_repair = {
        "control_type": "WindowControl",
        "class_name": "DialogAutoRepair",
        "children": [
            {"control_type": "TextControl", "name": "顶点数："},
            {"control_type": "EditControl", "value": "120"},
            {"control_type": "EditControl", "value": "118"},
            {"control_type": "TextControl", "name": "错误法向："},
            {"control_type": "EditControl", "value": "6"},
            {"control_type": "EditControl", "value": "0"},
        ],
    }
    rep = parse_repair_report_tree(zh_repair, catalog=zh_cat)
    assert rep["before"] == {"vertices": 120, "incorrect_normals": 6}
    assert rep["after"] == {"vertices": 118, "incorrect_normals": 0}
    assert rep["repaired_fields"] == ["vertices", "incorrect_normals"]

    # 3. French slice settings (including Qt-elided label with '…'), measure, collision, and support advanced trees
    fr_slice = {
        "control_type": "GroupControl",
        "class_name": "VoxStart::DeviceInfo_Central_ParamWidget",
        "children": [
            {"control_type": "TextControl", "name": "Nom de la machine"},
            {"control_type": "EditControl", "value": "Saturn 4 Ultra 16K"},
            {"control_type": "TextControl", "name": "Nombre de couches inférieu…"},
            {"control_type": "SpinnerControl", "value": "5"},
            {"control_type": "TextControl", "name": "Compensation de tolérance"},
            {"control_type": "SpinnerControl", "value": "0,050"},
        ],
    }
    s_parsed = parse_slice_settings_tree(fr_slice, catalog=fr_cat)
    assert s_parsed["device"]["machine_name"] == "Saturn 4 Ultra 16K"
    assert s_parsed["parameters"]["bottom_layer_count"] == 5
    assert s_parsed["advanced"]["tolerance_compensation_mm"] == 0.05

    fr_measure = {
        "control_type": "WindowControl",
        "class_name": "DockWidgetMeasurement",
        "children": [
            {"control_type": "ComboBoxControl", "value": "Point à point"},
            {"control_type": "TextControl", "name": "Longueur :"},
            {"control_type": "TextControl", "name": "12,50 mm"},
        ],
    }
    m_parsed = parse_measure_tree(fr_measure, catalog=fr_cat)
    assert m_parsed["measure_type"] == "Point to Point"
    assert m_parsed["length"] == "12,50 mm"

    fr_col = {
        "control_type": "GroupControl",
        "class_name": "Elegoo::WidgetCollisionCheck",
        "children": [
            {"control_type": "TextControl", "name": "Détection de collision"},
            {"control_type": "TextControl", "name": "Des collisions ont été détectées."},
            {"control_type": "ComboBoxControl", "class_name": "VoxComboBox", "value": "Auto"},
        ],
    }
    c_parsed = parse_collision_check_tree(fr_col, catalog=fr_cat)
    assert c_parsed["detection_type"] == "Auto"
    assert c_parsed["status_message"] == "Des collisions ont été détectées."

    fr_sup = {
        "control_type": "WindowControl",
        "class_name": "Elegoo::DialogSupportParamInTabPrepare",
        "children": [
            {"control_type": "CheckBoxControl", "toggle_state": 1},
            {
                "control_type": "TextControl",
                "class_name": "VoxLabel",
                "name": "Générer un support interne pour la coque",
            },
            {"control_type": "TextControl", "class_name": "VoxLabel", "name": "Angle critique"},
            {"control_type": "SpinnerControl", "value": "45,0"},
            {
                "control_type": "GroupControl",
                "class_name": "Elegoo::SupportParamDetailWidget",
                "children": [
                    {
                        "control_type": "CheckBoxControl",
                        "class_name": "ElegooPushButton",
                        "children": [{"control_type": "TextControl", "name": "Socle"}],
                    },
                    {"control_type": "TextControl", "class_name": "VoxLabel", "name": "Activer le socle"},
                    {"control_type": "CheckBoxControl", "class_name": "QCheckBox", "toggle_state": 1},
                ],
            },
        ],
    }
    sup_parsed = parse_support_advanced_tree(fr_sup, catalog=fr_cat)
    assert sup_parsed["settings"]["Generate Internal Support for Shell"] is True
    assert sup_parsed["settings"]["Critical Angle"] == 45.0
    assert sup_parsed["sections"]["Baseboard"]["Enable Baseboard"] is True

    # Default English catalog sanity & language display-name resolution
    assert ENGLISH_CATALOG.is_english is True
    assert isinstance(LocaleCatalog(), LocaleCatalog)
    assert resolve_language_display_name("de") == "Deutsch"
    assert resolve_language_display_name("French") == "Français"
    assert resolve_language_display_name("zh-CN") == "中文简体"
    assert resolve_language_display_name("Português") == "Português"
    loaded_fr = load_catalog_for_language("Français", tmp_path)
    assert loaded_fr is not None and loaded_fr.language == "fr"


def test_remote_printing_i18n_keys() -> None:
    fr_cat = LocaleCatalog(
        language="fr",
        messages={
            ("DialogSlicing", "Remote Printing"): "Impression à distance",
            ("VoxNetManage", "Print Directly"): "Imprimer maintenant",
            ("VoxCommons", "Print Now"): "Imprimer maintenant",
            ("VoxNetManage", "Send Print"): "Envoyer pour imprimer",
            ("VoxNetManage", "Send File Successfully"): "Fichier envoyé avec succès",
        },
    )
    assert fr_cat.labels("label_remote_printing")[0] == "Impression à distance"
    assert fr_cat.labels("remote_send_to_print")[0] == "Envoyer pour imprimer"
    assert fr_cat.labels("remote_send_success")[0] == "Fichier envoyé avec succès"
    assert fr_cat.button_candidates("Print Now")[0] == "Imprimer maintenant"
