"""Use real SQLAlchemy transactions with in-memory or per-test file SQLite."""

import json
import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.dialects import mysql
from sqlalchemy.schema import CreateTable

from printdock.insights import Insights
from printdock.insights.tables import checkpoints, events, metadata, samples


class Clock:
    def __init__(self):
        self.now = 1_730_000_000

    def __call__(self):
        return self.now

    def tick(self, seconds=5):
        self.now += seconds


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def store(clock):
    database = Insights("sqlite://", clock=clock)
    yield database
    database.close()


def live(mode="RUNNING", **data):
    return dict(online=True, gcode_state=mode, **data)


def test_stats_track_duration_instead_of_sample_count(store, clock):
    store.ingest("p", live("IDLE", bed_temper=22.3, wifi_signal="-55dBm"))
    clock.tick(15)
    store.ingest("p", live(nozzle_temper=204.2, wifi_signal="-65dBm"))
    clock.tick(20)
    store.ingest("p", live("PAUSE", bed_temper=33, nozzle_temper=190.2))
    clock.tick(5)
    store.ingest("p", live("FINISH"))
    clock.tick(35)
    store.ingest("p", {"online": False, "bed_temper": 255, "nozzle_temper": 400})
    assert store.stats("p") == {
        "hours": 24,
        "samples": 5,
        "online_minutes": 0.67,
        "printing_minutes": 0.33,
        "paused_minutes": 0.08,
        "utilization_pct": 50,
        "completed": 1,
        "failed": 0,
        "alerts": 1,
        "max_bed_temp": 33,
        "max_nozzle_temp": 204.2,
        "avg_wifi_dbm": -60,
    }


def test_no_data_is_not_zero_temperature(store):
    summary = store.stats("empty")
    assert summary["avg_wifi_dbm"] is None and summary["utilization_pct"] is None
    assert summary["max_bed_temp"] is None and summary["max_nozzle_temp"] is None
    assert not summary["completed"] and not summary["alerts"] and not summary["samples"]
    assert store.history("empty") == []


def test_same_second_idempotence_and_clock_rewind(store, clock):
    store.ingest("p", live())
    assert store.ingest("p", live("FINISH")) == []
    clock.tick(-300)
    assert store.ingest("p", live("FINISH")) == []
    clock.tick(310)
    assert store.ingest("p", live("FINISH"))[0]["kind"] == "completed"
    assert store.stats("p")["samples"] == 2
    assert store.stats("p")["completed"] == 1


@pytest.fixture
def restart_url(request):
    if os.getenv("PRINTDOCK_TEST_DISK") == "1":
        yield "sqlite:///" + (request.getfixturevalue("tmp_path") / "local.sqlite3").as_posix()
        return
    # Keep the DB alive while the store and its connection pool are replaced.
    name = f"file:{uuid4().hex}?mode=memory&cache=shared"
    keeper = sqlite3.connect(name, uri=True)
    try:
        yield f"sqlite:///{name}&uri=true"
    finally:
        keeper.close()


def test_monitor_resume_and_rule_persistence(restart_url, clock):
    url = restart_url
    first = Insights(url, clock=clock)
    try:
        first.set_rule("progress", threshold=81)
        first.set_rule("long_pause", threshold=1)
        first.set_rule("completed", False)
        assert not first.ingest("p", live(mc_percent=80))
        clock.tick()
        assert first.ingest("p", live(mc_percent=81))[0]["kind"] == "progress"
        for _ in range(3):
            clock.tick(15)
            first.ingest("p", live("PAUSE"))
    finally:
        first.close()
    second = Insights(url, clock=clock)
    try:
        for _ in range(2):
            clock.tick(15)
            result = second.ingest("p", live("PAUSE"))
        assert [e["kind"] for e in result] == ["long_pause"]
        clock.tick()
        result = second.ingest("p", live(mc_percent=82))
        assert [e["kind"] for e in result] == ["resumed"]
        clock.tick()
        assert second.ingest("p", live("FINISH")) == []
        assert second.stats("p")["completed"] == 1
        assert next(r for r in second.rules() if r["id"] == "progress")["threshold"] == 81
    finally:
        second.close()


def test_rules_are_partial_updates_and_returns_are_detached(store):
    store.set_rule("progress", enabled=False)
    first = store.set_rule("progress", threshold=72)
    assert not first["enabled"] and first["threshold"] == 72
    first["enabled"] = True
    second = next(r for r in store.rules() if r["id"] == "progress")
    assert not second["enabled"] and second["threshold"] == 72


@pytest.mark.parametrize(
    "args",
    [
        ("missing", True),
        ("started", None, 10),
        ("progress", "0"),
        ("progress", True, 0),
        ("progress", None, 100),
        ("progress", None, 0.5),
        ("started",),
    ],
)
def test_invalid_rule_updates_are_atomic(store, args):
    expected = store.rules()
    with pytest.raises(ValueError):
        store.set_rule(*args)
    assert store.rules() == expected


