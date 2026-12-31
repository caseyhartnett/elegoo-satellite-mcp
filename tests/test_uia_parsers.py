"""Unit tests for ELEGOO SatelLite UIA state & telemetry tree parsers."""

from __future__ import annotations

import json
from pathlib import Path

from elegoo_satellite_mcp.uia.state import (
    parse_collision_check_tree,
    parse_device_detail_tree,
    parse_duration_seconds,
    parse_measure_tree,
    parse_plate_state_tree,
    parse_repair_report_tree,
    parse_slice_settings_tree,
    parse_support_advanced_tree,
)

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def test_parse_captured_empty_plate_fixture() -> None:
    raw = json.loads((FIXTURES_DIR / "uia_empty_plate.json").read_text(encoding="utf-8"))
    tree = raw["windows"][0]["tree"]
    parsed = parse_plate_state_tree(tree)

    assert parsed["active_tab"] == "Prepare"
    assert parsed["parts"] == {"on_platform": [], "outside_platform": [], "total_count": 0}


def test_parse_prepare_tab_telemetry_and_parts() -> None:
    synthetic_tree = {
        "name": "ELEGOO SatelLite",
        "control_type": "WindowControl",
        "class_name": "WindowClass",
        "children": [
            {
                "control_type": "TextControl",
                "class_name": "LabelTitleBar",
                "automation_id": "MainWidget.MianWindowTitlebar.TitleContent",
                "name": "ELEGOO SatelLite - [*benchy_plate]",
            },
            {
                "control_type": "WindowControl",
                "class_name": "QDockWidget",
                "automation_id": "MainWidget.MainWindow.PartListDock",
                "name": "Part List",
                "children": [
                    {
                        "control_type": "GroupControl",
                        "class_name": "ELEGOO::BasicInfoDockWidget",
                        "children": [
                            {
                                "control_type": "ComboBoxControl",
                                "class_name": "VoxComboBox",
                                "value": "ELEGOO Saturn 4 Ultra 16K",
                                "children": [
                                    {
                                        "control_type": "ListItemControl",
                                        "name": "ELEGOO Saturn 4 Ultra 16K",
                                    },
                                    {
                                        "control_type": "ListItemControl",
                                        "name": "--Select/Delete Printer--",
                                    },
                                ],
                            },
                            {
                                "control_type": "ComboBoxControl",
                                "class_name": "VoxComboBox",
                                "value": "Space Grey 8K ABS-Like 3.0",
                                "children": [
                                    {"control_type": "ListItemControl", "name": "Normal"},
                                    {
                                        "control_type": "ListItemControl",
                                        "name": "Space Grey 8K ABS-Like 3.0",
                                    },
                                ],
                            },
                            {"control_type": "TextControl", "name": "X"},
                            {"control_type": "TextControl", "name": "211.680 mm"},
                            {"control_type": "TextControl", "name": "Y"},
                            {"control_type": "TextControl", "name": "118.370 mm"},
                            {"control_type": "TextControl", "name": "Z"},
                            {"control_type": "TextControl", "name": "220.000 mm"},
                            {"control_type": "TextControl", "name": "Volume"},
                            {"control_type": "TextControl", "name": "14.250 ml"},
                            {"control_type": "TextControl", "name": "Weight"},
                            {"control_type": "TextControl", "name": "16.388 g"},
                            {"control_type": "TextControl", "name": "Layers"},
                            {"control_type": "TextControl", "name": "840"},
                            {"control_type": "TextControl", "name": "Layer Thickness"},
                            {"control_type": "TextControl", "name": "50um"},
                            {"control_type": "TextControl", "name": "Print Time"},
                            {"control_type": "TextControl", "name": "1h42m15s"},
                            {"control_type": "TextControl", "name": "Price"},
                            {"control_type": "TextControl", "name": "$0.492"},
                        ],
                    },
                    {
                        "control_type": "TreeControl",
                        "class_name": "ELEGOO::ElegooMeshTreeView",
                        "children": [
                            {"control_type": "TreeItemControl", "name": "Platform # 1"},
                            {"control_type": "TreeItemControl", "name": "benchy_hull"},
                            {"control_type": "TreeItemControl", "name": "benchy_chimney"},
                            {"control_type": "TreeItemControl", "name": "Outside"},
                            {"control_type": "TreeItemControl", "name": "spare_part"},
                        ],
                    },
                    {
                        "control_type": "GroupControl",
                        "class_name": "Elegoo::WidgetModelCheck",
                        "children": [
                            {"control_type": "SpinnerControl", "class_name": "QSpinBox", "value": "5"},
                            {
                                "control_type": "ComboBoxControl",
                                "class_name": "VoxComboBox",
                                "value": "Auto",
                            },
                            {"control_type": "TableControl", "class_name": "QTableWidget", "children": []},
                        ],
                    },
                ],
            },
        ],
    }

    state = parse_plate_state_tree(synthetic_tree)
    assert state["project_name"] == "benchy_plate"
    assert state["has_unsaved_changes"] is True
    assert state["active_tab"] == "Prepare"
    assert state["printer"] == "ELEGOO Saturn 4 Ultra 16K"
    assert state["available_printers"] == ["ELEGOO Saturn 4 Ultra 16K"]
    assert state["resin"] == "Space Grey 8K ABS-Like 3.0"
    assert state["available_resins"] == ["Normal", "Space Grey 8K ABS-Like 3.0"]
    assert state["build_plate_mm"] == {"x": 211.68, "y": 118.37, "z": 220.0}
    assert state["parts"] == {
        "on_platform": ["benchy_hull", "benchy_chimney"],
        "outside_platform": ["spare_part"],
        "total_count": 3,
    }
    assert state["telemetry"] == {
        "volume_ml": 14.25,
        "weight_g": 16.388,
        "layers": 840,
        "layer_thickness_um": 50.0,
        "print_time": "1h42m15s",
        "print_time_s": 6135,
        "price": "$0.492",
    }
    assert state["cavity_check"] == {
        "max_cavity_number": 5,
        "check_type": "Auto",
        "cavity_count": 0,
        "cavities": [],
    }


