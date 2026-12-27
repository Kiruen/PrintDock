import json
import os
import re
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.gzip import GZipMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .application import Fleet, Printer, Rejected
from .devices import Device, DeviceError
from .http_api import routes
from .insights import Insights
from .mcp_api import McpEndpoint
from .security import Access


def create_app(fleet, access, hosts, resources, bridge=None, web=None):
    mcp = McpEndpoint(fleet, access)

    @asynccontextmanager
    async def lifespan(_):
        async with AsyncExitStack() as stack:
            for server in mcp.servers.values():
                await stack.enter_async_context(server.session_manager.run())
            fleet.start()
            try:
                yield
            finally:
                fleet.stop()

    app = FastAPI(title="PrintDock", lifespan=lifespan, redoc_url=None)
    app.add_middleware(GZipMiddleware, minimum_size=1400)

    @app.middleware("http")
    async def secure(request: Request, call_next):
        origin = request.headers.get("origin")
        if origin and origin != f"{request.url.scheme}://{request.headers['host']}":
            return JSONResponse({"detail": "只接受同源请求"}, 403)
        if (
            request.method not in ("GET", "HEAD")
            and request.headers.get("sec-fetch-site") == "cross-site"
        ):
            return JSONResponse({"detail": "只接受同源请求"}, 403)
        if request.url.path == "/mcp":
            request.scope["path"] = "/mcp/"
        r = await call_next(request)
        r.headers.setdefault("Cache-Control", "no-store")
        r.headers["X-Content-Type-Options"] = "nosniff"
        r.headers["X-Frame-Options"] = "DENY"
        r.headers["Referrer-Policy"] = "no-referrer"
        if request.url.path != "/docs":
            r.headers["Content-Security-Policy"] = (
                "default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'"
            )
        return r

    app.add_middleware(TrustedHostMiddleware, allowed_hosts=hosts)

    @app.exception_handler(Rejected)
    async def rejected(_, exc):
        return JSONResponse({"detail": str(exc)}, exc.status)

    @app.exception_handler(DeviceError)
    async def device_error(_, exc):
        return JSONResponse({"detail": str(exc)}, 502)

    @app.get("/healthz")
    def health():
        return {"ok": fleet.thread.is_alive()}

    app.include_router(routes(fleet, access, resources, bridge))
    if fleet.library:

        @app.get("/api/cloud/secure", dependencies=[Depends(access.logged_in)])
        def secure_cloud(printer: str = ""):
            host = next((h for h in hosts if re.fullmatch(r"[a-z0-9-]+\.[a-z0-9-]+\.ts\.net", h)), None)
            if not host:
                raise Rejected("未配置 Tailscale 域名，请联系管理员", 503)
            device = "/" + printer if printer in fleet.printers else ""
            return RedirectResponse(f"https://{host}/#cloud{device}", status_code=303)

        from .library.service import api

        app.include_router(api(fleet.library, access))
        from .monitoring.service import api as monitor_api

        app.include_router(monitor_api(fleet.monitor, access))
        from .cloud_link import Link
        from .cloud_link import routes as cloud_routes

        app.include_router(cloud_routes(Link(fleet.library.vault.path.parent, fleet.printers), access))
    app.mount("/mcp", mcp)
    if web:
        app.mount("/", StaticFiles(directory=web, html=True))
    return app


def main():
    conf = Path(os.environ.get("PRINTDOCK_CONFIG", "/etc/printdock/config.json"))
    cfg = json.loads(conf.read_text("utf-8"))
    from .bridge import Bridge
    from .devices.cloud_jobs import CloudJobs

    job_file = conf.parent / "cloud-jobs.json"
    cloud = json.loads(job_file.read_text("utf-8")) if job_file.exists() else {}
    if not isinstance(cloud, dict) or not set(cloud).issubset(cfg["printers"]):
        raise ValueError("Unknown cloud job printer")

    printers = {
        key: Printer(
            p["name"],
            p["model"],
            Device(
                p["model"],
                p["ip"],
                p["serial"],
                p["code"],
                str(conf.parent / "printer.cer"),
                cloud_jobs=CloudJobs(**cloud[key]) if key in cloud else None,
            ),
        )
        for key, p in cfg["printers"].items()
    }
    fleet = Fleet(printers, Insights(cfg["database"]))
    from threading import Thread

    from .devices.discovery import watch

    fleet.discovery = Thread(target=watch, args=(fleet,), daemon=True)
    if os.getenv("PRINTDOCK_DATA"):
        from .library.service import Library

        fleet.library = Library(fleet, os.environ["PRINTDOCK_DATA"])
        from .monitoring.service import Monitor

        fleet.monitor = Monitor(fleet)
    return create_app(
        fleet,
        Access(**cfg["keys"]),
        cfg["hosts"],
        conf.parent,
        Bridge(cfg["bridge"]) if cfg.get("bridge") else None,
        Path(__file__).resolve().parents[1] / "web" / "dist",
    )
