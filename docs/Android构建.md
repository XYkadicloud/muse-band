# Android 同步器构建说明（Kotlin + Compose + Miuix + Chaquopy）

> 编写时间：2027-01-01
> 目录：`android/`；工作流：`.github/workflows/android.yml`
> 当前状态：**GitHub Actions 已实际构建成功（run 53096518102，提交 `b8e9999`）：JVM 单测 17 项全过，`assembleDebug` 产出 54,743,199 字节 debug APK（SHA-256 `4702f171f83b0555dbcb2d71e450a1e834f045e5f98989b748fd7196d4b726bd`），arm64-v8a / x86_64 原生库与 Chaquopy Python 资产均已打包。容器内仍无 JDK/Android SDK/Gradle，未在真机/模拟器运行**。

## 1. 版本选型与依据

| 组件 | 版本 | 依据 / 原因 |
|---|---|---|
| Gradle | 9.9.4 | Miuix 仓库 `gradle/wrapper/gradle-wrapper.properties` 使用 9.9.4；`services.gradle.org/versions/current` 当前稳定版即 9.9.4 |
| AGP | 9.5.3 | Miuix 仓库 `gradle/libs.versions.toml` 中 `agp = "9.5.3"`；AGP 9 启用内置 Kotlin（无需再应用 `org.jetbrains.kotlin.android`） |
| Kotlin | 2.5.0（经 `org.jetbrains.kotlin.plugin.compose` 2.5.0 引入） | Miuix `libs.versions.toml` 中 `kotlin = "2.5.0"`；`compose-compiler-gradle-plugin:2.5.0` 的 POM 依赖 `kotlin-gradle-plugin:2.5.0`，在插件类路径上把 AGP 9.5 默认的 KGP 2.2.10 升级到 2.5.0（与 Miuix example 同款做法） |
| Compose | 由 Miuix 传递引入 `org.jetbrains.compose.foundation:foundation-android:1.13.0`；`androidx.activity:activity-compose:1.13.1` | Miuix 0.9.5-rc08 POM 依赖 CMP 1.13.0；activity 版本取自 Miuix `libs.versions.toml` 的 `androidx-activity = "1.13.1"` |
| Miuix | `top.yukonga.miuix.kmp:miuix-ui-android:0.9.5-rc08` | Maven Central metadata 最新版为 0.9.5-rc08；其 AAR `aar-metadata.properties` 要求 `minCompileSdk=37`、`minCompileMinorSdk=2`；与 Miuix 自身构建链（AGP 9.5.3 / Kotlin 2.5.0 / Gradle 9.9.4）完全对齐。0.9.0 同样要求 minCompileSdk=37 但依赖更旧的 Kotlin 2.3.20 / CMP 1.10.3，故不选 |
| compileSdk / targetSdk | 37.2（`compileSdk { version = release(37) { minorApiLevel = 2 } }`）/ 37 | Miuix 0.9.5-rc08 AAR 元数据强制要求 37.2；Google SDK 仓库存在 `platforms;android-37.2` 与 `build-tools;37.0.0` |
| buildTools | 37.0.0 | 与 Miuix `BuildConfig.BUILD_TOOLS_VERSION` 一致 |
| minSdk | 27 | 项目约束（`docs/开发约束与流程.md` 旧工具链快照 min 27），且满足 Chaquopy 17.2 要求 ≥24 |
| Chaquopy | 17.2.0 | Maven Central 最新版；官方文档版本表：Python 3.10–3.15、AGP 7.3–9.5、minSdk ≥24、支持 arm64-v8a / x86_64 |
| Python | 3.12（`chaquopy.defaultConfig.version = "3.12"`，CI 用 `actions/setup-python@v5` 安装同小版本） | Chaquopy 17.2 支持；Chaquopy 包仓库 `https://chaquo.com/pypi-13.1/` 存在 `cryptography-42.0.8-0-cp312-cp312-android_24_arm64_v8a.whl` / `x86_64` 及 `cffi-1.17.1-1-cp312-cp312-android_24_arm64_v8a.whl` / `x86_64`；`websockets` 17.4 在 PyPI 有 `py3-none-any` 纯 Python wheel（要求 Python ≥3.11） |
| Python 依赖 | `cryptography==42.0.8`（固定版本）+ `websockets` | 固定 cryptography：PyPI 最新 51.x 无 Android wheel，若放开版本会触发源码编译（需 Rust/OpenSSL）导致构建失败；42.0.8 是 Chaquopy 仓库中 cp312 Android 最高版本。不打包 sounddevice / wakeword 等音频依赖 |
| ABI | arm64-v8a + x86_64 | 真机 arm64-v8a；x86_64 供模拟器（Chaquopy 要求显式 `abiFilters`；Python 3.12 仅 64 位） |
| 测试 | JUnit 4.13.2（纯 JVM） | 不引入 Robolectric，降低 CI 编译/依赖风险；UI 无头截图与模拟器未做 |
| JDK | 21（CI Temurin） | 项目约束旧工具链 JDK 21；AGP 9.5 / Gradle 9.9 兼容 |