def test_parse_preview_tab_and_duration_formats() -> None:
    preview_tree = {
        "name": "ELEGOO SatelLite",
        "control_type": "WindowControl",
        "children": [
            {
                "control_type": "WindowControl",
                "class_name": "QDockWidget",
                "automation_id": "MainWidget.MainWindow.SliceOperationDock",
                "children": [
                    {
                        "control_type": "TextControl",
                        "automation_id": "prefix.AllProjectWidget.DeviceTextLabel",
                        "name": "ELEGOO Mars 5 Ultra",
                    },
                    {
                        "control_type": "TextControl",
                        "automation_id": "prefix.AllProjectWidget.ResinTextLabel",
                        "name": "Standard Grey",
                    },
                    {
                        "control_type": "TextControl",
                        "automation_id": "prefix.AllProjectWidget.LayerCountTextLabel",
                        "name": "320",
                    },
                    {
                        "control_type": "TextControl",
                        "automation_id": "prefix.AllProjectWidget.LayerThicknessTextLabel",
                        "name": "35um",
                    },
                ],
            }
        ],
    }

    state = parse_plate_state_tree(preview_tree)
    assert state["active_tab"] == "Preview"
    assert state["printer"] == "ELEGOO Mars 5 Ultra"
    assert state["resin"] == "Standard Grey"
    assert state["telemetry"]["layers"] == 320
    assert state["telemetry"]["layer_thickness_um"] == 35.0
    assert parse_duration_seconds("0h29min42s") == 1782
    assert parse_duration_seconds("2h0m0s") == 7200


def test_parse_repair_report_and_collision_trees() -> None:
    repair_tree = {
        "control_type": "WindowControl",
        "class_name": "DialogAutoRepair",
        "children": [
            {"control_type": "TextControl", "name": "Vertices:"},
            {"control_type": "EditControl", "value": "120"},
            {"control_type": "EditControl", "value": "118"},
            {"control_type": "TextControl", "name": "Triangles:"},
            {"control_type": "EditControl", "value": "240"},
            {"control_type": "EditControl", "value": "236"},
            {"control_type": "TextControl", "name": "Bad edges:"},
            {"control_type": "EditControl", "value": "4"},
            {"control_type": "EditControl", "value": "0"},
            {"control_type": "TextControl", "name": "Holes:"},
            {"control_type": "EditControl", "value": "2"},
            {"control_type": "EditControl", "value": "0"},
            {"control_type": "TextControl", "name": "Intersections:"},
            {"control_type": "EditControl", "value": "0"},
            {"control_type": "EditControl", "value": "0"},
        ],
    }
    rep = parse_repair_report_tree(repair_tree)
    assert rep["before"] == {
        "vertices": 120,
        "triangles": 240,
        "bad_edges": 4,
        "holes": 2,
        "intersections": 0,
    }
    assert rep["after"] == {
        "vertices": 118,
        "triangles": 236,
        "bad_edges": 0,
        "holes": 0,
        "intersections": 0,
    }
    assert rep["repaired_fields"] == ["vertices", "triangles", "bad_edges", "holes"]

    collision_tree = {
        "control_type": "GroupControl",
        "class_name": "Elegoo::WidgetCollisionCheck",
        "children": [
            {"control_type": "TextControl", "name": "Collisions between models detected."},
            {
                "control_type": "TableControl",
                "class_name": "QTableWidget",
                "children": [
                    {"control_type": "DataItemControl", "name": "Group 1"},
                    {"control_type": "DataItemControl", "name": "Separate"},
                ],
            },
            {"control_type": "ComboBoxControl", "class_name": "VoxComboBox", "value": "Manual"},
        ],
    }
    col = parse_collision_check_tree(collision_tree)
    assert col == {
        "detection_type": "Manual",
        "status_message": "Collisions between models detected.",
        "collision_count": 1,
        "collisions": [{"collision_group": "Group 1", "action": "Separate"}],
    }


