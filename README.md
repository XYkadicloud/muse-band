# 小米手环 Muse 客户端

小米手环 9（192×490 跑道屏）Vela 快应用 + 手机同步器（内嵌 Muse Gadgets SDK Python 核心）。

- `band/`：Vela JS 快应用（手环端）
  - `src/`：快应用源码（manifest、app.ux、单页状态机 pages/index、components/InputMethod、Phosphor 图标与官方 Muse 应用图标）
  - `preview/`：192×490 浏览器高保真预览与 CDP 截图脚本（`node band/preview/shoot.cjs`）
  - `screenshots/`：26 个场景的 192×490 自查截图
- `android/`：Android 同步器（Kotlin + Compose + Miuix + Chaquopy）
  - `app/src/main/python/muse_sync/`：协议 v1 服务端、Markdown 片段化、空间校验、缓存、Muse SDK 适配与 Chaquopy 桥接
- `protocol/`：新设计的互联协议 v1 规范、参考实现、合成测试向量与 Node 测试
- `core/`：手机侧数据预处理（Markdown 片段化、空间校验、缓存模型）JS 参考实现与测试
- `docs/`：总文档、约束、UI 验收记录、SDK 接口核查、构建与模拟器报告、交付说明
- `tools/`：图标生成、示例图与合成数据生成脚本

## 图标

- 界面图标：Phosphor Icons **bold**（MIT），48 个图标 × 7 色 × 24/32/48，共 1008 个 PNG（`band/src/common/icons/`），生成脚本见 `tools/icons/`。
- 应用图标：**Muse 官方手机客户端原图标**（App Store `com.facebook.hatch` 官方 1024×1024 素材，`tools/icons/muse_app_icon_1024.png` → `band/src/common/icon.png` 192×192）。

## 文档入口

- 任务书：`TASK.md`；进度：`PROGRESS.md`
- 总文档：`docs/开发总文档.md`；约束：`docs/开发约束与流程.md`
- UI 逐页验收：`docs/UI验收记录.md`
- 协议：`protocol/PROTOCOL.md`；SDK 接口核查：`docs/SDK接口核查.md`
- 构建与模拟器调研：`docs/构建与模拟器报告.md`；交付说明：`docs/交付说明.md`

## 验证状态

- 本地已验证（2027-01-01）：Node 协议/预处理测试 43 项、Python 后端单测 66 项、浏览器预览 26 场景截图 + 17 项交互回归、Vela normal/JSC rpk 构建（CI `build-vela-rpk` 成功）。
- GitHub Actions 已通过：`ci-tests`（Node + Python 3.12）、`build-vela-rpk`（normal 964,113 B / JSC 940,999 B）、`build-android-apk`（JVM 单测 17 项，debug APK 54,743,199 B，SHA-256 `4702f171f83b0555dbcb2d71e450a1e834f045e5f98989b748fd7196d4b726bd`）。
- 产物备份：`/root/muse-band/artifacts/`（`app-debug.apk`、`muse-band-normal.rpk`、`muse-band-jsc.rpk`）。
- **未验收**：真实手机 interconnect 链路、通知拉起、震动、真机内存/字体、真机圆角裁切、xms-wearable-lib 真机行为、真实 musegadget SDK 联网往返（容器无真机/蓝牙/运动健康/SDK 安装包）。详见 `docs/交付说明.md` §5。
