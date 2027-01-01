#!/usr/bin/env bash
# 生成一套本地开发/测试用的同签名材料：
#   private.pem / certificate.pem / muse-signing.p12
# 供 Vela RPK 与 Android APK 共用同一张证书。
#
# 默认输出到仓库外的 /root/muse-band/signing；绝不默认写入仓库。
# 不打印私钥或密码内容。
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"

OUT_DIR="${MUSE_SIGNING_DIR:-/root/muse-band/signing}"
PASSWORD="${MUSE_SIGNING_PASSWORD:-}"
ALIAS="museband"
FORCE=0
DAYS=3650
SUBJECT="/CN=Muse Band Dev/O=Muse Band"

usage() {
  cat <<'EOF'
用法: tools/signing/make_dev_signing.sh [选项]

生成 RSA2048 私钥、自签证书（CN=Muse Band Dev, O=Muse Band, 3650 天）
以及 PKCS12 keystore（alias=museband），并打印证书 SHA-256 指纹。

选项:
  -o, --out DIR          输出目录（默认 /root/muse-band/signing，必须位于仓库外）
  -p, --password PASS    设置 PKCS12 的 store/key 密码（也可用环境变量 MUSE_SIGNING_PASSWORD）
      --alias NAME       证书别名（默认 museband）
      --force            覆盖已存在的输出文件
  -h, --help             显示帮助

未提供密码时脚本会随机生成 32 位十六进制密码并写入 <out>/password.txt（权限 600），
不会在终端打印密码。
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    -o|--out)
      [[ $# -ge 2 ]] || { echo "错误: --out 需要参数" >&2; exit 2; }
      OUT_DIR="$2"; shift 2 ;;
    -p|--password)
      [[ $# -ge 2 ]] || { echo "错误: --password 需要参数" >&2; exit 2; }
      PASSWORD="$2"; shift 2 ;;
    --alias)
      [[ $# -ge 2 ]] || { echo "错误: --alias 需要参数" >&2; exit 2; }
      ALIAS="$2"; shift 2 ;;
    --force)
      FORCE=1; shift ;;
    -h|--help)
      usage; exit 0 ;;
    *)
      echo "错误: 未知参数 $1" >&2; usage >&2; exit 2 ;;
  esac
done

command -v openssl >/dev/null 2>&1 || { echo "错误: 需要 openssl" >&2; exit 1; }

# 解析输出目录并禁止写入仓库内（先检查再创建目录）
OUT_ABS="$(realpath -m "${OUT_DIR}")"
REPO_ABS="$(realpath -m "${REPO_ROOT}")"
case "${OUT_ABS}/" in
  "${REPO_ABS}/"*)
    echo "错误: 拒绝将签名材料写入仓库内目录: ${OUT_ABS}" >&2
    echo "请使用仓库外路径（默认 /root/muse-band/signing）。" >&2
    exit 1
    ;;
esac
mkdir -p "${OUT_ABS}"
OUT_ABS="$(cd "${OUT_ABS}" && pwd -P)"

P12="${OUT_ABS}/muse-signing.p12"
KEY="${OUT_ABS}/private.pem"
CERT="${OUT_ABS}/certificate.pem"
PASS_FILE="${OUT_ABS}/password.txt"

if [[ "${FORCE}" -ne 1 ]]; then
  for f in "${KEY}" "${CERT}" "${P12}"; do
    if [[ -e "${f}" ]]; then
      echo "错误: ${f} 已存在；为避免覆盖既有签名密钥，请加 --force 或换 --out 目录" >&2
      exit 1
    fi
  done
fi

umask 077
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "${TMP_DIR}"' EXIT

PASSWORD_FILE_CREATED=0
if [[ -z "${PASSWORD}" ]]; then
  if [[ -s "${PASS_FILE}" && "${FORCE}" -ne 1 ]]; then
    PASSWORD="$(cat "${PASS_FILE}")"
  else
    PASSWORD="$(openssl rand -hex 16)"
    printf '%s\n' "${PASSWORD}" > "${PASS_FILE}"
    chmod 600 "${PASS_FILE}"
    PASSWORD_FILE_CREATED=1
  fi
