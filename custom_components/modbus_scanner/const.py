"""Constants for the Modbus TCP Address Scanner integration."""
from __future__ import annotations

DOMAIN = "modbus_scanner"
PLATFORMS = ["sensor", "button"]

# --- Config / options keys -------------------------------------------------
CONF_UNIT_ID = "unit_id"
CONF_FUNCTION = "function"
CONF_START_ADDRESS = "start_address"
CONF_END_ADDRESS = "end_address"
CONF_REQUEST_SIZE = "request_size"
CONF_TIMEOUT = "timeout"
CONF_DELAY_MS = "delay_ms"
CONF_ADDRESSING_MODE = "addressing_mode"

DEFAULT_PORT = 502
DEFAULT_UNIT_ID = 1
DEFAULT_TIMEOUT = 3.0
DEFAULT_DELAY_MS = 100
DEFAULT_REQUEST_SIZE = 1
DEFAULT_START_ADDRESS = 0
DEFAULT_END_ADDRESS = 100

# --- Modbus function codes --------------------------------------------------
FUNC_COILS = "coils"                 # FC01 - read only
FUNC_DISCRETE_INPUTS = "discrete_inputs"  # FC02 - read only
FUNC_HOLDING_REGISTERS = "holding_registers"  # FC03 - read only
FUNC_INPUT_REGISTERS = "input_registers"  # FC04 - read only

FUNCTION_CODES = {
    FUNC_COILS: 1,
    FUNC_DISCRETE_INPUTS: 2,
    FUNC_HOLDING_REGISTERS: 3,
    FUNC_INPUT_REGISTERS: 4,
}

# Modbus protocol hard limits per request (registers/bits), see Modbus
# Application Protocol V1.1b3, section 6.1 / 6.3 / 6.4.
MAX_BITS_PER_REQUEST = 2000       # FC01 / FC02
MAX_REGISTERS_PER_REQUEST = 125   # FC03 / FC04

REQUEST_SIZE_LIMITS = {
    FUNC_COILS: MAX_BITS_PER_REQUEST,
    FUNC_DISCRETE_INPUTS: MAX_BITS_PER_REQUEST,
    FUNC_HOLDING_REGISTERS: MAX_REGISTERS_PER_REQUEST,
    FUNC_INPUT_REGISTERS: MAX_REGISTERS_PER_REQUEST,
}

# Allowed request-size presets offered in the UI (register/bit count per
# single Modbus request during the scan).
REQUEST_SIZE_OPTIONS = [1, 2, 4, 8, 16, 32, 64, 100, 125]

# Allowed inter-request delay presets (milliseconds).
DELAY_OPTIONS_MS = [0, 10, 50, 100, 250, 500, 1000]

# --- Addressing modes --------------------------------------------------
ADDR_MODE_ZERO_BASED = "zero_based"
ADDR_MODE_ONE_BASED = "one_based"
ADDR_MODE_RAW = "raw"
ADDR_MODE_4XXXX = "notation_4xxxx"
ADDR_MODE_3XXXX = "notation_3xxxx"

ADDRESSING_MODES = [
    ADDR_MODE_ZERO_BASED,
    ADDR_MODE_ONE_BASED,
    ADDR_MODE_RAW,
    ADDR_MODE_4XXXX,
    ADDR_MODE_3XXXX,
]

# --- Scan status -------------------------------------------------------
STATUS_IDLE = "idle"
STATUS_SCANNING = "scanning"
STATUS_STOPPED = "stopped"
STATUS_COMPLETE = "complete"
STATUS_ERROR = "error"

# --- Result status per address -----------------------------------------
RESULT_OK = "ok"
RESULT_EXCEPTION = "modbus_exception"
RESULT_TIMEOUT = "timeout"
RESULT_CONNECTION_ERROR = "connection_error"
RESULT_INVALID_RESPONSE = "invalid_response"

# --- Signals -------------------------------------------------------------
SIGNAL_SCAN_UPDATE = f"{DOMAIN}_scan_update"

# --- Services --------------------------------------------------------------
SERVICE_START_SCAN = "start_scan"
SERVICE_STOP_SCAN = "stop_scan"
SERVICE_CLEAR_RESULTS = "clear_results"
SERVICE_EXPORT_RESULTS = "export_results"
SERVICE_CREATE_SENSOR = "create_sensor"
SERVICE_AUTO_DETECT = "auto_detect"
SERVICE_SCAN_UNIT_IDS = "scan_unit_ids"

ATTR_ADDRESS = "address"
ATTR_FORMAT = "format"
ATTR_ENTRY_ID = "entry_id"
ATTR_START_UNIT_ID = "start_unit_id"
ATTR_END_UNIT_ID = "end_unit_id"

# Valid individual device addresses per the Modbus serial line specification.
DEFAULT_START_UNIT_ID = 1
DEFAULT_END_UNIT_ID = 247

EXPORT_SUBDIR = "modbus_scanner_exports"
EXPORT_DIR = f"www/{EXPORT_SUBDIR}"
EXPORT_URL_PREFIX = f"/local/{EXPORT_SUBDIR}"

# Auto detect limits, kept intentionally small to avoid flooding the device.
AUTO_DETECT_UNIT_IDS = [1, 2, 10, 247]
AUTO_DETECT_FUNCTIONS = [FUNC_HOLDING_REGISTERS, FUNC_INPUT_REGISTERS]
AUTO_DETECT_PROBE_COUNT = 8  # number of addresses probed per combination
