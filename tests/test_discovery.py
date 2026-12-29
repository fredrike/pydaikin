"""Tests for the Discovery module."""

import socket
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from pydaikin.discovery import (
    DISCOVERY_MSG,
    UDP_DST_PORT,
    Discovery,
    get_devices,
    get_discovery_info,
    get_name,
    is_unsupported,
    parse_firmware_version,
)


def _addr(family, address, broadcast):
    """Build a mock psutil net_if_addrs address entry."""
    return SimpleNamespace(
        family=family,
        address=address,
        netmask="255.255.255.0",
        broadcast=broadcast,
    )


def _fake_socket():
    sock = Mock()
    sock.sendto.return_value = None
    sock.recvfrom.side_effect = socket.timeout()
    return sock


def test_poll_broadcasts_to_all_interface_broadcasts():
    """Broadcast is sent to every IPv4 interface broadcast address."""
    addrs = {
        "en0": [
            _addr(socket.AF_INET, "192.168.1.5", "192.168.1.255"),
            _addr(socket.AF_INET6, "fe80::1", None),
        ],
        "en1": [_addr(socket.AF_INET, "10.0.0.5", "10.0.0.255")],
        "lo0": [_addr(socket.AF_INET, "127.0.0.1", None)],
    }
    sock = _fake_socket()
    with (
        patch("psutil.net_if_addrs", return_value=addrs),
        patch("socket.socket", return_value=sock),
    ):
        discovery = Discovery()
        result = discovery.poll()

    targets = {call.args[1][0] for call in sock.sendto.call_args_list}
    assert targets == {"192.168.1.255", "10.0.0.255"}
    msg = bytes(DISCOVERY_MSG, "UTF-8")
    for call in sock.sendto.call_args_list:
        assert call.args[0] == msg
        assert call.args[1][1] == UDP_DST_PORT
    assert list(result) == []


def test_poll_with_ip_only_sends_to_given_ip():
    """When an ip is given, only that address is used as broadcast target."""
    sock = _fake_socket()
    with patch("socket.socket", return_value=sock):
        discovery = Discovery()
        discovery.poll(ip="192.168.1.255")

    sock.sendto.assert_called_once_with(
        bytes(DISCOVERY_MSG, "UTF-8"), ("192.168.1.255", UDP_DST_PORT)
    )


def test_poll_returns_discovered_devices():
    """Devices answering the broadcast are parsed and returned."""
    response = b"ret=OK,type=aircon,mac=409F38D107AC,name=Test,port=30050"
    sock = _fake_socket()
    sock.recvfrom.side_effect = [(response, ("192.168.1.10", 30050)), socket.timeout()]
    addrs = {"en0": [_addr(socket.AF_INET, "192.168.1.5", "192.168.1.255")]}
    with (
        patch("psutil.net_if_addrs", return_value=addrs),
        patch("socket.socket", return_value=sock),
    ):
        discovery = Discovery()
        devices = list(discovery.poll())

    assert len(devices) == 1
    device = devices[0]
    assert device["mac"] == "409F38D107AC"
    assert device["ip"] == "192.168.1.10"
    assert device["port"] == 30050


def test_poll_stops_when_device_name_matches():
    """Polling stops early when a device matching stop_if_found responds."""
    response = b"ret=OK,type=aircon,mac=409F38D107AC,name=Living Room,port=30050"
    sock = _fake_socket()
    sock.recvfrom.side_effect = [(response, ("192.168.1.10", 30050))]
    addrs = {"en0": [_addr(socket.AF_INET, "192.168.1.5", "192.168.1.255")]}
    with (
        patch("psutil.net_if_addrs", return_value=addrs),
        patch("socket.socket", return_value=sock),
    ):
        discovery = Discovery()
        devices = list(discovery.poll(stop_if_found="living room"))

    assert len(devices) == 1
    assert devices[0]["name"] == "Living Room"
    sock.recvfrom.assert_called_once()


@pytest.mark.parametrize("response", [b"garbage", b"ret=ERR,err=0"])
def test_poll_ignores_invalid_responses(response):
    """Invalid or error responses are ignored without raising."""
    sock = _fake_socket()
    sock.recvfrom.side_effect = [(response, ("192.168.1.99", 30050)), socket.timeout()]
    addrs = {"en0": [_addr(socket.AF_INET, "192.168.1.5", "192.168.1.255")]}
    with (
        patch("psutil.net_if_addrs", return_value=addrs),
        patch("socket.socket", return_value=sock),
    ):
        discovery = Discovery()
        devices = list(discovery.poll())

    assert devices == []


def test_get_devices():
    """get_devices() returns the devices found via broadcast."""
    sock = _fake_socket()
    with (
        patch("psutil.net_if_addrs", return_value={}),
        patch("socket.socket", return_value=sock),
    ):
        assert list(get_devices()) == []


def test_get_discovery_info_polls_given_ip(monkeypatch):
    """get_discovery_info polls the requested IP and returns its attributes."""
    calls = []
    device = {"ip": "192.168.127.1", "protocol": "DGC", "ver": "2_6_1"}

    class FakeDiscovery:
        def poll(self, ip=None):
            calls.append(ip)
            return [device]

    monkeypatch.setattr("pydaikin.discovery.Discovery", FakeDiscovery)

    assert get_discovery_info("192.168.127.1") == device
    assert calls == ["192.168.127.1"]


