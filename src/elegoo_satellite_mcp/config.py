"""Configuration and installation path auto-discovery for `elegoo-satellite-mcp`."""

from __future__ import annotations

import configparser
import ctypes
import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from elegoo_satellite_mcp.types import LanguageSetting

DEFAULT_SATELLITE_PATHS: Final[tuple[str, ...]] = (
    r"C:\Program Files\ELEGOO SatelLite\ELEGOO SatelLite.exe",
    r"C:\Program Files (x86)\ELEGOO SatelLite\ELEGOO SatelLite.exe",
)

DEFAULT_UVTOOLS_PATHS: Final[tuple[str, ...]] = (
    r"C:\Program Files\UVtools\UVtoolsCmd.exe",
    r"C:\Program Files (x86)\UVtools\UVtoolsCmd.exe",
)

# SatelLite local.ini local_index mapping (observed: 1 = English)
LANGUAGE_INDEX_MAP: Final[dict[str, str]] = {
    "0": "zh-CN",
    "1": "en",
    "2": "zh-TW",
}


@dataclass(frozen=True)
class AppConfig:
    r"""Resolved local configuration and binary paths for the MCP server.

    Attributes:
        satellite_exe: Path to ``ELEGOO SatelLite.exe``, or ``None`` if not found.
        satellite_install_dir: Installation root directory containing SatelLite
            resources, derived from ``satellite_exe.parent``.
        satellite_appdata_dir: User ``%APPDATA%\ELEGOO SatelLite`` directory
            containing user profiles and ``local.ini``, or ``None`` if missing.
        uvtools_cmd: Path to ``UVtoolsCmd.exe``, or ``None`` if UVtools is not installed.
        screenshot_dir: Default directory for saving ``satellite_screenshot`` captures.
        default_timeout_s: Default per-action UIA worker timeout in seconds.
        slice_timeout_s: Default maximum wait time for ``satellite_slice`` in seconds.
    """

    satellite_exe: Path | None
    satellite_install_dir: Path | None
    satellite_appdata_dir: Path | None
    uvtools_cmd: Path | None
    screenshot_dir: Path
    default_timeout_s: float = 30.0
    slice_timeout_s: float = 180.0

    @classmethod
    def load(cls) -> AppConfig:
        """Load configuration from environment variables and Windows default install paths.

        Recognized environment variables:
            - ``SATELLITE_EXE``: Explicit path to ``ELEGOO SatelLite.exe``.
            - ``SATELLITE_APPDATA``: Explicit path to SatelLite AppData directory.
            - ``UVTOOLS_CMD``: Explicit path to ``UVtoolsCmd.exe``.
            - ``SATELLITE_SCREENSHOT_DIR``: Default PNG output folder.
            - ``SATELLITE_TIMEOUT_S``: Default UIA timeout in seconds (default ``30``).
            - ``SATELLITE_SLICE_TIMEOUT_S``: Default slice timeout in seconds (default ``180``).

        Returns:
            Populated immutable :class:`AppConfig` instance.
        """
        sat_exe = resolve_satellite_exe()
        sat_dir = sat_exe.parent if sat_exe else None
        appdata_dir = resolve_satellite_appdata()
        uv_cmd = resolve_uvtools_cmd()
        shot_env = os.environ.get("SATELLITE_SCREENSHOT_DIR", "").strip()
        if shot_env:
            shot_dir = Path(shot_env).expanduser().resolve()
        else:
            shot_dir = Path(os.environ.get("TEMP", "/tmp")) / "elegoo-satellite-mcp" / "screenshots"

        return cls(
            satellite_exe=sat_exe,
            satellite_install_dir=sat_dir,
            satellite_appdata_dir=appdata_dir,
            uvtools_cmd=uv_cmd,
            screenshot_dir=shot_dir,
            default_timeout_s=float(os.environ.get("SATELLITE_TIMEOUT_S", "30")),
            slice_timeout_s=float(os.environ.get("SATELLITE_SLICE_TIMEOUT_S", "180")),
        )


def _safe_is_file(p: Path) -> bool:
    """Return ``True`` if ``p`` exists and is a regular file, swallowing ``OSError``."""
    try:
        return p.is_file()
    except OSError:
        return False


def _safe_is_dir(p: Path) -> bool:
    """Return ``True`` if ``p`` exists and is a directory, swallowing ``OSError``."""
    try:
        return p.is_dir()
    except OSError:
        return False


def resolve_satellite_exe() -> Path | None:
    """Locate ``ELEGOO SatelLite.exe`` via env var, ``PATH``, or default install paths.

    Returns:
        Resolved path to the SatelLite executable, or ``None`` if unavailable.
    """
    env_path = os.environ.get("SATELLITE_EXE", "").strip()
    if env_path:
        p = Path(env_path).expanduser()
        if _safe_is_file(p):
            return p

    which = shutil.which("ELEGOO SatelLite.exe") or shutil.which("ELEGOO SatelLite")
    if which:
        return Path(which)

    local_app = os.environ.get("LOCALAPPDATA", "")
    candidates = list(DEFAULT_SATELLITE_PATHS)
    if local_app:
        candidates.append(str(Path(local_app) / "Programs" / "ELEGOO SatelLite" / "ELEGOO SatelLite.exe"))

    for raw in candidates:
        p = Path(raw)
        if _safe_is_file(p):
            return p
    return None


def resolve_satellite_appdata() -> Path | None:
    r"""Locate the ``%APPDATA%\ELEGOO SatelLite`` user configuration directory.

    Returns:
        Path to the SatelLite AppData directory, or ``None`` if not found.
    """
    env_dir = os.environ.get("SATELLITE_APPDATA", "").strip()
    if env_dir:
        p = Path(env_dir).expanduser()
        if _safe_is_dir(p):
            return p

    appdata = os.environ.get("APPDATA", "")
    if appdata:
        p = Path(appdata) / "ELEGOO SatelLite"
        if _safe_is_dir(p):
            return p
    return None


