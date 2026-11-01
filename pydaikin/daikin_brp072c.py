"""Pydaikin appliance, represent a Daikin device."""

import logging
import ssl
from uuid import NAMESPACE_OID, uuid3

from .daikin_brp069 import DaikinBRP069

_LOGGER = logging.getLogger(__name__)


class DaikinBRP072C(DaikinBRP069):
    """Daikin class for BRP072Cxx units."""

    def __init__(  # pylint: disable=[too-many-arguments]
        self,
        device_id,
        session=None,
        *,
        key=None,
        uuid=None,
        ssl_context=None,
        fetch_optional=False,
    ) -> None:
        """Init the pydaikin appliance, representing one Daikin AirBase
        (BRP15B61) device."""
        super().__init__(device_id, session, fetch_optional=fetch_optional)
        self._key = key
        if uuid is None:
            uuid = uuid3(NAMESPACE_OID, 'pydaikin')
        self._uuid = str(uuid).replace('-', '')
        self.headers = {"X-Daikin-uuid": self._uuid}
        # The adapters need legacy renegotiation and weak ciphers, so always
        # build a private context: a caller's context (Home Assistant passes a
        # process-wide shared one) must never be weakened. ssl_context is kept
        # for compatibility only. No CA certificates are loaded (they would be
        # unused with CERT_NONE), so this does no blocking I/O.
        del ssl_context
        self.ssl_context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self.ssl_context.check_hostname = False
        self.ssl_context.verify_mode = ssl.CERT_NONE
        self.ssl_context.options |= ssl.OP_LEGACY_SERVER_CONNECT
        # Fixes SSL WRONG_SIGNATURE_TYPE error
        try:
            self.ssl_context.set_ciphers("DEFAULT:@SECLEVEL=0")
        except ssl.SSLError:
            # Some things won't support SECLEVEL, and the cipher setting then
            # shouldn't matter
            pass
        self.base_url = f"https://{self.device_ip}"

    async def init(self):
        """Init status."""
        await self._get_resource('common/register_terminal', {"key": self._key})
        await super().init()