def test_parse_slice_settings_and_support_advanced_trees() -> None:
    slice_tree = {
        "control_type": "GroupControl",
        "class_name": "VoxStart::DeviceInfoWidget",
        "children": [
            {
                "control_type": "GroupControl",
                "class_name": "VoxStart::DeviceInfo_LeftBarWidget",
                "children": [
                    {"control_type": "TextControl", "automation_id": "row.nameLabel", "name": "Normal"},
                    {"control_type": "TextControl", "automation_id": "row.nameLabel", "name": "ABS-Like 3.0"},
                ],
            },
            {
                "control_type": "GroupControl",
                "class_name": "VoxStart::DeviceInfo_Central_ParamWidget",
                "children": [
                    {"control_type": "TextControl", "name": "Machine Name"},
                    {"control_type": "EditControl", "value": "ELEGOO Saturn 4 Ultra 16K"},
                    {"control_type": "EditControl", "automation_id": "x.lineEditResinBrand", "value": "ELEGOO"},
                    {"control_type": "EditControl", "automation_id": "x.lineEditResinNameText", "value": "ABS-Like 3.0"},
                    {"control_type": "SpinnerControl", "automation_id": "x._resinDenistyValue", "value": "1.150"},
                    {"control_type": "SpinnerControl", "automation_id": "x._resinCostUnitValue", "value": "30.000"},
                    {"control_type": "ComboBoxControl", "automation_id": "x._cbx_CostUnit", "value": "USD"},
                    {"control_type": "ComboBoxControl", "automation_id": "x._cbx_CostUnit", "value": "kg"},
                    {"control_type": "TextControl", "name": "Layer Height"},
                    {"control_type": "SpinnerControl", "value": "0.050"},
                    {"control_type": "TextControl", "name": "Bottom Layer Count"},
                    {"control_type": "SpinnerControl", "value": "5"},
                    {"control_type": "TextControl", "name": "Transition Layers"},
                    {"control_type": "SpinnerControl", "value": "7"},
                    {"control_type": "SpinnerControl", "automation_id": "p.Bottom Exposure Time", "value": "26.00"},
                    {"control_type": "SpinnerControl", "automation_id": "p.Exposure Time", "value": "1.40"},
                    {"control_type": "SpinnerControl", "automation_id": "p.Wait before cure", "value": "1.50"},
                    {"control_type": "TextControl", "name": "Anti-Aliasing Level"},
                    {"control_type": "ComboBoxControl", "value": "1 [Disable]"},
                    {"control_type": "TextControl", "name": "Light PWM"},
                    {"control_type": "SpinnerControl", "value": "255 "},
                ],
            },
        ],
    }
    parsed_slice = parse_slice_settings_tree(slice_tree)
    assert parsed_slice["configurations"] == ["Normal", "ABS-Like 3.0"]
    assert parsed_slice["device"]["machine_name"] == "ELEGOO Saturn 4 Ultra 16K"
    assert parsed_slice["resin"]["brand"] == "ELEGOO"
    assert parsed_slice["resin"]["currency"] == "USD"
    assert parsed_slice["resin"]["price_unit"] == "kg"
    assert parsed_slice["parameters"]["layer_height_mm"] == 0.05
    assert parsed_slice["parameters"]["bottom_layer_count"] == 5
    assert parsed_slice["parameters"]["bottom_exposure_s"] == 26.0
    assert parsed_slice["parameters"]["exposure_s"] == 1.4
    assert parsed_slice["advanced"]["anti_aliasing_level"] == "1 [Disable]"
    assert parsed_slice["advanced"]["light_pwm"] == 255

    support_tree = {
        "control_type": "WindowControl",
        "class_name": "Elegoo::DialogSupportParamInTabPrepare",
        "children": [
            {"control_type": "ComboBoxControl", "class_name": "VoxComboBox", "value": "EVO_0-30mm"},
            {"control_type": "CheckBoxControl", "class_name": "QCheckBox", "toggle_state": 1},
            {"control_type": "TextControl", "class_name": "VoxLabel", "name": "Generate Internal Support for Shell"},
            {"control_type": "TextControl", "class_name": "VoxLabel", "name": "Critical Angle"},
            {"control_type": "SpinnerControl", "value": "40.00"},
            {"control_type": "TextControl", "class_name": "VoxLabel", "name": "Tip Width"},
            {"control_type": "SpinnerControl", "value": "0.250"},
            {
                "control_type": "GroupControl",
                "class_name": "Elegoo::SupportParamDetailWidget",
                "children": [
                    {
                        "control_type": "CheckBoxControl",
                        "class_name": "ElegooPushButton",
                        "children": [{"control_type": "TextControl", "name": "Baseboard"}],
                    },
                    {"control_type": "TextControl", "class_name": "VoxLabel", "name": "Enable Baseboard"},
                    {"control_type": "CheckBoxControl", "class_name": "VoxCheckBoxTip", "toggle_state": 1},
                    {"control_type": "TextControl", "class_name": "VoxLabel", "name": "Baseboard Height"},
                    {"control_type": "SpinnerControl", "value": "0.500"},
                    {"control_type": "TextControl", "class_name": "VoxLabel", "name": "Baseboard Type"},
                    {"control_type": "ComboBoxControl", "class_name": "VoxComboBoxTip", "value": "Convex Hull"},
                ],
            },
        ],
    }
    sup = parse_support_advanced_tree(support_tree)
    assert sup["support_type"] == "EVO_0-30mm"
    assert sup["settings"] == {
        "Generate Internal Support for Shell": True,
        "Critical Angle": 40.0,
        "Tip Width": 0.25,
    }
    assert sup["sections"]["Baseboard"] == {
        "Enable Baseboard": True,
        "Baseboard Height": 0.5,
        "Baseboard Type": "Convex Hull",
    }


