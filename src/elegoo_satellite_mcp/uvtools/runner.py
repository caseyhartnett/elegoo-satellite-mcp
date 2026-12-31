"""Async subprocess wrapper around `UVtoolsCmd` for sliced `.goo` / `.ctb` files."""

from __future__ import annotations

import asyncio
import shutil
import time
from pathlib import Path
from typing import Any

from elegoo_satellite_mcp.config import AppConfig
from elegoo_satellite_mcp.uvtools.parsers import (
    parse_print_issues,
    parse_print_properties,
    strip_ansi,
)

UVTOOLS_INSTALL_HINT = (
    "Install UVtools (https://github.com/sn4k3/UVtools) or set UVTOOLS_CMD to the "
    "full path of UVtoolsCmd.exe."
)


class UVtoolsRunner:
    """Executes `UVtoolsCmd` operations safely and parses output into JSON."""

    def __init__(self, config: AppConfig) -> None:
        self._config = config

    @property
    def cmd_path(self) -> Path | None:
        return self._config.uvtools_cmd

    def unavailable_payload(self) -> dict[str, Any]:
        return {
            "ok": False,
            "available": False,
            "error": "UVtoolsCmd executable not found.",
            "install_hint": UVTOOLS_INSTALL_HINT,
        }

    async def exec_cmd(
        self,
        args: list[str],
        *,
        timeout_s: float = 120.0,
        quiet: bool = True,
    ) -> dict[str, Any]:
        """Run `UVtoolsCmd` asynchronously with `--no-progress` and capture stdout/stderr."""
        exe = self.cmd_path
        if exe is None or not exe.is_file():
            return self.unavailable_payload()

        global_flags = ["--no-progress"]
        if quiet:
            global_flags.insert(0, "-q")

        full_cmd = [str(exe), *global_flags, *args]
        t0 = time.perf_counter()
        proc = await asyncio.create_subprocess_exec(
            *full_cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            out_bytes, err_bytes = await asyncio.wait_for(proc.communicate(), timeout=timeout_s)
        except TimeoutError:
            proc.kill()
            await proc.communicate()
            return {
                "ok": False,
                "available": True,
                "error": f"UVtoolsCmd timed out after {timeout_s}s",
                "command": full_cmd,
            }

        elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
        stdout = strip_ansi(out_bytes.decode("utf-8", errors="replace")).strip()
        stderr = strip_ansi(err_bytes.decode("utf-8", errors="replace")).strip()
        combined_low = f"{stdout}\n{stderr}".lower()
        # Note: UVtoolsCmd 2.x returns exit code 1 even on successful operations;
        # real failures emit stderr messages or CLI parse errors / exceptions.
        has_cli_error = bool(stderr) or any(
            err_marker in combined_low
            for err_marker in (
                "unrecognized command or argument",
                "unhandled exception",
                "system.io.filenotfoundexception",
                "file not found",
                "exception:",
            )
        )
        ok = (proc.returncode in (0, 1)) and not has_cli_error
        return {
            "ok": ok,
            "available": True,
            "exit_code": proc.returncode,
            "elapsed_ms": elapsed_ms,
            "stdout": stdout,
            "stderr": stderr,
            **({"error": stderr or stdout[:300]} if not ok else {}),
        }

    async def get_version(self) -> str | None:
        if self.cmd_path is None:
            return None
        res = await self.exec_cmd(["--version"], timeout_s=10.0, quiet=False)
        if res.get("ok") and res.get("stdout"):
            return str(res["stdout"]).splitlines()[0].strip()
        return None

    async def inspect_slice(self, file_path: str) -> dict[str, Any]:
        """Read sliced header properties quickly using `--partial-mode`."""
        target = Path(file_path).expanduser().resolve()
        if not target.is_file():
            return {"ok": False, "error": f"Slice file not found: {target}"}

        res = await self.exec_cmd(
            ["print-properties", str(target), "--partial-mode"],
            timeout_s=45.0,
            quiet=False,
        )
        if not res.get("ok"):
            return res

        parsed = parse_print_properties(res["stdout"])
        return {
            "ok": True,
            "file_path": str(target),
            "size_bytes": target.stat().st_size,
            "elapsed_ms": res["elapsed_ms"],
            **parsed,
        }

    async def analyze_slice(
        self,
        file_path: str,
        *,
        islands: bool = True,
        suction_cups: bool = True,
        resin_traps: bool = True,
        overhangs: bool = False,
        empty_layers: bool = True,
        touching_bounds: bool = True,
        timeout_s: float = 180.0,
    ) -> dict[str, Any]:
        """Run UVtools issue detection on a sliced `.goo` / `.ctb` file."""
        target = Path(file_path).expanduser().resolve()
        if not target.is_file():
            return {"ok": False, "error": f"Slice file not found: {target}"}

        flags: list[str] = []
        if islands:
            flags.append("--islands")
        if suction_cups:
            flags.append("--suction-cups")
        if resin_traps:
            flags.append("--resin-traps")
        if overhangs:
            flags.append("--overhangs")
        if empty_layers:
            flags.append("--empty-layers")
        if touching_bounds:
            flags.append("--touching-bounds")

        if not flags:
            return {"ok": False, "error": "At least one issue check flag must be enabled."}

        res = await self.exec_cmd(
            ["print-issues", str(target), *flags],
            timeout_s=timeout_s,
            quiet=False,
        )
        if not res.get("ok"):
            return res

        parsed = parse_print_issues(res["stdout"])
        return {
            "ok": True,
            "file_path": str(target),
            "checks_enabled": flags,
            "elapsed_ms": res["elapsed_ms"],
            **parsed,
        }

    async def patch_params(
        self,
        file_path: str,
        properties: dict[str, str | int | float],
        *,
        output_path: str | None = None,
        overwrite: bool = False,
    ) -> dict[str, Any]:
        """Patch print parameters (`ExposureTime`, `BottomExposureTime`, `LiftHeight`, etc.)."""
        src = Path(file_path).expanduser().resolve()
        if not src.is_file():
            return {"ok": False, "error": f"Slice file not found: {src}"}
        if not properties:
            return {"ok": False, "error": "No properties provided to patch."}

        dest = _resolve_dest_path(src, output_path=output_path, suffix="_patched", overwrite=overwrite)
        if dest != src:
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)

        prop_args = [f"{k}={v}" for k, v in properties.items()]
        res = await self.exec_cmd(["set-properties", str(dest), *prop_args], timeout_s=90.0)
        if not res.get("ok"):
            return res

        return {
            "ok": True,
            "input_path": str(src),
            "output_path": str(dest),
            "size_bytes": dest.stat().st_size,
            "patched_properties": properties,
            "elapsed_ms": res["elapsed_ms"],
        }

    async def fix_slice(
        self,
        file_path: str,
        *,
        output_path: str | None = None,
        overwrite: bool = False,
        repair_islands: bool = True,
        repair_resin_traps: bool = True,
        repair_suction_cups: bool = True,
        remove_empty_layers: bool = False,
        timeout_s: float = 300.0,
    ) -> dict[str, Any]:
        """Auto-repair slice issues via `UVtoolsCmd run OperationRepairLayers -p DetectIssues=true`."""
        src = Path(file_path).expanduser().resolve()
        if not src.is_file():
            return {"ok": False, "error": f"Slice file not found: {src}"}

        dest = _resolve_dest_path(src, output_path=output_path, suffix="_fixed", overwrite=overwrite)
        dest.parent.mkdir(parents=True, exist_ok=True)

        op_props = [
            "-p",
            "DetectIssues=true",
            "-p",
            f"RepairIslands={'true' if repair_islands else 'false'}",
            "-p",
            f"RepairResinTraps={'true' if repair_resin_traps else 'false'}",
            "-p",
            f"RepairSuctionCups={'true' if repair_suction_cups else 'false'}",
            "-p",
            f"RemoveEmptyLayers={'true' if remove_empty_layers else 'false'}",
        ]
        res = await self.exec_cmd(
            ["run", str(src), "OperationRepairLayers", *op_props, "-o", str(dest)],
            timeout_s=timeout_s,
            quiet=False,
        )
        if not res.get("ok") or not dest.is_file():
            return {
                **res,
                "ok": False,
                "error": res.get("error") or f"OperationRepairLayers did not create output file: {dest}",
            }

        return {
            "ok": True,
            "input_path": str(src),
            "output_path": str(dest),
            "size_bytes": dest.stat().st_size,
            "repairs_enabled": {
                "repair_islands": repair_islands,
                "repair_resin_traps": repair_resin_traps,
                "repair_suction_cups": repair_suction_cups,
                "remove_empty_layers": remove_empty_layers,
            },
            "elapsed_ms": res["elapsed_ms"],
        }

    async def convert_slice(
        self,
        file_path: str,
        target_format: str,
        *,
        output_path: str | None = None,
    ) -> dict[str, Any]:
        """Convert between MSLA formats (e.g., `goo`, `ctb`, `sl1`, `photon`)."""
        src = Path(file_path).expanduser().resolve()
        if not src.is_file():
            return {"ok": False, "error": f"Slice file not found: {src}"}

        fmt = target_format.strip().lstrip(".").lower()
        if not fmt:
            return {"ok": False, "error": "target_format cannot be empty."}

        if output_path:
            dest = Path(output_path).expanduser().resolve()
        else:
            dest = src.with_suffix(f".{fmt}")
        dest.parent.mkdir(parents=True, exist_ok=True)

        res = await self.exec_cmd(["convert", str(src), fmt, str(dest)], timeout_s=180.0)
        if not res.get("ok"):
            return res

        return {
            "ok": True,
            "input_path": str(src),
            "output_path": str(dest),
            "format": fmt,
            "size_bytes": dest.stat().st_size if dest.exists() else 0,
            "elapsed_ms": res["elapsed_ms"],
        }


def _resolve_dest_path(
    src: Path,
    *,
    output_path: str | None,
    suffix: str,
    overwrite: bool,
) -> Path:
    if output_path:
        dest = Path(output_path).expanduser().resolve()
        if dest.exists() and not overwrite and dest != src:
            raise FileExistsError(f"Output file already exists (set overwrite=True): {dest}")
        return dest
    if overwrite:
        return src
    return src.with_name(f"{src.stem}{suffix}{src.suffix}")
