"""Protocol-level tests. No printer, credentials, or live network are needed."""

import json
import ssl
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace as Obj
from unittest.mock import Mock

import pytest

from printdock.devices import Device, DeviceError, device
from printdock.devices.telemetry import Telemetry
from printdock.devices.transport import LocalClient, Pairing

OK = Obj(is_failure=False)
FAILED = Obj(is_failure=True)


def push(**fields):
    return {"command": "push_status", **fields}


def light(mode):
    return [{"node": "chamber_light", "mode": mode}]


def full(**fields):
    data = push(
        msg=0,
        gcode_state="FINISH",
        nozzle_temper=23.5,
        nozzle_target_temper=0,
        bed_target_temper=0,
        print_error=0,
        lights_report=light("off"),
    )
    return {**data, **fields}


class Broker:
    """Emulate only the paho callbacks, not the object under test."""

    def __init__(self, pair):
        self.pair = pair
        self.sent = []
        self.reply = None
        self.disconnected = False

    def connect_async(self, host, port, keepalive):
        assert host == self.pair.serial
        assert port == 8883
        assert 10 <= keepalive <= 60

    def loop_start(self):
        self.on_connect(self, None, {}, OK, None)

    def loop_stop(self):
        assert self.disconnected

    def disconnect(self):
        self.disconnected = True
        self.on_disconnect(self, None, {}, OK, None)

    def subscribe(self, topic):
        assert topic == f"device/{self.pair.serial}/report"
        self.on_subscribe(self, None, 1, [OK], None)

    def publish(self, topic, body, qos, retain):
        assert topic == f"device/{self.pair.serial}/request"
        assert qos == 0 and not retain
        [(group, data)] = json.loads(body).items()
        self.sent.append((group, data))
        if self.reply is not None:
            self.reply(data)
        return Obj(rc=0)

    def receive(self, **packet):
        self.on_message(self, None, Obj(payload=json.dumps(packet).encode(), retain=False))


@pytest.fixture()
def printer(monkeypatch):
    monkeypatch.setattr(
        ssl,
        "create_default_context",
        lambda cafile: ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT),
    )
    monkeypatch.setattr(device, "LocalClient", Broker)
    d = Device("A1", "192.168.1.70", "Example", "demo1234", "printer.cer")
    d._TIMEOUT = 0.025
    d.start()
    yield d
    d.stop()


def test_transport_routes_tcp_without_changing_tls_host(printer, monkeypatch):
    client = LocalClient(printer._pair)
    connect = Mock()
    monkeypatch.setattr("socket.create_connection", connect)
    client._create_socket_connection()
    connect.assert_called_once_with(("192.168.1.70", 8883), timeout=4)
    assert client._ssl_context.verify_mode == ssl.CERT_REQUIRED
    assert client._ssl_context.check_hostname
    assert "demo1234" not in repr(printer._pair)


@pytest.mark.parametrize(
    "field,bad",
    [
        ("model", "Other"),
        ("serial", "invalid.host"),
        ("code", "a\nb12345"),
        ("ip", "example.invalid"),
        ("ip", "8.8.8.8"),
        ("ip", "127.0.0.1"),
        ("ip", "0.0.0.0"),
        ("ca", ""),
        ("ca", "nonexistent-file.cer"),
    ],
)
def test_invalid_pairing_is_sanitized(field, bad):
    values = {
        "model": "A1",
        "serial": "Example",
        "code": "demo1234",
        "ip": "192.168.1.20",
        "ca": "printer.cer",
    }
    values[field] = bad
    with pytest.raises(DeviceError) as err:
        Pairing.load(**values)
    assert "demo1234" not in str(err.value)
    assert "Example" not in str(err.value)


def test_subscribe_and_reconnect_discards_old_generation(printer):
    c = printer._client
    printer.start()
    assert printer._client is c
    assert [(g, d["command"]) for g, d in c.sent] == [
        ("info", "get_version"),
        ("pushing", "pushall"),
    ]
    info = {
        "command": "get_version",
        "module": [
            {"name": "ota", "sw_ver": "1", "sn": "secret"},
            {"name": "mc", "sw_ver": "2"},
            {},
            None,
        ],
    }
    c.receive(info={**info, "sequence_id": "wrong"})
    assert printer.snapshot()["firmware"] is None
    c.receive(info={**info, "sequence_id": c.sent[0][1]["sequence_id"]})
    c.receive(print=push(msg=1, nozzle_temper=18))
    assert not printer.snapshot()["online"]
    c.receive(print=full())
    assert printer.snapshot()["online"]
    assert printer.snapshot()["modules"] == {"ota": "1", "mc": "2"}
    c.disconnect()
    assert not printer.snapshot()["online"]
    c.loop_start()
    assert not printer.snapshot()["online"]
    assert "gcode_state" not in printer.snapshot()
    printer.stop()
    c.receive(print=full())
    assert not printer.snapshot()["online"]


