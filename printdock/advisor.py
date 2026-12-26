"""Read-only job planning. No I/O, clocks, control permissions or job dispatch."""

import re
from dataclasses import dataclass
from math import dist, isclose

from .insights.signals import integer, number


def _color(value):
    if not isinstance(value, str):
        return None
    raw = value.strip().removeprefix("#").upper()
    if re.fullmatch(r"[0-9A-F]{6}(?:[0-9A-F]{2})?", raw) and raw[6:] != "00":
        return "#" + raw[:6]
    return None


def _positive(value, maximum):
    if value is None:
        return None
    value = number(value, 0, maximum)
    if not value:
        raise ValueError("数值必须为范围内的正数")
    return value


@dataclass(frozen=True)
class Request:
    material: str | None
    color: str | None
    grams: float | None
    nozzle_mm: float | None


def _spools(state):
    ams = state.get("ams")
    ams = ams if isinstance(ams, dict) else {}
    active = integer(ams.get("tray_now"), 0, 255)
    units = ams.get("ams")
    for unit in units if isinstance(units, list) else ():
        if not isinstance(unit, dict) or not isinstance(unit.get("tray"), list):
            continue
        group = integer(unit.get("id"), 0, 15)
        if group is None:
            continue
        for tray in unit["tray"]:
            slot = integer(tray.get("id"), 0, 3) if isinstance(tray, dict) else None
            if slot is not None:
                yield f"AMS {group + 1}/{slot + 1}", active == 4 * group + slot, tray
    if isinstance(state.get("vt_tray"), dict):
        yield "外接卷", active == 254, state["vt_tray"]


def _rank_spool(slot, active, tray, request):
    material = tray.get("tray_type")
    if not isinstance(material, str) or not material.strip():
        return None
    material = material.strip().upper()
    color = _color(tray.get("tray_color"))
    distance = None
    if request.color and color:
        distance = round(dist(bytes.fromhex(color[1:]), bytes.fromhex(request.color[1:])), 2)
    percent = integer(tray.get("remain"), 0, 100)
    weight = number(tray.get("tray_weight"), 1, 100000)
    grams = weight * percent / 100 if percent is not None and weight else None
    matches = request.material is None or material == request.material
    if percent == 0 or (request.grams and grams is not None and grams < request.grams):
        supply = "insufficient"
    elif request.grams is None:
        supply = "not_requested"
    else:
        supply = "unknown" if grams is None else "estimated_enough"
    rank = (
        not matches,
        supply == "insufficient",
        request.color is not None and distance is None,
        distance or 0,
        supply == "unknown",
        not active,
        slot,
    )
    return rank, {
        "slot": slot,
        "active": active,
        "material": material,
        "material_match": matches,
        "color": color,
        "rgb_distance": distance,
        "remaining_pct": percent,
        "estimated_g": round(grams, 2) if grams is not None else None,
        "supply": supply,
    }


def _candidate(s, request):
    issues, notes = [], []
    mode = s.get("gcode_state")
    fresh = s.get("online") is True and number(s.get("age_s"), 0, 10) is not None
    eta = None
    if not fresh:
        issues.append("设备离线或数据过期，请检查网络和实时上报")
    else:
        if mode in ("IDLE", "FINISH"):
            eta = 0
            if mode == "FINISH":
                notes.append("上次任务已结束，确认打印板已清空")
        elif mode == "RUNNING":
            eta = integer(s.get("mc_remaining_time"), 1, 1000000)
            issues.append("正在打印，仅供排期，请勿操作")
        elif mode == "PAUSE":
            issues.append("任务暂停，仍占用设备")
        else:
            issues.append("设备非空闲或状态不明")
        if integer(s.get("print_error"), 0, 0xFFFFFFFF) != 0 or s.get("hms") != []:
            issues.append("有异常或缺少诊断数据，请核对错误码与 HMS")
        if eta == 0 and any(
            number(s.get(k), 0, 550) != 0 for k in ("nozzle_target_temper", "bed_target_temper")
        ):
            issues.append("加热目标未归零或未知")
            eta = None
    nozzle = number(s.get("nozzle_diameter"), 0.01, 2)
    if request.nozzle_mm is not None and (not nozzle or not isclose(nozzle, request.nozzle_mm)):
        issues.append("喷嘴口径不符或未知，请复核切片配置")
    choices = []
    if fresh:
        for slot, active, tray in _spools(s):
            choice = _rank_spool(slot, active, tray, request)
            if choice:
                choices.append(choice)
    choices.sort(key=lambda item: item[0])
    best = choices[0][1] if choices else None
    if fresh and not best:
        notes.append("未发现已配置料卷，请确认外接卷或补料")
    if best:
        if not best["material_match"]:
            issues.append("未找到目标材料，需换料后再核对")
        if best["supply"] == "insufficient":
            issues.append("余料不足，需更换足量料卷")
        if best["supply"] == "unknown" or best["remaining_pct"] is None:
            notes.append("余料未知，请称重并预留冲刷和支撑用量")
        if best["slot"] == "外接卷":
            notes.append("外接卷配置不代表实际装料，请核实")
        if request.color and best["rgb_distance"] != 0:
            notes.append("仅为近似色，请核对实物" if best["rgb_distance"] else "料色未知，请核对")
    rank = (bool(issues), not fresh, not choices, choices[0][0] if choices else (), s["id"])
    return rank, {
        "printer_id": s["id"],
        "model": s.get("model"),
        "eta_minutes": eta,
        "nozzle_mm": nozzle,
        "issues": issues,
        "notes": notes,
        "spools": [spool for _, spool in choices],
    }


def inspect_fleet(
    states: list[dict],
    material: str | None = None,
    color: str | None = None,
    grams: float | None = None,
    nozzle_mm: float | None = None,
) -> dict:
    if material is not None and (not isinstance(material, str) or not 1 <= len(material.strip()) <= 48):
        raise ValueError("材料名长度应为 1 到 48")
    if color is not None and not _color(color):
        raise ValueError("请提供 RRGGBB 或非全透明 RRGGBBAA 颜色")
    request = Request(
        material.strip().upper() if material else None,
        _color(color),
        _positive(grams, 100000),
        _positive(nozzle_mm, 2),
    )
    ranked = sorted((_candidate(s, request) for s in states), key=lambda pair: pair[0])
    candidates = [item for _, item in ranked]
    best = next(
        (c for c in candidates if not c["issues"] and (c["spools"] or not (material or color or grams))),
        None,
    )
    return {
        "advisory_only": True,
        "recommended_id": best["printer_id"] if best else None,
        "candidates": candidates,
        "checklist": [
            "仅为人工复核建议，不是开打许可。工作中或暂停的设备请勿操作。",
            "现场确认设备空闲、无告警、打印板清空，检查喷嘴和热床状态。",
            "复核喷嘴、机型、打印板、材料和切片配置；按需换料后核对槽位、颜色和余量。",
        ],
    }
