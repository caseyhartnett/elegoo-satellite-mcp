"""Unit tests for VoxelDance / ELEGOO SatelLite `.data` profile reader."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from elegoo_satellite_mcp.profiles.reader import (
    list_local_devices,
    list_local_profiles,
    parse_material_data_file,
)


def _make_sample_data(
    *,
    profile_name: str = "ABS-Like 3.0 - Direct Stamps",
    printer_name: str = "ELEGOO Saturn 4 Ultra 16K",
    resin_type: str = "ABS-Like",
    exposure_s: float = 1.4,
    bottom_exposure_s: float = 26.0,
    thickness_mm: float = 0.0500000007,
) -> dict[str, Any]:
    """Build a minimal synthetic VoxelDance `.data` JSON payload for testing."""
    return {
        "platitem": {
            "name": "",
            "vd_printer": {
                "vd_active_printer": {
                    "cloudResinExtraParam": {
                        "cloudResinColor": "#7B8084",
                        "cloudResinPrinterBrand": "ELEGOO",
                        "cloudResinPrinterName": printer_name,
                    },
                    "vd_printer_printer_para": {
                        "vd_printer_printer_para_exposure_time": exposure_s,
                        "vd_printer_printer_para_bottom_exposure_time": bottom_exposure_s,
                        "vd_printer_printer_para_bottom_layer": 5,
                        "vd_printer_printer_para_tanslate_layer_count": 6,
                        "vd_printer_printer_para_lift_dis": 2.0,
                        "vd_printer_printer_slow_lift_dis": 3.0,
                        "vd_printer_printer_para_bootom_lift_dis": 2.0,
                        "vd_printer_printer_slow_bottom_lift_dis": 3.0,
                        "vd_printer_printer_para_lift_speed": 75.0,
                        "vd_printer_printer_para_back_speed": 230.0,
                        "vd_printer_printer_para_lightoff_delay": 0.5,
                        "vd_printer_printer_para_thickness": thickness_mm,
                    },
                    "vd_printer_resin_para": {
                        "vd_printer_resin_para_cost": 30.0,
                        "vd_printer_resin_para_density": 1.15,
                        "vd_printer_resin_para_type": resin_type,
                    },
                    "vd_resine_company": "ELEGOO",
                    "vd_resine_profilename": profile_name,
                },
                "vd_printer_machine_para": {
                    "vd_printer_machine_para_resx": 15120,
                    "vd_printer_machine_para_resy": 6230,
                    "vd_printer_machine_para_pixel_x": 14.0,
                    "vd_printer_machine_para_pixel_y": 19.0,
                },
            },
        }
    }


def test_parse_material_data_file(tmp_path: Path) -> None:
    p = tmp_path / "1042.data"
    p.write_text(json.dumps(_make_sample_data()), encoding="utf-8")

    parsed = parse_material_data_file(p, source="user")
    assert parsed is not None
    assert parsed["id"] == "1042"
    assert parsed["source"] == "user"
    assert parsed["profile_name"] == "ABS-Like 3.0 - Direct Stamps"
    assert parsed["printer_name"] == "ELEGOO Saturn 4 Ultra 16K"
    assert parsed["layer_thickness_mm"] == 0.05
    assert parsed["layer_thickness_um"] == 50.0
    assert parsed["exposure_s"] == 1.4
    assert parsed["bottom_exposure_s"] == 26.0
    assert parsed["lift_distance_mm"] == 5.0
    assert parsed["resolution_px"] == {"x": 15120, "y": 6230}


def test_backup_files_skipped_and_user_overrides_builtin(tmp_path: Path) -> None:
    install_dir = tmp_path / "install"
    appdata_dir = tmp_path / "appdata"
    builtin_mat = install_dir / "resources" / "resin" / "material"
    user_mat = appdata_dir / "CommonData" / "material"
    builtin_mat.mkdir(parents=True)
    user_mat.mkdir(parents=True)

    (builtin_mat / "10.data").write_text(
        json.dumps(_make_sample_data(profile_name="Standard Grey", exposure_s=2.5)),
        encoding="utf-8",
    )
    (user_mat / "10.data").write_text(
        json.dumps(_make_sample_data(profile_name="Standard Grey", exposure_s=2.1)),
        encoding="utf-8",
    )
    (user_mat / "10_backup.data").write_text(
        json.dumps(_make_sample_data(profile_name="Standard Grey", exposure_s=9.9)),
        encoding="utf-8",
    )

    res = list_local_profiles(install_dir=install_dir, appdata_dir=appdata_dir)
    assert res["matched_count"] == 1
    assert res["profiles"][0]["source"] == "user"
    assert res["profiles"][0]["exposure_s"] == 2.1


def test_list_local_devices_preserves_order_and_filters(tmp_path: Path) -> None:
    appdata_dir = tmp_path / "appdata"
    dev_dir = appdata_dir / "DeviceData"
    dev_dir.mkdir(parents=True)
    (dev_dir / "devices.json").write_text(
        json.dumps(
            {
                "deviceOrder": ["sn_second", "sn_first"],
                "devices": {
                    "sn_first": {
                        "BrandName": "ELEGOO",
                        "Id": "id-1",
                        "MachineName": "Mars 5 Ultra",
                        "MainboardIP": "192.0.2.20",
                        "Name": "Desk Mars",
                    },
                    "sn_second": {
                        "BrandName": "ELEGOO",
                        "Id": "id-2",
                        "MachineName": "Saturn 4 Ultra 16K",
                        "MainboardIP": "192.0.2.10",
                        "Name": "Resin One",
                    },
                },
            }
        ),
        encoding="utf-8",
    )

    all_res = list_local_devices(appdata_dir=appdata_dir)
    assert all_res["device_count"] == 2
    assert [d["serial_number"] for d in all_res["devices"]] == ["sn_second", "sn_first"]
    assert all_res["devices"][0]["row_index"] == 0
    assert all_res["devices"][0]["name"] == "Resin One"
    assert all_res["devices"][1]["row_index"] == 1
    assert all_res["devices"][1]["model"] == "Mars 5 Ultra"

    # Filtered queries preserve original table row_index
    by_ip = list_local_devices(appdata_dir=appdata_dir, query="192.0.2.20")
    assert by_ip["device_count"] == 1
    assert by_ip["devices"][0]["name"] == "Desk Mars"
    assert by_ip["devices"][0]["row_index"] == 1

    # Missing AppData returns empty result cleanly
    missing = list_local_devices(appdata_dir=tmp_path / "does_not_exist")
    assert missing == {"devices_file": None, "device_count": 0, "devices": []}
