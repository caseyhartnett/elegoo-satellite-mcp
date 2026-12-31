"""Dedicated single-thread COM UIA executor for safe asyncio integration."""

from __future__ import annotations

import asyncio
import sys
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any, TypeVar

T = TypeVar("T")

_thread_local = threading.local()


def _silence_uiautomation_logger() -> None:
    """Prevent `uiautomation` from writing logs to `sys.stdout` (which is the MCP stdio wire!) or CWD."""
    if sys.platform != "win32":
        return
    import uiautomation as auto  # type: ignore[import-untyped]

    auto.Logger.SetLogFile("")
    auto.Logger.Write = lambda *args, **kwargs: None  # type: ignore[method-assign]
    auto.SetGlobalSearchTimeout(2.0)


def _init_com_thread() -> None:
    """Initialize Windows UI Automation COM apartment once on the worker thread."""
    if sys.platform != "win32":
        return
    import uiautomation as auto  # type: ignore[import-untyped]

    _silence_uiautomation_logger()
    initializer = auto.UIAutomationInitializerInThread()
    initializer.__enter__()
    _thread_local.uia_initializer = initializer


class UIAWorker:
    """Serializes all COM UIA calls onto a single COM-initialized worker thread."""

    def __init__(self) -> None:
        self._executor = ThreadPoolExecutor(
            max_workers=1,
            thread_name_prefix="satellite-uia-com",
            initializer=_init_com_thread,
        )

    async def run(
        self,
        fn: Callable[..., T],
        *args: Any,
        worker_timeout_s: float = 30.0,
        **kwargs: Any,
    ) -> T:
        """Execute synchronous UIA function `fn` on the COM worker thread with a timeout."""
        if sys.platform != "win32":
            raise RuntimeError("Windows UI Automation tools require Windows (sys.platform == 'win32').")

        loop = asyncio.get_running_loop()
        fut = loop.run_in_executor(self._executor, lambda: fn(*args, **kwargs))
        return await asyncio.wait_for(fut, timeout=worker_timeout_s)

    def shutdown(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)


_DEFAULT_WORKER: UIAWorker | None = None


def get_uia_worker() -> UIAWorker:
    """Return singleton COM UIA worker."""
    global _DEFAULT_WORKER
    if _DEFAULT_WORKER is None:
        _DEFAULT_WORKER = UIAWorker()
    return _DEFAULT_WORKER
