# 小米手环 Muse 客户端 · 资料与 Skill 清单

> ⚠️ 腕上浏览器手册仅供千石ユノ学习参考（前人经验），唯一可复用的是文档阅读器；其传输协议、握手协议、通信逻辑、UI 与整体应用结构一律禁止复刻，全部重新设计。分派其他 AI 时默认不附手册，确需附带必须带本警告。
> 版本：2026-12-31 初版。链接均为 2026-12-31 上网搜索核实后照录的真实 URL；查不到或未能核实的明确标注「未核实」，不编造。
> 标注规则：【官方】= Meta/小米等厂商官方文档或仓库；【第三方】= 社区/个人项目，只作参考，引用代码前先查其许可证；【本地】= 助手工作区已有文件/skill。
> 阶段口径与《开发总文档.md》一致：阶段 0 验证地基、阶段 1 第一版（对话闭环）、阶段 2 看板与旁聊、阶段 3 文件/空间/定时、阶段 4 多设备与发布。

---

## 1. Meta 官方 Muse Gadgets SDK【官方】

| 资料 | 链接 | 用途 | 阶段 |
|---|---|---|---|
| Muse Gadgets SDK 仓库（现址） | https://github.com/meta/muse-gadget-sdk | SDK 总仓：linux/（Python 核心，本项目移植对象）、esp32/、protocols/（DEVICE.md 设备自描述、ERROR_REPORT.md）、skills/（社区设备 skill，非官方集成）、tools/；Apache-2.0 | 0 起全程 |
| 同仓旧址（已迁移，勿再用旧址引用） | https://github.com/facebookincubator/muse-gadget-sdk | 2026-10-02 开源时的原址，现已迁至 meta 组织；旧链接可能跳转，文档引用一律用现址 | — |
| Linux Device SDK 目录 | https://github.com/meta/muse-gadget-sdk/tree/main/linux | 移植源头：musegadget 服务、executor.py 命令分发、fileops.py、link_client.py；内置命令 system.run / file.read / file.write（64KiB 分块）/ device.health；本项目不注册 system.run，改注册 band.* 自定义命令 | 0–1 |
| Gadgets 官网/文档站 | https://gadgets.muse.ai | SDK token 申请入口、文档总站 | 0 |
| SDK 条款 | https://gadgets.muse.ai/sdk-terms | 使用 SDK 前必读；token 与账号绑定 | 0 |
| SDK tokens 管理页 | https://gadgets.muse.ai/settings/sdk-tokens | 每台 gadget 需一个 `mgst_` 开头的 token 才能配对；token 当密码保管，只进安全存储 | 0 |
| 配对流程（官方口径） | 仓库 linux/README.md（见上目录链接） | Muse app → Settings > Devices → 开 Developer mode（Allow community devices）→ Add Device → 选 MuseGadgetXXXXXX → 社区设备警告确认 → Wi-Fi 选当前连接；配对窗口 10 分钟；无厂商验证，须在可信网络配对 | 0–1 |
| AGENTS.md（各 SDK 目录内） | 仓库 linux/AGENTS.md、esp32/AGENTS.md | 给编码 agent 的工具链/构建/日志说明；移植与自定义命令开发时先读 linux/AGENTS.md | 0–1 |
| 社区设备 skills 目录 | 仓库 skills/（43 个 Markdown skill，非官方集成） | agent.md/skill 约束格式的参考样本：空间 JS 的 agent.md + skill 下发（阶段 3）按此格式写 | 3 |

注意：SDK 不是完整 Muse 客户端替代品，而是同一 VM/主聊天的设备入口；无账号设置/Feed/Goals/Spaces/连接管理/会话列表接口（2026-12-31 代码审查结论）。批准事件、历史/文件读取范围、会话列表的实际接口面是阶段 0 第 1 验证项，未核实前不许假设存在。

第三方解读（仅作理解辅助，不作依据）：

| 资料 | 链接 | 用途 | 阶段 |
|---|---|---|---|
| 【第三方】muse-watch（Apple Watch + Mac 桥） | https://github.com/taichman/muse-watch | 「手表客户端 + 桥设备配对为 gadget」的同类架构实证；其 bridge 明确不给 Muse shell/文件权限，与本项目「不注册 system.run」同思路 | 0–1 参考 |
| 【第三方】树莓派 Linux SDK 走读 | https://lleg.dev/guides/muse-gadget-raspberry-pi-setup/ | 基于源码的 Linux SDK  walkthrough：配对两层加密、executor 限制 | 0 参考 |
| 【第三方】Cgotchi 配对指南 | https://cgotchi.com/blog/run-muse-on-cgotchi/ | token 申请与配对步骤的实操记录 | 0 参考 |

