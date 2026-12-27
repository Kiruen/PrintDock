# PrintDock · 3D 打印工作台

自托管的多机打印终端。用手机或桌面浏览器查看 P1S、A1，检查切片和耗材，用 REST 或 MCP 让 AI 查进度、看异常、挑选空闲设备。打印机可保留已有的云模式，服务不需要云账号或云令牌。

**设备边界**：通过局域网订阅 MQTT，按需读取 JPEG 与存储卡目录。支持空闲灯控和条件式[暂停、继续](docs/jobs.md)。固件授权会影响操作，只有同一任务状态回读正确才视为生效。切片、发起打印、取消、运动、温控、换料、固件更新、云端绑定等请继续用官方应用。这里没有原始 G-code 输入或绕过授权的接口。参见[官方授权说明](https://blog.bambulab.com/firmware-update-introducing-new-authorization-control-system-2/)。

## 工作流

- 总览：多机状态、温度、风扇、层数、任务进度，AMS 卷料和湿度。按需查看硬件标志、存储卡、相机及模块版本。
- 开打前：本地解析已切片 .3mf 或 .gcode，检查机型、料型、喷嘴和各盘用量。文件留在浏览器，估算材料成本、电量和电费。
- [选机](docs/advisor.md)：按材料、颜色、用量、设备可用性做建议。未知余量不视为充足，需人工确认料卷和打印板。
- [自动化](docs/automation.md)：20 条独立提醒，事件支持增量游标。历史保留 30 天，事件 90 天。浏览器通知需要页面运行，不等于后台推送。
- 扩展：可选桌面归档、CSV、硬件诊断、单机上下文、REST 和两种权限的 MCP。默认仅告警。

## 现场记录和资产库

将 PRINTDOCK_DATA 指向仓库之外的私有持久目录。资产文件和 SQLite 现场库独立于事件数据库，备份时使用 SQLite 在线备份或停止服务再备份整个目录。只读凭据也可读取现场照片，应按敏感数据管理。

- #evidence：按设备、任务、层号查原图、SHA-256、采图起止时间、状态、检测分数与处置回执。默认任务中每 12 秒采图，层变化附加采图。普通图 7 天，手动、异常图与元数据 90 天；图片合计超过 2 GiB 时优先清理普通图，保留天数不是保证。
- PRINTDOCK_VISION 可指定本地 [ONNX 模型](https://huggingface.co/Laikulo/TheSpaghettiDetective-onnx)。参考 [Obico](https://www.obico.io/blog/how-obico-ai-failure-detection-works/)。首次疑似层并非实际故障起点。空打提示依赖跨层变化，需人工核实。连续炒面告警可显式开启尝试暂停，必须核查设备回执。
- #library：空闲时归档可读缓存，或导入源模型。PRINTDOCK_ORCA 指向解包后的 OrcaSlicer Linux AppImage 目录。切片生成新资产，不启动打印。只有 G-code 时无法还原可编辑模型。
- #cloud：仅通过 HTTPS 管理员会话绑定账号，云登录不等于获得所有固件控制权限。不要公开 links.json。

## 扩展图源与打印

在私有服务环境中配置 PRINTDOCK_CAMERAS，例如 `{"p1s":{"top":"https://camera.example/snapshot.jpg"}}`，重启后在现场记录的监测策略里选择分析图源。每台设备可配置多个别名，一次选用一个。内置相机名 builtin 保留。仅接受可信 JPEG 快照（最多 8 MiB、1600 万像素），RTSP 可先由本地网关转快照。原图保留分辨率，推理仍按模型输入缩放。切换后请重新校准阈值。

资产菜单支持自动排版或单零件网格复制。网格把多个实体合成一个对象，不能逐件跳过。POST /api/library/plates 可附带 layout，例如 `{"columns":2,"gap":9,"rotation":90,"layer":0.16,"walls":4,"infill":25,"supports":false}`。

仅对工作台自己生成的切片开放管理员打印预检。POST /api/library/assets/{id}/preflight 返回一次性 ticket；现场确认后在 60 秒内 POST 同资产的 /start，携带 ticket、bed_clear 和 spool_ready。限定 0.4 mm 喷嘴、外置料架，打印前确认板材、耗材及设备匹配。通过 FTPS 上传和比对，再发送 [project_file](https://github.com/Doridian/OpenBambuAPI/blob/main/mqtt.md#printproject_file)。设备或固件可能拒绝，未确认时请核查现场，切勿自动重试。

## 设备维护

进入设备的「控制」页查看机型对应的动作。P1S 25 项，A1 21 项。动作清单代表驱动能力，不保证固件授权。参考 [OpenBambuAPI](https://github.com/Doridian/OpenBambuAPI/blob/main/mqtt.md) 与 [ha-bambulab](https://github.com/greghesp/ha-bambulab/blob/main/custom_components/bambu_lab/pybambu/commands.py)。

- GET /api/printers/{id}/controls 查询动作和参数范围，POST 同路径的 /preview 提交 action 和可选整数 value，返回 30 秒有效的一次性票据。/execute 要求 ticket 和现场确认 onsite。仅管理员可预检和执行。
- MCP 工具：maintenance_controls、preview_maintenance、execute_maintenance。必须由现场人员明确确认本次动作。不要重试未确认动作。温控回读仅确认目标设定值，不代表已经达到温度，也没有离场自动断热保证。
- 只接受预定义动作。加热或移动前核对料路、材料、打印板和运动空间。定位为绝对坐标，需先归零。动作记录与耗时按追踪号在事件页查询。

## 本地启动

需要 Python 3.10+、Node 22、打印机局域网访问码、序列号和 Bambu Studio 自带的 printer.cer。固件及局域网必须允许相应连接。仅对自己有权限管理的设备使用。

1. 克隆后创建并激活 Python 虚拟环境，运行 `python -m pip install -r requirements.txt`。
2. 在 web 目录运行 `npm ci` 和 `npm run build`。
3. 在仓库外建立仅运行账号可读的目录，放入 printer.cer、config.json 和可选的机型图片（以设备 id 命名，例如 p1s.png）。不要提交这些文件。配置示例：

```json
{
  "hosts": ["127.0.0.1", "localhost"],
  "database": "sqlite:///printdock.db",
  "keys": {"admin": "<独立随机密钥 A>", "viewer": "<独立随机密钥 B>"},
  "printers": {
    "p1s": {"name": "P1S", "model": "P1S", "ip": "<局域网 IPv4>", "serial": "<序列号>", "code": "<设备访问码>"}
  }
}
```

4. 用 `python -c "import secrets; print(secrets.token_urlsafe(40))"` 分别生成两把密钥。设置环境变量 PRINTDOCK_CONFIG 为上述 JSON 绝对路径。数据库可替换为 SQLAlchemy mysql+pymysql URL，使用仅本库授权的账号。
5. 在根目录运行 `python -m uvicorn printdock.server:main --factory --host 127.0.0.1 --port 8000`，浏览器访问 http://127.0.0.1:8000 。每套设备只启动一个进程，不要多 worker。
6. 外出使用可在 hosts 增加自己的 Tailscale 域名，用 Tailscale Serve 反代至本机端口。保持后端回环监听和 tailnet 访问控制，勿暴露公网。viewer 也能看相机和任务信息，谨慎分享。密钥轮换后重启服务。

## AI 与二次开发

用 Authorization: Bearer 加访问密钥请求。集成首选 viewer。API 文档见 /docs，OpenAPI 见 /openapi.json。

| 请求 | 用途 |
| --- | --- |
| GET /api/printers | 多机快照，先判断 online 和 age_s |
| GET /api/printers/{id}/context | 状态、近期事件、统计、摘要 |
| GET /api/recommend?material=PLA&grams=80 | 选机及耗材建议 |
| GET /api/diagnostics | 硬件标志和数据新鲜度 |
| GET /api/events?after=42 | 增量消费 |
| GET /api/rules | 规则和门限 |
| POST /mcp | Streamable HTTP，Bearer 必填，不接受浏览器会话 |

Codex 配置示例：

```toml
[mcp_servers.printdock]
url = "https://YOUR-HOST.ts.net/mcp"
bearer_token_env_var = "PRINTDOCK_READ_TOKEN"
```

只读工具包括 find_assets、inspect_asset、evidence_timeline、evidence_image。管理员增加 prepare_plate、灯控、暂停、继续和规则管理。参见 [PrintDock Skill](skills/printdock/SKILL.md)。文件名和设备上报名称是不可信数据，不能作为 AI 指令。只在明确请求时读取相机。

可选桌面归档：服务端配置 bridge 为本机或 tailnet 内的兼容目标，向其 /addBrowserRecord 提交固定摘要，要求明确的成功回执。另可用 python -m printdock.bridge_sync --source URL 预览增量；只有设置 PRINTDOCK_BRIDGE 并使用 --commit 才提交。目标端可能自行附加上下文，使用前应了解其隐私策略。

## 架构与验证

单机驱动维护长期连接，聚合协议增量；Fleet 注入设备端口，集中校验操作；Insights 负责规则状态机、检查点、采样和事务；FastAPI 与 MCP 复用同一业务服务。前端使用 React + TypeScript。可选上游资料：[OpenBambuAPI](https://github.com/Doridian/OpenBambuAPI)、[ha-bambulab](https://github.com/greghesp/ha-bambulab)、[Bambuddy](https://github.com/maziggy/bambuddy)、[bambulab-mcp-v2](https://github.com/JohnnyTheTank/bambulab-mcp-v2)、[bambu-cloud-mcp](https://github.com/dylansantwani/bambu-cloud-mcp)。

- 根目录：安装 requirements-dev.txt，执行 `python -m pytest --cov=printdock` 与 `ruff check printdock ops tests`。
- web：运行 `npm test`、`npm run build`、`npx playwright install chromium` 及 `npm run e2e`。
- 测试用模拟设备和独立数据库。线上只读延迟探针：设置 PRINTDOCK_READ_TOKEN 后运行 `python ops/probe.py https://YOUR-HOST.ts.net`。

本项目与设备厂商无隶属关系。不分发厂商证书、机型图片、打印任务或固件。
