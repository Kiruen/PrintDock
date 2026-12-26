import pytest
from fastapi.testclient import TestClient

from printdock.application import Fleet, Printer
from printdock.devices import DeviceError
from printdock.insights import Insights
from printdock.security import Access
from printdock.server import create_app

ADMIN = "a" * 35
VIEWER = "v" * 35
ADMIN_HEADERS = {"Authorization": f"Bearer {ADMIN}"}
READ = {"Authorization": f"Bearer {VIEWER}"}


class Port:
    def __init__(self):
        self.status = dict(
            age_s=2,
            online=True,
            gcode_state="FINISH",
            light="off",
            nozzle_temper=20,
            bed_temper=21,
            nozzle_target_temper=0,
            bed_target_temper=0,
            print_error=0,
            hms=[],
        )
        self.actions = []
        self.error = False

    def start(self):
        pass

    def stop(self):
        pass

    def snapshot(self):
        return dict(self.status)

    def files(self, folder):
        return [{"name": "sample", "folder": folder}]

    def frame(self):
        return b"sample"

    def light(self, on):
        if self.error:
            raise DeviceError("not confirmed")
        self.actions.append(on)
        self.status["light"] = "on" if on else "off"


@pytest.fixture(scope="module")
def environment(tmp_path_factory):
    folder = tmp_path_factory.mktemp("resources")
    (folder / "a1.png").write_bytes(b"image")
    store = Insights("sqlite://")
    f = Fleet({"a1": Printer("Studio A", "A1", Port())}, store)
    app = create_app(f, Access(ADMIN, VIEWER), ["testserver"], folder)
    with TestClient(app) as client:
        yield client, f


@pytest.fixture
def api(environment):
    client, fleet = environment
    client.cookies.clear()
    port = Port()
    fleet.get("a1").port = port
    return client, port


def rpc(client, method="tools/list", params=None, head=READ, path="/mcp"):
    return client.post(
        path,
        headers={"accept": "application/json,text/event-stream", **head},
        json={"method": method, "params": params or {}, "jsonrpc": "2.0", "id": 1},
    )


@pytest.mark.parametrize(
    "url",
    [
        "printers",
        "printers/a1",
        "printers/a1/files",
        "printers/a1/image",
        "printers/a1/camera",
        "printers/a1/stats",
        "printers/a1/history",
        "printers/a1/history.csv",
        "printers/a1/summary",
        "printers/a1/context",
        "events",
        "events.csv",
        "rules",
        "diagnostics",
        "recommend",
    ],
)
def test_public_reads_need_authentication(api, url):
    c, _ = api
    assert c.get("/api/" + url).status_code == 401
    assert c.get("/api/" + url, headers=READ).status_code == 200


def test_cookie_revoked(api):
    c, _ = api
    assert not c.get("/api/session").json()["authenticated"]
    assert c.post("/api/session", json={"token": "bad"}).status_code == 401
    r = c.post("/api/session", json={"token": VIEWER})
    assert r.json()["role"] == "viewer"
    cookie = r.headers["set-cookie"]
    assert "httponly" in cookie.lower() and "samesite=strict" in cookie.lower()
    assert VIEWER not in cookie
    assert c.get("/api/printers").status_code == 200
    assert rpc(c, head={}).status_code == 401
    assert c.delete("/api/session").status_code == 204
    assert c.get("/api/printers", headers={"cookie": cookie.split(";")[0]}).status_code == 401


@pytest.mark.parametrize(
    "metadata",
    [{"host": "wrong.com"}, {"origin": "https://untrusted.org"}, {"sec-fetch-site": "cross-site"}],
)
def test_host_origin(api, metadata):
    c, p = api
    r = c.post("/api/printers/a1/light", headers={**ADMIN_HEADERS, **metadata}, json={"on": True})
    assert r.status_code in (400, 403)
    assert not p.actions


@pytest.mark.parametrize(
    "path",
    [
        "printers/unknown",
        "printers/unknown/history",
        "printers/unknown/stats",
        "printers/unknown/files",
        "printers/unknown/image",
        "printers/unknown/camera",
        "events?printer_id=notfound",
    ],
)
def test_unknown_id(api, path):
    assert api[0].get("/api/" + path, headers=READ).status_code == 404


@pytest.mark.parametrize(
    "change",
    [{"gcode_state": s} for s in ("RUNNING", "PAUSE", "PREPARE", "FAILED", "SLICING", None)]
    + [
        {"age_s": 11},
        {"age_s": None},
        {"online": False},
        {"nozzle_target_temper": 70},
        {"bed_target_temper": 30},
        {"print_error": 42},
        {"hms": [{"code": 2}]},
        {"light": None},
    ],
)
def test_interlock(api, change):
    c, p = api
    p.status.update(change)
    assert not c.get("/api/printers/a1", headers=READ).json()["can_control"]
    assert c.post("/api/printers/a1/light", headers=ADMIN_HEADERS, json={"on": True}).status_code == 409
    r = rpc(
        c,
        "tools/call",
        {"name": "set_printer_light", "arguments": {"printer_id": "a1", "on": True}},
        ADMIN_HEADERS,
    )
    assert r.json()["result"]["isError"]
    assert not p.actions


