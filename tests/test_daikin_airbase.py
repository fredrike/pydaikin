"""Verify that init() calls the expected set of endpoints for each Daikin device."""

import asyncio
from unittest.mock import MagicMock

from aiohttp import web
import pytest

from pydaikin.daikin_airbase import DaikinAirBase
from pydaikin.daikin_brp069 import DaikinBRP069
from pydaikin.exceptions import DaikinException

from .test_init import client_session

assert client_session


@pytest.mark.asyncio
async def test_daikinAirBase(aresponses, client_session):
    aresponses.add(
        path_pattern="/skyfi/common/get_datetime",
        method_pattern="GET",
        response="ret=OK,sta=2,cur=2023/8/27 21:54:1,reg=eu,dst=1,zone=313",
    )
    aresponses.add(
        path_pattern="/skyfi/common/basic_info",
        method_pattern="GET",
        response="ret=OK,type=aircon,reg=eu,dst=1,ver=1_2_54,rev=203DE8C,pow=1,err=0,location=0,name=%4e%6f%74%74%65,icon=3,method=home only,port=30050,id=,pw=,lpw_flag=0,adp_kind=3,pv=3.20,cpv=3,cpv_minor=20,led=1,en_setzone=1,mac=409F38D107AC,adp_mode=run,en_hol=0,ssid1=Pinguino Curioso,radio1=-35,grp_name=,en_grp=0",
    )
    aresponses.add(
        path_pattern="/skyfi/aircon/get_control_info",
        method_pattern="GET",
        response="ret=OK,pow=1,mode=0,adv=,stemp=M,shum=50,dt1=25.0,dt2=M,dt3=25.0,dt4=25.0,dt5=25.0,dt7=25.0,dh1=AUTO,dh2=50,dh3=0,dh4=0,dh5=0,dh7=AUTO,dhh=50,b_mode=2,b_stemp=M,b_shum=50,alert=255,f_rate=5,f_dir=0,b_f_rate=5,b_f_dir=0,dfr1=5,dfr2=5,dfr3=A,dfr4=5,dfr5=5,dfr6=3,dfr7=5,dfrh=5,dfd1=0,dfd2=0,dfd3=2,dfd4=0,dfd5=0,dfd6=2,dfd7=0,dfdh=0,dmnd_run=0,en_demand=0",
    )
    aresponses.add(
        path_pattern="/skyfi/aircon/get_model_info",
        method_pattern="GET",
        response="ret=OK,model=NOTSUPPORT,type=N,pv=3.20,cpv=3,cpv_minor=20,mid=NA,humd=0,s_humd=0,acled=0,land=0,elec=1,temp=1,temp_rng=0,m_dtct=1,ac_dst=--,disp_dry=0,dmnd=1,en_scdltmr=1,en_frate=1,en_fdir=1,s_fdir=3,en_rtemp_a=0,en_spmode=7,en_ipw_sep=1,en_mompow=0,hmlmt_l=10.0",
    )
    aresponses.add(
        path_pattern="/skyfi/aircon/get_sensor_info",
        method_pattern="GET",
        response="ret=OK,htemp=25.0,stemp=25.0,hhum=-,otemp=21.0,err=0,cmpfreq=40",
    )
    aresponses.add(
        path_pattern="/skyfi/aircon/get_zone_setting",
        method_pattern="GET",
        response="ret=OK,zone_name=Zone%201;Zone%202;Zone%203;Zone%204;Zone%205;Zone%206;Zone%207;Zone%208,zone_onoff=0;0;0;0;0;0;0;0",
    )

    device = DaikinAirBase('ip', session=client_session)

    await device.init()

    aresponses.assert_all_requests_matched()
    aresponses.assert_no_unused_routes()

    assert device['mode'] == '0'
    assert device.represent('mode') == ('mode', 'fan')
    assert device['model'] == 'Airbase BRP15B61'
    assert device.support_away_mode is False
    assert device.support_fan_rate is True
    assert device.fan_rate == [
        'Auto',
        'Low',
        'Mid',
        'High',
        'Low/Auto',
        'Mid/Auto',
        'High/Auto',
    ]
    assert device.represent('f_rate')[1].title() == 'High'
    assert device.support_swing_mode is False
    assert device.inside_temperature == 25.0
    assert device.target_temperature == 25.0
    assert device.outside_temperature == 21.0
    assert device.zones == [
        ('Zone 1', '0', 0),
        ('Zone 2', '0', 0),
        ('Zone 3', '0', 0),
        ('Zone 4', '0', 0),
        ('Zone 5', '0', 0),
        ('Zone 6', '0', 0),
        ('Zone 7', '0', 0),
        ('Zone 8', '0', 0),
    ]

    # test setting fan to mid
    fan_mode = 'Mid'
    aresponses.add(
        path_pattern="/skyfi/aircon/get_control_info",
        method_pattern="GET",
        response="ret=OK,pow=1,mode=0,adv=,stemp=25.0,shum=50,f_rate=A,f_dir=0,f_auto=0",
    )
    aresponses.add(
        path_pattern="/skyfi/aircon/set_control_info",
        method_pattern="GET",
        response="ret=OK,f_airside=0,f_auto=0,f_dir=0,f_rate=3,lpw=,mode=2,pow=1,shum=50,stemp=M",
    )
    await device.set({'fan rate': fan_mode})
    aresponses.assert_all_requests_matched()
    assert device.represent('fan rate')[1].title() == fan_mode

    # test setting fan to low/auto
    fan_mode = 'Low/Auto'
    aresponses.add(
        path_pattern="/skyfi/aircon/get_control_info",
        method_pattern="GET",
        response="ret=OK,pow=1,mode=0,adv=,stemp=25.0,shum=50,f_rate=A,f_dir=0,f_auto=0",
    )
    aresponses.add(
        path_pattern="/skyfi/aircon/set_control_info",
        method_pattern="GET",
        response="ret=OK,f_airside=0,f_auto=1,f_dir=0,f_rate=1a,lpw=,mode=2,pow=1,shum=50,stemp=M",
    )
    await device.set({'fan rate': fan_mode})
    aresponses.assert_all_requests_matched()
    assert device.represent('fan rate')[1].title() == fan_mode

    # test setting mode to cool
    mode = 'cool'
    aresponses.add(
        path_pattern="/skyfi/aircon/get_control_info",
        method_pattern="GET",
        response="ret=OK,pow=1,mode=0,adv=,stemp=25.0,shum=50,f_rate=A,f_dir=0,f_auto=1",
    )
    aresponses.add(
        path_pattern="/skyfi/aircon/set_control_info",
        method_pattern="GET",
        response="ret=OK,f_airside=0,f_auto=1,f_dir=0,f_rate=A,lpw=,mode=2,pow=1,shum=50,stemp=M",
    )
    await device.set({'mode': mode})
    aresponses.assert_all_requests_matched()
    assert device.represent("mode") == ('mode', mode)

    # test setting mode to off
    mode = 'off'
    aresponses.add(
        path_pattern="/skyfi/aircon/get_control_info",
        method_pattern="GET",
        response="ret=OK,pow=1,mode=2,adv=,stemp=20.0,shum=50,f_rate=A,f_dir=0,f_auto=1",
    )
    aresponses.add(
        path_pattern="/skyfi/aircon/set_control_info",
        method_pattern="GET",
        response="ret=OK,f_airside=0,f_auto=1,f_dir=0,f_rate=A,lpw=,mode=2,pow=0,shum=50,stemp=M",
    )
    await device.set({'mode': mode})
    aresponses.assert_all_requests_matched()
    assert device.represent("mode") == ('mode', mode)

    # test setting zone
    aresponses.add(
        path_pattern="/skyfi/aircon/get_zone_setting",
        method_pattern="GET",
        response="ret=OK,zone_name=Zone%201;Zone%202;Zone%203;Zone%204;Zone%205;Zone%206;Zone%207;Zone%208,zone_onoff=0;0;0;0;0;0;0;0",
    )
    aresponses.add(
        path_pattern="/skyfi/aircon/set_zone_setting",
        method_pattern="GET",
        response="ret=OK,zone_name=Zone%201;Zone%202;Zone%203;Zone%204;Zone%205;Zone%206;Zone%207;Zone%208,zone_onoff=1;0;0;0;0;0;0;0",
    )
    await device.set_zone(0, 'zone_onoff', '1')
    aresponses.assert_all_requests_matched()


