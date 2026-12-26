import copy
import json

import pytest

from printdock.advisor import inspect_fleet


def printer(**values):
    state = dict(
        id="a1",
        model="A1",
        online=True,
        age_s=2,
        nozzle_diameter="0.4",
        gcode_state="IDLE",
        print_error=0,
        hms=[],
        bed_target_temper=0,
        nozzle_target_temper=0,
    )
    return {**state, **values}


def tray(i=0, color="FF0000FF", remain=20, material="PETG", weight="1000"):
    return dict(id=str(i), tray_type=material, tray_color=color, remain=remain, tray_weight=weight)


def ams(*items):
    return {"tray_now": "1", "ams": [{"id": "0", "tray": list(items)}]}


def test_fleet_chooses_idle_over_busy_even_matching_color():
    states = [
        printer(id="P1S", gcode_state="RUNNING", mc_remaining_time=12, ams=ams(tray())),
        printer(ams=ams(tray(0, "FF0100ff"), tray(1, "FFFF00ff"))),
    ]
    original = copy.deepcopy(states)
    result = inspect_fleet(states, "petg", "#FF0000", 150, 0.4)
    assert result["advisory_only"] is True
    assert result["recommended_id"] == "a1"
    chosen, busy = result["candidates"]
    assert chosen["spools"][0]["rgb_distance"] == 1
    assert chosen["spools"][0]["supply"] == "estimated_enough"
    assert chosen["spools"][1]["active"]
    assert busy["eta_minutes"] == 12
    assert states == original


def test_availability_and_material_precede_color():
    result = inspect_fleet(
        [printer(ams=ams(tray(remain=2), tray(1, material="PLA"), tray(2, "CF1122ff")))],
        "PETG",
        "FF0000",
        30,
    )
    choices = result["candidates"][0]["spools"]
    assert [c["slot"] for c in choices] == ["AMS 1/3", "AMS 1/1", "AMS 1/2"]
    assert choices[1]["estimated_g"] == 20
    assert choices[1]["supply"] == "insufficient"
    assert not choices[2]["material_match"]


def test_unknown_remain_on_external_spool_is_not_zero():
    state = printer(ams={"tray_now": "254"}, vt_tray=tray(remain=-1))
    result = inspect_fleet([state], grams=100)
    best = result["candidates"][0]
    spool = best["spools"][0]
    assert spool["slot"] == "外接卷" and spool["active"]
    assert spool["supply"] == "unknown" and spool["estimated_g"] is None
    assert best["notes"]


@pytest.mark.parametrize(
    "fields",
    [
        {"gcode_state": "PAUSE"},
        {"gcode_state": "RUNNING"},
        {"online": False},
        {"age_s": 11},
        {"nozzle_target_temper": 100},
        {"bed_target_temper": 75},
        {"print_error": 5},
        {"hms": [{}]},
        {"hms": None},
        {"nozzle_diameter": "0.6"},
    ],
)
def test_unavailable_devices_not_recommended(fields):
    result = inspect_fleet([printer(**fields)], nozzle_mm=0.4)
    assert not result["recommended_id"]
    assert result["candidates"][0]["issues"]


@pytest.mark.parametrize("item", [tray(remain=0), tray(remain=1), tray(material="PLA"), {}])
def test_insufficient_spool_or_material_mismatch(item):
    assert inspect_fleet([printer(vt_tray=item)], "PETG", grams=100)["recommended_id"] is None


@pytest.mark.parametrize(
    "args",
    [
        {"color": "red"},
        {"color": "00000000"},
        {"grams": 0},
        {"grams": float("inf")},
        {"nozzle_mm": 3},
        {"material": " "},
        {"material": "a" * 49},
    ],
)
def test_invalid_filters(args):
    with pytest.raises(ValueError):
        inspect_fleet([], **args)


def test_no_active_job_or_ams():
    assert inspect_fleet([])["recommended_id"] is None
    result = inspect_fleet([printer(gcode_state="FINISH", serial="private", ams=None)])
    assert result["candidates"][0]["eta_minutes"] == 0
    assert result["candidates"][0]["notes"]
    assert "private" not in json.dumps(result)
    assert inspect_fleet([printer()], "PETG")["recommended_id"] is None