@pytest.mark.parametrize("data", [{}, {"on": 1}, {"on": "false"}, {"on": True, "gcode": "foo"}])
def test_strict_body(api, data):
    c, p = api
    assert c.post("/api/printers/a1/light", headers=ADMIN_HEADERS, json=data).status_code == 422
    assert not p.actions


@pytest.mark.parametrize(
    "action,source,target", [("pause", "RUNNING", "PAUSE"), ("resume", "PAUSE", "RUNNING")]
)
def test_job_contract(api, action, source, target):
    c, p = api
    ref = "e" * 32
    p.status.update(job_ref=ref, gcode_state=source)

    def command(cmd, token):
        assert cmd == action and token == ref
        p.actions.append(cmd)
        p.status.update(gcode_state=target)
        return p.snapshot()

    p.job_control = command
    url = "/api/printers/a1/job"
    body = {"action": action, "job_ref": ref}
    assert c.post(url, headers=READ, json=body).status_code == 403
    assert c.post(url, headers=ADMIN_HEADERS, json={**body, "job_ref": "0" * 32}).status_code == 409
    assert c.post(url, headers=ADMIN_HEADERS, json={**body, "action": "stop"}).status_code == 422
    assert not p.actions
    assert c.post(url, headers=ADMIN_HEADERS, json=body).json()["gcode_state"] == target
    assert c.post(url, headers=ADMIN_HEADERS, json=body).status_code == 409
    p.status.update(gcode_state=source)
    params = {"name": action + "_print", "arguments": {"printer_id": "a1", "job_ref": ref}}
    assert rpc(c, "tools/call", params, READ).json()["result"]["isError"]
    assert not rpc(c, "tools/call", params, ADMIN_HEADERS).json()["result"]["isError"]
    assert p.actions == [action, action]


def test_writes(api):
    c, p = api
    for path in ["printers/a1/light", "bridge/a1"]:
        assert c.post("/api/" + path, headers=READ, json={"on": True}).status_code == 403
    assert c.patch("/api/rules/eta", headers=READ, json={"enabled": True}).status_code == 403
    assert c.post("/api/bridge/a1", headers=ADMIN_HEADERS, json={}).status_code == 503
    assert (
        c.post("/api/printers/a1/light", headers=ADMIN_HEADERS, json={"on": True}).json()["light"]
        == "on"
    )
    assert p.actions == [True]
    p.error = True
    assert c.post("/api/printers/a1/light", headers=ADMIN_HEADERS, json={"on": False}).status_code == 502
    assert c.get("/api/events", headers=READ).json()[0]["kind"] == "light_unknown"


def test_rule_updates(api):
    c, _ = api
    for key, body in [("unknown", {"enabled": True}), ("eta", {}), ("eta", {"threshold": -10})]:
        assert c.patch("/api/rules/" + key, headers=ADMIN_HEADERS, json=body).status_code == 422
    assert (
        c.patch("/api/rules/eta", headers=ADMIN_HEADERS, json={"threshold": 5}).json()["threshold"] == 5
    )


@pytest.mark.parametrize("path", ["/mcp", "/mcp/"])
def test_mcp_segregation(api, path):
    c, p = api
    assert rpc(c, head={}, path=path).status_code == 401
    for headers, admin in ((READ, False), (ADMIN_HEADERS, True)):
        result = rpc(c, head=headers, path=path).json()["result"]
        assert ("set_printer_light" in {t["name"] for t in result["tools"]}) == admin
    r = rpc(
        c,
        "tools/call",
        {"name": "set_printer_light", "arguments": {"printer_id": "a1", "on": True}},
        READ,
    )
    assert r.json()["result"]["isError"] and not p.actions


@pytest.mark.parametrize(
    "name",
    [
        "printer_status",
        "printer_context",
        "fleet_status",
        "summarize_fleet",
        "printer_history",
        "printer_stats",
        "recent_events",
        "ams_inventory",
        "printer_camera",
        "card_directory",
        "alert_rules",
        "recommend_printer",
        "hardware_diagnostics",
    ],
)
def test_mcp_contract(api, name):
    c, _ = api
    args = (
        {}
        if name
        in (
            "fleet_status",
            "summarize_fleet",
            "recent_events",
            "ams_inventory",
            "alert_rules",
            "recommend_printer",
            "hardware_diagnostics",
        )
        else {"printer_id": "a1"}
    )
    r = rpc(c, "tools/call", {"name": name, "arguments": args})
    assert not r.json()["result"]["isError"]
