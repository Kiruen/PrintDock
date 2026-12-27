"""Finite maintenance command set. No G-code or MQTT fields from callers."""

from dataclasses import dataclass

from .transport import DeviceError


@dataclass(frozen=True)
class Action:
    group: str
    label: str
    template: str
    field: str = ""
    limits: tuple = ()
    fixed: int | None = None
    unit: str = ""

    def payload(self, value):
        if self.limits:
            if type(value) is not int or not self.limits[0] <= value <= self.limits[1]:
                raise DeviceError("参数超出范围")
        elif value is not None:
            raise DeviceError("该动作无需参数")
        n = value if self.limits else self.fixed
        if self.template == "ams":
            return "ams_change_filament", {"target": n, "curr_temp": 0, "tar_temp": 0}
        if self.unit == "%":
            n = round(n * 255 / 100)
        return "gcode_line", {"param": self.template.format(n) + "\n"}

    def reading(self, state):
        if self.field == "cold":
            return [state.get("nozzle_target_temper"), state.get("bed_target_temper")]
        if self.field == "homed":
            return [state.get("hardware", {}).get("homed_" + a) for a in "xyz"]
        if self.field == "tray_now":
            return state.get("ams", {}).get("tray_now")
        return state.get(self.field) if self.field else None

    def matches(self, state, value):
        n = value if self.limits else self.fixed
        if self.field == "cold":
            return state.get("nozzle_target_temper") == state.get("bed_target_temper") == 0
        if not self.field:
            return False
        actual = self.reading(state)
        if self.field == "homed":
            return all(actual)
        if self.field == "tray_now":
            return str(actual) == str(n) and state.get("ams_status") == 0
        if self.unit == "%":
            if not str(actual).isascii() or not str(actual).isdigit() or not 0 <= int(actual) <= 15:
                return False
            return (
                int(actual) == 0
                if n == 0
                else int(actual) > 0 and abs(int(actual) - round(n * 15 / 100)) <= 1
            )
        return actual == n


ACTIONS = {
    "home": Action("定位", "全部归零", "G28", "homed"),
    "center": Action("定位", "回到中心", "G90\nG1 X128 Y128 F3000"),
    "x": Action("定位", "X 轴位置", "G90\nG1 X{} F3000", limits=(20, 235), unit="mm"),
    "y": Action("定位", "Y 轴位置", "G90\nG1 Y{} F3000", limits=(20, 235), unit="mm"),
    "z": Action("定位", "Z 轴高度", "G90\nG1 Z{} F480", limits=(10, 220), unit="mm"),
    "nozzle": Action("温控", "喷嘴温度", "M104 S{}", "nozzle_target_temper", (150, 250), unit="°C"),
    "bed": Action("温控", "热床温度", "M140 S{}", "bed_target_temper", (30, 90), unit="°C"),
    "nozzle_off": Action("温控", "关闭喷嘴", "M104 S0", "nozzle_target_temper", fixed=0),
    "bed_off": Action("温控", "关闭热床", "M140 S0", "bed_target_temper", fixed=0),
    "cool": Action("温控", "全部停止加热", "M104 S0\nM140 S0", "cold"),
    "feed": Action("耗材", "手动进料", "M83\nG1 E{} F90\nM82", limits=(1, 10), unit="mm"),
    "retract": Action("耗材", "手动回抽", "M83\nG1 E-{} F90\nM82", limits=(1, 5), unit="mm"),
    "unload": Action("耗材", "整卷退料", "ams", "tray_now", fixed=255),
    "load": Action("耗材", "外置料架进料", "ams", "tray_now", fixed=254),
    "ams": Action("耗材", "AMS 换料", "ams", "tray_now", limits=(0, 15), unit="槽"),
}
for name, x, y, label in [
    ("front_left", 40, 40, "左前"),
    ("front_right", 216, 40, "右前"),
    ("rear_left", 40, 216, "左后"),
    ("rear_right", 216, 216, "右后"),
]:
    ACTIONS[name] = Action("定位", label, f"G90\nG1 X{x} Y{y} F3000")
for i, (name, label, field) in enumerate(
    [
        ("part", "部件", "cooling_fan_speed"),
        ("aux", "辅助", "big_fan1_speed"),
        ("chamber", "机箱", "big_fan2_speed"),
    ],
    1,
):
    ACTIONS[name] = Action("风扇", label + "风扇", f"M106 P{i} S{{}}", field, (0, 100), unit="%")
    ACTIONS[name + "_off"] = Action(
        "风扇", "关闭" + label + "风扇", f"M106 P{i} S0", field, fixed=0, unit="%"
    )


def catalog(model):
    return [
        {"id": key, "group": op.group, "label": op.label, "limits": op.limits, "unit": op.unit}
        for key, op in ACTIONS.items()
        if model == "P1S" or not key.startswith(("aux", "chamber"))
    ]


def guard(s, key, value, model):
    op = ACTIONS.get(key)
    if not op or (model != "P1S" and key.startswith(("aux", "chamber"))):
        raise DeviceError("设备不支持该操作")
    op.payload(value)
    if (
        not s["online"]
        or s.get("gcode_state") not in ("IDLE", "FINISH")
        or s.get("queue_number", 0) != 0
    ):
        raise DeviceError("仅允许空闲、在线且没有排队任务的设备")
    if s.get("hardware", {}).get("authorization_enabled") and s.get("job_transport") != "cloud":
        raise DeviceError("请先为此设备绑定拓竹云")
    if key in ("cool", "nozzle_off", "bed_off"):
        return op
    if (
        s.get("print_error") != 0
        or s.get("hms")
        or s.get("ams_status", 0) != 0
        or s.get("stg_cur", 0) not in (0, 255)
    ):
        raise DeviceError("设备存在报警或正在执行其他操作")
    if op.group == "定位":
        if any(s.get(f"{h}_target_temper") != 0 for h in ("nozzle", "bed")):
            raise DeviceError("请先关闭加热")
        if key != "home" and not all(s.get("hardware", {}).get("homed_" + a) for a in "xyz"):
            raise DeviceError("请先归零全部轴")
    if key in ("feed", "retract"):
        if not all(
            isinstance(s.get(k), (int, float)) and 190 <= s[k] <= 250
            for k in ("nozzle_temper", "nozzle_target_temper")
        ):
            raise DeviceError("手动进退料要求喷嘴实际和目标温度均在 190 至 250 °C")
    if key == "ams":
        slots = [
            (str(unit.get("id")), str(tray.get("id")))
            for unit in s.get("ams", {}).get("ams", [])
            for tray in unit.get("tray", [])
            if tray.get("tray_type")
        ]
        if (str(value // 4), str(value % 4)) not in slots:
            raise DeviceError("所选 AMS 槽没有识别到耗材")
    return op