def test_get_discovery_info_swallows_errors(monkeypatch):
    """get_discovery_info returns None when discovery fails."""

    class FakeDiscovery:
        def poll(self, ip=None):
            raise OSError("broadcast unavailable")

    monkeypatch.setattr("pydaikin.discovery.Discovery", FakeDiscovery)

    assert get_discovery_info("192.168.127.1") is None


def _fake_discovery(monkeypatch, devices):
    """Let Discovery().poll() return the given records, and record the target."""
    calls = []

    class FakeDiscovery:
        def poll(self, ip=None):
            calls.append(ip)
            return devices

    monkeypatch.setattr("pydaikin.discovery.Discovery", FakeDiscovery)
    return calls


def test_get_discovery_info_skips_other_hosts(monkeypatch):
    """A record of another adapter is not returned, even if it comes first."""
    other = {"ip": "192.168.127.2", "mac": "AABBCCDDEE02", "protocol": "DGC"}
    device = {"ip": "192.168.127.1", "mac": "AABBCCDDEE01", "ver": "4_2_3"}
    _fake_discovery(monkeypatch, [other, device])

    assert get_discovery_info("192.168.127.1") == device


def test_get_discovery_info_only_other_host_answers(monkeypatch):
    """Nothing is returned when only another adapter answered."""
    other = {"ip": "192.168.127.2", "mac": "AABBCCDDEE02", "protocol": "DGC"}
    _fake_discovery(monkeypatch, [other])

    assert get_discovery_info("192.168.127.1") is None


def test_get_discovery_info_ambiguous_host(monkeypatch):
    """Nothing is returned when two records claim the requested host."""
    first = {"ip": "192.168.127.1", "mac": "AABBCCDDEE01"}
    second = {"ip": "192.168.127.1", "mac": "AABBCCDDEE02"}
    _fake_discovery(monkeypatch, [first, second])

    assert get_discovery_info("192.168.127.1") is None


def test_get_discovery_info_resolves_hostname(monkeypatch):
    """A hostname is resolved, so its record can be matched by address."""
    device = {"ip": "192.168.127.1", "mac": "AABBCCDDEE01"}
    calls = _fake_discovery(monkeypatch, [device])
    monkeypatch.setattr(
        "pydaikin.discovery.socket.gethostbyname", lambda host: "192.168.127.1"
    )

    assert get_discovery_info("daikin.example") == device
    assert calls == ["192.168.127.1"]


def test_get_discovery_info_stray_reply_on_socket():
    """A stray reply on the discovery socket is not mistaken for the target."""
    sock = _fake_socket()
    sock.recvfrom.side_effect = [
        (b"ret=OK,mac=AABBCCDDEE02,name=other,ver=2_6_1", ("192.168.127.2", 30050)),
        (b"ret=OK,mac=AABBCCDDEE01,name=target,ver=4_2_3", ("192.168.127.1", 30050)),
        socket.timeout(),
    ]
    with patch("socket.socket", return_value=sock):
        info = get_discovery_info("192.168.127.1")

    assert info["mac"] == "AABBCCDDEE01"
    assert info["ip"] == "192.168.127.1"
    sock.sendto.assert_called_once_with(
        bytes(DISCOVERY_MSG, "UTF-8"), ("192.168.127.1", UDP_DST_PORT)
    )


@pytest.mark.parametrize(
    ("ver", "expected"),
    [
        ("2_6_1", (2, 6)),
        ("2_8_0", (2, 8)),
        ("3_1", (3, 1)),
        ("", None),
        ("bogus", None),
        (None, None),
    ],
)
def test_parse_firmware_version(ver, expected):
    """parse_firmware_version returns (major, minor) or None when malformed."""
    assert parse_firmware_version(ver) == expected


@pytest.mark.parametrize(
    ("device", "expected"),
    [
        ({"protocol": "DGC", "ver": "2_6_1"}, True),
        ({"protocol": "DGC", "ver": "2_0_0"}, True),
        ({"protocol": "DGC", "ver": "2_8_0"}, False),
        ({"protocol": "DGC", "ver": "3_0_0"}, False),
        ({"protocol": "DGC", "ver": "bogus"}, False),
        ({"protocol": "DGC"}, False),
        ({"protocol": "BRP069", "ver": "2_6_1"}, False),
        ({}, False),
    ],
)
def test_is_unsupported(device, expected):
    """is_unsupported detects pre-2.8.0 DGC adapters only."""
    assert is_unsupported(device) is expected


def test_get_name_returns_matching_device():
    """get_name returns the discovered device matching the requested name."""
    response = b"ret=OK,type=aircon,mac=409F38D107AC,name=Living Room,port=30050"
    sock = _fake_socket()
    sock.recvfrom.side_effect = [(response, ("192.168.1.10", 30050))]
    addrs = {"en0": [_addr(socket.AF_INET, "192.168.1.5", "192.168.1.255")]}
    with (
        patch("psutil.net_if_addrs", return_value=addrs),
        patch("socket.socket", return_value=sock),
    ):
        device = get_name("living room")

    assert device["mac"] == "409F38D107AC"
    assert device["name"] == "Living Room"


def test_get_name_permission_error(monkeypatch):
    """get_name returns None when polling raises PermissionError."""

    def raise_permission_error(*args, **kwargs):
        raise PermissionError("Permission denied")

    monkeypatch.setattr(Discovery, "poll", raise_permission_error)
    monkeypatch.setattr(socket, "socket", lambda *args, **kwargs: Mock())

    assert get_name("Living Room") is None
