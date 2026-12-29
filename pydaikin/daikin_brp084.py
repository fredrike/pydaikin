"""Pydaikin appliance, represent a Daikin BRP device with firmware 2.8.0."""

# pylint: disable=too-many-lines

import asyncio
from dataclasses import dataclass, field
import json
import logging
import re
from typing import Any, Callable, Dict, List, Optional

from aiohttp import ClientConnectionError, ClientSession
from tenacity import (
    before_sleep_log,
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_chain,
    wait_fixed,
)

from .daikin_base import Appliance
from .exceptions import DaikinException

_LOGGER = logging.getLogger(__name__)


@dataclass
class DaikinAttribute:
    """Represent a Daikin attribute for firmware 2.8.0."""

    name: str
    value: Any
    path: List[str]
    to: str

    def format(self) -> Dict:
        """Format the attribute for the API request."""
        return {"pn": self.name, "pv": self.value}


@dataclass
class DaikinRequest:
    """Represent a Daikin request for firmware 2.8.0."""

    attributes: List[DaikinAttribute] = field(default_factory=list)

    def serialize(self, payload=None) -> Dict:
        """Serialize the request to JSON payload."""
        if payload is None:
            payload = {'requests': []}

        def get_existing_index(name: str, children: List[Dict]) -> int:
            for index, child in enumerate(children):
                if child.get("pn") == name:
                    return index
            return -1

        def get_existing_to(to: str, requests: List[Dict]) -> Optional[Dict]:
            for request in requests:
                this_to = request.get("to")
                if this_to == to:
                    return request
            return None

        for attribute in self.attributes:
            to = get_existing_to(attribute.to, payload['requests'])
            if to is None:
                payload['requests'].append(
                    {'op': 3, 'pc': {"pn": "dgc_status", "pch": []}, "to": attribute.to}
                )
                to = payload['requests'][-1]
            entry = to['pc']['pch']
            for pn in attribute.path:
                index = get_existing_index(pn, entry)
                if index == -1:
                    entry.append({"pn": pn, "pch": []})
                entry = entry[-1]['pch']
            entry.append(attribute.format())
        return payload


