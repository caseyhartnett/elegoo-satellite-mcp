"""Plain-text output parsers for `UVtoolsCmd` subcommands."""

from __future__ import annotations

import re
from typing import Any

ANSI_ESCAPE_RE = re.compile(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")
KV_COLON_RE = re.compile(r"^\s*([A-Za-z0-9_./ ()\-]+?)\s*:\s*(.*?)\s*$")
KV_EQUALS_RE = re.compile(r"^\s*([A-Za-z0-9_./ ()\-]+?)\s*=\s*(.*?)\s*$")
LAYER_NUM_RE = re.compile(r"\b(?:layer|index)\s*#?\s*(\d+)\b", re.IGNORECASE)


def strip_ansi(text: str) -> str:
    return ANSI_ESCAPE_RE.sub("", text or "")


def coerce_scalar(raw: str) -> Any:
    """Convert numeric/boolean strings to native JSON types while preserving units when mixed."""
    val = raw.strip()
    if val.lower() == "true":
        return True
    if val.lower() == "false":
        return False
    if re.fullmatch(r"-?\d+", val):
        try:
            return int(val)
        except ValueError:
            return val
    if re.fullmatch(r"-?\d+\.\d+", val):
        try:
            return float(val)
        except ValueError:
            return val
    return val


def parse_print_properties(stdout: str) -> dict[str, Any]:
    """Parse `UVtoolsCmd print-properties` plain-text output into structured metadata."""
    cleaned = strip_ansi(stdout)
    properties: dict[str, Any] = {}
    unparsed_lines: list[str] = []

    for raw_line in cleaned.splitlines():
        line = raw_line.strip()
        if not line or set(line) <= {"-", "=", "*"}:
            continue
        if line.startswith(("Opening file ", "Detecting issues:", "Saving file ", "Total properties:")):
            continue
        m = KV_COLON_RE.match(line) or KV_EQUALS_RE.match(line)
        if m:
            key = m.group(1).strip()
            val = coerce_scalar(m.group(2))
            properties[key] = val
            # Parse inline comma-separated Header key:value pairs (e.g. ProfileName, SoftwareVersion)
            if key == "Header" and isinstance(val, str):
                for part in val.split(","):
                    hm = KV_COLON_RE.match(part.strip())
                    if hm:
                        hkey = f"Header.{hm.group(1).strip()}"
                        properties[hkey] = coerce_scalar(hm.group(2))
        else:
            unparsed_lines.append(line)

    # Extract commonly queried summary fields under normalized snake_case keys
    summary = {
        "machine_name": _pick(properties, "MachineName", "Header.MachineName", "PrinterName"),
        "profile_name": _pick(properties, "Header.ProfileName", "ProfileName", "MaterialName"),
        "slicer_name": _pick(properties, "Header.SoftwareName", "SlicerName"),
        "slicer_version": _pick(properties, "Header.SoftwareVersion", "SoftwareVersion"),
        "resolution_x": _pick(properties, "ResolutionX", "DisplayPixelsX"),
        "resolution_y": _pick(properties, "ResolutionY", "DisplayPixelsY"),
        "pixel_width_um": _pick(properties, "PixelWidthMicrons"),
        "pixel_height_um": _pick(properties, "PixelHeightMicrons"),
        "display_width_mm": _pick(properties, "DisplayWidth"),
        "display_height_mm": _pick(properties, "DisplayHeight"),
        "layer_count": _pick(properties, "LayerCount", "Count", "TotalLayers"),
        "layer_height_mm": _pick(properties, "LayerHeight"),
        "print_height_mm": _pick(properties, "PrintHeight"),
        "exposure_time_s": _pick(properties, "ExposureTime", "NormalExposureTime"),
        "bottom_exposure_time_s": _pick(properties, "BottomExposureTime"),
        "bottom_layers_count": _pick(
            properties, "BottomLayerCount", "BottomLayersCount", "Header.BottomLayerCount"
        ),
        "transition_layers_count": _pick(properties, "TransitionLayerCount"),
        "lift_height_mm": _pick(properties, "LiftHeightTotal", "LiftHeight", "LiftDistance"),
        "lift_speed_mm_min": _pick(properties, "LiftSpeed"),
        "retract_speed_mm_min": _pick(properties, "RetractSpeed"),
        "wait_time_before_cure_s": _pick(properties, "WaitTimeBeforeCure", "LightOffDelay"),
        "wait_time_after_cure_s": _pick(properties, "WaitTimeAfterCure"),
        "wait_time_after_lift_s": _pick(properties, "WaitTimeAfterLift"),
        "material_grams": _pick(properties, "MaterialGrams"),
        "material_cost": _pick(properties, "MaterialCost"),
        "print_time_s": _pick(properties, "Header.PrintTime", "PrintTime"),
        "print_time_string": _pick(properties, "PrintTimeString"),
    }

    return {
        "summary": {k: v for k, v in summary.items() if v is not None},
        "properties": properties,
        "extra_lines": unparsed_lines[:40] if unparsed_lines else [],
    }


def parse_print_issues(stdout: str) -> dict[str, Any]:
    """Parse `UVtoolsCmd print-issues` plain-text report into issue categories & layer lists."""
    cleaned = strip_ansi(stdout)
    categories: dict[str, list[dict[str, Any]]] = {
        "islands": [],
        "suction_cups": [],
        "resin_traps": [],
        "overhangs": [],
        "empty_layers": [],
        "touching_bounds": [],
        "other": [],
    }

    current_bucket = "other"
    raw_entries: list[str] = []

    for raw_line in cleaned.splitlines():
        line = raw_line.strip()
        if not line or set(line) <= {"-", "=", "*"}:
            continue
        low = line.lower()

        if line.startswith(("Opening file ", "Detecting issues:")):
            continue
        if "no issues" in low or "0 issues" in low or re.fullmatch(r"issues:\s*0", low):
            continue
        if re.fullmatch(r"issues:\s*\d+", low):
            continue

        # Detect section headers or inline issue prefixes
        matched_bucket = _classify_issue_bucket(low)
        if matched_bucket and (line.endswith(":") or "detected" in low or "found" in low) and len(line) < 70:
            current_bucket = matched_bucket
            raw_entries.append(line)
            continue

        bucket = matched_bucket or current_bucket
        layer_match = LAYER_NUM_RE.search(line)
        entry: dict[str, Any] = {"detail": line}
        if layer_match:
            entry["layer"] = int(layer_match.group(1))
        categories[bucket].append(entry)
        raw_entries.append(line)

    counts = {k: len(v) for k, v in categories.items()}
    total = sum(counts.values())
    # Cap verbose per-category lists so huge 16K reports don't blow up LLM context windows
    capped_categories = {k: v[:100] for k, v in categories.items() if v}

    return {
        "has_issues": total > 0,
        "total_issues": total,
        "counts": counts,
        "issues": capped_categories,
        "raw_preview": raw_entries[:60],
    }


def _classify_issue_bucket(low_line: str) -> str | None:
    if "island" in low_line:
        return "islands"
    if "suction" in low_line:
        return "suction_cups"
    if "resin trap" in low_line or "resin-trap" in low_line or "resintrap" in low_line:
        return "resin_traps"
    if "overhang" in low_line:
        return "overhangs"
    if "empty layer" in low_line or "empty-layer" in low_line:
        return "empty_layers"
    if "touching bound" in low_line or "touching-bound" in low_line:
        return "touching_bounds"
    return None


def _pick(mapping: dict[str, Any], *keys: str) -> Any:
    lower_map = {k.lower(): v for k, v in mapping.items()}
    for k in keys:
        if k in mapping:
            return mapping[k]
        if k.lower() in lower_map:
            return lower_map[k.lower()]
    return None
