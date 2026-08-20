"""Unit tests for the ModbusScanner engine."""
import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "custom_components" / "modbus_scanner")
)

from conftest import (  # noqa: E402
    FakeBitResponse,
    FakeRegisterResponse,
    make_client_factory,
    modbus_exception,
    raise_connection_error,
    raise_timeout,
)
from const import (  # noqa: E402
    ADDR_MODE_ZERO_BASED,
    FUNC_COILS,
    FUNC_HOLDING_REGISTERS,
    RESULT_CONNECTION_ERROR,
    RESULT_EXCEPTION,
    RESULT_OK,
    RESULT_TIMEOUT,
    STATUS_COMPLETE,
    STATUS_STOPPED,
)
from scanner import ModbusScanner, chunk_ranges  # noqa: E402


def _make_scanner(**overrides):
    defaults = dict(
        host="192.168.1.100",
        port=502,
        unit_id=1,
        function=FUNC_HOLDING_REGISTERS,
        start_address=0,
        end_address=4,
        request_size=1,
        addressing_mode=ADDR_MODE_ZERO_BASED,
        timeout=1.0,
        delay_ms=0,
    )
    defaults.update(overrides)
    return ModbusScanner(**defaults)


def test_chunk_ranges_basic():
    assert chunk_ranges(0, 4, 1) == [(0, 1), (1, 1), (2, 1), (3, 1), (4, 1)]


def test_chunk_ranges_with_size():
    assert chunk_ranges(0, 9, 4) == [(0, 4), (4, 4), (8, 2)]


def test_chunk_ranges_exact_fit():
    assert chunk_ranges(10, 17, 4) == [(10, 4), (14, 4)]


def test_chunk_ranges_invalid_size():
    with pytest.raises(ValueError):
        chunk_ranges(0, 10, 0)


def test_chunk_ranges_invalid_range():
    with pytest.raises(ValueError):
        chunk_ranges(10, 5, 1)


def test_scan_success_all_addresses():
    factory = make_client_factory(default=lambda a, c: FakeRegisterResponseCoro([100 + a] * c))
    scanner = _make_scanner(client_factory=factory)
    asyncio.run(scanner.run())

    assert scanner.status == STATUS_COMPLETE
    assert len(scanner.results) == 5
    assert scanner.stats.successful == 5
    assert scanner.stats.errors == 0
    values = {r.address: r.value for r in scanner.results}
    assert values == {0: 100, 1: 101, 2: 102, 3: 103, 4: 104}
    assert all(r.status == RESULT_OK for r in scanner.results)
    assert all(r.raw_hex is not None for r in scanner.results)


async def FakeRegisterResponseCoro(registers):
    return FakeRegisterResponse(registers)


def test_scan_handles_timeout_and_continues():
    async def behavior(address, count):
        if address == 1:
            return await raise_timeout(address, count)
        return FakeRegisterResponse([count])

    factory = make_client_factory(behavior_map={1: behavior}, default=behavior)
    scanner = _make_scanner(client_factory=factory)
    asyncio.run(scanner.run())

    assert scanner.status == STATUS_COMPLETE
    assert scanner.stats.timeouts == 1
    result_for_1 = next(r for r in scanner.results if r.address == 1)
    assert result_for_1.status == RESULT_TIMEOUT
    # scan must continue past the failed address
    assert len(scanner.results) == 5


def test_scan_handles_connection_error():
    async def behavior(address, count):
        return await raise_connection_error(address, count)

    factory = make_client_factory(default=behavior)
    scanner = _make_scanner(client_factory=factory, end_address=1)
    asyncio.run(scanner.run())

    assert all(r.status == RESULT_CONNECTION_ERROR for r in scanner.results)
    assert scanner.stats.errors == 2


def test_scan_handles_modbus_exception():
    async def run_case():
        exc_fn = await modbus_exception(2)
        factory = make_client_factory(default=exc_fn)
        scanner = _make_scanner(client_factory=factory, end_address=0)
        await scanner.run()
        return scanner

    scanner = asyncio.run(run_case())
    assert scanner.results[0].status == RESULT_EXCEPTION
    assert scanner.results[0].exception_code == 2
    assert scanner.stats.errors == 1


def test_scan_stop_mid_scan():
    calls = []

    async def behavior(address, count):
        calls.append(address)
        if address == 2:
            scanner_holder["scanner"].request_stop()
        return FakeRegisterResponse([1] * count)

    scanner_holder = {}
    factory = make_client_factory(default=behavior)
    scanner = _make_scanner(client_factory=factory, end_address=10)
    scanner_holder["scanner"] = scanner
    asyncio.run(scanner.run())

    assert scanner.status == STATUS_STOPPED
    # should not have scanned all the way to address 10
    assert max(calls) < 10


def test_scan_coils_uses_bits():
    factory = make_client_factory(default=lambda a, c: FakeBitResponseCoro([True] * c))
    scanner = _make_scanner(
        client_factory=factory, function=FUNC_COILS, end_address=2
    )
    asyncio.run(scanner.run())

    assert all(r.status == RESULT_OK for r in scanner.results)
    assert all(r.bit_value is True for r in scanner.results)
    assert all(r.raw_hex == "01" for r in scanner.results)


async def FakeBitResponseCoro(bits):
    return FakeBitResponse(bits)


def test_addressing_mode_applied_before_scanning():
    # one-based address 1 should map to wire address 0
    calls = []

    async def behavior(address, count):
        calls.append(address)
        return FakeRegisterResponse([1] * count)

    factory = make_client_factory(default=behavior)
    scanner = _make_scanner(
        client_factory=factory,
        start_address=1,
        end_address=1,
        addressing_mode="one_based",
    )
    asyncio.run(scanner.run())
    assert calls == [0]
