"""Unit ID (Slave ID) discovery for a known IP address.

Sends one single-register/bit READ request to every Unit ID in a range and
records which ones answer. Like scanner.py, this module has no Home Assistant
imports and never uses a write function code.

It speaks Modbus TCP directly instead of going through pymodbus, because most
Unit IDs are expected NOT to answer. Working with transaction IDs directly
means no automatic retries on silent IDs, and a slow gateway's late reply is
credited to the Unit ID that was actually asked, not to the current one.
"""
from __future__ import annotations

import asyncio
import logging
import struct
import time
from dataclasses import dataclass
from typing import Any, Callable, Optional

try:  # pragma: no cover - import shim so this module works standalone too
    from .const import (
        FUNCTION_CODES,
        RESULT_EXCEPTION,
        RESULT_OK,
        STATUS_COMPLETE,
        STATUS_ERROR,
        STATUS_IDLE,
        STATUS_SCANNING,
        STATUS_STOPPED,
    )
except ImportError:  # pragma: no cover
    from const import (
        FUNCTION_CODES,
        RESULT_EXCEPTION,
        RESULT_OK,
        STATUS_COMPLETE,
        STATUS_ERROR,
        STATUS_IDLE,
        STATUS_SCANNING,
        STATUS_STOPPED,
    )

_LOGGER = logging.getLogger(__name__)

# "Gateway path unavailable" / "Gateway target device failed to respond":
# sent by the gateway itself, so there is no device behind this Unit ID.
GATEWAY_NO_DEVICE_CODES = {0x0A, 0x0B}

CONNECT_ATTEMPTS = 3
CONNECT_RETRY_DELAY = 1.0
# If at least this many IDs were probed and every one answered, the device
# most likely ignores the Unit ID field.
ALL_ANSWER_MIN_IDS = 10


@dataclass
class UnitIdResult:
    """A Unit ID that answered."""

    unit_id: int
    status: str  # RESULT_OK or RESULT_EXCEPTION
    response_time_ms: float
    exception_code: Optional[int] = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "unit_id": self.unit_id,
            "status": self.status,
            "response_time_ms": self.response_time_ms,
            "exception_code": self.exception_code,
        }


def format_unit_ids(unit_ids: list[int]) -> str:
    """Format IDs compactly: [1, 2, 3, 17] -> "1-3, 17"."""
    ranges: list[list[int]] = []
    for unit_id in sorted(unit_ids):
        if ranges and unit_id == ranges[-1][1] + 1:
            ranges[-1][1] = unit_id
        else:
            ranges.append([unit_id, unit_id])
    return ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in ranges)


