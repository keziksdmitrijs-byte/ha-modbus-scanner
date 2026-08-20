"""Unit tests for address conversion logic."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "custom_components" / "modbus_scanner"))

from addressing import (  # noqa: E402
    AddressConversionError,
    from_wire_address,
    to_wire_address,
)
from const import (  # noqa: E402
    ADDR_MODE_3XXXX,
    ADDR_MODE_4XXXX,
    ADDR_MODE_ONE_BASED,
    ADDR_MODE_RAW,
    ADDR_MODE_ZERO_BASED,
)


def test_zero_based_is_identity():
    assert to_wire_address(0, ADDR_MODE_ZERO_BASED) == 0
    assert to_wire_address(42, ADDR_MODE_ZERO_BASED) == 42


def test_raw_is_identity():
    assert to_wire_address(100, ADDR_MODE_RAW) == 100


def test_one_based_subtracts_one():
    assert to_wire_address(1, ADDR_MODE_ONE_BASED) == 0
    assert to_wire_address(13, ADDR_MODE_ONE_BASED) == 12


def test_one_based_zero_raises():
    with pytest.raises(AddressConversionError):
        to_wire_address(0, ADDR_MODE_ONE_BASED)


def test_4xxxx_notation():
    assert to_wire_address(40001, ADDR_MODE_4XXXX) == 0
    assert to_wire_address(40013, ADDR_MODE_4XXXX) == 12


def test_4xxxx_notation_below_offset_passthrough():
    # allows users to enter already-converted values
    assert to_wire_address(12, ADDR_MODE_4XXXX) == 12


def test_3xxxx_notation():
    assert to_wire_address(30001, ADDR_MODE_3XXXX) == 0
    assert to_wire_address(30013, ADDR_MODE_3XXXX) == 12


def test_negative_result_raises():
    with pytest.raises(AddressConversionError):
        to_wire_address(-5, ADDR_MODE_ZERO_BASED)


def test_out_of_range_raises():
    with pytest.raises(AddressConversionError):
        to_wire_address(70000, ADDR_MODE_ZERO_BASED)


def test_roundtrip_one_based():
    wire = to_wire_address(13, ADDR_MODE_ONE_BASED)
    assert from_wire_address(wire, ADDR_MODE_ONE_BASED) == 13


def test_roundtrip_4xxxx():
    wire = to_wire_address(40013, ADDR_MODE_4XXXX)
    assert from_wire_address(wire, ADDR_MODE_4XXXX) == 40013


def test_unknown_mode_raises():
    with pytest.raises(AddressConversionError):
        to_wire_address(1, "not_a_real_mode")
