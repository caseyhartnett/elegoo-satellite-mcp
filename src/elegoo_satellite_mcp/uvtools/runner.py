"""Async subprocess wrapper around `UVtoolsCmd` for sliced `.goo` / `.ctb` files."""

from __future__ import annotations

import asyncio
import shutil
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Final

from elegoo_satellite_mcp.config import AppConfig
from elegoo_satellite_mcp.types import UVtoolsCommandResult
from elegoo_satellite_mcp.uvtools.parsers import (
    parse_print_issues,
    parse_print_properties,
    strip_ansi,
)

UVTOOLS_INSTALL_HINT: Final[str] = (
    "Install UVtools (https://github.com/sn4k3/UVtools) or set UVTOOLS_CMD to the "
    "full path of UVtoolsCmd.exe."
)


class UVtoolsRunner:
    """Executes `UVtoolsCmd` operations asynchronously and parses output into JSON."""

    def __init__(self, config: AppConfig) -> None:
        """Initialize the runner with the resolved application configuration.

        Args:
            config: Application configuration containing the resolved ``uvtools_cmd`` path.
        """
        self._config = config

    @property
    def cmd_path(self) -> Path | None:
        """Resolved path to ``UVtoolsCmd.exe``, or ``None`` if unavailable."""
        return self._config.uvtools_cmd

    def unavailable_payload(self) -> UVtoolsCommandResult:
        """Return a standardized error payload when ``UVtoolsCmd`` is not installed."""
        return {
            "ok": False,
            "available": False,
            "error": "UVtoolsCmd executable not found.",
            "install_hint": UVTOOLS_INSTALL_HINT,
        }

    async def exec_cmd(
        self,
        args: Sequence[str],
        *,
        timeout_s: float = 120.0,
        quiet: bool = True,
    ) -> UVtoolsCommandResult:
        """Run ``UVtoolsCmd`` asynchronously with global flags placed before the subcommand.

        Note:
            ``UVtoolsCmd`` 2.x returns exit code ``1`` even on successful commands;
            genuine failures are identified via non-empty ``stderr`` or known CLI
            exception markers in the output.

        Args:
            args: Subcommand and arguments passed after global ``UVtoolsCmd`` flags.
            timeout_s: Maximum wall-clock time before killing the subprocess.
            quiet: When ``True``, prepends ``-q`` alongside ``--no-progress``.

        Returns:
            :class:`~elegoo_satellite_mcp.types.UVtoolsCommandResult` with status,
            exit code, elapsed time, and ANSI-stripped stdout/stderr.
        """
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
        result: UVtoolsCommandResult = {
            "ok": ok,
            "available": True,
            "exit_code": proc.returncode,
            "elapsed_ms": elapsed_ms,
            "stdout": stdout,
            "stderr": stderr,
        }
        if not ok:
            result["error"] = stderr or stdout[:300]
        return result

    async def get_version(self) -> str | None:
        """Query the installed ``UVtoolsCmd`` version string.

        Returns:
            First line of ``UVtoolsCmd --version`` output, or ``None`` if unavailable.
        """
        if self.cmd_path is None:
            return None
        res = await self.exec_cmd(["--version"], timeout_s=10.0, quiet=False)
        stdout = res.get("stdout", "")
        if res.get("ok") and stdout:
            return stdout.splitlines()[0].strip()
        return None

    async def inspect_slice(self, file_path: str) -> dict[str, Any]:
        """Read sliced header properties quickly using ``--partial-mode``.

        Using ``--partial-mode`` avoids decoding full 16K layer bitmaps into memory.

        Args:
            file_path: Path to a sliced ``.goo``, ``.ctb``, or other UVtools-supported file.

        Returns:
            Result dictionary containing normalized ``summary``, raw ``properties``,
            file size, and elapsed milliseconds.
        """
        target = Path(file_path).expanduser().resolve()
        if not target.is_file():
            return {"ok": False, "error": f"Slice file not found: {target}"}

        res = await self.exec_cmd(
            ["print-properties", str(target), "--partial-mode"],
            timeout_s=45.0,
            quiet=False,
        )
        if not res.get("ok"):
            return dict(res)

        parsed = parse_print_properties(res.get("stdout", ""))
        return {
            "ok": True,
            "file_path": str(target),
            "size_bytes": target.stat().st_size,
            "elapsed_ms": res.get("elapsed_ms"),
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
        """Run UVtools per-layer issue detection on a sliced ``.goo`` / ``.ctb`` file.

        Args:
            file_path: Path to the sliced resin print file.
            islands: Detect unsupported pixel islands.
            suction_cups: Detect enclosed suction cup volumes.
            resin_traps: Detect uncured resin traps.
            overhangs: Detect unsupported overhang geometry.
            empty_layers: Detect blank/empty layers.
            touching_bounds: Detect geometry touching LCD build-plate boundaries.
            timeout_s: Subprocess timeout in seconds.

        Returns:
            Result dictionary containing categorized issue counts and affected layers.
        """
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
            return dict(res)

        parsed = parse_print_issues(res.get("stdout", ""))
        return {
            "ok": True,
            "file_path": str(target),
            "checks_enabled": flags,
            "elapsed_ms": res.get("elapsed_ms"),
            **parsed,
        }

    async def patch_params(
        self,
        file_path: str,
        properties: Mapping[str, str | int | float],
        *,
        output_path: str | None = None,
        overwrite: bool = False,
    ) -> dict[str, Any]:
        """Patch print parameters on a sliced file without reopening the slicer.

        By default writes a sibling ``<stem>_patched<suffix>`` copy rather than
        mutating the original file.

        Args:
            file_path: Path to the source sliced file.
            properties: UVtools property names mapped to new values (for example,
                ``{"ExposureTime": 1.8, "BottomExposureTime": 26}``).
            output_path: Optional destination file path.
            overwrite: If ``True`` and ``output_path`` is omitted, patches ``file_path``
                in place; if ``output_path`` exists, allows overwriting it.

        Returns:
            Result dictionary with input/output paths, patched properties, and timing.

        Raises:
            FileExistsError: If ``output_path`` already exists and ``overwrite`` is ``False``.
        """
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
            return dict(res)

        return {
            "ok": True,
            "input_path": str(src),
            "output_path": str(dest),
            "size_bytes": dest.stat().st_size,
            "patched_properties": dict(properties),
            "elapsed_ms": res.get("elapsed_ms"),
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
        """Auto-repair slice issues via ``UVtoolsCmd run OperationRepairLayers``.

        Passes ``-p DetectIssues=true`` because stateless CLI runs do not retain
        cached issue detection state between invocations.

        Args:
            file_path: Path to the source sliced file.
            output_path: Optional path for the repaired file (defaults to ``<stem>_fixed``).
            overwrite: Allow overwriting ``output_path`` or modifying ``file_path`` in place.
            repair_islands: Remove or reconnect detected pixel islands.
            repair_resin_traps: Fill or vent detected resin traps.
            repair_suction_cups: Punch relief paths for detected suction cups.
            remove_empty_layers: Strip empty layers from the file.
            timeout_s: Subprocess timeout in seconds.

        Returns:
            Result dictionary with output path, file size, enabled repairs, and timing.

        Raises:
            FileExistsError: If ``output_path`` already exists and ``overwrite`` is ``False``.
        """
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
            "elapsed_ms": res.get("elapsed_ms"),
        }

    async def convert_slice(
        self,
        file_path: str,
        target_format: str,
        *,
        output_path: str | None = None,
    ) -> dict[str, Any]:
        """Convert a sliced file between MSLA formats (e.g., ``goo``, ``ctb``, ``sl1``).

        Args:
            file_path: Path to the source sliced file.
            target_format: Target format extension (leading dot optional, e.g., ``"ctb"``).
            output_path: Optional output path. Defaults to ``file_path`` with the new suffix.

        Returns:
            Result dictionary with input/output paths, normalized format, size, and timing.
        """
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
            return dict(res)

        return {
            "ok": True,
            "input_path": str(src),
            "output_path": str(dest),
            "format": fmt,
            "size_bytes": dest.stat().st_size if dest.exists() else 0,
            "elapsed_ms": res.get("elapsed_ms"),
        }


def _resolve_dest_path(
    src: Path,
    *,
    output_path: str | None,
    suffix: str,
    overwrite: bool,
) -> Path:
    """Resolve the destination path for a derived slice file, respecting ``overwrite``.

    Raises:
        FileExistsError: When ``output_path`` exists, differs from ``src``, and
            ``overwrite`` is ``False``.
    """
    if output_path:
        dest = Path(output_path).expanduser().resolve()
        if dest.exists() and not overwrite and dest != src:
            raise FileExistsError(f"Output file already exists (set overwrite=True): {dest}")
        return dest
    if overwrite:
        return src
    return src.with_name(f"{src.stem}{suffix}{src.suffix}")


__all__ = ["UVTOOLS_INSTALL_HINT", "UVtoolsRunner"]
