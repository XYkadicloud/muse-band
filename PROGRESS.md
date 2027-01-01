# PROGRESS

> 更新时间：2026-12-31（重启续作 · UI 预览自查完成，进入 Vela 快应用/后端并行）

## 总体状态

- [x] 读取 TASK.md / docs / skills / 原型截图，确认工作目录
- [x] UI 浏览器高保真预览（26 场景）+ 截图自查一轮（Chromium CDP 截图，修复子页不显示/图标未加载/候选栏换行/侧边栏溢出/按钮样式/资源库缩略图）
- [x] 图标：Phosphor bold 1008 个（含新增 backspace/arrow-down）；应用图标已换为 **Muse 官方手机客户端原图标**（App Store com.facebook.hatch 官方素材，1024→192/96）
- [ ] 阶段 UI：Vela 快应用页面成品 + normal/JSC rpk 本地构建（子代理进行中）
- [ ] 阶段 后端：协议 v1 文档/向量 + Python 协议服务端/预处理/缓存/SDK 适配（子代理进行中）+ Android 同步器 APK（子代理进行中，GitHub Actions 构建）
- [ ] 阶段 真实互联：标注未验收（容器无真机/无蓝牙/无运动健康）
- [ ] 推送 GitHub + 验收文档收口

## 已完成（本轮）

- 截图工具：容器 Firefox headless 不可用；Chromium 需 `--single-process --no-zygote`，且 `--screenshot` 卡死 → `band/preview/shoot.cjs` 改为 Node 24 内置 WebSocket/fetch 直连 CDP，26 张截图约 35s 产出到 `band/screenshots/`。
- 预览自查修复：
  - 所有 `.screen.sub` 页面补 `on` 类（此前 13 个子页全黑）
  - 截图前等待 `document.images` 加载完成（修复侧边栏部分图标缺失）
  - 审批主按钮 `.btn.primary` 样式；离线条单行；键盘候选单行；侧边栏 8 项完整可见
  - 图标字符（› ▾ ▴ ⌫ ↑↓）全部换 Phosphor PNG；新增 `backspace`/`arrow-down`
  - 资源库缩略图显示示例海报；示例海报改由 `tools/gen_sample_images.py`（Pillow）生成
- 图标：`tools/icons/muse_app_icon_1024.png` 保存官方原图；`build_icons.py` 生成 icon.png/icon_small.png 直接缩放官方图标；avatar_default 仍为默认渐变「ユ」。
- 基线已推 GitHub：commit `3f4296e`（预览/图标/核心/协议/报告）。

## 进行中（并行子代理）

- A（general-purpose-3）：`band/src` Vela 快应用单页状态机全部页面 + 键盘组件接入 + normal/JSC rpk 构建。
- B（general-purpose-1）：`protocol/PROTOCOL.md` + vectors + `android/app/src/main/python/muse_sync/` Python 协议/预处理/空间校验/缓存/SDK 适配/服务端/bridge + 单测 + `docs/SDK接口核查.md`。
- C（general-purpose-2）：`android/` Gradle 工程（Kotlin+Compose+Miuix+Chaquopy 壳、前台服务/通知/权限引导、JVM 单测）+ `.github/workflows/android.yml`。

## 断点/决定

- 包名临时统一 `com.museband.app`（两端一致；定版后再一次性改）；签名一致性待真机阶段处理（调试包签名不同会静默不通，已记录）。
- 真实手机互联（interconnect 真链路、通知拉起、震动、真机内存/字体、xms-wearable-lib 真机行为）无法在容器验收，最终交付单独标注。
- Vela 模拟器镜像源在容器不可达；UI 以浏览器预览截图 + Vela 本地构建/rpk 核对验收，真机圆角/性能标注待真机复验。

## 断点（2027-01-01 00:46 UTC+8 监控记录）

- 主会话与三个并行子代理（Vela UI / Python 后端协议 / Android 同步器）均因 429 usage exceeds frequency limit 停止；提示额度于 2027-01-01 22:33 UTC+8 恢复。恢复后从本断点续跑，不要重做已完成部分。
- 已落盘未提交成果（本次检查点一并提交）：`protocol/PROTOCOL.md`（441 行）、`protocol/vectors/generate.mjs`（378 行）、`tools/test_preview.cjs`（83 行），写入时间约 2027-01-01 00:02–00:03 UTC+8，内容完整性待续跑时核对。
- 此前最新提交：2349556（README/图标说明/Vela 与测试 CI 工作流）；UI 预览 26 场景截图自查已完成。

## 断点（2027-01-01 13:16 UTC+8 监控记录）

- 服务器正常（up 8 天），13 个 tmux 会话齐全，muse-band 会话在（2027-01-01 12:22 UTC+8 创建，custom-local:deepseek-v4.1-flash、max、bypass permissions）。
- 续跑请求连续三次返回 503 all accounts are temporarily unavailable, please retry later（反代理账号池暂时不可用），主会话停在输入框，未产生新进展。按既定规则不自行切换账号或换模型，待账号池恢复后从 ced047b 检查点续跑。
- 最新提交 ced047b，工作区干净；UI 预览 26 场景已完成，Vela 快应用/Android 同步器/Python 后端为下一阶段。
