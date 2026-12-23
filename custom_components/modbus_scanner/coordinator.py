"""Runtime coordinator that wires the ModbusScanner into Home Assistant."""
from __future__ import annotations

import asyncio
import csv
import io
import json
import logging
from pathlib import Path
from typing import Any, Optional

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.dispatcher import async_dispatcher_send

from .addressing import to_wire_address
from .const import (
    AUTO_DETECT_FUNCTIONS,
    AUTO_DETECT_PROBE_COUNT,
    AUTO_DETECT_UNIT_IDS,
    DEFAULT_END_UNIT_ID,
    DEFAULT_START_UNIT_ID,
    DOMAIN,
    EXPORT_DIR,
    EXPORT_URL_PREFIX,
    SIGNAL_SCAN_UPDATE,
    STATUS_ERROR,
    STATUS_IDLE,
    STATUS_STOPPED,
)
from .scanner import ModbusScanner, ScanResult
from .unit_scanner import UnitIdScanner, format_unit_ids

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
        self.unit_scanner = UnitIdScanner(
            host=scanner.host,
            port=scanner.port,
            function=scanner.function,
            wire_address=to_wire_address(
                scanner.start_address, scanner.addressing_mode
            ),
            timeout=scanner.timeout,
            delay_ms=scanner.delay_ms,
        )
        self.unit_scanner.set_update_callback(self._handle_update)
        self._unit_task = None

    @property
    def signal(self) -> str:
        return f"{SIGNAL_SCAN_UPDATE}_{self.entry_id}"

    def _handle_update(self) -> None:
        async_dispatcher_send(self.hass, self.signal)

    async def async_start_scan(self) -> None:
        if self._task is not None and not self._task.done():
            _LOGGER.debug("Scan already running for entry %s", self.entry_id)
            return
        if self._unit_scan_running:
            raise HomeAssistantError("A Unit ID scan is running, stop it first")
        self.scanner.clear_results()
        self._task = self.hass.async_create_task(self.scanner.run())

    async def async_stop_scan(self) -> None:
        self.scanner.request_stop()
        self.unit_scanner.request_stop()

    async def async_clear_results(self) -> None:
        if self._task is not None and not self._task.done():
            await self.async_stop_scan()
        self.scanner.clear_results()
        await self.async_cancel_unit_scan()
        self.unit_scanner.clear()

    # -- unit id scan -----------------------------------------------------
    @property
    def _unit_scan_running(self) -> bool:
        return self._unit_task is not None and not self._unit_task.done()

    async def async_start_unit_scan(
        self, start: int = DEFAULT_START_UNIT_ID, end: int = DEFAULT_END_UNIT_ID
    ) -> None:
        """Find which Unit IDs answer at the configured IP address."""
        if self._unit_scan_running:
            _LOGGER.debug("Unit ID scan already running for %s", self.entry_id)
            return
        if self._task is not None and not self._task.done():
            raise HomeAssistantError("An address scan is running, stop it first")
        self._unit_task = self.hass.async_create_background_task(
            self._async_run_unit_scan(start, end),
            f"{DOMAIN} unit id scan {self.entry_id}",
        )

    async def async_cancel_unit_scan(self) -> None:
        if self._unit_scan_running:
            self._unit_task.cancel()
            await asyncio.wait([self._unit_task])

    async def _async_run_unit_scan(self, start: int, end: int) -> None:
        scanner = self.unit_scanner
        await scanner.run(start, end)
        self.hass.bus.async_fire(
            f"{DOMAIN}_unit_scan_complete",
            {
                "entry_id": self.entry_id,
                "status": scanner.status,
                "error": scanner.error,
                "unit_id_ignored": scanner.unit_id_ignored,
                "found": [r.as_dict() for r in scanner.found],
            },
        )
        await self.hass.services.async_call(
            "persistent_notification",
            "create",
            {
                "title": "Modbus Unit ID scan finished",
                "message": self._unit_scan_message(),
                "notification_id": f"{DOMAIN}_unit_scan_{self.entry_id}",
            },
            blocking=False,
        )

    def _unit_scan_message(self) -> str:
        scanner = self.unit_scanner
        lines = [f"**{scanner.host}:{scanner.port}**"]
        if scanner.status == STATUS_ERROR:
            lines.append(f"Scan aborted: {scanner.error}")
        elif scanner.status == STATUS_STOPPED:
            lines.append(f"Scan stopped after {scanner.scanned} of {scanner.total} IDs.")

        with_data = [r.unit_id for r in scanner.found if r.exception_code is None]
        with_exception = [r.unit_id for r in scanner.found if r.exception_code is not None]
        if with_data:
            lines.append(f"Answered with data: **{format_unit_ids(with_data)}**")
        if with_exception:
            lines.append(
                "Answered with a Modbus error (the device exists, but this "
                "register or function is not available): "
                f"**{format_unit_ids(with_exception)}**"
            )
        if scanner.unit_id_ignored:
            lines.append(
                "Every Unit ID answered, so the device most likely ignores it: "
                "any value works, use 1."
            )
        elif scanner.found:
            lines.append("Set the Unit ID in the integration options, then start the scan.")
        elif scanner.status != STATUS_ERROR:
            lines.append(
                "No Unit ID answered. Try a larger timeout or another function code."
            )
        return "\n\n".join(lines)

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
