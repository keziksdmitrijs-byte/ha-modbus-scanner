"""Core Modbus TCP address scanning engine.

This module is intentionally kept free of any Home Assistant imports so it
can be unit tested in isolation and reused outside of HA if needed. It only
performs READ operations (FC01/FC02/FC03/FC04). No write function code is
ever used here.
"""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

try:  # pragma: no cover - import shim so this module works standalone too
    from .addressing import to_wire_address
    from .const import (
        FUNC_COILS,
        FUNC_DISCRETE_INPUTS,
        FUNC_HOLDING_REGISTERS,
        FUNC_INPUT_REGISTERS,
        FUNCTION_CODES,
        RESULT_CONNECTION_ERROR,
        RESULT_EXCEPTION,
        RESULT_INVALID_RESPONSE,
        RESULT_OK,
        RESULT_TIMEOUT,
        STATUS_COMPLETE,
        STATUS_IDLE,
        STATUS_SCANNING,
        STATUS_STOPPED,
    )
except ImportError:  # pragma: no cover
    from addressing import to_wire_address
    from const import (
        FUNC_COILS,
        FUNC_DISCRETE_INPUTS,
        FUNC_HOLDING_REGISTERS,
        FUNC_INPUT_REGISTERS,
        FUNCTION_CODES,
        RESULT_CONNECTION_ERROR,
        RESULT_EXCEPTION,
        RESULT_INVALID_RESPONSE,
        RESULT_OK,
        RESULT_TIMEOUT,
        STATUS_COMPLETE,
        STATUS_IDLE,
        STATUS_SCANNING,
        STATUS_STOPPED,
    )

_LOGGER = logging.getLogger(__name__)

# Functions this integration is allowed to use. Write function codes
# (05/06/15/16) are intentionally absent and must never be added here for
# the scanning feature.
_READ_ONLY_FUNCTIONS = {
    FUNC_COILS,
    FUNC_DISCRETE_INPUTS,
    FUNC_HOLDING_REGISTERS,
    FUNC_INPUT_REGISTERS,
}


@dataclass
class ScanResult:
    """Result of probing a single Modbus address."""

    address: int
    function: str
    unit_id: int
    status: str
    raw_hex: Optional[str] = None
    value: Optional[int] = None
    bit_value: Optional[bool] = None
    response_time_ms: Optional[float] = None
    exception_code: Optional[int] = None
    error_message: Optional[str] = None
    timestamp: float = field(default_factory=time.time)

    def as_dict(self) -> dict[str, Any]:
        return {
            "address": self.address,
            "function": self.function,
            "unit_id": self.unit_id,
            "status": self.status,
            "raw": self.raw_hex,
            "value": self.value,
            "bit_value": self.bit_value,
            "response_time_ms": self.response_time_ms,
            "exception_code": self.exception_code,
            "error": self.error_message,
            "timestamp": self.timestamp,
        }


@dataclass
class ScanStats:
    total: int = 0
    scanned: int = 0
    successful: int = 0
    errors: int = 0
    timeouts: int = 0
    start_time: Optional[float] = None
    end_time: Optional[float] = None

    @property
    def progress_percent(self) -> float:
        if self.total <= 0:
            return 0.0
        return round((self.scanned / self.total) * 100, 1)

    @property
    def elapsed_seconds(self) -> float:
        if self.start_time is None:
            return 0.0
        end = self.end_time or time.time()
        return round(end - self.start_time, 1)


def chunk_ranges(start: int, end: int, size: int) -> list[tuple[int, int]]:
    """Split an inclusive [start, end] address range into (address, count)
    chunks that never exceed ``size`` addresses each.
    """
    if size < 1:
        raise ValueError("Chunk size must be >= 1")
    if end < start:
        raise ValueError("End address must be >= start address")

    chunks: list[tuple[int, int]] = []
    current = start
    while current <= end:
        remaining = end - current + 1
        count = min(size, remaining)
        chunks.append((current, count))
        current += count
    return chunks