说明：AGP 9 内置 Kotlin 模式下 `app/build.gradle.kts` **不应用** `org.jetbrains.kotlin.android`（应用会报 `The 'org.jetbrains.kotlin.android' plugin is no longer required ... since AGP 9.0`）。Kotlin jvmTarget 通过 `kotlin { compilerOptions { jvmTarget.set(JvmTarget.JVM_17) } }` 设为 17，与 `compileOptions` 对齐（AGP 文档说明内置 Kotlin 的 jvmTarget 默认跟随 `targetCompatibility`）。

## 2. 工程结构

```
android/
├── settings.gradle.kts / build.gradle.kts / gradle.properties
├── gradle/wrapper/gradle-wrapper.properties      # 仅提交 properties（Gradle 9.9.4），不提交二进制 jar
├── .gitignore
└── app/
    ├── build.gradle.kts                          # AGP 9.5.3 + Chaquopy 17.2.0 + compose plugin 2.5.0
    └── src/
        ├── main/
        │   ├── AndroidManifest.xml
        │   ├── java/com/museband/app/
        │   │   ├── MainActivity.kt
        │   │   ├── SyncStateStore.kt
        │   │   ├── core/                         # 纯 Kotlin 逻辑（可 JVM 单测）
        │   │   │   ├── ThemeColorValidator.kt
        │   │   │   ├── DiagnosticSanitizer.kt
        │   │   │   ├── SyncModels.kt
        │   │   │   └── SyncReducer.kt
        │   │   ├── data/SyncPrefs.kt
        │   │   ├── bridge/PythonBridge.kt        # Chaquopy 动态调用封装
        │   │   ├── transport/
        │   │   │   ├── InterconnectTransport.kt  # 接口 + NoopTransport + LocalLoopbackTransport + 工厂
        │   │   │   └── XmsWearableTransport.kt   # xms-wearable-lib 反射探测（AAR 未随仓库提供）
        │   │   ├── notification/
        │   │   │   ├── NotificationHelper.kt
        │   │   │   ├── ApprovalNotifier.kt
        │   │   │   └── ApprovalActionReceiver.kt
        │   │   ├── service/SyncForegroundService.kt
        │   │   ├── ui/SyncScreen.kt              # Miuix UI
        │   │   └── util/
        │   │       ├── BatteryOptimizationHelper.kt
        │   │       └── WearAppLauncher.kt        # launchWearApp / xms NotifyApi 反射封装
        │   ├── res/                              # 官方 Muse 图标 mipmap（48–192px）、主题、通知小图标
        │   └── python/muse_sync/                 # 由后端子代理负责，本代理未修改；Chaquopy 打包入口
        └── test/java/com/museband/app/core/      # JVM 单测（4 个测试类）
```

Chaquopy 配置：`chaquopy { defaultConfig { version = "3.12"; pip { install("cryptography==42.0.8"); install("websockets") } }; sourceSets { getByName("main") { setSrcDirs(listOf("src/main/python")) } } }`。

## 3. 已实现功能与页面

