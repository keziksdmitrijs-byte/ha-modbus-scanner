"""Sensor platform for Modbus TCP Address Scanner."""
from __future__ import annotations

import logging

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, STATUS_COMPLETE, STATUS_IDLE
from .coordinator import ModbusScannerCoordinator
from .unit_scanner import format_unit_ids

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: ModbusScannerCoordinator = hass.data[DOMAIN][entry.entry_id]

    entities: list[SensorEntity] = [
        ScanProgressSensor(coordinator, entry),
        FoundUnitIdsSensor(coordinator, entry),
    ]
    async_add_entities(entities)

    created_addresses: set[int] = set()

    @callback
    def _handle_create_sensor(address: int) -> None:
        if address in created_addresses:
            return
        created_addresses.add(address)
        async_add_entities([ModbusAddressSensor(coordinator, entry, address)])

    entry.async_on_unload(
        async_dispatcher_connect(
            hass, f"{DOMAIN}_create_sensor_{entry.entry_id}", _handle_create_sensor
        )
    )


def _device_info(entry: ConfigEntry, coordinator: ModbusScannerCoordinator) -> DeviceInfo:
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name=entry.title,
        manufacturer="Modbus TCP Address Scanner",
        model=f"{coordinator.scanner.host}:{coordinator.scanner.port}",
    )


class ScanProgressSensor(SensorEntity):
    """Shows live scan progress and statistics."""

    _attr_has_entity_name = True
    _attr_name = "Scan progress"
    _attr_icon = "mdi:magnify-scan"
    _attr_native_unit_of_measurement = "%"
    _attr_should_poll = False

    def __init__(self, coordinator: ModbusScannerCoordinator, entry: ConfigEntry) -> None:
        self._coordinator = coordinator
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_scan_progress"
        self._attr_device_info = _device_info(entry, coordinator)

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, self._coordinator.signal, self._handle_update
            )
        )

    @callback
    def _handle_update(self) -> None:
        self.async_write_ha_state()

    @property
    def native_value(self) -> float:
        return self._coordinator.scanner.stats.progress_percent

    @property
    def extra_state_attributes(self) -> dict:
        scanner = self._coordinator.scanner
        stats = scanner.stats
        return {
            "status": scanner.status,
            "current_address": scanner.current_address,
            "scanned": stats.scanned,
            "total": stats.total,
            "successful": stats.successful,
            "errors": stats.errors,
            "timeouts": stats.timeouts,
            "elapsed_seconds": stats.elapsed_seconds,
            "host": scanner.host,
            "port": scanner.port,
            "unit_id": scanner.unit_id,
            "function": scanner.function,
            "last_export_url": self._coordinator.last_export_url,
        }


class FoundUnitIdsSensor(SensorEntity):
    """Shows which Unit IDs answered, updated live during a Unit ID scan."""

    _attr_has_entity_name = True
    _attr_name = "Found Unit IDs"
    _attr_icon = "mdi:card-search-outline"
    _attr_should_poll = False

    def __init__(self, coordinator: ModbusScannerCoordinator, entry: ConfigEntry) -> None:
        self._coordinator = coordinator
        self._attr_unique_id = f"{entry.entry_id}_found_unit_ids"
        self._attr_device_info = _device_info(entry, coordinator)

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, self._coordinator.signal, self._handle_update
            )
        )

    @callback
    def _handle_update(self) -> None:
        self.async_write_ha_state()

    @property
    def native_value(self) -> str | None:
        scanner = self._coordinator.unit_scanner
        if scanner.found:
            text = format_unit_ids([r.unit_id for r in scanner.found])
            # Home Assistant rejects states longer than 255 characters; the
            # full list is always in the attributes.
            return text if len(text) <= 255 else f"{text[:252]}..."
        return "none" if scanner.status == STATUS_COMPLETE else None

    @property
    def extra_state_attributes(self) -> dict:
        scanner = self._coordinator.unit_scanner
        return {
            "status": scanner.status,
            "progress_percent": scanner.progress_percent,
            "current_unit_id": scanner.current_unit_id,
            "scanned": scanner.scanned,
            "total": scanner.total,
            "unit_ids": [r.unit_id for r in scanner.found],
            "unit_ids_with_data": [
                r.unit_id for r in scanner.found if r.exception_code is None
            ],
            "unit_id_ignored": scanner.unit_id_ignored,
            "error": scanner.error,
        }


class ModbusAddressSensor(SensorEntity):
    """An opt-in sensor exposing a single discovered Modbus address."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(
        self, coordinator: ModbusScannerCoordinator, entry: ConfigEntry, address: int
    ) -> None:
        self._coordinator = coordinator
        self._entry = entry
        self._address = address
        self._attr_unique_id = f"{entry.entry_id}_address_{address}"
        self._attr_name = f"Modbus address {address}"
        self._attr_device_info = _device_info(entry, coordinator)

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, self._coordinator.signal, self._handle_update
            )
        )

    @callback
    def _handle_update(self) -> None:
        self.async_write_ha_state()

    @property
    def native_value(self):
        result = self._coordinator.get_result(self._address)
        if result is None:
            return None
        return result.value if result.value is not None else result.bit_value

    @property
    def extra_state_attributes(self) -> dict:
        result = self._coordinator.get_result(self._address)
        if result is None:
            return {"address": self._address}
        return {
            "address": result.address,
            "function": result.function,
            "unit_id": result.unit_id,
            "raw_value": result.raw_hex,
            "response_time_ms": result.response_time_ms,
            "status": result.status,
        }
