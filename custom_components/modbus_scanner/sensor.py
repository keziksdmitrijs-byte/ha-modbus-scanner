"""Sensor platform for Modbus TCP Address Scanner."""
from __future__ import annotations

import logging

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, STATUS_IDLE
from .coordinator import ModbusScannerCoordinator

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: ModbusScannerCoordinator = hass.data[DOMAIN][entry.entry_id]

    entities: list[SensorEntity] = [ScanProgressSensor(coordinator, entry)]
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
