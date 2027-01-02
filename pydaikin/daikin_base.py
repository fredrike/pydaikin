"""Pydaikin base appliance, represent a Daikin device."""

import asyncio
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import functools
import logging
import math
import socket
from ssl import SSLContext
from typing import Optional, Self
from urllib.parse import unquote

from aiohttp import ClientSession, ClientTimeout, RequestInfo
from aiohttp.client_exceptions import (
    ClientOSError,
    ClientResponseError,
    ServerDisconnectedError,
)
from aiohttp.web_exceptions import HTTPForbidden
from tenacity import (
    before_sleep_log,
    retry,
    retry_all,
    retry_if_exception_type,
    stop_after_attempt,
    wait_random_exponential,
)

from .discovery import get_name
from .power import ATTR_COOL, ATTR_HEAT, ATTR_TOTAL, TIME_TODAY, DaikinPowerMixin
from .response import parse_response
from .values import ApplianceValues

_LOGGER = logging.getLogger(__name__)


def _is_read(retry_state) -> bool:
    """Only reads are retried: a failed write may still have been applied."""
    return not retry_state.kwargs.get("strict", False)


def _without_credentials(func):
    """Re-raise ClientResponseError without the credentials of the request.

    The query string carries the SkyFi password or the BRP072C key, and the
    X-Daikin-uuid header authenticates BRP072C requests. Type, status,
    message and response headers are kept.
    """

    @functools.wraps(func)
    async def wrapper(self, *args, **kwargs):
        try:
            return await func(self, *args, **kwargs)
        except ClientResponseError as err:
            error = err
        # Raised outside the except block: the original stays out of __context__
        info = error.request_info
        headers = info.headers.copy()
        for name in self.headers:
            headers.popall(name, None)
        request_info = RequestInfo(
            info.url.with_query(None),
            info.method,
            type(info.headers)(headers),
            info.real_url.with_query(None),
        )
        # repr() shows the URL of each redirect: keep the history only without query
        history = error.history
        if any(response.url.query_string for response in history):
            history = ()
        raise type(error)(
            request_info,
            history,
            status=error.status,
            message=error.message,
            headers=error.headers,
        ).with_traceback(error.__traceback__)

    return wrapper