@pytest.mark.parametrize(
    'values, expected',
    [
        ({'otemp': '40'}, True),  # outside temperature is supported
        ({'otemp': '25.5'}, True),  # outside temperature is supported (float value)
        ({'otemp': '-6.9'}, True),  # outside temperature is supported (negative value)
        ({'otemp': '-'}, False),  # outside temperature is not supported (non-numeric)
        ({}, False),  # 'otemp' key not present
    ],
)
def test_support_outside_temperature(values, expected):
    """Test the support_outside_temperature property."""
    mock_session = MagicMock()
    device = DaikinAirBase('127.0.0.1', session=mock_session)
    device.values.update(values)
    assert device.support_outside_temperature is expected


@pytest.mark.parametrize(
    "values, expected",
    [
        ({"f_rate": "5", "en_frate": "1", "en_linear_zone": "0"}, True),
        ({"f_rate": "5", "en_frate": "1", "en_linear_zone": "1"}, False),
        ({"f_rate": "5", "en_frate": "0", "en_linear_zone": "0"}, False),
        ({"f_rate": "5"}, True),
        ({"en_frate": "1", "en_linear_zone": "0"}, False),
    ],
)
def test_support_fan_rate(values, expected):
    """Test manual fan-rate support for AirBase controllers."""
    device = DaikinAirBase("127.0.0.1", session=MagicMock())
    device.values.update(values)
    assert device.support_fan_rate is expected


