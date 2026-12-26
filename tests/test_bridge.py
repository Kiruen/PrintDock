"""No network: all Bridge and PrintDock endpoints use HTTPX MockTransport."""

import json
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest

from printdock.application import Rejected
from printdock.bridge import Bridge, local_base
from printdock.bridge_sync import read_batch, sync

LOCAL = "http://127.0.0.1:12344"
SOURCE = "http://100.100.20.1:8000"


@pytest.mark.parametrize(
    "value",
    [
        LOCAL,
        SOURCE,
        "https://deck.example.ts.net",
        "http://[fd7a:115c:a1e0::1]:12344",
        "http://localhost:8000",
    ],
)
def test_local_endpoint(value):
    assert local_base(value + "/") == value


@pytest.mark.parametrize(
    "value",
    [
        "http://example.org",
        "http://user:password@localhost",
        "http://100.65.2.4:12344/?q=1",
        "file:///etc/passwd",
        "http://localhost/path",
        "http://example.ts.net",
        "http://100.128.1.1",
        "https://example.ts.net.evil.org",
        "http://169.254.169.254",
        "https://8.8.8.8",
    ],
)
def test_endpoint_not_configurable_from_request(value):
    with pytest.raises(ValueError):
        Bridge(value)


def test_capture_disabled_and_concurrent_deduplication():
    requests = []
    now = 0

    def accept(request):
        requests.append(request)
        return httpx.Response(200, json={"code": 1, "data": ["205"]})

    client = Bridge(LOCAL, transport=httpx.MockTransport(accept), clock=lambda: now)
    with ThreadPoolExecutor(max_workers=5) as pool:
        results = list(pool.map(lambda _: client.archive("A1", "打印完成"), range(12)))
    assert len(requests) == 1
    assert all(r["message"] for r in results)
    request = requests[0]
    assert request.method == "POST"
    assert str(request.url) == LOCAL + "/addBrowserRecord"
    assert "authorization" not in request.headers
    data = json.loads(request.content)
    assert data["shouldMakeCapture"] is False
    assert data["content"] == "打印完成"
    assert set(data) == {"title", "content", "context", "tag", "create_time", "shouldMakeCapture"}
    now = 60
    client.archive("A1", "打印完成")
    client.archive("P1S", "打印完成")
    assert len(requests) == 3


@pytest.mark.parametrize(
    "status,body",
    [
        (302, {}),
        (404, {}),
        (500, {"code": 1, "data": [23]}),
        (200, {}),
        (200, {"code": 0, "msg": "private"}),
        (200, {"code": 1, "data": []}),
        (200, {"code": "1", "data": [0]}),
        (200, {"code": 1, "data": [2**63]}),
        (200, {"code": 1, "data": [1.5]}),
        (200, None),
    ],
)
def test_reject_unconfirmed_submissions_without_echoing_errors(status, body):
    calls = []

    def decline(request):
        calls.append(request)
        return httpx.Response(status, json=body, headers={"Location": "https://example.com"})

    adapter = Bridge(LOCAL, transport=httpx.MockTransport(decline))
    with pytest.raises(Rejected) as error:
        adapter.archive("A1", "暂停")
    assert error.value.status == 502
    assert "private" not in str(error.value)
    assert len(calls) == 1


def test_no_post_retry_on_timeout():
    calls = []

    def interrupt(request):
        calls.append(request)
        raise httpx.TimeoutException("private")

    with pytest.raises(Rejected) as error:
        Bridge(LOCAL, transport=httpx.MockTransport(interrupt)).archive("P1S", "完成")
    assert error.value.status == 502 and "private" not in str(error.value)
    assert len(calls) == 1


@pytest.mark.parametrize(
    "text",
    [
        "access_code=12345678",
        "serial: abc",
        "Bearer test",
        "http://example.com",
        "密钥",
        "访问码",
        "a" * 513,
        "   ",
        "line\nbreak",
    ],
)
def test_sensitive_text_rejected_before_post(text):
    with pytest.raises(Rejected) as error:
        Bridge(LOCAL, transport=httpx.MockTransport(lambda req: pytest.fail())).archive("A1", text)
    assert error.value.status == 422


def event(index, kind="completed"):
    return {
        "kind": kind,
        "ts": 1750000000,
        "printer_id": "A1",
        "id": index,
        "message": "private",
        "serial": "private",
    }


def test_incremental_preview_ack_and_failure_cursor(tmp_path, capsys):
    cursor = tmp_path / "cursor"
    posted = []

    def get(req):
        assert req.headers["authorization"] == "Bearer read-only"
        assert req.url.host == "100.100.20.1"
        if req.url.params["after"] == "0":
            return httpx.Response(200, json=[event(3), event(2, "audit"), event(1)])
        assert req.url.params["after"] == "2"
        return httpx.Response(200, json=[event(3)])

    def post(req):
        assert req.url.host == "127.0.0.1"
        assert "authorization" not in req.headers
        assert b"private" not in req.content
        posted.append(req)
        if len(posted) == 2:
            raise httpx.ConnectError("test")
        return httpx.Response(200, json={"code": 1, "data": [11]})

    args = (SOURCE, "read-only", cursor, ["completed"])
    src = httpx.MockTransport(get)
    adapter = Bridge(LOCAL, transport=httpx.MockTransport(post))
    assert sync(*args, transport=src) == 2
    assert not cursor.exists() and not posted
    assert "private" not in capsys.readouterr().out
    with pytest.raises(Rejected):
        sync(*args, transport=src, target=adapter)
    assert cursor.read_text() == "2"
    assert sync(*args, transport=src, target=adapter) == 1
    assert cursor.read_text() == "3"


@pytest.mark.parametrize("rows", [[event(3), event(3)], {}, [event(-1)], [event(1)] * 110])
def test_malformed_feed_fails_before_any_commit(rows):
    with pytest.raises(ValueError):
        read_batch(
            SOURCE, "reader", 2, transport=httpx.MockTransport(lambda _: httpx.Response(200, json=rows))
        )