class UnitIdScanner:
    """Sequentially asks every Unit ID in a range for one value."""

    def __init__(
        self,
        host: str,
        port: int,
        function: str,
        wire_address: int,
        timeout: float,
        delay_ms: int,
    ) -> None:
        self.host = host
        self.port = port
        self.function = function
        self.wire_address = wire_address
        self.timeout = timeout
        self.delay_ms = delay_ms

        self.status: str = STATUS_IDLE
        self.error: Optional[str] = None
        self.current_unit_id: Optional[int] = None
        self.scanned = 0
        self.total = 0
        self._found: dict[int, UnitIdResult] = {}
        self._stop_requested = False
        self._update_callback: Optional[Callable[[], None]] = None

        self._writer: Optional[asyncio.StreamWriter] = None
        self._read_task: Optional[asyncio.Task] = None
        self._transaction_id = 0
        # transaction id -> (unit id, time sent, answered/closed event)
        self._pending: dict[int, tuple[int, float, asyncio.Event]] = {}

    # -- state -----------------------------------------------------------
    def set_update_callback(self, callback: Optional[Callable[[], None]]) -> None:
        self._update_callback = callback

    def _notify(self) -> None:
        if self._update_callback is not None:
            self._update_callback()

    @property
    def found(self) -> list[UnitIdResult]:
        return [self._found[unit_id] for unit_id in sorted(self._found)]

    @property
    def progress_percent(self) -> float:
        return round(self.scanned / self.total * 100, 1) if self.total else 0.0

    @property
    def unit_id_ignored(self) -> bool:
        """True if every probed ID answered, i.e. any Unit ID works."""
        return (
            self.scanned >= ALL_ANSWER_MIN_IDS and len(self._found) == self.scanned
        )

    def request_stop(self) -> None:
        self._stop_requested = True

    def clear(self) -> None:
        self._found = {}
        self.scanned = 0
        self.total = 0
        self.error = None
        self.current_unit_id = None
        self.status = STATUS_IDLE
        self._notify()

    # -- scanning --------------------------------------------------------
    async def run(self, start: int, end: int) -> None:
        if not 0 <= start <= end <= 255:
            raise ValueError("Unit ID range must satisfy 0 <= start <= end <= 255")
        self.clear()
        self._stop_requested = False
        self._pending = {}
        self.total = end - start + 1
        self.status = STATUS_SCANNING
        self._notify()

        try:
            for unit_id in range(start, end + 1):
                if self._stop_requested:
                    break
                self.current_unit_id = unit_id
                self._notify()
                await self._probe(unit_id)
                self.scanned += 1
                self._notify()
                if self.delay_ms > 0:
                    await asyncio.sleep(self.delay_ms / 1000)
            if self._pending and self._connected and not self._stop_requested:
                # Give a slow gateway one last chance to deliver late replies.
                await asyncio.sleep(self.timeout)
            self.status = STATUS_STOPPED if self._stop_requested else STATUS_COMPLETE
        except OSError as err:
            self.status = STATUS_ERROR
            self.error = str(err) or type(err).__name__
            _LOGGER.debug("Unit ID scan aborted: %s", self.error)
        except asyncio.CancelledError:
            self.status = STATUS_STOPPED
            raise
        finally:
            self._disconnect()
            self.current_unit_id = None
            self._notify()

    async def _probe(self, unit_id: int) -> None:
        if not self._connected:
            await self._connect()
        self._transaction_id += 1
        tid = self._transaction_id & 0xFFFF
        done = asyncio.Event()
        self._pending[tid] = (unit_id, time.monotonic(), done)
        request = struct.pack(
            ">HHHBBHH",
            tid,
            0,
            6,
            unit_id,
            FUNCTION_CODES[self.function],
            self.wire_address,
            1,
        )
        try:
            self._writer.write(request)
            await asyncio.wait_for(self._writer.drain(), self.timeout)
            await asyncio.wait_for(done.wait(), self.timeout)
        except asyncio.TimeoutError:
            _LOGGER.debug("Unit ID %s: no response", unit_id)
        except OSError as err:
            # Some devices drop the connection on a foreign Unit ID. Treat it
            # as "no answer" and reconnect for the next one.
            _LOGGER.debug("Unit ID %s: connection lost: %s", unit_id, err)
            self._disconnect()

    # -- connection --------------------------------------------------------
    @property
    def _connected(self) -> bool:
        return self._read_task is not None and not self._read_task.done()

    async def _connect(self) -> None:
        self._disconnect()
        for attempt in range(1, CONNECT_ATTEMPTS + 1):
            try:
                reader, self._writer = await asyncio.wait_for(
                    asyncio.open_connection(self.host, self.port), self.timeout
                )
            except (OSError, asyncio.TimeoutError) as err:
                if attempt == CONNECT_ATTEMPTS or self._stop_requested:
                    raise ConnectionError(
                        f"Cannot connect to {self.host}:{self.port}: "
                        f"{str(err) or 'timeout'}"
                    ) from err
                await asyncio.sleep(CONNECT_RETRY_DELAY)
            else:
                self._read_task = asyncio.create_task(self._read_loop(reader))
                return

    def _disconnect(self) -> None:
        if self._read_task is not None:
            self._read_task.cancel()
            self._read_task = None
        if self._writer is not None:
            self._writer.close()
            self._writer = None
        self._pending = {}

    async def _read_loop(self, reader: asyncio.StreamReader) -> None:
        try:
            while True:
                tid, protocol, length, _unit = struct.unpack(
                    ">HHHB", await reader.readexactly(7)
                )
                if protocol != 0 or not 3 <= length <= 254:
                    _LOGGER.debug("Not a Modbus TCP reply, dropping connection")
                    return
                self._handle_reply(tid, await reader.readexactly(length - 1))
        except (OSError, asyncio.IncompleteReadError) as err:
            _LOGGER.debug("Connection closed by device: %s", err)
        finally:
            # Wake up a waiting probe: no answer can arrive any more.
            for _unit_id, _sent, done in self._pending.values():
                done.set()

    def _handle_reply(self, tid: int, pdu: bytes) -> None:
        pending = self._pending.get(tid)
        code = FUNCTION_CODES[self.function]
        if pending is None or pdu[0] & 0x7F != code:
            return
        del self._pending[tid]
        unit_id, sent, done = pending
        done.set()

        exception_code = pdu[1] if pdu[0] & 0x80 else None
        if exception_code in GATEWAY_NO_DEVICE_CODES:
            _LOGGER.debug("Unit ID %s: gateway reports no device", unit_id)
            return
        self._found[unit_id] = UnitIdResult(
            unit_id=unit_id,
            status=RESULT_OK if exception_code is None else RESULT_EXCEPTION,
            response_time_ms=round((time.monotonic() - sent) * 1000, 2),
            exception_code=exception_code,
        )
        _LOGGER.debug("Unit ID %s answered (exception=%s)", unit_id, exception_code)
        self._notify()