## 2. 小米 Vela 快应用官方文档与规范【官方】

| 资料 | 链接 | 用途 | 阶段 |
|---|---|---|---|
| Vela JS 快应用文档站（中文） | https://iot.mi.com/vela/quickapp/zh/ | 官方主文档：教程/组件/JS 接口/工具/示例 | 0 起全程 |
| 多屏适配规格 | https://iot.mi.com/vela/quickapp/zh/guide/multi-screens/specs.html | designWidth px 缩放、%、dp、媒体查询、设备信息；手环 9 = 192×490 的适配依据 | 0–1 |
| UI 指南 | https://iot.mi.com/vela/quickapp/zh/guide/start/user-interface.html | 官方界面构建入门 | 1 |
| interconnect 接口文档（英文版，含签名要求） | https://iot.mi.com/vela/quickapp/en/features/network/interconnect.html | 手环 9 唯一通道；快应用与安卓应用包名+签名必须一致；sign/debug 与 sign/release pem 放置；附录含穿戴开放接口文档与 demo 下载 | 0–1 |
| 后台运行指南 | https://iot.mi.com/vela/quickapp/zh/guide/framework/other/background-running.html | 快应用后台停止的官方口径；后台白名单仅 audio/request/geolocation，手环 9 多不支持 | 0–1 |
| serviceclient 微服务文档 | https://iot.mi.com/vela/quickapp/zh/features/other/serviceclient.html | `policy: always` 微服务可暴露 interconnect/vibrator；**手环 9 固件支持未核实、无真机记录**，仅作阶段 0 验证项，禁止假设可用 | 0 验证 |
| aiot-toolkit 工具文档（中文） | https://iot.mi.com/vela/quickapp/zh/tools/toolkit/start.html | `npm create aiot`、`aiot start/build/release/getConnectedDevices/getPlatforms/crateVelaAvd/deleteVelafangAvd`（拼写照官方文档）；toolkit 2.0 推荐，AIoT-IDE 1.6.0 | 0 起全程 |
| aiot-toolkit 工具文档（英文） | https://iot.mi.com/vela/quickapp/en/tools/toolkit/start.html | 同上英文版 | 0 起全程 |
| 小米穿戴第三方 APP 能力开放接口文档 v1.4（PDF） | https://vela-docs.cnbj1.mi-fds.com/vela-docs/files/小米穿戴第三方APP能力开放接口文档_1.4.pdf | 手机侧 xms-wearable-lib：NodeApi/AuthApi/MessageApi/NotifyApi、`launchWearApp(nodeId, uri)`、`isWearAppInstalled`、DEVICE_MANAGER/NOTIFY 权限；系统通知+拉起路线的官方依据 | 0–1 |

未核实/不存在项（明确标注，禁止假设）：

- Vela 快应用内 `system.notification`：未找到，**按不存在处理**；通知只能走手机侧 NotifyApi。
- `system.vibrator` 仅在应用/服务存活时可用；应用不在前台时靠手机通知震动口径，阶段 0 真机确认。
- 官方 Vela 设计规范（独立设计站）：未检索到独立官方设计规范站；UI 规范以官方文档 UI 指南 + 多屏适配规格 + 社区 UI 规范（见 §3）+ 已定决定（纯黑/深灰卡/白字）为准，标注为组合依据。

## 3. Vela 社区资料与避坑【第三方】

| 资料 | 链接 | 用途 | 阶段 |
|---|---|---|---|
| Xiaomi Vela 文档离线副本 + 社区文档 | https://github.com/hefeishui0829/xiaomi-vela-docs | 官方文档完整离线副本（JS 148 篇/Lua 71 篇/Shell 9 篇）+ 社区避坑手册/UI 规范/示例工程（04-community）；容器内离线查阅首选；不保证与官方站实时同步 | 0 起全程 |
| vela-dev-skill | https://github.com/CheongSzesuen/vela-dev-skill | 社区 Vela 开发 skill 候选；本地无 Vela skill，阶段 0 评估是否安装或自建 | 0 |
| 米坛社区 BandBBS | https://www.bandbbs.cn/threads/30832/ （VelaBlock 积木编辑器帖，社区入口示例） | 手环快应用社区：资源发布、避坑讨论；BandQQ 米坛资源页见 §5 | 0 起参考 |
| luming 快应用构建教程 | https://www.luming.cool/posts/2025/08/build-a-quick-app-for-vela-devices/ | 社区实操教程（后台调研时已核实） | 0–1 参考 |
| ResonaUI | https://github.com/MingChengNetworkStudio/ResonaUI/blob/HEAD/VelaDocs/features/system/battery.md （仓库 MingChengNetworkStudio/ResonaUI，内含 VelaDocs 接口文档副本） | Vela UI/文档类社区项目；具体组件可用性与许可证**未核实**，引用前先读其 README 与 LICENSE | 1 参考 |