### 3.1 Miuix UI（单页，`MainActivity` + `SyncScreen`）
- 入口 `MainActivity`：`ComponentActivity` + `enableEdgeToEdge()` + `MiuixTheme(controller = ThemeController(ColorSchemeMode.System))`（浅色/深色跟随系统）；Android 13+ 请求 `POST_NOTIFICATIONS`。
- 组件：`MiuixTheme`、`Scaffold`、`TopAppBar`、`Card`、`Button`、`Switch`、`TextField`、`Text`、`SmallTitle`（Miuix 0.9.5-rc08 无 `RegularText`，正文使用 `MiuixTheme.textStyles.*`）。
- 页面区块：
  1. **同步服务 / 连接状态**：服务开关（启动/停止前台服务）、连接状态（已连接/未连接/连接中/异常，未连接红色）、传输通道名、配对状态、Python 桥接就绪状态与提示、SDK 模式（real/fake）、协议 stats、最后活动时间、本地回环调试开关（仅服务停止时可切换，下次启动生效）。
  2. **外观同步**：`#rrggbb` 输入框 + 正则校验 + 7 个预设色点 + 保存（写入私有 `SharedPreferences` 并通知服务调用 bridge `set_theme_color`）；显示当前主题色、助手名、头像版本（avatarRev）、主题版本；不做模型选择 / 人设编辑 / 激活核验。
  3. **电池白名单**：说明文案 + 打开系统电池优化设置（`ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS` → 应用详情 → `ACTION_SETTINGS` 逐级降级）；不申请 `REQUEST_IGNORE_BATTERY_OPTIMIZATIONS` 特殊权限。
  4. **待处理批准**：展示 bridge 下发的 `approval_req`（标题/详情/选项按钮 允许/始终允许/仅这次/拒绝），点击后经服务调用 `submit_approval` 并撤销通知；无批准历史。
  5. **活动日志（脱敏）**：方向（TX/RX/SYS）/ 类型 / 字节 / 时延 / 时间；过滤（全部/接收/发送）、清空；最多 200 条；不记录聊天正文、批准详情、头像 base64、token。
  6. **连接诊断（脱敏）**：显示 bridge `diagnostics()` 事件经 `DiagnosticSanitizer` 白名单过滤后的方向/类型/字节/时延（最多 40 条，UI 展示最近 20 条），原始 `dir/id/stage/content/avatar_base64/token` 等字段不展示。
  7. **未验收项提示**页脚。

### 3.2 前台服务（`SyncForegroundService`）
- 通知渠道：`muse_sync_service`（低重要性常驻，显示连接状态，带「停止」action）、`muse_approval`（高重要性强震）、`muse_message`（低重要性静默）。
- `onStartCommand` 首先 `startForeground`（Android 14+ 用 `ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE`，Manifest 声明 `FOREGROUND_SERVICE_SPECIAL_USE` 与 `PROPERTY_SPECIAL_USE_FGS_SUBTYPE`），5 秒内进入前台。
- 启动流程：选择传输（本地回环调试或 `XmsWearableTransport`→不可用则 `NoopTransport`）→ 在 IO 协程启动 `PythonBridge`（`Python.start(AndroidPlatform)`）→ 调用 bridge `start(on_outgoing, on_event)` → 应用已保存主题色 → `on_band_connected()`（传输可用时）。
- 轮询（1.5s）：`status_json` / `diagnostics_json` / `drain_events`（回调失败时的兜底），解析状态、待批准、主题/头像版本，更新脱敏日志与通知。
- 入站帧：传输 `onFrame` → `bridge.on_incoming(raw)`，日志仅提取协议帧 `type`（不记录正文）；出站帧：bridge `on_outgoing(raw)` → `transport.send(raw)`。
- 批准动作：`submitApproval(context, id, decision)` 启动/通知服务，等待桥接就绪后调用 `bridge.submit_approval(id, decision, "phone")`，撤销通知；本地已处理 id 集合避免轮询期间重复提醒。
- 所有 Python / 反射调用均 try/catch 容错；Python 未就绪或异常时服务保持运行，UI 显示「未连接 / 桥接未就绪」。

