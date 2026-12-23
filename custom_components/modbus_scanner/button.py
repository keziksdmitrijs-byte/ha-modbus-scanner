"""Button platform for Modbus TCP Address Scanner."""
from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import ModbusScannerCoordinator
from .sensor import _device_info


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: ModbusScannerCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        [
            StartScanButton(coordinator, entry),
            StopScanButton(coordinator, entry),
            ScanUnitIdsButton(coordinator, entry),
            ClearResultsButton(coordinator, entry),
        ]
    )


class _BaseScannerButton(ButtonEntity):
    _attr_has_entity_name = True

    def __init__(self, coordinator: ModbusScannerCoordinator, entry: ConfigEntry) -> None:
        self._coordinator = coordinator
        self._entry = entry
        self._attr_device_info = _device_info(entry, coordinator)


class StartScanButton(_BaseScannerButton):
    _attr_name = "Start scan"
    _attr_icon = "mdi:play"

    def __init__(self, coordinator: ModbusScannerCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_start_scan"

    async def async_press(self) -> None:
        await self._coordinator.async_start_scan()


class StopScanButton(_BaseScannerButton):
    _attr_name = "Stop scan"
    _attr_icon = "mdi:stop"

    def __init__(self, coordinator: ModbusScannerCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_stop_scan"

    async def async_press(self) -> None:
        await self._coordinator.async_stop_scan()


class ScanUnitIdsButton(_BaseScannerButton):
    _attr_name = "Scan Unit IDs"
    _attr_icon = "mdi:card-search-outline"

    def __init__(self, coordinator: ModbusScannerCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_scan_unit_ids"

    async def async_press(self) -> None:
        await self._coordinator.async_start_unit_scan()


class ClearResultsButton(_BaseScannerButton):
    _attr_name = "Clear results"
    _attr_icon = "mdi:eraser"

    def __init__(self, coordinator: ModbusScannerCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_clear_results"

    async def async_press(self) -> None:
        await self._coordinator.async_clear_results()
