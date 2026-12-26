"""Pairing material and authenticated Bambu transports."""

import socket
import ssl
from dataclasses import dataclass
from ipaddress import ip_address

import paho.mqtt.client as mqtt


class DeviceError(RuntimeError):
    """A device failure safe to show to the caller. Never attach wire details."""


@dataclass(frozen=True, repr=False)
class Pairing:
    model: str
    ip: str
    serial: str
    code: str
    tls: ssl.SSLContext

    @classmethod
    def load(cls, model, ip, serial, code, ca):
        try:
            address = ip_address(ip)
            if not address.is_private or address.is_loopback or address.is_unspecified:
                raise ValueError
            if model not in {"P1S", "A1"} or not (serial.isascii() and serial.isalnum()):
                raise ValueError
            if len(code) != 8 or not code.isascii() or not code.isprintable() or not ca:
                raise ValueError
            # Only the printer CA is trusted. Current P1S/A1 certs identify the
            # device by serial number in the CN rather than an IP subjectAltName.
            context = ssl.create_default_context(cafile=str(ca))
            return cls(model, str(address), serial, code, context)
        except (AttributeError, OSError, TypeError, ValueError):
            raise DeviceError("Invalid printer pairing or CA certificate") from None


class LocalClient(mqtt.Client):
    def __init__(self, pairing: Pairing):
        super().__init__(mqtt.CallbackAPIVersion.VERSION2)
        self.reconnect_delay_set(min_delay=2, max_delay=60)
        self._ip = pairing.ip
        self.connect_timeout = 4
        self.tls_set_context(pairing.tls)
        self.username_pw_set("bblp", pairing.code)

    def _create_socket_connection(self):
        # Paho 2.1 uses its logical host for SNI + certificate verification.
        # Route the TCP connection by address without resolving the serial in DNS.
        return socket.create_connection((self._ip, 8883), timeout=self.connect_timeout)