### 3.3 Python 桥接（`PythonBridge`）
与后端已落盘的 `android/app/src/main/python/muse_sync/bridge.py` 契约对齐：
- 构造：`MuseSyncBridge(state_dir=..., sdk_token_path=..., fake_sdk=..., host_provider=...)`（关键字参数；构造失败时依次降级 `(state_dir)` / `()` / `create_bridge()`）。
- 环境变量：`MUSEGADGET_STATE_DIR` 指向应用私有目录 `files/muse_sync`（`mkdirs` 创建）；token 路径为私有目录下 `sdk_token`，由 SDK 自行读取，Kotlin 不读取/不记录/不写日志；无任何密钥进仓库。
- 调用：`start(on_outgoing, on_event)`（`java.util.function.Consumer` 实现 Java 函数式接口，Chaquopy 文档允许 Python 以 `()` 调用）、`stop`、`on_incoming`、`on_band_connected`、`status_json`/`status`、`diagnostics_json`/`diagnostics`、`drain_events`、`set_theme_color`、`submit_approval`。
- `on_outgoing` / `on_event` 经 `Consumer` 回调；`on_event` 的 Python dict 用 `json.dumps` 转 JSON 字符串；若回调转换失败，Python 侧会吞掉异常且事件仍进入 `drain_events` 队列，服务轮询兜底。
- 真机 SDK：先以 `fake_sdk=False` 启动（延迟 import `musegadget`）；当前仓库未打包 `musegadget` SDK，若启动抛 `SdkUnavailableError`，自动降级 `fake_sdk=True`（FakeSdk）使 UI/协议演示可用，状态 `sdkMode=fake` 且 UI 显示桥接提示「未找到 musegadget SDK，已降级 FakeSdk（真机 SDK 同步未验收）」。
- `device.health`：通过 `host_provider` 在 Python 侧构造真实 `dict`，返回手机电量（`BatteryManager`）、网络类型（`ConnectivityManager`，需 `ACCESS_NETWORK_STATE`）、手环连接（bridge 覆盖为 `_band_connected`）。

### 3.4 传输与通知
- `InterconnectTransport`：仅收发字符串帧，协议逻辑不重写。
- `XmsWearableTransport`：运行期反射探测候选入口类（`com.xiaomi.xms.wearable.Wearable` 等）并尝试 `getInstance` / `sendMessage|sendData|send`；**仓库未随附 xms-wearable-lib AAR**，类不存在时 `isAvailable()=false`，工厂降级 `NoopTransport`，UI 显示「未连接：未安装穿戴组件 xms-wearable-lib（真机未验收）」。
- `LocalLoopbackTransport`：本地回环调试（不自动回声；提供 `simulateIncoming()` 供测试/演示注入帧）。
- `ApprovalNotifier`：批准通知仅通知一次（去重），本地 `NotificationManager` 高优先级 + 强震 pattern（0,600,200,600,200,600）+ 允许/拒绝 action；先尝试反射 xms `NotifyApi`（不可用/失败静默降级本地通知）；点击通知尝试 `WearAppLauncher` 拉起 `com.miui.health`/`com.xiaomi.wearable` 启动页，失败落到 `MainActivity`；`approval_done`/处理完成即撤销通知。普通消息通知渠道静默不震动。
- Manifest 权限：`FOREGROUND_SERVICE`、`FOREGROUND_SERVICE_SPECIAL_USE`、`POST_NOTIFICATIONS`、`INTERNET`、`ACCESS_NETWORK_STATE`、`BLUETOOTH_CONNECT`、`BLUETOOTH_SCAN`（neverForLocation）、`VIBRATE`；`queries` 声明 `com.miui.health`、`com.xiaomi.wearable`；`usesCleartextTraffic="false"`、`allowBackup="false"`；不申请无关特殊权限。包名 `com.museband.app` 与 `band/src/manifest.json` 一致。
- 应用图标：`tools/icons/muse_app_icon_1024.png`（官方 Muse 图标）用 Pillow 生成 `mipmap-mdpi..xxxhdpi` 的 `ic_launcher.png` / `ic_launcher_round.png`（48/72/96/144/192）；通知小图标为白色 vector `ic_stat_muse.xml`。

