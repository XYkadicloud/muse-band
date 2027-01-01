# PROGRESS

> 更新时间：2027-01-01 09:05 UTC（续跑 · 真实 SDK 打包 + BLE 配对 + Miuix UI 重写 + 两端同签名，CI 全绿）

## 本轮续跑状态（2027-01-01）

- [x] 真实 Muse Gadgets SDK 原样 vendor 到 `android/app/src/main/python/musegadget`（48 py + data + LICENSE，Apache-2.0）；新增 `muse_sync/sdk_env.py`、`muse_sync/pairing.py`；`bridge.py` 增配对/token 接口；`sdk_adapter.py` 修正主聊天 `main→None` 与 `MuseTurn` 对齐。
- [x] Android BLE 外设配对：`bluetooth/BleTransport.kt`、`BluetoothName.kt`、`PairingMessages.kt`；Manifest 补 `BLUETOOTH_ADVERTISE` 等权限；前台服务新增 `ACTION_START_PAIRING/STOP_PAIRING` 与配对状态；MainActivity 恢复适配器名称。
- [x] 同步器 UI 按 Miuix 规范重写（`ui/SyncScreen.kt`）：Scaffold+TopAppBar 折叠、LazyColumn、SmallTitle+Card、SwitchPreference/BasicComponent/TextField/Button/TabRowWithContour；新增「设备配对」区（BLE 名/配对状态/Token 密文输入/开始停止配对/权限请求）；状态与动作解耦（`SyncScreen(state, actions)` + `SyncActions`）。
- [x] 两端同签名：`tools/signing/make_dev_signing.sh`、`verify_signing.py`、README、`docs/签名对齐.md`；密钥生成到仓库外 `/root/muse-band/signing` 并上传 GitHub Actions secrets（名称记录在文档，值未入库）；CI 还原签名、校验 RPK/APK 证书一致并清理。
- [x] Robolectric 无头截图测试 `SyncScreenScreenshotTest.kt`（4 场景：未连接/已连接+批准/配对中/深色），CI 上传 `ui-screenshots`。
- [x] CI 构建与截图自查：`ci-tests`（run 53115946059，5aa0bff）、`build-vela-rpk`（run 53115946086，5aa0bff）、`build-android-apk`（run 53116393203，77f0fa9）全部成功。
- [ ] 真机验收（真实互联/同签名互通/BLE 配对/联网往返）仍无法在容器完成，明确标注未验收。

### CI 结果与产物（2027-01-01）

- JVM 单测 27 项全过（含 Robolectric 无头截图 5 项：4 场景 + 1 滚动区块场景）；Python 93 项、Node 43 项全过。
- 无头截图 8 张（`ui-screenshots`，备份 `/root/muse-band/artifacts/ui-screenshots/`）：`01-disconnected-unpaired`、`02-connected-paired-approval`、`03-pairing-busy`、`04-dark-connected`、`05-pairing-section`、`06-appearance-section`、`07-approvals-section`、`08-logs-section`；已逐张目视检查（Miuix 浅/深色、配对/Token/主题/批准/日志/诊断/未验收区，修复未验收卡片宽度）。
- APK：`55,626,390` B / 182 entries / SHA-256 `c75e8f0e46d86898166e6310a515f0afa4ff637db94b829954913e6c91f4a8bb`；证书 SHA-256 `1c4cac7f425df062c79373a6075b4f293365f0cdcaccef551c6bbe89203c3817`。
- RPK normal：`962,094` B / SHA-256 `8067fd26939f09d6d492b72e4031d438895e2604a4f48ec660fbf584f23eee53`；JSC：`938,963` B / SHA-256 `f802fa351945d97eeab2e6e630b2a6a416a7f130e78b2bd26c4cb97035386938`；两者证书指纹与 APK 一致（`signing-verify.txt` PASS）。
- 修复的 CI 问题：Python 3.12 job 补装 `cryptography/websockets/certifi`；`verify_signing.py` 兼容 JSC 构建 `hash.json` 中 `.js→.jsc` 替换；APK 证书解析在 apksigner 输出格式变化时回退内置 v2/v3 解析。

### 本地验证

- Python 单测 93 项全过（66 旧 + 27 新：sdk_env、pairing token/状态、真实 SDK 导入/Service 构造、MuseTurn 对齐、主聊天映射）；Node 43 项全过。
- 签名脚本本地生成测试 p12/pem 并通过 `verify_signing.py` 正反例自测；两个 workflow YAML 语法校验通过。
- 容器无 JDK/Android SDK/真机：Kotlin 编译、Robolectric 截图、真实 Actions 构建待 CI 结果。


> 更新时间：2027-01-01 06:00 UTC（续跑完成 · Android CI 修复并产出 APK，后端端到端补测与文档收口）

## 总体状态

- [x] 读取 TASK.md / docs / skills / 原型截图，确认工作目录
- [x] UI 浏览器高保真预览（26 场景）+ 截图自查一轮 + 交互回归 17 项（`node tools/test_preview.cjs` 全过）
- [x] 图标：Phosphor bold 1008 个；应用图标为 Muse 官方手机客户端原图标（手环 192/96、Android mipmap 48–192）
- [x] 阶段 UI：Vela 快应用单页状态机 + 键盘组件 + normal/JSC rpk 构建成功（CI `build-vela-rpk`，run 53087567952）
- [x] 阶段 后端：协议 v1 文档/向量 + Python 协议服务端/预处理/缓存/空间校验/SDK 适配/桥接 + 端到端补测（66 项 Python、43 项 Node 全过）
- [x] 阶段 Android：修复 CI SDK 安装与 Kotlin 编译错误；`build-android-apk` 成功（JVM 单测 17 项，debug APK 54,743,199 B，SHA-256 `4702f171f83b0555dbcb2d71e450a1e834f045e5f98989b748fd7196d4b726bd`）
- [ ] 阶段 真实互联：明确标注未验收（容器无真机/蓝牙/运动健康/SDK 安装包）
- [x] 推送 GitHub + 交付文档收口（`docs/交付说明.md`、`docs/SDK接口核查.md`、`docs/Android构建.md`、`docs/UI验收记录.md`）

