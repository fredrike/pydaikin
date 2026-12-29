"""Verify that init() calls the expected set of endpoints for firmware 2.8.0 devices."""

import asyncio
import json
from unittest.mock import AsyncMock, MagicMock

from aiohttp import (
    ClientConnectionError,
    ClientResponseError,
    ClientSession,
    ServerDisconnectedError,
)
import pytest
import pytest_asyncio
from tenacity import wait_none

from pydaikin.daikin_brp084 import DaikinBRP084
from pydaikin.exceptions import DaikinException


@pytest_asyncio.fixture
async def client_session():
    client_session = ClientSession()
    yield client_session
    await client_session.close()


@pytest.mark.asyncio
async def test_daikin_brp084(aresponses, client_session):
    """Test the DaikinBRP084 class for firmware 2.8.0 devices."""
    # Mock response for initial status update
    mock_response = {
        "responses": [
            {
                "fr": "/dsiot/edge/adr_0100.dgc_status",
                "pc": {
                    "pn": "dgc_status",
                    "pch": [
                        {
                            "pn": "e_1002",
                            "pch": [
                                {"pn": "e_A002", "pch": [{"pn": "p_01", "pv": "01"}]},
                                {
                                    "pn": "e_3001",
                                    "pch": [
                                        {"pn": "p_01", "pv": "0200"},  # Mode (COOL)
                                        {"pn": "p_02", "pv": "32"},  # Cool temp (25°C)
                                        {
                                            "pn": "p_09",
                                            "pv": "0A00",
                                        },  # Cool fan speed (AUTO)
                                        {
                                            "pn": "p_05",
                                            "pv": "000000",
                                        },  # Vertical swing OFF
                                        {
                                            "pn": "p_06",
                                            "pv": "000000",
                                        },  # Horizontal swing OFF
                                    ],
                                },
                                {
                                    "pn": "e_A00B",
                                    "pch": [
                                        {"pn": "p_01", "pv": "18"},  # Room temp (24°C)
                                        {"pn": "p_02", "pv": "3c"},  # Humidity (60%)
                                    ],
                                },
                                {
                                    "pn": "e_3003",
                                    "pch": [
                                        {"pn": "p_1D", "pv": "00"},  # Comfort OFF
                                        {"pn": "p_24", "pv": "00"},  # Econo OFF
                                    ],
                                },
                                {
                                    "pn": "e_A001",
                                    # Model "AMVA17MXTF" (hex ASCII, space-padded)
                                    "pch": [
                                        {
                                            "pn": "p_01",
                                            "pv": "2020202020414D564131374D585446",
                                        },
                                    ],
                                },
                            ],
                        }
                    ],
                },
                "rsc": 2000,
            },
            {
                "fr": "/dsiot/edge/adr_0200.dgc_status",
                "pc": {
                    "pn": "dgc_status",
                    "pch": [
                        {
                            "pn": "e_1003",
                            "pch": [
                                {
                                    "pn": "e_A00D",
                                    "pch": [
                                        {"pn": "p_01", "pv": "2200"}
                                    ],  # Outside temp, LE 2-byte (17°C)
                                },
                                {
                                    "pn": "e_A005",
                                    "pch": [
                                        {
                                            "pn": "p_01",
                                            "pv": "8C0000",
                                        },  # Compressor 70°C
                                        {"pn": "p_02", "pv": "410000"},
                                    ],
                                },
                                {
                                    "pn": "e_A001",
                                    "pch": [
                                        {
                                            "pn": "p_01",
                                            "pv": "2020202020414D564131374D5852",
                                        },  # Model "AMVA17MXR"
                                    ],
                                },
                                {
                                    "pn": "e_3002",
                                    "pch": [
                                        {"pn": "p_3D", "pv": "00"},  # Quiet OFF
                                        {"pn": "p_44", "pv": "00"},  # Powerful OFF
                                    ],
                                },
                            ],
                        }
                    ],
                },
                "rsc": 2000,
            },
            {
                "fr": "/dsiot/edge/adr_0100.i_power.week_power",
                "pc": {
                    "pn": "week_power",
                    "pch": [
                        {"pn": "today_runtime", "pv": "120"},
                        {"pn": "datas", "pv": [100, 200, 300, 400, 500, 600, 700]},
                    ],
                },
                "rsc": 2000,
            },
            {
                "fr": "/dsiot/edge.adp_i",
                "pc": {
                    "pn": "adp_i",
                    "pch": [
                        {"pn": "mac", "pv": "112233445566"},
                        {"pn": "ver", "pv": "3_12_3"},
                        {"pn": "api_ver", "pv": "2_2"},
                        {
                            "pn": "func",
                            "pch": [{"pn": "en_ipw_sep", "pv": 0}],
                        },
                    ],
                },
                "rsc": 2000,
            },
        ]
    }

    aresponses.add(
        path_pattern="/dsiot/multireq",
        method_pattern="POST",
        response=aresponses.Response(
            status=200,
            text=json.dumps(mock_response),
            headers={"Content-Type": "application/json"},
        ),
    )

    # Mock response for setting temperature
    temp_update_response = {
        "responses": [{"fr": "/dsiot/edge/adr_0100.dgc_status", "rsc": 2004}]
    }

    aresponses.add(
        path_pattern="/dsiot/multireq",
        method_pattern="POST",
        response=aresponses.Response(
            status=200,
            text=json.dumps(temp_update_response),
            headers={"Content-Type": "application/json"},
        ),
    )

    device = DaikinBRP084('ip', session=client_session)
    await device.init()

    # Check basic properties
    assert device.values.get('mode') == 'cool'
    assert device.values.get('pow') == '1'
    assert device.values.get('stemp') == '25.0'
    assert device.values.get('f_rate') == 'auto'
    assert device.values.get('htemp') == '24.0'
    assert device.values.get('otemp') == '17.0'
    assert device.values.get('f_dir') == 'off'
    assert device.values.get('mac') == '112233445566'
    assert device.support_target_humidity is False

    # New reads: comfort airflow, capabilities, outdoor sensors, models
    assert device.values.get('comfort') == 'off'
    assert device.support_comfort_mode is True
    assert device.comfort_mode == 'off'
    assert device.values.get('ver') == '3_12_3'
    assert device.firmware_version == '3_12_3'
    assert device.values.get('api_ver') == '2_2'
    assert device.outside_temperature == 17.0  # LE 2-byte decode
    assert device.compressor_temperature == 70.0
    assert device.support_compressor_temperature is True
    assert device.model == 'AMVA17MXTF'
    assert device.outdoor_model == 'AMVA17MXR'
    assert device.values.get('datas') == '100/200/300/400/500/600/700'
    assert device.today_total_energy_consumption == 0.7
    assert device.today_energy_consumption == 0.7
    assert device._energy_consumption_history['total'][0].today == 0.7

    # New feature toggles: comfort/econo/outdoor_quiet/powerful
    assert device.comfort_mode == 'off' and device.support_comfort_mode
    assert device.econo_mode == 'off' and device.support_econo_mode
    assert device.outdoor_quiet_mode == 'off' and device.support_outdoor_quiet_mode
    assert device.powerful_mode == 'off' and device.support_powerful_mode

    # Test setting temperature
    await device.set({'stemp': '26.0'})
    assert device.values.get("stemp", invalidate=False) == "26.0"

    aresponses.assert_all_requests_matched()
    aresponses.assert_no_unused_routes()


@pytest.mark.asyncio
async def test_add_request_method(aresponses, client_session):
    """Test the add_request helper method."""
    # Mock response for initial status update - include all required fields
    mock_response = {
        "responses": [
            {
                "fr": "/dsiot/edge/adr_0100.dgc_status",
                "pc": {
                    "pn": "dgc_status",
                    "pch": [
                        {
                            "pn": "e_1002",
                            "pch": [
                                {"pn": "e_A002", "pch": [{"pn": "p_01", "pv": "01"}]},
                                {
                                    "pn": "e_3001",
                                    "pch": [
                                        {"pn": "p_01", "pv": "0200"},  # Mode (COOL)
                                        {"pn": "p_02", "pv": "32"},  # Cool temp (25°C)
                                        {
                                            "pn": "p_09",
                                            "pv": "0A00",
                                        },  # Cool fan speed (AUTO)
                                        {
                                            "pn": "p_05",
                                            "pv": "000000",
                                        },  # Vertical swing OFF
                                        {
                                            "pn": "p_06",
                                            "pv": "000000",
                                        },  # Horizontal swing OFF
                                    ],
                                },
                                {
                                    "pn": "e_A00B",
                                    "pch": [
                                        {"pn": "p_01", "pv": "18"},  # Room temp (24°C)
                                        {"pn": "p_02", "pv": "3c"},  # Humidity (60%)
                                    ],
                                },
                                {
                                    "pn": "e_3003",
                                    "pch": [
                                        {"pn": "p_1D", "pv": "00"},  # Comfort OFF
                                        {"pn": "p_24", "pv": "00"},  # Econo OFF
                                    ],
                                },
                                {
                                    "pn": "e_A001",
                                    # Model "AMVA17MXTF" (hex ASCII, space-padded)
                                    "pch": [
                                        {
                                            "pn": "p_01",
                                            "pv": "2020202020414D564131374D585446",
                                        },
                                    ],
                                },
                            ],
                        }
                    ],
                },
                "rsc": 2000,
            },
            {
                "fr": "/dsiot/edge/adr_0200.dgc_status",
                "pc": {
                    "pn": "dgc_status",
                    "pch": [
                        {
                            "pn": "e_1003",
                            "pch": [
                                {
                                    "pn": "e_A00D",
                                    "pch": [
                                        {"pn": "p_01", "pv": "2200"}
                                    ],  # Outside temp, LE 2-byte (17°C)
                                },
                                {
                                    "pn": "e_A005",
                                    "pch": [
                                        {
                                            "pn": "p_01",
                                            "pv": "8C0000",
                                        },  # Compressor 70°C
                                        {"pn": "p_02", "pv": "410000"},
                                    ],
                                },
                                {
                                    "pn": "e_A001",
                                    "pch": [
                                        {
                                            "pn": "p_01",
                                            "pv": "2020202020414D564131374D5852",
                                        },  # Model "AMVA17MXR"
                                    ],
                                },
                                {
                                    "pn": "e_3002",
                                    "pch": [
                                        {"pn": "p_3D", "pv": "00"},  # Quiet OFF
                                        {"pn": "p_44", "pv": "00"},  # Powerful OFF
                                    ],
                                },
                            ],
                        }
                    ],
                },
                "rsc": 2000,
            },
            {
                "fr": "/dsiot/edge/adr_0100.i_power.week_power",
                "pc": {
                    "pn": "week_power",
                    "pch": [
                        {"pn": "today_runtime", "pv": "120"},
                        {"pn": "datas", "pv": [100, 200, 300, 400, 500, 600, 700]},
                    ],
                },
                "rsc": 2000,
            },
            {
                "fr": "/dsiot/edge.adp_i",
                "pc": {
                    "pn": "adp_i",
                    "pch": [
                        {"pn": "mac", "pv": "112233445566"},
                        {"pn": "ver", "pv": "3_12_3"},
                        {"pn": "api_ver", "pv": "2_2"},
                        {
                            "pn": "func",
                            "pch": [{"pn": "en_ipw_sep", "pv": 0}],
                        },
                    ],
                },
                "rsc": 2000,
            },
        ]
    }

    aresponses.add(
        path_pattern="/dsiot/multireq",
        method_pattern="POST",
        response=aresponses.Response(
            status=200,
            text=json.dumps(mock_response),
            headers={"Content-Type": "application/json"},
        ),
    )

    # Mock response for setting operations
    set_response = {
        "responses": [{"fr": "/dsiot/edge/adr_0100.dgc_status", "rsc": 2004}]
    }

    # Add mock for the set operation
    aresponses.add(
        path_pattern="/dsiot/multireq",
        method_pattern="POST",
        response=aresponses.Response(
            status=200,
            text=json.dumps(set_response),
            headers={"Content-Type": "application/json"},
        ),
    )

    device = DaikinBRP084('ip', session=client_session)
    await device.init()

    # Test power setting
    requests = []
    device.requests = requests
    device._handle_power_setting({'mode': 'off'}, requests)
    assert len(requests) == 1
    assert requests[0].name == "p_01"
    assert requests[0].value == "00"

    # Test power on and mode setting
    requests = []
    device._handle_power_setting({'mode': 'cool'}, requests)
    assert len(requests) == 2
    assert requests[0].name == "p_01"
    assert requests[0].value == "01"  # Power on
    assert requests[1].name == "p_01"
    assert requests[1].value == "0200"  # Cool mode

    # Test temperature setting
    requests = []
    device._handle_temperature_setting({'stemp': '25.0'}, requests)
    assert len(requests) == 1
    assert requests[0].name == "p_02"  # Cool mode temp parameter
    assert requests[0].value == "32"  # 25°C in hex

    # Test fan setting
    requests = []
    device._handle_fan_setting({'f_rate': 'auto'}, requests)
    assert len(requests) == 1
    assert requests[0].name == "p_09"  # Cool mode fan parameter
    assert requests[0].value == "0A00"  # Auto fan speed

    # Test swing setting
    requests = []
    device._handle_swing_setting({'f_dir': 'both'}, requests)
    assert len(requests) == 2
    assert requests[0].name == "p_05"  # Vertical swing parameter for cool mode
    assert requests[0].value == device.TURN_ON_SWING_AXIS
    assert requests[1].name == "p_06"  # Horizontal swing parameter for cool mode
    assert requests[1].value == device.TURN_ON_SWING_AXIS

    # Test the full set method with multiple settings
    await device.set(
        {'mode': 'cool', 'stemp': '26.0', 'f_rate': 'auto', 'f_dir': 'both'}
    )

    aresponses.assert_all_requests_matched()
    aresponses.assert_no_unused_routes()


