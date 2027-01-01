# Muse Gadgets SDK 许可说明

> 适用范围：`android/app/src/main/python/musegadget/`（随 APK 打包的上游 Python SDK 源码）。
> 核查日期：2027-01-01。

## 来源与版本

- 上游项目：Muse Gadgets SDK（Meta Platforms, Inc. and affiliates）
- 上游源码路径（本仓库外，不随仓库分发）：`/root/muse-band/work/sdk-research/linux/src/musegadget`
- 上游版本标识：`musegadget.__version__ = "0.1.0"`（见 `musegadget/__init__.py`）
- 许可证：**Apache License 2.0**
- 许可证全文：`android/app/src/main/python/musegadget/LICENSE`（从上游 SDK 根 `LICENSE` 原样复制）

## 分发方式

- 上游 `musegadget/` 目录**原样 vendor** 到 `android/app/src/main/python/musegadget/`，未修改上游源码；
  仅排除了上游运行产生的 `__pycache__/`、`*.pyc` 缓存文件，并额外放置 `LICENSE`。
- 包含上游 `data/` 资源（如 `data/guide.md`、`data/requirements.lock`、服务模板），保证
  `device_guide.default_guide()` 等通过 `importlib.resources` 读取的数据文件可随 APK 打包。
- Chaquopy 的 `sourceSets.main` 为 `src/main/python`，因此 `musegadget` 包与 `muse_sync` 包一起进入 APK。

## 第三方依赖

上游 SDK 的 Python 运行时依赖（由 `android/app/build.gradle.kts` 的 Chaquopy `pip` 段安装）：

- `cryptography==42.0.8`：Noise/TLS/配对加密（上游 `tls.py`、`pairing.py`、`noise/` 使用）。
- `websockets`：Noise WebSocket 连接（上游 `link_client.py` 使用）。
- `certifi`：为 Android 提供可读的 CA PEM 文件，由 `muse_sync/sdk_env.py` 写入 `SSL_CERT_FILE`
  供上游 `tls.client_context()` 读取。

以上第三方依赖按其各自许可证分发（`cryptography` Apache-2.0/BSD、`websockets` BSD-3-Clause、
`certifi` MPL-2.0）；本项目未修改其源码。

## 本地适配代码（非上游源码）

- `muse_sync/sdk_env.py`：Android/Chaquopy 环境配置（状态目录、CA 文件、`pwd`/`fcntl` 垫片）。
- `muse_sync/pairing.py`：BLE 配对桥接、SDK token 校验与原子写入、配对状态摘要。
- `muse_sync/sdk_adapter.py`、`muse_sync/bridge.py`：会话/事件适配与桥接门面。

这些文件为本项目自有代码，不修改上游 `musegadget/` 内容。