def test_subscription_failure_or_login_failure_cannot_request_data(printer):
    c = printer._client
    c.disconnect()
    c.sent.clear()
    c.on_connect(c, None, {}, FAILED, None)
    c.on_subscribe(c, None, 1, [FAILED], None)
    c.receive(print=full())
    assert not printer.snapshot()["online"] and c.sent == []


@pytest.mark.parametrize(
    "payload,retained",
    [
        (b"not json", False),
        (b"null", False),
        (b"[]", False),
        (b'{"print":false}', False),
        (b"x" * 600000, False),
        (json.dumps({"print": full()}).encode(), True),
    ],
)
def test_invalid_packets_do_not_create_valid_state(printer, payload, retained):
    c = printer._client
    c.on_message(c, None, Obj(payload=payload, retain=retained))
    assert not printer.snapshot()["online"]


def test_projection_removes_secrets_and_coalesces_deltas(printer):
    c = printer._client
    c.receive(
        print=full(
            home_flag=0x20701,
            flag3=0x10010,
            project_id="secret",
            net={"wifi": "secret"},
            gcode_file="secret",
            ams={"ams": [{"tray": [{"tray_type": "PETG", "tag_uid": "secret", "remain": -1}]}]},
            ipcam={"timelapse": "off", "tutk_server": "secret"},
            hms=[{"code": 2, "sn": "secret"}],
        )
    )
    c.receive(print=push(msg=1, ams={"tray_now": "1"}, ipcam={"ipcam_record": "on"}))
    snap = printer.snapshot()
    assert "secret" not in json.dumps(snap)
    assert snap["ams"]["tray_now"] == "1"
    assert snap["ams"]["ams"][0]["tray"][0] == {"tray_type": "PETG", "remain": -1}
    assert snap["ipcam"] == {"timelapse": "off", "ipcam_record": "on"}
    assert snap["hms"] == [{"code": 2}]
    assert snap["hardware"]["homed_x"] and not snap["hardware"]["homed_y"]
    assert snap["hardware"]["authorization_enabled"] and snap["hardware"]["authorization_supported"]
    assert snap["hardware"]["ams_auto_switch"] and snap["hardware"]["prompt_sound"]
    snap["ams"].clear()
    assert printer.snapshot()["ams"]
    c.receive(print=full(hms=[]))
    assert "ams" not in printer.snapshot() and printer.snapshot()["hms"] == []


def test_stale_heartbeat_cannot_stand_in_for_initial_state():
    stream = Telemetry()
    stream.accept(push(msg=1), 1)
    assert not stream.snapshot(2, True, "1")["online"]
    stream.accept(full(), 2)
    stream.accept(push(msg=1), 4)
    assert stream.snapshot(5, True, "1")["age_s"] == 1
    assert not stream.snapshot(50, True, "1")["online"]


def test_stale_refresh_throttle(printer):
    c = printer._client
    c.sent.clear()
    printer._last_refresh = time.monotonic() - 301
    for _ in range(50):
        printer.snapshot()
    assert [d["command"] for _, d in c.sent] == ["pushall"]


@pytest.mark.parametrize(
    "update",
    [
        {"gcode_state": s}
        for s in (
            "RUNNING",
            "PAUSE",
            "SLICING",
            "PREPARE",
            "FAILED",
            "INIT",
            "UNKNOWN",
            None,
        )
    ]
    + [
        {"bed_target_temper": 60},
        {"nozzle_target_temper": 200},
        {"print_error": 1},
        {"lights_report": []},
        {"lights_report": light("flashing")},
        {"hms": [{"code": 7}]},
    ],
)
def test_unsafe_light_attempt_is_rejected_before_publish(printer, update):
    c = printer._client
    c.receive(print=full(**update))
    c.sent.clear()
    with pytest.raises(DeviceError):
        printer.light(True)
    assert c.sent == []


