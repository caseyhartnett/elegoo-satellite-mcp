"""Windows UI Automation (UIA) Layer 1 driver for ELEGOO SatelLite."""

from elegoo_satellite_mcp.uia.selectors import SATELLITE_SELECTOR_VERSION, SELECTORS, SatelLiteSelectors
from elegoo_satellite_mcp.uia.worker import UIAWorker, get_uia_worker

__all__ = [
    "SATELLITE_SELECTOR_VERSION",
    "SELECTORS",
    "SatelLiteSelectors",
    "UIAWorker",
    "get_uia_worker",
]