@pytest.mark.asyncio
async def test_add_request_direct(client_session):
    """Test the add_request method directly."""
    device = DaikinBRP084('ip', session=client_session)

    # Initialize requests list
    requests = []

    # Test adding a power request
    power_path = device.get_path("power")
    device.add_request(requests, power_path, "01")  # Power on

    assert len(requests) == 1
    assert requests[0].name == "p_01"
    assert requests[0].value == "01"
    assert requests[0].path == ["e_1002", "e_A002"]
    assert requests[0].to == "/dsiot/edge/adr_0100.dgc_status"

    # Test adding a mode request
    mode_path = device.get_path("mode")
    device.add_request(requests, mode_path, "0200")  # Cool mode

    assert len(requests) == 2
    assert requests[1].name == "p_01"
    assert requests[1].value == "0200"
    assert requests[1].path == ["e_1002", "e_3001"]
    assert requests[1].to == "/dsiot/edge/adr_0100.dgc_status"

    # Test adding a temperature request
    temp_path = device.get_path("temp_settings", "cool")
    device.add_request(requests, temp_path, "32")  # 25°C

    assert len(requests) == 3
    assert requests[2].name == "p_02"
    assert requests[2].value == "32"
    assert requests[2].path == ["e_1002", "e_3001"]
    assert requests[2].to == "/dsiot/edge/adr_0100.dgc_status"


@pytest.mark.parametrize(
    'values, expected',
    [
        ({'hhum': '60'}, 60.0),
        ({'hhum': '25.5'}, 25.5),
        ({'hhum': '-'}, None),
        ({'hhum': '--'}, None),
        ({}, None),
        ({'hhum': None}, None),
        ({'hhum': 'invalid'}, None),
    ],
)
def test_humidity(values, expected):
    """Test the humidity property for DaikinBRP084."""
    mock_session = MagicMock()
    device = DaikinBRP084('127.0.0.1', session=mock_session)
    device.values.update(values)
    assert device.humidity == expected


@pytest.mark.parametrize(
    'values, expected',
    [
        ({'hhum': '60'}, True),
        ({'hhum': '25.5'}, True),
        ({'hhum': '-'}, False),
        ({'hhum': '--'}, False),
        ({}, False),
        ({'hhum': None}, False),
        ({'hhum': 'invalid'}, False),
    ],
)
def test_support_humidity(values, expected):
    """Test the support_humidity property for DaikinBRP084."""
    mock_session = MagicMock()
    device = DaikinBRP084('127.0.0.1', session=mock_session)
    device.values.update(values)
    assert device.support_humidity is expected


def test_aggregate_energy_used_when_split_energy_is_unavailable():
    """BRP084 exposes aggregate daily energy without cool/heat split counters."""
    mock_session = MagicMock()
    device = DaikinBRP084('127.0.0.1', session=mock_session)
    device.values.update({'datas': '7300/8400/9900/7000/3000/900/900'})

    assert device.today_cool_energy_consumption is None
    assert device.today_heat_energy_consumption is None
    assert device.today_total_energy_consumption == 0.9
    assert device.today_energy_consumption == 0.9


def test_split_energy_used_when_cool_heat_available():
    """BRP084 sums the cool/heat split counters when they are present."""
    mock_session = MagicMock()
    device = DaikinBRP084('127.0.0.1', session=mock_session)
    device.values.update({'curr_day_cool': '10/20', 'curr_day_heat': '30/40'})

    assert device.today_cool_energy_consumption == 3.0
    assert device.today_heat_energy_consumption == 7.0
    assert device.today_energy_consumption == 10.0


@pytest.mark.parametrize(
    'value, expected',
    [
        ('0D00', 6.5),  # 0x000D = 13, /2
        ('2200', 17.0),  # 0x0022 = 34, /2
        ('F6FF', -5.0),  # 0xFFF6 = -10 (signed), /2
        ('00FF', -128.0),  # 0xFF00 = -256 (signed), /2
    ],
)
def test_hex_le_to_temp(value, expected):
    """Little-endian signed temperature decoding (handles sub-zero)."""
    assert DaikinBRP084.hex_le_to_temp(value) == expected


@pytest.mark.parametrize(
    "value, expected",
    [
        ("FA", -3.0),
        ("FD", -1.5),
        ("FE", -1.0),
        ("00", 0.0),
    ],
)
def test_hex_to_dry_comfort_offset(value, expected):
    """Dry comfort offset is a signed one-byte half-degree value."""
    assert DaikinBRP084.hex_to_dry_comfort_offset(value) == expected


@pytest.mark.parametrize(
    "offset, expected",
    [
        (-3.0, "FA"),
        (-1.5, "FD"),
        (-1.0, "FE"),
        (0.0, "00"),
    ],
)
def test_dry_comfort_offset_to_hex(offset, expected):
    """Dry comfort offset encoding matches observed BRP084 values."""
    assert DaikinBRP084.dry_comfort_offset_to_hex(offset) == expected


@pytest.mark.parametrize("offset", [-3.5, 0.5, -1.25, "bogus"])
def test_invalid_dry_comfort_offset(offset):
    """Dry comfort offset is limited to -3.0..0.0 in half-degree steps."""
    with pytest.raises(ValueError):
        DaikinBRP084.dry_comfort_offset_to_hex(offset)


@pytest.mark.parametrize(
    'value, expected',
    [
        ('2020202020414D564131374D585446', 'AMVA17MXTF'),
        ('202020202020202031313230303045', '112000E'),
        ('notvalidhex', 'notvalidhex'),  # falls back to input
    ],
)
def test_hex_to_ascii(value, expected):
    """Hex-ASCII model/serial decoding with padding trimmed."""
    assert DaikinBRP084.hex_to_ascii(value) == expected


def test_handle_feature_toggles():
    """Feature toggles accept human and raw values, rejecting garbage."""
    mock_session = MagicMock()
    device = DaikinBRP084('127.0.0.1', session=mock_session)

    requests = []
    device._handle_feature_toggles({'comfort': 'on'}, requests)
    assert len(requests) == 1
    assert requests[0].name == 'p_1D'
    assert requests[0].value == '01'
    assert requests[0].path == ['e_1002', 'e_3003']

    # Econo (indoor e_3003/p_24)
    requests = []
    device._handle_feature_toggles({'econo': 'on'}, requests)
    assert requests[0].name == 'p_24'
    assert requests[0].value == '01'
    assert requests[0].path == ['e_1002', 'e_3003']

    # Outdoor quiet + powerful live on the outdoor unit (adr_0200 / e_3002)
    requests = []
    device._handle_feature_toggles({'outdoor_quiet': '01'}, requests)
    assert requests[0].name == 'p_3D'
    assert requests[0].path == ['e_1003', 'e_3002']
    assert requests[0].to == '/dsiot/edge/adr_0200.dgc_status'

    requests = []
    device._handle_feature_toggles({'powerful': 'on'}, requests)
    assert requests[0].name == 'p_44'
    assert requests[0].path == ['e_1003', 'e_3002']
    assert requests[0].to == '/dsiot/edge/adr_0200.dgc_status'

    # Garbage / empty -> no-op
    requests = []
    device._handle_feature_toggles({'comfort': 'bogus'}, requests)
    assert len(requests) == 0
    device._handle_feature_toggles({}, requests)
    assert len(requests) == 0


def test_powerful_mutual_exclusion():
    """Enabling Powerful clears active comfort/econo/quiet, and vice-versa."""
    mock_session = MagicMock()
    device = DaikinBRP084('127.0.0.1', session=mock_session)

    # Powerful on while comfort+econo are active -> both get cleared to 00.
    device.values.update({'comfort': 'on', 'econo': 'on', 'outdoor_quiet': 'off'})
    requests = []
    device._handle_feature_toggles({'powerful': 'on'}, requests)
    by_name = {r.name: r.value for r in requests}
    assert by_name['p_44'] == '01'  # powerful on
    assert by_name['p_1D'] == '00'  # comfort cleared
    assert by_name['p_24'] == '00'  # econo cleared
    assert 'p_3D' not in by_name  # quiet was already off, not touched

    # Turning comfort on while powerful is active -> powerful cleared.
    device.values.update({'powerful': 'on', 'comfort': 'off'})
    requests = []
    device._handle_feature_toggles({'comfort': 'on'}, requests)
    by_name = {r.name: r.value for r in requests}
    assert by_name['p_1D'] == '01'  # comfort on
    assert by_name['p_44'] == '00'  # powerful cleared


def test_handle_vane_setting():
    """Discrete vertical vane writes the mode-specific property."""
    mock_session = MagicMock()
    device = DaikinBRP084('127.0.0.1', session=mock_session)
    device.values.update({'mode': 'cool'})

    requests = []
    device._handle_vane_setting({'vane_vertical': 'down'}, requests)
    assert len(requests) == 1
    assert requests[0].name == 'p_05'  # cool vertical
    assert requests[0].value == '17000000'

    requests = []
    device._handle_vane_setting({'vane_vertical': 'swing'}, requests)
    assert requests[0].value == '0F000000'

    requests = []
    device._handle_vane_setting({'vane_vertical': 'off'}, requests)
    assert requests[0].value == '00000000'

    # 'up' no longer exists (byte-1 is inert) and unknown positions -> no-op
    for bad in ('up', 'sideways'):
        requests = []
        device._handle_vane_setting({'vane_vertical': bad}, requests)
        assert len(requests) == 0

    # In a mode without swing settings (off) -> no-op
    device.values.update({'mode': 'off'})
    requests = []
    device._handle_vane_setting({'vane_vertical': 'down'}, requests)
    assert len(requests) == 0


def test_handle_dry_comfort_offset_setting():
    """Dry comfort offset writes the BRP084 dry-mode bias field."""
    mock_session = MagicMock()
    device = DaikinBRP084("127.0.0.1", session=mock_session)
    device.values.update({"mode": "dry"})

    requests = []
    device._handle_dry_comfort_offset_setting({"dry_comfort_offset": -1.5}, requests)

    assert len(requests) == 1
    assert requests[0].name == "p_34"
    assert requests[0].value == "FD"
    assert requests[0].path == ["e_1002", "e_3001"]
    assert requests[0].to == "/dsiot/edge/adr_0100.dgc_status"


def test_dry_comfort_offset_no_write_outside_dry_mode():
    """Dry comfort offset is only written while the device mode is dry."""
    mock_session = MagicMock()
    device = DaikinBRP084("127.0.0.1", session=mock_session)
    device.values.update({"mode": "cool"})

    requests = []
    device._handle_dry_comfort_offset_setting({"dry_comfort_offset": -1.5}, requests)

    assert len(requests) == 0


@pytest.mark.parametrize("offset", [-3.5, 0.5, -1.25, "bogus"])
def test_invalid_dry_comfort_offset_setting_no_write(offset, caplog):
    """Invalid dry comfort offset settings do not send malformed requests."""
    import logging

    mock_session = MagicMock()
    device = DaikinBRP084("127.0.0.1", session=mock_session)
    device.values.update({"mode": "dry"})
    requests = []

    with caplog.at_level(logging.WARNING):
        device._handle_dry_comfort_offset_setting(
            {"dry_comfort_offset": offset}, requests
        )

    assert len(requests) == 0
    assert "Invalid dry comfort offset" in caplog.text


def test_vane_overrides_swing_vertical():
    """When both f_dir and vane_vertical are set, vane wins the vertical axis."""
    mock_session = MagicMock()
    device = DaikinBRP084('127.0.0.1', session=mock_session)
    device.values.update({'mode': 'cool'})

    requests = []
    settings = {'f_dir': 'both', 'vane_vertical': 'down'}
    device._handle_swing_setting(settings, requests)
    device._handle_vane_setting(settings, requests)

    verticals = [r for r in requests if r.name == 'p_05']
    assert len(verticals) == 1  # no duplicate vertical write
    assert verticals[0].value == '17000000'  # the vane value, not swing
    # horizontal swing still applied
    assert any(r.name == 'p_06' for r in requests)


@pytest.mark.asyncio
async def test_null_outdoor_temp(aresponses, client_session):
    """Test that a null outdoor temperature is handled gracefully."""
    mock_response = {
        "responses": [
            {
                "fr": "/dsiot/edge/adr_0100.dgc_status",
                "pc": {
                    "pn": "dgc_status",
                    "pch": [
                        {
                            "pn": "e_1002",
                            "pch": [
                                {"pn": "e_A002", "pch": [{"pn": "p_01", "pv": "01"}]},
                                {
                                    "pn": "e_3001",
                                    "pch": [
                                        {"pn": "p_01", "pv": "0200"},
                                        {"pn": "p_02", "pv": "32"},
                                        {"pn": "p_09", "pv": "0A00"},
                                        {"pn": "p_05", "pv": "000000"},
                                        {"pn": "p_06", "pv": "000000"},
                                    ],
                                },
                                {
                                    "pn": "e_A00B",
                                    "pch": [
                                        {"pn": "p_01", "pv": "18"},
                                        {"pn": "p_02", "pv": "3c"},
                                    ],
                                },
                            ],
                        }
                    ],
                },
                "rsc": 2000,
            },
            {
                "fr": "/dsiot/edge/adr_0200.dgc_status",
                "pc": {
                    "pn": "dgc_status",
                    "pch": [
                        {
                            "pn": "e_1003",
                            "pch": [
                                {
                                    "pn": "e_A00D",
                                    "pch": [{"pn": "p_01", "pv": None}],
                                }
                            ],
                        }
                    ],
                },
                "rsc": 2000,
            },
            {
                "fr": "/dsiot/edge/adr_0100.i_power.week_power",
                "pc": {
                    "pn": "week_power",
                    "pch": [
                        {"pn": "today_runtime", "pv": "0"},
                        {"pn": "datas", "pv": [0, 0, 0, 0, 0, 0, 0]},
                    ],
                },
                "rsc": 2000,
            },
            {
                "fr": "/dsiot/edge.adp_i",
                "pc": {"pn": "adp_i", "pch": [{"pn": "mac", "pv": "112233445566"}]},
                "rsc": 2000,
            },
        ]
    }

    aresponses.add(
        path_pattern="/dsiot/multireq",
        method_pattern="POST",
        response=aresponses.Response(
            status=200,
            text=json.dumps(mock_response),
            headers={"Content-Type": "application/json"},
        ),
    )

    device = DaikinBRP084('ip', session=client_session)
    await device.init()

    assert device.values.get('otemp') == '--'
    assert device.values.get('mode') == 'cool'
    assert device.values.get('htemp') == '24.0'


