# 第三方组件声明

本目录为 NEORUAA/Vela_input_method 的整目录拷贝（仅保留运行所需组件与词库，未改动组件内部逻辑）：

- 上游仓库：https://github.com/NEORUAA/Vela_input_method
- 本地参考快照：`/root/vela-kb-ref/components/InputMethod/`
- 许可：上游仓库根目录 LICENSE 为 MIT（见同目录 `LICENSE`）；项目资料清单记录代码 BSD-3-Clause / 词典 Apache-2.0，如后续核对有差异以上游仓库许可证原文为准，发布前复核。
- 词典位于 `assets/dictionary/*.txt`（UTF-8 JSON 文本，运行时由 `@system.file` 读取）。
- 用途：手环 9（192 宽胶囊屏）同页三行键盘，`screentype="pill-shaped"`、`keyboardtype="QWERTY"`。
- 未改动其内部逻辑；宿主侧仅通过 props/events 接入（hide / complete / delete / key-down / visibility-change）。
