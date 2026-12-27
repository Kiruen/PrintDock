import logging
import time
from pathlib import Path
from threading import Event, Lock, Thread
from urllib.parse import quote

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, StrictInt
from starlette.concurrency import run_in_threadpool

from ..application import Rejected
from . import previews
from .dispatch import Confirmation, Dispatch
from .layout import Layout
from .models import MAX_BYTES
from .slicer import prepare
from .vault import Vault


class Plan(BaseModel):
    asset: str
    part: str
    printer: str
    material: str
    copies: StrictInt = Field(ge=1, le=12)
    layout: Layout | None = None


class Library:
    def __init__(self, fleet, root):
        self.fleet = fleet
        self.vault = Vault(Path(root) / "assets")
        self.lock = Lock()
        self.dispatch = Dispatch(self)
        self.shutdown = Event()
        self.sync = {key: {"status": "waiting"} for key in fleet.printers}
        self.worker = Thread(target=self.run, daemon=True)

    def run(self):
        while not self.shutdown.wait(8):
            for key, p in self.fleet.printers.items():
                if self.shutdown.is_set():
                    return
                state = p.port.snapshot()
                if not state.get("online") or state.get("gcode_state") not in (
                    "IDLE",
                    "FINISH",
                    "FAILED",
                ):
                    continue
                try:
                    self.collect(key, p.port, state.get("subtask_name", ""))
                except Exception as exc:
                    self.sync[key] = {"ts": int(time.time()), "status": "unavailable"}
                    logging.warning("Library sync %s: %s", key, type(exc).__name__)
            if self.shutdown.wait(82):
                return

    def collect(self, key, port, preferred):
        rows = port.files("/cache")
        valid = [
            r
            for r in rows
            if not r["directory"]
            and r["name"].lower().endswith((".gcode", ".3mf", ".stl"))
            and 0 < (r["size"] or 0) <= MAX_BYTES
        ]
        valid.sort(key=lambda r: not (preferred and r["name"].startswith(preferred)))
        copied = failed = 0
        for row in valid:
            src = json_source(key, row)
            if self.vault.has(src):
                continue
            if self.shutdown.is_set() or copied + failed >= 5:
                break
            try:
                data = port.cache_file(row["name"], row["size"])
                self.vault.ingest(row["name"], data, key, src)
                copied += 1
            except Exception:
                failed += 1
        self.sync[key] = {
            "ts": int(time.time()),
            "status": "partial" if failed else "ok",
            "found": len(valid),
            "new": copied,
            "failed": failed,
        }

    def plan(self, **args):
        req = Plan(**args)
        p = self.fleet.get(req.printer)
        if not self.lock.acquire(False):
            raise Rejected("切片机正在工作")
        try:
            item = prepare(
                self.vault,
                req.asset,
                req.part,
                req.copies,
                req.printer,
                p.model,
                req.material,
                req.layout,
            )
            return {
                "asset": item["id"],
                "name": item["name"],
                "recipe": item["recipe"],
                "download": "/api/library/files/" + item["id"],
                "printed": False,
            }
        finally:
            self.lock.release()


def json_source(key, row):
    return f"{key}:{row['modified']}:{row['size']}:{row['name']}"


def api(lib, access):
    r = APIRouter(prefix="/api/library", dependencies=[Depends(access.logged_in)])
    admin = [Depends(access.admin)]

    @r.get("/search")
    def search(q: str = "", limit: int = 30, catalog: bool = False):
        return {
            "assets": lib.vault.catalog() if catalog else lib.vault.search(q, limit),
            "jobs": lib.vault.history(q, limit),
            "sync": lib.sync.copy(),
        }

    @r.get("/assets/{key}/preview")
    def image(key: str, plate: int = 0):
        a = lib.vault.get(key)
        try:
            image = previews.render(
                lib.vault.path / key, a["name"], a["parts"][0]["id"] if a["parts"] else "0", plate
            )
        except Exception as exc:
            raise Rejected("该资产暂无可用预览", 404) from exc
        return Response(
            image, media_type="image/webp", headers={"Cache-Control": "private, max-age=3600"}
        )

    @r.get("/assets/{key}")
    def get(key: str):
        return lib.vault.get(key)

    @r.get("/files/{key}", dependencies=admin)
    def download(key: str):
        item = lib.vault.get(key)
        return FileResponse(
            lib.vault.path / key,
            media_type="application/octet-stream",
            headers={
                "Content-Disposition": "attachment; filename*=UTF-8''" + quote(item["name"], safe="")
            },
        )

    @r.post("/import", dependencies=admin)
    async def upload(name: str, request: Request):
        data = bytearray()
        async for chunk in request.stream():
            if len(data) + len(chunk) > MAX_BYTES:
                raise Rejected("文件太大", 413)
            data.extend(chunk)
        item = await run_in_threadpool(lib.vault.ingest, name, bytes(data))
        return {
            "id": item["id"],
            "name": item["name"],
            "parts": len(item["parts"]),
            "kind": item["kind"],
        }

    @r.patch("/assets/{key}", dependencies=admin)
    def alias(key: str, alias: str):
        return lib.vault.alias(key, alias)

    @r.post("/plates", dependencies=admin)
    def plate(req: Plan):
        return lib.plan(**req.model_dump())

    @r.post("/assets/{key}/preflight", dependencies=admin)
    def preflight(key: str):
        return lib.dispatch.preview(key)

    @r.post("/assets/{key}/start", dependencies=admin)
    def start(key: str, req: Confirmation):
        return lib.dispatch.start(key, req)

    return r
