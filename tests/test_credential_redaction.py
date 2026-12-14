"""Errors from _get_resource must not carry the key, password or uuid."""

import logging
import traceback

from aiohttp import ClientResponseError, TooManyRedirects
from aiohttp.web_exceptions import HTTPForbidden
import pytest

from pydaikin.daikin_brp072c import DaikinBRP072C

from .test_init import client_session

assert client_session

SECRETS = ("SECRETKEY", "SECRETPASS", "SECRETUUID")
PATH = "/common/register_terminal"
URL = f"https://192.168.1.100{PATH}"
PARAMS = {"key": "SECRETKEY", "pass": "SECRETPASS", "pow": "1"}


def _device(session):
    return DaikinBRP072C(
        "192.168.1.100", session=session, key="SECRETKEY", uuid="SECRETUUID"
    )


async def _raised(device, params, caplog):
    """Call _get_resource, check the error for secrets, return it and the retries."""
    with caplog.at_level(logging.DEBUG, logger="pydaikin"):
        with pytest.raises(Exception) as excinfo:
            await device._get_resource(PATH[1:], params)
    err = excinfo.value
    # tenacity logs the error before each retry (the request line itself is
    # covered by the debug log tests)
    retries = [r.getMessage() for r in caplog.records if "Retrying" in r.msg]
    text = "".join((str(err), repr(err), *traceback.format_exception(err), *retries))
    for secret in SECRETS:
        assert secret not in text
    # The unredacted original is not reachable through the exception chain
    assert err.__cause__ is None
    assert err.__context__ is None
    return err, len(retries)


@pytest.mark.asyncio
async def test_forbidden_has_no_credentials(aresponses, client_session, caplog):
    """A 403 still raises HTTPForbidden with the path, but no key."""
    aresponses.add(
        path_pattern=PATH,
        method_pattern="GET",
        response=aresponses.Response(status=403, text="Forbidden"),
    )

    err, retries = await _raised(_device(client_session), PARAMS, caplog)

    assert type(err) is HTTPForbidden
    assert retries == 0
    assert err.status == 403
    assert err.reason == f"HTTP 403 Forbidden for {URL}"


@pytest.mark.asyncio
async def test_response_error_has_no_credentials(aresponses, client_session, caplog):
    """A 500 is retried and raises ClientResponseError without the credentials."""
    for _ in range(3):
        aresponses.add(
            path_pattern=PATH,
            method_pattern="GET",
            response=aresponses.Response(status=500, text="Error"),
        )

    err, retries = await _raised(_device(client_session), PARAMS, caplog)

    assert type(err) is ClientResponseError
    assert err.status == 500
    assert err.message == "Internal Server Error"
    assert err.headers["Content-Type"].startswith("text/plain")
    assert err.history == ()
    assert err.request_info.method == "GET"
    assert str(err.request_info.url) == URL
    assert err.request_info.real_url == err.request_info.url
    assert "X-Daikin-uuid" not in err.request_info.headers
    assert "Host" in err.request_info.headers
    assert retries == 2


@pytest.mark.parametrize("params, history", [(PARAMS, 0), ({}, 10)])
@pytest.mark.asyncio
async def test_redirect_error_has_no_credentials(
    aresponses, client_session, caplog, params, history
):
    """TooManyRedirects keeps its history unless the history shows the query."""
    aresponses.add(
        path_pattern=PATH,
        method_pattern="GET",
        response=aresponses.Response(status=302, headers={"Location": PATH}),
        repeat=aresponses.INFINITY,
    )

    err, retries = await _raised(_device(client_session), params, caplog)

    assert type(err) is TooManyRedirects
    assert retries == 2
    assert err.status == 0
    assert len(err.history) == history
    assert str(err.request_info.url) == URL
    assert "X-Daikin-uuid" not in err.request_info.headers
