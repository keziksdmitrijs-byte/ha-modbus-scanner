"""ModbusScanner with the real pymodbus client against a local TCP server.

Catches incompatible pymodbus releases, which fake responses cannot.
"""
import asyncio
import struct
import sys
from pathlib import Path

import pytest

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "custom_components" / "modbus_scanner")
)

from const import (  # noqa: E402
    ADDR_MODE_ZERO_BASED,
    FUNC_COILS,
    FUNC_DISCRETE_INPUTS,
    FUNC_HOLDING_REGISTERS,
    FUNC_INPUT_REGISTERS,
    RESULT_EXCEPTION,
    RESULT_OK,
    STATUS_COMPLETE,
)
from scanner import ModbusScanner  # noqa: E402

UNIT_ID = 17


async def _handle(reader, writer):
    """Address 2 is illegal; others return address + 100 or address is odd."""
    try:
        while True:
            tid, _p, _l, unit, func, addr, count = struct.unpack(
                ">HHHBBHH", await reader.readexactly(12)
            )
            assert unit == UNIT_ID
            if addr == 2:
                pdu = bytes([func | 0x80, 2])
            elif func in (1, 2):
                pdu = bytes([func, 1, addr % 2])
            else:
                pdu = struct.pack(">BBH", func, 2, addr + 100)
            writer.write(struct.pack(">HHHB", tid, 0, len(pdu) + 1, unit) + pdu)
    except (asyncio.IncompleteReadError, ConnectionError):
        pass
    finally:
        writer.close()


@pytest.mark.parametrize(
    ("function", "values"),
    [
        (FUNC_COILS, [0, 1, None, 1]),
        (FUNC_DISCRETE_INPUTS, [0, 1, None, 1]),
        (FUNC_HOLDING_REGISTERS, [100, 101, None, 103]),
        (FUNC_INPUT_REGISTERS, [100, 101, None, 103]),
    ],
)
def test_scan_with_real_client(function, values):
    async def main():
        server = await asyncio.start_server(_handle, "127.0.0.1", 0)
        scanner = ModbusScanner(
            host="127.0.0.1",
            port=server.sockets[0].getsockname()[1],
            unit_id=UNIT_ID,
            function=function,
            start_address=0,
            end_address=3,
            request_size=1,
            addressing_mode=ADDR_MODE_ZERO_BASED,
            timeout=2,
            delay_ms=0,
        )
        await scanner.run()
        server.close()
        return scanner

    scanner = asyncio.run(main())
    assert scanner.status == STATUS_COMPLETE
    assert [(r.status, r.value, r.error_message) for r in scanner.results] == [
        (RESULT_OK, v, None)
        if v is not None
        else (RESULT_EXCEPTION, None, "Modbus exception code 2")
        for v in values
    ]
    assert scanner.results[2].exception_code == 2
