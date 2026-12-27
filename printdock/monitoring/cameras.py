"""Trusted snapshot sources provisioned on the host, never from request URLs."""

import json
import os
import time
from io import BytesIO

import httpx
from PIL import Image


def sources(key):
    return json.loads(os.getenv("PRINTDOCK_CAMERAS", "{}")).get(key, {})


def snapshot(url):
    start = time.monotonic()
    data = bytearray()
    with httpx.stream("GET", url, timeout=4, trust_env=False, follow_redirects=False) as response:
        response.raise_for_status()
        for chunk in response.iter_raw(65536):
            data.extend(chunk)
            if len(data) > 8 * 1024**2 or time.monotonic() - start > 6:
                raise ValueError("snapshot limit")
    with Image.open(BytesIO(data), formats=["JPEG"]) as image:
        if image.width * image.height > 16000000:
            raise ValueError("resolution limit")
        image.load()
        return bytes(data), image.size
