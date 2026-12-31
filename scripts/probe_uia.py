"""Read-only Windows UI Automation (UIA) snapshot utility for ELEGOO SatelLite.

Captures the live UIA widget tree (control types, classes, AutomationIds, names,
values, bounding rectangles, and supported UIA patterns) and automatically scrubs
local usernames, home paths, and email addresses before saving JSON fixtures.

Usage:
    uv run python scripts/probe_uia.py --output tests/fixtures/uia_empty_plate.json
    uv run python scripts/probe_uia.py --max-depth 8 --filter-name Slice
"""

from __future__ import annotations

import argparse
import ctypes
import getpass
import json
import os
import re
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Final

if sys.platform != "win32":
    raise SystemExit("probe_uia.py requires Windows (win32).")

import uiautomation as auto  # type: ignore[import-untyped]

auto.Logger.SetLogFile("")
auto.Logger.Write = lambda *args, **kwargs: None  # type: ignore[method-assign]
auto.SetGlobalSearchTimeout(2.0)

EMAIL_RE: Final[re.Pattern[str]] = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
USER_PATH_RE: Final[re.Pattern[str]] = re.compile(r"([A-Za-z]:\\Users\\)([^\\/\"]+)", re.IGNORECASE)

PATTERN_IDS: Final[list[tuple[str, int]]] = [
    ("Invoke", auto.PatternId.InvokePattern),
    ("Value", auto.PatternId.ValuePattern),
    ("SelectionItem", auto.PatternId.SelectionItemPattern),
    ("Selection", auto.PatternId.SelectionPattern),
    ("Toggle", auto.PatternId.TogglePattern),
    ("ExpandCollapse", auto.PatternId.ExpandCollapsePattern),
    ("RangeValue", auto.PatternId.RangeValuePattern),
    ("TableItem", auto.PatternId.TableItemPattern),
    ("GridItem", auto.PatternId.GridItemPattern),
    ("Window", auto.PatternId.WindowPattern),
]


def scrub_pii(text: str | None) -> str:
    """Redact Windows usernames, user home paths, and email addresses from text.

    Args:
        text: Raw string read from a UIA control property.

    Returns:
        Sanitized string safe to commit in test fixtures.
    """
    if not text:
        return ""
    cleaned = EMAIL_RE.sub("<REDACTED_EMAIL>", text)
    cleaned = USER_PATH_RE.sub(r"\1<REDACTED_USER>", cleaned)
    try:
        username = getpass.getuser()
        if username and len(username) >= 3:
            cleaned = re.sub(re.escape(username), "<REDACTED_USER>", cleaned, flags=re.IGNORECASE)
    except Exception:
        pass
    return cleaned


def detect_patterns(ctrl: Any) -> tuple[list[str], dict[str, Any]]:
    """Inspect supported UIA patterns on ``ctrl`` and extract safe read-only values.

    Args:
        ctrl: Live ``uiautomation.Control`` instance.

    Returns:
        Tuple of ``(supported_pattern_names, extracted_pattern_values)``.
    """
    supported: list[str] = []
    extras: dict[str, Any] = {}
    raw_elem = getattr(ctrl, "Element", None)
    if raw_elem is None:
        return supported, extras

    for label, pid in PATTERN_IDS:
        try:
            pat = raw_elem.GetCurrentPattern(pid)
        except Exception:
            pat = None
        if pat:
            supported.append(label)

    if "Value" in supported:
        try:
            val = ctrl.GetValuePattern().Value
            if val is not None:
                extras["value"] = scrub_pii(str(val))[:300]
        except Exception:
            pass
    if "Toggle" in supported:
        try:
            extras["toggle_state"] = int(ctrl.GetTogglePattern().ToggleState)
        except Exception:
            pass
    if "SelectionItem" in supported:
        try:
            extras["is_selected"] = bool(ctrl.GetSelectionItemPattern().IsSelected)
        except Exception:
            pass
    if "RangeValue" in supported:
        try:
            rv = ctrl.GetRangeValuePattern()
            extras["range_value"] = {
                "value": rv.Value,
                "min": rv.Minimum,
                "max": rv.Maximum,
            }
        except Exception:
            pass

    return supported, extras


def serialize_control(
    ctrl: Any,
    *,
    depth: int,
    max_depth: int,
    counter: list[int],
    max_nodes: int,
) -> dict[str, Any] | None:
    """Recursively serialize a live UIA control node with PII redaction.

    Args:
        ctrl: Live ``uiautomation.Control`` instance.
        depth: Current recursion depth.
        max_depth: Maximum depth to traverse.
        counter: Single-element mutable list tracking total serialized nodes.
        max_nodes: Hard ceiling on total nodes visited.

    Returns:
        Serialized control dictionary, or ``None`` once ``max_nodes`` is reached.
    """
    if counter[0] >= max_nodes:
        return None
    counter[0] += 1

    try:
        name = scrub_pii(ctrl.Name)
        class_name = ctrl.ClassName or ""
        auto_id = scrub_pii(ctrl.AutomationId)
        ctrl_type = ctrl.ControlTypeName or ""
        is_enabled = bool(ctrl.IsEnabled)
        is_offscreen = bool(ctrl.IsOffscreen)
        rect = ctrl.BoundingRectangle
        bbox = [rect.left, rect.top, rect.right, rect.bottom] if rect else None
    except Exception as exc:
        return {"error": f"control_read_error: {exc}", "depth": depth}

    patterns, extras = detect_patterns(ctrl)
    node: dict[str, Any] = {
        "depth": depth,
        "control_type": ctrl_type,
        "class_name": class_name,
        "automation_id": auto_id,
        "name": name,
        "is_enabled": is_enabled,
        "is_offscreen": is_offscreen,
        "rect": bbox,
        "patterns": patterns,
    }
    node.update(extras)

    if depth < max_depth and counter[0] < max_nodes:
        children: list[dict[str, Any]] = []
        try:
            for child in ctrl.GetChildren():
                serialized = serialize_control(
                    child,
                    depth=depth + 1,
                    max_depth=max_depth,
                    counter=counter,
                    max_nodes=max_nodes,
                )
                if serialized is not None:
                    children.append(serialized)
        except Exception as exc:
            node["children_error"] = str(exc)
        if children:
            node["children"] = children

    return node


