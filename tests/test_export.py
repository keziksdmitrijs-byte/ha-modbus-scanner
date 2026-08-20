"""Tests for export formatting logic (JSON/CSV), independent of Home Assistant.

We exercise the pure formatting helpers by constructing a minimal stand-in
object exposing the same attributes the real ModbusScannerCoordinator uses,
avoiding a dependency on the full `homeassistant` package for unit tests.
"""
import csv
import io
import json
import sys
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "custom_components" / "modbus_scanner")
)

from const import ADDR_MODE_ZERO_BASED, FUNC_HOLDING_REGISTERS  # noqa: E402
from scanner import ModbusScanner, ScanResult  # noqa: E402


class _FakeCoordinatorExport:
    """Mirrors ModbusScannerCoordinator._to_json/_to_csv without HA deps."""

    def __init__(self, scanner):
        self.scanner = scanner

    def _to_json(self) -> str:
        payload = {
            "ip": self.scanner.host,
            "port": self.scanner.port,
            "unit_id": self.scanner.unit_id,
            "function": self.scanner.function,
            "addressing_mode": self.scanner.addressing_mode,
            "results": [r.as_dict() for r in self.scanner.results],
        }
        return json.dumps(payload, indent=2)

    def _to_csv(self) -> str:
        buffer = io.StringIO()
        fieldnames = [
            "address",
            "function",
            "unit_id",
            "status",
            "raw",
            "value",
            "bit_value",
            "response_time_ms",
            "exception_code",
            "error",
            "timestamp",
        ]
        writer = csv.DictWriter(buffer, fieldnames=fieldnames)
        writer.writeheader()
        for result in self.scanner.results:
            writer.writerow(result.as_dict())
        return buffer.getvalue()


def _scanner_with_results():
    scanner = ModbusScanner(
        host="192.168.1.100",
        port=502,
        unit_id=1,
        function=FUNC_HOLDING_REGISTERS,
        start_address=0,
        end_address=1,
        request_size=1,
        addressing_mode=ADDR_MODE_ZERO_BASED,
        timeout=1.0,
        delay_ms=0,
    )
    scanner.results = [
        ScanResult(
            address=12,
            function=FUNC_HOLDING_REGISTERS,
            unit_id=1,
            status="ok",
            raw_hex="0064",
            value=100,
            response_time_ms=12.3,
        ),
        ScanResult(
            address=13,
            function=FUNC_HOLDING_REGISTERS,
            unit_id=1,
            status="timeout",
            error_message="Timeout",
        ),
    ]
    return scanner


def test_export_json_contains_expected_fields():
    coordinator = _FakeCoordinatorExport(_scanner_with_results())
    payload = json.loads(coordinator._to_json())

    assert payload["ip"] == "192.168.1.100"
    assert payload["port"] == 502
    assert payload["unit_id"] == 1
    assert len(payload["results"]) == 2
    assert payload["results"][0]["address"] == 12
    assert payload["results"][0]["value"] == 100
    assert payload["results"][0]["raw"] == "0064"


def test_export_csv_has_header_and_rows():
    coordinator = _FakeCoordinatorExport(_scanner_with_results())
    csv_text = coordinator._to_csv()
    reader = list(csv.DictReader(io.StringIO(csv_text)))

    assert len(reader) == 2
    assert reader[0]["address"] == "12"
    assert reader[0]["value"] == "100"
    assert reader[1]["status"] == "timeout"
