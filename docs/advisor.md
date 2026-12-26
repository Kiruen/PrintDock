# 选机与耗材顾问

`printdock.advisor.inspect_fleet(states, material=None, color=None, grams=None, nozzle_mm=None)` 是只读纯函数。输入是 Fleet 的当前快照列表，不连接设备，不改变参数，不执行打印，也不替代固件授权。

## 参数

- `material`：1 至 48 个字符，去除首尾空格后忽略大小写，精确匹配料型，不推断复合材料兼容性。
- `color`：可带井号的 RRGGBB 或 RRGGBBAA，全透明色按未知处理，不接受其作为目标色。
- `grams`：目标用量，须大于 0 且不超过 100000 克，建议包括支撑、冲刷及额外余量。
- `nozzle_mm`：目标喷嘴口径，须大于 0 且不超过 2 毫米。

## 输出

`recommended_id` 是优先人工复核的设备短 ID，没有满足条件的设备时为 null。始终返回 `advisory_only: true` 和 `checklist`。对每台机器，`candidates` 包含：

- `issues`：排除原因，包括离线或快照超过 10 秒、状态不明、非空闲、异常或缺少诊断、空闲但加热目标未归零、喷嘴不符、现有料卷材料不符、预估余料不足。指定耗材条件但没有已配置料卷时也不会推荐。
- `notes`：近似色、未知余量、外接卷实际装载情况等人工复核事项。
- `eta_minutes`：报告的剩余打印分钟数，不含取件和准备时间。0 仅表示设备上报空闲且加热目标归零，不能视为允许操作；暂停、离线或剩余时间不可用时为 null。
- `spools`：AMS 与外接卷的候选排序，首项为当前相对最佳选择，仍须先核对 issues 和 notes。排序依次考虑材料匹配、是否明确不足、颜色是否已知、RGB 欧氏距离、余量是否可估算、是否正在使用和槽位。近似颜色不等同于实际成品色，RGB 距离不代表感知色差。
- `estimated_g` 仅当额定克重和剩余百分比均有效时计算，公式为克重 × 百分比 ÷ 100。固件的 -1 不当作零；不将不同卷剩余量相加。供需 `supply` 分为 estimated_enough、insufficient、unknown 和 not_requested。未知用量时仍可能建议优先复核该机，但不是确认足量。

用例：`inspect_fleet(states, material="PETG", color="#161616", grams=150, nozzle_mm=0.4)`。调用方应展示设备排序、候选耗材、原因和人工复核清单，不能据此直接发起打印。测试：`python -m pytest -q tests/test_advisor.py`。