def find_satellite_windows() -> list[Any]:
    """Find all visible top-level windows belonging to ELEGOO SatelLite via ``EnumWindows``.

    Returns:
        List of bound ``uiautomation.Control`` window instances.
    """
    matches: list[Any] = []
    user32 = ctypes.windll.user32

    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    candidate_hwnds: list[int] = []

    def _enum_cb(hwnd: int, _lparam: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        pid = ctypes.c_ulong(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            return True

        length = user32.GetWindowTextLengthW(hwnd)
        title_buf = ctypes.create_unicode_buffer(length + 1)
        if length > 0:
            user32.GetWindowTextW(hwnd, title_buf, length + 1)
        title = title_buf.value

        cls_buf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, cls_buf, 256)
        cls = cls_buf.value

        proc_name = get_process_image_name(pid.value)
        if (
            "elegoo satellite" in title.lower()
            or "elegoo satellite" in proc_name.lower()
            or ("qt5" in cls.lower() and "satel" in title.lower())
        ):
            # Skip tiny zero-size helper/IME windows
            if cls not in ("IME", "MSCTFIME UI"):
                candidate_hwnds.append(hwnd)
        return True

    user32.EnumWindows(WNDENUMPROC(_enum_cb), 0)
    for hwnd in candidate_hwnds:
        try:
            ctrl = auto.ControlFromHandle(hwnd)
            if ctrl is not None:
                matches.append(ctrl)
        except Exception:
            continue
    return matches


def get_process_image_name(pid: int) -> str:
    """Query the Win32 process executable basename for ``pid`` without ``psutil``.

    Args:
        pid: Windows process identifier.

    Returns:
        Executable basename, or ``""`` when access is denied or the PID is invalid.
    """
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    handle = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = ctypes.c_ulong(1024)
        ok = ctypes.windll.kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size))
        if ok:
            return os.path.basename(buf.value)
        return ""
    finally:
        ctypes.windll.kernel32.CloseHandle(handle)


def flatten_tree(node: dict[str, Any], out: list[dict[str, Any]]) -> None:
    """Flatten a nested serialized control tree into a pre-order list without children."""
    slim = {k: v for k, v in node.items() if k != "children"}
    out.append(slim)
    for child in node.get("children", []):
        flatten_tree(child, out)


def main(argv: Sequence[str] | None = None) -> int:
    """Run the read-only UIA snapshot probe CLI.

    Args:
        argv: Optional CLI argument list. Defaults to ``sys.argv[1:]`` when ``None``.

    Returns:
        ``0`` on successful capture, or ``1`` if no SatelLite windows were found.
    """
    parser = argparse.ArgumentParser(description="Read-only UIA tree probe for ELEGOO SatelLite")
    parser.add_argument("--max-depth", type=int, default=12, help="Maximum UIA tree depth")
    parser.add_argument("--max-nodes", type=int, default=2500, help="Maximum control nodes")
    parser.add_argument("--filter-name", type=str, default="", help="Substring filter on Name/Class/Id")
    parser.add_argument("--output", type=str, default="", help="Optional JSON file output path")
    args = parser.parse_args(argv)

    with auto.UIAutomationInitializerInThread():
        t0 = time.perf_counter()
        windows = find_satellite_windows()
        if not windows:
            print(json.dumps({"running": False, "error": "No ELEGOO SatelLite windows found."}, indent=2))
            return 1

        snapshots: list[dict[str, Any]] = []
        total_counter = [0]
        for win in windows:
            tree = serialize_control(
                win,
                depth=0,
                max_depth=args.max_depth,
                counter=total_counter,
                max_nodes=args.max_nodes,
            )
            if tree:
                snapshots.append(
                    {
                        "pid": win.ProcessId,
                        "hwnd": win.NativeWindowHandle,
                        "process_name": get_process_image_name(win.ProcessId),
                        "tree": tree,
                    }
                )

        elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
        flat: list[dict[str, Any]] = []
        for snap in snapshots:
            flatten_tree(snap["tree"], flat)

        if args.filter_name:
            needle = args.filter_name.lower()
            flat = [
                n
                for n in flat
                if needle in n.get("name", "").lower()
                or needle in n.get("class_name", "").lower()
                or needle in n.get("automation_id", "").lower()
            ]

        payload: dict[str, Any] = {
            "running": True,
            "elapsed_ms": elapsed_ms,
            "window_count": len(snapshots),
            "total_controls": total_counter[0],
            "windows": snapshots if not args.filter_name else [],
            "filtered_matches": flat if args.filter_name else [],
        }

        if args.output:
            out_path = Path(args.output)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
            print(
                f"Saved {total_counter[0]} controls across {len(snapshots)} window(s) "
                f"in {elapsed_ms} ms -> {out_path}"
            )
        else:
            print(json.dumps(payload, indent=2, ensure_ascii=False))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
