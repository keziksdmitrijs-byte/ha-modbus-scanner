"""Config flow for the Modbus TCP Address Scanner integration."""
from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.const import CONF_HOST, CONF_NAME, CONF_PORT
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers import selector

from .const import (
    ADDRESSING_MODES,
    CONF_ADDRESSING_MODE,
    CONF_DELAY_MS,
    CONF_END_ADDRESS,
    CONF_FUNCTION,
    CONF_REQUEST_SIZE,
    CONF_START_ADDRESS,
    CONF_TIMEOUT,
    CONF_UNIT_ID,
    DEFAULT_DELAY_MS,
    DEFAULT_END_ADDRESS,
    DEFAULT_PORT,
    DEFAULT_REQUEST_SIZE,
    DEFAULT_START_ADDRESS,
    DEFAULT_TIMEOUT,
    DEFAULT_UNIT_ID,
    DELAY_OPTIONS_MS,
    DOMAIN,
    FUNC_COILS,
    FUNC_DISCRETE_INPUTS,
    FUNC_HOLDING_REGISTERS,
    FUNC_INPUT_REGISTERS,
    REQUEST_SIZE_LIMITS,
    REQUEST_SIZE_OPTIONS,
)

_LOGGER = logging.getLogger(__name__)

FUNCTION_OPTIONS = [FUNC_HOLDING_REGISTERS, FUNC_INPUT_REGISTERS, FUNC_COILS, FUNC_DISCRETE_INPUTS]


def _base_schema(defaults: dict[str, Any]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_NAME, default=defaults.get(CONF_NAME, "Modbus Scanner")): str,
            vol.Required(CONF_HOST, default=defaults.get(CONF_HOST, "")): str,
            vol.Required(CONF_PORT, default=defaults.get(CONF_PORT, DEFAULT_PORT)): vol.All(
                vol.Coerce(int), vol.Range(min=1, max=65535)
            ),
            vol.Required(
                CONF_UNIT_ID, default=defaults.get(CONF_UNIT_ID, DEFAULT_UNIT_ID)
            ): vol.All(vol.Coerce(int), vol.Range(min=0, max=255)),
            vol.Required(
                CONF_FUNCTION, default=defaults.get(CONF_FUNCTION, FUNC_HOLDING_REGISTERS)
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=FUNCTION_OPTIONS,
                    translation_key="function",
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Required(
                CONF_ADDRESSING_MODE,
                default=defaults.get(CONF_ADDRESSING_MODE, ADDRESSING_MODES[0]),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=ADDRESSING_MODES,
                    translation_key="addressing_mode",
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Required(
                CONF_START_ADDRESS, default=defaults.get(CONF_START_ADDRESS, DEFAULT_START_ADDRESS)
            ): vol.All(vol.Coerce(int), vol.Range(min=0, max=65535)),
            vol.Required(
                CONF_END_ADDRESS, default=defaults.get(CONF_END_ADDRESS, DEFAULT_END_ADDRESS)
            ): vol.All(vol.Coerce(int), vol.Range(min=0, max=65535)),
            vol.Required(
                CONF_REQUEST_SIZE, default=defaults.get(CONF_REQUEST_SIZE, DEFAULT_REQUEST_SIZE)
            ): vol.In(REQUEST_SIZE_OPTIONS),
            vol.Required(
                CONF_TIMEOUT, default=defaults.get(CONF_TIMEOUT, DEFAULT_TIMEOUT)
            ): vol.All(vol.Coerce(float), vol.Range(min=0.1, max=30)),
            vol.Required(
                CONF_DELAY_MS, default=defaults.get(CONF_DELAY_MS, DEFAULT_DELAY_MS)
            ): vol.In(DELAY_OPTIONS_MS),
        }
    )


def _validate(user_input: dict[str, Any]) -> dict[str, str]:
    """Return a dict of field->error_code for invalid combinations."""
    errors: dict[str, str] = {}

    if user_input[CONF_END_ADDRESS] < user_input[CONF_START_ADDRESS]:
        errors[CONF_END_ADDRESS] = "end_before_start"

    limit = REQUEST_SIZE_LIMITS.get(user_input[CONF_FUNCTION])
    if limit is not None and user_input[CONF_REQUEST_SIZE] > limit:
        errors[CONF_REQUEST_SIZE] = "request_size_too_large"

    return errors


class ModbusScannerConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Modbus TCP Address Scanner."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            errors = _validate(user_input)
            if not errors:
                unique_id = (
                    f"{user_input[CONF_HOST]}:{user_input[CONF_PORT]}:"
                    f"{user_input[CONF_UNIT_ID]}:{user_input[CONF_FUNCTION]}"
                )
                await self.async_set_unique_id(unique_id)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=user_input[CONF_NAME], data=user_input
                )

        return self.async_show_form(
            step_id="user",
            data_schema=_base_schema(user_input or {}),
            errors=errors,
            description_placeholders={
                "addressing_help": (
                    "zero_based/raw: address sent as-is. one_based: address-1. "
                    "notation_4xxxx: 40001 -> wire 0. notation_3xxxx: 30001 -> wire 0."
                )
            },
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> "ModbusScannerOptionsFlow":
        return ModbusScannerOptionsFlow(config_entry)


class ModbusScannerOptionsFlow(config_entries.OptionsFlow):
    """Allow editing scan parameters after the device has been added."""

    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        self._entry = config_entry

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        errors: dict[str, str] = {}
        current = {**self._entry.data, **self._entry.options}

        if user_input is not None:
            merged = {**current, **user_input}
            errors = _validate(merged)
            if not errors:
                return self.async_create_entry(title="", data=user_input)

        schema = _base_schema(current)
        # Host/port/name are not editable from options (recreate the entry
        # instead), only scan parameters are.
        schema = vol.Schema(
            {
                k: v
                for k, v in schema.schema.items()
                if str(k) not in (CONF_NAME, CONF_HOST, CONF_PORT)
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema, errors=errors)