@pytest.mark.asyncio
async def test_null_compressor_temp(aresponses, client_session):
    """Test that a null compressor temperature does not fail the update."""
    mock_response = {
        "responses": [
            {
                "fr": "/dsiot/edge/adr_0100.dgc_status",
                "pc": {
                    "pn": "dgc_status",
                    "pch": [
                        {
                            "pn": "e_1002",
                            "pch": [
                                {"pn": "e_A002", "pch": [{"pn": "p_01", "pv": "01"}]},
                                {
                                    "pn": "e_3001",
                                    "pch": [
                                        {"pn": "p_01", "pv": "0200"},
                                        {"pn": "p_02", "pv": "32"},
                                        {"pn": "p_09", "pv": "0A00"},
                                        {"pn": "p_05", "pv": "000000"},
                                        {"pn": "p_06", "pv": "000000"},
                                    ],
                                },
                                {
                                    "pn": "e_A00B",
                                    "pch": [
                                        {"pn": "p_01", "pv": "18"},
                                        {"pn": "p_02", "pv": "3c"},
                                    ],
                                },
                            ],
                        }
                    ],
                },
                "rsc": 2000,
            },
            {
                "fr": "/dsiot/edge/adr_0200.dgc_status",
                "pc": {
                    "pn": "dgc_status",
                    "pch": [
                        {
                            "pn": "e_1003",
                            "pch": [
                                {
                                    "pn": "e_A00D",
                                    "pch": [{"pn": "p_01", "pv": "2200"}],
                                },
                                {
                                    "pn": "e_A005",
                                    "pch": [{"pn": "p_01", "pv": None}],
                                },
                            ],
                        }
                    ],
                },
                "rsc": 2000,
            },
            {
                "fr": "/dsiot/edge/adr_0100.i_power.week_power",
                "pc": {
                    "pn": "week_power",
                    "pch": [
                        {"pn": "today_runtime", "pv": "0"},
                        {"pn": "datas", "pv": [0, 0, 0, 0, 0, 0, 0]},
                    ],
                },
                "rsc": 2000,
            },
            {
                "fr": "/dsiot/edge.adp_i",
                "pc": {"pn": "adp_i", "pch": [{"pn": "mac", "pv": "112233445566"}]},
                "rsc": 2000,
            },
        ]
    }

    aresponses.add(
        path_pattern="/dsiot/multireq",
        method_pattern="POST",
        response=aresponses.Response(
            status=200,
            text=json.dumps(mock_response),
            headers={"Content-Type": "application/json"},
        ),
    )

    device = DaikinBRP084("ip", session=client_session)
    await device.init()

    assert device.values.get("otemp") == "17.0"
    assert device.values.get("htemp") == "24.0"
    assert device.support_compressor_temperature is False
    assert device.compressor_temperature is None


@pytest.mark.asyncio
async def test_firmware_version_extraction(aresponses, client_session):
    """Test that firmware version is extracted from adapter info."""
    mock_response = {
        "responses": [
            {
                "fr": "/dsiot/edge/adr_0100.dgc_status",
                "pc": {
                    "pn": "dgc_status",
                    "pch": [
                        {
                            "pn": "e_1002",
                            "pch": [
                                {"pn": "e_A002", "pch": [{"pn": "p_01", "pv": "01"}]},
                                {
                                    "pn": "e_3001",
                                    "pch": [
                                        {"pn": "p_01", "pv": "0200"},
                                        {"pn": "p_02", "pv": "32"},
                                        {"pn": "p_09", "pv": "0A00"},
                                        {"pn": "p_05", "pv": "000000"},
                                        {"pn": "p_06", "pv": "000000"},
                                    ],
                                },
                                {
                                    "pn": "e_A00B",
                                    "pch": [
                                        {"pn": "p_01", "pv": "18"},
                                        {"pn": "p_02", "pv": "3c"},
                                    ],
                                },
                            ],
                        }
                    ],
                },
                "rsc": 2000,
            },
            {
                "fr": "/dsiot/edge/adr_0200.dgc_status",
                "pc": {
                    "pn": "dgc_status",
                    "pch": [
                        {
                            "pn": "e_1003",
                            "pch": [
                                {
                                    "pn": "e_A00D",
                                    "pch": [{"pn": "p_01", "pv": "22"}],
                                }
                            ],
                        }
                    ],
                },
                "rsc": 2000,
            },
            {
                "fr": "/dsiot/edge/adr_0100.i_power.week_power",
                "pc": {
                    "pn": "week_power",
                    "pch": [
                        {"pn": "today_runtime", "pv": "120"},
                        {"pn": "datas", "pv": [100, 200, 300, 400, 500, 600, 700]},
                    ],
                },
                "rsc": 2000,
            },
            {
                "fr": "/dsiot/edge.adp_i",
                "pc": {
                    "pn": "adp_i",
                    "pch": [
                        {"pn": "mac", "pv": "112233445566"},
                        {"pn": "ver", "pv": "3_12_3"},
                    ],
                },
                "rsc": 2000,
            },
        ]
    }

    aresponses.add(
        path_pattern="/dsiot/multireq",
        method_pattern="POST",
        response=aresponses.Response(
            status=200,
            text=json.dumps(mock_response),
            headers={"Content-Type": "application/json"},
        ),
    )

    device = DaikinBRP084('ip', session=client_session)
    await device.init()

    assert device.values.get('ver') == '3_12_3'
    assert device.values.get('mac') == '112233445566'


def test_empty_settings_sends_power_on(client_session):
    """set({}) sends a power-ON request (HA toggle-switch path)."""
    device = DaikinBRP084('ip', session=client_session)
    requests = []
    device._handle_power_setting({}, requests)

    assert len(requests) == 1
    assert requests[0].name == "p_01"
    assert requests[0].value == "01"


def test_stemp_only_no_power_write(client_session):
    """set({'stemp': X}) does not touch power."""
    device = DaikinBRP084('ip', session=client_session)
    device.values['mode'] = 'cool'

    requests = []
    device._handle_power_setting({'stemp': '25.0'}, requests)

    assert len(requests) == 0


def test_f_rate_only_no_power_write(client_session):
    """set({'f_rate': X}) does not touch power."""
    device = DaikinBRP084('ip', session=client_session)
    device.values['mode'] = 'cool'

    requests = []
    device._handle_power_setting({'f_rate': 'auto'}, requests)

    assert len(requests) == 0


def test_mode_off_sends_power_off(client_session):
    """set({'mode': 'off'}) sends power OFF and no mode write."""
    device = DaikinBRP084('ip', session=client_session)
    requests = []
    device._handle_power_setting({'mode': 'off'}, requests)

    assert len(requests) == 1
    assert requests[0].name == "p_01"
    assert requests[0].value == "00"


def test_valid_mode_sends_power_on_and_mode(client_session):
    """set({'mode': 'cool'}) sends power ON followed by mode hex."""
    device = DaikinBRP084('ip', session=client_session)
    requests = []
    device._handle_power_setting({'mode': 'cool'}, requests)

    assert len(requests) == 2
    assert requests[0].value == "01"  # power on
    assert requests[1].value == "0200"  # cool hex


def test_hot_mode_sends_correct_hex(client_session):
    """set({'mode': 'hot'}) maps to hex 0100."""
    device = DaikinBRP084('ip', session=client_session)
    requests = []
    device._handle_power_setting({'mode': 'hot'}, requests)

    assert len(requests) == 2
    assert requests[0].value == "01"  # power on
    assert requests[1].value == "0100"  # hot hex


def test_unrecognized_mode_logs_warning(client_session, caplog):
    """Unrecognized mode sends power ON but no mode write, and logs a warning."""
    import logging

    device = DaikinBRP084('ip', session=client_session)
    requests = []

    with caplog.at_level(logging.WARNING):
        device._handle_power_setting({'mode': 'bogus'}, requests)

    assert len(requests) == 1  # power ON only
    assert requests[0].value == "01"
    assert "Unrecognized mode" in caplog.text
    assert "bogus" in caplog.text


@pytest.mark.asyncio
@pytest.mark.parametrize(
    'method, arg, expected',
    [
        ('set_comfort_mode', 'on', {'comfort': 'on'}),
        ('set_econo_mode', 'off', {'econo': 'off'}),
        ('set_outdoor_quiet_mode', 'on', {'outdoor_quiet': 'on'}),
        ('set_powerful_mode', 'on', {'powerful': 'on'}),
        ('set_vertical_vane', 'down', {'vane_vertical': 'down'}),
    ],
)
async def test_feature_convenience_setters(method, arg, expected):
    """Each convenience setter delegates to set() with the right payload."""
    mock_session = MagicMock()
    device = DaikinBRP084('127.0.0.1', session=mock_session)
    device.set = AsyncMock()

    await getattr(device, method)(arg)

    device.set.assert_awaited_once_with(expected)


@pytest.mark.asyncio
async def test_set_dry_comfort_offset_delegates_to_set():
    """Dry comfort offset convenience setter delegates to set()."""
    mock_session = MagicMock()
    device = DaikinBRP084("127.0.0.1", session=mock_session)
    device.set = AsyncMock()

    await device.set_dry_comfort_offset(-1.5)

    device.set.assert_awaited_once_with({"dry_comfort_offset": -1.5})


@pytest.mark.parametrize(
    'values, support, current',
    [
        ({'comfort': 'on'}, ('support_comfort_mode', 'comfort_mode'), 'on'),
        ({'econo': 'off'}, ('support_econo_mode', 'econo_mode'), 'off'),
        (
            {'outdoor_quiet': 'on'},
            ('support_outdoor_quiet_mode', 'outdoor_quiet_mode'),
            'on',
        ),
        ({'powerful': 'on'}, ('support_powerful_mode', 'powerful_mode'), 'on'),
    ],
)
def test_feature_support_and_current(values, support, current):
    """support_* is True once the value is present; the getter returns it."""
    mock_session = MagicMock()
    device = DaikinBRP084('127.0.0.1', session=mock_session)

    support_prop, current_prop = support
    assert getattr(device, support_prop) is False
    assert getattr(device, current_prop) is None

    device.values.update(values)
    assert getattr(device, support_prop) is True
    assert getattr(device, current_prop) == current


def test_dry_comfort_offset_support_and_current():
    """Dry comfort offset support is reported only once the value is present."""
    mock_session = MagicMock()
    device = DaikinBRP084("127.0.0.1", session=mock_session)

    assert device.support_dry_comfort_offset is False
    assert device.dry_comfort_offset is None

    device.values.update({"dry_comfort_offset": "-1.5"})

    assert device.support_dry_comfort_offset is True
    assert device.dry_comfort_offset == -1.5


def test_vertical_vane_property():
    """vertical_vane reflects the decoded vane position, None when unknown."""
    mock_session = MagicMock()
    device = DaikinBRP084('127.0.0.1', session=mock_session)

    assert device.vertical_vane is None

    device.values.update({'vane_vertical': 'swing'})
    assert device.vertical_vane == 'swing'


def test_extract_optional_readings_guards_missing_containers():
    """A response missing every optional container leaves values unset, no raise."""
    mock_session = MagicMock()
    device = DaikinBRP084('127.0.0.1', session=mock_session)
    device.values['mode'] = 'cool'  # in swing_settings, so the vane path is tried

    # No 'responses' matching any optional path -> every guarded read hits
    # DaikinException and is swallowed.
    device._extract_optional_readings({'responses': []})

    for key in ('comfort', 'econo', 'outdoor_quiet', 'powerful', 'vane_vertical'):
        assert key not in device.values


def test_dry_comfort_offset_missing_optional_reading_stays_unsupported():
    """Missing dry comfort offset leaves support false and current value None."""
    mock_session = MagicMock()
    device = DaikinBRP084("127.0.0.1", session=mock_session)
    device.values["mode"] = "cool"

    device._extract_optional_readings({"responses": []})

    assert "dry_comfort_offset" not in device.values
    assert device.support_dry_comfort_offset is False
    assert device.dry_comfort_offset is None


def test_malformed_dry_comfort_offset_optional_reading_is_skipped():
    """Malformed dry comfort offset values do not fail optional extraction."""
    mock_session = MagicMock()
    device = DaikinBRP084("127.0.0.1", session=mock_session)
    device.values["mode"] = "dry"

    device._extract_optional_readings(
        {
            "responses": [
                {
                    "fr": "/dsiot/edge/adr_0100.dgc_status",
                    "pc": {
                        "pn": "dgc_status",
                        "pch": [
                            {
                                "pn": "e_1002",
                                "pch": [
                                    {
                                        "pn": "e_3001",
                                        "pch": [{"pn": "p_34", "pv": None}],
                                    }
                                ],
                            }
                        ],
                    },
                }
            ]
        }
    )

    assert "dry_comfort_offset" not in device.values