def test_guard_rechecks_job_after_refresh(printer):
    c = printer._client
    c.receive(print=full())
    printer._state.full_at -= 5
    c.reply = lambda data: c.receive(print=full(gcode_state="RUNNING"))
    c.sent.clear()
    with pytest.raises(DeviceError):
        printer.light(True)
    assert [d["command"] for _, d in c.sent] == ["pushall"]


def test_idempotent_light_and_strict_type(printer):
    c = printer._client
    c.receive(print=full())
    c.sent.clear()
    with pytest.raises(DeviceError):
        printer.light("off")
    assert printer.light(False)["light"] == "off"
    assert c.sent == []


def test_cloud_light_uses_local_feedback(printer):
    from contextlib import nullcontext

    c = printer._client
    c.receive(print=full())
    c.reply = lambda d: c.receive(print=full())

    def send(group, command, seq, **args):
        assert (group, command) == ("system", "ledctrl")
        c.receive(print=push(lights_report=light(args["led_mode"])))
        return True

    cloud = Mock()
    cloud.session.return_value = nullcontext(send)
    printer.use_cloud(cloud)
    result = printer.light(True, cloud=True)
    assert result["readback"] == dict(before="off", after="on", ack=None, via="cloud")


@pytest.mark.parametrize(
    "failure",
    ["disconnect", "reconnect", "wrong-ack", "rejected", "only-status", "only-ack"],
)
def test_uncertain_control_never_retries(printer, failure):
    c = printer._client
    c.receive(print=full())
    c.sent.clear()

    def reply(data):
        if failure == "disconnect":
            c.disconnect()
            return
        if failure == "reconnect":
            c.reply = None
            c.loop_start()
            return
        if failure != "only-status":
            c.receive(
                system={
                    "command": "ledctrl",
                    "sequence_id": "wrong" if failure == "wrong-ack" else data["sequence_id"],
                    "result": "fail" if failure == "rejected" else "success",
                }
            )
        if failure != "only-ack":
            c.receive(print=push(lights_report=light("on")))

    c.reply = reply
    with pytest.raises(DeviceError):
        printer.light(True)
    assert sum(d["command"] == "ledctrl" for _, d in c.sent) == 1


def test_serialized_command_waits_for_report_after_ack(printer):
    c = printer._client
    c.receive(print=full())
    printer._TIMEOUT = 2
    sent = Event()

    def reply(data):
        c.receive(system={**data, "result": "success"})
        sent.set()

    c.reply = reply
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(printer.light, True)
        assert sent.wait(1)
        with pytest.raises(DeviceError, match="in progress"):
            printer.light(False)
        assert not future.done()
        c.receive(print=push(lights_report=light("on")))
        assert future.result(timeout=1)["light"] == "on"


@pytest.mark.parametrize(
    "action,source,target", [("pause", "RUNNING", "PAUSE"), ("resume", "PAUSE", "RUNNING")]
)
def test_job_requires_same_task_and_observed_transition(printer, action, source, target):
    c = printer._client
    c.receive(print=full(gcode_state=source, subtask_name="demo", task_id="42"))
    ref = printer.snapshot()["job_ref"]
    assert "task_id" not in printer.snapshot()
    c.reply = lambda data: c.receive(print=push(gcode_state=target))
    assert printer.job_control(action, ref)["gcode_state"] == target
    assert c.sent[-1][0] == "print" and c.sent[-1][1]["command"] == action
    with pytest.raises(DeviceError):
        printer.job_control(action, ref)


@pytest.mark.parametrize(
    "failure", ["ack_only", "negative", "switch", "offline", "fault", "hms", "old_ref", "stop"]
)
def test_job_failure_does_not_retry(printer, failure):
    c = printer._client
    c.receive(print=full(gcode_state="RUNNING", subtask_name="demo", task_id="42"))
    ref = printer.snapshot()["job_ref"]
    if failure == "fault":
        c.receive(print=push(print_error=22))
    if failure == "hms":
        c.receive(print=push(hms=[{"code": 2}]))
    if failure == "old_ref":
        c.receive(print=push(task_id="43"))

    def reply(data):
        if data["command"] != "pause":
            return
        if failure == "offline":
            c.on_disconnect(c, None, {}, FAILED, None)
        if failure == "switch":
            c.receive(print=push(task_id="43", gcode_state="PAUSE"))
        if failure in ("negative", "ack_only"):
            c.receive(print={**data, "result": "fail" if failure == "negative" else "success"})

    c.reply = reply
    with pytest.raises(DeviceError):
        printer.job_control("stop" if failure == "stop" else "pause", ref)
    assert len([x for x in c.sent if x[0] == "print"]) == int(
        failure in ("ack_only", "negative", "switch", "offline")
    )


