"""Per-printer state machine. All mutable memory is persisted with the samples."""

from .rules import Rule

ACTIVE = {"PREPARE", "RUNNING", "PAUSE"}
MAX_GAP = 20


class Monitor:
    def __init__(self, rules: dict[str, Rule], memory: dict, now: int):
        self.rules = rules
        self.memory = memory
        self.now = now
        self.events = []
        self.outcome = None
        self.flags = memory.setdefault("flags", {})
        self.timers = memory.setdefault("timers", {})

    def threshold(self, key):
        return self.rules[key].threshold

    def emit(self, key: str, message: str):
        rule = self.rules[key]
        if rule.enabled:
            self.events.append({"kind": key, "level": rule.level, "message": message})

    def once(self, key, message):
        if key not in self.flags:
            self.emit(key, message)
            self.flags[key] = True

    def watch(self, key, condition, message, *, seconds=0, reference=None):
        """Emit on the rising edge of a sustained condition, never every poll."""
        if not condition:
            self.timers.pop(key, None)
            return
        item = self.timers.get(key)
        if not item or item["ref"] != reference:
            item = self.timers[key] = {"ref": reference, "start": self.now}
        if not item.get("sent") and self.now - item["start"] >= seconds:
            self.emit(key, message)
            item["sent"] = True

    def evaluate(self, s: dict):
        gap = self.now - self.memory.get("last", self.now)
        self.memory["last"] = self.now
        if gap > MAX_GAP:
            for timer in self.timers.values():
                if not timer.get("sent"):
                    timer["start"] = self.now
        if gap > 600:
            self.memory.pop("previous", None)
            self.flags.clear()
        if not s["online"]:
            self.watch("offline", True, "设备离线，暂无实时数据", seconds=self.threshold("offline"))
            for key in list(self.timers):
                if key != "offline" and not self.timers[key].get("sent"):
                    del self.timers[key]
            return
        offline = self.timers.pop("offline", {})
        if offline.get("sent"):
            self.emit("reconnected", "设备已恢复连接")
        previous = self.memory.get("previous", {})
        if previous and self.now - self.memory["last_online"] > 600:
            previous = {}
            self.flags.clear()
        self.task(s, previous)
        self.health(s, previous)
        self.memory["last_online"] = self.now
        self.memory["previous"] = s

    def task(self, s, prev):
        mode, old = s["gcode_state"], prev.get("gcode_state")
        running = mode == "RUNNING"
        if mode in ACTIVE and old not in ACTIVE:
            self.flags.clear()
        if running and old in {"IDLE", "PREPARE", "SLICING", "FINISH", "FAILED"}:
            self.emit("started", "任务开始打印")
        if mode == "PAUSE" and old != mode:
            self.emit("paused", "打印已暂停")
        if running and old == "PAUSE":
            self.emit("resumed", "打印已恢复")
        if mode in {"FINISH", "FAILED"} and old in ACTIVE:
            self.outcome = "completed" if mode == "FINISH" else "failed"
            self.emit(self.outcome, "打印完成" if mode == "FINISH" else "打印任务失败")
            self.flags["ended"] = True

        if running:
            layer, last_layer = s["layer_num"], prev.get("layer_num")
            if old in ACTIVE and last_layer == 1 and layer is not None and layer > 1:
                self.once("first_layer", "首层已打印完成")
            pct, eta = s["mc_percent"], s["mc_remaining_time"]
            if pct is not None and pct >= self.threshold("progress"):
                self.once("progress", f"打印进度已达 {pct}%")
            if eta is not None and 0 < eta <= self.threshold("eta"):
                self.once("eta", f"预计还需 {eta} 分钟")
        if mode in {"IDLE", "FINISH", "FAILED"} and self.flags.get("ended"):
            bed = s["bed_temper"]
            if bed is not None and s["bed_target_temper"] == 0 and bed <= self.threshold("cooled"):
                self.once("cooled", f"热床已降至 {bed:.1f} °C")

        minutes = self.threshold("long_pause")
        self.watch("long_pause", mode == "PAUSE", f"暂停已达 {minutes} 分钟", seconds=minutes * 60)
        minutes = self.threshold("stalled")
        self.watch(
            "stalled",
            running and (s["layer_num"] or 0) > 0 and s["mc_percent"] is not None,
            f"进度及层号已 {minutes} 分钟未变",
            seconds=minutes * 60,
            reference=[s["layer_num"], s["mc_percent"]],
        )

    def health(self, s, prev):
        fault, count = s["print_error"], s["hms_count"]
        self.watch("fault", fault, f"打印错误码 {fault}", reference=fault)
        if count and count > (prev.get("hms_count") or 0):
            self.emit("hms", f"设备上报 {count} 条 HMS 提示")
        for part, name in (("bed", "热床"), ("nozzle", "喷嘴")):
            key = part + "_drift"
            actual = s[part + "_temper"]
            target = s[part + "_target_temper"]
            drift = (
                s["gcode_state"] == "RUNNING"
                and (s["layer_num"] or 0) > 0
                and actual is not None
                and target
                and abs(actual - target) >= self.threshold(key)
            )
            self.watch(
                key,
                drift,
                f"{name}持续偏温：当前 {actual} °C，目标 {target} °C",
                seconds=180,
                reference=target,
            )
        wifi, humidity, remain = s["wifi_dbm"], s["humidity_level"], s["min_remain"]
        self.watch(
            "weak_wifi",
            wifi is not None and wifi <= self.threshold("weak_wifi"),
            f"无线信号偏弱：{wifi} dBm",
            seconds=60,
        )
        self.watch(
            "humidity",
            humidity is not None and humidity >= self.threshold("humidity"),
            f"AMS 湿度等级偏高：{humidity} 级",
            seconds=60,
        )
        self.watch(
            "low_filament",
            remain is not None and remain <= self.threshold("low_filament"),
            f"AMS 最低余料约 {remain}%",
            seconds=60,
        )
