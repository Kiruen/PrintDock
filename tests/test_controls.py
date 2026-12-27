from unittest.mock import Mock

import pytest

from printdock.devices.controls import ACTIONS, catalog, guard
from printdock.devices.transport import DeviceError
from printdock.maintenance import Maintenance


def state(**extra):
    return {
        **dict(
            online=True,
            model="P1S",
            gcode_state="IDLE",
            print_error=0,
            bed_target_temper=0,
            nozzle_target_temper=0,
            hardware={f"homed_{a}": True for a in "xyz"},
        ),
        **extra,
    }


@pytest.mark.parametrize("key", ACTIONS)
def test_catalog(key):
    op = ACTIONS[key]
    assert len(catalog("P1S")) == 25 and len(catalog("A1")) == 21
    for v in op.limits or [None]:
        command, args = op.payload(v)
        if command == "gcode_line":
            assert args["param"].endswith("\n")
        else:
            assert command == "ams_change_filament" and args["target"] in (0, 15, 254, 255)
    for invalid in [True, "G28", -1, 999]:
        with pytest.raises(DeviceError):
            op.payload(invalid)


@pytest.mark.parametrize(
    "args",
    [
        {"online": False},
        {"gcode_state": "RUNNING"},
        {"gcode_state": "PAUSE"},
        {"hms": [1]},
        {"hardware": {}},
        {"hardware": {"authorization_enabled": True}},
        {"ams_status": 16},
        {"queue_number": 1},
        {"bed_target_temper": 60},
    ],
)
def test_busy(args):
    with pytest.raises(DeviceError):
        guard(state(**args), "center", None, "P1S")


def test_extruder():
    for k in ["feed", "retract"]:
        with pytest.raises(DeviceError):
            guard(state(), k, 2, "A1")
        assert guard(state(nozzle_temper=201, nozzle_target_temper=200), k, 2, "A1")
    with pytest.raises(DeviceError):
        guard(state(), "ams", 1, "P1S")
    with pytest.raises(DeviceError):
        guard(state(), "aux", 50, "A1")
    with pytest.raises(DeviceError):
        guard(state(), "gcode_line", None, "P1S")
    assert ACTIONS["cool"].matches(state(), None)
    assert ACTIONS["part"].matches(state(cooling_fan_speed="15"), 100)


def test_readback_limits():
    assert not ACTIONS["part"].matches(state(cooling_fan_speed="0"), 6)
    assert not ACTIONS["part"].matches(state(cooling_fan_speed="16"), 100)
    assert ACTIONS["home"].matches(state(), None)
    assert not ACTIONS["home"].matches(state(hardware={"homed_x": True}), None)
    assert not ACTIONS["center"].matches(state(), None)
    assert not ACTIONS["ams"].matches(state(ams={"tray_now": "3"}, ams_status=1), 3)
    assert ACTIONS["ams"].matches(state(ams={"tray_now": "3"}, ams_status=0), 3)
    assert not ACTIONS["nozzle"].matches(state(nozzle_temper=210), 210)


@pytest.mark.parametrize("case", ["ok", "expired", "unconfirmed", "fail"])
def test_single_use(monkeypatch, case):
    f = Mock()
    f.state.return_value = state()
    port = f.get.return_value.port
    port.control.return_value = {
        "result": "observed",
        "readback": {"field": "nozzle_target_temper", "before": 0, "after": 200},
    }
    m = Maintenance(f)
    ticket = m.preview("p", "nozzle", 200)["ticket"]
    if case == "expired":
        monkeypatch.setattr("printdock.maintenance.time.monotonic", lambda: float("inf"))
    if case == "fail":
        port.control.side_effect = DeviceError("error")
    if case == "ok":
        assert m.execute("p", ticket, True)["result"] == "observed"
    with pytest.raises(DeviceError):
        m.execute("p", ticket, case != "unconfirmed")
    assert port.control.call_count == int(case in ("ok", "fail"))