# pylint: disable=abstract-method,too-many-public-methods
class DaikinBRP084(Appliance):
    """Daikin class for BRP devices with firmware 2.8.0."""

    # Centralized API paths for easier maintenance and better organization
    E_1002_PATH = [
        "/dsiot/edge/adr_0100.dgc_status",
        "dgc_status",
        "e_1002",
    ]
    E_1002_E_3001_PATH = E_1002_PATH + ["e_3001"]
    E_1002_E_3003_PATH = E_1002_PATH + ["e_3003"]
    E_1003_PATH = [
        "/dsiot/edge/adr_0200.dgc_status",
        "dgc_status",
        "e_1003",
    ]
    ADP_I_PATH = ["/dsiot/edge.adp_i", "adp_i"]

    API_PATHS = {
        # Basic paths
        "power": E_1002_PATH + ["e_A002", "p_01"],
        "mode": E_1002_PATH + ["e_3001", "p_01"],
        "indoor_temp": E_1002_PATH + ["e_A00B", "p_01"],
        "indoor_temp_fine": E_1002_PATH + ["e_A00B", "p_05"],
        "indoor_humidity": E_1002_PATH + ["e_A00B", "p_02"],
        "outdoor_temp": [
            "/dsiot/edge/adr_0200.dgc_status",
            "dgc_status",
            "e_1003",
            "e_A00D",
            "p_01",
        ],
        "mac_address": ADP_I_PATH + ["mac"],
        # Adapter info / capability flags
        "firmware_ver": ADP_I_PATH + ["ver"],
        "api_ver": ADP_I_PATH + ["api_ver"],
        # Comfort airflow (e_3003/p_1D): 00=off, 01=on
        "comfort": E_1002_E_3003_PATH + ["p_1D"],
        # Econo (e_3003/p_24): 00=off, 01=on. Verified live read+write.
        "econo": E_1002_E_3003_PATH + ["p_24"],
        # Outdoor unit quiet (outdoor e_3002/p_3D): 00=off, 01=on.
        "outdoor_quiet": E_1003_PATH + ["e_3002", "p_3D"],
        # Powerful (outdoor e_3002/p_44): 00=off, 01=on. Verified live
        # read+write; the unit also auto-cancels after ~20 min.
        "powerful": E_1003_PATH + ["e_3002", "p_44"],
        # Streamer (indoor e_3003/p_20): 00=off, 01=on. Reported on JP
        # firmware 3.x; the classic BRP084 stub previously said unsupported.
        "streamer": E_1002_E_3003_PATH + ["p_20"],
        # Heat Plus (indoor e_3003/p_1C): 00=off, 01=on. Only present on
        # models with the leaf (e.g. JP 8F81); absent on B381 units.
        "heat_plus": E_1002_E_3003_PATH + ["p_1C"],
        # Laundry (indoor e_3003/p_25): 00=off, 01=on. 8F81 only.
        "laundry": E_1002_E_3003_PATH + ["p_25"],
        "dry_comfort_offset": E_1002_E_3001_PATH + ["p_34"],
        # Outdoor unit compressor state (e_2006): p_01 is a run flag, p_04 the
        # operating frequency in Hz as a little-endian uint16. Found by sweeping
        # the setpoint on an FTXM71 (adapter firmware 3.12.3) and watching which
        # nodes tracked the compressor; not every model exposes e_2006.
        "compressor_running": E_1003_PATH + ["e_2006", "p_01"],
        "compressor_frequency": E_1003_PATH + ["e_2006", "p_04"],
        # Outdoor unit sensors (read-only)
        "compressor_temp": E_1003_PATH + ["e_A005", "p_01"],
        "discharge_temp": E_1003_PATH + ["e_A005", "p_02"],
        "indoor_model": E_1002_PATH + ["e_A001", "p_01"],
        "outdoor_model": E_1003_PATH + ["e_A001", "p_01"],
        # Mode-specific paths for temperature settings
        "temp_settings": {
            "cool": E_1002_E_3001_PATH + ["p_02"],
            "hot": E_1002_E_3001_PATH + ["p_03"],
            "auto": E_1002_E_3001_PATH + ["p_1D"],
        },
        # Fan settings organized by mode
        "fan_settings": {
            "auto": E_1002_E_3001_PATH + ["p_26"],
            "cool": E_1002_E_3001_PATH + ["p_09"],
            "hot": E_1002_E_3001_PATH + ["p_0A"],
            "fan": E_1002_E_3001_PATH + ["p_28"],
        },
        # Swing settings organized by mode
        "swing_settings": {
            "auto": {
                "vertical": E_1002_E_3001_PATH + ["p_20"],
                "horizontal": E_1002_E_3001_PATH + ["p_21"],
            },
            "cool": {
                "vertical": E_1002_E_3001_PATH + ["p_05"],
                "horizontal": E_1002_E_3001_PATH + ["p_06"],
            },
            "hot": {
                "vertical": E_1002_E_3001_PATH + ["p_07"],
                "horizontal": E_1002_E_3001_PATH + ["p_08"],
            },
            "fan": {
                "vertical": E_1002_E_3001_PATH + ["p_24"],
                "horizontal": E_1002_E_3001_PATH + ["p_25"],
            },
            "dry": {
                "vertical": E_1002_E_3001_PATH + ["p_22"],
                "horizontal": E_1002_E_3001_PATH + ["p_23"],
            },
        },
        # Per-mode humidity settings (value/flag leaf pair in e_3001).
        # The flag selects the setting: 00/05=off, 01=percentage held in
        # the value leaf (count x md.st), 02=auto, 03=autoHigh, 04=autoLow,
        # 06=continuous. Only modes whose leaf pair the adapter reports
        # take a humidity setting (JP 8F81: cool + dry; B381: none).
        "humidity_settings": {
            "auto": {
                "value": E_1002_E_3001_PATH + ["p_2E"],
                "flag": E_1002_E_3001_PATH + ["p_2F"],
            },
            "cool": {
                "value": E_1002_E_3001_PATH + ["p_0B"],
                "flag": E_1002_E_3001_PATH + ["p_0C"],
            },
            "hot": {
                "value": E_1002_E_3001_PATH + ["p_2C"],
                "flag": E_1002_E_3001_PATH + ["p_2D"],
            },
            "dry": {
                "value": E_1002_E_3001_PATH + ["p_30"],
                "flag": E_1002_E_3001_PATH + ["p_31"],
            },
        },
        # Energy data
        "energy": {
            "today_runtime": [
                "/dsiot/edge/adr_0100.i_power.week_power",
                "week_power",
                "today_runtime",
            ],
            "weekly_data": [
                "/dsiot/edge/adr_0100.i_power.week_power",
                "week_power",
                "datas",
            ],
        },
    }

    # Discrete vertical vane states. Only byte-0 has physical effect on this
    # firmware (verified live): 'off'=neutral, 'swing'=oscillate, 'down'=floor.
    # There is no continuous angle and no distinct "up" preset over wifi -
    # byte-1 is accepted but inert, so 00800000 ("up") is NOT included.
    VERTICAL_VANE_MAP = {
        '00000000': 'off',
        '17000000': 'down',
        '0F000000': 'swing',
    }
    REVERSE_VERTICAL_VANE_MAP = {v: k for k, v in VERTICAL_VANE_MAP.items()}

    # Mapping between the values from firmware 2.8.0 to traditional API values
    MODE_MAP = {
        '0300': 'auto',
        '0200': 'cool',
        '0100': 'hot',
        '0000': 'fan',
        '0500': 'dry',
    }

    FAN_MODE_MAP = {
        '0A00': 'auto',
        '0B00': 'quiet',
        '0300': '1',
        '0400': '2',
        '0500': '3',
        '0600': '4',
        '0700': '5',
    }

    TRANSLATIONS: dict[str, dict[str, str]] = {
        'mode': MODE_MAP
        | {
            '00': 'off',
            '01': 'on',
        },
        'f_rate': FAN_MODE_MAP,
        'f_dir': {
            'off': 'off',
            'vertical': 'vertical',
            'horizontal': 'horizontal',
            'both': '3d',
        },
        'en_hol': {
            '0': 'off',
            '1': 'on',
        },
        'comfort': {
            '00': 'off',
            '01': 'on',
        },
        'econo': {
            '00': 'off',
            '01': 'on',
        },
        'outdoor_quiet': {
            '00': 'off',
            '01': 'on',
        },
        'powerful': {
            '00': 'off',
            '01': 'on',
        },
        'streamer': {
            '00': 'off',
            '01': 'on',
        },
        'heat_plus': {
            '00': 'off',
            '01': 'on',
        },
        'laundry': {
            '00': 'off',
            '01': 'on',
        },
    }

    # The values for turning swing axis on/off
    TURN_OFF_SWING_AXIS = "000000"
    TURN_ON_SWING_AXIS = "0F0000"

    REVERSE_MODE_MAP = {v: k for k, v in MODE_MAP.items()}
    REVERSE_FAN_MODE_MAP = {v: k for k, v in FAN_MODE_MAP.items()}

    # On/off feature toggles handled together (share mutual-exclusion rules).
    # streamer/heat_plus/laundry take no part in the Powerful/trio exclusion.
    POWER_TOGGLES = (
        'comfort',
        'econo',
        'outdoor_quiet',
        'powerful',
        'streamer',
        'heat_plus',
        'laundry',
    )

    VALUES_TRANSLATION = {}
    VALUES_SUMMARY = []
    # BRP084 polls all status via its own update_status (JSON multireq), so no
    # individual HTTP resources are fetched.
    INFO_RESOURCES = []

    def get_path(self, *keys) -> list[str]:
        """Get API path from the nested dictionary structure.

        Args:
            *keys: Variable length list of keys to navigate the API_PATHS dictionary.
                  For example: "temp_settings", "cool" would return the path for
                  cool mode temperature.

        Returns:
            List of path components to use with find_value_by_pn.

        Raises:
            DaikinException: If the path is not found in the API_PATHS dictionary or
                the resolved value is not a list.
        """
        current = self.API_PATHS
        for key in keys:
            if key not in current:
                raise DaikinException(
                    f"Path key {key} not found in path: {'/'.join(map(str, keys))}"
                )
            current = current[key]
        if isinstance(current, list):
            return current
        raise DaikinException(f"Resolved path is not a list: {current}")

    def __init__(self, device_id, session: Optional[ClientSession] = None) -> None:
        """Initialize the Daikin appliance for firmware 2.8.0."""
        super().__init__(device_id, session)
        self.url = f"{self.base_url}/dsiot/multireq"
        self._last_mode: Optional[str] = None
        self._set_lock = asyncio.Lock()
        self._mode_settings: Dict[tuple, Optional[str]] = {}
        # Modes whose humidity leaf pair the adapter has reported, and the
        # percentage step (md.st) of each mode's value leaf.
        self._humidity_modes: set = set()
        self._humidity_steps: Dict[str, int] = {}

    @staticmethod
    def hex_to_temp(value: str, divisor=2) -> float:
        """Convert hexadecimal temperature to float."""
        return int(value[:2], 16) / divisor

    @staticmethod
    def decode_step(step: str) -> float:
        """Decode a dgc_status ``md.st`` step byte.

        The low nibble counts and the high nibble is a power-of-ten
        exponent (wrapping past 8), e.g. st=5 -> 5, st=245 -> 0.5.
        """
        try:
            byte = int(step)
        except (TypeError, ValueError):
            return 1
        if not 0 <= byte <= 255:
            return 1
        exponent = byte >> 4
        return (byte & 0x0F) * 10 ** (exponent if exponent < 8 else exponent - 16) or 1

    @staticmethod
    def encode_humidity_percent(percent: float, step: float) -> str:
        """Encode a humidity percentage as the value leaf's count hex."""
        count = int(round(float(percent) / step)) if step else 0
        return format(count & 0xFF, "02X")

    def _parse_humidity(self, response: dict, mode: Optional[str]) -> Optional[float]:
        """Decode the mode's humidity percentage, or None.

        Only flag 01 (percentage) has a numeric value; off and the named
        settings (auto/autoHigh/autoLow/continuous) report no target.
        Records the mode and its md.st step so writes can be encoded.
        """
        if mode not in self.API_PATHS["humidity_settings"]:
            return None
        flag = self._safe_extract(
            response, *self.get_path("humidity_settings", mode, "flag")
        )
        if flag is None:
            return None
        self._humidity_modes.add(mode)
        path = self.get_path("humidity_settings", mode, "value")
        raw = self._safe_extract(response, *path)
        md_st = self._find_md_st(response, path)
        if md_st:
            # Write acknowledgements carry no md; keep the step learned
            # from the last full read instead of resetting it to 1.
            self._humidity_steps[mode] = self.decode_step(md_st)
        step = self._humidity_steps.get(mode, 1)
        if flag != "01" or raw is None:
            return None
        try:
            return int(raw[:2], 16) * step
        except (TypeError, ValueError):
            return None

    @classmethod
    def _find_md_st(cls, response: dict, path) -> str:
        """Read md.st of the leaf addressed by a full API path."""
        entries = [
            entry.get("pc")
            for entry in response.get("responses", [])
            if entry.get("fr") == path[0] and "pc" in entry
        ]
        if not entries:
            return ""
        return cls._walk_md_st(entries, path[1:])

    @classmethod
    def _walk_md_st(cls, nodes, path) -> str:
        if not path:
            return ""
        for node in nodes:
            if isinstance(node, dict) and node.get("pn") == path[0]:
                if len(path) == 1:
                    return str(node.get("md", {}).get("st", ""))
                return cls._walk_md_st(node.get("pch") or [], path[1:])
        return ""

    @staticmethod
    def temp_to_hex(temperature: float, divisor=2) -> str:
        """Convert temperature to hexadecimal."""
        return format(int(temperature * divisor), '02x')

    @staticmethod
    def hex_to_int(value: str) -> int:
        """Convert hexadecimal string to integer."""
        return int(value, 16)

    @staticmethod
    def hex_le_to_int(value: str, signed: bool = False) -> int:
        """Convert a little-endian hex string (byte pairs) to an integer.

        Multi-byte dgc_status values (e.g. outdoor temperature ``0D00`` or
        compressor temperature ``8C0000``) are little-endian. Reading only the
        first byte breaks for values that spill into the second byte or that are
        negative (two's complement), e.g. a sub-zero outdoor temperature.
        """
        raw = bytes.fromhex(value)
        return int.from_bytes(raw, byteorder='little', signed=signed)

    @classmethod
    def hex_le_to_temp(cls, value: str, divisor=2) -> float:
        """Convert a little-endian signed hex temperature to degrees Celsius."""
        return cls.hex_le_to_int(value, signed=True) / divisor

    @staticmethod
    def hex_to_dry_comfort_offset(value: str) -> float:
        """Convert a signed one-byte dry comfort offset to degrees Celsius."""
        raw = bytes.fromhex(value[:2])
        return int.from_bytes(raw, byteorder="big", signed=True) / 2

    @staticmethod
    def dry_comfort_offset_to_hex(offset: float) -> str:
        """Convert a dry comfort offset in degrees Celsius to signed hex."""
        value = float(offset)
        doubled = value * 2
        if value < -3.0 or value > 0.0 or abs(doubled - round(doubled)) > 1e-9:
            raise ValueError("Dry comfort offset must be -3.0..0.0 in 0.5 steps")
        return (
            int(round(doubled)).to_bytes(1, byteorder="big", signed=True).hex().upper()
        )

    @staticmethod
    def hex_to_ascii(value: str) -> str:
        """Decode a hex-encoded ASCII string (model/serial), trimming padding."""
        try:
            return bytes.fromhex(value).decode('ascii').strip()
        except (TypeError, ValueError, UnicodeDecodeError):
            return value

    @staticmethod
    def find_value_by_pn(data: dict, fr: str, *keys):
        """Find values in nested response data.

        Tolerates malformed entries: some firmwares (e.g. 3.15.0-g4) return
        ``pc`` nodes without a ``pn`` (or without a ``pch`` container), which
        must be skipped instead of raising ``KeyError``.
        """
        data = [x["pc"] for x in data["responses"] if x.get("fr") == fr and "pc" in x]

        while keys:
            current_key = keys[0]
            keys = keys[1:]
            found = False
            for pcs in data:
                if pcs.get("pn") == current_key:
                    if not keys:
                        return pcs["pv"]
                    data = pcs.get("pch") or []
                    found = True
                    break
            if not found:
                raise DaikinException(f"Key {current_key} not found")
        return None

    def get_swing_state(
        self, data: dict, default: Optional[str] = None, *, mode: Optional[str] = None
    ) -> str:
        """Get swing state, preserving missing axes and accepting a write's mode."""
        if mode is None:
            mode = self.values.get("mode", invalidate=False)
        if (
            mode is not None
            and mode != 'off'
            and mode in self.API_PATHS["swing_settings"]
        ):
            vertical_raw = self._safe_extract(
                data, *self.get_path("swing_settings", mode, "vertical")
            )
            horizontal_raw = self._safe_extract(
                data, *self.get_path("swing_settings", mode, "horizontal")
            )
            if default is None and (vertical_raw is None or horizontal_raw is None):
                return "off"
            vertical = (
                "F" in vertical_raw
                if vertical_raw is not None
                else default in ("vertical", "both", "3d")
            )
            horizontal = (
                "F" in horizontal_raw
                if horizontal_raw is not None
                else default in ("horizontal", "both", "3d")
            )
            if horizontal and vertical:
                return "both"
            if horizontal:
                return "horizontal"
            if vertical:
                return "vertical"

        return 'off'  # Default return value

    def _safe_extract(self, response: dict, *keys) -> Optional[str]:
        """Extract a value from the response, returning None if not found."""
        try:
            return self.find_value_by_pn(response, *keys)
        except DaikinException:
            return None

    def _safe_hex_temp(
        self,
        response: dict,
        path_key: str,
        divisor: int = 2,
        decoder: Optional[Callable[[str, int], float]] = None,
    ) -> str:
        """Extract a temperature value, returning '--' if missing or null.

        Decodes as a little-endian signed value so sub-zero outdoor readings
        (two's complement, e.g. a negative outdoor temperature) are handled
        correctly rather than being read from the first byte only.

        Args:
            response: The decoded ``/dsiot/multireq`` response.
            path_key: Key into ``API_PATHS`` naming the datapoint to read.
            divisor: Divisor applied to the decoded value.
            decoder: Conversion to apply, defaulting to ``hex_le_to_temp``.
                Sensors reporting a single unsigned byte pass ``hex_to_temp``.
        """
        decode = self.hex_le_to_temp if decoder is None else decoder
        try:
            raw = self.find_value_by_pn(response, *self.get_path(path_key))
            if raw is not None:
                return str(decode(raw, divisor))
        except DaikinException:
            pass
        return "--"

    @staticmethod
    def _find_leaf(response: dict, path: List[str]) -> dict:
        """Return the node addressed by a full API path, or an empty dict."""
        nodes = [
            entry.get("pc")
            for entry in response.get("responses", [])
            if entry.get("fr") == path[0]
        ]
        node: dict = {}
        for key in path[1:]:
            node = next(
                (n for n in nodes if isinstance(n, dict) and n.get("pn") == key), {}
            )
            nodes = node.get("pch") or []
        return node

    @staticmethod
    def _is_hex_word(value) -> bool:
        """Return True for a two-byte hex string such as ``3B00``."""
        return isinstance(value, str) and bool(re.fullmatch("[0-9A-Fa-f]{4}", value))

    def _indoor_temp(self, response: dict) -> str:
        """Return the indoor temperature, in half degrees where reported.

        e_A00B/p_01 is the whole degree. In the captures seen so far it is
        e_A00B/p_05 (two bytes, 0.5 °C steps) rounded down. p_05 is used if it
        agrees with p_01 or if p_01 is null; anything else keeps p_01. A p_05
        outside the range the device reports for it (md.mi to md.mx) is ignored.
        """
        whole = self._safe_hex_temp(
            response, "indoor_temp", divisor=1, decoder=self.hex_to_temp
        )
        leaf = self._find_leaf(response, self.get_path("indoor_temp_fine"))
        raw = leaf.get("pv")
        if not self._is_hex_word(raw):
            return whole
        fine = self.hex_le_to_temp(raw)
        limits = leaf.get("md")
        if isinstance(limits, dict):
            low, high = limits.get("mi"), limits.get("mx")
            if self._is_hex_word(low) and fine < self.hex_le_to_temp(low):
                return whole
            if self._is_hex_word(high) and fine > self.hex_le_to_temp(high):
                return whole
        if whole == "--" or 0 <= fine - float(whole) < 1:
            return str(fine)
        return whole

    async def init(self):
        """Initialize the device and fetch initial state."""
        # Only update if values haven't been populated yet (e.g., by factory detection)
        if not self.values:
            await self.update_status()

    async def update_status(self, resources=None):
        """Update device status."""
        payload = {
            "requests": [
                {"op": 2, "to": "/dsiot/edge/adr_0100.dgc_status?filter=pv,pt,md"},
                {"op": 2, "to": "/dsiot/edge/adr_0200.dgc_status?filter=pv,pt,md"},
                {
                    "op": 2,
                    "to": "/dsiot/edge/adr_0100.i_power.week_power?filter=pv,pt,md",
                },
                {"op": 2, "to": "/dsiot/edge.adp_i"},
            ]
        }

        try:
            response = await self._read_status(payload)

            if not response or 'responses' not in response:
                raise DaikinException("Invalid response from device")
        except Exception as e:
            _LOGGER.info("Error communicating with device: %s", e)
            raise DaikinException(f"Failed to communicate with device: {e}") from e

        # Extract basic info
        try:
            # Get MAC address and firmware version
            mac = self.find_value_by_pn(response, *self.get_path("mac_address"))
            self.values['mac'] = mac
            self.values['ver'] = self._safe_extract(
                response, *self.get_path("firmware_ver")
            )

            # Get power state
            is_off = self.find_value_by_pn(response, *self.get_path("power")) == "00"

            # Get mode
            mode_value = self.find_value_by_pn(response, *self.get_path("mode"))

            self._last_mode = self.MODE_MAP[mode_value]
            self.values['pow'] = "0" if is_off else "1"
            self.values["mode"] = "off" if is_off else self._last_mode

            # Get temperatures. Outdoor temp is decoded as a little-endian
            # signed value (see _safe_hex_temp) to handle sub-zero readings, and
            # guarded so a missing/null sensor yields '--' rather than crashing.
            self.values['otemp'] = self._safe_hex_temp(response, "outdoor_temp")

            self.values["htemp"] = self._indoor_temp(response)

            # Get humidity
            try:
                self.values['hhum'] = str(
                    self.hex_to_int(
                        self.find_value_by_pn(
                            response, *self.get_path("indoor_humidity")
                        )
                    )
                )
            except DaikinException:
                self.values['hhum'] = "--"

            settings = self._parse_mode_settings(response, self.values["mode"])
            for key, default in (("stemp", "--"), ("f_rate", "auto"), ("f_dir", "off")):
                self.values[key] = settings.get(key, default)
            if "shum" in settings:
                self.values["shum"] = settings["shum"]

            # Optional feature toggles, vane position, capability flags and
            # outdoor sensors (each guarded - not all firmware exposes them).
            self._extract_optional_readings(response)

            # Get energy data
            try:
                self.values['today_runtime'] = self.find_value_by_pn(
                    response, *self.get_path("energy", "today_runtime")
                )

                energy_data = self.find_value_by_pn(
                    response, *self.get_path("energy", "weekly_data")
                )
                if isinstance(energy_data, list) and len(energy_data) > 0:
                    self.values['datas'] = '/'.join(map(str, energy_data))

            except DaikinException:
                pass

        except DaikinException as e:
            _LOGGER.error("Error extracting values: %s", e)
            raise

        self._cache_mode_settings(response)
        self._register_energy_consumption_history()

    def _extract_optional_readings(self, response, *, mode: Optional[str] = None):
        """Extract optional values that not all firmware/models expose.

        Covers the on/off feature toggles, the active-mode vertical vane
        position, adapter capability/firmware info and outdoor-unit sensors.
        Each read is guarded individually so a missing container just leaves
        that value unset rather than failing the whole status update.
        A mode override decodes acknowledged vane writes while power is off.
        """
        # On/off feature toggles (comfort/econo/outdoor_quiet/powerful).
        for key in self.POWER_TOGGLES:
            try:
                raw = self.find_value_by_pn(response, *self.get_path(key))
                self.values[key] = self.TRANSLATIONS[key].get(raw, 'off')
            except DaikinException:
                pass

        # Current vertical vane position for the active mode.
        try:
            mode = self.values.get("mode", invalidate=False) if mode is None else mode
            if mode in self.API_PATHS["swing_settings"]:
                vane_raw = self.find_value_by_pn(
                    response,
                    *self.get_path("swing_settings", mode, "vertical"),
                )
                self.values['vane_vertical'] = self.VERTICAL_VANE_MAP.get(
                    str(vane_raw).upper().ljust(8, "0"), "off"
                )
        except (DaikinException, KeyError):
            pass

        # Dry-mode comfort offset (STD +/- bias), not a normal target temp.
        try:
            self.values["dry_comfort_offset"] = str(
                self.hex_to_dry_comfort_offset(
                    self.find_value_by_pn(
                        response, *self.get_path("dry_comfort_offset")
                    )
                )
            )
        except (DaikinException, TypeError, ValueError):
            pass

        # Adapter capability flags. The firmware version ('ver') is already
        # read in update_status from the same adp_i path.
        try:
            self.values['api_ver'] = str(
                self.find_value_by_pn(response, *self.get_path("api_ver"))
            )
        except DaikinException:
            pass

        # Compressor frequency and run flag (outdoor e_2006). Reported as
        # "cmpfreq" so support_compressor_frequency/compressor_frequency on the
        # base class start working; consumers use the frequency to tell an
        # actively modulating unit from an idle one.
        raw = self._safe_extract(response, *self.get_path("compressor_frequency"))
        if raw is not None and len(raw) >= 4:
            try:
                self.values["cmpfreq"] = str(self.hex_le_to_int(raw[:4]))
            except ValueError:
                pass

        raw = self._safe_extract(response, *self.get_path("compressor_running"))
        if raw is not None:
            self.values["compressor_running"] = "1" if raw == "01" else "0"

        # Outdoor-unit compressor temperature. Some units intermittently
        # report it as null; skip it rather than failing the whole update.
        try:
            self.values['cmp_temp'] = str(
                self.hex_le_to_temp(
                    self.find_value_by_pn(response, *self.get_path("compressor_temp"))
                )
            )
        except (DaikinException, TypeError, ValueError):
            pass

        # Decoded model strings.
        for key, path_key in (
            ('model', 'indoor_model'),
            ('outdoor_model', 'outdoor_model'),
        ):
            try:
                self.values[key] = self.hex_to_ascii(
                    self.find_value_by_pn(response, *self.get_path(path_key))
                )
            except DaikinException:
                pass

    # BRP084 adapters often miss one request and answer the next one, see
    # https://github.com/home-assistant/core/issues/190590. Retry status reads
    # only: writes are sent once.
    @retry(
        reraise=True,
        wait=wait_chain(wait_fixed(2), wait_fixed(5)),
        stop=stop_after_attempt(3),
        retry=retry_if_exception_type((TimeoutError, ClientConnectionError)),
        before_sleep=before_sleep_log(_LOGGER, logging.DEBUG),
    )
    async def _read_status(self, payload: Dict) -> Dict:
        """Read the device status, retrying a missed answer."""
        return await self._get_resource("", params=payload)

    async def _get_resource(self, path: str, params: Optional[Dict] = None):
        """Make the HTTP request to the device."""
        _LOGGER.debug(
            "Calling: %s %s",
            self.url,
            json.dumps(params) if params else "{}",
        )

        try:
            async with self.request_semaphore:
                async with self.session.post(
                    self.url,
                    json=params,
                    headers=self.headers,
                    ssl=self.ssl_context,
                    timeout=5,  # Add a timeout to avoid hanging
                ) as response:
                    response.raise_for_status()
                    return await response.json()
        except Exception as e:
            _LOGGER.debug("Error in _get_resource: %s", e)
            raise

    def _get_setting_mode(self, settings: Dict) -> Optional[str]:
        """Resolve the operating mode without changing confirmed values."""
        mode = settings.get("mode")
        if mode is None or mode == "off":
            mode = self.values.get("mode", invalidate=False)
        return self._last_mode if mode is None or mode == "off" else mode

    def _parse_mode_settings(
        self, response: dict, mode: Optional[str], *, default: Optional[str] = None
    ) -> Dict[str, str]:
        """Decode only fields present in a status response or acknowledged write."""
        settings = {}
        for group, key in (("temp_settings", "stemp"), ("fan_settings", "f_rate")):
            if mode not in self.API_PATHS[group]:
                continue
            raw = self._safe_extract(response, *self.get_path(group, mode))
            if raw is not None:
                settings[key] = (
                    str(self.hex_to_temp(raw))
                    if key == "stemp"
                    else self.FAN_MODE_MAP.get(raw, "auto")
                )
        if mode in self.API_PATHS["swing_settings"] and any(
            self._safe_extract(response, *path) is not None
            for path in self.API_PATHS["swing_settings"][mode].values()
        ):
            settings["f_dir"] = self.get_swing_state(
                response, default=default, mode=mode
            )
        humidity_mode = (
            mode if mode in self.API_PATHS["humidity_settings"] else self._last_mode
        )
        humidity = self._parse_humidity(response, humidity_mode)
        if humidity_mode in self._humidity_modes:
            # Key presence drives support_target_humidity; a None value
            # (off / named setting) means no numeric target.
            settings["shum"] = humidity
        return settings

    def _mode_paths(self, mode: Optional[str]) -> list:
        """Return the existing API paths for a mode's settings."""
        return [
            self.API_PATHS[group][mode]
            for group in ("temp_settings", "fan_settings")
            if mode in self.API_PATHS[group]
        ] + list(self.API_PATHS["swing_settings"].get(mode, {}).values())

    def _cache_mode_settings(self, response: dict, *, partial: bool = False) -> None:
        """Keep raw values; None records a field absent from a full read."""
        for mode in self.MODE_MAP.values():
            for path in self._mode_paths(mode):
                raw = self._safe_extract(response, *path)
                if raw is not None or not partial:
                    self._mode_settings[tuple(path)] = raw

    def _settings_response(self, requests: List[DaikinAttribute], paths=()) -> dict:
        """Expose written or cached values to the existing response decoders."""
        attributes = {(r.to, *r.path, r.name): r for r in requests}
        for path in paths:
            raw = self._mode_settings.get(tuple(path))
            if raw is not None:
                attribute = DaikinAttribute(path[-1], raw, path[2:4], path[0])
                attributes.setdefault(
                    (attribute.to, *attribute.path, attribute.name), attribute
                )
        # Keep each container's attributes together for the existing serializer.
        requests = sorted(attributes.values(), key=lambda r: (r.to, r.path))
        return {
            "responses": [
                {"fr": request["to"], "pc": request["pc"]}
                for request in DaikinRequest(requests).serialize()["requests"]
            ]
        }

    async def _refresh_missing_settings(self) -> None:
        """Read only settings never obtained by a read or acknowledged write."""
        paths = self._mode_paths(self._get_setting_mode({}))
        if all(tuple(path) in self._mode_settings for path in paths):
            return
        confirmed = {key: self.values.get(key, invalidate=False) for key in self.values}
        last_mode = self._last_mode
        try:
            await self.update_status()
        except Exception as exc:  # pylint: disable=broad-except
            self.values.update(confirmed)
            self._last_mode = last_mode
            _LOGGER.warning("Write acknowledged, but status refresh failed: %s", exc)

    async def _update_settings(self, requests: List[DaikinAttribute]) -> None:
        """Apply acknowledged writes using the existing response decoders."""
        if not requests:
            return

        # Writes and reads use the same pc tree; decode only acknowledged writes.
        written = self._settings_response(requests)

        def get_value(*keys):
            return self._safe_extract(written, *self.get_path(*keys))

        settings = {}
        raw = get_value("power")
        if raw is not None:
            settings["pow"] = "0" if raw == "00" else "1"
        raw = get_value("mode")
        if raw is not None:
            settings["mode"] = self.daikin_to_human("mode", raw)

        active_mode = settings.get("mode", self._get_setting_mode({}))
        self._cache_mode_settings(written, partial=True)
        swing_paths = list(
            self.API_PATHS["swing_settings"].get(active_mode, {}).values()
        )
        restoring = "mode" in settings or settings.get("pow") == "1"
        paths = self._mode_paths(active_mode) if restoring else swing_paths
        if restoring or any(
            self._safe_extract(written, *path) is not None for path in swing_paths
        ):
            written = self._settings_response(requests, paths)
        if restoring:
            settings.update(
                {
                    "stemp": "--",
                    "f_rate": "auto",
                    "f_dir": "off",
                    "vane_vertical": "off",
                }
            )
        settings.update(
            self._parse_mode_settings(
                written,
                active_mode,
                default=settings.get(
                    "f_dir", self.values.get("f_dir", "off", invalidate=False)
                ),
            )
        )

        if active_mode in self.MODE_MAP.values():
            self._last_mode = active_mode
        if settings.get("pow") == "0":
            settings["mode"] = "off"
        elif settings.get("pow") == "1" and self._last_mode is not None:
            settings.setdefault("mode", self._last_mode)

        self.values.update(settings)
        # OFF writes still address the saved operating mode's settings.
        self._extract_optional_readings(written, mode=active_mode)

    def add_request(self, requests, path, value):
        """Append DaikinAttribute to requests."""
        requests.append(DaikinAttribute(path[-1], value, path[2:4], path[0]))

    def _handle_power_setting(self, settings, requests):
        """Handle power-related settings.

        Mirrors BRP069's contract (see daikin_brp069.py _update_settings,
        the ``'mode' in settings or not settings → pow='1'`` branch):
          - device.set({})             → power ON  (HA's toggle-switch path)
          - device.set({'mode':'off'}) → power OFF
          - device.set({'mode': X})    → power ON + set mode X
          - device.set({'stemp': X})   → temperature only, leave power as-is
                                          (so changing setpoint on a powered-
                                          off unit does NOT turn it on).
        """
        # Truly empty settings → HA's "turn on" path. Only this empty case
        # forces a power write; other partial settings (e.g. just stemp)
        # leave power untouched.
        if not settings:
            self.add_request(requests, self.get_path("power"), "01")
            return

        # Settings present but no mode key → no power write.
        if 'mode' not in settings:
            return

        # Mode change → write power explicitly.
        power_path = self.get_path("power")
        self.add_request(
            requests, power_path, "00" if settings['mode'] == 'off' else "01"
        )

        if settings['mode'] == 'off':
            return

        # Set mode.
        mode_value = self.REVERSE_MODE_MAP.get(settings['mode'])
        if mode_value:
            mode_path = self.get_path("mode")
            self.add_request(requests, mode_path, mode_value)
        else:
            _LOGGER.warning(
                "Unrecognized mode %r; no mode write will be sent",
                settings['mode'],
            )

    def _handle_temperature_setting(self, settings, requests):
        """Handle temperature-related settings."""
        mode = self._get_setting_mode(settings)
        if "stemp" not in settings or mode not in self.API_PATHS["temp_settings"]:
            return

        path = self.get_path("temp_settings", mode)
        temp_hex = self.temp_to_hex(float(settings['stemp']))
        self.add_request(requests, path, temp_hex)

    def _handle_dry_comfort_offset_setting(self, settings, requests):
        """Handle dry-mode comfort offset settings."""
        mode = self._get_setting_mode(settings)
        if "dry_comfort_offset" not in settings or mode != "dry":
            return

        path = self.get_path("dry_comfort_offset")
        try:
            offset_hex = self.dry_comfort_offset_to_hex(settings["dry_comfort_offset"])
        except (TypeError, ValueError):
            _LOGGER.warning(
                "Invalid dry comfort offset %r; no write will be sent",
                settings["dry_comfort_offset"],
            )
            return
        self.add_request(requests, path, offset_hex)

    def _handle_fan_setting(self, settings, requests):
        """Handle fan-related settings."""
        mode = self._get_setting_mode(settings)
        if "f_rate" not in settings or mode not in self.API_PATHS["fan_settings"]:
            return

        path = self.get_path("fan_settings", mode)
        fan_value = None

        # Try both formats - the internal one and the user-friendly one
        for key, value in self.FAN_MODE_MAP.items():
            if value == settings['f_rate'] or key == settings['f_rate']:
                fan_value = key
                break

        if fan_value:
            self.add_request(requests, path, fan_value)

    def _handle_swing_setting(self, settings, requests):
        """Handle swing-related settings."""
        mode = self._get_setting_mode(settings)
        if "f_dir" not in settings or mode not in self.API_PATHS["swing_settings"]:
            return

        # Set vertical swing, unless an explicit vane position is also being
        # set (that takes precedence for the vertical axis, handled separately).
        if 'vane_vertical' not in settings:
            vertical_path = self.get_path("swing_settings", mode, "vertical")
            self.add_request(
                requests,
                vertical_path,
                (
                    self.TURN_OFF_SWING_AXIS
                    if settings['f_dir'] in ('off', 'horizontal')
                    else self.TURN_ON_SWING_AXIS
                ),
            )

        # Set horizontal swing
        horizontal_path = self.get_path("swing_settings", mode, "horizontal")
        self.add_request(
            requests,
            horizontal_path,
            (
                self.TURN_OFF_SWING_AXIS
                if settings['f_dir'] in ('off', 'vertical')
                else self.TURN_ON_SWING_AXIS
            ),
        )

    def _handle_humidity_setting(self, settings, requests):
        """Handle target-humidity writes for modes with a humidity leaf pair.

        Only percentage targets are written (flag 01, value = percent /
        md.st); a None target switches the setting off (flag 00). Named
        settings (auto/autoHigh/autoLow/continuous) are read-only here.
        Modes the adapter never reported a humidity pair for are skipped.
        """
        if "shum" not in settings:
            return
        mode = self._get_setting_mode(settings)
        if mode not in self._humidity_modes:
            return
        value = settings["shum"]
        if value is None:
            flag, encoded = "00", None
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            step = self._humidity_steps.get(mode, 1)
            flag, encoded = "01", self.encode_humidity_percent(value, step)
        else:
            return
        self.add_request(
            requests, self.get_path("humidity_settings", mode, "flag"), flag
        )
        if encoded is not None:
            self.add_request(
                requests,
                self.get_path("humidity_settings", mode, "value"),
                encoded,
            )

    def _handle_feature_toggles(self, settings, requests):
        """Handle comfort/econo/outdoor_quiet/powerful on-off toggles.

        Each accepts human ('on'/'off') or raw ('01'/'00') values. Enforces
        the hardware mutual-exclusion documented in the unit's manual: Powerful
        and {Comfort, Econo, Outdoor Quiet} cannot be active at the same time,
        so enabling one side clears the other (mirroring the remote's
        last-button-pressed-wins behaviour).
        """
        requested = {}
        for key in self.POWER_TOGGLES:
            if key not in settings:
                continue
            raw = self.human_to_daikin(key, settings[key])
            if raw in ('00', '01'):
                requested[key] = raw

        if not requested:
            return

        trio = ('comfort', 'econo', 'outdoor_quiet')
        # Turning Powerful on clears any currently-active trio member...
        if requested.get('powerful') == '01':
            for k in trio:
                if self.values.get(k) == 'on' and k not in requested:
                    requested[k] = '00'
        # ...and turning on any trio member clears an active Powerful.
        if any(requested.get(k) == '01' for k in trio):
            if self.values.get('powerful') == 'on' and 'powerful' not in requested:
                requested['powerful'] = '00'

        for key, raw in requested.items():
            self.add_request(requests, self.get_path(key), raw)

    def _handle_vane_setting(self, settings, requests):
        """Handle discrete vertical vane position settings.

        Distinct from swing (f_dir): pins the vane to the floor ('down') or
        restores 'off'/'swing'. Mode-specific, like swing. Only these byte-0
        states have physical effect on this firmware.
        """
        mode = self._get_setting_mode(settings)
        if (
            'vane_vertical' not in settings
            or mode not in self.API_PATHS["swing_settings"]
        ):
            return

        raw = self.REVERSE_VERTICAL_VANE_MAP.get(settings['vane_vertical'])
        if raw is None:
            return

        path = self.get_path("swing_settings", mode, "vertical")
        self.add_request(requests, path, raw)

    async def set(self, settings):
        """Set settings on Daikin device."""
        # Resolve dependent settings only after the preceding write is confirmed.
        async with self._set_lock:
            await self._set_settings(settings)

    async def _set_settings(self, settings):
        """Build and apply one write while holding the settings lock."""
        requests = []

        # Handle different types of settings
        self._handle_power_setting(settings, requests)
        self._handle_temperature_setting(settings, requests)
        self._handle_dry_comfort_offset_setting(settings, requests)
        self._handle_fan_setting(settings, requests)
        self._handle_humidity_setting(settings, requests)
        # vane_vertical takes precedence over swing for the vertical axis, so
        # handle swing first and let an explicit vane position override it.
        self._handle_swing_setting(settings, requests)
        self._handle_vane_setting(settings, requests)
        self._handle_feature_toggles(settings, requests)

        if requests:
            request_payload = DaikinRequest(requests).serialize()
            _LOGGER.debug("Sending request: %s", request_payload)
            response = await self._get_resource("", params=request_payload)
            _LOGGER.debug("Response: %s", response)

            responses = (
                response.get("responses") if isinstance(response, dict) else None
            )
            if not isinstance(responses, list):
                raise DaikinException("Invalid write response from device")

            acknowledged = set()
            failures = []
            for target in dict.fromkeys(request.to for request in requests):
                replies = [
                    reply
                    for reply in responses
                    if isinstance(reply, dict) and reply.get("fr") == target
                ]
                if len(replies) == 1 and replies[0].get("rsc") == 2004:
                    acknowledged.add(target)
                else:
                    codes = [reply.get("rsc") for reply in replies]
                    failures.append(f"{target}: {codes}")

            await self._update_settings(
                [request for request in requests if request.to in acknowledged]
            )
            if failures:
                raise DaikinException("Write not acknowledged: " + "; ".join(failures))
            if (not settings or "mode" in settings) and self.values.get(
                "pow", invalidate=False
            ) == "1":
                await self._refresh_missing_settings()

    async def set_streamer(self, mode):
        """Enable or disable the streamer (indoor e_3003/p_20)."""
        await self.set({'streamer': mode})

    @property
    def support_streamer_mode(self) -> bool:
        """Return True if the device reports a streamer state."""
        return 'streamer' in self.values

    @property
    def streamer_mode(self) -> Optional[str]:
        """Return current streamer state ('on'/'off')."""
        return self.values.get('streamer')

    async def set_heat_plus_mode(self, mode):
        """Enable or disable Heat Plus (indoor e_3003/p_1C, 8F81 only)."""
        await self.set({'heat_plus': mode})

    @property
    def support_heat_plus_mode(self) -> bool:
        """Return True if the device reports a Heat Plus state."""
        return 'heat_plus' in self.values

    @property
    def heat_plus_mode(self) -> Optional[str]:
        """Return current Heat Plus state ('on'/'off')."""
        return self.values.get('heat_plus')

    async def set_laundry_mode(self, mode):
        """Enable or disable laundry mode (indoor e_3003/p_25, 8F81 only)."""
        await self.set({'laundry': mode})

    @property
    def support_laundry_mode(self) -> bool:
        """Return True if the device reports a laundry state."""
        return 'laundry' in self.values

    @property
    def laundry_mode(self) -> Optional[str]:
        """Return current laundry state ('on'/'off')."""
        return self.values.get('laundry')

    # pylint: disable=unused-argument
    async def set_holiday(self, mode):
        """Set holiday mode."""
        _LOGGER.debug("Holiday mode not supported in firmware 2.8.0")

    # pylint: disable=unused-argument
    async def set_advanced_mode(self, mode, value):
        """Set advanced mode."""
        _LOGGER.debug("Advanced mode not supported in firmware 2.8.0")

    @property
    def support_away_mode(self) -> bool:
        """Set holiday mode not supported in firmware 2.8.0"""
        return False

    @property
    def support_advanced_modes(self) -> bool:
        """Advanced mode not supported in firmware 2.8.0"""
        return False

    @property
    def support_zone_count(self) -> bool:
        """Zones mode not supported in firmware 2.8.0"""
        return False

    async def set_comfort_mode(self, mode):
        """Enable or disable comfort airflow ('on'/'off')."""
        await self.set({'comfort': mode})

    @property
    def support_comfort_mode(self) -> bool:
        """Return True if the device exposes comfort airflow."""
        return 'comfort' in self.values

    @property
    def comfort_mode(self) -> Optional[str]:
        """Return current comfort airflow state ('on'/'off')."""
        return self.values.get('comfort')

    @property
    def vertical_vane(self) -> Optional[str]:
        """Return current vertical vane position ('off'/'down'/'swing')."""
        return self.values.get('vane_vertical')

    async def set_vertical_vane(self, position):
        """Set the vertical vane position ('off'/'down'/'swing')."""
        await self.set({'vane_vertical': position})

    @property
    def dry_comfort_offset(self) -> Optional[float]:
        """Return dry-mode comfort offset in degrees Celsius."""
        return self._parse_number("dry_comfort_offset")

    @property
    def support_dry_comfort_offset(self) -> bool:
        """Return True if the device exposes dry-mode comfort offset."""
        return "dry_comfort_offset" in self.values

    async def set_dry_comfort_offset(self, offset):
        """Set the dry-mode comfort offset in degrees Celsius."""
        await self.set({"dry_comfort_offset": offset})

    async def set_econo_mode(self, mode):
        """Enable or disable Econo mode ('on'/'off')."""
        await self.set({'econo': mode})

    @property
    def support_econo_mode(self) -> bool:
        """Return True if the device exposes Econo mode."""
        return 'econo' in self.values

    @property
    def econo_mode(self) -> Optional[str]:
        """Return current Econo state ('on'/'off')."""
        return self.values.get('econo')

    async def set_outdoor_quiet_mode(self, mode):
        """Enable or disable outdoor-unit quiet mode ('on'/'off')."""
        await self.set({'outdoor_quiet': mode})

    @property
    def support_outdoor_quiet_mode(self) -> bool:
        """Return True if the device exposes outdoor-unit quiet mode."""
        return 'outdoor_quiet' in self.values

    @property
    def outdoor_quiet_mode(self) -> Optional[str]:
        """Return current outdoor-unit quiet state ('on'/'off')."""
        return self.values.get('outdoor_quiet')

    async def set_powerful_mode(self, mode):
        """Enable or disable Powerful mode ('on'/'off').

        The unit also auto-cancels Powerful after ~20 minutes on its own.
        """
        await self.set({'powerful': mode})

    @property
    def support_powerful_mode(self) -> bool:
        """Return True if the device exposes Powerful mode."""
        return 'powerful' in self.values

    @property
    def today_energy_consumption(self):
        """Return today's energy consumption in kWh."""
        cool = self.today_cool_energy_consumption
        heat = self.today_heat_energy_consumption
        if cool is None and heat is None:
            return self.today_total_energy_consumption or 0
        return (cool or 0) + (heat or 0)

    @property
    def powerful_mode(self) -> Optional[str]:
        """Return current Powerful state ('on'/'off')."""
        return self.values.get('powerful')

    @property
    def support_compressor_temperature(self) -> bool:
        """Return True if the device reports outdoor compressor temperature."""
        return 'cmp_temp' in self.values

    @property
    def support_compressor_running(self) -> bool:
        """Return True if the device reports whether the compressor runs."""
        return "compressor_running" in self.values

    @property
    def compressor_running(self) -> Optional[bool]:
        """Return True while the outdoor compressor is running."""
        raw = self.values.get("compressor_running")
        return None if raw is None else raw == "1"

    @property
    def compressor_temperature(self) -> Optional[float]:
        """Return outdoor compressor temperature in Celsius (approximate)."""
        return self._parse_number('cmp_temp')

    @property
    def model(self) -> Optional[str]:
        """Return the decoded indoor unit model string."""
        return self.values.get('model')

    @property
    def outdoor_model(self) -> Optional[str]:
        """Return the decoded outdoor unit model string."""
        return self.values.get('outdoor_model')

    @property
    def firmware_version(self) -> Optional[str]:
        """Return the adapter firmware version."""
        return self.values.get('ver')
