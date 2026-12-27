import hashlib
import logging
import time
from threading import Lock, Thread

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from ..application import Rejected
from . import cameras
from .archive import Archive
from .vision import GrowthWatch, Streak, Vision


class Policy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: StrictBool = True
    camera: str = "builtin"
    interval: int = Field(12, ge=5, le=300)
    threshold: float = Field(0.85, ge=0.5, le=0.999)
    frames: int = Field(3, ge=2, le=12)
    auto_pause: StrictBool = False
    layer_frames: StrictBool = True
    growth_layers: int = Field(10, ge=4, le=100)


class Monitor:
    def __init__(self, fleet):
        self.fleet = fleet
        self.archive = Archive(fleet.library.vault)
        self.vision = Vision()
        self.policies = {k: Policy() for k in fleet.printers}
        self.streak = {k: Streak() for k in fleet.printers}
        self.growth = {k: GrowthWatch() for k in fleet.printers}
        self.locks = {k: Lock() for k in fleet.printers}
        with self.archive.vault.db() as db:
            for row in db.execute("select * from policy"):
                self.policies[row["printer"]] = Policy.model_validate_json(row["settings"])
        self.threads = [Thread(target=self.loop, args=(k,), daemon=True) for k in fleet.printers]

    def configure(self, key, policy):
        if policy.camera != "builtin" and policy.camera not in cameras.sources(key):
            raise Rejected("相机未配置", 422)
        self.fleet.get(key)
        with self.locks[key], self.archive.vault.db() as db:
            db.execute("insert or replace into policy values(?,?)", (key, policy.model_dump_json()))
            self.policies[key] = policy
            self.streak[key] = Streak()
            self.growth[key] = GrowthWatch()
        self.archive.write(key, "policy", policy.model_dump())
        return policy

    def loop(self, key):
        prev = None
        last = 0
        prune = 0
        self.archive.write(key, "restart", {})
        while not self.fleet.stop_signal.wait(2):
            try:
                s = self.fleet.state(key)
                now = time.monotonic()
                if now - prune > 600:
                    self.archive.prune()
                    prune = now
                cfg = self.policies[key]
                if not cfg.enabled:
                    continue
                active = s.get("gcode_state") in ("RUNNING", "PAUSE")
                if not s["online"]:
                    if prev is not None and prev["online"]:
                        self.archive.write(key, "offline", {"state": s})
                    prev = s
                    continue
                terminal = prev and prev.get("gcode_state") in ("RUNNING", "PAUSE") and not active
                change = prev and any(
                    prev.get(k) != s.get(k) for k in ("print_error", "hms", "gcode_state")
                )
                layer = cfg.layer_frames and (not prev or s.get("layer_num") != prev.get("layer_num"))
                if terminal or (
                    active and (change or (layer and now - last >= 3) or now - last >= cfg.interval)
                ):
                    last = now
                    self.capture(key)
                prev = s
            except Exception as e:
                logging.error("Guard %s: %s", key, type(e).__name__)
                self.fleet.stop_signal.wait(10)

    def capture(self, key, manual=False):
        p = self.fleet.get(key)
        with self.locks[key]:
            cfg = self.policies[key]
            s = self.fleet.state(key)
            stamp = time.time()
            info = {"state": s, "start": stamp, "policy": cfg.model_dump()}
            try:
                info["camera"] = cfg.camera
                if cfg.camera == "builtin":
                    frame = p.port.frame()
                else:
                    frame, info["resolution"] = cameras.snapshot(cameras.sources(key)[cfg.camera])
            except Exception:
                self.streak[key] = Streak()
                self.growth[key] = GrowthWatch()
                self.archive.write(key, "camera_gap", info)
                if manual:
                    raise Rejected("未取得相机帧", 502) from None
                return None
            after = self.fleet.state(key)
            info.update(
                end=time.time(), layer_after=after.get("layer_num"), age_after=after.get("age_s")
            )
            try:
                result = self.vision.analyze(frame)
            except Exception as exc:
                result = {"detector": "error", "error": type(exc).__name__}
            same = (
                s.get("job_ref") == after.get("job_ref")
                and s.get("gcode_state") == after.get("gcode_state")
                and after["online"]
            )
            kind = "manual" if manual else "transition"
            grid = result.pop("_grid", None)
            if not manual and same:
                kind = self.streak[key].observe(s, result, hashlib.sha256(frame).digest(), stamp, cfg)
                growth = self.growth[key].observe(
                    s, result, grid, hashlib.sha256(frame).digest(), cfg.growth_layers
                )
                if growth and kind in ("normal", "unchanged"):
                    kind = growth
                if s.get("print_error") or s.get("hms"):
                    kind = "fault"
                if result.get("detector") == "error":
                    kind = "inference_error"
            info["vision"] = result
            record = self.archive.write(key, kind, info, frame)
            if kind in ("air_watch", "frozen"):
                label = (
                    "跨层画面变化过小，疑似空打，请核查出料"
                    if kind == "air_watch"
                    else "相机连续返回相同画面，检查视频源"
                )
                self.fleet.store.add_event(
                    key, kind, "warning", f"{label} · 第 {s.get('layer_num')} 层 · #{record}"
                )
            if kind == "alarm":
                alert = f"疑似炒面：首次异常层 {result['first_suspect']}，确认层 {s.get('layer_num')}，现场 #{record}"
                self.fleet.store.add_event(key, "spaghetti", "error", alert)
                if cfg.auto_pause and time.time() - stamp < 10 and not self.fleet.stop_signal.is_set():
                    try:
                        self.fleet.job_control(key, "pause", s["job_ref"])
                        outcome = "confirmed"
                    except Exception:
                        outcome = "unconfirmed"
                        self.fleet.store.add_event(
                            key,
                            "pause_unconfirmed",
                            "error",
                            f"自动暂停未确认，请立即人工检查 #{record}",
                        )
                    self.archive.write(
                        key,
                        "action",
                        {"state": self.fleet.state(key), "trigger": record, "pause": outcome},
                    )
            return {"id": record, "kind": kind, "vision": result}

    def timeline(self, key, limit=24, before=0, job=None, layer=None):
        self.fleet.get(key)
        return {
            "policy": self.policies[key].model_dump(),
            "model_configured": bool(self.vision.model),
            "cameras": ["builtin", *cameras.sources(key)],
            "records": self.archive.recent(key, limit, before, job, layer),
        }


def api(guard, access):
    r = APIRouter(prefix="/api/evidence", dependencies=[Depends(access.logged_in)])

    @r.get("/{key}")
    def recent(
        key: str, limit: int = 24, before: int = 0, job: int | None = None, layer: int | None = None
    ):
        return guard.timeline(key, limit, before, job, layer)

    @r.get("/{key}/{record}/image")
    def image(key: str, record: int):
        data = guard.archive.image(key, record)
        if not data:
            raise Rejected("图片不存在、已过保留期或校验失败", 404)
        return Response(data, media_type="image/jpeg")

    @r.put("/{key}/policy", dependencies=[Depends(access.admin)])
    def policy(key: str, policy: Policy):
        return guard.configure(key, policy)

    @r.post("/{key}/capture", dependencies=[Depends(access.admin)])
    def capture(key: str):
        return guard.capture(key, manual=True)

    return r