## 本轮完成（2027-01-01）

### Android CI 修复

1. `71d786b`：`android-actions/setup-android@v3` 内部执行已下架的 `sdkmanager tools` 导致失败；改为定位 ubuntu-latest 预装 `cmdline-tools` 的 `sdkmanager` 直接装 `platforms;android-37.2`、`build-tools;37.0.0`、`platform-tools`。
2. `7983745`：`PythonBridge.kt:263` 可空 `PyObject?` 调用（`UNSAFE_CALL`）改为空值提前返回。
3. `86fd66f` / `9aedf88` / `b8e9999`：后端缺陷修复与测试（见下），最终 CI run 53096518102（`b8e9999`）成功：
   - JVM 单测 17 项全过；APK 54,743,199 B / 181 entries；arm64-v8a + x86_64 原生库、Chaquopy `app.imy` 均打包。
   - `ci-tests` run 53096518075 成功（Node 43 + Python 66，Python 3.12 无 Pillow 环境通过）。

### 后端修复与新增测试

- 新增 `android/app/src/main/python/tests/test_server_bridge.py`（8 项）：假手环↔`PhoneSyncServer`↔`FakeSdk`↔`MuseSyncBridge` 端到端：
  - 小消息往返 + 状态流 + 字节/帧计数增量 + 诊断脱敏 + 重复 `clientMsgId` 幂等；
  - 长回复分片（`chunksSent>0`）+ 段落 ≤400 字 + `code_req` 分页拉取；
  - 历史 20 条分页 + `beforeTs` 上一页；
  - 批准：手环/手机/超时默认拒绝/幂等/`band.ask` 退路；
  - 主题/头像同步、数据板块 full/delta/removedIds/陈旧拒绝、空间校验、断线重连 `sync/sync_ack` 对账、空间 `action message`；
  - 桥接 JSON 契约与持久化、真 SDK 路径批准结果经聊天回传。
- 修复：`_LocalTurn.complete()` ack 后过早完成导致空回复；`_register_approval` 未同步 adapter pending 导致 `resolve_approval` unknown；头像字节未压缩/Pillow 缺失异常（现 Pillow 存在压 50×50，缺失安全降级原图）；真 SDK 路径启用 `relay_approval_via_chat`。

### 产物与文档

- 产物备份 `/root/muse-band/artifacts/`：
  - `app-debug.apk` 54,743,199 B / SHA-256 `4702f171f83b0555dbcb2d71e450a1e834f045e5f98989b748fd7196d4b726bd`
  - `muse-band-normal.rpk` 964,113 B / SHA-256 `25cdc15e10c93db72c488c4c9947cd6dc828260be3b5c5ab5f7bc6a8546fd6fe`
  - `muse-band-jsc.rpk` 940,999 B / SHA-256 `6485da61cabdda27f00349e2a57ad4883c31ddbbd8667557bcee31bfe5630cb6`
- 新增/更新文档：`docs/SDK接口核查.md`（新）、`docs/交付说明.md`（新）、`docs/Android构建.md`（实际 CI 结果）、`docs/UI验收记录.md`（Vela 构建结果引用）、`README.md`、`PROGRESS.md`。

## 未验收 / 待真机（不得声称通过）

- 真实小米手环 9 ↔ 运动健康 ↔ 手机同步器 interconnect 链路；两端同签名打包（当前 debug 签名不一致会静默不通）。
- `xms-wearable-lib` 真机行为（AAR 未随仓库提供，反射不可用时降级 NoopTransport）：建连/收发、NotifyApi 通知震动、launchWearApp。
- 真实 `musegadget` SDK 未打包进 APK：启动失败自动降级 FakeSdk；真实配对/会话/消息/历史/文件/批准回传未验证；Android BLE 配对未实现（Linux 配对状态文件拷贝路线未验证）。
- 通知强震/锁屏息屏、MIUI/HyperOS 保活/Doze、真机内存/字体/圆角/PNG 透明/滚动性能/键盘耗时。
- Vela 模拟器容器不可用；Android Miuix UI 未做模拟器/无头截图；真机渲染均未验收。
- 头像 50×50 压缩依赖 Pillow，APK 未打包 Pillow → 真机当前降级保留原图（后续 Kotlin Bitmap 压缩或引入 wheel）。
- 安全/Keystore、包名/签名定版、多机型、发布许可证留待阶段 4。

## 断点/决定

- 包名临时统一 `com.museband.app`（两端一致；定版后一次性改）；调试签名一致性待真机阶段处理。
- 手环首次无缓存时以 `mock-data.js` 示例填充界面，真实连接后由手机下发覆盖；是否保留由辰星定。
- 协议临时参数（`maxDirectBytes=900`、心跳/重传阈值等）为待真机复测值，帧结构不再变。
- 账号/模型：本次使用反代理积分档 `global:deepseek-v4.1-flash-sg` 续跑，未轮切免费账号；未遇到 429/503/积分不足。
