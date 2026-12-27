"""Test the target temperature limits devices report per mode."""

from unittest.mock import MagicMock

import pytest

from pydaikin.daikin_airbase import DaikinAirBase
from pydaikin.daikin_brp069 import DaikinBRP069
from pydaikin.daikin_brp072c import DaikinBRP072C
from pydaikin.daikin_brp084 import DaikinBRP084
from pydaikin.daikin_skyfi import DaikinSkyFi

# get_model_info of a BRP069 (FW 4_2_303) on an FTXA indoor unit
BRP069_MODEL_INFO = {"temp": "1", "temp_rng": "0", "hmlmt_l": "10.0"}


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        # Heat: hmlmt_l is the lower limit, no upper limit is reported
        ({**BRP069_MODEL_INFO, "pow": "1", "mode": "4"}, (10.0, None)),
        # The last selected mode applies while the unit is off
        ({**BRP069_MODEL_INFO, "pow": "0", "mode": "4"}, (10.0, None)),
        # Other units report a higher heat minimum
        ({"hmlmt_l": "16.0", "pow": "1", "mode": "4"}, (16.0, None)),
        # Cool, auto, dry and fan: no limits reported
        ({**BRP069_MODEL_INFO, "pow": "1", "mode": "3"}, (None, None)),
        ({**BRP069_MODEL_INFO, "pow": "1", "mode": "0"}, (None, None)),
        ({**BRP069_MODEL_INFO, "pow": "1", "mode": "2"}, (None, None)),
        ({**BRP069_MODEL_INFO, "pow": "1", "mode": "6"}, (None, None)),
        # Older adapters without hmlmt_l
        ({"pow": "1", "mode": "4"}, (None, None)),
        ({"hmlmt_l": "--", "pow": "1", "mode": "4"}, (None, None)),
        # No mode read yet, unknown mode
        (BRP069_MODEL_INFO, (None, None)),
        ({**BRP069_MODEL_INFO, "pow": "1", "mode": "9"}, (None, None)),
        # Half degrees
        ({"hmlmt_l": "12.5", "pow": "1", "mode": "4"}, (12.5, None)),
        # Not a finite number
        ({"hmlmt_l": "nan", "pow": "1", "mode": "4"}, (None, None)),
        ({"hmlmt_l": "inf", "pow": "1", "mode": "4"}, (None, None)),
        ({"hmlmt_l": "-inf", "pow": "1", "mode": "4"}, (None, None)),
        ({"hmlmt_l": "", "pow": "1", "mode": "4"}, (None, None)),
        # Upper limits and cool limits, if a device reports them
        ({"hmlmt_l": "10", "hmlmt_h": "30", "mode": "4"}, (10.0, 30.0)),
        ({"hmlmt_h": "30", "mode": "4"}, (None, 30.0)),
        ({"hmlmt_l": "10", "hmlmt_h": "inf", "mode": "4"}, (10.0, None)),
        ({"hmlmt_l": "nan", "hmlmt_h": "30", "mode": "4"}, (None, 30.0)),
        ({"hmlmt_l": "20", "hmlmt_h": "20", "mode": "4"}, (20.0, 20.0)),
        ({"cmlmt_l": "18", "cmlmt_h": "32", "mode": "3"}, (18.0, 32.0)),
        ({"cmlmt_l": "18", "cmlmt_h": "32", "mode": "4"}, (None, None)),
        # Contradictory limits: neither can be trusted
        ({"hmlmt_l": "30", "hmlmt_h": "10", "mode": "4"}, (None, None)),
    ],
)
@pytest.mark.parametrize("device_class", [DaikinBRP069, DaikinBRP072C])
def test_brp069_target_temperature_limits(device_class, values, expected):
    """Expose only the temperature limits reported for the selected mode."""
    device = device_class("127.0.0.1", session=MagicMock())
    device.values.update(values)
    assert (device.min_target_temperature, device.max_target_temperature) == expected


def test_skyfi_reports_no_target_temperature_limits():
    """SKYFi reports no limits, so both properties are None."""
    device = DaikinSkyFi("127.0.0.1", session=MagicMock(), password="secret")
    device.values.update({"pow": "1", "mode": "2"})  # heat
    assert device.min_target_temperature is None
    assert device.max_target_temperature is None


def test_limits_follow_the_mode():
    """The limits change with the mode on the same device."""
    device = DaikinBRP069("127.0.0.1", session=MagicMock())
    device.values.update({"hmlmt_l": "10.0", "cmlmt_l": "18", "cmlmt_h": "32"})
    limits = []
    for mode in ("4", "3", "4"):
        device.values["mode"] = mode
        limits.append((device.min_target_temperature, device.max_target_temperature))
    assert limits == [(10.0, None), (18.0, 32.0), (10.0, None)]


def test_reading_the_limits_keeps_the_cache():
    """Reading the limits does not mark get_model_info for an update."""
    device = DaikinBRP069("127.0.0.1", session=MagicMock())
    device.values.update_by_resource("aircon/get_model_info", BRP069_MODEL_INFO)
    device.values.update_by_resource("aircon/get_control_info", {"mode": "4"})
    assert not device.values.should_resource_be_updated("aircon/get_model_info")

    assert device.min_target_temperature == 10.0
    assert device.max_target_temperature is None

    assert not device.values.should_resource_be_updated("aircon/get_model_info")
    assert not device.values.should_resource_be_updated("aircon/get_control_info")


@pytest.mark.parametrize(
    ("device_class", "values"),
    [
        # AirBase: heat is mode 1; the BRP069 fields are not known to apply
        (DaikinAirBase, {**BRP069_MODEL_INFO, "pow": "1", "mode": "1"}),
        (DaikinBRP084, {"pow": "1", "mode": "hot"}),
    ],
)
def test_adapters_without_limit_fields(device_class, values):
    """AirBase and BRP084 have no limit fields configured."""
    device = device_class("127.0.0.1", session=MagicMock())
    device.values.update(values)
    assert device.min_target_temperature is None
    assert device.max_target_temperature is None
