"""Local, authenticated devices. Public API intentionally has no raw command passthrough."""

from .device import Device
from .transport import DeviceError

__all__ = ["Device", "DeviceError"]
