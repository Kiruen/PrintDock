# 任务暂停与继续

管理员从 GET /api/printers/{id} 获取在线任务的 job_ref，核对机器、任务名、阶段和进度。网页操作需逐次确认。REST 入口是 POST /api/printers/{id}/job，请求 JSON 仅含 action（pause 或 resume）与 job_ref。MCP 为 pause_print 或 resume_print，参数 printer_id 和 job_ref。只读账号没有这些写工具。

- 暂停只能由 RUNNING 进入 PAUSE，继续只能由 PAUSE 回到 RUNNING。不允许直接传递其他命令。
- 标识仅在当前订阅的当前任务内有效。重连、结束及识别到任务更换会使旧标识失效。它不能代替登录授权。
- 加锁、刷新全量状态、检查错误、只发一次，在局域网核对同一任务回报。未确认不是成功，也不表示打印机必然没收到。先核实实际状态，不要盲目重试。
- 本地检查与物理操作并非打印机端的原子事务。应避免多个客户端同时操作。故障、缺料、卡料等暂停须先现场排除风险。

## 通道选择

默认 job_transport=lan。部分固件会忽略未签名的 MQTT 命令，即使状态读取和灯控可用。参见 [ha-bambulab 的限制](https://github.com/greghesp/ha-bambulab/blob/main/docs/entities.mdx) 和 [厂商公告](https://blog.bambulab.com/firmware-update-introducing-new-authorization-control-system-2/)。

实验性云端投递参考 [bambu-cloud-mcp](https://github.com/dylansantwani/bambu-cloud-mcp) 和 [OpenBambuAPI](https://github.com/Doridian/OpenBambuAPI/blob/main/cloud-http.md)。只有在持有本机绑定账号有效授权时，才在 config.json 旁放置独立 cloud-jobs.json，文件所有者限定为服务账号，权限 0600。示意：

```json
{"p1s":{"region":"cn","uid":"<账号数字 UID>","access_token":"<已授权的云端访问令牌>"}}
```

重启后该打印机 job_transport=cloud；其他设备不变。仅支持 cn 和 global 两个区域。凭据仅服务端读取，不从桌面登录会话提取，不在 UI、日志、聊天或 Git 中传递。令牌到期需人工更新。各通道互斥，未自动重发或切换。云端令牌不是独立的设备签名；此实现不提供官方签名或绕过授权的办法，云端成功登录也不保证机器接受命令。云端路径以模拟代理测试，未完成真机验收。
