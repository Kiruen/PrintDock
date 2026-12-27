import csv
from io import StringIO
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

from .application import Fleet, Rejected, summarize
from .security import COOKIE, Access

Hours = Annotated[int, Query(ge=1, le=720)]
Limit = Annotated[int, Query(ge=1, le=2000)]


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Login(Body):
    token: str = Field(max_length=256)


class Light(Body):
    on: StrictBool
    cloud: StrictBool = False


class Preview(Body):
    action: str = Field(max_length=32)
    value: StrictInt | None = None


class Execute(Body):
    ticket: str = Field(max_length=64)
    onsite: StrictBool


class JobCommand(Body):
    action: Literal["pause", "resume"]
    job_ref: str = Field(pattern="^[0-9a-f]{32}$")


class Rule(Body):
    enabled: StrictBool | None = None
    threshold: StrictInt | None = None


def export(rows, name):
    buf = StringIO()
    if rows:
        writer = csv.DictWriter(buf, fieldnames=list(rows[0]))
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    k: "'" + v
                    if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@"))
                    else v
                    for k, v in row.items()
                }
            )
    return Response(
        buf.getvalue().encode("utf-8-sig"),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{name}.csv"'},
    )


def routes(fleet: Fleet, access: Access, resources, bridge):
    root = APIRouter(prefix="/api")
    api = APIRouter(dependencies=[Depends(access.logged_in)])
    write = [Depends(access.admin)]

    @root.get("/session")
    def session(request: Request):
        role = access.role(request)
        return {"authenticated": bool(role), "role": role}

    @root.post("/session")
    def login(login: Login, request: Request, response: Response):
        role = access.login(login.token)
        if not role:
            raise HTTPException(401, "访问密钥无效")
        access.revoke(request.cookies.get(COOKIE))
        response.set_cookie(
            COOKIE,
            access.create(role),
            httponly=True,
            samesite="strict",
            secure=request.url.scheme == "https",
            max_age=604800,
        )
        return {"authenticated": True, "role": role}

    @root.delete("/session", status_code=204)
    def logout(request: Request, response: Response):
        access.revoke(request.cookies.get(COOKIE))
        response.delete_cookie(COOKIE)

    @api.get("/printers")
    def printers():
        return fleet.states()

    @api.get("/recommend")
    def recommend(
        material: str | None = None,
        color: str | None = None,
        grams: float | None = None,
        nozzle_mm: float | None = None,
    ):
        """Advisory only. Accepts RRGGBB or RRGGBBAA; grams and nozzle diameter in mm."""
        return fleet.recommend(material, color, grams, nozzle_mm)

    @api.get("/diagnostics")
    def diagnostics():
        return fleet.diagnostics()

    @api.get("/printers/{key}")
    def printer(key: str):
        return fleet.state(key)

    @api.get("/printers/{key}/context")
    def context(key: str):
        return fleet.context(key)

    @api.get("/printers/{key}/summary")
    def summary(key: str):
        return {"text": summarize(fleet.state(key))}

    @api.get("/printers/{key}/image")
    def image(key: str):
        fleet.get(key)
        path = resources / f"{key}.png"
        if not path.is_file():
            raise HTTPException(404, "未安装机型图片")
        return FileResponse(path, headers={"Cache-Control": "private, max-age=86400"})

    @api.get("/printers/{key}/camera")
    def camera(key: str, live: bool = False, after: int = 0):
        port = fleet.get(key).port
        if live:
            frame = port.live_frame(after)
            if frame is None:
                return Response(status_code=204, headers={"Cache-Control": "no-store"})
            stamp, _, jpeg = frame
            return Response(
                jpeg,
                media_type="image/jpeg",
                headers={"X-Frame-Time": str(stamp), "Cache-Control": "no-store"},
            )
        return Response(port.frame(), media_type="image/jpeg")

    @api.get("/printers/{key}/files")
    def files(key: str, folder: Annotated[str, Query(max_length=240)] = "/"):
        return fleet.get(key).port.files(folder)

    @api.post("/printers/{key}/job", dependencies=write)
    def job(key: str, body: JobCommand):
        return fleet.job_control(key, body.action, body.job_ref)

    @api.post("/printers/{key}/light", dependencies=write)
    def light(key: str, body: Light):
        return fleet.light(key, body.on, body.cloud)

    @api.get("/printers/{key}/controls")
    def controls(key: str):
        return fleet.maintenance.list(key)

    @api.post("/printers/{key}/controls/preview", dependencies=write)
    def preview(key: str, body: Preview):
        return fleet.maintenance.preview(key, body.action, body.value)

    @api.post("/printers/{key}/controls/execute", dependencies=write)
    def execute(key: str, body: Execute):
        return fleet.maintenance.execute(key, body.ticket, body.onsite)

    @api.get("/printers/{key}/history")
    def history(key: str, hours: Hours = 24, limit: Limit = 300):
        return fleet.history(key, hours, limit)

    @api.get("/printers/{key}/history.csv")
    def history_csv(key: str, hours: Hours = 24, limit: Limit = 2000):
        return export(fleet.history(key, hours, limit), key + "-history")

    @api.get("/printers/{key}/stats")
    def stats(key: str, hours: Hours = 24):
        return fleet.stats(key, hours)

    @api.get("/events")
    def events(
        printer_id: str | None = None,
        limit: Limit = 100,
        after: Annotated[int, Query(ge=0, lt=2**63)] = 0,
    ):
        return fleet.events(printer_id, limit, after)

    @api.get("/events.csv")
    def events_csv(printer_id: str | None = None, limit: Limit = 2000):
        return export(fleet.events(printer_id, limit, 0), "events")

    @api.get("/rules")
    def rules():
        return fleet.store.rules()

    @api.patch("/rules/{key}", dependencies=write)
    def rule(key: str, body: Rule):
        if body.enabled is None and body.threshold is None:
            raise Rejected("未指定配置", 422)
        try:
            return fleet.store.set_rule(key, body.enabled, body.threshold)
        except ValueError as e:
            raise Rejected("规则不存在或设置超出范围", 422) from e

    @api.post("/bridge/{key}", dependencies=write)
    def archive(key: str):
        if not bridge:
            raise Rejected("未配置 Bridge 桌面端", 503)
        return bridge.archive(key, summarize(fleet.state(key)))

    root.include_router(api)
    return root
