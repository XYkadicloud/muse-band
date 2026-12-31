# 小米手环 Muse 客户端

小米手环 9（192×490 跑道屏）Vela 快应用 + 手机同步器（内嵌 Muse Gadgets SDK Python 核心）。

- `band/`：Vela JS 快应用（手环端）
- `android/`：Android 同步器（Kotlin + Compose + Miuix + Chaquopy）
- `protocol/`：新设计的互联协议规范、参考实现与合成测试向量
- `core/`：手机侧数据预处理（Markdown 片段化、空间校验、缓存模型）参考实现
- `docs/`：总文档、约束、验收记录
- `tools/`：图标生成、构建脚本

任务书见 `TASK.md`，进度见 `PROGRESS.md`。