# pylint: disable-next=too-many-public-methods,too-many-instance-attributes
class Appliance(DaikinPowerMixin):
    """Daikin main appliance class."""

    base_url: str
    session: Optional[ClientSession]
    ssl_context: Optional[SSLContext] = None

    # Class attributes for subclasses to override
    # Maps Daikin internal values to human-readable strings (e.g., mode: {"3": "cool"})
    TRANSLATIONS: dict[str, dict[str, str]] = {}

    # Maps internal keys to display names (e.g., {"f_rate": "Fan Rate"})
    VALUES_TRANSLATION: dict[str, str] = {}

    # List of keys to display in summary output (overridden by subclasses)
    VALUES_SUMMARY: list[str] = []

    # List of HTTP resource paths to fetch during status updates (overridden by subclasses)
    INFO_RESOURCES: list[str] = []

    # Maps resource paths to key renames applied before storing in the flat
    # values dict.  Use when different endpoints return the same key name with
    # different semantics (e.g. "mode" in get_control_info vs get_demand_control).
    RESOURCE_KEY_MAP: dict[str, dict[str, str]] = {}

    # Maximum number of concurrent HTTP requests to device
    MAX_CONCURRENT_REQUESTS = 4

    # Target temperature resolution in °C reported to consumers
    TARGET_TEMPERATURE_STEP = 1.0

    # Per mode (human name, see TRANSLATIONS): the values keys of the lowest
    # and highest target temperature the device reports; None if not reported
    TARGET_TEMPERATURE_LIMIT_KEYS: dict[str, tuple[Optional[str], Optional[str]]] = {}

    def __init_subclass__(cls, **kwargs):
        """Validate that concrete subclasses override required class attributes."""
        super().__init_subclass__(**kwargs)

        # Only validate classes that inherit directly from Appliance. Intermediate
        # subclasses (e.g. DaikinAirBase(DaikinBRP069)) inherit the overrides.
        if Appliance not in cls.__bases__:
            return

        required_overrides = (
            "TRANSLATIONS",
            "VALUES_TRANSLATION",
            "VALUES_SUMMARY",
            "INFO_RESOURCES",
        )
        for attr in required_overrides:
            if attr not in cls.__dict__:
                raise TypeError(
                    f"{cls.__name__} must override class attribute '{attr}' "
                    "(inherited from Appliance)"
                )

        if not cls.TRANSLATIONS:
            raise ValueError(
                f"{cls.__name__}.TRANSLATIONS must not be empty - "
                "define at least one translation"
            )

    @classmethod
    def daikin_to_human(cls, dimension, value):
        """Return converted values from Daikin to Human."""
        return cls.TRANSLATIONS.get(dimension, {}).get(value, str(value))

    @classmethod
    def human_to_daikin(cls, dimension, value):
        """Return converted values from Human to Daikin."""
        translations_rev = {
            dim: {v: k for k, v in item.items()}
            for dim, item in cls.TRANSLATIONS.items()
        }
        return translations_rev.get(dimension, {}).get(value, value)

    @classmethod
    def daikin_values(cls, dimension):
        """Return sorted list of translated values."""
        return sorted(list(cls.TRANSLATIONS.get(dimension, {}).values()))

    @staticmethod
    def parse_response(response_body):
        """Parse response from Daikin.
        Subclassed by submodules with own implementation"""
        return parse_response(response_body)

    @staticmethod
    def translate_mac(value):
        """Return translated MAC address."""
        return ':'.join(value[i : i + 2] for i in range(0, len(value), 2))

    @staticmethod
    def discover_ip(device_id):
        """Return translated name to ip address."""
        try:
            socket.inet_aton(device_id)
            device_ip = device_id  # id is an IP
        except socket.error:
            device_ip = None

        if device_ip is None:
            # id is a common name, try discovery
            device_name = get_name(device_id)
            if device_name is None:
                # try DNS
                try:
                    device_ip = socket.gethostbyname(device_id)
                except socket.gaierror as exc:
                    raise ValueError(f"no device found for {device_id}") from exc
            else:
                device_ip = device_name['ip']
        return device_id

    def __init__(self, device_id, session: Optional[ClientSession] = None) -> None:
        """Init the pydaikin appliance, representing one Daikin device."""
        self.values = ApplianceValues()
        if session:
            self.session = session
            self._own_session = False
        else:
            self.session = ClientSession()
            self._own_session = True
        self.headers: dict = {}
        self._energy_consumption_history = defaultdict(list)
        if session:
            self.device_ip = device_id
        else:
            self.device_ip = self.discover_ip(device_id)

        self.base_url = f"http://{self.device_ip}"

        self.request_semaphore = asyncio.Semaphore(value=self.MAX_CONCURRENT_REQUESTS)
        # Request coalescing: track in-flight requests to avoid duplicate calls
        self._pending_requests: dict[str, asyncio.Task] = {}

    async def aclose(self):
        """Clean up resources (close session if owned)."""
        if (
            getattr(self, "_own_session", False)
            and self.session
            and not self.session.closed
        ):
            await self.session.close()

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, exc_type, exc, tb):
        await self.aclose()

    def __getitem__(self, name):
        """Return values from self.value."""
        if name in self.values:
            return self.values[name]
        raise AttributeError("No such attribute: " + name)

    async def init(self):
        """Init status."""
        # Re-defined in all sub-classes
        raise NotImplementedError

    # HTTP timeout for requests (prevents indefinite hangs on slow ACs)
    HTTP_TIMEOUT = ClientTimeout(total=30)

    async def _get_resource(self, path: str, params: Optional[dict] = None):
        """Make the http request with coalescing for duplicate in-flight requests."""
        if params is None:
            params = {}

        # Request coalescing: if same request is in-flight, await it instead
        # Only coalesce GET requests without params (read operations)
        cache_key = path if not params else None

        if cache_key and cache_key in self._pending_requests:
            _LOGGER.debug("Coalescing request for %s (already in-flight)", path)
            return await self._pending_requests[cache_key]

        # Create task for the actual HTTP request
        task = asyncio.create_task(self._do_get_resource(path, params))

        if cache_key:
            self._pending_requests[cache_key] = task

        try:
            return await task
        finally:
            if cache_key:
                self._pending_requests.pop(cache_key, None)

    @retry(
        reraise=True,
        wait=wait_random_exponential(multiplier=0.2, max=1.2),
        stop=stop_after_attempt(3),
        retry=retry_all(
            retry_if_exception_type(
                (
                    ClientOSError,
                    ClientResponseError,
                    ServerDisconnectedError,
                )
            ),
            _is_read,
        ),
        before_sleep=before_sleep_log(_LOGGER, logging.DEBUG),
    )
    @_without_credentials
    async def _do_get_resource(self, path: str, params: dict, *, strict: bool = False):
        """Make the actual http request with retry logic.

        ``strict`` marks a write: it is sent once, never retried, and a non-OK
        ``ret`` or HTTP 404 raises instead of returning an empty dict.
        """
        # Never log credentials: "pass" (SkyFi), "key" and the X-Daikin-uuid
        # header (BRP072C)
        _LOGGER.debug(
            "Calling: %s/%s %s",
            self.base_url,
            path,
            {k: "****" if k in ("pass", "key") else v for k, v in params.items()},
        )

        # cannot manage session on outer async with or this will close the session
        # passed to pydaikin (homeassistant for instance)
        _LOGGER.debug(
            "Waiting for semaphore (max=%s) for %s/%s",
            self.MAX_CONCURRENT_REQUESTS,
            self.device_ip,
            path,
        )
        async with self.request_semaphore:
            _LOGGER.debug("Acquired semaphore for %s/%s", self.device_ip, path)
            async with self.session.get(
                f'{self.base_url}/{path}',
                params=params,
                headers=self.headers,
                ssl=self.ssl_context,
                timeout=self.HTTP_TIMEOUT,
            ) as response:
                if response.status == 403:
                    raise HTTPForbidden(
                        reason=f"HTTP 403 Forbidden for {response.url.with_query(None)}"
                    )
                # Airbase returns a 404 response on invalid urls but requires fallback
                if response.status == 404 and not strict:
                    _LOGGER.debug(
                        "HTTP 404 Not Found for %s", response.url.with_query(None)
                    )
                    return {}  # return an empty dict to indicate successful connection but bad data
                if response.status != 200:
                    _LOGGER.debug(
                        "Unexpected HTTP status code %s for %s",
                        response.status,
                        response.url.with_query(None),
                    )
                response.raise_for_status()
                body = await response.text()
                if strict:
                    parse_response(body, strict=True)
                result = self.parse_response(body)
                _LOGGER.debug("Released semaphore for %s/%s", self.device_ip, path)
                return result

    async def update_status(self, resources=None):
        """Update status from resources."""
        if resources is None:
            resources = self.get_info_resources()
        resources = [
            resource
            for resource in resources
            if self.values.should_resource_be_updated(resource)
        ]
        _LOGGER.debug("Updating %s", resources)

        try:
            async with asyncio.TaskGroup() as tg:
                tasks = [
                    tg.create_task(self._get_resource(resource))
                    for resource in resources
                ]
        except ExceptionGroup as eg:
            for exc in eg.exceptions:
                _LOGGER.error("Exception in TaskGroup: %s", exc)
            # The TaskGroup cancelled the other requests; reading their results
            # below would raise CancelledError instead of the real failure.
            raise eg.exceptions[0] from eg

        for resource, task in zip(resources, tasks):
            data = task.result()
            self.values.update_by_resource(
                resource, data, key_map=self.RESOURCE_KEY_MAP.get(resource)
            )

        self._register_energy_consumption_history()

    async def enable_monitor_data(self) -> bool:
        """Poll the unit's diagnostic data, if supported. Returns True if enabled."""
        return False

    def get_info_resources(self):
        """Returns info_resources"""
        return self.INFO_RESOURCES

    def show_values(self, only_summary=False):
        """Print values."""
        if only_summary:
            keys = self.VALUES_SUMMARY
        else:
            keys = sorted(self.values.keys())

        for key in keys:
            if key in self.values:
                k, val = self.represent(key)
                print(f"{k: >20}: {val}")

    def log_sensors(self, file):
        """Log sensors to a file."""
        data = [
            ('datetime', datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')),
            ('in_temp', self.inside_temperature),
        ]
        if self.support_outside_temperature:
            data.append(('out_temp', self.outside_temperature))
        if self.support_compressor_frequency:
            data.append(('cmp_freq', self.compressor_frequency))
        if self.support_filter_dirty:
            data.append(('en_filter_sign', self.filter_dirty))
        if self.support_energy_consumption:
            data.append(
                ('total_today', self.energy_consumption(ATTR_TOTAL, TIME_TODAY))
            )
            data.append(('cool_today', self.energy_consumption(ATTR_COOL, TIME_TODAY)))
            data.append(('heat_today', self.energy_consumption(ATTR_HEAT, TIME_TODAY)))
            data.append(('total_power', self.current_total_power_consumption))
            data.append(('cool_energy', self.last_hour_cool_energy_consumption))
            data.append(('heat_energy', self.last_hour_heat_energy_consumption))
        if file.tell() == 0:
            file.write(','.join(k for k, _ in data))
            file.write('\n')
        file.write(','.join(str(v) for _, v in data))
        file.write('\n')
        file.flush()

    def show_sensors(self):
        """Print sensors."""
        data = [
            datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S'),
            f'in_temp={int(self.inside_temperature)}°C',
        ]
        if self.support_outside_temperature:
            data.append(f'out_temp={int(self.outside_temperature)}°C')
        if self.support_compressor_frequency:
            data.append(f'cmp_freq={int(self.compressor_frequency)}Hz')
        if self.support_filter_dirty:
            data.append(f'en_filter_sign={int(self.filter_dirty)}')
        if self.support_energy_consumption:
            data.append(
                f'total_today={(self.energy_consumption(ATTR_TOTAL, TIME_TODAY) or 0):.01f}kWh'
            )
            data.append(
                f'cool_today={(self.energy_consumption(ATTR_COOL, TIME_TODAY) or 0):.01f}kWh'
            )
            data.append(
                f'heat_today={(self.energy_consumption(ATTR_HEAT, TIME_TODAY) or 0):.01f}kWh'
            )
            data.append(f'total_power={self.current_total_power_consumption:.02f}kW')
            data.append(f'cool_energy={self.last_hour_cool_energy_consumption:.01f}kW')
            data.append(f'heat_energy={self.last_hour_heat_energy_consumption:.01f}kW')
        print('  '.join(data))

    def represent(self, key):
        """Return translated value from key."""
        k = self.VALUES_TRANSLATION.get(key, key)

        # adapt the value
        val = self.values.get(key)

        if key == 'mode' and self.values['pow'] == '0':
            val = 'off'
        elif key == 'mac':
            val = self.translate_mac(val)
            val = unquote(self.values[key]).split(';')
        else:
            val = self.daikin_to_human(key, val)

        _LOGGER.log(logging.NOTSET, 'Represent: %s, %s, %s', key, k, val)
        return (k, val)

    def _parse_number(self, dimension) -> Optional[float]:
        """Parse float number."""
        try:
            return float(self.values.get(dimension))
        except (TypeError, ValueError):
            return None

    @property
    def mac(self) -> str:
        """Return device's MAC address."""
        return self.values.get('mac', self.device_ip)

    @property
    def support_away_mode(self) -> bool:
        """Return True if the device support away_mode."""
        return 'en_hol' in self.values

    @property
    def support_fan_rate(self) -> bool:
        """Return True if the device support setting fan_rate."""
        return 'f_rate' in self.values

    @property
    def support_swing_mode(self) -> bool:
        """Return True if the device support setting swing_mode."""
        return 'f_dir' in self.values

    @property
    def support_outside_temperature(self) -> bool:
        """Return True if the device is not an AirBase unit."""
        return "otemp" in self.values

    @property
    def support_humidity(self) -> bool:
        """Return True if the device has humidity sensor."""
        return self.humidity is not None

    @property
    def support_target_humidity(self) -> bool:
        """Return True if the device reports a target humidity.

        Checks for the key, not its value: units change shum with the mode.
        """
        return "shum" in self.values

    @property
    def support_advanced_modes(self) -> bool:
        """Return True if the device supports advanced modes."""
        return 'adv' in self.values

    def _support_special_mode(self, mask: int) -> bool:
        """Check the special mode bitmask reported by get_model_info.

        Older adapters may report 0 even when special modes are supported.
        """
        if not self.support_advanced_modes:
            return False
        try:
            spmode = int(self.values.get("en_spmode", invalidate=False))
        except (TypeError, ValueError):
            return True
        return spmode <= 0 or bool(spmode & mask)

    @property
    def support_powerful_mode(self) -> bool:
        """Return True if the device supports Powerful mode."""
        return self._support_special_mode(1)

    @property
    def support_econo_mode(self) -> bool:
        """Return True if the device supports Econo mode."""
        return self._support_special_mode(2)

    @property
    def support_streamer_mode(self) -> bool:
        """Return True if the device supports Streamer mode."""
        return self._support_special_mode(4)

    @property
    def support_compressor_frequency(self) -> bool:
        """Return True if the device supports compressor frequency."""
        return 'cmpfreq' in self.values

    @property
    def support_filter_dirty(self) -> bool:
        """Return True if the device supports dirty filter notification and it is turned on."""
        return (
            'en_filter_sign' in self.values
            and 'filter_sign_info' in self.values
            and int(self._parse_number('en_filter_sign')) == 1
        )

    @property
    def support_zone_count(self) -> bool:
        """Return True if the device supports count of active zones."""
        return 'en_zone' in self.values

    @property
    def support_energy_consumption(self) -> bool:
        """Return True if the device supports energy consumption monitoring."""
        return super().support_energy_consumption

    @property
    def support_demand_control(self) -> bool:
        """Return True if the device supports demand control."""
        return False

    @property
    def outside_temperature(self) -> Optional[float]:
        """Return current outside temperature.

        Some units only report it while running; their diagnostic data, when
        available, still has it while they are off.
        """
        temperature = self._parse_number('otemp')
        if temperature is None:
            temperature = self._parse_number("mon_otemp")
        return temperature

    @property
    def support_heat_exchanger_temperature(self) -> bool:
        """Return True if the indoor heat exchanger temperature is reported."""
        return "mon_hetemp" in self.values

    @property
    def heat_exchanger_temperature(self) -> Optional[float]:
        """Return the indoor heat exchanger temperature."""
        return self._parse_number("mon_hetemp")

    @property
    def support_fan_speed(self) -> bool:
        """Return True if the indoor fan speed is reported."""
        return "mon_fan" in self.values

    @property
    def fan_speed(self) -> Optional[float]:
        """Return the indoor fan speed as reported by the unit (0 when stopped)."""
        return self._parse_number("mon_fan")

    @property
    def inside_temperature(self) -> Optional[float]:
        """Return current inside temperature."""
        return self._parse_number('htemp')

    @property
    def target_temperature(self) -> Optional[float]:
        """Return current target temperature."""
        return self._parse_number('stemp')

    @property
    def target_temperature_step(self) -> float:
        """Return the target temperature resolution accepted by the device."""
        return self.TARGET_TEMPERATURE_STEP

    def _reported_temperature_limit(self, key: Optional[str]) -> Optional[float]:
        """Return a finite temperature limit without invalidating the cache."""
        if key is None:
            return None
        try:
            value = float(self.values.get(key, invalidate=False))
        except (TypeError, ValueError):
            return None
        return value if math.isfinite(value) else None

    def _target_temperature_limits(self) -> tuple[Optional[float], Optional[float]]:
        """Return the reported (lowest, highest) target temperature of the mode."""
        mode = self.daikin_to_human("mode", self.values.get("mode", invalidate=False))
        low_key, high_key = self.TARGET_TEMPERATURE_LIMIT_KEYS.get(mode, (None, None))
        low = self._reported_temperature_limit(low_key)
        high = self._reported_temperature_limit(high_key)
        if low is not None and high is not None and low > high:
            # No way to tell which of the two is wrong
            return None, None
        return low, high

    @property
    def min_target_temperature(self) -> Optional[float]:
        """Return the reported minimum setpoint for the selected mode.

        The last selected mode applies while the unit is off. None if no valid
        lower limit is available.
        """
        return self._target_temperature_limits()[0]

    @property
    def max_target_temperature(self) -> Optional[float]:
        """Return the reported maximum setpoint for the selected mode.

        The last selected mode applies while the unit is off. None if no valid
        upper limit is available.
        """
        return self._target_temperature_limits()[1]

    @property
    def compressor_frequency(self) -> Optional[float]:
        """Return current compressor frequency."""
        return self._parse_number('cmpfreq')

    @property
    def mode_conflict(self) -> bool:
        """Return True if the unit is in standby due to a multi-split mode conflict."""
        return self.values.get("err") == "10000"

    @property
    def filter_dirty(self) -> Optional[float]:
        """Return current status of the filter."""
        return self._parse_number('filter_sign_info')

    @property
    def zone_count(self) -> Optional[float]:
        """Return number of enabled zones."""
        return self._parse_number('en_zone')

    @property
    def humidity(self) -> Optional[float]:
        """Return current humidity."""
        return self._parse_number('hhum')

    @property
    def target_humidity(self) -> Optional[float]:
        """Return target humidity, or None if there is no target.

        Units report shum=0 in modes without a humidity target.
        """
        return self._parse_number("shum") or None

    @property
    def current_total_power_consumption(self):
        """Return the current total (heating+cooling, all devices) power consumption in kW."""
        # We tolerate a 50% delay in consumption measure
        return self.current_power_consumption(
            mode=ATTR_TOTAL, exp_diff_time_margin_factor=0.5
        )

    @property
    def last_hour_cool_energy_consumption(self):
        """Return the last hour cool power consumption of a given mode in kW."""
        # We tolerate a 5 minutes delay in consumption measure
        return self.current_power_consumption(
            mode=ATTR_COOL,
            exp_diff_time_value=timedelta(minutes=60),
            exp_diff_time_margin_factor=timedelta(minutes=5),
        )

    @property
    def last_hour_heat_energy_consumption(self):
        """Return the last hour heat power consumption of a given mode in kW."""
        # We tolerate a 5 minutes margin in consumption measure
        return self.current_power_consumption(
            mode=ATTR_HEAT,
            exp_diff_time_value=timedelta(minutes=60),
            exp_diff_time_margin_factor=timedelta(minutes=5),
        )

    @property
    def today_cool_energy_consumption(self):
        """Return today's cooling energy consumption in kWh."""
        return self.energy_consumption(
            mode=ATTR_COOL,
            time=TIME_TODAY,
        )

    @property
    def today_heat_energy_consumption(self):
        """Return today's heating energy consumption in kWh."""
        return self.energy_consumption(
            mode=ATTR_HEAT,
            time=TIME_TODAY,
        )

    @property
    def today_total_energy_consumption(self):
        """Return today's total (all devices) energy consumption in kWh."""
        return self.energy_consumption(
            mode=ATTR_TOTAL,
            time=TIME_TODAY,
        )

    @property
    def today_energy_consumption(self):
        """Return today's energy consumption in kWh."""
        return (self.today_cool_energy_consumption or 0) + (
            self.today_heat_energy_consumption or 0
        )

    @property
    def fan_rate(self) -> list:
        """Return list of supported fan rates."""
        return list(map(str.title, self.TRANSLATIONS.get('f_rate', {}).values()))

    @property
    def swing_modes(self) -> list:
        """Return list of supported swing modes."""
        return list(map(str.title, self.TRANSLATIONS.get('f_dir', {}).values()))

    async def set(self, settings):
        """Set settings on Daikin device."""
        raise NotImplementedError

    async def set_holiday(self, mode):
        """Set holiday mode."""
        raise NotImplementedError

    async def set_advanced_mode(self, mode, value):
        """Enable or disable advanced modes."""
        raise NotImplementedError

    async def set_streamer(self, mode):
        """Enable or disable the streamer."""
        raise NotImplementedError

    def get_demand_control(self):
        """Get demand control settings from the device."""
        raise NotImplementedError

    async def set_demand_control(self, en_demand=None, max_pow=None, mode=None):
        """Set demand control (max power limit) on the device.

        Args:
            en_demand: Enable ("on") or disable ("off") demand control.
                Disabling is enough to turn it off and resets ``mode`` to 0
                and ``max_pow`` to 100.
            max_pow: Maximum power as a percentage of the unit's nominal
                power (0-100).
            mode: Demand control mode (int):
                0 - manual: fixed ``max_pow`` limit,
                1 - scheduled: applies a previously set schedule,
                2 - auto: the unit manages the limit by itself.
        """
        raise NotImplementedError

    @property
    def zones(self):
        """Return list of zones."""
        return

    async def set_zone(self, zone_id, key, value):
        """Set zone status."""
        raise NotImplementedError
