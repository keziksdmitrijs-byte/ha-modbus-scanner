"""Shared test fixtures / fake Modbus client for scanner tests."""
import sys
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "custom_components" / "modbus_scanner")
)

import asyncio  # noqa: E402

from pymodbus.exceptions import ConnectionException  # noqa: E402


class FakeRegisterResponse:
    """Mimics a pymodbus ReadRegistersResponse."""

    def __init__(self, registers):
        self.registers = registers

    def isError(self):
        return False


class FakeExceptionResponse:
    """Mimics a pymodbus exception reply."""

    def __init__(self, exception_code):
        self.exception_code = exception_code

    def isError(self):
        return True


class FakeBitResponse:
    """Mimics a pymodbus ReadBitsResponse."""

    def __init__(self, bits):
        self.bits = bits

    def isError(self):
        return False


class FakeClient:
    """A fake pymodbus AsyncModbusTcpClient replacement for tests.

    behavior_map: dict[int (wire address), callable] -> what to do for a
    read starting at that address. Each callable receives (address, count)
    and must either return a response object or raise an exception.
    """

    def __init__(self, host, port, timeout, behavior_map=None, default=None):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.behavior_map = behavior_map or {}
        self.default = default
        self.connected = False
        self.closed = False
        self.calls = []

    async def connect(self):
        self.connected = True
        return True

    def close(self):
        self.closed = True

    async def _dispatch(self, address, count):
        self.calls.append((address, count))
        if address in self.behavior_map:
            result = self.behavior_map[address]
            if callable(result):
                return await result(address, count)
            return result
        if self.default is not None:
            return await self.default(address, count)
        return FakeRegisterResponse([0] * count)

    async def read_holding_registers(self, address, count, device_id=1):
        return await self._dispatch(address, count)

    async def read_input_registers(self, address, count, device_id=1):
        return await self._dispatch(address, count)

    async def read_coils(self, address, count, device_id=1):
        return await self._dispatch(address, count)

    async def read_discrete_inputs(self, address, count, device_id=1):
        return await self._dispatch(address, count)


def make_client_factory(behavior_map=None, default=None):
    def factory(host, port, timeout):
        return FakeClient(host, port, timeout, behavior_map=behavior_map, default=default)

    return factory


async def raise_timeout(address, count):
    raise asyncio.TimeoutError()


async def raise_connection_error(address, count):
    raise ConnectionException("connection refused")


async def modbus_exception(exception_code):
    async def _inner(address, count):
        resp = FakeExceptionResponse(exception_code)
        return resp

    return _inner