@pytest.mark.parametrize(
    'key, message',
    [
        ('nonexistent', "Path key nonexistent not found"),
        ('temp_settings', "Resolved path is not a list"),
    ],
)
def test_get_path_errors(key, message):
    """get_path raises for missing keys and non-list resolutions."""
    mock_session = MagicMock()
    device = DaikinBRP084('127.0.0.1', session=mock_session)

    with pytest.raises(DaikinException, match=message):
        device.get_path(key)


def test_find_value_by_pn_no_keys():
    """find_value_by_pn with no keys returns None."""
    assert DaikinBRP084.find_value_by_pn({'responses': []}, 'fr') is None


def test_find_value_by_pn_skips_entries_without_pn():
    """Entries lacking a 'pn' key are skipped instead of raising KeyError.

    Regression test for https://github.com/home-assistant/core/issues/179963:
    firmware 3.15.0-g4 returns pc nodes without 'pn', which used to abort
    setup with KeyError: 'pn'.
    """
    response = {
        "responses": [
            {
                "fr": "/dsiot/edge/adr_0100.i_power.week_power",
                "pc": {
                    "pn": "week_power",
                    "pch": [
                        {"pv": "999"},  # malformed: no 'pn'
                        {"pn": "today_runtime", "pv": "120"},
                    ],
                },
            }
        ]
    }

    value = DaikinBRP084.find_value_by_pn(
        response,
        "/dsiot/edge/adr_0100.i_power.week_power",
        "week_power",
        "today_runtime",
    )
    assert value == "120"


def test_find_value_by_pn_missing_key_raises_daikin_exception():
    """A genuinely missing key raises DaikinException, not KeyError."""
    response = {
        "responses": [
            {
                "fr": "/dsiot/edge/adr_0100.i_power.week_power",
                "pc": {"pn": "week_power", "pch": [{"pv": "999"}]},
            }
        ]
    }

    with pytest.raises(DaikinException, match="Key today_runtime not found"):
        DaikinBRP084.find_value_by_pn(
            response,
            "/dsiot/edge/adr_0100.i_power.week_power",
            "week_power",
            "today_runtime",
        )


@pytest.mark.asyncio
async def test_update_status_tolerates_energy_response_without_pn():
    """A week_power payload with pn-less nodes does not abort update_status.

    Mirrors the failure in https://github.com/home-assistant/core/issues/179963:
    energy/runtime data must be optional so device setup can complete.
    """
    device = DaikinBRP084('ip', session=MagicMock())
    device._get_resource = AsyncMock(
        return_value={
            "responses": [
                {
                    "fr": "/dsiot/edge/adr_0100.dgc_status",
                    "pc": {
                        "pn": "dgc_status",
                        "pch": [
                            {
                                "pn": "e_1002",
                                "pch": [
                                    {
                                        "pn": "e_A002",
                                        "pch": [{"pn": "p_01", "pv": "01"}],
                                    },
                                    {
                                        "pn": "e_3001",
                                        "pch": [
                                            {"pn": "p_01", "pv": "0200"},
                                            {"pn": "p_02", "pv": "32"},
                                            {"pn": "p_09", "pv": "0A00"},
                                            {"pn": "p_05", "pv": "000000"},
                                            {"pn": "p_06", "pv": "000000"},
                                        ],
                                    },
                                    {
                                        "pn": "e_A00B",
                                        "pch": [{"pn": "p_01", "pv": "18"}],
                                    },
                                ],
                            }
                        ],
                    },
                },
                {
                    "fr": "/dsiot/edge/adr_0100.i_power.week_power",
                    # Malformed: children lack 'pn' (firmware 3.15.0-g4).
                    "pc": {"pn": "week_power", "pch": [{"pv": "999"}]},
                },
                {
                    "fr": "/dsiot/edge.adp_i",
                    "pc": {
                        "pn": "adp_i",
                        "pch": [{"pn": "mac", "pv": "112233445566"}],
                    },
                },
            ]
        }
    )

    await device.update_status()

    assert device.values['mode'] == 'cool'
    assert device.values['mac'] == '112233445566'
    assert 'today_runtime' not in device.values
    assert 'datas' not in device.values


def _swing_state_response(vertical, horizontal):
    """Build a minimal adr_0100 response exposing cool-mode swing values."""
    return {
        "responses": [
            {
                "fr": "/dsiot/edge/adr_0100.dgc_status",
                "pc": {
                    "pn": "dgc_status",
                    "pch": [
                        {
                            "pn": "e_1002",
                            "pch": [
                                {
                                    "pn": "e_3001",
                                    "pch": [
                                        {"pn": "p_05", "pv": vertical},
                                        {"pn": "p_06", "pv": horizontal},
                                    ],
                                }
                            ],
                        }
                    ],
                },
            }
        ]
    }


@pytest.mark.parametrize(
    'vertical, horizontal, expected',
    [
        ("0F0000", "000000", 'vertical'),
        ("000000", "0F0000", 'horizontal'),
        ("0F0000", "0F0000", 'both'),
        ("000000", "000000", 'off'),
    ],
)
def test_swing_state(vertical, horizontal, expected):
    """Each combination of swing axes maps to the expected state."""
    mock_session = MagicMock()
    device = DaikinBRP084('127.0.0.1', session=mock_session)
    device.values['mode'] = 'cool'

    result = device.get_swing_state(_swing_state_response(vertical, horizontal))
    assert result == expected


def test_swing_state_exception_returns_off():
    """A missing swing container falls back to 'off'."""
    mock_session = MagicMock()
    device = DaikinBRP084('127.0.0.1', session=mock_session)
    device.values['mode'] = 'cool'

    assert device.get_swing_state({'responses': []}) == 'off'


def test_safe_hex_temp_missing():
    """A missing temperature sensor yields '--'."""
    mock_session = MagicMock()
    device = DaikinBRP084('127.0.0.1', session=mock_session)

    assert device._safe_hex_temp({'responses': []}, 'outdoor_temp') == '--'


@pytest.mark.asyncio
async def test_update_status_dry_mode():
    """Dry mode (no temp/fan/swing settings, no sensors) degrades gracefully."""
    device = DaikinBRP084('ip', session=MagicMock())
    device._get_resource = AsyncMock(
        return_value={
            "responses": [
                {
                    "fr": "/dsiot/edge/adr_0100.dgc_status",
                    "pc": {
                        "pn": "dgc_status",
                        "pch": [
                            {
                                "pn": "e_1002",
                                "pch": [
                                    {
                                        "pn": "e_A002",
                                        "pch": [{"pn": "p_01", "pv": "01"}],
                                    },
                                    {
                                        "pn": "e_3001",
                                        "pch": [{"pn": "p_01", "pv": "0500"}],
                                    },
                                    {
                                        "pn": "e_A00B",
                                        "pch": [{"pn": "p_01", "pv": "18"}],
                                    },
                                ],
                            }
                        ],
                    },
                },
                {
                    "fr": "/dsiot/edge.adp_i",
                    "pc": {
                        "pn": "adp_i",
                        "pch": [{"pn": "mac", "pv": "112233445566"}],
                    },
                },
            ]
        }
    )

    await device.update_status()

    assert device.values['mode'] == 'dry'
    assert device.values['stemp'] == '--'
    assert device.values['f_rate'] == 'auto'
    assert device.values['otemp'] == '--'
    assert device.values['hhum'] == '--'
    assert device.values['f_dir'] == 'off'


@pytest.mark.asyncio
async def test_update_status_auto_mode_missing_temp_setpoint(
    aresponses, client_session
):
    """Auto mode without an auto setpoint (e_3001/p_1D) degrades gracefully.

    Regression test for https://github.com/fredrike/pydaikin/issues/72: units
    that only expose cool/hot setpoints (e.g. Urusara X) report no p_1D while
    in auto mode, which used to abort init with "Key p_1D not found".
    """
    auto_mode_pc = {
        "pn": "dgc_status",
        "pch": [
            {
                "pn": "last_ope",
                "pch": [
                    {"pn": "type", "pv": 1},
                    {"pn": "time", "pv": "2025-09-24T17:14:59Z"},
                    {"pn": "chg_flg", "pv": 0},
                ],
            },
            {"pn": "data_model_code", "pv": 26},
            {"pn": "root_entity_name", "pv": "e_1002"},
            {
                "pn": "e_1002",
                "pch": [
                    {
                        "pn": "e_A001",
                        "pch": [
                            {
                                "pn": "p_01",
                                "pv": "0000000000000000000000000000000000000000572D5352544133323246",
                            },
                            {"pn": "p_02", "pv": "000000000000000039373732303043"},
                            {"pn": "p_03", "pv": "1600"},
                            {"pn": "p_07", "pv": "00"},
                            {"pn": "p_08", "pv": "1A000000"},
                            {"pn": "p_09", "pv": "3330"},
                            {"pn": "p_0C", "pv": "00"},
                            {"pn": "p_0D", "pv": "30323631"},
                            {"pn": "p_0E", "pv": "00"},
                            {"pn": "p_0F", "pv": "324337353039383630313844"},
                            {"pn": "p_10", "pv": "3A00"},
                            {"pn": "p_11", "pv": "30"},
                            {"pn": "p_12", "pv": "30"},
                            {"pn": "p_13", "pv": "3432353033323032"},
                            {"pn": "p_14", "pv": "333238303030343235303332"},
                            {
                                "pn": "p_18",
                                "pv": "0000000000000000000000000000000000000000572D5352544133323246",
                            },
                        ],
                    },
                    {
                        "pn": "e_A010",
                        "pch": [
                            {"pn": "p_07", "pv": "00"},
                            {"pn": "p_09", "pv": "05"},
                        ],
                    },
                    {
                        "pn": "e_A004",
                        "pch": [
                            {"pn": "p_02", "pv": "30302D3030"},
                            {"pn": "p_03", "pv": "00"},
                            {"pn": "p_04", "pv": "00"},
                            {"pn": "p_05", "pv": "00"},
                            {"pn": "p_09", "pv": "30302D3030"},
                            {"pn": "p_0A", "pv": "00"},
                            {"pn": "p_0B", "pv": "00"},
                            {"pn": "p_0C", "pv": "00"},
                        ],
                    },
                    {
                        "pn": "e_A002",
                        "pch": [
                            {"pn": "p_01", "pv": "01"},  # Power on
                        ],
                    },
                    {"pn": "e_200B", "pch": []},
                    {
                        "pn": "e_A00B",
                        "pch": [
                            {"pn": "p_01", "pv": "17"},  # Room temp (23°C)
                            {"pn": "p_02", "pv": "37"},  # Humidity (55%)
                            {"pn": "p_05", "pv": "2F00"},
                            {"pn": "p_06", "pv": "3100"},
                            {"pn": "p_10", "pv": "2F00"},
                            {"pn": "p_19", "pv": "3000"},
                            {"pn": "p_1A", "pv": "F8"},
                            {"pn": "p_1B", "pv": "3100"},
                        ],
                    },
                    {
                        "pn": "e_2016",
                        "pch": [
                            {"pn": "p_01", "pv": "037E0022"},
                        ],
                    },
                    {
                        "pn": "e_2015_01",
                        "pch": [
                            {"pn": "p_02", "pv": "0021"},
                            {"pn": "p_03", "pv": "0021"},
                        ],
                    },
                    {
                        "pn": "e_2015_02",
                        "pch": [
                            {"pn": "p_02", "pv": "0026"},
                            {"pn": "p_03", "pv": "0026"},
                        ],
                    },
                    {
                        "pn": "e_2025_01",
                        "pch": [
                            {"pn": "p_02", "pv": "A001"},
                            {"pn": "p_03", "pv": "A001"},
                        ],
                    },
                    {
                        "pn": "e_2025_02",
                        "pch": [
                            {"pn": "p_02", "pv": "5001"},
                            {"pn": "p_03", "pv": "5001"},
                        ],
                    },
                    {
                        "pn": "e_2028",
                        "pch": [
                            {"pn": "p_03", "pv": "3F00"},
                            {"pn": "p_04", "pv": "4000"},
                            {
                                "pn": "e_2007",
                                "pch": [
                                    {"pn": "p_02", "pv": "2F0000"},
                                    {"pn": "p_03", "pv": "756E00"},
                                ],
                            },
                        ],
                    },
                    {
                        "pn": "e_2029",
                        "pch": [
                            {"pn": "p_02", "pv": "0B00"},
                        ],
                    },
                    {
                        "pn": "e_3003",
                        "pch": [
                            {"pn": "p_01", "pv": "05"},
                            {"pn": "p_02", "pv": "01"},
                            {"pn": "p_0C", "pv": "35"},
                            {"pn": "p_1A", "pv": "37"},
                            {"pn": "p_1B", "pv": "00"},
                            {"pn": "p_1C", "pv": "00"},
                            {"pn": "p_20", "pv": "01"},
                            {"pn": "p_21", "pv": "00"},
                            {"pn": "p_22", "pv": "00"},
                            {"pn": "p_25", "pv": "00"},
                            {"pn": "p_26", "pv": "00"},
                            {"pn": "p_27", "pv": "00"},
                            {"pn": "p_28", "pv": "00"},
                            {"pn": "p_29", "pv": "00"},
                            {"pn": "p_2A", "pv": "01"},
                            {"pn": "p_2C", "pv": "00"},
                            {"pn": "p_2D", "pv": "00"},
                            {"pn": "p_2E", "pv": "F8"},
                            {"pn": "p_2F", "pv": "0500"},
                            {"pn": "p_30", "pv": "00"},
                            {"pn": "p_36", "pv": "00"},
                            {"pn": "p_37", "pv": "03"},
                            {"pn": "p_38", "pv": "010000"},
                            {"pn": "p_3A", "pv": "C901"},
                            {"pn": "p_3B", "pv": "0502"},
                            {"pn": "p_3C", "pv": "00"},
                            {"pn": "p_3D", "pv": "00"},
                            {"pn": "p_3E", "pv": "00"},
                            {"pn": "p_41", "pv": "000000324337353039383630313844"},
                            {"pn": "p_4D", "pv": "01"},
                            {"pn": "p_52", "pv": "00"},
                            {"pn": "p_64", "pv": "00"},
                            {"pn": "p_65", "pv": "00"},
                            {"pn": "p_31", "pv": "00002D3030"},
                            {"pn": "p_32", "pv": "00"},
                            {"pn": "p_33", "pv": "00"},
                            {"pn": "p_34", "pv": "00"},
                        ],
                    },
                    {
                        "pn": "e_3001",
                        "pch": [
                            {"pn": "p_01", "pv": "0300"},  # Mode: auto
                            {"pn": "p_02", "pv": "34"},  # Cool setpoint (26°C)
                            {"pn": "p_03", "pv": "32"},  # Hot setpoint (25°C)
                            {"pn": "p_05", "pv": "10000000"},
                            {"pn": "p_06", "pv": "100000"},
                            {"pn": "p_07", "pv": "03000000"},
                            {"pn": "p_08", "pv": "0B0000"},
                            {"pn": "p_09", "pv": "0A00"},
                            {"pn": "p_0A", "pv": "0A00"},
                            {"pn": "p_0B", "pv": "0A"},
                            {"pn": "p_0C", "pv": "06"},
                            {"pn": "p_15", "pv": "00"},
                            {"pn": "p_1C", "pv": "02"},
                            {"pn": "p_1F", "pv": "00"},
                            {"pn": "p_20", "pv": "10000000"},
                            {"pn": "p_21", "pv": "100000"},
                            {"pn": "p_22", "pv": "10000000"},
                            {"pn": "p_23", "pv": "100000"},
                            {"pn": "p_24", "pv": "03000000"},
                            {"pn": "p_25", "pv": "0B0000"},
                            {"pn": "p_26", "pv": "0A00"},  # Auto fan speed
                            {"pn": "p_27", "pv": "0A00"},
                            {"pn": "p_28", "pv": "0A00"},
                            {"pn": "p_29", "pv": "03000000"},
                            {"pn": "p_2A", "pv": "0B0000"},
                            {"pn": "p_2B", "pv": "0A00"},
                            {"pn": "p_2C", "pv": "0A"},
                            {"pn": "p_2D", "pv": "00"},
                            {"pn": "p_2F", "pv": "02"},
                            {"pn": "p_30", "pv": "0B"},
                            {"pn": "p_31", "pv": "01"},
                            {"pn": "p_32", "pv": "0A"},
                            {"pn": "p_33", "pv": "01"},
                            {"pn": "p_36", "pv": "01"},
                            {"pn": "p_45", "pv": "02"},
                        ],
                    },
                    {
                        "pn": "e_A011",
                        "pch": [
                            {"pn": "p_01", "pv": "01"},
                            {"pn": "p_02", "pv": "01"},
                            {"pn": "p_03", "pv": "00"},
                            {"pn": "p_06", "pv": "0000"},
                            {"pn": "p_07", "pv": "0000"},
                            {"pn": "p_08", "pv": "0000"},
                            {"pn": "p_09", "pv": "0000"},
                            {"pn": "p_0A", "pv": "0000"},
                            {"pn": "p_0B", "pv": "0000"},
                            {"pn": "p_0C", "pv": "0000"},
                        ],
                    },
                    {
                        "pn": "e_A006",
                        "pch": [
                            {"pn": "p_0E", "pv": "0000"},
                            {"pn": "p_0F", "pv": "00"},
                            {"pn": "p_10", "pv": "44303030323032303030"},
                            {"pn": "p_11", "pv": "5900"},
                            {"pn": "p_13", "pv": "0F"},
                            {"pn": "p_14", "pv": "01"},
                            {"pn": "p_15", "pv": "30303030303030303030"},
                            {"pn": "p_16", "pv": "0000"},
                            {"pn": "p_1A", "pv": "0000"},
                            {"pn": "p_1B", "pv": "0100"},
                            {"pn": "p_1C", "pv": "0200"},
                        ],
                    },
                ],
            },
        ],
    }
    mock_response = {
        "responses": [
            {"fr": "/dsiot/edge/adr_0100.dgc_status", "pc": auto_mode_pc, "rsc": 2000},
            {
                "fr": "/dsiot/edge.adp_i",
                "pc": {
                    "pn": "adp_i",
                    "pch": [{"pn": "mac", "pv": "112233445566"}],
                },
                "rsc": 2000,
            },
        ]
    }

    aresponses.add(
        path_pattern="/dsiot/multireq",
        method_pattern="POST",
        response=aresponses.Response(
            status=200,
            text=json.dumps(mock_response),
            headers={"Content-Type": "application/json"},
        ),
    )

    device = DaikinBRP084('ip', session=client_session)
    await device.init()
    aresponses.assert_all_requests_matched()

    assert device.values['mode'] == 'auto'
    assert device.values['pow'] == '1'
    assert device.values['stemp'] == '--'
    assert device.values['f_rate'] == 'auto'
    assert device.values['f_dir'] == 'off'
    assert device.values["htemp"] == "23.5"
    assert device.values['hhum'] == '55'
    assert device.values['otemp'] == '--'
    assert device.values['mac'] == '112233445566'


