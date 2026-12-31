"""Unit tests for ELEGOO SatelLite UIA state & telemetry tree parsers."""

from __future__ import annotations

import json
from pathlib import Path

from elegoo_satellite_mcp.uia.state import parse_duration_seconds, parse_plate_state_tree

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