def test_offline_media_blocked_and_frame_request_coalesced(printer, monkeypatch):
    camera = Mock(return_value=b"frame")
    files = Mock(return_value=[])
    monkeypatch.setattr(device.media, "camera", camera)
    monkeypatch.setattr(device.media, "files", files)
    with pytest.raises(DeviceError):
        printer.frame()
    with pytest.raises(DeviceError):
        printer.files()
    printer._client.receive(print=full())
    assert printer.frame() == printer.frame() == b"frame"
    camera.assert_called_once_with(printer._pair)
    assert printer.files() == []
    files.assert_called_once_with(printer._pair, "/")


def test_start_plate(printer, monkeypatch):
    from printdock.devices import media

    c = printer._client
    c.receive(print=full(nozzle_diameter="0.4"))
    monkeypatch.setattr(media, "upload_plate", lambda pair, name, data, check: check())

    def reply(d):
        assert d["command"] == "project_file" and not d["use_ams"]
        c.receive(
            print=full(gcode_state="PREPARE", subtask_name=d["subtask_name"], nozzle_diameter="0.4")
        )

    c.reply = reply
    assert printer.start_plate(b"fixture").startswith("dock-")
    with pytest.raises(device.DeviceError):
        printer.start_plate(b"fixture")


@pytest.mark.parametrize("case", ["ok", "foreign", "wrong_ip", "wrong_cert", "online", "outside"])
def test_discovery(printer, monkeypatch, case):
    from unittest.mock import MagicMock

    from printdock.devices import discovery

    c = printer._client
    if case != "online":
        c.disconnect()
    ip = "192.168.1.71" if case != "outside" else "192.168.2.71"
    sn = "Example" if case != "foreign" else "Other"
    addr = ip if case != "wrong_ip" else "192.168.1.72"
    data = f"ST: urn:bambulab-com:device:3dprinter:1\r\nUSN: {sn}\r\nLocation: {addr}\r\n".encode()
    monkeypatch.setattr(discovery, "discover", lambda *_: [(data, ip)])
    route = MagicMock()
    route.__enter__.return_value.getsockname.return_value = ("192.168.1.5", 0)
    monkeypatch.setattr(discovery.socket, "socket", lambda *_: route)
    monkeypatch.setattr(discovery.socket, "create_connection", MagicMock())
    wrap = MagicMock()
    if case == "wrong_cert":
        wrap.side_effect = ssl.SSLError()
    monkeypatch.setattr(printer._pair.tls, "wrap_socket", wrap)
    fleet = MagicMock()
    fleet.stop_signal.is_set.return_value = False
    fleet.printers = {"a": Obj(port=printer)}
    fleet.get.return_value = fleet.printers["a"]
    discovery.recover(fleet)
    assert (printer.snapshot()["network"]["ip"] == ip) == (case == "ok")
    assert fleet.store.add_event.called == (case == "ok")
    assert wrap.called == (case in ("ok", "wrong_cert"))


@pytest.mark.parametrize(
    "case", ["observed", "acknowledged", "denied", "changed", "timeout", "unchanged"]
)
def test_control_readback(printer, case):
    c = printer._client
    c.receive(print=full())

    def reply(d):
        if d["command"] == "pushall":
            c.receive(
                print=full(
                    bed_target_temper=55 if case == "unchanged" else 0,
                    gcode_state="RUNNING" if case == "changed" else "IDLE",
                )
            )
            return
        assert d["param"] == "M140 S55\n"
        if case == "observed":
            c.receive(print=push(bed_target_temper=55))
        elif case in ("denied", "acknowledged"):
            c.receive(
                print={
                    "command": "gcode_line",
                    "sequence_id": d["sequence_id"],
                    "result": "success" if case == "acknowledged" else "fail",
                }
            )

    c.reply = reply
    if case in ("observed", "acknowledged", "unchanged"):
        outcome = printer.control("bed", 55)
        assert outcome["result"] == case
        assert outcome["readback"]["after"] == (0 if case == "acknowledged" else 55)
    else:
        with pytest.raises(device.DeviceError):
            printer.control("bed", 55)
    assert sum(d["command"] == "gcode_line" for _, d in c.sent) == int(
        case not in ("changed", "unchanged")
    )