## 4. JVM 单元测试

位于 `android/app/src/test/java/com/museband/app/core/`：
- `ThemeColorValidatorTest`：合法 `#rrggbb` 规范化/大小写/空白、拒绝 3/7/8 位与非法字符、预设色合法。
- `DiagnosticSanitizerTest`：只提取白名单字段（支持后端实际字段 `dir`/`latencyMs` 与 `direction`/`latency_ms`），丢弃 `content`/`preview`/`avatar_base64`/`token`/`id`；方向归一化、类型字符清洗与截断、bytes/latency 截断；无白名单字段返回 null；事件数量上限。
- `ActivityLogFormattingTest`：诊断事件格式化（含/不含时延、SYS 方向）与脱敏断言。
- `SyncReducerTest`：服务开关与连接状态机（CONNECTING→CONNECTED→停止回 DISCONNECTED）、配对/主题/助手元数据、批准幂等与解决、活动日志 200 条上限与最后活动时间、日志过滤（all/in/out）、清空、诊断更新与本地回环开关。

CI 执行 `gradle testDebugUnitTest assembleDebug --stacktrace --no-daemon --console=plain`。

## 5. GitHub Actions 工作流

文件：`.github/workflows/android.yml`
- 触发：`push`（`android/**`、`.github/workflows/android.yml`）、`workflow_dispatch`。
- Runner：`ubuntu-latest`；`permissions: contents: read`。
- 步骤：`actions/checkout@v4` → `actions/setup-java@v4`（temurin 21）→ `actions/setup-python@v5`（3.12，供 Chaquopy buildPython/pip）→ 定位 ubuntu-latest 预装 `cmdline-tools` 的 `sdkmanager`，安装 `platforms;android-37.2`、`build-tools;37.0.0`、`platform-tools`（**不再使用 `android-actions/setup-android@v3`**：其内部执行已下架的 `sdkmanager tools`，在 ced047b 上导致 CI 失败）→ `gradle/actions/setup-gradle@v4`（Gradle 9.9.4）→ 检查 `app/src/main/python/muse_sync` 与 `bridge.py` 存在 → 在 `android/` 运行 `gradle testDebugUnitTest assembleDebug --stacktrace --no-daemon --console=plain` → 核对 APK（存在、大小、sha256、`aapt2 dump badging` 包名 `com.museband.app`、zip 内含 `lib/arm64-v8a/*.so`、chaquopy 条目、Python 资源）→ 上传 APK artifact（`muse-sync-debug-apk`）与测试报告（`android-test-reports`，`if: always()`）。
- 产物路径：`android/app/build/outputs/apk/debug/app-debug.apk`。
- **CI 实测结果（2027-01-01，run 53096518102 / 提交 b8e9999）**：
  - JVM 单测：17 项（ActivityLogFormatting 3 / DiagnosticSanitizer 5 / SyncReducer 6 / ThemeColorValidator 3），failures 0、errors 0。
  - APK：`54,743,199` 字节，181 entries，SHA-256 `4702f171f83b0555dbcb2d71e450a1e834f045e5f98989b748fd7196d4b726bd`；`package: name='com.museband.app' versionCode='1' versionName='1.0.0'`，`targetSdkVersion:'37'`，`application-label:'Muse 同步器'`；`arm64-v8a` 与 `x86_64` 原生库均存在，`assets/chaquopy/app.imy` 等 Python 资产存在。
  - 历史修复：`71d786b` 修复 SDK 安装步骤；`7983745` 修复 `PythonBridge.kt:263` 可空 `PyObject?` 调用（`UNSAFE_CALL`）。
