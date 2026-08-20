"""Diagnostics support for Modbus TCP Address Scanner."""
from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import DOMAIN
from .coordinator import ModbusScannerCoordinator

TO_REDACT = {"host"}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    coordinator: ModbusScannerCoordinator = hass.data[DOMAIN][entry.entry_id]
    scanner = coordinator.scanner

    return {
        "entry_data": {
            k: ("**redacted**" if k in TO_REDACT else v) for k, v in entry.data.items()
        },
        "entry_options": dict(entry.options),
        "status": scanner.status,
        "stats": {
            "total": scanner.stats.total,
            "scanned": scanner.stats.scanned,
            "successful": scanner.stats.successful,
            "errors": scanner.stats.errors,
            "timeouts": scanner.stats.timeouts,
            "elapsed_seconds": scanner.stats.elapsed_seconds,
        },
        "result_count": len(scanner.results),
        "sample_results": [r.as_dict() for r in scanner.results[:20]],
    }