class ModbusScanner:
    """Sequentially probes a range of Modbus addresses.

    A single instance always operates on one TCP connection at a time and
    never issues concurrent requests, which is important for older PLCs
    and metering devices that cannot handle overlapping transactions.
    """

    def __init__(
        self,
        host: str,
        port: int,
        unit_id: int,
        function: str,
        start_address: int,
        end_address: int,
        request_size: int,
        addressing_mode: str,
        timeout: float,
        delay_ms: int,
        client_factory: Optional[Callable[[str, int, float], Any]] = None,
    ) -> None:
        if function not in _READ_ONLY_FUNCTIONS:
            raise ValueError(
                f"Function '{function}' is not a supported read-only scan function"
            )
        self.host = host
        self.port = port
        self.unit_id = unit_id
        self.function = function
        self.start_address = start_address
        self.end_address = end_address
        self.request_size = request_size
        self.addressing_mode = addressing_mode
        self.timeout = timeout
        self.delay_ms = delay_ms
        self._client_factory = client_factory or self._default_client_factory

        self.results: list[ScanResult] = []
        self.stats = ScanStats()
        self.status: str = STATUS_IDLE
        self._stop_requested = False
        self._current_address: Optional[int] = None
        self._update_callback: Optional[Callable[[], None]] = None

    # -- client handling -----------------------------------------------
    @staticmethod
    def _default_client_factory(host: str, port: int, timeout: float):
        # Imported lazily so this module can be unit tested without
        # pymodbus installed, by supplying a fake client_factory.
        from pymodbus.client import AsyncModbusTcpClient

        return AsyncModbusTcpClient(host, port=port, timeout=timeout)

    def set_update_callback(self, callback: Optional[Callable[[], None]]) -> None:
        """Register a callback invoked after every processed address."""
        self._update_callback = callback

    def _notify(self) -> None:
        if self._update_callback is not None:
            self._update_callback()

    def request_stop(self) -> None:
        """Ask a running scan to stop after the current address."""
        self._stop_requested = True

    def clear_results(self) -> None:
        self.results = []
        self.stats = ScanStats()
        self.status = STATUS_IDLE
        self._current_address = None
        self._notify()

    @property
    def current_address(self) -> Optional[int]:
        return self._current_address

    # -- scanning --------------------------------------------------------
    async def run(self) -> None:
        """Run the full scan sequentially, one address chunk at a time."""
        self._stop_requested = False
        wire_start = to_wire_address(self.start_address, self.addressing_mode)
        wire_end = to_wire_address(self.end_address, self.addressing_mode)
        chunks = chunk_ranges(wire_start, wire_end, self.request_size)

        self.stats = ScanStats(total=(wire_end - wire_start + 1))
        self.stats.start_time = time.time()
        self.status = STATUS_SCANNING
        self._notify()

        client = self._client_factory(self.host, self.port, self.timeout)
        try:
            await client.connect()
            if not client.connected:
                _LOGGER.debug(
                    "Connecting to %s:%s failed before scan start", self.host, self.port
                )
            for wire_address, count in chunks:
                if self._stop_requested:
                    _LOGGER.debug("Scan stop requested, halting at address %s", wire_address)
                    self.status = STATUS_STOPPED
                    break

                self._current_address = wire_address
                await self._probe_chunk(client, wire_address, count)

                if self.delay_ms > 0:
                    await asyncio.sleep(self.delay_ms / 1000)

            if not self._stop_requested:
                self.status = STATUS_COMPLETE
        finally:
            try:
                client.close()
            except Exception:  # noqa: BLE001 - defensive, closing must not raise
                _LOGGER.debug("Error while closing Modbus client", exc_info=True)
            self.stats.end_time = time.time()
            self._current_address = None
            self._notify()

    async def _probe_chunk(self, client: Any, wire_address: int, count: int) -> None:
        _LOGGER.debug(
            "Scanning %s address %s (count=%s) unit_id=%s",
            self.function,
            wire_address,
            count,
            self.unit_id,
        )
        start_time = time.monotonic()
        try:
            response = await self._read(client, wire_address, count)
            elapsed_ms = round((time.monotonic() - start_time) * 1000, 2)
        except asyncio.TimeoutError:
            elapsed_ms = round((time.monotonic() - start_time) * 1000, 2)
            self._record_range_error(wire_address, count, RESULT_TIMEOUT, elapsed_ms, "Timeout")
            _LOGGER.debug("Address %s: timeout after %.1f ms", wire_address, elapsed_ms)
            return
        except OSError as err:
            elapsed_ms = round((time.monotonic() - start_time) * 1000, 2)
            self._record_range_error(
                wire_address, count, RESULT_CONNECTION_ERROR, elapsed_ms, str(err)
            )
            _LOGGER.debug("Address %s: connection error: %s", wire_address, err)
            return
        except Exception as err:  # noqa: BLE001 - pymodbus raises several types
            elapsed_ms = round((time.monotonic() - start_time) * 1000, 2)
            self._record_range_error(
                wire_address, count, RESULT_CONNECTION_ERROR, elapsed_ms, str(err)
            )
            _LOGGER.debug("Address %s: unexpected error: %s", wire_address, err)
            return

        self._handle_response(wire_address, count, response, elapsed_ms)

    async def _read(self, client: Any, wire_address: int, count: int):
        code = FUNCTION_CODES[self.function]
        kwargs = {"device_id": self.unit_id}
        coro_map = {
            1: client.read_coils,
            2: client.read_discrete_inputs,
            3: client.read_holding_registers,
            4: client.read_input_registers,
        }
        read_fn = coro_map[code]
        try:
            return await asyncio.wait_for(
                read_fn(wire_address, count=count, **kwargs), timeout=self.timeout
            )
        except TypeError:
            # pymodbus before 3.10 calls this argument `slave`.
            kwargs = {"slave": self.unit_id}
            return await asyncio.wait_for(
                read_fn(wire_address, count=count, **kwargs), timeout=self.timeout
            )

    def _handle_response(
        self, wire_address: int, count: int, response: Any, elapsed_ms: float
    ) -> None:
        is_error = hasattr(response, "isError") and response.isError()

        # Recognise a Modbus exception by its content, not its class: pymodbus
        # 3.17 replaced ExceptionResponse with PDUexception.
        code = getattr(response, "exception_code", None)
        if is_error and code:
            self._record_range_error(
                wire_address,
                count,
                RESULT_EXCEPTION,
                elapsed_ms,
                f"Modbus exception code {code}",
                exception_code=code,
            )
            _LOGGER.debug(
                "Address %s: Modbus exception code %s", wire_address, code
            )
            return

        if is_error:
            self._record_range_error(
                wire_address, count, RESULT_INVALID_RESPONSE, elapsed_ms, str(response)
            )
            _LOGGER.debug("Address %s: error response: %s", wire_address, response)
            return

        # Every pymodbus reply before 3.17 has both `registers` and `bits`, so the
        # requested function decides which one holds the data.
        is_bits = self.function in (FUNC_COILS, FUNC_DISCRETE_INPUTS)
        if not is_bits and hasattr(response, "registers"):
            registers = response.registers
            if len(registers) != count:
                self._record_range_error(
                    wire_address,
                    count,
                    RESULT_INVALID_RESPONSE,
                    elapsed_ms,
                    f"Expected {count} registers, received {len(registers)}",
                )
                return
            for offset, reg in enumerate(registers):
                addr = wire_address + offset
                raw_hex = f"{reg & 0xFFFF:04X}"
                self._append_result(
                    ScanResult(
                        address=addr,
                        function=self.function,
                        unit_id=self.unit_id,
                        status=RESULT_OK,
                        raw_hex=raw_hex,
                        value=reg,
                        response_time_ms=elapsed_ms,
                    )
                )
                _LOGGER.debug(
                    "Response received in %.1f ms - address %s = %s",
                    elapsed_ms,
                    addr,
                    reg,
                )
            self.stats.successful += count
        elif is_bits and hasattr(response, "bits"):
            bits = response.bits[:count]
            if len(bits) != count:
                self._record_range_error(
                    wire_address,
                    count,
                    RESULT_INVALID_RESPONSE,
                    elapsed_ms,
                    f"Expected {count} bits, received {len(bits)}",
                )
                return
            for offset, bit in enumerate(bits):
                addr = wire_address + offset
                raw_hex = "01" if bit else "00"
                self._append_result(
                    ScanResult(
                        address=addr,
                        function=self.function,
                        unit_id=self.unit_id,
                        status=RESULT_OK,
                        raw_hex=raw_hex,
                        bit_value=bool(bit),
                        value=int(bool(bit)),
                        response_time_ms=elapsed_ms,
                    )
                )
                _LOGGER.debug(
                    "Response received in %.1f ms - address %s = %s",
                    elapsed_ms,
                    addr,
                    bit,
                )
            self.stats.successful += count
        else:
            self._record_range_error(
                wire_address,
                count,
                RESULT_INVALID_RESPONSE,
                elapsed_ms,
                "Response did not contain registers or bits",
            )
            return

        self.stats.scanned += count
        self._notify()

    def _append_result(self, result: ScanResult) -> None:
        self.results.append(result)

    def _record_range_error(
        self,
        wire_address: int,
        count: int,
        status: str,
        elapsed_ms: float,
        message: str,
        exception_code: Optional[int] = None,
    ) -> None:
        for offset in range(count):
            self._append_result(
                ScanResult(
                    address=wire_address + offset,
                    function=self.function,
                    unit_id=self.unit_id,
                    status=status,
                    response_time_ms=elapsed_ms,
                    error_message=message,
                    exception_code=exception_code,
                )
            )
        self.stats.scanned += count
        if status == RESULT_TIMEOUT:
            self.stats.timeouts += count
        else:
            self.stats.errors += count
        self._notify()
