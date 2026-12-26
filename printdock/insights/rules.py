"""Fixed, typed policy catalog. The database stores user overrides only."""

from dataclasses import asdict, dataclass, replace


@dataclass(frozen=True)
class Rule:
    id: str
    name: str
    description: str
    category: str
    level: str = "info"
    threshold: int | None = None
    min: int | None = None
    max: int | None = None
    unit: str | None = None
    enabled: bool = True

    def configure(self, enabled=None, threshold=None) -> "Rule":
        if enabled is not None and not isinstance(enabled, bool):
            raise ValueError("enabled must be boolean")
        if threshold is not None and (
            type(threshold) is not int or self.threshold is None or not self.min <= threshold <= self.max
        ):
            raise ValueError("invalid threshold for rule")
        return replace(
            self,
            enabled=self.enabled if enabled is None else enabled,
            threshold=self.threshold if threshold is None else threshold,
        )

    def public(self) -> dict:
        return asdict(self)


CATALOG = (
    Rule("started", "开始打印", "设备从待机或准备阶段进入打印", "任务"),
    Rule("first_layer", "首层完成", "层号从首层进入下一层", "任务"),
    Rule("progress", "进度里程碑", "本次打印首次达到指定进度", "任务", "info", 50, 1, 99, "%"),
    Rule("eta", "即将完成", "预计剩余时间首次降至指定分钟数", "任务", "info", 10, 1, 120, "分钟"),
    Rule("completed", "打印完成", "任务进入完成状态", "任务"),
    Rule("failed", "打印失败", "设备上报任务失败", "任务", "error"),
    Rule("paused", "任务暂停", "打印任务进入暂停状态", "任务", "warning"),
    Rule("resumed", "继续打印", "暂停后恢复打印", "任务"),
    Rule("long_pause", "暂停超时", "暂停时间达到指定分钟数", "任务", "warning", 10, 1, 240, "分钟"),
    Rule("stalled", "进度停滞", "打印中层号和百分比均未变化", "任务", "warning", 30, 5, 180, "分钟"),
    Rule(
        "cooled",
        "热床降温",
        "打印结束后，热床降至指定温度且加热目标为零",
        "温度",
        "info",
        35,
        15,
        70,
        "°C",
    ),
    Rule(
        "bed_drift",
        "热床偏温",
        "打印中热床与稳定目标温差连续 3 分钟达到阈值",
        "温度",
        "warning",
        5,
        2,
        30,
        "°C",
    ),
    Rule(
        "nozzle_drift",
        "喷嘴偏温",
        "打印中喷嘴与稳定目标温差连续 3 分钟达到阈值",
        "温度",
        "warning",
        10,
        3,
        60,
        "°C",
    ),
    Rule(
        "humidity",
        "AMS 湿度偏高",
        "任一 AMS 湿度等级持续 1 分钟达到阈值",
        "耗材",
        "warning",
        4,
        2,
        5,
        "级",
    ),
    Rule(
        "low_filament",
        "余料偏少",
        "已知余量的料卷持续 1 分钟不高于阈值",
        "耗材",
        "warning",
        10,
        1,
        50,
        "%",
    ),
    Rule("fault", "设备报错", "出现非零打印错误码，或错误码变化", "设备", "error"),
    Rule("hms", "健康管理提示", "设备上报新的 HMS 提示，或提示数量增多", "设备", "warning"),
    Rule("offline", "设备离线", "设备持续离线达到指定秒数", "设备", "warning", 60, 15, 600, "秒"),
    Rule("reconnected", "连接恢复", "持续离线超过提醒时长后重新连上", "设备"),
    Rule(
        "weak_wifi",
        "无线信号弱",
        "Wi-Fi 信号连续 1 分钟不高于阈值",
        "设备",
        "warning",
        -75,
        -95,
        -55,
        "dBm",
    ),
)

DEFAULTS = {rule.id: rule for rule in CATALOG}
