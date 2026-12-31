"""Unit tests for `UVtoolsCmd` plain-text output parsers."""

from __future__ import annotations

from elegoo_satellite_mcp.uvtools.parsers import parse_print_issues, parse_print_properties

SAMPLE_UVTOOLS_PROPERTIES = """\
Opening file sample_cube.goo: Done in 0.13s
-------------------------
FileType: Binary
Header: Version: V3.0, SoftwareName: ELEGOO SatelLite, SoftwareVersion: 1.0.2.43, MachineName: ELEGOO Saturn 4 Ultra 16K, ProfileName: ABS-Like 3.0 - Direct Stamps, LayerCount: 200, PrintTime: 1782
ResolutionX: 15120
ResolutionY: 6230
DisplayWidth: 211.68
DisplayHeight: 118.37
LayerHeight: 0.05
LayerCount: 200
BottomLayerCount: 5
TransitionLayerCount: 6
ExposureTime: 1.4
BottomExposureTime: 26
WaitTimeBeforeCure: 1.5
WaitTimeAfterCure: 0.5
WaitTimeAfterLift: 1.2
LiftHeightTotal: 0.05
LiftSpeed: 0.05
RetractSpeed: 0.05
PixelWidthMicrons: 14
PixelHeightMicrons: 19
PrintHeight: 10
MaterialGrams: 1.15
MaterialCost: 0.034
PrintTimeString: 13h46m
-------------------------
Total properties: 272
"""

SAMPLE_CLEAN_ISSUES = """\
Opening file sample_cube.goo: Done in 0.96s
Detecting issues: Done in 5.04s
Issues: 0
"""

SAMPLE_DETECTED_ISSUES = """\
Opening file model.goo: Done in 0.85s
Detecting issues: Done in 4.10s
Issues: 4
Islands detected:
  Island on layer 42 (18 px)
  Island on layer 87 (9 px)
Suction cups detected:
  Suction cup on layer 110 (area 24.5 mm2)
Resin traps detected:
  Resin trap on layer 64
"""


def test_parse_print_properties_extracts_16k_goo_header() -> None:
    parsed = parse_print_properties(SAMPLE_UVTOOLS_PROPERTIES)
    summary = parsed["summary"]
    assert summary["machine_name"] == "ELEGOO Saturn 4 Ultra 16K"
    assert summary["profile_name"] == "ABS-Like 3.0 - Direct Stamps"
    assert summary["slicer_name"] == "ELEGOO SatelLite"
    assert summary["slicer_version"] == "1.0.2.43"
    assert summary["resolution_x"] == 15120
    assert summary["resolution_y"] == 6230
    assert summary["layer_count"] == 200
    assert summary["layer_height_mm"] == 0.05
    assert summary["exposure_time_s"] == 1.4
    assert summary["bottom_exposure_time_s"] == 26
    assert summary["bottom_layers_count"] == 5
    assert summary["print_time_s"] == 1782


def test_parse_print_issues_zero_issues() -> None:
    parsed = parse_print_issues(SAMPLE_CLEAN_ISSUES)
    assert parsed["has_issues"] is False
    assert parsed["total_issues"] == 0
    assert parsed["issues"] == {}


def test_parse_print_issues_categorizes_layers() -> None:
    parsed = parse_print_issues(SAMPLE_DETECTED_ISSUES)
    assert parsed["has_issues"] is True
    assert parsed["total_issues"] == 4
    assert parsed["counts"]["islands"] == 2
    assert parsed["counts"]["suction_cups"] == 1
    assert parsed["counts"]["resin_traps"] == 1
    assert parsed["issues"]["islands"][0]["layer"] == 42
    assert parsed["issues"]["suction_cups"][0]["layer"] == 110
    assert parsed["issues"]["resin_traps"][0]["layer"] == 64
