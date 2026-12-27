"""One MQTT session per printer, shared by user interfaces and AI tools."""

import json
import secrets
import threading
import time
from contextlib import contextmanager, nullcontext
from dataclasses import replace

import paho.mqtt.client as mqtt

from . import media
from .controls import guard
from .discovery import mac_for
from .stream import LiveCamera
from .telemetry import Telemetry, versions
from .transport import DeviceError, LocalClient, Pairing


def _seq():
    return str(secrets.randbelow(50000) + 10000)


@contextmanager
def _exclusive(lock):
    if not lock.acquire(blocking=False):
        raise DeviceError("A device operation is already in progress")
    try:
        yield
    finally:
        lock.release()


class Device:
    _TIMEOUT = 8.0

    def __init__(self, model, ip, serial, code, ca, *, cloud_jobs=None):
        self.model = model
        self._cloud_jobs = cloud_jobs
        self._pair = Pairing.load(model, ip, serial, code, ca)
        self._mac = None
        self._cv = threading.Condition()
        self._write_lock = threading.Lock()
        self._camera_lock = threading.Lock()
        self._live = LiveCamera()
        self._card_lock = threading.Lock()
        self._client = None
        self._connected = False
        self._state = Telemetry()
        self._modules = {}
        self._version_seq = self._light_seq = self._ack = None
        self._frame = None
        self._frame_at = 0.0
        self._last_refresh = 0.0
        self._job_command = self._job_result = None
        self._motion_until = 0.0

    def matches_serial(self, value):
        return value == self._pair.serial

    def offline_pair(self):
        with self._cv:
            return self._pair if self._client and not self._connected else None

    def relocate(self, pair, ip):
        with self._cv:
            if self._connected or self._pair is not pair or self._client is None:
                return False
            old, self._client = self._client, None
            self._pair = replace(pair, ip=ip)
            self._mac = self._frame = None
            self._live.stop()
            self._state = Telemetry()
            self._modules = {}
            self.start()
        old.disconnect()
        old.loop_stop()
        return True

    def use_cloud(self, settings):
        with self._write_lock:
            self._cloud_jobs = settings

    def start(self):
        with self._cv:
            if self._client is not None:
                return
            client = LocalClient(self._pair)
            client.on_connect = self._on_connect
            client.on_disconnect = self._on_disconnect
            client.on_subscribe = self._on_subscribe
            client.on_message = self._on_message
            client.connect_async(self._pair.serial, 8883, keepalive=20)
            self._client = client
            client.loop_start()

    def stop(self):
        self._live.stop()
        with self._cv:
            client, self._client = self._client, None
            self._connected = False
            self._cv.notify_all()
        if client is not None:
            client.disconnect()
            client.loop_stop()
        self._frame = None

    def _on_connect(self, client, userdata, flags, reason, properties):
        with self._cv:
            if client is not self._client or reason.is_failure:
                return
            self._connected = False
            self._state = Telemetry()
            self._modules = {}
            self._ack = self._light_seq = None
            self._cv.notify_all()
            client.subscribe(f"device/{self._pair.serial}/report")

    def _on_disconnect(self, client, userdata, flags, reason, properties):
        with self._cv:
            if client is self._client:
                self._connected = False
                self._cv.notify_all()

    def _on_subscribe(self, client, userdata, mid, reasons, properties):
        with self._cv:
            if client is not self._client or any(r.is_failure for r in reasons):
                return
            self._connected = True
            self._mac = mac_for(self._pair.ip)
            self._version_seq = _seq()
            self._publish("info", "get_version", self._version_seq)
            self._refresh()

    def _publish(self, group, command, seq, **args):
        payload = {group: {"command": command, "sequence_id": seq, **args}}
        info = self._client.publish(
            f"device/{self._pair.serial}/request",
            json.dumps(payload),
            qos=0,
            retain=False,
        )
        return info.rc == mqtt.MQTT_ERR_SUCCESS

    def _refresh(self):
        self._last_refresh = time.monotonic()
        return self._publish("pushing", "pushall", _seq())

    def _on_message(self, client, userdata, message):
        if message.retain or len(message.payload) > 512 * 1024:
            return
        try:
            packet = json.loads(message.payload)
        except (ValueError, RecursionError):
            return
        if not isinstance(packet, dict):
            return
        with self._cv:
            if client is not self._client or not self._connected:
                return
            info = packet.get("info")
            if (
                isinstance(info, dict)
                and info.get("command") == "get_version"
                and str(info.get("sequence_id")) == self._version_seq
                and isinstance(info.get("module"), list)
            ):
                self._modules = versions(info["module"])
            status = packet.get("print")
            if isinstance(status, dict):
                if self._job_command == (status.get("command"), str(status.get("sequence_id"))):
                    self._job_result = status.get("result")
                self._state.accept(status, time.monotonic())
            system = packet.get("system")
            if (
                isinstance(system, dict)
                and system.get("command") == "ledctrl"
                and str(system.get("sequence_id")) == self._light_seq
            ):
                self._ack = system.get("result") == "success"
            self._cv.notify_all()

    def snapshot(self) -> dict:
        with self._cv:
            now = time.monotonic()
            snapshot = self._state.snapshot(now, self._connected, self._modules.get("ota"))
            snapshot["modules"] = self._modules.copy()
            snapshot["network"] = {"ip": self._pair.ip, "mac": self._mac, "verified": self._connected}
            snapshot["job_transport"] = "cloud" if self._cloud_jobs else "lan"
            # Retry a lost initial push or a stalled status stream, not each API poll.
            if self._connected and not snapshot["online"] and now - self._last_refresh > 300:
                self._refresh()
            return snapshot

    def _require_idle(self):
        if time.monotonic() < self._motion_until:
            raise DeviceError("前一动作尚在保护期")
        snapshot = self.snapshot()
        if (
            not snapshot["online"]
            or snapshot["age_s"] > 10
            or snapshot.get("gcode_state") not in ("IDLE", "FINISH")
            or snapshot.get("nozzle_target_temper") != 0
            or snapshot.get("bed_target_temper") != 0
            or snapshot.get("print_error") != 0
            or snapshot.get("hms")
            or snapshot["light"] not in ("on", "off")
        ):
            raise DeviceError("Light change requires a fresh, idle printer with heaters off")
        return snapshot

    def start_plate(self, data):
        def check():
            if str(self._require_idle().get("nozzle_diameter")) != "0.4":
                raise DeviceError("喷嘴规格不符")
            return True

        with _exclusive(self._write_lock), _exclusive(self._card_lock):
            check()
            name = "dock-" + secrets.token_hex(8)
            media.upload_plate(self._pair, name + ".3mf", data, check)
            session = (
                self._cloud_jobs.session(self._pair.serial)
                if self._cloud_jobs
                else nullcontext(self._publish)
            )
            with session as publish, self._cv:
                check()
                if not publish(
                    "print",
                    "project_file",
                    _seq(),
                    param="Metadata/plate_1.gcode",
                    url=f"ftp:///cache/{name}.3mf",
                    subtask_name=name,
                    project_id="0",
                    profile_id="0",
                    task_id="0",
                    subtask_id="0",
                    bed_type="auto",
                    use_ams=False,
                    bed_levelling=True,
                    timelapse=False,
                    flow_cali=False,
                    vibration_cali=False,
                    layer_inspect=False,
                ):
                    raise DeviceError("发送未确认，勿重复操作")

                def started():
                    s = self.snapshot()
                    return (
                        s["online"]
                        and s.get("subtask_name") == name
                        and s.get("gcode_state") in ("PREPARE", "RUNNING")
                    )

                if not self._cv.wait_for(started, 15):
                    raise DeviceError("未确认启动，请核查打印机，勿重复操作")
                return name

    def job_control(self, action: str, job_ref: str) -> dict:
        transitions = {"pause": ("RUNNING", "PAUSE"), "resume": ("PAUSE", "RUNNING")}
        if action not in transitions or not job_ref:
            raise DeviceError("无效的打印操作或任务标识")
        source, target = transitions[action]

        def check():
            s = self.snapshot()
            if not s["online"] or s["age_s"] > 10 or s.get("job_ref") != job_ref:
                raise DeviceError("设备离线、状态过期或任务已更换")
            if s.get("gcode_state") != source or s.get("print_error") != 0 or s.get("hms"):
                raise DeviceError("任务状态已变化或存在报警，请先检查设备")

        check()
        session = (
            self._cloud_jobs.session(self._pair.serial)
            if self._cloud_jobs
            else nullcontext(self._publish)
        )
        with _exclusive(self._write_lock), session as publish, self._cv:
            check()
            state = self._state
            previous = state.full_at
            if time.monotonic() - previous > 4:
                if not self._refresh() or not self._cv.wait_for(
                    lambda: not self._connected or self._state is not state or state.full_at != previous,
                    self._TIMEOUT,
                ):
                    raise DeviceError("未获取新鲜的完整状态，指令未发出")
                check()
            seq = _seq()
            self._job_command, self._job_result = (action, seq), None
            try:
                if not publish("print", action, seq):
                    raise DeviceError("指令未送达")

                def changed():
                    return (
                        not self._connected
                        or self._state is not state
                        or state.data.get("gcode_state") != source
                        or self._job_result not in (None, "success")
                    )

                # Some firmware sends just the transition, others ACK before moving.
                if not self._cv.wait_for(changed, self._TIMEOUT):
                    self._refresh()
                    self._cv.wait_for(changed, self._TIMEOUT)
                s = self.snapshot()
                if self._job_result not in (None, "success"):
                    raise DeviceError("打印机拒绝该指令，请检查固件授权和任务状态")
                if not s["online"] or s.get("job_ref") != job_ref or s.get("gcode_state") != target:
                    raise DeviceError("没有确认同一任务进入目标状态，请刷新检查；未自动重试")
                return s
            finally:
                self._job_command = self._job_result = None

    def control(self, key, value):
        with _exclusive(self._write_lock):
            op = guard(self.snapshot(), key, value, self.model)
            session = (
                self._cloud_jobs.session(self._pair.serial)
                if self._cloud_jobs
                else nullcontext(self._publish)
            )
            with session as publish, self._cv:
                state = self._state
                prev = state.full_revision
                if (
                    not prev
                    or not self._refresh()
                    or not self._cv.wait_for(
                        lambda: (
                            state is not self._state
                            or state.full_revision != prev
                            or not self._connected
                        ),
                        self._TIMEOUT,
                    )
                    or state is not self._state
                    or not self._connected
                ):
                    raise DeviceError("未收到完整状态，未下发动作")
                now = self.snapshot()
                guard(now, key, value, self.model)
                before = op.reading(now)

                def receipt(result):
                    return {
                        "result": result,
                        "readback": {
                            "field": op.field or None,
                            "before": before,
                            "after": op.reading(state.data),
                            "transport": now["job_transport"],
                            "ack": None
                            if result == "unchanged" or self._job_result is None
                            else self._job_result == "success",
                        },
                    }

                if op.field not in ("homed", "tray_now") and op.matches(now, value):
                    return receipt("unchanged")
                if (
                    key not in ("cool", "nozzle_off", "bed_off")
                    and time.monotonic() < self._motion_until
                ):
                    raise DeviceError("前一动作尚在保护期，请等待并核对现场")
                command, args = op.payload(value)
                seq = _seq()
                self._job_command, self._job_result = (command, seq), None
                if op.group in ("耗材", "定位"):
                    self._motion_until = time.monotonic() + (
                        60 if key in ("home", "load", "unload", "ams") else 8
                    )
                try:
                    if not publish("print", command, seq, **args):
                        raise DeviceError("投递未确认，勿重复操作")

                    def observed():
                        return (
                            state.data.get("gcode_state") in ("IDLE", "FINISH")
                            and state.data.get("print_error") == 0
                            and not state.data.get("hms")
                            and op.reading(state.data) != before
                            and op.matches(state.data, value)
                        )

                    def done():
                        return (
                            state is not self._state
                            or not self._connected
                            or self._job_result not in (None, "success")
                            or observed()
                            or (not op.field and self._job_result == "success")
                        )

                    if not self._cv.wait_for(done, self._TIMEOUT) and op.field:
                        # Query status only; never retransmit the physical command.
                        self._refresh()
                        self._cv.wait_for(done, self._TIMEOUT)
                    if self._job_result not in (None, "success"):
                        raise DeviceError("固件拒绝动作，请检查授权")
                    if state is self._state and self._connected:
                        if observed():
                            return receipt("observed")
                        if self._job_result == "success":
                            return receipt("acknowledged")
                    raise DeviceError("未收到设备确认，请检查现场，勿重复操作")
                finally:
                    self._job_command = self._job_result = None

    def light(self, on: bool, *, cloud=False) -> dict:
        if not isinstance(on, bool):
            raise DeviceError("Expected a boolean light state")
        mode = "on" if on else "off"
        with _exclusive(self._write_lock):
            if cloud and not self._cloud_jobs:
                raise DeviceError("尚未配置云通道")
            session = (
                self._cloud_jobs.session(self._pair.serial) if cloud else nullcontext(self._publish)
            )
            with session as publish:
                return self._set_light(mode, publish, cloud)

    def _set_light(self, mode, publish, cloud):
        with self._cv:
            self._require_idle()
            state = self._state
            # Heartbeat-only deltas can mask stale job data. Confirm the idle
            # guard against a recent full snapshot before a physical action.
            if cloud or time.monotonic() - state.full_at > 4:
                previous = state.full_revision
                refreshed = self._refresh() and self._cv.wait_for(
                    lambda: (
                        not self._connected
                        or state is not self._state
                        or state.full_revision != previous
                        or state.data.get("gcode_state") not in ("IDLE", "FINISH")
                    ),
                    self._TIMEOUT,
                )
                if not refreshed or state is not self._state or state.full_revision == previous:
                    raise DeviceError("Could not confirm fresh idle state")
            current = self._require_idle()
            if current["light"] == mode:
                return current
            self._light_seq, self._ack = _seq(), None
            try:
                sent = publish(
                    "system",
                    "ledctrl",
                    self._light_seq,
                    led_node="chamber_light",
                    led_mode=mode,
                    led_on_time=500,
                    led_off_time=500,
                    loop_times=0,
                    interval_time=0,
                )
                done = sent and self._cv.wait_for(
                    lambda: (
                        not self._connected
                        or state is not self._state
                        or self._ack is False
                        or ((cloud or self._ack is True) and state.data.get("light") == mode)
                    ),
                    self._TIMEOUT,
                )
                if (
                    not done
                    or not self._connected
                    or state is not self._state
                    or self._ack is False
                    or state.data.get("light") != mode
                ):
                    raise DeviceError("Light change unconfirmed; check printer before retrying")
                return {
                    **self.snapshot(),
                    "readback": {
                        "before": current["light"],
                        "after": mode,
                        "ack": self._ack,
                        "via": "cloud" if cloud else "lan",
                    },
                }
            finally:
                self._light_seq = self._ack = None

    def live_frame(self, after):
        with self._cv:
            if not self.snapshot()["online"]:
                raise DeviceError("Printer offline")
            pair = self._pair
        return self._live.read(pair, after)

    def frame(self) -> bytes:
        with self._camera_lock:
            if not self.snapshot()["online"]:
                raise DeviceError("Printer offline")
            live = self._live.read(self._pair, live=False)
            if live:
                return live[2]
            if self._frame is None or time.monotonic() - self._frame_at > 0.7:
                self._frame = media.camera(self._pair)
                self._frame_at = time.monotonic()
            return self._frame

    def files(self, folder: str = "/") -> list[dict]:
        with _exclusive(self._card_lock):
            if not self.snapshot()["online"]:
                raise DeviceError("Printer offline")
            return media.files(self._pair, folder)

    def cache_file(self, name, size):
        def idle():
            s = self.snapshot()
            return s["online"] and s.get("gcode_state") in ("IDLE", "FINISH", "FAILED")

        with _exclusive(self._card_lock):
            if not idle():
                raise DeviceError("Printer busy")
            return media.cache_file(self._pair, name, size, idle)
