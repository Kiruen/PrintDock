import io
from unittest.mock import Mock
from zipfile import ZipFile

import httpx
import pytest
from fastapi.testclient import TestClient

from printdock.application import Fleet, Printer, Rejected
from printdock.cloud_link import Account, Link, Login
from printdock.insights import Insights
from printdock.library.models import make_stl
from printdock.library.service import Library
from printdock.library.slicer import verify
from printdock.library.vault import Vault
from printdock.monitoring.service import Monitor, Policy
from printdock.monitoring.vision import GrowthWatch, Streak
from printdock.security import Access
from printdock.server import create_app

ADMIN = {"Authorization": "Bearer " + "a" * 32}
READ = {"Authorization": "Bearer " + "b" * 32}


def document(copies=2):
    out = io.BytesIO()
    with ZipFile(out, "w") as z:
        z.writestr(
            "3D/3dmodel.model",
            '<model><resources><object id="1"><mesh><vertices><vertex x="0" y="1" z="0"/><vertex x="2" y="0" z="2"/><vertex x="4" y="0" z="1"/></vertices><triangles><triangle v1="0" v2="1" v3="2"/></triangles></mesh></object></resources><build><item objectid="1"/></build></model>',
        )
        z.writestr(
            "Metadata/model_settings.config",
            '<config><object id="1"><metadata key="name" value="fixture"/></object><plate><metadata key="plater_id" value="9"/><model_instance><metadata key="object_id" value="1"/></model_instance></plate></config>',
        )
        z.writestr(
            "Metadata/slice_info.config",
            "<config><plate>" + copies * '<object name="fixture"/>' + "</plate></config>",
        )
        z.writestr("Metadata/plate_1.gcode", "; filament used [g] = 14.8\nG1 X0")
    return out.getvalue()


@pytest.fixture
def env(tmp_path):
    p = Mock()
    p.snapshot.return_value = dict(
        online=True,
        age_s=1,
        print_error=0,
        hms=[],
        gcode_state="RUNNING",
        subtask_name="fixture",
        job_ref="one",
        layer_num=4,
        stg_cur=0,
        mc_percent=4,
    )
    p.frame.side_effect = [bytes([x]) for x in range(1, 30)]
    f = Fleet({"p": Printer("Example", "P1S", p)}, Insights("sqlite://"))
    f.library = Library(f, tmp_path)
    f.monitor = Monitor(f)
    f.monitor.vision = Mock()
    f.monitor.vision.analyze.return_value = {"brightness": 0.4, "score": 0.92}
    f.library.vault.observe("p", p.snapshot())
    return f, p


def test_vault_search_reopen_and_dual_plate(tmp_path):
    v = Vault(tmp_path)
    data = document()
    item = v.ingest("fixture.3mf", data)
    assert v.ingest("copy.3mf", data)["id"] == item["id"]
    assert len(v.search("")) == 1
    assert item["parts"][0]["plate"] == "9"
    v.alias(item["id"], "fastener")
    assert Vault(tmp_path).search("FASTENER")[0]["id"] == item["id"]
    stl, dims = make_stl("fixture.3mf", data, "0")
    assert dims == [4, 1, 2]
    assert make_stl("a.stl", stl, "0")[1] == dims
    assert verify(data, 2)["grams"] == "14.8"
    with pytest.raises(ValueError):
        verify(data, 1)
    assert v.ingest("demo.stl", stl)["kind"] == "model"
    assert v.ingest("file.gcode", b"G1 X3")["kind"] == "slice"
    with pytest.raises(Rejected):
        Vault(tmp_path, quota=1).ingest("x.gcode", b"G0 Y2")


@pytest.mark.parametrize(
    "name", ["../x.stl", "a.gcode", "b.zip", "a\\b.stl", "f.3mf", "f.stl", "x\n.stl"]
)
def test_reject_bad_input(tmp_path, name):
    with pytest.raises(Rejected):
        Vault(tmp_path).ingest(name, b"not a model")