def resolve_uvtools_cmd() -> Path | None:
    """Locate ``UVtoolsCmd`` via ``UVTOOLS_CMD`` env var, ``PATH``, or standard install folders.

    Returns:
        Path to ``UVtoolsCmd`` executable, or ``None`` if UVtools is not installed.
    """
    env_cmd = os.environ.get("UVTOOLS_CMD", "").strip()
    if env_cmd:
        p = Path(env_cmd).expanduser()
        if _safe_is_file(p):
            return p

    which = shutil.which("UVtoolsCmd") or shutil.which("UVtoolsCmd.exe")
    if which:
        return Path(which)

    local_app = os.environ.get("LOCALAPPDATA", "")
    candidates = list(DEFAULT_UVTOOLS_PATHS)
    if local_app:
        candidates.append(str(Path(local_app) / "Programs" / "UVtools" / "UVtoolsCmd.exe"))

    for raw in candidates:
        p = Path(raw)
        if _safe_is_file(p):
            return p
    return None


def read_satellite_language_setting(appdata_dir: Path | None) -> LanguageSetting:
    r"""Read ``local.ini`` in ``%APPDATA%\ELEGOO SatelLite`` to detect configured UI language.

    Args:
        appdata_dir: SatelLite user AppData directory, or ``None``.

    Returns:
        Structured :class:`~elegoo_satellite_mcp.types.LanguageSetting` dictionary
        indicating whether the language was detected and whether English UI is active.
    """
    if not appdata_dir:
        return {"detected": False, "local_index": None, "language": "unknown"}
    local_ini = appdata_dir / "local.ini"
    if not _safe_is_file(local_ini):
        return {"detected": False, "local_index": None, "language": "unknown"}

    cp = configparser.ConfigParser()
    try:
        cp.read(local_ini, encoding="utf-8")
        idx = cp.get("Environment", "local_index", fallback="").strip()
        lang = LANGUAGE_INDEX_MAP.get(idx, f"index_{idx}" if idx else "unknown")
        return {
            "detected": bool(idx),
            "local_index": idx or None,
            "language": lang,
            "is_english": idx in ("", "1"),
            "detection_source": "local_ini",
        }
    except Exception as exc:
        return {"detected": False, "local_index": None, "language": "unknown", "error": str(exc)}


def list_language_qm_files(install_dir: Path | None) -> list[Path]:
    """List installed ELEGOO SatelLite ``Language_*.qm`` translation packs.

    Args:
        install_dir: SatelLite installation root directory, or ``None``.

    Returns:
        Sorted list of discovered ``Language_*.qm`` paths.
    """
    if not install_dir or not _safe_is_dir(install_dir):
        return []
    try:
        return sorted(p for p in install_dir.glob("Language_*.qm") if _safe_is_file(p))
    except OSError:
        return []


def get_pe_file_version(exe_path: Path | None) -> str | None:
    """Read a Win32 PE ``FileVersion`` string using ``version.dll`` without external deps.

    Args:
        exe_path: Path to a Windows PE binary (e.g., ``ELEGOO SatelLite.exe``).

    Returns:
        Dotted four-part version string (``major.minor.build.revision``), or ``None``
        on non-Windows platforms or when version metadata cannot be read.
    """
    if sys.platform != "win32" or not exe_path or not exe_path.is_file():
        return None
    try:
        version_dll = ctypes.windll.version
        path_str = str(exe_path)
        handle = ctypes.c_ulong(0)
        size = version_dll.GetFileVersionInfoSizeW(path_str, ctypes.byref(handle))
        if not size:
            return None
        buf = ctypes.create_string_buffer(size)
        if not version_dll.GetFileVersionInfoW(path_str, 0, size, buf):
            return None

        class VS_FIXEDFILEINFO(ctypes.Structure):
            _fields_ = [
                ("dwSignature", ctypes.c_uint32),
                ("dwStrucVersion", ctypes.c_uint32),
                ("dwFileVersionMS", ctypes.c_uint32),
                ("dwFileVersionLS", ctypes.c_uint32),
                ("dwProductVersionMS", ctypes.c_uint32),
                ("dwProductVersionLS", ctypes.c_uint32),
                ("dwFileFlagsMask", ctypes.c_uint32),
                ("dwFileFlags", ctypes.c_uint32),
                ("dwFileOS", ctypes.c_uint32),
                ("dwFileType", ctypes.c_uint32),
                ("dwFileSubtype", ctypes.c_uint32),
                ("dwFileDateMS", ctypes.c_uint32),
                ("dwFileDateLS", ctypes.c_uint32),
            ]

        ptr = ctypes.c_void_p()
        length = ctypes.c_uint(0)
        if not version_dll.VerQueryValueW(buf, "\\", ctypes.byref(ptr), ctypes.byref(length)):
            return None
        info = ctypes.cast(ptr, ctypes.POINTER(VS_FIXEDFILEINFO)).contents
        ms, ls = info.dwFileVersionMS, info.dwFileVersionLS
        return f"{ms >> 16}.{ms & 0xFFFF}.{ls >> 16}.{ls & 0xFFFF}"
    except Exception:
        return None


__all__ = [
    "AppConfig",
    "DEFAULT_SATELLITE_PATHS",
    "DEFAULT_UVTOOLS_PATHS",
    "LANGUAGE_INDEX_MAP",
    "get_pe_file_version",
    "list_language_qm_files",
    "read_satellite_language_setting",
    "resolve_satellite_appdata",
    "resolve_satellite_exe",
    "resolve_uvtools_cmd",
]