@pytest.mark.parametrize(
    'values, expected',
    [
        ({'otemp': '40'}, 40.0),
        ({'otemp': '25.5'}, 25.5),
        ({'otemp': '-6.9'}, -6.9),
        ({'otemp': '-'}, None),
        ({}, None),  # 'otemp' key not present
    ],
)
def test_outside_temperature(values, expected):
    """Test the outside_temperature property."""
    mock_session = MagicMock()
    device = DaikinAirBase('127.0.0.1', session=mock_session)
    device.values.update(values)
    assert device.outside_temperature == expected


def test_fan_rate_steps2_no_auto():
    """fan_rate with frate_steps=2 and no auto fan."""
    device = DaikinAirBase('127.0.0.1', session=MagicMock())
    device.values.update({"frate_steps": "2", "en_frate_auto": "0"})
    assert device.fan_rate == ["Low", "High"]


def test_fan_rate_steps2_with_auto():
    """fan_rate with frate_steps=2 and auto fan enabled."""
    device = DaikinAirBase('127.0.0.1', session=MagicMock())
    device.values.update({"frate_steps": "2", "en_frate_auto": "1"})
    assert device.fan_rate == ["Auto", "Mid", "High", "Mid/Auto"]


def test_fan_rate_no_auto():
    """fan_rate when the auto fan speed is disabled."""
    device = DaikinAirBase('127.0.0.1', session=MagicMock())
    device.values.update({"en_frate_auto": "0"})
    assert device.fan_rate == ["Low", "Mid", "High"]


@pytest.mark.asyncio
async def test_init_empty_values_raises(monkeypatch):
    """init raises DaikinException when no values were fetched."""
    device = DaikinAirBase('127.0.0.1', session=MagicMock())

    async def noop_init(self):
        pass

    monkeypatch.setattr(DaikinBRP069, "init", noop_init)
    with pytest.raises(DaikinException):
        await device.init()


@pytest.mark.asyncio
async def test_update_settings_f_rate_updates_f_auto(aresponses, client_session):
    """Setting f_rate updates the f_auto flag accordingly."""
    aresponses.add(
        path_pattern="/skyfi/aircon/get_control_info",
        method_pattern="GET",
        response="ret=OK,pow=1,mode=0,stemp=25.0,shum=50,f_rate=A,f_dir=0,f_auto=0",
    )

    device = DaikinAirBase('ip', session=client_session)
    await device._update_settings({"f_rate": "1a"})
    aresponses.assert_all_requests_matched()

    assert device.values["f_auto"] == "1"


@pytest.mark.asyncio
async def test_update_settings_f_auto_restores_suffix(aresponses, client_session):
    """The auto mode in the response reinstates the 'a' suffix on f_rate."""
    aresponses.add(
        path_pattern="/skyfi/aircon/get_control_info",
        method_pattern="GET",
        response="ret=OK,pow=1,mode=2,stemp=25.0,shum=50,f_rate=A,f_dir=0,f_auto=0,auto2=1",
    )

    device = DaikinAirBase('ip', session=client_session)
    await device._update_settings({"stemp": "25.0"})
    aresponses.assert_all_requests_matched()

    assert device.values["f_auto"] == "1"
    assert device.values["f_rate"] == "Aa"


def test_zones_without_zone_name():
    """zones returns None when no zone_name is reported."""
    device = DaikinAirBase('127.0.0.1', session=MagicMock())
    assert device.zones is None


def test_zones_with_zone_count():
    """zones is sliced to the number of enabled zones."""
    device = DaikinAirBase('127.0.0.1', session=MagicMock())
    device.values.update(
        {
            "zone_name": "Zone 1;Zone 2;Zone 3",
            "zone_onoff": "1;0;1",
            "en_zone": "2",
        }
    )
    assert device.zones == [("Zone 1", "1", 0), ("Zone 2", "0", 0)]