## 4. 手机侧与移植工具链

| 资料 | 链接 | 用途 | 阶段 |
|---|---|---|---|
| 【官方】Chaquopy 仓库与安卓文档 | https://github.com/chaquo/chaquopy/blob/HEAD/product/runtime/docs/sphinx/android.rst | Python 嵌入安卓：当前文档支持 AGP 7.3.x–9.5.x、minSdk ≥24、arm64-v8a/x86_64、Python 3.10（默认）–3.15、仅 wheels；cryptography/websockets arm64 wheel 阶段 0 实测 | 0–1 |
| 【官方】Chaquopy 旧版文档页 | https://chaquo.com/chaquopy/doc/10.0/android.html | 旧版本口径，与现行文档有差异，引用时注意版本，阶段 0 以实测为准 | 0 |
| 【第三方】Miuix（Compose UI 库） | https://github.com/compose-miuix-ui/miuix | 手机同步器 UI（HyperOS 风格）；Apache-2.0，experimental；模块 miuix-ui / miuix-icons-symbol。注：搜索结果 URL 曾出现畸形，此链接由仓库名 compose-miuix-ui/miuix 构成，阶段 0 打开核实后再引用 | 1 |
| 【本地】miuix skill | `~/workspace/custom-skills/miuix/SKILL.md` | 本地 Miuix 使用说明；示例目标 0.9.5-rc08，与旧同步器 Miuix 0.3.0/1.4.15 有版本差，阶段 1 定版时对齐 | 1 |

## 5. 参考项目（同类快应用 + 同步器）【第三方，只参考不抄】

| 项目 | 链接 | 参考点 | 许可证/注意 | 阶段 |
|---|---|---|---|---|
| BandQQ 腕间信使 | https://github.com/gsjsjzhznsz/bandqq/blob/HEAD/README.md ；米坛 https://www.bandbbs.cn/resources/8014/ | 手环看/回消息、翻历史、收图的完整双端方案；单 main 分支构建期出多设备包、designWidth 对准物理屏、键盘全分支统一 NEORUAA 单组件；自动拉起 + 预通知策略；miuix 同步器与 DevTools | AGPL-3.0-only，**只可参考思路，代码不可抄入本项目**（除非本项目同协议，发布协议阶段 4 定） | 0–2 |
| HamKit | https://github.com/fuxue-linkong/HamKit | xms-wearable-lib 1.4 AAR（源自 open-vela 示例）、launchWearApp + 通知兜底、同包名同 keystore 要求实证 | 引用前查 LICENSE | 0–1 |
| band-remote 腕控 | https://github.com/Re-fanren/band-remote | 手环 9 能力边界实证（无 BLE/无网络、interconnect 唯一通道）、同 keystore 静默失败警告、右滑系统返回手势拦截、重连恢复状态机、通道不可用时本地模拟降级 | MIT | 0–1 |
| NEORUAA/Vela_input_method 开源键盘 | https://github.com/NEORUAA/Vela_input_method.git （clone 地址，见其 README） | 已定直接用的键盘组件：`components/` 拷入 src，词典路径 `/components/InputMethod/assets/dictionary/`（.txt JSON 词典），QWERTY+T9，中/英/日 | 代码 BSD-3-Clause / 词典 Apache-2.0，保留声明即可用 | 1 |
| MiNavigateRing | https://github.com/laizhixingxingdeli/MiNavigateRing | 通知拉起真机边界：息屏不亮屏、抬腕才看见（预期行为写入验收口径） | 引用前查 LICENSE | 0–1 |
| JSLab | https://github.com/cciccicu/JSLab | 手环上 JS 编辑/运行、声明式 UI API、Android/AstroBox 同步器、独立 rpk 打包签名；空间 JS 声明式组件集的同类参照 | GPL-3.0，只参考不抄 | 3 参考 |
| vela-nextcloud-talk | https://github.com/hanyixuanten/vela-nextcloud-talk | 纯 Vela JS 聊天客户端、Node ≥18 + aiot-toolkit 2.0.5 验证记录、屏幕条件预处理、Node 桌面测试 | 引用前查 LICENSE | 1 参考 |
| MiBandBox 手环百宝箱 | https://github.com/lkjhg10576/MiBandBox | 多设备包策略、发行门禁（release-gate）、模拟器已知限制记录（绘制区/坐标偏移/字体豆腐块） | MIT | 1、4 参考 |
| XiaomiVelaSimulator | https://github.com/Gsjsjzhznsz/XiaomiVelaSimulator | 安卓上 Vela QEMU 模拟、15 款设备模板、rpk 包体检查；容器外辅助验证候选 | 引用前查 LICENSE；搜索 URL 曾带畸形前缀，此为按仓库名构成，阶段 0 核实 | 0 参考 |
| Canopus 模块框架 | https://abox.run/en/docs/usage/canopus | **已决定不用模块**，仅留档说明排除理由；手环 9 在其可移植支持名单内，但路线已定纯快应用 | — | 不采用 |

