"""Allow-listed sensor readings. Keep task names, credentials and URLs out of storage."""

import math
from typing import Any


def number(raw: Any, low: float, high: float) -> float | None:
    if isinstance(raw, bool):
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError, OverflowError):
        return None
    return value if math.isfinite(value) and low <= value <= high else None


def integer(raw: Any, low: int, high: int) -> int | None:
    value = number(raw, low, high)
    return int(value) if value is not None and value.is_integer() else None


def ams_readings(raw: Any) -> tuple[int | None, int | None]:
    """Return wettest AMS level and the minimum known remaining percentage."""
    units = raw.get("ams") if isinstance(raw, dict) else None
    if not isinstance(units, list):
        return None, None
    levels, percentages = [], []
    for unit in units:
        if not isinstance(unit, dict):
            continue
        level = integer(unit.get("humidity"), 1, 5)
        if level is not None:
            levels.append(level)
        trays = unit.get("tray")
        if isinstance(trays, list):
            for tray in trays:
                if not isinstance(tray, dict) or not tray.get("tray_type"):
                    continue
                remain = integer(tray.get("remain"), 0, 100)
                if remain is not None:
                    percentages.append(remain)
    return max(levels, default=None), min(percentages, default=None)


STATES = {"IDLE", "PREPARE", "RUNNING", "PAUSE", "FINISH", "FAILED", "SLICING", "INIT"}


def readings(state: dict) -> dict:
    age = state.get("age_s")
    if state.get("online") is not True or (age is not None and number(age, 0, 60) is None):
        return {"online": False}

    wifi = str(state.get("wifi_signal", "")).lower().removesuffix("dbm")
    humidity, remaining = ams_readings(state.get("ams"))
    hms = state.get("hms")
    mode = str(state.get("gcode_state", "")).upper()
    return {
        "online": True,
        "gcode_state": mode if mode in STATES else None,
        "mc_percent": integer(state.get("mc_percent"), 0, 100),
        "mc_remaining_time": integer(state.get("mc_remaining_time"), 0, 1_000_000),
        "layer_num": integer(state.get("layer_num"), 0, 1_000_000),
        "total_layer_num": integer(state.get("total_layer_num"), 0, 1_000_000),
        "nozzle_temper": number(state.get("nozzle_temper"), -50, 550),
        "bed_temper": number(state.get("bed_temper"), -50, 250),
        "nozzle_target_temper": number(state.get("nozzle_target_temper"), 0, 550),
        "bed_target_temper": number(state.get("bed_target_temper"), 0, 250),
        "wifi_dbm": integer(wifi, -130, -1),
        "humidity_level": humidity,
        "min_remain": remaining,
        "print_error": integer(state.get("print_error"), 0, 0xFFFFFFFF),
        "hms_count": len(hms) if isinstance(hms, list) else None,
    }