async def test_update_status_dry_comfort_offset():
    """Dry comfort offset is exposed separately from target temperature."""
    device = DaikinBRP084("ip", session=MagicMock())
    device._get_resource = AsyncMock(
        return_value={
            "responses": [
                {
                    "fr": "/dsiot/edge/adr_0100.dgc_status",
                    "pc": {
                        "pn": "dgc_status",
                        "pch": [
                            {
                                "pn": "e_1002",
                                "pch": [
                                    {
                                        "pn": "e_A002",
                                        "pch": [{"pn": "p_01", "pv": "01"}],
                                    },
                                    {
                                        "pn": "e_3001",
                                        "pch": [
                                            {"pn": "p_01", "pv": "0500"},
                                            {"pn": "p_34", "pv": "FE"},
                                        ],
                                    },
                                    {
                                        "pn": "e_A00B",
                                        "pch": [{"pn": "p_01", "pv": "18"}],
                                    },
                                ],
                            }
                        ],
                    },
                },
                {
                    "fr": "/dsiot/edge.adp_i",
                    "pc": {
                        "pn": "adp_i",
                        "pch": [{"pn": "mac", "pv": "112233445566"}],
                    },
                },
            ]
        }
    )

    await device.update_status()

    assert device.values["mode"] == "dry"
    assert device.values["dry_comfort_offset"] == "-1.0"
    assert device.support_dry_comfort_offset is True
    assert device.dry_comfort_offset == -1.0
    assert device.target_temperature is None


@pytest.mark.asyncio
async def test_update_status_missing_mac_raises(caplog):
    """A missing MAC address aborts the status update with a logged error."""
    device = DaikinBRP084('ip', session=MagicMock())
    device._get_resource = AsyncMock(
        return_value={
            "responses": [
                {
                    "fr": "/dsiot/edge/adr_0100.dgc_status",
                    "pc": {"pn": "dgc_status", "pch": []},
                }
            ]
        }
    )

    with pytest.raises(DaikinException):
        await device.update_status()

    assert "Error extracting values" in caplog.text


@pytest.mark.asyncio
async def test_update_status_invalid_response_raises(caplog):
    """A response without 'responses' raises DaikinException."""
    import logging

    device = DaikinBRP084('ip', session=MagicMock())
    device._get_resource = AsyncMock(return_value={})

    with caplog.at_level(logging.INFO):
        with pytest.raises(DaikinException, match="Invalid response from device"):
            await device.update_status()

    assert "Error communicating with device" in caplog.text


@pytest.mark.asyncio
async def test_update_settings_mode_off():
    """_update_settings turns the power flag off when mode is 'off'."""
    device = DaikinBRP084('ip', session=MagicMock())

    requests = []
    device._handle_power_setting({"mode": "off"}, requests)
    await device._update_settings(requests)

    assert device.values['pow'] == '0'
    assert device.values["mode"] == "off"


def test_handle_temperature_setting_unsupported_mode():
    """Temperature setting is skipped when the mode has no temp path."""
    mock_session = MagicMock()
    device = DaikinBRP084('127.0.0.1', session=mock_session)
    device.values['mode'] = 'fan'

    requests = []
    device._handle_temperature_setting({'stemp': '25.0'}, requests)

    assert len(requests) == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    'method, args, message',
    [
        ('set_holiday', ('on',), "Holiday mode not supported"),
        ('set_advanced_mode', ('powerful', '1'), "Advanced mode not supported"),
    ],
)
async def test_unsupported_firmware_features(caplog, method, args, message):
    """Unsupported firmware 2.8.0 features log a debug notice."""
    import logging

    device = DaikinBRP084('127.0.0.1', session=MagicMock())

    with caplog.at_level(logging.DEBUG):
        await getattr(device, method)(*args)

    assert message in caplog.text


@pytest.mark.parametrize(
    'prop',
    ['support_away_mode', 'support_advanced_modes', 'support_zone_count'],
)
def test_unsupported_support_flags(prop):
    """Away/advanced/zone support are all False on firmware 2.8.0."""
    mock_session = MagicMock()
    device = DaikinBRP084('127.0.0.1', session=mock_session)

    assert getattr(device, prop) is False


@pytest.mark.asyncio
async def test_get_resource_http_error(aresponses, client_session):
    """A non-2xx response raises the underlying exception."""
    from aiohttp.client_exceptions import ClientResponseError

    aresponses.add(
        path_pattern="/dsiot/multireq",
        method_pattern="POST",
        response=aresponses.Response(status=500, text="error"),
    )

    device = DaikinBRP084('ip', session=client_session)
    with pytest.raises(ClientResponseError):
        await device._get_resource("")


def _indoor_temp_response(pv, **points):
    """Build a minimal dgc_status response carrying the indoor temperature."""
    points = [
        {"pn": pn, **(value if isinstance(value, dict) else {"pv": value})}
        for pn, value in {"p_01": pv, **points}.items()
    ]
    return {
        "responses": [
            {
                "fr": "/dsiot/edge/adr_0100.dgc_status",
                "pc": {
                    "pn": "dgc_status",
                    "pch": [
                        {
                            "pn": "e_1002",
                            "pch": [
                                {
                                    "pn": "e_A00B",
                                    "pch": points,
                                }
                            ],
                        }
                    ],
                },
            }
        ]
    }


_P05_MD = {"pt": "b", "st": 245, "mi": "C0FF", "mx": "BF00"}


@pytest.mark.parametrize(
    "response, expected",
    [
        # The readings from #197: p_01 is p_05 rounded down
        (_indoor_temp_response("1D", p_05="3B00"), "29.5"),
        (_indoor_temp_response("1F", p_05="3E00"), "31.0"),
        (_indoor_temp_response("1E", p_05="3C00"), "30.0"),
        (_indoor_temp_response("1D", p_05="3A00"), "29.0"),
        # p_06 can differ from p_05 (firmware 3.15.0, #156) and is not read
        (_indoor_temp_response("1C", p_05="3900", p_06="3800"), "28.5"),
        # p_01 is null on some units while p_05 still reports (#167)
        (_indoor_temp_response(None, p_05="3B00"), "29.5"),
        # No p_05: keep the whole degree
        (_indoor_temp_response("1D"), "29.0"),
        (_indoor_temp_response("1D", p_05=None), "29.0"),
        # p_01 is not p_05 rounded down: keep the whole degree
        (_indoor_temp_response("1D", p_05="0000"), "29.0"),
        (_indoor_temp_response("1D", p_05="3C00"), "29.0"),
        (_indoor_temp_response("1D", p_05="3900"), "29.0"),
        # A malformed p_05 never breaks the p_01 reading
        (_indoor_temp_response("1D", p_05="ZZZZ"), "29.0"),
        (_indoor_temp_response("1D", p_05="3B0"), "29.0"),
        (_indoor_temp_response("1D", p_05=""), "29.0"),
        (_indoor_temp_response("1D", p_05="3B"), "29.0"),
        (_indoor_temp_response("1D", p_05="3B0000"), "29.0"),
        (_indoor_temp_response("1D", p_05="3B  "), "29.0"),
        (_indoor_temp_response("1D", p_05=123), "29.0"),
        (_indoor_temp_response(None, p_05="ZZZZ"), "--"),
        (_indoor_temp_response(None, p_05="3B0"), "--"),
        (_indoor_temp_response(None, p_05=""), "--"),
        (_indoor_temp_response(None, p_05="3B"), "--"),
        (_indoor_temp_response(None, p_05="3B  "), "--"),
        (_indoor_temp_response(None, p_05=123), "--"),
        (_indoor_temp_response(None), "--"),
        (_indoor_temp_response(None, p_05=None), "--"),
        # p_05 without a pv never breaks the status read
        (_indoor_temp_response("1D", p_05={}), "29.0"),
        (_indoor_temp_response(None, p_05={}), "--"),
        # The device reports the range of p_05 (#197: -32 to 95.5 °C)
        (_indoor_temp_response(None, p_05={"pv": "3B00", "md": _P05_MD}), "29.5"),
        (_indoor_temp_response("1D", p_05={"pv": "3B00", "md": _P05_MD}), "29.5"),
        (_indoor_temp_response(None, p_05={"pv": "C0FF", "md": _P05_MD}), "-32.0"),
        (_indoor_temp_response(None, p_05={"pv": "BF00", "md": _P05_MD}), "95.5"),
        (_indoor_temp_response(None, p_05={"pv": "BFFF", "md": _P05_MD}), "--"),
        (_indoor_temp_response(None, p_05={"pv": "C000", "md": _P05_MD}), "--"),
        (_indoor_temp_response(None, p_05={"pv": "FF7F", "md": _P05_MD}), "--"),
        # Contradictory limits (mi above mx) leave no valid range
        (
            _indoor_temp_response(
                "1D", p_05={"pv": "3B00", "md": {"mi": "BF00", "mx": "C0FF"}}
            ),
            "29.0",
        ),
        (
            _indoor_temp_response(
                None, p_05={"pv": "3B00", "md": {"mi": "BF00", "mx": "C0FF"}}
            ),
            "--",
        ),
        # Unusable range metadata is ignored
        (_indoor_temp_response(None, p_05={"pv": "3B00", "md": None}), "29.5"),
        (_indoor_temp_response(None, p_05={"pv": "3B00", "md": {"mi": "ZZ"}}), "29.5"),
        ({"responses": []}, "--"),
    ],
)
def test_indoor_temp_prefers_half_degrees(response, expected):
    """Indoor temperature uses e_A00B/p_05 when it agrees with p_01."""
    device = DaikinBRP084("127.0.0.1", session=MagicMock())
    assert device._indoor_temp(response) == expected


