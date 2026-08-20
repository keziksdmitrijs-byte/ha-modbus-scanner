"""The Modbus TCP Address Scanner integration.

Read-only tool to discover which Modbus TCP addresses a device actually
responds to. Never issues write function codes (FC05/06/15/16).
"""
from __future__ import annotations

import logging

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv

from .const import (
    ATTR_ADDRESS,
    ATTR_ENTRY_ID,
    ATTR_FORMAT,
    CONF_ADDRESSING_MODE,
    CONF_DELAY_MS,
    CONF_END_ADDRESS,
    CONF_FUNCTION,
    CONF_REQUEST_SIZE,
    CONF_START_ADDRESS,
    CONF_TIMEOUT,
    CONF_UNIT_ID,
    DOMAIN,
    PLATFORMS,
    SERVICE_AUTO_DETECT,
    SERVICE_CLEAR_RESULTS,
    SERVICE_CREATE_SENSOR,
    SERVICE_EXPORT_RESULTS,
    SERVICE_START_SCAN,
    SERVICE_STOP_SCAN,
)
from .coordinator import ModbusScannerCoordinator
from .scanner import ModbusScanner

_LOGGER = logging.getLogger(__name__)

SERVICE_TARGET_SCHEMA = vol.Schema({vol.Required(ATTR_ENTRY_ID): str})
EXPORT_SCHEMA = SERVICE_TARGET_SCHEMA.extend(
    {vol.Optional(ATTR_FORMAT, default="json"): vol.In(["json", "csv"])}
)
CREATE_SENSOR_SCHEMA = SERVICE_TARGET_SCHEMA.extend(
    {vol.Required(ATTR_ADDRESS): vol.Coerce(int)}
)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Modbus TCP Address Scanner from a config entry."""
    data = {**entry.data, **entry.options}

    scanner = ModbusScanner(
        host=data[CONF_HOST],
        port=data[CONF_PORT],
        unit_id=data[CONF_UNIT_ID],
        function=data[CONF_FUNCTION],
        start_address=data[CONF_START_ADDRESS],
        end_address=data[CONF_END_ADDRESS],
        request_size=data[CONF_REQUEST_SIZE],
        addressing_mode=data[CONF_ADDRESSING_MODE],
        timeout=data[CONF_TIMEOUT],
        delay_ms=data[CONF_DELAY_MS],
    )
    coordinator = ModbusScannerCoordinator(hass, entry.entry_id, scanner)

    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN][entry.entry_id] = coordinator

    entry.async_on_unload(entry.add_update_listener(_async_update_listener))

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    _async_register_services(hass)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    coordinator: ModbusScannerCoordinator = hass.data[DOMAIN][entry.entry_id]
    await coordinator.async_stop_scan()

    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        hass.data[DOMAIN].pop(entry.entry_id)
    return unloaded


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


def _get_coordinator(hass: HomeAssistant, entry_id: str) -> ModbusScannerCoordinator:
    coordinator = hass.data.get(DOMAIN, {}).get(entry_id)
    if coordinator is None:
        raise HomeAssistantError(f"Unknown modbus_scanner entry_id: {entry_id}")
    return coordinator


def _async_register_services(hass: HomeAssistant) -> None:
    if hass.services.has_service(DOMAIN, SERVICE_START_SCAN):
        return

    async def handle_start_scan(call: ServiceCall) -> None:
        coordinator = _get_coordinator(hass, call.data[ATTR_ENTRY_ID])
        await coordinator.async_start_scan()

    async def handle_stop_scan(call: ServiceCall) -> None:
        coordinator = _get_coordinator(hass, call.data[ATTR_ENTRY_ID])
        await coordinator.async_stop_scan()

    async def handle_clear_results(call: ServiceCall) -> None:
        coordinator = _get_coordinator(hass, call.data[ATTR_ENTRY_ID])
        await coordinator.async_clear_results()

    async def handle_export_results(call: ServiceCall) -> None:
        coordinator = _get_coordinator(hass, call.data[ATTR_ENTRY_ID])
        export = await coordinator.async_export_results(call.data[ATTR_FORMAT])
        hass.bus.async_fire(
            f"{DOMAIN}_export_complete",
            {"entry_id": coordinator.entry_id, "path": export["path"], "url": export["url"]},
        )
        _LOGGER.info("Modbus scan results exported to %s", export["path"])

        await hass.services.async_call(
            "persistent_notification",
            "create",
            {
                "title": "Modbus scan export ready",
                "message": (
                    f"Scan results for **{coordinator.scanner.host}:{coordinator.scanner.port}** "
                    f"are ready to download:\n\n"
                    f"[Download {export['url'].rsplit('/', 1)[-1]}]({export['url']})"
                ),
                "notification_id": f"{DOMAIN}_export_{coordinator.entry_id}",
            },
            blocking=False,
        )

    async def handle_create_sensor(call: ServiceCall) -> None:
        coordinator = _get_coordinator(hass, call.data[ATTR_ENTRY_ID])
        address = call.data[ATTR_ADDRESS]
        result = coordinator.get_result(address)
        if result is None or result.status != "ok":
            raise HomeAssistantError(
                f"No successful scan result found for address {address}"
            )
        from homeassistant.helpers.dispatcher import async_dispatcher_send

        from .const import SIGNAL_SCAN_UPDATE

        async_dispatcher_send(
            hass, f"{DOMAIN}_create_sensor_{coordinator.entry_id}", address
        )

    async def handle_auto_detect(call: ServiceCall) -> None:
        coordinator = _get_coordinator(hass, call.data[ATTR_ENTRY_ID])
        found = await coordinator.async_auto_detect()
        hass.bus.async_fire(
            f"{DOMAIN}_auto_detect_complete",
            {"entry_id": coordinator.entry_id, "found": found},
        )

    hass.services.async_register(
        DOMAIN, SERVICE_START_SCAN, handle_start_scan, schema=SERVICE_TARGET_SCHEMA
    )
    hass.services.async_register(
        DOMAIN, SERVICE_STOP_SCAN, handle_stop_scan, schema=SERVICE_TARGET_SCHEMA
    )
    hass.services.async_register(
        DOMAIN, SERVICE_CLEAR_RESULTS, handle_clear_results, schema=SERVICE_TARGET_SCHEMA
    )
    hass.services.async_register(
        DOMAIN, SERVICE_EXPORT_RESULTS, handle_export_results, schema=EXPORT_SCHEMA
    )
    hass.services.async_register(
        DOMAIN, SERVICE_CREATE_SENSOR, handle_create_sensor, schema=CREATE_SENSOR_SCHEMA
    )
    hass.services.async_register(
        DOMAIN, SERVICE_AUTO_DETECT, handle_auto_detect, schema=SERVICE_TARGET_SCHEMA
    )