## 6. 图标与视觉资源

| 资料 | 链接 | 用途 | 阶段 |
|---|---|---|---|
| 【第三方】Phosphor Icons 核心仓 | https://github.com/phosphor-icons/core | 主图标源：原始 SVG、六种字重、MIT；按约 32px 实际尺寸验收，糊了换 bold | 1 |
| Phosphor 官网仓 | https://github.com/phosphor-icons/homepage | 图标检索/预览 | 1 |
| Phosphor Web 包 | https://github.com/phosphor-icons/web | Web 字体版（手环端用 SVG 转图，此项仅检索参考） | 1 参考 |
| 【官方】Material Symbols Rounded 源 | https://github.com/google/material-design-icons | 补缺图标源（symbols/rounded），Apache-2.0 | 1 |

应用图标：内测用 Muse 官方图标，正式发布前更换（阶段 4）；图标来源已纠正为 Muse 风格，非 Microsoft。

## 7. 本地 Skill 清单【本地，2026-12-31 实查】

### 7.1 与本项目直接相关（custom-skills）

| Skill | 路径 | 用途 | 阶段 |
|---|---|---|---|
| miuix | `~/workspace/custom-skills/miuix/` | 手机同步器 UI | 1 |
| grilling / grill-me / grill-with-docs | `~/workspace/custom-skills/grilling/` 等 | 与辰星逐点讨论拍板（❓Qn + ➡️推荐格式） | 全程 |
| brainstorming / writing-plans / executing-plans | 同上目录 | 方案发散、计划编写与执行 | 全程 |
| subagent-driven-development / dispatching-parallel-agents | 同上 | 子代理分派开发 | 1 起 |
| test-driven-development / tdd | 同上 | 协议/片段格式等可测逻辑先行测试 | 0 起 |
| systematic-debugging / diagnosing-bugs | 同上 | 真机/模拟器故障定位 | 全程 |
| verification-before-completion | 同上 | 完成前证据核对，防幻觉报完成 | 全程 |
| code-review / requesting-code-review / receiving-code-review | 同上 | 代码审查闭环 | 1 起 |
| implement / implement-spec / to-spec / to-tickets / to-questionnaire | 同上 | 规格到工单的拆解 | 全程 |
| write_external_agent_task_brief | 同上 | 给外部 AI 的任务书格式（与《开发约束与流程》§6 配套） | 全程 |
| audit_repository_licenses | 同上 | 发布前许可证审计 | 4 |
| using-git-worktrees / finishing-a-development-branch | 同上 | 分支开发与收尾 | 1 起 |
| research / keenable | 同上 | 资料调研与搜索 | 全程 |
| handoff / wayfinder / prototype / teach / retro / triage | 同上 | 交接、探路、原型、复盘、问题分诊 | 按需 |
| adb-android-control / android-dual-display | 同上 | 手机服务器 ADB 等设备操作（真机环节辅助） | 按需 |
| mcp-services-guide | 同上 | MCP 服务接入说明（开发期工具） | 按需 |

### 7.2 系统 skill（/opt/muse/skills）中相关项

