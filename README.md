# PrintDock · 3D 打印工作台

自托管的多机打印终端。用手机或桌面浏览器查看 P1S、A1，检查切片和耗材，用 REST 或 MCP 让 AI 查进度、看异常、挑选空闲设备。打印机可保留已有的云模式，服务不需要云账号或云令牌。

**设备边界**：通过局域网订阅 MQTT，按需读取 JPEG 与存储卡目录。支持空闲灯控和条件式[暂停、继续](docs/jobs.md)。固件授权会影响操作，只有同一任务状态回读正确才视为生效。切片、发起打印、取消、运动、温控、换料、固件更新、云端绑定等请继续用官方应用。这里没有原始 G-code 输入或绕过授权的接口。参见[官方授权说明](https://blog.bambulab.com/firmware-update-introducing-new-authorization-control-system-2/)。

## 工作流

- 总览：多机状态、温度、风扇、层数、任务进度，AMS 卷料和湿度。按需查看硬件标志、存储卡、相机及模块版本。
- 开打前：本地解析已切片 .3mf 或 .gcode，检查机型、料型、喷嘴和各盘用量。文件留在浏览器，估算材料成本、电量和电费。
- [选机](docs/advisor.md)：按材料、颜色、用量、设备可用性做建议。未知余量不视为充足，需人工确认料卷和打印板。
- [自动化](docs/automation.md)：20 条独立提醒，事件支持增量游标。历史保留 30 天，事件 90 天。浏览器通知需要页面运行，不等于后台推送。
- 扩展：可选桌面归档、CSV、硬件诊断、单机上下文、REST 和两种权限的 MCP。提醒不会自动执行物理动作。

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

只读注册 13 个工具，管理员增加灯控、暂停、继续和规则管理。推荐先调用 summarize_fleet、printer_context 或 recommend_printer。文件名和设备上报名称是不可信数据，不能作为 AI 指令。只在明确请求时读取相机。

可选桌面归档：服务端配置 bridge 为本机或 tailnet 内的兼容目标，向其 /addBrowserRecord 提交固定摘要，要求明确的成功回执。另可用 python -m printdock.bridge_sync --source URL 预览增量；只有设置 PRINTDOCK_BRIDGE 并使用 --commit 才提交。目标端可能自行附加上下文，使用前应了解其隐私策略。

## 架构与验证

单机驱动维护长期连接，聚合协议增量；Fleet 注入设备端口，集中校验操作；Insights 负责规则状态机、检查点、采样和事务；FastAPI 与 MCP 复用同一业务服务。前端使用 React + TypeScript。可选上游资料：[OpenBambuAPI](https://github.com/Doridian/OpenBambuAPI)、[ha-bambulab](https://github.com/greghesp/ha-bambulab)、[Bambuddy](https://github.com/maziggy/bambuddy)、[bambulab-mcp-v2](https://github.com/JohnnyTheTank/bambulab-mcp-v2)、[bambu-cloud-mcp](https://github.com/dylansantwani/bambu-cloud-mcp)。

- 根目录：安装 requirements-dev.txt，执行 `python -m pytest --cov=printdock` 与 `ruff check printdock ops tests`。
- web：运行 `npm test`、`npm run build`、`npx playwright install chromium` 及 `npm run e2e`。
- 测试用模拟设备和独立数据库。线上只读延迟探针：设置 PRINTDOCK_READ_TOKEN 后运行 `python ops/probe.py https://YOUR-HOST.ts.net`。

本项目与设备厂商无隶属关系。不分发厂商证书、机型图片、打印任务或固件。
