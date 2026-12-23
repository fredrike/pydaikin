"""Tests for the opt-in get_monitordata diagnostic data of BRP069 units."""

from aiohttp import ClientSession
import pytest
import pytest_asyncio

from pydaikin.daikin_brp069 import DaikinBRP069
from pydaikin.daikin_brp084 import DaikinBRP084

from .brp069_helpers import reset_connection

MONITOR = "/aircon/get_monitordata"

# Unit switched off: outdoor +11.0 °C, heat exchanger +28.0 °C, fan stopped.
# Fields are hex-encoded ASCII; mode=34 ("4") and pow=30 ("0") must not
# overwrite get_control_info's mode and pow.
MONDATA_OFF = (
    "ret=OK,mondata=pv=0,cpv=0,cpv_minor=00,mac=000000000000,fan=303030,tap=41,"
    "mode=34,pow=30,rawrtmp=2b323230,humid=--,trtmp=2b333130,fangl=2b313336,"
    "hetmp=2b323830,itelc=--,eepid=--,cmpfrq=303030,otmp=2b313130,stemp=--"
)
# Same unit at -3.5 °C outside (made up: no sub-zero sample yet)
MONDATA_SUB_ZERO = MONDATA_OFF.replace("otmp=2b313130", "otmp=2d303335")
# Unit heating: outdoor +12.5 °C, heat exchanger +54.5 °C, fan 116
MONDATA_ON = (
    "ret=OK,mondata=pv=0,cpv=0,cpv_minor=00,mac=000000000000,fan=313136,tap=41,"
    "mode=34,pow=31,rawrtmp=2b323530,humid=--,trtmp=2b323635,fangl=2b303431,"
    "hetmp=2b353435,itelc=--,eepid=--,cmpfrq=303831,otmp=2b313235,stemp=--"
)
SENSOR_OFF = "ret=OK,htemp=22.0,hhum=-,otemp=-,err=0,cmpfreq=0"
SENSOR_ON = "ret=OK,htemp=25.0,hhum=-,otemp=12.5,err=0,cmpfreq=81"
CONTROL = "ret=OK,pow=0,mode=4,adv=,stemp=21.0,shum=0,f_rate=A,f_dir=0"


@pytest_asyncio.fixture
async def client_session():
    client_session = ClientSession()
    yield client_session
    await client_session.close()


def _add_status(aresponses, sensor):
    aresponses.add(path_pattern="/aircon/get_sensor_info", response=sensor)
    aresponses.add(path_pattern="/aircon/get_control_info", response=CONTROL)


@pytest.mark.asyncio
async def test_monitor_data_enabled(aresponses, client_session):
    """Decoded fields are exposed and polled with the status."""
    device = DaikinBRP069("127.0.0.1", session=client_session)
    _add_status(aresponses, SENSOR_OFF)
    await device.update_status()
    assert device.outside_temperature is None
    assert not device.support_heat_exchanger_temperature
    assert not device.support_fan_speed

    aresponses.add(path_pattern=MONITOR, response=MONDATA_OFF)
    assert await device.enable_monitor_data()

    # Off: get_sensor_info has no outdoor temperature, the diagnostic data has
    assert device.outside_temperature == 11.0
    assert device.support_heat_exchanger_temperature
    assert device.heat_exchanger_temperature == 28.0
    assert device.support_fan_speed
    assert device.fan_speed == 0
    # Clashing field names are not stored
    assert device.values.get("mode", invalidate=False) == "4"
    assert device.values.get("pow", invalidate=False) == "0"
    assert "aircon/get_monitordata" in device.get_info_resources()

    # On: get_sensor_info's outdoor temperature is used. Only resources whose
    # values were read since the last update are fetched again.
    aresponses.add(path_pattern="/aircon/get_sensor_info", response=SENSOR_ON)
    aresponses.add(path_pattern=MONITOR, response=MONDATA_ON)
    await device.update_status()
    assert device.outside_temperature == 12.5
    assert device.heat_exchanger_temperature == 54.5
    assert device.fan_speed == 116

    aresponses.assert_all_requests_matched()
    aresponses.assert_no_unused_routes()


@pytest.mark.asyncio
async def test_monitor_data_sub_zero(aresponses, client_session):
    """Negative outdoor temperatures keep their sign."""
    device = DaikinBRP069("127.0.0.1", session=client_session)
    aresponses.add(path_pattern=MONITOR, response=MONDATA_SUB_ZERO)
    assert await device.enable_monitor_data()
    assert device.outside_temperature == -3.5


@pytest.mark.parametrize(
    "reply",
    [
        pytest.param((403, "Forbidden"), id="forbidden"),
        pytest.param((404, "Not Found"), id="not_found"),
        pytest.param((200, "ret=NG"), id="rejected"),
        pytest.param((200, "<html></html>"), id="invalid_reply"),
        pytest.param(
            (200, "ret=OK,mondata=pv=0,fan=--,hetmp=--,otmp=--"), id="no_fields"
        ),
        pytest.param(reset_connection, id="connection_error"),
    ],
)
@pytest.mark.asyncio
async def test_monitor_data_unavailable(aresponses, client_session, reply):
    """Units without the data keep polling only the usual resources."""
    device = DaikinBRP069("127.0.0.1", session=client_session)
    if callable(reply):
        # Reads are retried on connection errors
        for _ in range(3):
            aresponses.add(path_pattern=MONITOR, response=reply)
    else:
        aresponses.add(
            path_pattern=MONITOR,
            response=aresponses.Response(status=reply[0], text=reply[1]),
        )

    assert not await device.enable_monitor_data()

    assert "aircon/get_monitordata" not in device.get_info_resources()
    assert not device.support_heat_exchanger_temperature
    assert not device.support_fan_speed
    assert device.outside_temperature is None


@pytest.mark.asyncio
async def test_monitor_data_unsupported_device(aresponses, client_session):
    """Other device types report the data as unavailable without a request."""
    device = DaikinBRP084("127.0.0.1", session=client_session)

    assert not await device.enable_monitor_data()

    assert not aresponses.history