def test_parse_device_detail_and_measure_trees() -> None:
    device_tree = {
        "control_type": "GroupControl",
        "class_name": "VoxNetManager::DeviceDetailWidget",
        "children": [
            {"control_type": "EditControl", "automation_id": "d.NameText", "value": "Lab Printer"},
            {"control_type": "TextControl", "automation_id": "d.BrandText", "name": "ELEGOO"},
            {"control_type": "TextControl", "automation_id": "d.TypeText", "name": "Saturn 4 Ultra 16K"},
            {"control_type": "TextControl", "automation_id": "d.DeviceIPText", "name": "192.0.2.10"},
            {"control_type": "TextControl", "automation_id": "d.ProtocolVersionText", "name": "V3.0.0"},
            {"control_type": "TextControl", "automation_id": "d.FirmwareVersionText", "name": "V1.5.7"},
            {"control_type": "TextControl", "automation_id": "d.TempOfUVLEDText", "name": "25 °C"},
            {"control_type": "TextControl", "automation_id": "d.TempOfResinText", "name": "25 °C / 30 °C"},
        ],
    }
    dev = parse_device_detail_tree(device_tree)
    assert dev["open"] is True
    assert dev["name"] == "Lab Printer"
    assert dev["protocol_version"] == "V3.0.0"
    assert dev["resin_tank_temp"] == "25 °C / 30 °C"

    measure_tree = {
        "control_type": "WindowControl",
        "class_name": "DockWidgetMeasurement",
        "children": [
            {"control_type": "ComboBoxControl", "value": "Point to Point"},
            {"control_type": "TextControl", "name": "Length:"},
            {"control_type": "TextControl", "name": "12.500 mm"},
            {"control_type": "TextControl", "name": "DX: 10.000 mm, DY: 7.500 mm, DZ: 0.000 mm"},
            {"control_type": "TextControl", "name": "P1: 0.000, 0.000, 0.000"},
            {"control_type": "TextControl", "name": "P2: 10.000, 7.500, 0.000"},
        ],
    }
    meas = parse_measure_tree(measure_tree)
    assert meas == {
        "measure_type": "Point to Point",
        "length": "12.500 mm",
        "deltas": "DX: 10.000 mm, DY: 7.500 mm, DZ: 0.000 mm",
        "p1": "0.000, 0.000, 0.000",
        "p2": "10.000, 7.500, 0.000",
    }