def test_watch_unchanged_and_no_growth():
    s = dict(job_ref="test", layer_num=1, stg_cur=0, gcode_state="RUNNING")
    w = GrowthWatch()

    def observe(d):
        return w.observe(s, {"brightness": 0.4}, [1, 2, 3], d, 4)

    observe(0)
    assert [observe(0) for _ in range(4)][-1] == "frozen"
    for i in range(1, 5):
        s["layer_num"] += 1
        status = observe(i)
    assert status == "air_watch"
    assert observe(6) is None
    s["gcode_state"] = "PAUSE"
    assert observe(7) is None


def test_streak():
    s = dict(job_ref="T", online=True, gcode_state="RUNNING", layer_num=5, stg_cur=0)
    w = Streak()

    def frame(i, score=0.99):
        return w.observe(s, {"score": score, "brightness": 0.5}, str(i), i, Policy())

    assert frame(1, 0.1) == "normal"
    assert frame(2) == "suspect"
    assert frame(2) == "unchanged"
    assert frame(3) == "suspect"
    assert frame(4) == "alarm"
    assert frame(5) == "suspect"
    s["job_ref"] = "new"
    assert frame(6) == "suspect"
    assert frame(100) == "suspect"
    assert w.hits == 1
    s["online"] = False
    assert frame(101) == "unrated"


@pytest.mark.parametrize("auto,fail", [(False, False), (True, True), (True, False)])
def test_audit_action_only_once(env, auto, fail):
    f, p = env
    g = f.monitor
    g.configure("p", Policy(auto_pause=auto))
    if fail:
        p.job_control.side_effect = RuntimeError
    else:
        p.job_control.return_value = {"gcode_state": "PAUSE"}
    results = [g.capture("p")["kind"] for _ in range(5)]
    assert results.count("alarm") == 1
    assert p.job_control.call_count == int(auto)
    journal = g.timeline("p")["records"]
    assert sum(r["kind"] == "action" for r in journal) == int(auto)
    frame = next(r for r in journal if r["available"])
    assert g.archive.image("p", frame["id"])
    assert g.archive.image("q", frame["id"]) is None
    assert "spaghetti" in {e["kind"] for e in f.store.events()}
    if fail:
        assert "pause_unconfirmed" in {e["kind"] for e in f.store.events()}
    assert Monitor(f).policies["p"].auto_pause == auto
    g.archive.quota = 1
    g.archive.prune()
    assert not g.archive.image("p", frame["id"])


@pytest.mark.parametrize("kind", ["air_watch", "frozen", "manual", "alarm", "fault", "suspect"])
def test_evidence_retention(env, kind):
    archive = env[0].monitor.archive
    important = archive.write("p", kind, {}, b"image")
    normal = archive.write("p", "normal", {}, b"image")
    archive.quota = 6
    archive.prune()
    assert archive.image("p", normal) is None
    ordinary = archive.write("p", "normal", {}, b"x")
    with archive.vault.db() as db:
        db.execute("update journal set ts=ts-8*86400")
    archive.prune()
    assert archive.image("p", important) == b"image"
    assert archive.image("p", ordinary) is None
    assert archive.recent("p")[0]["digest"]
    with archive.vault.db() as db:
        db.execute("update journal set ts=ts-83*86400")
    archive.prune()
    assert not archive.recent("p")


def test_fault_evidence(env):
    f, p = env
    g = f.monitor
    g.vision.analyze.side_effect = RuntimeError
    assert g.capture("p")["kind"] == "inference_error"
    p.frame.side_effect = OSError
    assert g.capture("p") is None
    with pytest.raises(Rejected):
        g.capture("p", True)
    assert g.timeline("p", job=1, layer=4)["records"][0]["kind"] == "camera_gap"


