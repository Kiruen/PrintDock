import secrets
import time
from threading import Lock

from .devices.controls import catalog, guard
from .devices.transport import DeviceError


class Maintenance:
    def __init__(self, fleet):
        self.fleet = fleet
        self.lock = Lock()
        self.pending = {}

    def list(self, key):
        return catalog(self.fleet.get(key).model)

    def preview(self, key, action, value=None):
        state = self.fleet.state(key)
        op = guard(state, action, value, state["model"])
        ticket = secrets.token_urlsafe(24)
        label = op.label + (f" · {value} {op.unit}" if value is not None else "")
        with self.lock:
            self.pending[key] = (ticket, action, value, label, time.monotonic() + 30)
        return {"ticket": ticket, "label": label, "expires_in": 30, "group": op.group, "printer": key}

    def execute(self, key, ticket, onsite):
        with self.lock:
            entry = self.pending.get(key)
            if onsite is not True or not entry or entry[0] != ticket or time.monotonic() > entry[-1]:
                raise DeviceError("现场确认缺失、过期或已使用")
            _, action, value, label, _ = self.pending.pop(key)
        trace = secrets.token_hex(5)
        record = self.fleet.store.add_event
        start = time.monotonic()
        record(key, "maintenance_request", "info", f"{label} · #{trace}")
        try:
            receipt = self.fleet.get(key).port.control(action, value)
        except DeviceError as exc:
            record(key, "maintenance_unknown", "warning", f"{label} · #{trace} · {exc}")
            raise
        elapsed = round((time.monotonic() - start) * 1000)
        result = receipt["result"]
        status = {
            "unchanged": "当前已满足，未发送",
            "observed": "状态回读已确认",
            "acknowledged": "仅收到指令回执，请核对现场",
        }[result]
        data = receipt["readback"]
        if result == "observed":
            field = data["field"]
            title = {
                "cold": "目标温度（喷嘴、热床）",
                "homed": "归零标志 XYZ",
                "tray_now": "当前料槽",
                "nozzle_target_temper": "喷嘴目标值",
                "bed_target_temper": "热床目标值",
            }.get(field, "风扇档位（0–15）")
            status = f"{title}回读 {data['before']} → {data['after']}"
        record(
            key,
            "maintenance_result",
            "warning" if result == "acknowledged" else "info",
            f"{label} · #{trace} · {status} · {elapsed} ms",
        )
        return {
            "trace": trace,
            "elapsed_ms": elapsed,
            "label": label,
            **receipt,
            "message": status,
        }