@pytest.mark.parametrize(
    "values, expected",
    [
        (
            {"mode": "1"},
            [("Zone 1", "1", 20.0), ("Zone 2", "0", 21.0), ("Zone 3", "1", 22.0)],
        ),
        (
            {"mode": "2"},
            [("Zone 1", "1", 25.0), ("Zone 2", "0", 26.0), ("Zone 3", "1", 27.0)],
        ),
        (
            {"mode": "3", "operate": "2"},
            [("Zone 1", "1", 25.0), ("Zone 2", "0", 26.0), ("Zone 3", "1", 27.0)],
        ),
        (
            {"mode": "3", "operate": "1"},
            [("Zone 1", "1", 20.0), ("Zone 2", "0", 21.0), ("Zone 3", "1", 22.0)],
        ),
        (
            {"mode": "0"},
            [("Zone 1", "1", 24.0), ("Zone 2", "0", 24.0), ("Zone 3", "1", 24.0)],
        ),
    ],
)
def test_zones_with_zone_temperature(values, expected):
    """zones reports per-zone temperatures when supported."""
    device = DaikinAirBase('127.0.0.1', session=MagicMock())
    device.values.update(
        {
            "zone_name": "Zone 1;Zone 2;Zone 3",
            "zone_onoff": "1;0;1",
            "lztemp_c": "25;26;27",
            "lztemp_h": "20;21;22",
            "stemp": "24",
            **values,
        }
    )
    assert device.zones == expected


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "mode, expected_key",
    [
        ("1", "lztemp_h"),
        ("2", "lztemp_c"),
        ("3", "lztemp_h"),
    ],
)
async def test_set_zone_temperature(aresponses, client_session, mode, expected_key):
    """set_zone maps the temperature to the active mode's zone list."""
    aresponses.add(
        path_pattern="/skyfi/aircon/get_zone_setting",
        method_pattern="GET",
        response="ret=OK,zone_name=Zone%201;Zone%202,zone_onoff=1;0,lztemp_c=25.0;25.0,lztemp_h=20.0;20.0",
    )
    aresponses.add(
        path_pattern="/skyfi/aircon/set_zone_setting",
        method_pattern="GET",
        response="ret=OK",
    )

    device = DaikinAirBase('ip', session=client_session)
    device.values["mode"] = mode
    if mode == "3":
        device.values["operate"] = "1"
    await device.set_zone(0, "lztemp", "26")
    aresponses.assert_all_requests_matched()

    assert "26" in device.values[expected_key]


@pytest.mark.asyncio
async def test_set_zone_unknown_key_raises(aresponses, client_session):
    """set_zone raises KeyError for an unsupported key."""
    aresponses.add(
        path_pattern="/skyfi/aircon/get_zone_setting",
        method_pattern="GET",
        response="ret=OK,zone_name=Zone%201;Zone%202,zone_onoff=1;0",
    )

    device = DaikinAirBase('ip', session=client_session)
    device.values["mode"] = "0"
    with pytest.raises(KeyError):
        await device.set_zone(0, "lztemp", "26")
    aresponses.assert_all_requests_matched()


@pytest.mark.asyncio
async def test_concurrent_set_zone_preserves_both_zones(aresponses, client_session):
    """Concurrent zone changes are serialised so neither is lost."""
    zone_onoff = "0;0"
    writes = []

    async def get_zone_setting(_request):
        return web.Response(
            text=(f"ret=OK,zone_name=Zone%201;Zone%202,zone_onoff={zone_onoff}")
        )

    async def set_zone_setting(request):
        nonlocal zone_onoff
        zone_onoff = request.query["zone_onoff"]
        writes.append(zone_onoff)
        return web.Response(text="ret=OK")

    aresponses.add(
        path_pattern="/skyfi/aircon/get_zone_setting",
        method_pattern="GET",
        response=get_zone_setting,
        repeat=2,
    )
    aresponses.add(
        path_pattern="/skyfi/aircon/set_zone_setting",
        method_pattern="GET",
        response=set_zone_setting,
        repeat=2,
    )

    device = DaikinAirBase("ip", session=client_session)

    await asyncio.gather(
        device.set_zone(0, "zone_onoff", "1"),
        device.set_zone(1, "zone_onoff", "1"),
    )

    aresponses.assert_all_requests_matched()
    aresponses.assert_no_unused_routes()
    assert writes == ["1;0", "1;1"]
    assert zone_onoff == "1;1"
