"""Domain tests use a synthetic 5 s stream only; no printer or DB is touched."""

import pytest

from printdock.insights.monitor import Monitor
from printdock.insights.rules import DEFAULTS
from printdock.insights.signals import readings


class Stream:
    def __init__(self):
        self.memory = {}
        self.now = 0
        self.rules = DEFAULTS.copy()

    def send(self, mode="IDLE", *, seconds=0, **fields):
        state = readings({"online": True, "gcode_state": mode, "age_s": 0, **fields})
        result = []
        for _ in range(seconds // 5 + 1):
            monitor = Monitor(self.rules, self.memory, self.now)
            monitor.evaluate(state)
            result.extend(e["kind"] for e in monitor.events)
            self.now += 5
        return result


@pytest.fixture
def stream():
    return Stream()


def test_normal_session(stream):
    assert stream.send("IDLE") == []
    assert stream.send("PREPARE") == []
    assert stream.send("RUNNING", layer_num=1) == ["started"]
    assert stream.send("RUNNING", layer_num=2) == ["first_layer"]
    assert stream.send("RUNNING", mc_percent=50) == ["progress"]
    assert stream.send("RUNNING", mc_percent=50, seconds=25) == []
    assert stream.send("PAUSE", seconds=595) == ["paused"]
    assert stream.send("PAUSE", seconds=30) == ["long_pause"]
    assert stream.send("RUNNING", seconds=15) == ["resumed"]
    assert stream.send("RUNNING", mc_remaining_time=10) == ["eta"]
    assert stream.send("RUNNING", mc_remaining_time=11, mc_percent=52) == []
    assert stream.send("RUNNING", mc_remaining_time=9) == []
    assert stream.send("FINISH", bed_temper=65, bed_target_temper=0) == ["completed"]
    assert stream.send("FINISH", bed_temper=35, bed_target_temper=0) == ["cooled"]
    assert stream.send("IDLE", bed_temper=34, bed_target_temper=0) == []
    assert stream.send("RUNNING", mc_percent=51) == ["started", "progress"]
    assert stream.send("FAILED", seconds=5) == ["failed"]


@pytest.mark.parametrize("mode", ["FINISH", "IDLE", "FAILED"])
def test_old_task_does_not_trigger_completion_on_boot(stream, mode):
    assert not stream.send(mode, bed_temper=20, bed_target_temper=0, seconds=30)


def test_zero_eta_means_unavailable(stream):
    assert not stream.send("RUNNING", mc_remaining_time=0)


def test_heat_target_prevents_cooled(stream):
    stream.send("RUNNING")
    assert stream.send("FINISH", bed_temper=34, bed_target_temper=35) == ["completed"]
    assert stream.send("FINISH", bed_temper=34, bed_target_temper=0) == ["cooled"]


def test_stalled_resets_on_progress_or_layer_change(stream):
    stream.rules["stalled"] = DEFAULTS["stalled"].configure(threshold=5)
    assert not stream.send("RUNNING", layer_num=1, mc_percent=2, seconds=295)
    assert not stream.send("RUNNING", layer_num=1, mc_percent=3, seconds=295)
    assert stream.send("RUNNING", layer_num=2, mc_percent=3, seconds=310) == ["first_layer", "stalled"]


def test_stalled_ignores_warmup(stream):
    assert not stream.send("RUNNING", layer_num=0, mc_percent=2, seconds=1900)


@pytest.mark.parametrize("part", ["nozzle", "bed"])
def test_temperature_deviation_requires_stable_target(stream, part):
    def send(layer, actual, target, seconds=0):
        return stream.send(
            "RUNNING",
            layer_num=layer,
            seconds=seconds,
            **{part + "_temper": actual, part + "_target_temper": target},
        )

    assert not send(0, 20, 60, seconds=185)
    assert not send(1, 35, 60, seconds=175)
    assert not send(1, 35, 65, seconds=175)
    assert send(1, 35, 65, seconds=60) == [part + "_drift"]
    assert not send(1, 65, 65)
    assert send(1, 35, 65, seconds=180) == [part + "_drift"]
    assert not send(1, 50, 0, seconds=300)


def test_unavailable_sensors_and_present_tray(stream):
    def ams(remaining, material, humidity):
        return {
            "ams": [
                {"humidity": humidity, "tray": [{"id": "1", "tray_type": material, "remain": remaining}]}
            ]
        }

    assert not stream.send(ams=ams(-1, "PETG", "3"), seconds=65)
    assert not stream.send(ams=ams(0, "", "3"), seconds=65)
    assert not stream.send(ams=ams(10, "PLA", "4"), seconds=55)
    assert stream.send(ams=ams(5, "PLA", "5"), seconds=35) == ["humidity", "low_filament"]


def test_wettest_and_lowest_known_ams(stream):
    state = readings(
        {
            "online": True,
            "ams": {
                "ams": [
                    {"humidity": "2", "tray": [{"tray_type": "ABS", "remain": "7"}]},
                    {"humidity": "5", "tray": [{"tray_type": "ASA", "remain": -1}]},
                ]
            },
        }
    )
    assert state["min_remain"] == 7 and state["humidity_level"] == 5


def test_fault_dedup_and_change(stream):
    assert stream.send(print_error="32", hms=[{}], seconds=60) == ["fault", "hms"]
    assert stream.send(print_error=33, hms=[{}, {}]) == ["fault", "hms"]
    assert not stream.send(print_error=33, hms=[{}])
    assert not stream.send(print_error=0, hms=[])
    assert stream.send(print_error=33, hms=[{}]) == ["fault", "hms"]


def test_weak_wifi_requires_continuity(stream):
    assert not stream.send(wifi_signal="-80dBm", seconds=55)
    assert not stream.send(wifi_signal="-60dBm")
    assert not stream.send(wifi_signal="-75dBm", seconds=55)
    assert stream.send(wifi_signal="-75dBm", seconds=60) == ["weak_wifi"]


def test_short_disconnect_and_stale_snapshot(stream):
    stream.send("RUNNING", mc_percent=60)
    assert not stream.send(online=False, print_error=99, seconds=55)
    assert not stream.send("RUNNING", mc_percent=61)
    assert not stream.send(age_s=61, seconds=55)
    assert stream.send(age_s=100, seconds=60) == ["offline"]
    assert stream.send("RUNNING", mc_percent=63, seconds=60) == ["reconnected"]
    assert stream.send("FINISH") == ["completed"]


def test_poll_gap_does_not_satisfy_hold_timer(stream):
    assert not stream.send(online=False, seconds=55)
    stream.now += 30
    assert not stream.send(online=False)
    assert stream.send(online=False, seconds=55) == ["offline"]


def test_long_gap_does_not_infer_job_completion(stream):
    stream.send("RUNNING")
    stream.now += 601
    assert not stream.send("FINISH")


def test_long_disconnect_does_not_infer_job_completion(stream):
    stream.send("RUNNING")
    assert stream.send(online=False, seconds=605) == ["offline"]
    assert stream.send("FINISH") == ["reconnected"]


@pytest.mark.parametrize("bad", [float("inf"), float("nan"), "-inf", True, {}, [], "oops", 1e25])
def test_bad_firmware_values_are_missing(bad):
    data = readings(
        {
            "online": True,
            "mc_percent": bad,
            "bed_temper": bad,
            "wifi_signal": bad,
            "layer_num": bad,
            "hms": bad,
            "ams": {"ams": [None, {"tray": [bad]}]},
        }
    )
    for key in ("mc_percent", "bed_temper", "wifi_dbm", "layer_num", "min_remain"):
        assert data[key] is None


@pytest.mark.parametrize("key", DEFAULTS)
def test_rule_validation(key):
    rule = DEFAULTS[key]
    assert rule.configure(False).enabled is False
    assert DEFAULTS[key].enabled
    for bad in [False, "5", 0.5, -999, 10000]:
        with pytest.raises(ValueError):
            rule.configure(threshold=bad)
    if rule.threshold is not None:
        assert rule.configure(threshold=rule.min).threshold == rule.min
        assert rule.configure(threshold=rule.max).threshold == rule.max
    else:
        with pytest.raises(ValueError):
            rule.configure(threshold=1)
