# Muse Gadgets SDK 接口核查（阶段 0 结论）

> 核查时间：2026-12-31 ～ 2027-01-01
> 核查对象：Muse Gadgets SDK 源码与文档（容器内克隆于 `/root/muse-band/work/sdk-research/`，重点阅读 `linux/AGENTS.md`、`linux/README.md`、`linux/src/musegadget/`；该目录不属于本仓库，不随项目分发）。
> 证据等级：**代码核实**（读源码/文档）为主；容器内**没有**真实 `musegadget` 安装包、没有 Muse 账号 token、没有真机，**未做真实 SDK 联网往返**。凡标「未核实/待真机」的项不得当成已验收结论。
> 对应实现：`android/app/src/main/python/muse_sync/sdk_adapter.py`、`server.py`、`bridge.py`。

## 1. 结论总表

| 能力 | SDK 是否提供 | 实际接口 / 退路 | 证据等级 |
|---|---|---|---|
| 发送聊天消息 | 提供 | `LinkSession.send_chat(message, session_id=None, *, output_modality='text', device=None)`；无 `session_id` 发主聊天；首次向新 `session_id` 发送即创建旁聊 | 代码核实 |
| 订阅聊天事件 / 完整回复 | 提供 | `LinkSession.subscribe_chat(session_id=None, *, opened=None)` 异步迭代器；配合 `muse_turn.MuseTurn` 收集 `AgentStatus` / `Reply` / `TaskFinished`，`Reply.done` 后取最终文本（`display_text` / transcript / content 规则） | 代码核实 |
| 旁聊查询 | 提供 | `await open_side_chat(session_id)` 返回 `SideChat`（`exists`）；SDK 不提供「旁聊列表」枚举 | 代码核实 |
| 会话列表 | **未提供** | 无 list sessions API；手机端维护本地 `sessionId` 映射，旁聊列表由手机缓存/下发（协议 `history`/本地 store） | 代码核实（SDK 未提供） |
| 历史读取 | 部分提供（服务端开关） | `LinkSession.request('GET', '/chat/history?limit=N')`，要求服务端启用 device-token 操作；**响应结构文档未写明**，实现按 list / `messages|history|items` / `result.*` 防御式解析并标 `unverified` | 代码核实 + 结构未核实 |
| 用户 VM 文件读取 | 部分提供（服务端开关） | `GET /fs/raw/<path>`，支持 `Range: bytes=start-end`（206/200），路径需按段 percent-encode；无 list/stat/delete | 代码核实 |
| 文件上传 | 部分提供（服务端开关） | `POST /fs/upload` multipart：`path`（必填）、`overwrite`、`create_parent`、`file` 字节；`/fs/read`、`/fs/write` 为 owner-only，设备 token 403 | 代码核实 |
| 批准事件 / 批准回传接口 | **未提供** | SDK 无 approval 事件、无批准结果回传 API。退路：Muse 通过设备命令 `band.ask` 下发批准请求；手机生成 `approvalId` 走协议 `approval_req/approval_res/approval_done`；结果经主聊天消息回传（`relay_approval_via_chat=True`，仅真 SDK 路径启用） | 代码核实（SDK 未提供） |
| 动态 / 目标 / 待办 / 今日任务 / 空间 / 资源库数据 | **未提供** | SDK 无对应 API；走自建数据通道：Muse 设备命令 / 手机 `publish_data` 推结构化 JSON，手机 `BoardStore` 缓存校验后经协议 `data` 帧转发手环；或经 `request()` 读文件/历史（以阶段 0 实测为准） | 代码核实（SDK 未提供） |
| 自定义设备命令注册 | 提供 | 继承 `Service`，覆盖 `describe()` 返回 `DeviceDescription(node_id, display_name, version, commands, model_id, model_name, guide)`；覆盖 `run_command(name, params, timeout_ms=None)` 同步返回 `{"ok": True, "payload": ...}` / `{"ok": False, "error": ...}` | 代码核实 |
| 设备说明 guide | 提供 | `DeviceDescription.guide` 为 Markdown，最大 4096 字节；`device.guide` 命令由会话自带回答 | 代码核实 |
| 配对 | Linux 提供（BlueZ），Android 走 SDK 的 BLE setup 协议 | 手机端以 BLE 外设广播 `SetupController/PairingSession`（同机 Muse app → 设置 → 设备 → 添加设备），`muse_sync/pairing.py` + `bluetooth/BleTransport.kt` 驱动；同时兼容把 Linux 配对产生的状态文件放入 App 私有目录 | 代码核实 + 本地单元测试；真机 BLE 配对未验收 |
| 语音 / 图像发送 / TTS | SDK 提供但**本项目不用** | `send_voice` / `send_image` / `stream_tts` 存在，但任务书明确不做语音通话/语音输入/音频转发，不接入；图片仅走自建低清压缩通道 | 代码核实 |
| 本地 Unix socket | SDK 提供（Linux） | `Service.serve_local(path)`；Android 改为 Chaquopy 进程内调用，不启动本地 socket | 代码核实 |
| 状态文字 | 部分提供 | `agent.status` 的 `activity_code`（`thinking/planning/researching/searching/responding/generating/processing/executing/working/speaking` 等）映射到协议 `thinking/replying/searching`；SDK 不保证一定发送 | 代码核实 |
| 真实 `musegadget` SDK | **已 vendor 进 APK** | 上游 `musegadget/` 原样置于 `android/app/src/main/python/musegadget`（Apache-2.0，见 `docs/SDK许可说明.md`），Chaquopy 随 APK 打包；`sdk_env.py` 适配 Android 环境（state_dir、certifi CA、pwd/fcntl 垫片）。`fake_sdk=False` 启动真实 `Service.run()`，未配对/无 token 时后台等待；导入或初始化失败才降级 `fake_sdk=True` 并在 UI 标注 | 代码核实 + 本地 93 项 Python 测试；真机联网未验收 |

