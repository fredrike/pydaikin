import ssl
from unittest.mock import MagicMock

import pytest

from pydaikin.daikin_brp072c import DaikinBRP072C


@pytest.mark.parametrize(
    'values, expected',
    [
        ({'hhum': '50'}, 50.0),
        ({'hhum': '25.5'}, 25.5),
        ({'hhum': '-'}, None),
        ({'hhum': '--'}, None),
        ({}, None),
        ({'hhum': None}, None),
        ({'hhum': 'invalid'}, None),
    ],
)
def test_humidity(values, expected):
    """Test the humidity property for DaikinBRP072C."""
    mock_session = MagicMock()
    device = DaikinBRP072C('127.0.0.1', session=mock_session, key='dummy_key')
    device.values.update(values)
    assert device.humidity == expected


@pytest.mark.parametrize(
    'values, expected',
    [
        ({'hhum': '50'}, True),
        ({'hhum': '25.5'}, True),
        ({'hhum': '-'}, False),
        ({'hhum': '--'}, False),
        ({}, False),
        ({'hhum': None}, False),
        ({'hhum': 'invalid'}, False),
    ],
)
def test_support_humidity(values, expected):
    """Test the support_humidity property for DaikinBRP072C."""
    mock_session = MagicMock()
    device = DaikinBRP072C('127.0.0.1', session=mock_session, key='dummy_key')
    device.values.update(values)
    assert device.support_humidity is expected


def test_init_cipher_sslerror(monkeypatch):
    """Test __init__ when set_ciphers raises ssl.SSLError."""
    import ssl

    mock_session = MagicMock()

    def raise_sslerror(self, ciphers):
        raise ssl.SSLError('cipher not supported')

    monkeypatch.setattr(ssl.SSLContext, 'set_ciphers', raise_sslerror)
    device = DaikinBRP072C('127.0.0.1', session=mock_session, key='dummy_key')
    assert device._key == 'dummy_key'


def _verifying_context():
    return ssl.create_default_context()


def _shared_no_verify_context():
    """Like Home Assistant's cached client_context_no_verify()."""
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    return context


@pytest.mark.parametrize(
    "make_context", [_verifying_context, _shared_no_verify_context, lambda: None]
)
@pytest.mark.asyncio
async def test_caller_ssl_context_is_never_weakened(make_context):
    """The adapter's weak TLS settings stay in a private context."""
    given = make_context()
    before = given and (
        given.verify_mode,
        given.check_hostname,
        given.options,
        [c["name"] for c in given.get_ciphers()],
    )

    device = DaikinBRP072C("192.168.1.100", session=object(), ssl_context=given)

    if given is not None:
        after = (
            given.verify_mode,
            given.check_hostname,
            given.options,
            [c["name"] for c in given.get_ciphers()],
        )
        assert after == before
    assert device.ssl_context is not given
    assert device.ssl_context.verify_mode == ssl.CERT_NONE
    assert not device.ssl_context.check_hostname
    assert device.ssl_context.options & ssl.OP_LEGACY_SERVER_CONNECT
    assert device.ssl_context.cert_store_stats()["x509_ca"] == 0  # no disk I/O


PUBLIC_DEFAULT_UUID = "7f6d00c757bf3be0ae52f8668a4fe78e"  # uuid3(OID, "pydaikin")


def test_default_uuid_is_derived_from_the_key():
    """Without a uuid, the default is stable per key and not the public constant."""
    first = DaikinBRP072C("192.168.1.100", session=object(), key="0123456789abc")
    again = DaikinBRP072C("192.168.1.100", session=object(), key="0123456789abc")
    other = DaikinBRP072C("192.168.1.100", session=object(), key="cba9876543210")

    uuid = first.headers["X-Daikin-uuid"]
    # Pinned: changing the derivation would register a new terminal per adapter
    assert uuid == "7aa4ca8fa7e756a699151392410742a1"
    assert uuid == again.headers["X-Daikin-uuid"]
    assert uuid not in (other.headers["X-Daikin-uuid"], PUBLIC_DEFAULT_UUID)


def test_given_uuid_and_missing_key_are_unchanged():
    """A caller"s uuid is kept as is; without a key the old default stays."""
    given = DaikinBRP072C(
        "192.168.1.100",
        session=object(),
        key="0123456789abc",
        uuid="12345678-1234-5678-1234-567812345678",
    )
    keyless = DaikinBRP072C("192.168.1.100", session=object())

    assert given.headers["X-Daikin-uuid"] == "12345678123456781234567812345678"
    assert keyless.headers["X-Daikin-uuid"] == PUBLIC_DEFAULT_UUID
