"""Win32 + UIA window discovery, elevation/modal safety guards, and screenshots."""

from __future__ import annotations

import ctypes
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Final

from PIL import ImageGrab

from elegoo_satellite_mcp.config import AppConfig
from elegoo_satellite_mcp.types import DialogInfo, WindowMeta

# Known Qt / Win32 modal dialog classes owned by ELEGOO SatelLite
KNOWN_MODAL_CLASSES: Final[dict[str, str]] = {
    "VoxMessageBox": "message_box",
    "DialogDeleteParts": "delete_confirm",
    "DialogVDTComplete": "export_complete",
    "CustomInfoDialog": "error_report",
    "VoxNetManager::ManageDeviceDialog": "remote_print",
    "#32770": "file_dialog",
}

# Non-blocking floating tool panels opened from Prepare / Support toolbars
NON_BLOCKING_PANEL_CLASSES: Final[frozenset[str]] = frozenset(
    {
        "DockWidgetBottomPlane",
        "Dialog2dNest",
        "DockWidgetTranslationPart",
        "DockWidgetRotatePart",
        "DockWidgetScalePart",
        "DockWidgetMirrorPart",
        "DockWidgetDuplicatePart",
        "DockWidgetMeasurement",
        "DialogInfill",
        "DockWidgetPerf",
        "DialogAutoRepair",
        "DialogWidgetLabeling",
        "DialogBoolean",
        "Freecut::DialogSectioncutEctype",
        "Elegoo::DialogSupportParamInTabPrepare",
    }
)


def enable_per_monitor_dpi() -> None:
    """Enable per-monitor DPI awareness so UIA ``BoundingRectangle`` uses physical pixels."""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass


def get_process_image_name(pid: int) -> str:
    """Query the Win32 executable basename for a PID without external dependencies.

    Args:
        pid: Windows process identifier.

    Returns:
        Executable basename (e.g., ``"ELEGOO SatelLite.exe"``), or ``""`` on failure.
    """
    if sys.platform != "win32" or not pid:
        return ""
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    handle = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = ctypes.c_ulong(1024)
        if ctypes.windll.kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return os.path.basename(buf.value)
        return ""
    finally:
        ctypes.windll.kernel32.CloseHandle(handle)


def is_process_elevated(pid: int | None = None) -> bool | None:
    """Check whether a Windows process is running elevated (Administrator).

    Args:
        pid: Target process identifier, or ``None`` to check the current process.

    Returns:
        ``True`` if elevated, ``False`` if running as standard user, or ``None``
        when elevation cannot be determined (including non-Windows platforms).
    """
    if sys.platform != "win32":
        return None
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    TOKEN_QUERY = 0x0008
    TokenElevation = 20

    kernel32 = ctypes.windll.kernel32
    advapi32 = ctypes.windll.advapi32
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    kernel32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    kernel32.OpenProcess.restype = ctypes.c_void_p
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    advapi32.OpenProcessToken.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    advapi32.GetTokenInformation.argtypes = [
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_uint32),
    ]

    if pid is None:
        proc_handle = kernel32.GetCurrentProcess()
        close_proc = False
    else:
        proc_handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        close_proc = True
        if not proc_handle:
            # Access denied to OpenProcess with LIMITED_INFORMATION usually indicates higher privilege
            return True

    token = ctypes.c_void_p()
    try:
        if not advapi32.OpenProcessToken(proc_handle, TOKEN_QUERY, ctypes.byref(token)):
            return None
        try:
            elevation = ctypes.c_ulong(0)
            ret_len = ctypes.c_ulong(0)
            ok = advapi32.GetTokenInformation(
                token,
                TokenElevation,
                ctypes.byref(elevation),
                ctypes.sizeof(elevation),
                ctypes.byref(ret_len),
            )
            return bool(elevation.value) if ok else None
        finally:
            kernel32.CloseHandle(token)
    except OSError:
        return None
    finally:
        if close_proc:
            kernel32.CloseHandle(proc_handle)