- **最新 CI 实测结果（2027-01-01 续跑，run 53116393203 / 提交 77f0fa9）**：
  - 真实 `musegadget` SDK（54 文件）随 Chaquopy 打包；`muse_sync/pairing.py`、`sdk_env.py`、BLE 配对 Kotlin 模块、Miuix UI 重写均编译通过。
  - JVM 单测 27 项（含 Robolectric 4.18.1 + Compose 截图测试 5 项）全过；CI 上传 `ui-screenshots`（8 张 PNG）与 `android-test-reports`。
  - 同签名：`MUSE_KEYSTORE_*` 注入的 PKCS12 签出 debug APK；`verify_signing.py --check-apk` PASS，证书 SHA-256 `1c4cac7f425df062c79373a6075b4f293365f0cdcaccef551c6bbe89203c3817`，与 Vela RPK 一致。
  - APK：`55,626,390` B / 182 entries / SHA-256 `c75e8f0e46d86898166e6310a515f0afa4ff637db94b829954913e6c91f4a8bb`；包名/版本/arm64/x86_64/Chaquopy 资产检查通过。
  - Manifest 新增 `BLUETOOTH_ADVERTISE`、`BLUETOOTH`/`BLUETOOTH_ADMIN`（maxSdk 30）、`uses-feature bluetooth_le`；Robolectric 测试配置见 `build.gradle.kts`。

## 6. 已做的本地静态校验（无 JDK/Android SDK/Gradle）

- 容器工具链确认：`which java gradle kotlinc sdkmanager` 均不存在（exit 1），未在容器内安装或尝试编译。
- XML：`AndroidManifest.xml`、`strings.xml`、`themes.xml`、`values-night/themes.xml`、`ic_stat_muse.xml` 全部 `xml.etree.ElementTree` 解析通过。
- 图标：9 个 mipmap PNG 尺寸/模式核对通过（48–192px RGBA）。
- Kotlin：所有 `.kt` 括号/花括号配对检查通过；本地包 import 引用检查无缺失（`SyncApp` 为顶层函数）；Miuix 组件/主题 API 与 `/tmp/miuix-src` 源码逐项核对（`MiuixTheme(controller=...)`、`ThemeController`、`Scaffold`、`TopAppBar(expandable=...)`、`Card`、`Button`、`ButtonDefaults.buttonColorsPrimary/buttonColors`、`Switch`、`TextField(String)`、`Text`、`SmallTitle`、`TextStyles` 字段、`Colors` 字段）。
- 依赖元数据核对：Miuix 0.9.0/0.9.5-rc08 POM 与 AAR `aar-metadata.properties`（minCompileSdk=37/37.2）、Chaquopy 17.2.0 文档兼容表与 Maven metadata、`compose-compiler-gradle-plugin:2.5.0` POM、AGP 9.5.3 POM、Android SDK 仓库存在 `platforms;android-37.2` / `build-tools;37.0.0`、Chaquopy 包仓库 cp312 Android wheel（cryptography 42.0.8、cffi 1.17.1）、PyPI websockets 17.4 纯 Python wheel。
- 桥接契约冒烟（容器 Python 3.13，仅验证后端 bridge，不代表 Android 运行）：`MuseSyncBridge(state_dir=..., fake_sdk=True, host_provider=...)` 可构造，`start/status_json/diagnostics_json/drain_events/set_theme_color/submit_approval/on_band_connected/stop` 方法齐全；后端 66 个 Python 单测通过（含 `test_server_bridge.py` 的假手环↔服务端↔FakeSdk 往返/分片/历史/批准/主题/数据通道/桥接契约测试；`python3 -m unittest discover -s android/app/src/main/python/tests -v`），CI `ci-tests` 在 Python 3.12 无 Pillow 环境同样通过。
- 工作流：无 tab、缩进为 2 的倍数、关键 action/命令存在性检查通过（容器无 PyYAML，未做完整 YAML 解析）。

## 7. 未验收项（明确未做，不声称通过）

