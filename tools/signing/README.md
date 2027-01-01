# 同签名工具（Vela RPK ↔ Android APK）

小米手环 9 的 Vela 快应用与 Android 手机端通过 `interconnect` 通信时，系统会校验证书：
**RPK 签名证书必须与 Android APK 签名证书一致**，否则手表拒绝通信。
本目录提供生成、还原与校验同签名的脚本，供本地开发与 GitHub Actions 使用。

## 密钥与 secret 约定

- 本地签名材料目录：`/root/muse-band/signing/`（仓库外，绝不提交）
  - `private.pem`：RSA2048 私钥
  - `certificate.pem`：自签证书（CN=Muse Band Dev, O=Muse Band）
  - `muse-signing.p12`：PKCS12 keystore，alias=`museband`，store/key 密码相同
  - `password.txt`：脚本随机生成的 p12 密码（权限 600）
- GitHub Actions secrets：
  - `MUSE_SIGNING_P12_B64`：`muse-signing.p12` 的 base64 文本
  - `MUSE_SIGNING_PASSWORD`：p12 的 store/key 密码
- 仓库 `.gitignore` 已忽略 `band/sign/`、`*.p12`、`*.pfx`；`private.pem` / `certificate.pem`
  只应放在仓库外或被忽略的 `band/sign/` 中。

## 生成开发签名材料

```bash
tools/signing/make_dev_signing.sh                # 默认输出 /root/muse-band/signing
# 或指定目录（必须位于仓库外）
tools/signing/make_dev_signing.sh --out /root/muse-band/signing
```

脚本会生成 `private.pem`、`certificate.pem`、`muse-signing.p12`，回读校验 p12 与证书一致，
并打印证书 SHA-256 指纹（不打印私钥和密码）。已存在文件时默认拒绝覆盖，需 `--force`。
也可以传入 `MUSE_SIGNING_PASSWORD` 环境变量或 `--password` 指定密码（不要写进仓库）。

## 本地构建

```bash
# Vela：aiot build 读取 band/sign/debug/private.pem + certificate.pem
mkdir -p band/sign/debug band/sign/release
cp /root/muse-band/signing/private.pem /root/muse-band/signing/certificate.pem band/sign/debug/
cp /root/muse-band/signing/private.pem /root/muse-band/signing/certificate.pem band/sign/release/
(cd band && npx aiot build && npx aiot build --enable-jsc)

# Android：通过环境变量指向 p12（storeType 需为 PKCS12）
export MUSE_KEYSTORE_PATH=/root/muse-band/signing/muse-signing.p12
export MUSE_KEYSTORE_PASSWORD="$(cat /root/muse-band/signing/password.txt)"
export MUSE_KEY_ALIAS=museband
export MUSE_KEY_PASSWORD="${MUSE_KEYSTORE_PASSWORD}"
export REQUIRE_MUSE_SIGNING=1
(cd android && gradle assembleDebug)

# 校验两端证书一致
python3 tools/signing/verify_signing.py \
  --rpk band/dist/*.rpk \
  --apk android/app/build/outputs/apk/debug/*.apk \
  --cert /root/muse-band/signing/certificate.pem
```

本地构建完成后请清理 `band/sign/`。

## verify_signing.py

```bash
# 只校验 RPK（签名块 + 文件摘要 + META-INF/CERT + 期望证书）
python3 tools/signing/verify_signing.py --check-rpk --rpk app.rpk --cert certificate.pem

# 只校验 APK（优先 apksigner，缺失时内置解析 APK Sig Block v2/v3）
python3 tools/signing/verify_signing.py --check-apk --apk app.apk --cert certificate.pem

# 同时校验并比对 RPK 与 APK 证书一致
python3 tools/signing/verify_signing.py --rpk app.rpk --apk app.apk --cert certificate.pem
```

- `--cert` 可传 PEM 或 DER 证书；退出码 0 表示通过，1 表示失败并打印两边指纹。
- `--report FILE` 可保存校验摘要（不含任何密钥）。
- 依赖：`python3`、`openssl`；APK 校验证书推荐使用 Android build-tools 的 `apksigner`
  （脚本会在 `PATH`、`ANDROID_HOME`/`ANDROID_SDK_ROOT` 的 `build-tools/*` 中查找，也可用
  `--apksigner` 指定）。

详细说明见 `docs/签名对齐.md`。