def test_card_sync(env):
    f, p = env
    p.files.return_value = [
        {"name": "fixture.3mf", "modified": "today", "size": len(document()), "directory": False}
    ]
    p.cache_file.return_value = document()
    for _ in range(2):
        f.library.collect("p", p, "fixture")
    p.cache_file.assert_called_once()
    v = f.library.vault
    v.observe("p", {**p.snapshot(), "gcode_state": "FINISH"})
    v.observe("p", p.snapshot())
    assert len(v.history("fixture")) == 2
    assert v.history()[0]["name_matches"]


@pytest.mark.parametrize("status", [200, 400, 403, 429, 503])
def test_cn_sms(env, tmp_path, status):
    def remote(request):
        assert str(request.url) == "https://api.bambulab.cn/v1/user-service/user/sendsmscode"
        assert b'"phone"' in request.content and b"codeLogin" in request.content
        return httpx.Response(status, json={} if status == 200 else {"error": "private"})

    link = Link(tmp_path, env[0].printers, httpx.MockTransport(remote))
    body = Account(region="cn", account="10000000000")
    if status == 200:
        assert link.authenticate(None, body)["requested"]
    else:
        with pytest.raises(Rejected, match=f"短信验证码申请.*{status}") as error:
            link.authenticate(None, body)
        assert "private" not in str(error.value)
    assert not link.links


def test_link(env, tmp_path):
    f, p = env

    def remote(r):
        if r.url.path.endswith("login"):
            return httpx.Response(200, json={"accessToken": "fake"})
        if r.url.path.endswith("preference"):
            return httpx.Response(200, json={"uid": 7})
        if r.url.path.endswith("bind"):
            return httpx.Response(200, json={"devices": [{"dev_id": "example"}]})
        return httpx.Response(200, json={"code": 0})

    link = Link(tmp_path, f.printers, httpx.MockTransport(remote))
    creds = dict(region="cn", account="test@example.com")
    assert link.authenticate(None, Account(**creds))["requested"]
    with pytest.raises(Rejected):
        link.authenticate(None, Account(**creds))
    p.matches_serial.return_value = False
    with pytest.raises(Rejected):
        link.authenticate("p", Login(**creds, code="123456"))
    p.matches_serial.return_value = True
    assert not link.authenticate("p", Login(**creds, code="123456"))["control_verified"]
    assert Link(tmp_path, f.printers).links["p"]["uid"] == "7"
    link.update("p", None)
    assert not link.links


def test_private_api(env, tmp_path):
    f, p = env
    hosts = ["testserver", "dock.example.ts.net"]
    with TestClient(create_app(f, Access("a" * 32, "b" * 32), hosts, tmp_path)) as c:
        url = "/api/cloud/secure?printer=p"
        assert c.get(url).status_code == 401
        redirect = c.get(url, headers=ADMIN, follow_redirects=False)
        assert redirect.status_code == 303
        assert redirect.headers["location"] == "https://dock.example.ts.net/#cloud/p"
        assert c.get("/api/library/search").status_code == 401
        path = "/api/library/import?name=demo.3mf"
        assert c.post(path, headers=READ, content=document()).status_code == 403
        key = c.post(path, headers=ADMIN, content=document()).json()["id"]
        assert c.get("/api/library/assets/" + key, headers=READ).json()["parts"]
        assert (
            c.get("/api/library/files/" + key, headers=ADMIN).content == document()
            or c.get("/api/library/files/" + key, headers=ADMIN).status_code == 200
        )
        assert c.patch("/api/library/assets/" + key + "?alias=abc", headers=ADMIN).status_code == 200
        assert c.get("/api/library/search?q=abc", headers=READ).json()["assets"]
        assert (
            c.post(
                "/api/cloud/code", headers=ADMIN, json={"region": "cn", "account": "example"}
            ).status_code
            == 403
        )
        assert c.get("/api/evidence/p", headers=READ).status_code == 200
        assert c.put("/api/evidence/p/policy", headers=ADMIN, json={"interval": 6}).status_code == 200
        img = c.post("/api/evidence/p/capture", headers=ADMIN).json()["id"]
        assert c.get(f"/api/evidence/p/{img}/image", headers=READ).status_code == 200
        assert c.get("/api/evidence/p/100000/image", headers=READ).status_code == 404
        r = c.post(
            "/api/library/plates",
            headers=ADMIN,
            json={"asset": key, "part": "0", "printer": "p", "material": "PETG", "copies": 2},
        )
        assert r.status_code == 503


