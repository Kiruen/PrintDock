"""Single application boundary shared by the web UI, REST clients and MCP."""

import logging
import time
from dataclasses import dataclass
from threading import Event, Thread
from typing import Protocol

from .advisor import inspect_fleet
from .devices import DeviceError
from .insights import Insights
from .maintenance import Maintenance


class Port(Protocol):
    def start(self): ...
    def stop(self): ...
    def snapshot(self) -> dict: ...
    def frame(self) -> bytes: ...
    def live_frame(self, after: int) -> tuple[int, float, bytes] | None: ...
    def files(self, folder: str) -> list: ...
    def light(self, on: bool, *, cloud: bool = False) -> dict: ...
    def control(self, key: str, value: int | None) -> dict: ...
    def job_control(self, action: str, job_ref: str) -> dict: ...


@dataclass
class Printer:
    name: str
    model: str
    port: Port


class Rejected(Exception):
    def __init__(self, message: str, status: int = 409):
        self.status = status
        super().__init__(message)


def idle(s: dict) -> bool:
    return bool(
        s.get("online")
        and s.get("age_s") is not None
        and s["age_s"] <= 10
        and s.get("gcode_state") in ("IDLE", "FINISH")
        and s.get("nozzle_target_temper") == s.get("bed_target_temper") == 0
        and s.get("print_error") == 0
        and not s.get("hms")
        and s.get("light") in ("on", "off")
    )


def summarize(s):
    prefix = f"{s['name']} ({s['model']})"
    if not s["online"]:
        return f"{prefix} 离线，暂无实时数据"
    lines = [
        f"{prefix} · {s.get('gcode_state', '?')} · {s.get('mc_percent', '?')}%",
        f"层数 {s.get('layer_num', '?')}/{s.get('total_layer_num', '?')}，剩余 {s.get('mc_remaining_time', '?')} 分钟",
    ]
    for label, key in (("喷嘴", "nozzle_temper"), ("热床", "bed_temper")):
        if isinstance(s.get(key), (int, float)):
            lines.append(f"{label} {s[key]:.1f} °C")
    if s.get("print_error") or s.get("hms"):
        lines.append(f"异常 {s.get('print_error', 0)}，HMS {len(s.get('hms', []))} 条")
    return " · ".join(lines)


class Fleet:
    def __init__(self, printers: dict[str, Printer], store: Insights):
        self.printers = printers
        self.store = store
        self.library = None
        self.monitor = None
        self.stop_signal = Event()
        self.thread = Thread(target=self._sample, daemon=True)
        self.last_sample = {}
        self.discovery = None
        self.maintenance = Maintenance(self)

    def start(self):
        for printer in self.printers.values():
            printer.port.start()
        self.thread.start()
        if self.discovery:
            self.discovery.start()
        if self.library:
            self.library.worker.start()
        if self.monitor:
            for thread in self.monitor.threads:
                thread.start()

    def _sample(self):
        while not self.stop_signal.wait(5):
            for key in self.printers:
                try:
                    snapshot = self.state(key)
                    self.store.ingest(key, snapshot)
                    self.last_sample[key] = time.monotonic()
                    if self.library:
                        self.library.vault.observe(key, snapshot)
                except Exception as exc:
                    logging.error("Sampler: %s %s", key, type(exc).__name__)

    def stop(self):
        self.stop_signal.set()
        if self.library:
            self.library.shutdown.set()
        self.thread.join(timeout=12)
        if self.discovery:
            self.discovery.join(timeout=8)
        for printer in self.printers.values():
            printer.port.stop()
        self.store.close()

    def get(self, key):
        if key not in self.printers:
            raise Rejected("未找到打印机", 404)
        return self.printers[key]

    def state(self, key):
        p = self.get(key)
        s = p.port.snapshot()
        return dict(s, id=key, name=p.name, model=p.model, can_control=idle(s))

    def states(self):
        return [self.state(k) for k in self.printers]

    def recommend(self, material=None, color=None, grams=None, nozzle_mm=None):
        try:
            return inspect_fleet(self.states(), material, color, grams, nozzle_mm)
        except ValueError as exc:
            raise Rejected("材料、色值、用量或喷嘴参数无效", 422) from exc

    def diagnostics(self):
        now = time.monotonic()
        return [
            {
                "id": s["id"],
                "online": s["online"],
                "age_s": s["age_s"],
                "last_sample_s": round(now - self.last_sample[s["id"]], 1)
                if s["id"] in self.last_sample
                else None,
                "modules": s.get("modules"),
                "hardware": s.get("hardware"),
                "wifi_signal": s.get("wifi_signal"),
                "hms": s.get("hms"),
                "print_error": s.get("print_error"),
            }
            for s in self.states()
        ]

    def job_control(self, key, action, job_ref):
        s = self.state(key)
        if not job_ref or s.get("job_ref") != job_ref or not s["online"]:
            raise Rejected("任务已变更，请刷新后核对任务")
        expected = {"pause": "RUNNING", "resume": "PAUSE"}.get(action)
        if not expected or s.get("gcode_state") != expected:
            raise Rejected("当前状态不允许该操作")
        label = "暂停" if action == "pause" else "继续"
        self.store.add_event(key, "job_request", "info", "请求" + label + "打印")
        try:
            result = self.get(key).port.job_control(action, job_ref)
        except DeviceError as exc:
            self.store.add_event(key, "job_unconfirmed", "warning", label + "未确认：" + str(exc))
            raise
        self.store.add_event(key, "job_confirmed", "info", "已确认" + label + "打印")
        return dict(result, id=key, model=s["model"], name=s["name"], can_control=False)

    def light(self, key, on, cloud=False):
        if not self.state(key)["can_control"]:
            raise Rejected("仅允许在在线、空闲、无告警且加热目标归零时操作")
        self.store.add_event(key, "light_request", "info", "请求开灯" if on else "请求关灯")
        try:
            port = self.get(key).port
            state = port.light(on, cloud=True) if cloud else port.light(on)
        except DeviceError:
            self.store.add_event(key, "light_unknown", "warning", "灯光变更未确认，请检查状态")
            raise
        detail = state.get("readback") if isinstance(state, dict) else None
        label = "灯已开" if on else "灯已关"
        if detail:
            label += f" · {detail['via']} · LAN 回读 {detail['before']} → {detail['after']}"
        self.store.add_event(key, "light", "info", label)
        return {**self.state(key), "readback": detail}

    def context(self, key):
        s = self.state(key)
        return {
            "summary": summarize(s),
            "printer": s,
            "events": self.store.events(key, limit=5),
            "stats": self.store.stats(key, hours=24),
        }

    def history(self, key, hours, limit):
        self.get(key)
        return self.store.history(key, hours, limit)

    def stats(self, key, hours):
        self.get(key)
        return self.store.stats(key, hours)

    def events(self, key, limit, after):
        if key is not None:
            self.get(key)
        return self.store.events(key, limit, after)
