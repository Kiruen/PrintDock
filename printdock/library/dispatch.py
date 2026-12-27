import hashlib
import secrets
import time
from threading import Lock

from pydantic import BaseModel, StrictBool

from ..application import DeviceError, Rejected, idle
from .slicer import verify


class Confirmation(BaseModel):
    ticket: str
    bed_clear: StrictBool
    spool_ready: StrictBool


class Dispatch:
    def __init__(self, library):
        self.lib = library
        self.pending = {}
        self.lock = Lock()

    def check(self, key):
        asset = self.lib.vault.get(key)
        recipe = asset["recipe"]
        if asset["origin"] != "slicer" or not recipe:
            raise Rejected("仅允许工作台生成的单盘切片")
        printer = recipe["printer_id"]
        state = self.lib.fleet.state(printer)
        if not idle(state) or state["model"] != recipe["model"]:
            raise Rejected("设备未就绪或机型不符")
        if str(state.get("nozzle_diameter")) != "0.4":
            raise Rejected("未确认 0.4 mm 喷嘴")
        if (
            state.get("hardware", {}).get("authorization_enabled")
            and state.get("job_transport") != "cloud"
        ):
            raise Rejected("设备要求授权，请先绑定拓竹云")
        return printer, recipe

    def preview(self, key):
        printer, recipe = self.check(key)
        token = secrets.token_urlsafe()
        with self.lock:
            self.pending[printer] = (key, token, time.monotonic() + 60)
        return {"ticket": token, "recipe": recipe}

    def start(self, key, req):
        printer, recipe = self.check(key)
        with self.lock:
            k, ticket, expiry = self.pending.get(printer, (None, None, 0))
            if (
                not req.spool_ready
                or not req.bed_clear
                or key != k
                or ticket != req.ticket
                or time.monotonic() > expiry
            ):
                raise Rejected("请重新确认空盘和外置耗材")
            del self.pending[printer]
        data = (self.lib.vault.path / key).read_bytes()
        try:
            if hashlib.sha256(data).hexdigest() != key:
                raise ValueError
            verify(data, recipe.get("objects", recipe["copies"]))
        except Exception as exc:
            raise Rejected("切片校验失败") from exc
        fleet = self.lib.fleet
        fleet.store.add_event(printer, "dispatch", "info", f"请求启动 {key}")
        try:
            name = fleet.get(printer).port.start_plate(data)
        except DeviceError as exc:
            fleet.store.add_event(printer, "dispatch", "error", f"未确认 {key} · {exc}")
            raise Rejected(str(exc)) from exc
        fleet.store.add_event(printer, "dispatch", "info", f"设备已进入任务 {name} · {key}")
        return {"task": name}
