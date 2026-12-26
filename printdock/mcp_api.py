"""Stateless Streamable HTTP; tools registered per role, not per session."""

from typing import Annotated

from mcp.server.fastmcp import FastMCP, Image
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import Field, StrictBool
from starlette.datastructures import Headers
from starlette.responses import JSONResponse

from .application import Fleet, summarize


def tools(fleet: Fleet, admin: bool):
    # Host and Origin are validated by the outer application for both transports.
    m = FastMCP(
        "PrintDock",
        stateless_http=True,
        json_response=True,
        streamable_http_path="/",
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )

    @m.tool()
    def fleet_status() -> list[dict]:
        """Latest cached telemetry for all machines. Verify online and age_s first."""
        return fleet.states()

    @m.tool()
    def recommend_printer(
        material: str | None = None,
        color: str | None = None,
        grams: float | None = None,
        nozzle_mm: float | None = None,
    ) -> dict:
        """Rank available printers and spools; provide preflight checks. Color as RRGGBB. Never starts a job."""
        return fleet.recommend(material, color, grams, nozzle_mm)

    @m.tool()
    def hardware_diagnostics() -> list[dict]:
        """Telemetry age, storage freshness, board versions, hardware flags, Wi-Fi and faults."""
        return fleet.diagnostics()

    @m.tool()
    def printer_status(printer_id: str) -> dict:
        """Get one printer's live status, including hardware flags."""
        return fleet.state(printer_id)

    @m.tool()
    def printer_context(printer_id: str) -> dict:
        """One round trip for live status, recent events, 24h utilization and summary."""
        return fleet.context(printer_id)

    @m.tool()
    def summarize_fleet() -> list[str]:
        """Compact Chinese progress, ETA, temperature and fault summary."""
        return [summarize(s) for s in fleet.states()]

    @m.tool()
    def printer_history(
        printer_id: str,
        hours: Annotated[int, Field(ge=1, le=720)] = 24,
        limit: Annotated[int, Field(ge=1, le=2000)] = 100,
    ) -> list[dict]:
        """Get historical samples, oldest first."""
        return fleet.history(printer_id, hours, limit)

    @m.tool()
    def printer_stats(printer_id: str, hours: Annotated[int, Field(ge=1, le=720)] = 24) -> dict:
        """Printing, pause and online duration, completions, faults and peaks."""
        return fleet.stats(printer_id, hours)

    @m.tool()
    def recent_events(
        printer_id: str | None = None,
        limit: Annotated[int, Field(ge=1, le=2000)] = 25,
        after: Annotated[int, Field(ge=0, lt=2**63)] = 0,
    ) -> list[dict]:
        """Event feed; set after to a previous event id for incremental consumption."""
        return fleet.events(printer_id, limit, after)

    @m.tool()
    def ams_inventory() -> list[dict]:
        """Spool material, color, slot and humidity. Negative remaining = unknown."""
        return [
            {"id": s["id"], "online": s["online"], "ams": s.get("ams"), "external": s.get("vt_tray")}
            for s in fleet.states()
        ]

    @m.tool()
    def printer_camera(printer_id: str) -> Image:
        """Read one private camera frame on explicit request; never archived."""
        return Image(data=fleet.get(printer_id).port.frame(), format="jpeg")

    @m.tool()
    def card_directory(printer_id: str, folder: str = "/") -> list[dict]:
        """Read-only SD card listing for an absolute path."""
        return fleet.get(printer_id).port.files(folder)

    @m.tool()
    def alert_rules() -> list[dict]:
        """List automation ids, alert conditions, units, limits and thresholds."""
        return fleet.store.rules()

    if admin:

        @m.tool()
        def pause_print(printer_id: str, job_ref: str) -> dict:
            """Pause the specified running task on explicit request. Read its current job_ref first."""
            return fleet.job_control(printer_id, "pause", job_ref)

        @m.tool()
        def resume_print(printer_id: str, job_ref: str) -> dict:
            """Continue a paused task on explicit request after checking for faults. Never starts a new job."""
            return fleet.job_control(printer_id, "resume", job_ref)

        @m.tool()
        def set_printer_light(printer_id: str, on: StrictBool) -> dict:
            """Set the lamp on an idle printer only; requires explicit user intent."""
            return fleet.light(printer_id, on)

        @m.tool()
        def set_alert_rule(rule_id: str, enabled: StrictBool, threshold: int | None = None) -> dict:
            """Enable/disable a notification or change its threshold."""
            return fleet.store.set_rule(rule_id, enabled, threshold)

    return m


class McpEndpoint:
    def __init__(self, fleet, access):
        self.access = access
        self.servers = {role: tools(fleet, role == "admin") for role in ("admin", "viewer")}
        self.apps = {k: v.streamable_http_app() for k, v in self.servers.items()}

    async def __call__(self, scope, receive, send):
        role = self.access.bearer(Headers(scope=scope).get("authorization", ""))
        app = self.apps.get(role)
        if not app:
            app = JSONResponse(
                {"detail": "Bearer token required"}, 401, headers={"WWW-Authenticate": "Bearer"}
            )
        await app(scope, receive, send)