@pytest.mark.parametrize(
    "response, expected",
    [
        (_indoor_temp_response("16"), "22.0"),
        (_indoor_temp_response("00"), "0.0"),
        # Some indoor units leave e_A00B/p_01 null while the sensor works and
        # reports elsewhere; this must not abort the whole status update.
        (_indoor_temp_response(None), "--"),
        # Firmware that omits the datapoint entirely.
        ({"responses": []}, "--"),
    ],
)
def test_indoor_temp_tolerates_missing_sensor(response, expected):
    """Indoor temperature yields '--' when null or absent, as outdoor does."""
    device = DaikinBRP084("127.0.0.1", session=MagicMock())
    assert (
        device._safe_hex_temp(
            response, "indoor_temp", divisor=1, decoder=device.hex_to_temp
        )
        == expected
    )


def _outdoor_response(entities):
    """Build a multireq response with the given entities under e_1003."""
    return {
        "responses": [
            {
                "fr": "/dsiot/edge/adr_0200.dgc_status",
                "pc": {
                    "pn": "dgc_status",
                    "pch": [
                        {
                            "pn": "e_1003",
                            "pch": [
                                {
                                    "pn": ent,
                                    "pch": [
                                        {"pn": pn, "pv": pv} for pn, pv in props.items()
                                    ],
                                }
                                for ent, props in entities.items()
                            ],
                        }
                    ],
                },
            }
        ]
    }


@pytest.mark.parametrize(
    "run_flag, freq_hex, running, frequency",
    [
        ("01", "3400", True, 52.0),  # modulating
        ("01", "2C00", True, 44.0),
        ("00", "0000", False, 0.0),  # stopped
        ("00", "0001", False, 256.0),  # second byte is significant
    ],
)
def test_compressor_state(run_flag, freq_hex, running, frequency):
    """e_2006 exposes the compressor run flag and frequency in Hz."""
    device = DaikinBRP084("127.0.0.1", session=MagicMock())
    device.values["mode"] = "hot"

    device._extract_optional_readings(
        _outdoor_response({"e_2006": {"p_01": run_flag, "p_04": freq_hex}})
    )

    assert device.support_compressor_frequency is True
    assert device.compressor_frequency == frequency
    assert device.support_compressor_running is True
    assert device.compressor_running is running


def test_compressor_state_absent_on_models_without_e_2006():
    """Models that do not expose e_2006 keep working, without the values."""
    device = DaikinBRP084("127.0.0.1", session=MagicMock())
    device.values["mode"] = "hot"

    device._extract_optional_readings(_outdoor_response({"e_A005": {"p_01": "8C00"}}))

    assert device.support_compressor_frequency is False
    assert device.compressor_frequency is None
    assert device.support_compressor_running is False
    assert device.compressor_running is None


@pytest.mark.parametrize("freq_hex", ["", "34", "zzzz"])
def test_compressor_frequency_ignores_malformed_values(freq_hex):
    """A truncated or non-hex frequency is skipped instead of raising."""
    device = DaikinBRP084("127.0.0.1", session=MagicMock())
    device.values["mode"] = "hot"

    device._extract_optional_readings(
        _outdoor_response({"e_2006": {"p_01": "01", "p_04": freq_hex}})
    )

    assert device.support_compressor_frequency is False
    assert device.compressor_running is True


@pytest.fixture
def brp084_writer():
    """A writer with known settings and real-device-style write acknowledgements."""
    device = DaikinBRP084("127.0.0.1", session=MagicMock())
    device.values.update(
        {
            "pow": "1",
            "mode": "cool",
            "stemp": "25.0",
            "f_rate": "auto",
            "f_dir": "off",
            "vane_vertical": "off",
            "comfort": "off",
            "econo": "off",
            "outdoor_quiet": "off",
            "powerful": "off",
            "dry_comfort_offset": "0.0",
            "htemp": "24.0",
        }
    )
    device._last_mode = "cool"
    device._mode_settings = {
        tuple(path): None
        for mode in device.MODE_MAP.values()
        for path in device._mode_paths(mode)
    }

    async def acknowledge(_path, params):
        return {
            "responses": [
                {"fr": request["to"], "rsc": 2004} for request in params["requests"]
            ]
        }

    device._get_resource = AsyncMock(side_effect=acknowledge)
    device.update_status = AsyncMock()
    return device


def _confirmed_values(device):
    """Inspect values without invalidating any resource."""
    return {key: device.values.get(key, invalidate=False) for key in device.values}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "settings, expected",
    [
        ({}, {"pow": "1", "mode": "cool"}),
        ({"mode": "off"}, {"pow": "0", "mode": "off"}),
        ({"mode": "hot", "stemp": 26}, {"pow": "1", "mode": "hot", "stemp": "26.0"}),
        ({"stemp": 26}, {"stemp": "26.0", "pow": "1"}),
        ({"f_rate": "quiet"}, {"f_rate": "quiet"}),
        ({"f_rate": "0B00"}, {"f_rate": "quiet"}),
        ({"f_dir": "3d"}, {"f_dir": "both", "vane_vertical": "swing"}),
        ({"f_dir": "horizontal"}, {"f_dir": "horizontal", "vane_vertical": "off"}),
        ({"vane_vertical": "down"}, {"f_dir": "off", "vane_vertical": "down"}),
        (
            {"f_dir": "both", "vane_vertical": "down"},
            {"f_dir": "horizontal", "vane_vertical": "down"},
        ),
        ({"comfort": "01"}, {"comfort": "on"}),
        ({"econo": "on"}, {"econo": "on"}),
        ({"outdoor_quiet": "on"}, {"outdoor_quiet": "on"}),
        ({"powerful": "on"}, {"powerful": "on"}),
        (
            {"mode": "dry", "dry_comfort_offset": -1.5},
            {"mode": "dry", "dry_comfort_offset": "-1.5", "pow": "1"},
        ),
    ],
)
async def test_set_applies_acknowledged_values(brp084_writer, settings, expected):
    """Cache changes reflect encoded writes, including accepted raw inputs."""
    await brp084_writer.set(settings)

    brp084_writer._get_resource.assert_awaited_once()
    brp084_writer.update_status.assert_not_awaited()
    for key, value in expected.items():
        assert brp084_writer.values.get(key, invalidate=False) == value
    assert brp084_writer.values.get("htemp", invalidate=False) == "24.0"
    payload = brp084_writer._get_resource.call_args.kwargs["params"]
    assert all(request["op"] == 3 for request in payload["requests"])


@pytest.mark.asyncio
async def test_set_waits_for_ack_before_changing_values(brp084_writer):
    """Neither requested nor implicit settings change while the write is pending."""
    brp084_writer.values.update({"comfort": "on", "econo": "on"})
    before = _confirmed_values(brp084_writer)
    acknowledge = brp084_writer._get_resource.side_effect

    async def check_pending(path, params):
        assert _confirmed_values(brp084_writer) == before
        return await acknowledge(path, params)

    brp084_writer._get_resource.side_effect = check_pending
    await brp084_writer.set({"powerful": "on"})

    assert brp084_writer.values["powerful"] == "on"
    assert brp084_writer.values["comfort"] == "off"
    assert brp084_writer.values["econo"] == "off"


@pytest.mark.asyncio
async def test_set_preserves_unspecified_swing_axis(brp084_writer):
    """A vane-only write keeps horizontal swing and updates both local views."""
    brp084_writer.values["f_dir"] = "both"

    await brp084_writer.set({"vane_vertical": "down"})

    assert brp084_writer.values["f_dir"] == "horizontal"
    assert brp084_writer.values["vane_vertical"] == "down"


@pytest.mark.asyncio
async def test_set_turns_on_using_last_operating_mode(brp084_writer):
    """Power-on works from off and subsequent partial writes use the saved mode."""
    brp084_writer.values.update({"pow": "0", "mode": "off"})
    brp084_writer._last_mode = "hot"

    await brp084_writer.set({})
    assert brp084_writer.values["pow"] == "1"
    assert brp084_writer.values["mode"] == "hot"

    await brp084_writer.set({"mode": "off"})
    assert brp084_writer.values["pow"] == "0"
    assert brp084_writer.values["mode"] == "off"

    await brp084_writer.set({"stemp": 26})
    assert brp084_writer.values["pow"] == "0"
    assert brp084_writer.values["mode"] == "off"
    assert brp084_writer.values["stemp"] == "26.0"
    payload = brp084_writer._get_resource.call_args.kwargs["params"]
    children = payload["requests"][0]["pc"]["pch"][0]["pch"]
    assert children == [{"pn": "e_3001", "pch": [{"pn": "p_03", "pv": "34"}]}]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "response",
    [
        None,
        [],
        {},
        {"responses": None},
        {"responses": []},
        {"responses": ["not an acknowledgement"]},
        {"responses": [{"fr": "/dsiot/edge/adr_0100.dgc_status"}]},
        {"responses": [{"fr": "/dsiot/edge/adr_0100.dgc_status", "rsc": 4000}]},
        {"responses": [{"fr": "/dsiot/edge/adr_0100.dgc_status", "rsc": 2000}]},
        {"responses": [{"fr": "/dsiot/edge/adr_0200.dgc_status", "rsc": 2004}]},
        {
            "responses": [
                {"fr": "/dsiot/edge/adr_0100.dgc_status", "rsc": 2004},
                {"fr": "/dsiot/edge/adr_0100.dgc_status", "rsc": 4000},
            ]
        },
    ],
)
async def test_set_rejects_failed_or_missing_ack(brp084_writer, response):
    """HTTP success alone and ambiguous acknowledgements cannot confirm a write."""
    before = _confirmed_values(brp084_writer)
    brp084_writer._get_resource.side_effect = None
    brp084_writer._get_resource.return_value = response

    with pytest.raises(DaikinException):
        await brp084_writer.set({"mode": "hot", "stemp": 26})

    assert _confirmed_values(brp084_writer) == before
    assert brp084_writer._last_mode == "cool"
    brp084_writer.update_status.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("failed_target", ["0100", "0200"])
async def test_set_applies_only_acknowledged_targets(brp084_writer, failed_target):
    """Partial success updates the confirmed target but still raises an error."""
    brp084_writer.values["comfort"] = "on"

    async def acknowledge(_path, params):
        return {
            "responses": [
                {
                    "fr": request["to"],
                    "rsc": 4000 if failed_target in request["to"] else 2004,
                }
                for request in params["requests"]
            ]
        }

    brp084_writer._get_resource.side_effect = acknowledge

    with pytest.raises(DaikinException, match="Write not acknowledged"):
        await brp084_writer.set({"powerful": "on"})

    expected = "on" if failed_target == "0100" else "off"
    assert brp084_writer.values["powerful"] == expected
    assert brp084_writer.values["comfort"] == expected
    brp084_writer.update_status.assert_not_awaited()


@pytest.mark.asyncio
async def test_set_transport_failure_preserves_values(brp084_writer):
    """A failed HTTP request leaves requested settings unconfirmed."""
    before = _confirmed_values(brp084_writer)
    brp084_writer._get_resource.side_effect = TimeoutError

    with pytest.raises(TimeoutError):
        await brp084_writer.set({"mode": "hot", "stemp": 26})

    assert _confirmed_values(brp084_writer) == before
    assert brp084_writer._last_mode == "cool"
    brp084_writer.update_status.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "settings",
    [
        {"unknown": "value"},
        {"comfort": "invalid"},
        {"f_rate": "invalid"},
        {"vane_vertical": "invalid"},
        {"dry_comfort_offset": -1.0},
        {"mode": "dry", "dry_comfort_offset": -1.25},
    ],
)
async def test_set_does_not_cache_unsent_values(brp084_writer, settings):
    """Unsupported settings never become confirmed merely by being requested."""
    if settings.get("mode") == "dry":
        brp084_writer.values["mode"] = "dry"
        brp084_writer._last_mode = "dry"
        settings = {"dry_comfort_offset": settings["dry_comfort_offset"]}
    before = _confirmed_values(brp084_writer)

    await brp084_writer.set(settings)

    assert _confirmed_values(brp084_writer) == before
    brp084_writer._get_resource.assert_not_awaited()
    brp084_writer.update_status.assert_not_awaited()


