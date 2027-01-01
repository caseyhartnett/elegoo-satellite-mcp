"""Tests for MCPServer tool registration, annotations, and real stdio JSON-RPC framing."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

import elegoo_satellite_mcp
from elegoo_satellite_mcp.config import AppConfig
from elegoo_satellite_mcp.server import create_mcp_server

EXPECTED_TOOLS = {
    # Layer 1A: Read-only & diagnostics
    "satellite_doctor",
    "satellite_status",
    "satellite_plate_state",
    "satellite_list_profiles",
    "satellite_list_devices",
    "satellite_ui_dump",
    "satellite_screenshot",
    "satellite_device_details",
    # Layer 1B: Controlled GUI actions
    "satellite_launch",
    "satellite_dismiss_dialog",
    "satellite_select_printer",
    "satellite_select_resin",
    "satellite_import_model",
    "satellite_manage_parts",
    "satellite_orient_and_arrange",
    "satellite_cavity_check",
    "satellite_apply_supports",
    "satellite_slice",
    "satellite_export",
    "satellite_remote_print",
    "satellite_save_project",
    "satellite_transform",
    "satellite_duplicate_array",
    "satellite_hollow",
    "satellite_holes",
    "satellite_repair_mesh",
    "satellite_cut",
    "satellite_boolean",
    "satellite_merge_or_split",
    "satellite_label",
    "satellite_measure",
    "satellite_collision_check",
    "satellite_slice_settings",
    "satellite_support_settings",
    "satellite_preferences",
    "satellite_resin_calibration",
    # Layer 2: UVtools CLI
    "slice_inspect",
    "slice_analyze",
    "slice_fix",
    "slice_patch_params",
    "slice_convert",
}


@pytest.mark.asyncio
async def test_mcp_stdio_handshake_tool_list_and_clean_stdout(tmp_path: Path) -> None:
    """Spawn the real CLI over stdio and verify JSON-RPC framing, tool schemas, and annotations."""
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "elegoo_satellite_mcp.cli"],
    )
    async with stdio_client(params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            init_res = await session.initialize()
            assert init_res.server_info.name == "elegoo-satellite-mcp"

            tools_res = await session.list_tools()
            names = {t.name for t in tools_res.tools}
            assert names == EXPECTED_TOOLS
            assert not any(name.startswith("satelite_") for name in names)

            for tool in tools_res.tools:
                assert tool.annotations is not None
                assert tool.description
                props = (tool.input_schema or {}).get("properties", {})
                for param_name, prop_schema in props.items():
                    assert prop_schema.get("description"), (
                        f"Tool '{tool.name}' parameter '{param_name}' is missing a schema description"
                    )

            # Invoke an offline read-only tool over real stdio
            call_res = await session.call_tool("satellite_list_profiles", {"limit": 3})
            assert not call_res.is_error


def test_create_mcp_server_with_explicit_config(tmp_path: Path) -> None:
    """Verify server factory works with an explicit AppConfig and package ships py.typed."""
    cfg = AppConfig(
        satellite_exe=None,
        satellite_install_dir=None,
        satellite_appdata_dir=None,
        uvtools_cmd=None,
        screenshot_dir=tmp_path / "shots",
    )
    srv = create_mcp_server(cfg)
    assert srv.name == "elegoo-satellite-mcp"
    pkg_dir = Path(elegoo_satellite_mcp.__file__).parent
    assert (pkg_dir / "py.typed").is_file()
