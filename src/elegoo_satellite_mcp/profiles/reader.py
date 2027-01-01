"""Offline reader for ELEGOO SatelLite resin and printer profiles (`.data` JSON)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from elegoo_satellite_mcp.types import (
    DeviceListResult,
    MaterialProfile,
    NetworkDevice,
    ProfileListResult,
    ProfileOrigin,
    ProfileSourceFilter,
)


def parse_material_data_file(
    path: Path,
    *,
    source: ProfileOrigin = "builtin",
) -> MaterialProfile | None:
    """Parse a single VoxelDance/SatelLite `.data` profile file into normalized metadata.

    Backup files (``*_backup.data``) and malformed JSON documents are skipped.

    Args:
        path: Filesystem path to the `.data` profile JSON file.
        source: Origin label indicating whether the file came from the user's
            AppData directory (``"user"``) or SatelLite's install tree (``"builtin"``).

    Returns:
        Normalized :class:`~elegoo_satellite_mcp.types.MaterialProfile` dictionary,
        or ``None`` if the file is a backup, unreadable, or lacks a ``platitem`` object.
    """
    if path.stem.endswith("_backup"):
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        return None

    plat = raw.get("platitem")
    if not isinstance(plat, dict):
        return None

    vd_printer = plat.get("vd_printer") or {}
    active = vd_printer.get("vd_active_printer") or {}
    cloud_resin = active.get("cloudResinExtraParam") or {}
    print_para = active.get("vd_printer_printer_para") or {}
    resin_para = active.get("vd_printer_resin_para") or {}
    machine_para = vd_printer.get("vd_printer_machine_para") or {}

    profile_name = active.get("vd_resine_profilename") or plat.get("name") or path.stem
    printer_name = cloud_resin.get("cloudResinPrinterName") or plat.get("type") or ""
    company = active.get("vd_resine_company") or cloud_resin.get("cloudResinPrinterBrand") or ""

    thickness_mm = _round_opt(print_para.get("vd_printer_printer_para_thickness"), 4)
    return {
        "id": path.stem,
        "source": source,
        "profile_name": str(profile_name).strip(),
        "printer_name": str(printer_name).strip(),
        "brand": str(company).strip(),
        "resin_type": str(resin_para.get("vd_printer_resin_para_type") or "").strip(),
        "color_hex": cloud_resin.get("cloudResinColor") or None,
        "layer_thickness_mm": thickness_mm,
        "layer_thickness_um": round(thickness_mm * 1000, 1) if thickness_mm is not None else None,
        "exposure_s": _round_opt(print_para.get("vd_printer_printer_para_exposure_time"), 3),
        "bottom_exposure_s": _round_opt(print_para.get("vd_printer_printer_para_bottom_exposure_time"), 3),
        "bottom_layers": print_para.get("vd_printer_printer_para_bottom_layer"),
        "transition_layers": print_para.get("vd_printer_printer_para_tanslate_layer_count"),
        "lift_distance_mm": _sum_opt(
            print_para.get("vd_printer_printer_para_lift_dis"),
            print_para.get("vd_printer_printer_slow_lift_dis"),
        ),
        "bottom_lift_distance_mm": _sum_opt(
            print_para.get("vd_printer_printer_para_bootom_lift_dis"),
            print_para.get("vd_printer_printer_slow_bottom_lift_dis"),
        ),
        "lift_speed_mm_min": _round_opt(print_para.get("vd_printer_printer_para_lift_speed"), 1),
        "retract_speed_mm_min": _round_opt(print_para.get("vd_printer_printer_para_back_speed"), 1),
        "light_off_delay_s": _round_opt(print_para.get("vd_printer_printer_para_lightoff_delay"), 3),
        "density_g_cm3": _round_opt(resin_para.get("vd_printer_resin_para_density"), 3),
        "cost_per_unit": _round_opt(resin_para.get("vd_printer_resin_para_cost"), 2),
        "resolution_px": {
            "x": machine_para.get("vd_printer_machine_para_resx"),
            "y": machine_para.get("vd_printer_machine_para_resy"),
        },
        "pixel_size_um": {
            "x": _round_opt(machine_para.get("vd_printer_machine_para_pixel_x"), 3),
            "y": _round_opt(machine_para.get("vd_printer_machine_para_pixel_y"), 3),
        },
    }


def list_local_profiles(
    *,
    install_dir: Path | None,
    appdata_dir: Path | None,
    printer_filter: str = "",
    resin_filter: str = "",
    source_filter: ProfileSourceFilter = "all",
    limit: int = 50,
) -> ProfileListResult:
    """Scan local user and built-in `.data` profiles with optional substring filters.

    User profiles take precedence over built-in profiles when ``(id, profile_name)``
    keys collide. Results are sorted with user profiles first, then alphabetically by
    printer and profile name.

    Args:
        install_dir: SatelLite installation directory containing built-in material profiles.
        appdata_dir: SatelLite AppData directory containing user-defined material profiles.
        printer_filter: Optional case-insensitive substring matched against ``printer_name``.
        resin_filter: Optional case-insensitive substring matched against ``profile_name``
            or ``resin_type``.
        source_filter: Which profile directories to scan (``"all"``, ``"user"``, or ``"builtin"``).
        limit: Maximum number of profiles returned (clamped to ``1..250``).

    Returns:
        :class:`~elegoo_satellite_mcp.types.ProfileListResult` containing scan totals
        and matched profiles.
    """
    entries: dict[tuple[str, str], MaterialProfile] = {}
    search_roots: list[tuple[ProfileOrigin, Path]] = []

    if appdata_dir and source_filter in ("all", "user"):
        user_mat = appdata_dir / "CommonData" / "material"
        try:
            if user_mat.is_dir():
                search_roots.append(("user", user_mat))
        except OSError:
            pass

    if install_dir and source_filter in ("all", "builtin"):
        builtin_mat = install_dir / "resources" / "resin" / "material"
        try:
            if builtin_mat.is_dir():
                search_roots.append(("builtin", builtin_mat))
        except OSError:
            pass

    p_needle = printer_filter.strip().lower()
    r_needle = resin_filter.strip().lower()

    total_scanned = 0
    for source, folder in search_roots:
        try:
            data_files = sorted(folder.glob("*.data"))
        except OSError:
            continue
        for data_file in data_files:
            if data_file.stem.endswith("_backup"):
                continue
            total_scanned += 1
            parsed = parse_material_data_file(data_file, source=source)
            if not parsed:
                continue
            if p_needle and p_needle not in parsed["printer_name"].lower():
                continue
            if r_needle and (
                r_needle not in parsed["profile_name"].lower()
                and r_needle not in parsed["resin_type"].lower()
            ):
                continue
            # Prefer user overrides over builtin when IDs collide
            key = (parsed["id"], parsed["profile_name"])
            if key not in entries:
                entries[key] = parsed

    matched = list(entries.values())
    matched.sort(
        key=lambda item: (0 if item["source"] == "user" else 1, item["printer_name"], item["profile_name"])
    )
    capped = matched[: max(1, min(limit, 250))]
    return {
        "total_scanned": total_scanned,
        "matched_count": len(matched),
        "returned_count": len(capped),
        "profiles": capped,
    }


def list_local_devices(
    *,
    appdata_dir: Path | None,
    query: str = "",
) -> DeviceListResult:
    """Read configured LAN printers from SatelLite's ``DeviceData/devices.json`` offline.

    Preserves SatelLite's ``deviceOrder`` so each entry's ``row_index`` aligns with
    the row position displayed in ``VoxNetManager::DeviceListTableView``.

    Args:
        appdata_dir: SatelLite user AppData directory, or ``None`` if unavailable.
        query: Optional case-insensitive substring matched against device name,
            model, brand, serial number, IP address, or device ID.

    Returns:
        :class:`~elegoo_satellite_mcp.types.DeviceListResult` with matching devices.
    """
    if not appdata_dir:
        return {"devices_file": None, "device_count": 0, "devices": []}

    devices_path = appdata_dir / "DeviceData" / "devices.json"
    try:
        if not devices_path.is_file():
            return {"devices_file": None, "device_count": 0, "devices": []}
        raw = json.loads(devices_path.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        return {"devices_file": str(devices_path), "device_count": 0, "devices": []}

    if not isinstance(raw, dict):
        return {"devices_file": str(devices_path), "device_count": 0, "devices": []}

    raw_devices = raw.get("devices")
    if not isinstance(raw_devices, dict):
        return {"devices_file": str(devices_path), "device_count": 0, "devices": []}

    raw_order = raw.get("deviceOrder")
    ordered_sns: list[str] = []
    seen: set[str] = set()
    if isinstance(raw_order, list):
        for sn in raw_order:
            sn_str = str(sn).strip()
            if sn_str and sn_str in raw_devices and sn_str not in seen:
                ordered_sns.append(sn_str)
                seen.add(sn_str)
    for sn in raw_devices:
        sn_str = str(sn).strip()
        if sn_str and sn_str not in seen:
            ordered_sns.append(sn_str)
            seen.add(sn_str)

    all_devices: list[NetworkDevice] = []
    for row_index, sn in enumerate(ordered_sns):
        entry = raw_devices.get(sn)
        if not isinstance(entry, dict):
            continue
        all_devices.append(
            {
                "row_index": row_index,
                "serial_number": sn,
                "name": str(entry.get("Name") or "").strip(),
                "brand": str(entry.get("BrandName") or "").strip(),
                "model": str(entry.get("MachineName") or "").strip(),
                "ip": str(entry.get("MainboardIP") or "").strip(),
                "device_id": str(entry.get("Id") or "").strip(),
            }
        )

    needle = query.strip().lower()
    if needle:
        filtered = [
            dev
            for dev in all_devices
            if needle in dev["name"].lower()
            or needle in dev["model"].lower()
            or needle in dev["brand"].lower()
            or needle in dev["serial_number"].lower()
            or needle in dev["ip"].lower()
            or needle in dev["device_id"].lower()
        ]
    else:
        filtered = all_devices

    return {
        "devices_file": str(devices_path),
        "device_count": len(filtered),
        "devices": filtered,
    }


def _round_opt(val: Any, ndigits: int) -> float | None:
    """Round a numeric JSON field to ``ndigits`` decimal places, or return ``None``."""
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return round(float(val), ndigits)
    return None


def _sum_opt(a: Any, b: Any) -> float | None:
    """Sum two optional numeric fields (e.g., normal + slow lift distance) rounded to 3 decimals."""
    nums = [float(x) for x in (a, b) if isinstance(x, (int, float)) and not isinstance(x, bool)]
    return round(sum(nums), 3) if nums else None


__all__ = ["list_local_devices", "list_local_profiles", "parse_material_data_file"]
