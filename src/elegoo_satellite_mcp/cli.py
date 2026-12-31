"""CLI entrypoint for `elegoo-satellite-mcp` (`stdio` MCP server + `--doctor`)."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Sequence
from typing import Any

from elegoo_satellite_mcp import __version__
from elegoo_satellite_mcp.config import AppConfig
from elegoo_satellite_mcp.server import create_mcp_server
from elegoo_satellite_mcp.uia.state import collect_doctor_report
from elegoo_satellite_mcp.uia.worker import get_uia_worker
from elegoo_satellite_mcp.uvtools.runner import UVtoolsRunner


async def _run_doctor(config: AppConfig) -> dict[str, Any]:
    """Run asynchronous environment and UIA/UVtools diagnostics.

    Args:
        config: Resolved local application configuration.

    Returns:
        Structured health report containing pass/fail checks, detected paths,
        and actionable issue descriptions.
    """
    uv_ver = await UVtoolsRunner(config).get_version()
    if sys.platform == "win32":
        return await get_uia_worker().run(collect_doctor_report, config, uv_ver, worker_timeout_s=20.0)
    return {
        "healthy": False,
        "error": f"Windows UI Automation requires win32 (current platform: {sys.platform}).",
        "uvtools_version": uv_ver,
    }


def main(argv: Sequence[str] | None = None) -> int:
    """Parse CLI arguments and start either `--doctor` diagnostics or the MCP stdio server.

    Args:
        argv: Optional command-line arguments. Defaults to ``sys.argv[1:]`` when ``None``.

    Returns:
        Process exit code (``0`` on success or healthy doctor check; ``1`` when
        ``--doctor`` detects an unhealthy environment).
    """
    parser = argparse.ArgumentParser(
        prog="elegoo-satellite-mcp",
        description="Lightweight Windows UIA + UVtools MCP server for ELEGOO SatelLite",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    parser.add_argument(
        "--doctor",
        action="store_true",
        help="Run local environment, UIA desktop, SatelLite, and UVtools health diagnostics and exit.",
    )
    args = parser.parse_args(argv)

    config = AppConfig.load()
    if args.doctor:
        report = asyncio.run(_run_doctor(config))
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 0 if report.get("healthy") else 1

    server = create_mcp_server(config)
    server.run(transport="stdio")
    return 0


__all__ = ["main"]


if __name__ == "__main__":
    raise SystemExit(main())