@pytest.mark.asyncio
async def test_set_caches_only_sent_settings_in_mixed_request(brp084_writer):
    """Valid changes do not make ignored fields look successfully applied."""
    await brp084_writer.set({"stemp": 26, "comfort": "invalid"})

    assert brp084_writer.values["stemp"] == "26.0"
    assert brp084_writer.values["comfort"] == "off"


@pytest.mark.asyncio
@pytest.mark.parametrize("feature", ["comfort", "econo", "powerful"])
async def test_acknowledged_feature_does_not_require_cached_mode(
    brp084_writer, feature
):
    """Applying an acknowledged feature must not depend on unrelated mode data."""
    brp084_writer.values.clear()
    brp084_writer._last_mode = None

    await brp084_writer.set({feature: "on"})

    assert brp084_writer.values[feature] == "on"
    assert "mode" not in brp084_writer.values


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", ["success", "failed_ack", "transport", "cancelled"])
async def test_overlapping_writes_use_confirmed_mode(brp084_writer, outcome):
    """Queued setpoints use the preceding result, including failure or cancellation."""
    entered = asyncio.Event()
    release = asyncio.Event()
    queued = asyncio.Event()
    calls = []

    async def acknowledge(_path, params):
        calls.append(params)
        if len(calls) == 1:
            entered.set()
            await release.wait()
            if outcome == "transport":
                raise TimeoutError
        code = 4000 if len(calls) == 1 and outcome == "failed_ack" else 2004
        return {
            "responses": [
                {"fr": request["to"], "rsc": code} for request in params["requests"]
            ]
        }

    async def set_temperature():
        queued.set()
        await brp084_writer.set({"stemp": 26})

    brp084_writer._get_resource.side_effect = acknowledge
    first = asyncio.create_task(brp084_writer.set({"mode": "hot"}))
    second = None
    try:
        await asyncio.wait_for(entered.wait(), 1)
        second = asyncio.create_task(set_temperature())
        await asyncio.wait_for(queued.wait(), 1)
        assert len(calls) == 1
        assert brp084_writer.values["mode"] == "cool"
        assert brp084_writer.values["stemp"] == "25.0"
        if outcome == "cancelled":
            first.cancel()
        else:
            release.set()
        results = await asyncio.wait_for(
            asyncio.gather(first, second, return_exceptions=True), 1
        )
        expected_error = {
            "failed_ack": DaikinException,
            "transport": TimeoutError,
            "cancelled": asyncio.CancelledError,
        }.get(outcome)
        if expected_error:
            assert isinstance(results[0], expected_error)
        else:
            assert results[0] is None
        assert results[1] is None
        mode = "hot" if outcome == "success" else "cool"
        assert brp084_writer.values["mode"] == mode
        assert brp084_writer.values["stemp"] == "26.0"
        written = {
            "responses": [
                {"fr": request["to"], "pc": request["pc"]}
                for request in calls[1]["requests"]
            ]
        }
        assert (
            brp084_writer.find_value_by_pn(
                written, *brp084_writer.get_path("temp_settings", mode)
            )
            == "34"
        )
        assert len(calls) == 2
        brp084_writer.update_status.assert_not_awaited()
    finally:
        for task in (first, second):
            if task is not None and not task.done():
                task.cancel()
        await asyncio.gather(
            *(task for task in (first, second) if task is not None),
            return_exceptions=True,
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["cool", "hot"])
@pytest.mark.parametrize(
    "settings, swing, vane",
    [
        ({"f_dir": "both"}, "both", "swing"),
        ({"vane_vertical": "down"}, "horizontal", "down"),
        ({"f_dir": "both", "vane_vertical": "down"}, "horizontal", "down"),
    ],
)
async def test_off_swing_writes_update_cache(
    brp084_writer, mode, settings, swing, vane
):
    """Acknowledged OFF writes use the saved mode without powering on."""
    brp084_writer.values.update({"pow": "0", "mode": "off", "f_dir": "horizontal"})
    brp084_writer._last_mode = mode

    await brp084_writer.set(settings)

    assert brp084_writer.values["pow"] == "0"
    assert brp084_writer.values["mode"] == "off"
    assert brp084_writer._last_mode == mode
    assert brp084_writer.values["f_dir"] == swing
    assert brp084_writer.values["vane_vertical"] == vane
    brp084_writer._get_resource.assert_awaited_once()
    brp084_writer.update_status.assert_not_awaited()
    payload = brp084_writer._get_resource.call_args.kwargs["params"]
    children = payload["requests"][0]["pc"]["pch"][0]["pch"]
    assert [node["pn"] for node in children] == ["e_3001"]
    vertical = brp084_writer.get_path("swing_settings", mode, "vertical")[-1]
    assert vertical in [node["pn"] for node in children[0]["pch"]]


def test_swing_read_while_off_still_returns_off(brp084_writer):
    """Ordinary reads do not use the saved mode as an implicit override."""
    brp084_writer.values.update({"pow": "0", "mode": "off"})
    response = _swing_state_response("0F0000", "0F0000")

    assert brp084_writer.get_swing_state(response) == "off"
    brp084_writer._extract_optional_readings(response)
    assert brp084_writer.values["vane_vertical"] == "off"


@pytest.fixture
def mode_settings_response():
    """A status read with distinct cooling and heating settings."""
    parameters = {
        "p_01": "0200",
        "p_02": "38",  # Cool: 28 C.
        "p_03": "2C",  # Heat: 22 C.
        "p_09": "0A00",  # Cool: auto.
        "p_0A": "0B00",  # Heat: quiet.
        "p_05": "000000",
        "p_06": "0F0000",
        "p_07": "0F0000",
        "p_08": "000000",
    }
    response = _swing_state_response("000000", "0F0000")
    children = response["responses"][0]["pc"]["pch"][0]["pch"]
    children[0]["pch"] = [{"pn": key, "pv": value} for key, value in parameters.items()]
    children.insert(0, {"pn": "e_A002", "pch": [{"pn": "p_01", "pv": "01"}]})
    response["responses"].append(
        {
            "fr": "/dsiot/edge.adp_i",
            "pc": {"pn": "adp_i", "pch": [{"pn": "mac", "pv": "112233445566"}]},
        }
    )
    return response


@pytest.mark.asyncio
@pytest.mark.parametrize("power", ["00", "01"])
async def test_mode_switch_restores_read_settings(
    brp084_writer, mode_settings_response, power
):
    """Switching modes restores their settings without a post-write read."""
    device = brp084_writer
    mode_settings_response["responses"][0]["pc"]["pch"][0]["pch"][0]["pch"][0]["pv"] = (
        power
    )
    acknowledge = device._get_resource.side_effect
    device._get_resource.side_effect = None
    device._get_resource.return_value = mode_settings_response
    await DaikinBRP084.update_status(device)
    device._get_resource.side_effect = acknowledge
    if power == "00":
        await device.set({})
        assert device.values["mode"] == "cool"
        assert device.values["stemp"] == "28.0"
        assert device.values["f_dir"] == "horizontal"
    device._get_resource.reset_mock()

    await device.set({"mode": "hot", "comfort": "on"})
    assert device.values["stemp"] == "22.0"
    assert device.values["f_rate"] == "quiet"
    assert device.values["f_dir"] == "vertical"
    assert device.values["vane_vertical"] == "swing"

    await device.set({"mode": "cool"})
    assert device.values["stemp"] == "28.0"
    assert device.values["f_rate"] == "auto"
    assert device.values["f_dir"] == "horizontal"
    assert device.values["vane_vertical"] == "off"
    assert device._get_resource.await_count == 2
    device.update_status.assert_not_awaited()


@pytest.mark.asyncio
async def test_mode_cache_tracks_acknowledged_writes(brp084_writer):
    """A write changes only its mode, and is restored on return to that mode."""
    device = brp084_writer
    await device.set({"stemp": 28, "f_rate": "auto", "f_dir": "horizontal"})
    await device.set(
        {"mode": "hot", "stemp": 22, "f_rate": "quiet", "f_dir": "vertical"}
    )
    await device.set({"mode": "cool"})
    assert device.values["stemp"] == "28.0"
    assert device.values["f_rate"] == "auto"
    assert device.values["f_dir"] == "horizontal"

    # A vane-only update retains the other axis in this mode's cache.
    await device.set({"vane_vertical": "swing"})
    await device.set({"mode": "hot"})
    assert device.values["stemp"] == "22.0"
    assert device.values["f_rate"] == "quiet"
    assert device.values["f_dir"] == "vertical"
    await device.set({"mode": "cool"})
    assert device.values["f_dir"] == "both"


@pytest.mark.asyncio
async def test_failed_write_does_not_change_mode_cache(brp084_writer):
    """Failure preserves a previously acknowledged mode's settings."""
    device = brp084_writer
    await device.set({"mode": "hot", "stemp": 22})
    await device.set({"mode": "cool", "stemp": 28})
    acknowledge = device._get_resource.side_effect
    device._get_resource.side_effect = None
    device._get_resource.return_value = {"responses": []}
    with pytest.raises(DaikinException):
        await device.set({"mode": "hot", "stemp": 26})
    assert device.values["mode"] == "cool"
    assert device.values["stemp"] == "28.0"
    device._get_resource.side_effect = acknowledge
    await device.set({"mode": "hot"})
    assert device.values["stemp"] == "22.0"


@pytest.mark.asyncio
async def test_poll_replaces_mode_cache(brp084_writer, mode_settings_response):
    """Polling picks up external changes and drops fields no longer reported."""
    device = brp084_writer
    await device.set({"mode": "hot", "stemp": 26})
    acknowledge = device._get_resource.side_effect
    device._get_resource.side_effect = None
    device._get_resource.return_value = mode_settings_response
    await DaikinBRP084.update_status(device)
    device._get_resource.side_effect = acknowledge
    await device.set({"mode": "hot"})
    assert device.values["stemp"] == "22.0"

    children = mode_settings_response["responses"][0]["pc"]["pch"][0]["pch"][1]["pch"]
    children[:] = [node for node in children if node["pn"] != "p_03"]
    device._get_resource.side_effect = None
    await DaikinBRP084.update_status(device)
    device._get_resource.side_effect = acknowledge
    await device.set({"mode": "hot"})
    assert device.values["stemp"] == "--"


@pytest.mark.asyncio
async def test_uncached_mode_does_not_inherit_settings(brp084_writer):
    """A mode without cached values must not display the preceding mode's values."""
    await brp084_writer.set({"mode": "dry"})
    assert brp084_writer.values["stemp"] == "--"
    assert brp084_writer.values["f_rate"] == "auto"
    assert brp084_writer.values["f_dir"] == "off"
    assert brp084_writer.values["vane_vertical"] == "off"


@pytest.mark.asyncio
@pytest.mark.parametrize("missing_temperature", [False, True])
@pytest.mark.parametrize("mode", ["cool", "hot"])
async def test_missing_mode_settings_refresh_once(
    brp084_writer, mode_settings_response, missing_temperature, mode
):
    """An awaited full read supplies missing settings, or records their absence."""
    device = brp084_writer
    device._mode_settings.clear()
    parameters = mode_settings_response["responses"][0]["pc"]["pch"][0]["pch"][1]["pch"]
    parameters[0]["pv"] = "0100" if mode == "hot" else "0200"
    settings = {"mode": "hot"} if mode == "hot" else {}
    if not settings:
        device.values.update({"pow": "0", "mode": "off"})
    if missing_temperature:
        parameters[:] = [
            node
            for node in parameters
            if node["pn"] != ("p_03" if mode == "hot" else "p_02")
        ]
    acknowledge = device._get_resource.side_effect

    async def respond(path, params):
        if params["requests"][0]["op"] == 2:
            return mode_settings_response
        return await acknowledge(path, params)

    async def refresh():
        await DaikinBRP084.update_status(device)

    device._get_resource.side_effect = respond
    device.update_status.side_effect = refresh
    await device.set(settings)
    assert device.values["mode"] == mode
    expected = "22.0" if mode == "hot" else "28.0"
    assert device.values["stemp"] == ("--" if missing_temperature else expected)
    device.update_status.assert_awaited_once_with()
    assert device._get_resource.await_count == 2
    assert all(
        tuple(path) in device._mode_settings for path in device._mode_paths(mode)
    )

    await device.set({"mode": "cool"})
    await device.set({"mode": "hot"})
    device.update_status.assert_awaited_once_with()
    assert device._get_resource.await_count == 4


@pytest.mark.asyncio
async def test_known_write_settings_do_not_need_full_read(brp084_writer):
    """Explicit settings can fill a mode's cache without any status read."""
    device = brp084_writer
    device._mode_settings.clear()
    await device.set({"mode": "hot", "stemp": 22, "f_rate": "quiet", "f_dir": "both"})
    device.update_status.assert_not_awaited()


@pytest.mark.asyncio
async def test_fallback_failure_preserves_ack_and_releases_lock(brp084_writer):
    """A failed fallback is logged, preserving confirmed values for queued writes."""
    device = brp084_writer
    device._mode_settings.clear()

    async def fail_read():
        device.values.update({"mode": "cool", "stemp": "99.0"})
        device._last_mode = "cool"
        raise DaikinException("Status unavailable")

    device.update_status.side_effect = fail_read
    await device.set({"mode": "hot"})
    device.update_status.assert_awaited_once_with()
    assert device.values["mode"] == "hot"
    assert device.values["stemp"] == "--"
    assert device._last_mode == "hot"
    assert any(
        tuple(path) not in device._mode_settings for path in device._mode_paths("hot")
    )
    await asyncio.wait_for(device.set({"stemp": 23}), 1)
    assert device.values["stemp"] == "23.0"
    device.update_status.assert_awaited_once_with()


