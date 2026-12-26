"""Opt-in, single-purpose Bridge desktop adapter. No fleet credentials here."""

import ipaddress
import re
import time
from datetime import datetime, timezone
from threading import Lock

import httpx

from .application import Rejected


def local_base(value: str) -> str:
    """Permit only configured loopback or tailnet endpoints, never request URLs."""
    try:
        url = httpx.URL(value)
    except httpx.InvalidURL:
        raise ValueError("invalid local endpoint") from None
    if (
        url.scheme not in {"http", "https"}
        or url.userinfo
        or url.path != "/"
        or url.query
        or url.fragment
        or not url.host
        or "%" in url.host
    ):
        raise ValueError("expected a local endpoint without paths or credentials")
    if url.host != "localhost" and not (url.host.endswith(".ts.net") and url.scheme == "https"):
        ip = ipaddress.ip_address(url.host)
        if not (
            ip.is_loopback
            or ip in ipaddress.ip_network("100.64.0.0/10")
            or ip in ipaddress.ip_network("fd7a:115c:a1e0::/48")
        ):
            raise ValueError("only loopback or Tailscale endpoints are allowed")
    return str(url).rstrip("/")


def confirmed(response: httpx.Response) -> bool:
    """Match BridgeAPI.TryReadCreatedRecordId; HTTP 200 is not an acknowledgement."""
    if response.status_code != 200 or len(response.content) > 65536:
        return False
    body = response.json()
    if not isinstance(body, dict) or str(body.get("code")) != "1":
        return False
    ids = body.get("data")
    return (
        isinstance(ids, list)
        and bool(ids)
        and re.fullmatch(r"[1-9][0-9]{0,18}", str(ids[0])) is not None
        and int(ids[0]) < 2**63
    )


class Bridge:
    def __init__(self, base_url: str, *, transport=None, clock=time.monotonic):
        self._url = local_base(base_url) + "/addBrowserRecord"
        self._transport = transport
        self._clock = clock
        self._lock = Lock()
        self._recent = {}

    def archive(self, printer_id: str, text: str) -> dict:
        # Internal callers supply only a summary or an allow-listed event label.
        if (
            not re.fullmatch(r"[a-zA-Z0-9_-]{1,48}", printer_id)
            or not text.strip()
            or len(text) > 512
            or re.search(
                r"https?://|access.?code|password|serial|token|bearer|密钥|访问码|序列号"
                r"|[\x00-\x1f]|[a-z0-9]{15,}",
                text,
                re.I,
            )
        ):
            raise Rejected("摘要包含不允许归档的数据", 422)
        key = (printer_id, text)
        with self._lock:
            now = self._clock()
            self._recent = {k: t for k, t in self._recent.items() if now - t < 60}
            if key in self._recent:
                return {"message": "该摘要已归档，已跳过重复提交"}
            self._post(
                {
                    "title": f"PrintDock · {printer_id}",
                    "content": text,
                    "context": "PrintDock",
                    "tag": "PrintDock-3D打印",
                    "create_time": datetime.now(timezone.utc).isoformat(),
                    "shouldMakeCapture": False,
                }
            )
            self._recent[key] = self._clock()
        return {"message": "已归档到 Bridge"}

    def _post(self, data: dict):
        try:
            with httpx.Client(
                timeout=httpx.Timeout(6, connect=2),
                trust_env=False,
                follow_redirects=False,
                transport=self._transport,
            ) as client:
                if confirmed(client.post(self._url, json=data)):
                    return
        except (httpx.HTTPError, ValueError):
            pass
        # The desktop may still queue a record locally. Never auto-retry a POST.
        raise Rejected("Bridge 未确认归档，请先核对桌面记录", 502)