- 真实小米手环 9 ↔ 手机 interconnect 链路（容器无真机/无蓝牙/无小米运动健康）；两端包名一致但**调试签名一致性未验证**（interconnect 要求两端同签名，调试包默认签名不同会静默不通）。
- `xms-wearable-lib` AAR 未随仓库提供：`XmsWearableTransport` 的反射类名/方法名未与真实 AAR 核对；真机建连/收发、`NotifyApi` 系统通知与震动、`launchWearApp` 拉起手环页均未验收。
- 批准通知强震强度、锁屏/息屏行为、通知按钮在后台限制下的可用性未验收。
- 前台服务在 MIUI/HyperOS 后台策略、电池白名单、Doze 下的保活与重连未验收。
- 真机内存/启动耗时/Chaquopy arm64 Python 3.12 + cryptography/cffi 运行时加载未实测（仅核对 wheel 存在与构建配置）。
- 真实 Muse Gadgets SDK 已打包进 APK 并有本地测试与编译验证，但真机联网同步（WSS/配对/对话/批准）、同机 Muse app BLE 配对未验收。
- Robolectric 无头截图已完成 8 张并目视检查（见 `docs/UI验收记录.md` §5），但未在真机/模拟器实际交互，权限弹窗与 BLE 广播未真机验证。
- GitHub Actions 已验证 JVM 单测与 debug APK 构建/打包；**APK 未安装到真机/模拟器运行**，服务启动、Chaquopy 运行时加载、Python 真实 SDK 连接均未验收。

## 8. 编译风险点与已解决项（主代理看 CI 日志时关注）

> 首次 CI 已跑通：第 1、2、3、4、5、8 项未出现；实际遇到并已修复的是 SDK 安装（`setup-android@v3` 调用下架 `sdkmanager tools`）与 `PythonBridge.kt:263` 可空类型调用。以下保留作为后续改动排查清单。

1. **AGP 9.5.3 内置 Kotlin 与 compose 插件 2.5.0 的版本解析**：若报 Kotlin 版本不匹配/找不到 `kotlin.compilerOptions`，检查插件类路径是否把 KGP 解析到 2.5.0（参考 Miuix example：只应用 `com.android.application` + `org.jetbrains.kotlin.plugin.compose`，不应用 kotlin-android）。
2. **Chaquopy 17.2.0 + AGP 9.5.3 的 DSL/任务兼容**：重点看 `chaquopy { sourceSets { getByName("main") { setSrcDirs(...) } } }`、`pip { install(...) }` 是否被 AGP 9 新 Variant API 接受；以及 `buildPython` 是否找到 `python3.12`（setup-python 后 PATH）。若 pip 找不到 cryptography Android wheel，检查是否仍固定 `42.0.8` 与 Chaquopy 仓库可达性。
3. **Miuix 0.9.5-rc08 组件签名**：`TextField(value: String, ...)` 是 `@Deprecated` 但仍在 0.9.5-rc08 源码中；`SmallTitle(insideMargin=...)`、`Card`/`Button`/`Switch`/`TopAppBar(expandable=...)` 已按 `/tmp/miuix-src` 源码核对，若 CI 报 unresolved reference，以 `/tmp/miuix-src` 对应版本为准调整调用参数（不改组件选择）。
4. **compileSdk 37.2 / build-tools 37.0.0 安装**：若 sdkmanager 包名或 AGP 9.5.3 对 minorApiLevel 语法有差异，日志会出现在 `Install Android SDK` 或 `compileSdk` 配置阶段；Miuix example 使用的就是 `compileSdk { version = release(37) { minorApiLevel = 2 } }` 与 `buildToolsVersion = "37.0.0"`。
5. **Compose/AndroidX 依赖版本冲突**：Miuix 传递 CMP foundation 1.13.0 与 activity-compose 1.13.1；若出现 duplicate class / metadata 版本错误，检查 Gradle 解析结果，避免额外引入不同 Compose BOM。
6. **Chaquopy `Consumer` 回调与 PyObject 转换**：编译无碍；运行期若 `on_event` 回调转换异常，Python 侧吞异常并保留 `drain_events` 轮询兜底。CI 仅验证编译与打包，真机需看 logcat。
7. **工作流 APK 校验**：若 `aapt2` 路径或 Chaquopy zip 条目命名与预期不同导致校验步骤失败（编译本身成功），按日志中 `sample chaquopy entries` 调整 `python3` 校验片段，不要跳过包名/内容核对。
8. **`kotlin { compilerOptions { jvmTarget.set(JvmTarget.JVM_17) } }`**：若 AGP 9.5 内置 Kotlin 扩展 DSL 名称不同，可删除该块依赖 AGP 默认（jvmTarget 默认跟随 `compileOptions.targetCompatibility` 17）。
