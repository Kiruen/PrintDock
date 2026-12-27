"""Stateless Streamable HTTP; tools registered per role, not per session."""

from typing import Annotated

from mcp.server.fastmcp import FastMCP, Image
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import Field, StrictBool, StrictInt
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

    if fleet.library:

        @m.tool()
        def evidence_timeline(
            printer_id: str,
            limit: int = 6,
            before: int = 0,
            job: int | None = None,
            layer: int | None = None,
        ) -> dict:
            """Read retained state, frame hashes, capture bounds and detector scores."""
            return fleet.monitor.timeline(printer_id, limit, before, job, layer)

        @m.tool()
        def evidence_image(printer_id: str, record: int) -> Image:
            """Load a previously recorded private JPEG only when requested."""
            data = fleet.monitor.archive.image(printer_id, record)
            if not data:
                raise ValueError("No retained image")
            return Image(data=data, format="jpeg")

        @m.tool()
        def find_assets(query: str = "", limit: int = 10) -> dict:
            """Search source models, part names, original plates, sliced caches and past jobs. Name matches are not proof."""
            return {
                "assets": fleet.library.vault.search(query, limit),
                "jobs": fleet.library.vault.history(query, limit),
            }

        @m.tool()
        def inspect_asset(asset: str) -> dict:
            """List source parts and provenance before layout."""
            return fleet.library.vault.get(asset)

        if admin:

            @m.tool()
            def prepare_plate(asset: str, part: str, copies: int, printer: str, material: str) -> dict:
                """Build one printable plate from an exact part instance id. Never dispatches."""
                return fleet.library.plan(
                    asset=asset, part=part, copies=copies, printer=printer, material=material
                )

    @m.tool()
    def maintenance_controls(printer_id: str) -> list[dict]:
        """Model-specific actions. Listing is not proof of firmware permission."""
        return fleet.maintenance.list(printer_id)

    if admin:

        @m.tool()
        def preview_maintenance(printer_id: str, action: str, value: StrictInt | None = None) -> dict:
            """Prepare a 30 second single-use confirmation. Never moves or heats the machine."""
            return fleet.maintenance.preview(printer_id, action, value)

        @m.tool()
        def execute_maintenance(printer_id: str, ticket: str, onsite: StrictBool) -> dict:
            """Physical action. Requires explicit on-site user confirmation for this exact preview. Never retry."""
            return fleet.maintenance.execute(printer_id, ticket, onsite)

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
