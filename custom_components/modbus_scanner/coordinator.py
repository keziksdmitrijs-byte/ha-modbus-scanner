"""Runtime coordinator that wires the ModbusScanner into Home Assistant."""
from __future__ import annotations

import csv
import io
import json
import logging
from pathlib import Path
from typing import Any, Optional

from homeassistant.core import HomeAssistant
from homeassistant.helpers.dispatcher import async_dispatcher_send

from .const import (
    AUTO_DETECT_FUNCTIONS,
    AUTO_DETECT_PROBE_COUNT,
    AUTO_DETECT_UNIT_IDS,
    EXPORT_DIR,
    EXPORT_URL_PREFIX,
    SIGNAL_SCAN_UPDATE,
    STATUS_IDLE,
)
from .scanner import ModbusScanner, ScanResult

_LOGGER = logging.getLogger(__name__)


class ModbusScannerCoordinator:
    """Owns a single ModbusScanner and exposes HA-friendly helpers.

    This is intentionally not a homeassistant.helpers.update_coordinator
    .DataUpdateCoordinator: that helper is built around periodic polling of
    a fixed set of data points, while a scan is a long running, user
    triggered, potentially very long operation with its own start/stop
    lifecycle and per-item incremental results. We instead push updates to
    entities via the dispatcher, which is the pattern HA itself recommends
    for event-driven / push-style integrations.
    """

    def __init__(self, hass: HomeAssistant, entry_id: str, scanner: ModbusScanner) -> None:
        self.hass = hass
        self.entry_id = entry_id
        self.scanner = scanner
        self._task = None
        self.last_export_path: Optional[str] = None
        self.last_export_url: Optional[str] = None
        self.scanner.set_update_callback(self._handle_update)

    @property
    def signal(self) -> str:
        return f"{SIGNAL_SCAN_UPDATE}_{self.entry_id}"

    def _handle_update(self) -> None:
        async_dispatcher_send(self.hass, self.signal)

    async def async_start_scan(self) -> None:
        if self._task is not None and not self._task.done():
            _LOGGER.debug("Scan already running for entry %s", self.entry_id)
            return
        self.scanner.clear_results()
        self._task = self.hass.async_create_task(self.scanner.run())

    async def async_stop_scan(self) -> None:
        self.scanner.request_stop()

    async def async_clear_results(self) -> None:
        if self._task is not None and not self._task.done():
            await self.async_stop_scan()
        self.scanner.clear_results()

    def get_result(self, address: int) -> Optional[ScanResult]:
        for result in self.scanner.results:
            if result.address == address:
                return result
        return None

    # -- export ---------------------------------------------------------
    async def async_export_results(self, export_format: str) -> dict[str, str]:
        """Write results to config/www/modbus_scanner_exports/<file> so the
        file is reachable through Home Assistant's built-in static file
        server at /local/modbus_scanner_exports/<file> (downloadable from
        the browser/app, no server file-system access required).

        Returns a dict with the local filesystem ``path`` and the
        browser-reachable ``url``.
        """
        export_dir = Path(self.hass.config.path(EXPORT_DIR))

        def _write() -> dict[str, str]:
            export_dir.mkdir(parents=True, exist_ok=True)
            timestamp = self.scanner.stats.end_time or self.scanner.stats.start_time or 0
            filename = f"modbus_scan_{self.entry_id}_{int(timestamp)}.{export_format}"
            path = export_dir / filename
            if export_format == "json":
                path.write_text(self._to_json(), encoding="utf-8")
            elif export_format == "csv":
                path.write_text(self._to_csv(), encoding="utf-8")
            else:
                raise ValueError(f"Unsupported export format: {export_format}")
            url = f"{EXPORT_URL_PREFIX}/{filename}"
            return {"path": str(path), "url": url}

        result = await self.hass.async_add_executor_job(_write)
        self.last_export_path = result["path"]
        self.last_export_url = result["url"]
        self._handle_update()
        return result

    def _to_json(self) -> str:
        payload = {
            "ip": self.scanner.host,
            "port": self.scanner.port,
            "unit_id": self.scanner.unit_id,
            "function": self.scanner.function,
            "addressing_mode": self.scanner.addressing_mode,
            "results": [r.as_dict() for r in self.scanner.results],
        }
        return json.dumps(payload, indent=2)

    def _to_csv(self) -> str:
        buffer = io.StringIO()
        fieldnames = [
            "address",
            "function",
            "unit_id",
            "status",
            "raw",
            "value",
            "bit_value",
            "response_time_ms",
            "exception_code",
            "error",
            "timestamp",
        ]
        writer = csv.DictWriter(buffer, fieldnames=fieldnames)
        writer.writeheader()
        for result in self.scanner.results:
            writer.writerow(result.as_dict())
        return buffer.getvalue()

    # -- auto detect ------------------------------------------------------
    async def async_auto_detect(self) -> list[dict[str, Any]]:
        """Probe a small, fixed set of common unit id / function
        combinations to help identify a working configuration.

        This intentionally probes only a handful of addresses per
        combination (AUTO_DETECT_PROBE_COUNT) to avoid generating load on
        the device.
        """
        found: list[dict[str, Any]] = []
        base_start = self.scanner.start_address
        base_end = base_start + AUTO_DETECT_PROBE_COUNT - 1

        for unit_id in AUTO_DETECT_UNIT_IDS:
            for function in AUTO_DETECT_FUNCTIONS:
                probe = ModbusScanner(
                    host=self.scanner.host,
                    port=self.scanner.port,
                    unit_id=unit_id,
                    function=function,
                    start_address=base_start,
                    end_address=base_end,
                    request_size=1,
                    addressing_mode=self.scanner.addressing_mode,
                    timeout=self.scanner.timeout,
                    delay_ms=self.scanner.delay_ms,
                )
                await probe.run()
                successes = [r for r in probe.results if r.status == "ok"]
                if successes:
                    found.append(
                        {
                            "unit_id": unit_id,
                            "function": function,
                            "successful_addresses": [r.address for r in successes],
                        }
                    )
                    _LOGGER.debug(
                        "Auto detect: unit_id=%s function=%s responded on %s addresses",
                        unit_id,
                        function,
                        len(successes),
                    )
        return found