## 2. 实现映射

### 2.1 `sdk_adapter.py`

- `MuseSdkAdapter`：包装 `send_chat` / `subscribe_chat` / `open_side_chat` / `request`；`MuseTurn` 可用时优先用真实 `musegadget.muse_turn.MuseTurn`，否则用语义对齐的 `_LocalTurn`（完成条件：所有回复 `done`，且 `task_finished` 或静默 ≥3s；避免收到 ack 后立刻空完成）。
- 事件→状态映射：`map_activity_state`（`researching/searching`→`searching`，`thinking/planning`→`thinking`，`responding/generating/processing/executing/working/speaking`→`replying`）。
- 批准退路：`create_approval_request` / `resolve_approval`；`relay_approval_via_chat` 在真 SDK 路径开启，结果以 `批准结果：<approvalId> <decision>` 发主聊天。
- 设备命令：`band.notify`（手机通知 UI）、`band.show`（手环短文本）、`band.ask`（批准请求）、`device.health`（宿主注入电量/网络/手环连接）；**不注册 `system.run`**，不提供任意命令执行。
- 图片/头像压缩：`compress_image(max_size=96)` / `compress_avatar(size=50)` 使用 Pillow；**APK 未打包 Pillow**，无 Pillow 时头像/图片路径降级保留原始字节并在状态中不冒充已压缩（测试覆盖降级分支）。
- 历史/文件：`get_chat_history(limit)`、`get_fs_raw(path, Range)`、`upload_fs(path, data)` 均通过 `LinkSession.request()`；响应结构未文档化处显式返回 `unverified: True` 与 `note`，不猜字段。

### 2.2 `server.py` / `bridge.py`

- `PhoneSyncServer` 使用 `MuseSdkAdapter`；收到 `send` → 去重（`clientMsgId` 幂等）→ `adapter.send_chat` → 完整回复到达后 `preprocess.buildMessage` 成片段 → 协议 `reply` 一次下发。
- `MuseSyncBridge(state_dir, sdk_token_path, fake_sdk, host_provider)`：Kotlin 经 Chaquopy 调用的稳定门面；真 SDK 路径在后台线程跑 `Service.run()`，延迟 import；未配对时后台等待，导入/初始化失败才由 Kotlin 降级 FakeSdk。
- `sdk_env.py`：`configure_android_env()` 在 import SDK 前设置 `MUSEGADGET_STATE_DIR`、私有 `DEFAULT_STATE_DIR`、`SSL_CERT_FILE`（certifi 或 `chaquopy/cacert.pem`），并按需注入 `pwd`/`fcntl` 垫片与 `os.getuid/getgid` 兜底。
- `pairing.py`：`save_sdk_token`（校验 `mgst_` 形状、0600 原子写入、不打印 token）、`get_ble_name`、`pairing_info`（只含非敏感字段）、`run_pairing(transport, state_dir, sdk_token, timeout_s)` 驱动上游 `SetupController` + `PairingSession`；BLE 传输适配 Kotlin `BleTransport`（`send_packet/mtu/attach_controller/disconnect/shutdown/is_open`）。
- 主聊天映射：`server.py` 的 `main`/空/None 在 `sdk_adapter.py` 统一映射为真实 `LinkSession` 的 `None`，旁聊 ID 原样传递；`_TurnWrapper` 对齐真实 `MuseTurn`（acknowledge/complete(now)/Reply/AgentStatus）。
- 状态/诊断 JSON 只含计数、状态、方向/类型/字节/时延等白名单字段，不含聊天正文、批准详情、头像 base64、token。

## 3. 未核实 / 待真机项（不得声称已验证）

1. 真实 `musegadget` 联网配对、`send_chat` 往返、`subscribe_chat` 事件流（SDK 已打包，但容器无账号 token、无真机网络验证）。
2. `GET /chat/history?limit=N` 的真实响应结构；服务端是否开启 device-token 操作。
3. `POST /fs/upload`、`GET /fs/raw` 在真机账号下的权限与返回。
4. `agent.status` 是否稳定下发 `researching/searching`（决定「搜索中」是否出现）。
5. `band.ask` 设备命令由 Muse 触发的真实行为，以及结果经主聊天回传后的 Muse 表现。
6. Android 真机 BLE 配对（`BleTransport` GATT 服务端/广播/加密握手）与同机 Muse app 配对流程；Android 上拷贝 Linux 配对状态文件的兼容性（identity/pairing/token 文件格式与路径）。
7. Android Chaquopy 下 `cryptography`/`websockets`/`certifi` 运行时加载与 `Service` 网络连接（APK 已包含 arm64/x86_64 原生库，但未真机运行）。
8. 无 Pillow 时头像压缩退化：真机若要 50×50 压缩，需后续在 Kotlin 侧用 `Bitmap` 压缩或引入可用 wheel（当前标注未完成）。
