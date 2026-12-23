"""Tests for UnitIdScanner against a real local TCP server."""
import asyncio
import struct
import sys
from pathlib import Path

import pytest

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "custom_components" / "modbus_scanner")
)

import unit_scanner  # noqa: E402
from const import (  # noqa: E402
    FUNC_HOLDING_REGISTERS,
    RESULT_EXCEPTION,
    RESULT_OK,
    STATUS_COMPLETE,
    STATUS_ERROR,
    STATUS_STOPPED,
)
from unit_scanner import UnitIdScanner, format_unit_ids  # noqa: E402

DATA = bytes([3, 2, 0, 100])


def _exception(code):
    return bytes([0x83, code])


def _scan(behavior, start=1, end=10, timeout=0.05, on_update=None):
    """behavior(unit) -> pdu | (delay, pdu) | None (silent) | "close"."""
    requests = []

    async def handle(reader, writer):
        async def reply(tid, unit, delay, pdu):
            await asyncio.sleep(delay)
            writer.write(struct.pack(">HHHB", tid, 0, len(pdu) + 1, unit) + pdu)

        tasks = []
        try:
            while True:
                tid, _p, _l, unit, func, addr, count = struct.unpack(
                    ">HHHBBHH", await reader.readexactly(12)
                )
                requests.append((unit, func, addr, count))
                action = behavior(unit)
                if action == "close":
                    break
                if action is not None:
                    delay, pdu = action if isinstance(action, tuple) else (0, action)
                    tasks.append(asyncio.create_task(reply(tid, unit, delay, pdu)))
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()

    async def main():
        server = await asyncio.start_server(handle, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        scanner = UnitIdScanner(
            "127.0.0.1", port, FUNC_HOLDING_REGISTERS, 5, timeout, 0
        )
        if on_update:
            scanner.set_update_callback(lambda: on_update(scanner))
        await scanner.run(start, end)
        server.close()
        return scanner

    return asyncio.run(main()), requests


def _ids(scanner):
    return [r.unit_id for r in scanner.found]


def test_finds_only_answering_unit():
    scanner, requests = _scan(lambda u: DATA if u == 7 else None)
    assert scanner.status == STATUS_COMPLETE
    assert _ids(scanner) == [7]
    assert scanner.found[0].status == RESULT_OK
    assert scanner.progress_percent == 100
    # exactly one read-only request per ID, no retries
    assert requests == [(u, 3, 5, 1) for u in range(1, 11)]


def test_device_exception_means_found_gateway_exception_does_not():
    replies = {2: _exception(2), 3: _exception(0x0A), 4: _exception(0x0B)}
    scanner, _ = _scan(replies.get)
    assert _ids(scanner) == [2]
    assert scanner.found[0].status == RESULT_EXCEPTION
    assert scanner.found[0].exception_code == 2


def test_late_reply_is_credited_to_the_right_unit():
    # Unit 3 answers while unit 4 or 5 is being probed; unit 10 answers after
    # the last probe has already timed out.
    scanner, _ = _scan(lambda u: (0.08, DATA) if u in (3, 10) else None)
    assert _ids(scanner) == [3, 10]


def test_reconnects_when_device_drops_connection():
    scanner, _ = _scan(lambda u: DATA if u == 6 else "close")
    assert scanner.status == STATUS_COMPLETE
    assert _ids(scanner) == [6]


def test_all_answer_flags_ignored_unit_id():
    scanner, _ = _scan(lambda u: DATA)
    assert scanner.unit_id_ignored
    scanner, _ = _scan(lambda u: DATA if u != 5 else None)
    assert not scanner.unit_id_ignored


def test_stop():
    def on_update(scanner):
        if scanner.scanned == 3:
            scanner.request_stop()

    scanner, requests = _scan(lambda u: DATA, on_update=on_update)
    assert scanner.status == STATUS_STOPPED
    assert len(requests) == 3


def test_connection_refused_reports_error(monkeypatch):
    monkeypatch.setattr(unit_scanner, "CONNECT_RETRY_DELAY", 0)

    async def main():
        server = await asyncio.start_server(lambda r, w: None, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        server.close()
        await server.wait_closed()
        scanner = UnitIdScanner("127.0.0.1", port, FUNC_HOLDING_REGISTERS, 0, 1, 0)
        await scanner.run(1, 247)
        return scanner

    scanner = asyncio.run(main())
    assert scanner.status == STATUS_ERROR
    assert "Cannot connect" in scanner.error


def test_invalid_range():
    scanner = UnitIdScanner("127.0.0.1", 1, FUNC_HOLDING_REGISTERS, 0, 1, 0)
    with pytest.raises(ValueError):
        asyncio.run(scanner.run(10, 5))


def test_format_unit_ids():
    assert format_unit_ids([17, 1, 2, 3]) == "1-3, 17"
    assert format_unit_ids([]) == ""
