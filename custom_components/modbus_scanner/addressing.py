"""Address conversion helpers.

Modbus devices are frequently documented using different addressing
conventions. This module converts a *user entered* address (whatever the
device documentation uses) into the actual zero-based wire address that has
to be sent inside the Modbus PDU.

Reference: Modbus Application Protocol V1.1b3.
On the wire, every Modbus register/coil address is zero-based, regardless of
which documentation convention was used to describe the device.
"""
from __future__ import annotations

try:  # pragma: no cover - import shim so this module works standalone too
    from .const import (
        ADDR_MODE_3XXXX,
        ADDR_MODE_4XXXX,
        ADDR_MODE_ONE_BASED,
        ADDR_MODE_RAW,
        ADDR_MODE_ZERO_BASED,
    )
except ImportError:  # pragma: no cover
    from const import (
        ADDR_MODE_3XXXX,
        ADDR_MODE_4XXXX,
        ADDR_MODE_ONE_BASED,
        ADDR_MODE_RAW,
        ADDR_MODE_ZERO_BASED,
    )


class AddressConversionError(ValueError):
    """Raised when an entered address cannot be converted."""


def to_wire_address(entered_address: int, addressing_mode: str) -> int:
    """Convert a user-entered address to the zero-based wire address.

    - zero_based / raw: value is used as-is (already the wire address).
    - one_based: subtract 1 (PLC convention where the first register is 1).
    - notation_4xxxx: holding-register notation, e.g. 40001 -> wire 0.
      Values below 40001 are treated as already being wire addresses so a
      partially-entered range still works.
    - notation_3xxxx: input-register notation, e.g. 30001 -> wire 0.
    """
    if addressing_mode in (ADDR_MODE_ZERO_BASED, ADDR_MODE_RAW):
        wire = entered_address
    elif addressing_mode == ADDR_MODE_ONE_BASED:
        wire = entered_address - 1
    elif addressing_mode == ADDR_MODE_4XXXX:
        wire = entered_address - 40001 if entered_address >= 40001 else entered_address
    elif addressing_mode == ADDR_MODE_3XXXX:
        wire = entered_address - 30001 if entered_address >= 30001 else entered_address
    else:
        raise AddressConversionError(f"Unknown addressing mode: {addressing_mode}")

    if wire < 0:
        raise AddressConversionError(
            f"Address {entered_address} with mode {addressing_mode} resolves to a "
            f"negative wire address ({wire})"
        )
    if wire > 0xFFFF:
        raise AddressConversionError(
            f"Address {entered_address} with mode {addressing_mode} resolves to a "
            f"wire address ({wire}) outside the valid 16-bit range"
        )
    return wire


def from_wire_address(wire_address: int, addressing_mode: str) -> int:
    """Convert a zero-based wire address back to the user's notation."""
    if addressing_mode in (ADDR_MODE_ZERO_BASED, ADDR_MODE_RAW):
        return wire_address
    if addressing_mode == ADDR_MODE_ONE_BASED:
        return wire_address + 1
    if addressing_mode == ADDR_MODE_4XXXX:
        return wire_address + 40001
    if addressing_mode == ADDR_MODE_3XXXX:
        return wire_address + 30001
    raise AddressConversionError(f"Unknown addressing mode: {addressing_mode}")


def describe_mode(addressing_mode: str) -> str:
    """Return a short human readable explanation of a mode (for the UI)."""
    descriptions = {
        ADDR_MODE_ZERO_BASED: (
            "Zero-based: the address you enter is sent to the device exactly "
            "as-is (register 0 is the first register)."
        ),
        ADDR_MODE_ONE_BASED: (
            "One-based: the address you enter is decremented by 1 before "
            "being sent (register 1 you enter -> wire address 0)."
        ),
        ADDR_MODE_RAW: (
            "Raw Modbus address: identical to zero-based, provided for "
            "clarity when documentation already speaks of 'protocol "
            "addresses'."
        ),
        ADDR_MODE_4XXXX: (
            "4xxxx notation: classic Modicon holding-register numbering. "
            "40001 is sent as wire address 0, 40013 as wire address 12."
        ),
        ADDR_MODE_3XXXX: (
            "3xxxx notation: classic Modicon input-register numbering. "
            "30001 is sent as wire address 0, 30013 as wire address 12."
        ),
    }
    return descriptions.get(addressing_mode, "Unknown addressing mode.")