def is_interactive_desktop_accessible() -> bool:
    """Check whether an interactive Windows desktop with visible windows is reachable.

    Returns:
        ``False`` on non-Windows platforms or when running in Session 0 / an
        isolated sandbox desktop with zero visible top-level windows.
    """
    if sys.platform != "win32":
        return False
    user32 = ctypes.windll.user32
    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    count = [0]

    def _cb(hwnd: int, _lp: int) -> bool:
        if user32.IsWindowVisible(hwnd):
            count[0] += 1
            return False
        return True

    user32.EnumWindows(WNDENUMPROC(_cb), 0)
    return count[0] > 0


def enumerate_satellite_hwnds() -> list[WindowMeta]:
    """Scan visible top-level Win32 windows belonging to ELEGOO SatelLite.

    Uses Win32 ``EnumWindows`` directly rather than UIA desktop enumeration to avoid
    ``COMError`` exceptions when transient splash or tooltip windows close mid-scan.

    Returns:
        List of :class:`~elegoo_satellite_mcp.types.WindowMeta` entries for matching
        visible windows.
    """
    if sys.platform != "win32":
        return []
    user32 = ctypes.windll.user32
    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    found: list[WindowMeta] = []

    def _cb(hwnd: int, _lp: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        pid = ctypes.c_ulong(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            return True

        cls_buf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, cls_buf, 256)
        cls = cls_buf.value
        if cls in ("IME", "MSCTFIME UI"):
            return True

        length = user32.GetWindowTextLengthW(hwnd)
        title_buf = ctypes.create_unicode_buffer(length + 1)
        if length > 0:
            user32.GetWindowTextW(hwnd, title_buf, length + 1)
        title = title_buf.value

        proc_name = get_process_image_name(pid.value)
        if (
            "elegoo satellite" in title.lower()
            or "elegoo satellite" in proc_name.lower()
            or ("qt5" in cls.lower() and "satel" in title.lower())
        ):
            found.append(
                {
                    "hwnd": int(hwnd),
                    "pid": int(pid.value),
                    "class_name": cls,
                    "title": title,
                    "process_name": proc_name,
                    "is_minimized": bool(user32.IsIconic(hwnd)),
                }
            )
        return True

    user32.EnumWindows(WNDENUMPROC(_cb), 0)
    return found


def find_main_window() -> tuple[Any | None, WindowMeta | None]:
    """Locate and bind the primary ELEGOO SatelLite ``WindowClass`` UIA control.

    Returns:
        Tuple of ``(uia_control, window_meta)``, or ``(None, None)`` if SatelLite
        is not running or no window handle can be bound.
    """
    import uiautomation as auto  # type: ignore[import-untyped]

    enable_per_monitor_dpi()
    candidates = enumerate_satellite_hwnds()
    if not candidates:
        return None, None

    # Prefer main WindowClass over transient top-level dialogs
    candidates.sort(key=lambda item: 0 if item["class_name"] == "WindowClass" else 1)
    for meta in candidates:
        try:
            ctrl = auto.ControlFromHandle(meta["hwnd"])
            if ctrl is not None:
                return ctrl, meta
        except Exception:
            continue
    return None, None


def inspect_open_dialogs(main_win: Any, pid: int) -> list[DialogInfo]:
    """Detect blocking Win32 and Qt child modal dialogs owned by ELEGOO SatelLite.

    Checks both top-level Win32 dialogs (such as ``#32770`` Open/Save dialogs) and
    Qt depth-1 ``WindowControl`` children mounted inside ``WindowClass``
    (``VoxMessageBox``, ``DialogVDTComplete``, ``CustomInfoDialog``). Non-blocking
    floating Prepare tool panels are ignored.

    Args:
        main_win: Live UIA control for SatelLite's main window.
        pid: Process ID of the running SatelLite instance.

    Returns:
        List of :class:`~elegoo_satellite_mcp.types.DialogInfo` summaries for each
        blocking modal dialog currently open.
    """
    dialogs: list[DialogInfo] = []

    # 1. Top-level modal dialogs owned by same PID (e.g. Win32 #32770 File Open / Save As).
    # Ignore Qt5152QWindow* internal backing/tooltip/drop-shadow HWNDs.
    for meta in enumerate_satellite_hwnds():
        if meta["pid"] == pid and meta["class_name"] in KNOWN_MODAL_CLASSES:
            dialogs.append(
                {
                    "kind": KNOWN_MODAL_CLASSES.get(meta["class_name"], "popup_window"),
                    "class_name": meta["class_name"],
                    "title": meta["title"],
                    "hwnd": meta["hwnd"],
                    "buttons": _collect_dialog_buttons_safe(meta["hwnd"]),
                }
            )

    # 2. Qt child WindowControls inside MainWidget/WindowClass
    try:
        children = main_win.GetChildren()
    except Exception:
        children = []

    for child in children:
        try:
            cls = child.ClassName or ""
            ctype = child.ControlTypeName or ""
            if cls == "MainWindowFrame" or cls in NON_BLOCKING_PANEL_CLASSES:
                continue
            if ctype == "WindowControl" or cls in KNOWN_MODAL_CLASSES:
                buttons: list[str] = []
                labels: list[str] = []
                _scan_dialog_summary(child, buttons=buttons, labels=labels, depth=0)
                dialogs.append(
                    {
                        "kind": KNOWN_MODAL_CLASSES.get(cls, "qt_modal_dialog"),
                        "class_name": cls,
                        "automation_id": child.AutomationId or "",
                        "title": child.Name or "",
                        "text": " | ".join(labels[:6]),
                        "buttons": buttons,
                    }
                )
        except Exception:
            continue

    return dialogs


def check_uipi_mismatch(target_pid: int) -> str | None:
    """Detect Windows UIPI privilege mismatch between SatelLite and the MCP process.

    Args:
        target_pid: Process ID of ELEGOO SatelLite.

    Returns:
        Actionable warning string if SatelLite is elevated while the MCP server runs
        as a standard user, otherwise ``None``.
    """
    self_elev = is_process_elevated(None)
    sat_elev = is_process_elevated(target_pid)
    if sat_elev is True and self_elev is False:
        return (
            "ELEGOO SatelLite is running as Administrator while the MCP server is running "
            "as a standard user. Windows UIPI will block UIA action invocations; run both "
            "at the same privilege level."
        )
    return None


def ensure_restored(hwnd: int) -> None:
    """Restore a minimized Win32 window so Qt updates layout and dock UIA controls.

    Args:
        hwnd: Win32 window handle.
    """
    if sys.platform != "win32" or not hwnd:
        return
    user32 = ctypes.windll.user32
    SW_RESTORE = 9
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
        time.sleep(0.4)


def launch_satellite_process(
    config: AppConfig,
    *,
    file_path: str | None = None,
    wait_ready_s: float = 35.0,
) -> dict[str, Any]:
    """Launch ELEGOO SatelLite via ``ShellExecuteW`` and wait until its ribbon UI loads.

    If SatelLite is already running, returns its existing PID, HWND, and open dialogs
    without spawning a duplicate process. Using ``ShellExecuteW`` decouples SatelLite
    from parent Job Object teardown when the MCP host exits.

    Args:
        config: Application configuration with resolved ``satellite_exe``.
        file_path: Optional `.stl`, `.3mf`, or `.elesat` file to open on startup.
        wait_ready_s: Maximum seconds to wait for ``VoxRibbonBar`` to appear.

    Returns:
        Result dictionary containing ``ok``, ``already_running``, ``pid``, ``hwnd``,
        and any open startup ``dialogs``.
    """
    if sys.platform != "win32":
        return {"ok": False, "error": "Launching ELEGOO SatelLite requires Windows."}

    existing_ctrl, existing_meta = find_main_window()
    if existing_ctrl is not None and existing_meta is not None:
        return {
            "ok": True,
            "already_running": True,
            "pid": existing_meta["pid"],
            "hwnd": existing_meta["hwnd"],
            "dialogs": inspect_open_dialogs(existing_ctrl, existing_meta["pid"]),
        }

    exe = config.satellite_exe
    if exe is None or not exe.is_file():
        return {
            "ok": False,
            "error": (
                "ELEGOO SatelLite.exe not found. Set SATELLITE_EXE environment variable to its full path."
            ),
        }

    params = None
    if file_path:
        resolved = Path(file_path).expanduser().resolve()
        if not resolved.is_file():
            return {"ok": False, "error": f"File to open does not exist: {resolved}"}
        params = f'"{resolved}"'

    ret = ctypes.windll.shell32.ShellExecuteW(None, "open", str(exe), params, str(exe.parent), 1)
    if ret <= 32:
        return {"ok": False, "error": f"ShellExecuteW failed with code {ret}"}

    deadline = time.time() + wait_ready_s
    while time.time() < deadline:
        ctrl, meta = find_main_window()
        if ctrl is not None and meta is not None:
            ribbon = ctrl.Control(searchDepth=5, AutomationId="MainWidget.MainWindow.VoxRibbonBar")
            if ribbon.Exists(0.5, 0):
                time.sleep(1.0)
                return {
                    "ok": True,
                    "already_running": False,
                    "pid": meta["pid"],
                    "hwnd": meta["hwnd"],
                    "dialogs": inspect_open_dialogs(ctrl, meta["pid"]),
                }
        time.sleep(1.0)

    return {"ok": False, "error": f"Timed out waiting {wait_ready_s}s for SatelLite main window."}


def capture_window_screenshot(config: AppConfig, output_path: str | None = None) -> dict[str, Any]:
    """Capture the ELEGOO SatelLite main window to a PNG image file.

    Args:
        config: Application configuration providing the default ``screenshot_dir``.
        output_path: Optional destination PNG path. When omitted, saves a timestamped
            PNG inside ``config.screenshot_dir``.

    Returns:
        Result dictionary with ``ok``, ``image_path``, dimensions, and ``size_bytes``.
    """
    ctrl, meta = find_main_window()
    if ctrl is None or meta is None:
        return {"ok": False, "running": False, "error": "ELEGOO SatelLite is not running."}

    ensure_restored(meta["hwnd"])
    try:
        ctrl.SetActive()
        time.sleep(0.25)
    except Exception:
        pass

    if output_path:
        dest = Path(output_path).expanduser().resolve()
    else:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        dest = config.screenshot_dir / f"satellite_{ts}.png"
    dest.parent.mkdir(parents=True, exist_ok=True)

    rect = ctrl.BoundingRectangle
    bbox = (max(0, rect.left), max(0, rect.top), rect.right, rect.bottom)
    try:
        img = ImageGrab.grab(bbox=bbox, all_screens=True)
        img.save(dest, format="PNG")
        return {
            "ok": True,
            "image_path": str(dest),
            "width": img.width,
            "height": img.height,
            "size_bytes": dest.stat().st_size,
        }
    except Exception:
        # Fallback to UIA CaptureToImage
        ok = bool(ctrl.CaptureToImage(str(dest)))
        return {
            "ok": ok,
            "image_path": str(dest),
            "size_bytes": dest.stat().st_size if dest.exists() else 0,
        }


def _collect_dialog_buttons_safe(hwnd: int) -> list[str]:
    """Safely collect visible button labels from a top-level dialog HWND."""
    import uiautomation as auto  # type: ignore[import-untyped]

    buttons: list[str] = []
    labels: list[str] = []
    try:
        ctrl = auto.ControlFromHandle(hwnd)
        if ctrl is not None:
            _scan_dialog_summary(ctrl, buttons=buttons, labels=labels, depth=0)
    except Exception:
        pass
    return buttons


def _scan_dialog_summary(
    ctrl: Any,
    *,
    buttons: list[str],
    labels: list[str],
    depth: int,
) -> None:
    """Recursively collect button names and dialog body text up to depth 8."""
    if depth > 8:
        return
    try:
        ctype = ctrl.ControlTypeName or ""
        name = (ctrl.Name or "").strip()
        if ctype == "ButtonControl" and name:
            buttons.append(name)
        elif ctype == "TextControl" and name:
            labels.append(name)
        elif ctrl.ClassName == "TextBrowserInVoxMessageBox":
            try:
                val = (ctrl.GetValuePattern().Value or "").strip()
                if val:
                    labels.append(val)
            except Exception:
                pass
        for child in ctrl.GetChildren():
            _scan_dialog_summary(child, buttons=buttons, labels=labels, depth=depth + 1)
    except Exception:
        return


__all__ = [
    "KNOWN_MODAL_CLASSES",
    "NON_BLOCKING_PANEL_CLASSES",
    "capture_window_screenshot",
    "check_uipi_mismatch",
    "enable_per_monitor_dpi",
    "ensure_restored",
    "enumerate_satellite_hwnds",
    "find_main_window",
    "get_process_image_name",
    "inspect_open_dialogs",
    "is_interactive_desktop_accessible",
    "is_process_elevated",
    "launch_satellite_process",
]