| Skill | 路径 | 用途 | 阶段 |
|---|---|---|---|
| documents | `/opt/muse/skills/documents/` | 文档读写规范 | 全程 |
| goals | `/opt/muse/skills/goals/` | 目标/待办数据口径理解 | 2 |
| wearables-comms | `/opt/muse/skills/wearables-comms/` | 可穿戴通信相关（阶段 0 读一遍确认适用范围） | 0 |
| wide-research | `/opt/muse/skills/wide-research/` | 大范围调研 | 按需 |
| muse-feedback / muse-early-access | 同上 | 向 Muse 团队反馈/早期访问（主聊天回复被替换问题已反馈，续报用） | 按需 |
| custom-connector-setup | 同上 | 需要新连接器时 | 按需 |

其余本地 skill（签到、服务器、游戏机器人、图片生成额度、语音唤醒等）与本项目无关，不列。

### 7.3 缺失与待建 skill

| 缺口 | 现状 | 计划 | 阶段 |
|---|---|---|---|
| 小米 Vela 快应用 skill | 本地不存在（已确认） | 评估 CheongSzesuen/vela-dev-skill + 离线文档仓，必要时自建项目 skill | 0 |
| 表盘 Lua skill | 本地不存在 | 第一版不做 Lua，不建 | — |
| 空间 JS 编写 skill + agent.md | 不存在 | 随《空间JS格式规范.md》定版后创建，下发约束 Muse 输出格式 | 3 |
| SDK 移植 skill | 不存在 | 阶段 0 验证结论沉淀后创建 | 0–1 |

## 8. 本地项目文档【本地】

| 文档 | 路径 | 用途 |
|---|---|---|
| 讨论原话存档 | `~/workspace/goals/muse-sdk/files/讨论原话存档.md` | 已定决定与原话依据，防上下文压缩错位 |
| 项目全面规划草案 | `~/workspace/goals/muse-sdk/files/项目全面规划草案.md` | 16:20 合并当日决定，第 12 节为决定汇总 |
| 开发方案讨论稿 | `~/workspace/goals/muse-sdk/files/开发方案讨论稿.md` | 早期方案讨论 |
| 现有项目研读报告 | `~/workspace/goals/muse-sdk/files/现有项目研读报告.md` | 腕上浏览器旧项目代码强度与教训（只参考，不跟随） |
| 手环后台与系统应用调研 | `~/workspace/goals/muse-sdk/files/手环后台与系统应用调研.md` | 后台路线、serviceclient、通知拉起的调研依据 |
| 开发总文档 | `~/workspace/goals/muse-sdk/files/开发总文档.md` | 阶段 0–4 与功能实现要点 |
| 开发约束与流程 | `~/workspace/goals/muse-sdk/files/开发约束与流程.md` | 硬约束、测试验收、任务分派、禁止事项 |
| 空间JS格式规范 | `~/workspace/goals/muse-sdk/files/空间JS格式规范.md` | 空间 JS 组件集与格式（2026-12-31 新增，阶段 3 前定版） |
| 腕上浏览器手册 | `~/workspace/goals/muse-sdk/hidden_files/wrist-reference/`（README + 01-features 至 07-issues） | 旧项目手册；04-wire 仅作背景，禁止复刻其协议 |
| Muse 手机客户端截图 | `~/workspace/goals/muse-sdk/hidden_files/muse-screenshots/`（13 张） | 手环可实现功能的界面依据（侧边栏无头像状态等已对照核实） |

阅读器源码基线：远程仓代码落后于已发布包，基线由辰星之后提供，**未核实/待提供**，阶段 3 文件阅读开工前必须拿到。

## 9. 未核实清单汇总（与《开发总文档》《开发约束与流程》一致）

1. SDK 实际接口面：批准事件、历史/文件读取范围、会话列表——阶段 0 第 1 项。
2. Chaquopy + cryptography/websockets arm64 wheel 可用性、APK 体积——阶段 0 第 2 项。
3. interconnect 单条消息上限、真实吞吐对 20KB/s 预算复测、辰星具体固件通知拉起行为、serviceclient 手环 9 支持——阶段 0 第 3 项。
4. 字体覆盖表、400 字/段真机表现、图标字重——阶段 0 第 4 项。
5. 阅读器源码基线（辰星提供）、包名/签名/应用名、定时任务可写性（默认只读）、多设备顺序与发布协议。
6. 空间 JS 组件集与大小上限定版（《空间JS格式规范.md》已起草，阶段 3 前定）。
7. 图片压缩规格/缓存上限、心跳参数、缓存清理数值——实测决定。
8. Miuix 与 XiaomiVelaSimulator 两条按仓库名构成的链接，阶段 0 打开核实；ResonaUI 组件可用性与许可证未核实。
9. 「主动消息」震动口径记录理解（只有批准震）待辰星确认。