def test_disabled_fault_does_not_hide_failed_summary(store, clock):
    store.set_rule("failed", False)
    store.ingest("a1", live())
    clock.tick()
    assert store.ingest("a1", live("FAILED")) == []
    assert store.stats("a1")["failed"] == 1
    assert not store.events()


def test_event_cursor_and_filter(store):
    rows = [store.add_event(p, "action", "info", "done") for p in ["a", "b", "a", "a", "b"]]
    assert store.events(limit=3) == rows[-1:-4:-1]
    assert store.events("b") == [rows[4], rows[1]]
    assert store.events(after=rows[1]["id"], limit=2) == rows[2:4]
    assert store.events("b", after=rows[1]["id"]) == [rows[4]]
    assert store.events(after=rows[-1]["id"]) == []


@pytest.mark.parametrize(
    "args",
    [
        ("action", "debug", "ok"),
        ("", "warning", "text"),
        ("light", "info", ""),
        ("test", "warning", "a" * 513),
        ("a" * 65, "info", "ok"),
    ],
)
def test_invalid_event(store, args):
    with pytest.raises(ValueError):
        store.add_event("p", *args)
    assert store.events() == []


def test_bad_write_rolls_back_entire_poll(store, clock, monkeypatch):
    store.ingest("p", live())
    clock.tick()

    def fail(*args, **kwargs):
        raise RuntimeError("intentional test failure")

    with monkeypatch.context() as mp:
        mp.setattr(store, "_event", fail)
        with pytest.raises(RuntimeError):
            store.ingest("p", live("FINISH"))
    assert len(store.history("p")) == 1
    assert not store.stats("p")["online_minutes"]
    assert store.ingest("p", live("FINISH"))[0]["kind"] == "completed"


def test_subsampling_bounds_isolation_and_order(store, clock):
    start = clock.now
    for n in range(40):
        store.ingest("p", live(layer_num=n, wifi_signal="-50dBm"))
        store.ingest("other", live(layer_num=400))
        clock.tick()
    assert store.history("p", limit=1)[0]["layer_num"] == 39
    assert [r["ts"] for r in store.history("p", limit=2)] == [start, start + 195]
    for limit in (3, 4, 15, 30, 35, 39, 40, 41, 2000):
        rows = store.history("p", limit=limit)
        assert len(rows) == min(limit, 40)
        stamps = [r["ts"] for r in rows]
        assert stamps == sorted(set(stamps))
        assert rows[0]["layer_num"] == 0 and rows[-1]["layer_num"] == 39
        assert all(r["wifi_signal"] == "-50dBm" and r["layer_num"] < 400 for r in rows)


def test_duration_window_and_retention(store, clock):
    store.ingest("p", live("PAUSE"))
    first_id = store.events()[0]["id"]
    clock.tick(3601)
    assert not store.history("p", hours=1)
    assert store.stats("p", hours=1)["samples"] == 0
    clock.tick(31 * 86400)
    store.ingest("p", live())
    with store._read() as conn:
        assert len(conn.execute(select(samples)).all()) == 1
        assert len(conn.execute(select(events)).all()) == 1
    clock.tick(60 * 86400)
    store.ingest("p", live())
    assert store.events() == []
    new = store.add_event("p", "audit", "info", "ok")
    assert new["id"] > first_id


@pytest.mark.parametrize("value", [-1, 0, 720.5, True, "2", 2001, None])
def test_read_limits(store, value):
    with pytest.raises(ValueError):
        store.history("a1", limit=value)
    with pytest.raises(ValueError):
        store.stats("a1", hours=value)
    with pytest.raises(ValueError):
        store.events(limit=value)


@pytest.mark.parametrize("cursor", [-1, True, None, 1.5, 2**64])
def test_invalid_cursor(store, cursor):
    with pytest.raises(ValueError):
        store.events(after=cursor)


def test_sensor_history_and_memory_never_contain_opaque_payloads(store):
    marker = "not-for-storage"
    snapshot = live(
        subtask_name=marker,
        token=marker,
        url=marker,
        hms=[{"code": marker}],
        wifi_signal=marker,
        ams={"ams": [{"tray": [{"tray_type": marker}]}]},
    )
    store.ingest("p", snapshot)
    with store._read() as conn:
        memory = conn.scalar(select(checkpoints.c.memory))
    assert marker not in json.dumps([memory, store.history("p"), store.events()])


def test_multiple_threads_do_not_duplicate_samples_or_events(store):
    def work(index):
        store.ingest("x", live("PAUSE"))
        store.events()
        store.add_event("x", "audit", "info", str(index))

    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(work, range(24)))
    assert len(store.events()) == 25
    assert len(store.history("x")) == 1
    assert store.stats("x")["alerts"] == 1


def test_mysql_ddl_compiles_with_json_and_utf8_ready_types():
    statements = {
        t.name: str(CreateTable(t).compile(dialect=mysql.dialect())) for t in metadata.sorted_tables
    }
    assert "memory JSON" in statements["ld_checkpoints"]
    assert "AUTO_INCREMENT" in statements["ld_events"]
    assert "BIGINT" in statements["ld_samples"]