fi

# 1) RSA2048 私钥（PKCS#8 PEM，Node crypto 与 OpenSSL 均可读）
openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048 -out "${TMP_DIR}/private.pem" 2>/dev/null

# 2) 自签证书：适合 Android apksigner 与 Vela jsrsasign
openssl req -new -x509 \
  -key "${TMP_DIR}/private.pem" \
  -out "${TMP_DIR}/certificate.pem" \
  -days "${DAYS}" -sha256 \
  -subj "${SUBJECT}" \
  -addext "basicConstraints=critical,CA:TRUE" \
  -addext "keyUsage=critical,digitalSignature,keyEncipherment" \
  -addext "extendedKeyUsage=codeSigning" \
  -addext "subjectKeyIdentifier=hash"

# 3) PKCS12：alias=museband，store/key 密码相同
export MUSE_SIGN_PASS="${PASSWORD}"
openssl pkcs12 -export \
  -inkey "${TMP_DIR}/private.pem" \
  -in "${TMP_DIR}/certificate.pem" \
  -name "${ALIAS}" \
  -out "${TMP_DIR}/muse-signing.p12" \
  -passout env:MUSE_SIGN_PASS

# 4) 回读校验：p12 中的证书与 PEM 指纹一致，且可导出私钥
openssl pkcs12 -in "${TMP_DIR}/muse-signing.p12" -clcerts -nokeys -passin env:MUSE_SIGN_PASS \
  | openssl x509 -out "${TMP_DIR}/from-p12.pem"
openssl pkcs12 -in "${TMP_DIR}/muse-signing.p12" -nocerts -nodes -passin env:MUSE_SIGN_PASS \
  | openssl pkey -out "${TMP_DIR}/key-from-p12.pem"
openssl pkey -in "${TMP_DIR}/key-from-p12.pem" -pubout -out "${TMP_DIR}/pub-from-p12.pem"
openssl x509 -in "${TMP_DIR}/from-p12.pem" -pubkey -noout -out "${TMP_DIR}/pub-from-cert.pem"
cmp -s "${TMP_DIR}/pub-from-p12.pem" "${TMP_DIR}/pub-from-cert.pem" || {
  echo "错误: 导出的私钥与证书不匹配" >&2
  exit 1
}
unset MUSE_SIGN_PASS

FP_PEM="$(openssl x509 -in "${TMP_DIR}/certificate.pem" -outform DER | sha256sum | awk '{print $1}')"
FP_P12="$(openssl x509 -in "${TMP_DIR}/from-p12.pem" -outform DER | sha256sum | awk '{print $1}')"
if [[ "${FP_PEM}" != "${FP_P12}" ]]; then
  echo "错误: p12 证书指纹与 certificate.pem 不一致" >&2
  exit 1
fi

install -m 600 "${TMP_DIR}/private.pem" "${KEY}"
install -m 644 "${TMP_DIR}/certificate.pem" "${CERT}"
install -m 600 "${TMP_DIR}/muse-signing.p12" "${P12}"

echo "签名材料已生成: ${OUT_ABS}"
echo "  private.pem      (600, 私钥，勿外传)"
echo "  certificate.pem  (644, 自签证书)"
echo "  muse-signing.p12 (600, PKCS12, alias=${ALIAS})"
if [[ "${PASSWORD_FILE_CREATED}" -eq 1 ]]; then
  echo "  password.txt     (600, 随机生成的 p12 密码；请勿提交到仓库)"
elif [[ -z "${MUSE_SIGNING_PASSWORD:-}" ]]; then
  echo "  password.txt     (已有文件中的密码)"
fi
openssl x509 -in "${CERT}" -noout -subject -issuer -dates
echo "certificate sha256: ${FP_PEM}"
echo "p12 certificate sha256: ${FP_P12}"
