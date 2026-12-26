"""Transactional write side and small public façade for API and MCP clients."""

import time
from contextlib import contextmanager, nullcontext
from threading import RLock

from sqlalchemy import create_engine, select
from sqlalchemy.engine import make_url
from sqlalchemy.pool import StaticPool

from . import queries
from .monitor import MAX_GAP, Monitor
from .rules import DEFAULTS
from .signals import readings
from .tables import checkpoints, events, metadata, overrides, samples


class Insights:
    def __init__(self, url: str, *, clock=time.time):
        options = {"pool_pre_ping": True, "hide_parameters": True}
        sqlite = make_url(url).get_backend_name() == "sqlite"
        if sqlite:
            options.update(poolclass=StaticPool, connect_args={"check_same_thread": False})
        self._engine = create_engine(url, **options)
        self._lock = RLock()
        self._read_lock = self._lock if sqlite else nullcontext()
        self._clock = clock
        self._cleanup_at = 0
        metadata.create_all(self._engine)

    def close(self):
        self._engine.dispose()

    @contextmanager
    def _read(self):
        with self._read_lock, self._engine.connect() as conn:
            yield conn

    @staticmethod
    def _load_rules(conn):
        result = DEFAULTS.copy()
        for row in conn.execute(select(overrides)).mappings():
            key = row["id"]
            if key in result:
                result[key] = result[key].configure(row["enabled"], row["threshold"])
        return result

    def rules(self) -> list[dict]:
        with self._read() as conn:
            return [item.public() for item in self._load_rules(conn).values()]

    def set_rule(self, rule_id: str, enabled: bool | None = None, threshold: int | None = None) -> dict:
        if rule_id not in DEFAULTS or enabled is threshold is None:
            raise ValueError("unknown rule or empty change")
        with self._lock, self._engine.begin() as conn:
            rule = self._load_rules(conn)[rule_id].configure(enabled, threshold)
            conn.execute(overrides.delete().where(overrides.c.id == rule_id))
            conn.execute(
                overrides.insert().values(
                    id=rule_id,
                    enabled=rule.enabled,
                    threshold=rule.threshold,
                )
            )
            return rule.public()

    @staticmethod
    def _event(conn, printer_id, ts, kind, level, message):
        if (
            level not in ("info", "warning", "error")
            or not kind
            or len(kind) > 64
            or not message
            or len(message) > 512
        ):
            raise ValueError("invalid event")
        data = dict(printer_id=printer_id, ts=ts, kind=kind, level=level, message=message)
        inserted = conn.execute(events.insert().values(**data))
        return {"id": inserted.inserted_primary_key[0], **data}

    def add_event(self, printer_id: str, kind: str, level: str, message: str) -> dict:
        with self._lock, self._engine.begin() as conn:
            return self._event(conn, printer_id, int(self._clock()), kind, level, message)

    def ingest(self, printer_id: str, state: dict) -> list[dict]:
        """Commit samples, transition memory and events atomically; one writer per app."""
        with self._lock, self._engine.begin() as conn:
            now = int(self._clock())
            key = checkpoints.c.printer_id == printer_id
            memory = conn.scalar(select(checkpoints.c.memory).where(key).with_for_update()) or {}
            last = memory.get("last")
            if last is not None and last >= now:
                return []
            reading = readings(state)
            monitor = Monitor(self._load_rules(conn), memory, now)
            monitor.evaluate(reading)
            if last is None:
                conn.execute(checkpoints.insert().values(printer_id=printer_id, memory=memory))
            else:
                conn.execute(checkpoints.update().where(key).values(memory=memory))
                if now - last <= MAX_GAP:
                    conn.execute(
                        samples.update()
                        .where(
                            samples.c.printer_id == printer_id,
                            samples.c.ts == last,
                        )
                        .values(duration=now - last)
                    )
            conn.execute(
                samples.insert().values(
                    printer_id=printer_id,
                    ts=now,
                    duration=0,
                    outcome=monitor.outcome,
                    **reading,
                )
            )
            result = [self._event(conn, printer_id, now, **e) for e in monitor.events]
            if now >= self._cleanup_at:
                conn.execute(samples.delete().where(samples.c.ts < now - 30 * 86400))
                conn.execute(events.delete().where(events.c.ts < now - 90 * 86400))
                self._cleanup_at = now + 3600
            return result

    def events(self, printer_id=None, limit=100, after=0) -> list[dict]:
        queries.bounds(limit, 2000, "limit")
        if type(after) is not int or not 0 <= after < 2**63:
            raise ValueError("invalid cursor")
        query = select(events)
        if printer_id is not None:
            query = query.where(events.c.printer_id == printer_id)
        if after:
            query = query.where(events.c.id > after).order_by(events.c.id)
        else:
            query = query.order_by(events.c.id.desc())
        with self._read() as conn:
            return [dict(row) for row in conn.execute(query.limit(limit)).mappings()]

    def history(self, printer_id: str, hours=24, limit=300) -> list[dict]:
        queries.bounds(hours, 720, "hours")
        now = int(self._clock())
        with self._read() as conn:
            return queries.history(conn, printer_id, now - 3600 * hours, now, limit)

    def stats(self, printer_id: str, hours=24) -> dict:
        queries.bounds(hours, 720, "hours")
        with self._read() as conn:
            return queries.stats(conn, printer_id, hours, int(self._clock()))