@pytest.mark.parametrize(
    "case", ["ok", "busy", "nozzle", "unbound", "changed", "corrupt", "unchecked", "rejected", "import"]
)
def test_dispatch(env, case):
    from printdock.library.dispatch import Confirmation, DeviceError

    f, p = env
    state = p.snapshot.return_value
    state.update(
        nozzle_diameter="0.4",
        light="off",
        gcode_state="IDLE",
        nozzle_target_temper=0,
        bed_target_temper=0,
    )
    d = f.library.dispatch
    v = f.library.vault
    key = v.ingest(
        "test.3mf",
        document(),
        "upload" if case == "import" else "slicer",
        recipe={"printer_id": "p", "model": "P1S", "copies": 2},
    )["id"]
    if case == "busy":
        state["gcode_state"] = "RUNNING"
    if case == "nozzle":
        state["nozzle_diameter"] = "0.6"
    if case == "unbound":
        state["hardware"] = {"authorization_enabled": True}
    if case in ("busy", "nozzle", "unbound", "import"):
        with pytest.raises(Rejected):
            d.preview(key)
        return
    req = Confirmation(ticket=d.preview(key)["ticket"], bed_clear=case != "unchecked", spool_ready=True)
    if case == "changed":
        state["gcode_state"] = "RUNNING"
    if case == "corrupt":
        (v.path / key).write_bytes(b"bad")
    if case == "rejected":
        p.start_plate.side_effect = DeviceError("error")
    if case == "ok":
        assert d.start(key, req)["task"]
    with pytest.raises(Rejected):
        d.start(key, req)
    assert p.start_plate.call_count == int(case in ("rejected", "ok"))


@pytest.mark.parametrize("angle", [0, 90, 180, 270])
def test_grid(angle):
    from printdock.library.layout import Layout, arrange
    from printdock.library.models import binary_mesh

    mesh, _ = make_stl("sample.3mf", document(), "0")
    out = arrange(mesh, 4, Layout(columns=2, rotation=angle))
    faces = list(binary_mesh(out))
    assert len(faces) == 4
    assert faces[1][0] - faces[0][0] == (9 if angle % 180 else 12)
    with pytest.raises(Rejected):
        arrange(mesh, 12, Layout(columns=12, gap=50))


def test_external_camera(env, monkeypatch):
    from contextlib import nullcontext

    from PIL import Image

    from printdock.monitoring import cameras

    m = env[0].monitor
    monkeypatch.setenv("PRINTDOCK_CAMERAS", '{"p":{"top":"https://example.invalid/frame"}}')
    with pytest.raises(Rejected):
        m.configure("p", Policy(camera="unknown"))
    m.configure("p", Policy(camera="top"))
    buf = io.BytesIO()
    Image.new("RGB", (1920, 1080)).save(buf, "JPEG")
    resp = Mock()
    resp.iter_raw.return_value = [buf.getvalue()]
    monkeypatch.setattr(cameras.httpx, "stream", lambda *a, **k: nullcontext(resp))
    m.capture("p", True)
    assert m.timeline("p")["records"][0]["metadata"]["resolution"] == [1920, 1080]
    resp.iter_raw.return_value = [b"bad"]
    assert m.capture("p") is None
    assert m.timeline("p")["records"][0]["kind"] == "camera_gap"