@pytest.mark.asyncio
@pytest.mark.parametrize("settings", [{"mode": "off"}, {"stemp": 26}])
async def test_partial_or_off_write_does_not_trigger_fallback(brp084_writer, settings):
    """Only a power-on or mode selection needs to restore target-mode settings."""
    brp084_writer._mode_settings.clear()
    await brp084_writer.set(settings)
    brp084_writer.update_status.assert_not_awaited()


@pytest.mark.asyncio
async def test_failed_ack_does_not_trigger_fallback(brp084_writer):
    """Do not fetch a target mode when its write was not acknowledged."""
    brp084_writer._mode_settings.clear()
    brp084_writer._get_resource.side_effect = None
    brp084_writer._get_resource.return_value = {"responses": []}
    with pytest.raises(DaikinException):
        await brp084_writer.set({"mode": "hot"})
    brp084_writer.update_status.assert_not_awaited()


@pytest.mark.asyncio
async def test_unknown_cached_fan_uses_status_read_fallback(
    brp084_writer, mode_settings_response
):
    """ACK updates and status reads both tolerate an unknown fan code."""
    device = brp084_writer
    fields = mode_settings_response["responses"][0]["pc"]["pch"][0]["pch"][1]["pch"]
    next(node for node in fields if node["pn"] == "p_0A")["pv"] = "FFFF"
    acknowledge = device._get_resource.side_effect
    device._get_resource.side_effect = None
    device._get_resource.return_value = mode_settings_response
    await DaikinBRP084.update_status(device)
    device._get_resource.side_effect = acknowledge

    await device.set({"mode": "hot"})
    assert device.values["mode"] == "hot"
    assert device.values["stemp"] == "22.0"
    assert device.values["f_rate"] == "auto"
    device.update_status.assert_not_awaited()

    fields[0]["pv"] = "0100"
    device._get_resource.side_effect = None
    await DaikinBRP084.update_status(device)
    assert device.values["mode"] == "hot"
    assert device.values["f_rate"] == "auto"


@pytest.fixture
def no_retry_wait(monkeypatch):
    """Skip the real delays between status read retries."""
    monkeypatch.setattr(DaikinBRP084._read_status.retry, "wait", wait_none())


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error", [TimeoutError(), ServerDisconnectedError(), ClientConnectionError()]
)
async def test_status_read_retries_missed_answer(no_retry_wait, error):
    """A missed answer is retried; the next answer is used."""
    device = DaikinBRP084("127.0.0.1", MagicMock())
    answer = {"responses": []}
    device._get_resource = AsyncMock(side_effect=[error, answer])

    assert await device._read_status({"requests": []}) is answer
    assert device._get_resource.await_count == 2


@pytest.mark.asyncio
async def test_status_read_gives_up_after_three_tries(no_retry_wait):
    """A device that stays silent still fails the update, after 3 tries."""
    device = DaikinBRP084("127.0.0.1", MagicMock())
    device._get_resource = AsyncMock(side_effect=TimeoutError())

    with pytest.raises(DaikinException):
        await device.update_status()
    assert device._get_resource.await_count == 3


@pytest.mark.asyncio
async def test_status_read_does_not_retry_http_errors(no_retry_wait):
    """An HTTP error (e.g. 404 on an older adapter) is not retried."""
    device = DaikinBRP084("127.0.0.1", MagicMock())
    device._get_resource = AsyncMock(
        side_effect=ClientResponseError(MagicMock(), (), status=404)
    )

    with pytest.raises(DaikinException):
        await device.update_status()
    assert device._get_resource.await_count == 1


@pytest.mark.asyncio
async def test_write_is_not_retried(no_retry_wait):
    """Writes are sent once, never retried."""
    device = DaikinBRP084("127.0.0.1", MagicMock())
    device._get_resource = AsyncMock(side_effect=TimeoutError())

    with pytest.raises(TimeoutError):
        await device.set({"mode": "cool"})
    assert device._get_resource.await_count == 1


# --- JP DSIOT firmware 3.x (reg=jp, adp_kind=4) ---------------------------
# Fixtures trimmed from live captures of a JP 8F81 (firmware 3_18_0, cool
# mode) and a JP B381 (firmware 3_8_0), both reporting humidity/special
# leaves the EU BRP084 fixtures do not.


def _jp_indoor_response(e_3001, e_3003=None):
    """Build a multireq response with e_3001/e_3003 leaves under e_1002."""
    children = [
        {"pn": "e_A002", "pch": [{"pn": "p_01", "pv": "01"}]},
        {"pn": "e_3001", "pch": e_3001},
    ]
    if e_3003 is not None:
        children.append({"pn": "e_3003", "pch": e_3003})
    return {
        "responses": [
            {
                "fr": "/dsiot/edge/adr_0100.dgc_status",
                "pc": {"pn": "dgc_status", "pch": [{"pn": "e_1002", "pch": children}]},
            }
        ]
    }


def test_jp_humidity_percentage_read():
    """JP 8F81 cool humidity: flag 01 + value count x md.st -> percentage."""
    device = DaikinBRP084('127.0.0.1', session=MagicMock())
    response = _jp_indoor_response(
        [
            {"pn": "p_01", "pv": "0200"},
            {"pn": "p_02", "pv": "2E"},
            {"pn": "p_09", "pv": "0A00"},
            {"pn": "p_05", "pv": "000000"},
            {
                "pn": "p_0B",
                "pv": "0A",
                "md": {"pt": "b", "st": 5, "mi": "0A", "mx": "0C"},
            },
            {"pn": "p_0C", "pv": "01"},
        ]
    )
    settings = device._parse_mode_settings(response, "cool")
    assert settings["shum"] == 50.0
    assert "cool" in device._humidity_modes
    assert device._humidity_steps["cool"] == 5


def test_jp_humidity_off_flag_has_no_target():
    """Flag 00 keeps support (key present) but reports no numeric target."""
    device = DaikinBRP084('127.0.0.1', session=MagicMock())
    response = _jp_indoor_response(
        [
            {"pn": "p_01", "pv": "0200"},
            {"pn": "p_02", "pv": "2E"},
            {"pn": "p_09", "pv": "0A00"},
            {"pn": "p_05", "pv": "000000"},
            {"pn": "p_0B", "pv": "0A", "md": {"pt": "b", "st": 5}},
            {"pn": "p_0C", "pv": "00"},
        ]
    )
    settings = device._parse_mode_settings(response, "cool")
    assert "shum" in settings
    assert settings["shum"] is None


def test_jp_humidity_absent_on_b381():
    """B381 reports no humidity leaf pair -> no shum key at all."""
    device = DaikinBRP084('127.0.0.1', session=MagicMock())
    response = _jp_indoor_response(
        [
            {"pn": "p_01", "pv": "0200"},
            {"pn": "p_02", "pv": "2A"},
            {"pn": "p_09", "pv": "0300"},
            {"pn": "p_05", "pv": "01000000"},
        ]
    )
    assert "shum" not in device._parse_mode_settings(response, "cool")


def test_handle_humidity_setting_writes_flag_and_value():
    """Percentage writes flag 01 plus the encoded count; None writes off."""
    device = DaikinBRP084('127.0.0.1', session=MagicMock())
    device.values.update({'mode': 'cool'})
    device._humidity_modes.add('cool')
    device._humidity_steps['cool'] = 5

    requests = []
    device._handle_humidity_setting({'shum': 55.0}, requests)
    assert [(r.name, r.value) for r in requests] == [('p_0C', '01'), ('p_0B', '0B')]

    requests = []
    device._handle_humidity_setting({'shum': None}, requests)
    assert [(r.name, r.value) for r in requests] == [('p_0C', '00')]

    # Modes never seen with a humidity pair are left alone.
    device.values.update({'mode': 'fan'})
    requests = []
    device._handle_humidity_setting({'shum': 50.0}, requests)
    assert requests == []


def test_jp_special_mode_toggles():
    """Streamer/heat_plus/laundry map to their indoor e_3003 leaves."""
    device = DaikinBRP084('127.0.0.1', session=MagicMock())
    requests = []
    device._handle_feature_toggles(
        {'streamer': 'on', 'heat_plus': 'on', 'laundry': '01'}, requests
    )
    by_name = {r.name: r.value for r in requests}
    assert by_name == {'p_20': '01', 'p_1C': '01', 'p_25': '01'}
    assert all(r.path == ['e_1002', 'e_3003'] for r in requests)


def test_jp_special_modes_extracted_and_model_guarded():
    """8F81 reports streamer/heat_plus/laundry; B381 lacks heat_plus/laundry."""
    device = DaikinBRP084('127.0.0.1', session=MagicMock())
    device.values['mode'] = 'cool'
    device._extract_optional_readings(
        _jp_indoor_response(
            [{"pn": "p_01", "pv": "0200"}],
            e_3003=[
                {"pn": "p_20", "pv": "01"},
                {"pn": "p_1C", "pv": "01"},
                {"pn": "p_25", "pv": "00"},
            ],
        )
    )
    assert device.support_streamer_mode is True
    assert device.streamer_mode == 'on'
    assert device.support_heat_plus_mode is True
    assert device.heat_plus_mode == 'on'
    assert device.support_laundry_mode is True
    assert device.laundry_mode == 'off'

    b381 = DaikinBRP084('127.0.0.1', session=MagicMock())
    b381.values['mode'] = 'cool'
    b381._extract_optional_readings(
        _jp_indoor_response(
            [{"pn": "p_01", "pv": "0200"}],
            e_3003=[{"pn": "p_20", "pv": "01"}],
        )
    )
    assert b381.support_streamer_mode is True
    assert b381.support_heat_plus_mode is False
    assert b381.heat_plus_mode is None
    assert b381.support_laundry_mode is False


@pytest.mark.asyncio
async def test_set_streamer_delegates_to_set():
    """set_streamer now writes through the toggle path instead of logging."""
    device = DaikinBRP084('127.0.0.1', session=MagicMock())
    device.set = AsyncMock()
    await device.set_streamer('on')
    device.set.assert_awaited_once_with({'streamer': 'on'})


def test_jp_humidity_falls_back_to_remembered_mode_when_off():
    """A powered-off unit still reports humidity support via its last mode."""
    device = DaikinBRP084('127.0.0.1', session=MagicMock())
    device._last_mode = 'cool'
    response = _jp_indoor_response(
        [
            {"pn": "p_01", "pv": "0200"},
            {"pn": "p_02", "pv": "2E"},
            {"pn": "p_09", "pv": "0A00"},
            {"pn": "p_05", "pv": "000000"},
            {"pn": "p_0B", "pv": "0A", "md": {"pt": "b", "st": 5}},
            {"pn": "p_0C", "pv": "01"},
        ]
    )
    settings = device._parse_mode_settings(response, "off")
    assert settings["shum"] == 50.0


def test_jp_humidity_write_acknowledgement_keeps_step():
    """A write acknowledgement (no md) must not clobber the learned step."""
    device = DaikinBRP084('127.0.0.1', session=MagicMock())
    full = _jp_indoor_response(
        [
            {"pn": "p_01", "pv": "0200"},
            {"pn": "p_02", "pv": "2E"},
            {"pn": "p_09", "pv": "0A00"},
            {"pn": "p_05", "pv": "000000"},
            {"pn": "p_0B", "pv": "0B", "md": {"pt": "b", "st": 5}},
            {"pn": "p_0C", "pv": "01"},
        ]
    )
    assert device._parse_mode_settings(full, "cool")["shum"] == 55.0
    # Acknowledgement-shaped response: same leaves, no md block.
    ack = _jp_indoor_response(
        [
            {"pn": "p_01", "pv": "0200"},
            {"pn": "p_0B", "pv": "0B"},
            {"pn": "p_0C", "pv": "01"},
        ]
    )
    assert device._parse_mode_settings(ack, "cool")["shum"] == 55.0


@pytest.mark.parametrize(
    "step, expected",
    [
        (5, 5),
        ("5", 5),
        (245, 0.5),
        (0, 1),
        (16, 1),
        (None, 1),
        ("abc", 1),
        (-1, 1),
        (256, 1),
    ],
)
def test_decode_step(step, expected):
    """md.st decodes as low nibble x 10**high nibble; bad input defaults to 1."""
    assert DaikinBRP084.decode_step(step) == expected


def test_jp_humidity_malformed_value_returns_none():
    """A non-hex humidity value leaf decodes to no target instead of raising."""
    device = DaikinBRP084('127.0.0.1', session=MagicMock())
    response = _jp_indoor_response(
        [
            {"pn": "p_01", "pv": "0200"},
            {"pn": "p_0B", "pv": "zz", "md": {"pt": "b", "st": 5}},
            {"pn": "p_0C", "pv": "01"},
        ]
    )
    assert device._parse_humidity(response, "cool") is None


def test_find_md_st_unknown_resource_returns_empty():
    """No matching fr entry (or empty walk) yields an empty step string."""
    assert DaikinBRP084._find_md_st({"responses": []}, ["/x", "a"]) == ""
    assert DaikinBRP084._walk_md_st([], []) == ""


def test_handle_humidity_setting_ignores_non_numeric_target():
    """Named humidity settings are read-only; strings write nothing."""
    device = DaikinBRP084('127.0.0.1', session=MagicMock())
    device.values.update({'mode': 'cool'})
    device._humidity_modes.add('cool')
    requests = []
    device._handle_humidity_setting({'shum': 'auto'}, requests)
    assert requests == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "method, key",
    [("set_heat_plus_mode", "heat_plus"), ("set_laundry_mode", "laundry")],
)
async def test_jp_toggle_setters_delegate_to_set(method, key):
    """Heat Plus and laundry setters go through the toggle write path."""
    device = DaikinBRP084('127.0.0.1', session=MagicMock())
    device.set = AsyncMock()
    await getattr(device, method)('on')
    device.set.assert_awaited_once_with({key: 'on'})
