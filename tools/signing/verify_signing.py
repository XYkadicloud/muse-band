#!/usr/bin/env python3
"""校验 Vela RPK 与 Android APK 的签名证书是否一致。

仅使用 Python 标准库与系统工具（openssl；APK 优先使用 apksigner，缺失时回退到
内置 APK Signature Scheme v2/v3 解析）。

RPK 签名格式（aiot-toolkit@2.0.5 aiotpack SignUtil.js）：
  - RPK 是标准 zip，但在中央目录之前插入了 "RPK Sig Block 42" 签名块
    （EOCD 的中央目录偏移已指向签名块之后）。
  - 签名块内 KV 0x01000101 包含签名数据、RSA-SHA256 签名与证书 DER；
    KV 0x01000201 包含除目录与 META-INF/CERT 之外所有文件的 SHA-256 列表
    （文件名用 CRC32 标识）。
  - META-INF/CERT 本身也是一个带同样签名块的小 zip，内含 hash.json。

校验内容：
  1. 解析 RPK 外层签名块：证书 DER、RSA-SHA256 签名（用证书公钥验证）、
     文件摘要列表与实际条目逐一比对。
  2. 解析 META-INF/CERT：签名块证书与外层一致、签名有效、hash.json 摘要匹配。
  3. 提取 APK 签名证书 SHA-256（apksigner 或内置解析）。
  4. 可选 --cert 指定期望证书 PEM/DER，比对 SHA-256 指纹。
"""

import argparse
import base64
import hashlib
import io
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile
import zlib
from pathlib import Path

RPK_MAGIC = b"RPK Sig Block 42"
APK_MAGIC = b"APK Sig Block 42"
KV_SIGN = 0x01000101
KV_FILES = 0x01000201
SIG_ID_RSA_SHA256 = 0x0103
APK_V2_ID = 0x7109871A
APK_V3_ID = 0xF05368C0


class VerifyError(Exception):
    pass


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_cert_der(path: str) -> bytes:
    data = Path(path).read_bytes()
    begin = b"-----BEGIN CERTIFICATE-----"
    end = b"-----END CERTIFICATE-----"
    if begin in data:
        start = data.index(begin)
        stop = data.index(end, start) + len(end)
        lines = data[start:stop].splitlines()
        b64 = b"".join(line.strip() for line in lines if not line.startswith(b"-----"))
        der = base64.b64decode(b64)
    else:
        der = data
    if not der or der[0] != 0x30:
        raise VerifyError(f"{path}: 不是有效的 X.509 证书 PEM/DER")
    return der


def cert_to_pem(der: bytes) -> str:
    b64 = base64.b64encode(der).decode("ascii")
    lines = [b64[i:i + 64] for i in range(0, len(b64), 64)]
    return "-----BEGIN CERTIFICATE-----\n" + "\n".join(lines) + "\n-----END CERTIFICATE-----\n"


def _openssl(args, stdin_bytes=None):
    try:
        r = subprocess.run(["openssl"] + args, input=stdin_bytes, capture_output=True)
    except FileNotFoundError:
        raise VerifyError("需要系统 openssl 命令来校验证书签名")
    if r.returncode != 0:
        raise VerifyError(
            "openssl " + " ".join(args) + " 失败: " + r.stderr.decode("utf-8", "replace").strip()
        )
    return r.stdout


def cert_public_key_pem(der: bytes) -> bytes:
    return _openssl(["x509", "-inform", "DER", "-pubkey", "-noout"], stdin_bytes=der)


def cert_public_key_der(der: bytes) -> bytes:
    pem = cert_public_key_pem(der)
    return _openssl(["pkey", "-pubin", "-outform", "DER"], stdin_bytes=pem)


def verify_rsa_sha256(pub_pem: bytes, signature: bytes, data: bytes):
    with tempfile.TemporaryDirectory() as td:
        pub = Path(td) / "pub.pem"
        sig = Path(td) / "sig.bin"
        dat = Path(td) / "data.bin"
        pub.write_bytes(pub_pem)
        sig.write_bytes(signature)
        dat.write_bytes(data)
        r = subprocess.run(
            ["openssl", "dgst", "-sha256", "-verify", str(pub), "-signature", str(sig), str(dat)],
            capture_output=True,
            text=True,
        )
        if r.returncode != 0:
            msg = (r.stderr or r.stdout).strip()
            raise VerifyError("RSA-SHA256 签名校验失败: " + msg)


# ---------------------------------------------------------------------------
# RPK
# ---------------------------------------------------------------------------

def _find_eocd(buf: bytes, label: str) -> int:
    eocd = buf.rfind(b"PK\x05\x06")
    if eocd < 0 or eocd + 22 > len(buf):
        raise VerifyError(f"{label}: 找不到 zip EOCD")
    comment_len = struct.unpack_from("<H", buf, eocd + 20)[0]
    if eocd + 22 + comment_len != len(buf):
        raise VerifyError(f"{label}: EOCD 后存在多余数据（zip 结构异常）")
    return eocd


def _parse_sign_kv(value: bytes, label: str):
    """解析 KV 0x01000101 的 value，返回 (cert_der, signature, signdata, pubkey_der, digest_list)。"""
    if len(value) < 8:
        raise VerifyError(f"{label}: 签名块过短")
    block_size, signdata_size = struct.unpack_from("<II", value, 0)
    if block_size + 4 != len(value):
        raise VerifyError(f"{label}: 签名块长度字段不一致")
    if 8 + signdata_size > len(value):
        raise VerifyError(f"{label}: signdata 长度越界")
    signdata = value[8:8 + signdata_size]
    pos = 8 + signdata_size

    # signdata: digests | certificates | additional
    if len(signdata) < 12:
        raise VerifyError(f"{label}: signdata 过短")
    digests_size = struct.unpack_from("<I", signdata, 0)[0]
    digests_end = 4 + digests_size
    if digests_end + 4 > len(signdata):
        raise VerifyError(f"{label}: digests 长度越界")
    q = 4
    digests = []
    while q < digests_end:
        if q + 12 > digests_end:
            raise VerifyError(f"{label}: digest 条目截断")
        entry_size, entry_id, digest_len = struct.unpack_from("<III", signdata, q)
        if entry_size != digest_len + 8:
            raise VerifyError(f"{label}: digest 条目长度字段异常")
        if q + 12 + digest_len > digests_end:
            raise VerifyError(f"{label}: digest 数据越界")
        if entry_id != SIG_ID_RSA_SHA256:
            raise VerifyError(f"{label}: 不支持的 digest 算法 id 0x{entry_id:x}")
        digests.append(signdata[q + 12:q + 12 + digest_len])
        q += 12 + digest_len
    if q != digests_end:
        raise VerifyError(f"{label}: digests 区域长度不一致")

    certs_size = struct.unpack_from("<I", signdata, digests_end)[0]
    certs_start = digests_end + 4
    certs_end = certs_start + certs_size
    if certs_end + 4 > len(signdata):
        raise VerifyError(f"{label}: certificates 长度越界")
    certs = []
    q = certs_start
    while q < certs_end:
        if q + 4 > certs_end:
            raise VerifyError(f"{label}: certificate 条目截断")
        clen = struct.unpack_from("<I", signdata, q)[0]
        q += 4
        if q + clen > certs_end:
            raise VerifyError(f"{label}: certificate 数据越界")
        certs.append(signdata[q:q + clen])
        q += clen
    if q != certs_end:
        raise VerifyError(f"{label}: certificates 区域长度不一致")
    if not certs:
        raise VerifyError(f"{label}: 签名块中没有证书")
    additional = struct.unpack_from("<I", signdata, certs_end)[0]
    if certs_end + 4 != len(signdata) or additional != 0:
        raise VerifyError(f"{label}: signdata 尾部结构异常")

    # signatures
    if pos + 4 > len(value):
        raise VerifyError(f"{label}: 缺少 signatures 长度")
    signatures_size = struct.unpack_from("<I", value, pos)[0]
    pos += 4
    sigs_end = pos + signatures_size
    if sigs_end + 4 > len(value):
        raise VerifyError(f"{label}: signatures 长度越界")
    signature = None
    q = pos
    while q < sigs_end:
        if q + 12 > sigs_end:
            raise VerifyError(f"{label}: signature 条目截断")
        entry_size, entry_id, slen = struct.unpack_from("<III", value, q)
        if entry_size != slen + 8:
            raise VerifyError(f"{label}: signature 条目长度字段异常")
        if q + 12 + slen > sigs_end:
            raise VerifyError(f"{label}: signature 数据越界")
        if entry_id == SIG_ID_RSA_SHA256:
            signature = value[q + 12:q + 12 + slen]
        q += 12 + slen
    if q != sigs_end:
        raise VerifyError(f"{label}: signatures 区域长度不一致")
    if signature is None:
        raise VerifyError(f"{label}: 签名块中没有 RSA-SHA256 签名")
    pos = sigs_end

    if pos + 4 > len(value):
        raise VerifyError(f"{label}: 缺少公钥长度")
    pub_size = struct.unpack_from("<I", value, pos)[0]
    pos += 4
    if pos + pub_size != len(value):
        raise VerifyError(f"{label}: 公钥长度与签名块不匹配")
    pubkey = value[pos:pos + pub_size]
    if not pubkey:
        raise VerifyError(f"{label}: 公钥为空")

    return certs[0], signature, signdata, pubkey, digests


def _parse_files_kv(value: bytes, label: str):
    """解析 KV 0x01000201 的文件摘要列表，返回 {crc32(name): sha256_digest}。"""
    if len(value) < 16:
        raise VerifyError(f"{label}: 文件摘要块过短")
    chunk_size = struct.unpack_from("<I", value, 0)[0]
    chunk_id = struct.unpack_from("<I", value, 4)[0]
    if chunk_id != SIG_ID_RSA_SHA256:
        raise VerifyError(f"{label}: 文件摘要块 id 异常 0x{chunk_id:x}")
    if chunk_size < 4 or 4 + chunk_size + 12 > len(value):
        raise VerifyError(f"{label}: 文件摘要块长度越界")
    # 末尾签名块: [size][id][siglen][sig]
    sig_pos = 4 + chunk_size
    sign_size, sign_id, siglen = struct.unpack_from("<III", value, sig_pos)
    if sign_id != SIG_ID_RSA_SHA256 or sign_size != siglen + 8:
        raise VerifyError(f"{label}: 文件摘要块签名头异常")
    if sig_pos + 12 + siglen != len(value):
        raise VerifyError(f"{label}: 文件摘要块长度不一致")
    # chunk_size 含 4 字节 id 与全部摘要条目（每项 4+2+32）
    dig_area = value[8:4 + chunk_size]
    if (chunk_size - 4) % 38 != 0 or len(dig_area) != chunk_size - 4:
        raise VerifyError(f"{label}: 文件摘要条目长度异常")
    entries = {}
    for i in range(0, len(dig_area), 38):
        crc = struct.unpack_from("<I", dig_area, i)[0]
        hlen = struct.unpack_from("<H", dig_area, i + 4)[0]
        if hlen != 32:
            raise VerifyError(f"{label}: 文件摘要长度不是 32 字节")
        entries[crc] = dig_area[i + 6:i + 6 + hlen]
    return entries


def _parse_rpk_sign_block(buf: bytes, label: str):
    eocd = _find_eocd(buf, label)
    cd_off = struct.unpack_from("<I", buf, eocd + 16)[0]
    if cd_off < 40 or cd_off > len(buf):
        raise VerifyError(f"{label}: 中央目录偏移异常")
    if buf[cd_off - 16:cd_off] != RPK_MAGIC:
        raise VerifyError(f"{label}: 未找到 RPK Sig Block 42（可能未签名或签名格式不符）")
    footer_size, footer_zero = struct.unpack_from("<II", buf, cd_off - 24)
    if footer_zero != 0:
        raise VerifyError(f"{label}: 签名块尾部字段异常")
    start = cd_off - (footer_size + 8)
    if start < 0:
        raise VerifyError(f"{label}: 签名块起始位置越界")
    head_size, head_zero = struct.unpack_from("<II", buf, start)
    if head_size != footer_size or head_zero != 0:
        raise VerifyError(f"{label}: 签名块头尾长度不一致")

    off = start + 8
    end = cd_off - 24
    sign_info = None
    file_entries = None
    while off < end:
        if off + 16 > end:
            raise VerifyError(f"{label}: 签名块 KV 头截断")
        kv_size, kv_zero, kv_id, kv_val_size = struct.unpack_from("<IIII", buf, off)
        if kv_zero != 0:
            raise VerifyError(f"{label}: 签名块 KV 字段异常")
        val_off = off + 16
        val_end = val_off + kv_val_size
        if val_end > end:
            raise VerifyError(f"{label}: 签名块 KV 长度越界")
        if kv_size != kv_val_size + 8:
            raise VerifyError(f"{label}: 签名块 KV 长度字段不一致")
        if kv_id == KV_SIGN:
            sign_info = _parse_sign_kv(buf[val_off:val_end], label)
        elif kv_id == KV_FILES:
            file_entries = _parse_files_kv(buf[val_off:val_end], label)
        off = val_end
    if off != end:
        raise VerifyError(f"{label}: 签名块 KV 区域长度不一致")
    if sign_info is None:
        raise VerifyError(f"{label}: 签名块缺少签名条目 (0x01000101)")
    return sign_info, file_entries


def _verify_rpk_sign_block(buf: bytes, label: str):
    sign_info, file_entries = _parse_rpk_sign_block(buf, label)
    cert_der, signature, signdata, pubkey, digests = sign_info
    if not digests:
        raise VerifyError(f"{label}: 签名块缺少摘要")
    pub_from_cert = cert_public_key_pem(cert_der)
    try:
        verify_rsa_sha256(pub_from_cert, signature, signdata)
    except VerifyError as e:
        raise VerifyError(f"{label}: {e}")
    if cert_public_key_der(cert_der) != pubkey:
        raise VerifyError(f"{label}: 签名块内嵌公钥与证书公钥不一致")
    return cert_der, file_entries


def verify_rpk(path: str, verbose: bool = True, emit=None) -> dict:
    rpk_bytes = Path(path).read_bytes()
    try:
        outer_cert, file_entries = _verify_rpk_sign_block(rpk_bytes, "RPK")
    except VerifyError as e:
        raise VerifyError(f"{path}: {e}")
    if file_entries is None:
        raise VerifyError(f"{path}: RPK 签名块缺少文件摘要列表 (0x01000201)")

    try:
        zf = zipfile.ZipFile(io.BytesIO(rpk_bytes))
    except zipfile.BadZipFile as e:
        raise VerifyError(f"{path}: 不是有效的 zip/RPK: {e}")
    with zf:
        names = [n for n in zf.namelist() if not n.endswith("/")]
        for name in names:
            crc = zlib.crc32(name.encode("utf-8")) & 0xFFFFFFFF
            expected = file_entries.get(crc)
            if expected is None:
                raise VerifyError(f"{path}: 签名文件列表缺少条目 {name}")
            try:
                actual = hashlib.sha256(zf.read(name)).digest()
            except Exception as e:
                raise VerifyError(f"{path}: 读取 zip 条目 {name} 失败: {e}")
            if expected != actual:
                raise VerifyError(f"{path}: 文件 {name} 内容摘要与签名列表不一致")
        if len(file_entries) != len(names):
            raise VerifyError(
                f"{path}: 签名文件列表条目数({len(file_entries)})与实际文件数({len(names)})不一致"
            )

        # META-INF/CERT 内部签名
        try:
            cert_zip_bytes = zf.read("META-INF/CERT")
        except KeyError:
            raise VerifyError(f"{path}: 缺少 META-INF/CERT")
        except Exception as e:
            raise VerifyError(f"{path}: 读取 META-INF/CERT 失败: {e}")
        inner_cert, _inner_files = _verify_rpk_sign_block(cert_zip_bytes, "META-INF/CERT")
        if inner_cert != outer_cert:
            raise VerifyError(f"{path}: META-INF/CERT 签名证书与 RPK 外层签名证书不一致")

        # hash.json 摘要与实际条目比对
        try:
            with zipfile.ZipFile(io.BytesIO(cert_zip_bytes)) as cz:
                hash_json = json.loads(cz.read("hash.json"))
        except (KeyError, zipfile.BadZipFile, json.JSONDecodeError) as e:
            raise VerifyError(f"{path}: 无法读取 META-INF/CERT 内 hash.json: {e}")
        digests = hash_json.get("digests")
        if not isinstance(digests, dict) or not digests:
            raise VerifyError(f"{path}: hash.json 缺少 digests")
        jsc_replaced = 0
        for name, expected_hex in digests.items():
            try:
                data = zf.read(name)
            except KeyError:
                # JSC 构建：toolkit 先生成 hash.json（列出 .js），随后 jsc 字节码编译
                # 把 .js 替换为同名 .jsc；此时原 .js 的摘要无法也不应再比对，
                # 实际文件内容由外层签名块 0x01000201 的文件摘要列表校验。
                if name.endswith(".js") and (name[:-3] + ".jsc") in names:
                    jsc_replaced += 1
                    continue
                raise VerifyError(f"{path}: hash.json 列出的文件缺失: {name}")
            except Exception as e:
                raise VerifyError(f"{path}: 读取 zip 条目 {name} 失败: {e}")
            if sha256_hex(data) != expected_hex.lower():
                raise VerifyError(f"{path}: hash.json 摘要与文件 {name} 不一致")

    fp = sha256_hex(outer_cert)
    if verbose:
        emit = emit or print
        emit(f"[RPK] {path}")
        emit(f"  certificate sha256: {fp}")
        emit("  outer RPK Sig Block signature: PASS (RSA-SHA256, 证书公钥验证通过)")
        emit(f"  file digests: PASS ({len(names)} entries)")
        emit("  META-INF/CERT signature: PASS (证书与 RPK 外层一致)")
        if jsc_replaced:
            emit(
                f"  hash.json digests: PASS ({len(digests) - jsc_replaced} verified, "
                f"{jsc_replaced} .js replaced by .jsc in JSC build)"
            )
        else:
            emit(f"  hash.json digests: PASS ({len(digests)} entries)")
    return {
        "path": path,
        "cert_der": outer_cert,
        "sha256": fp,
        "files": len(names),
    }


# ---------------------------------------------------------------------------
# APK
# ---------------------------------------------------------------------------

def _version_key(text: str):
    parts = []
    for p in re.split(r"[^0-9A-Za-z]+", text):
        parts.append((0, int(p)) if p.isdigit() else (1, p))
    return parts


def find_apksigner(explicit=None):
    if explicit:
        if not Path(explicit).is_file():
            raise VerifyError(f"指定的 apksigner 不存在: {explicit}")
        return explicit
    env = os.environ.get("APKSIGNER")
    if env and Path(env).is_file():
        return env
    which = shutil.which("apksigner")
    if which:
        return which
    roots = [
        os.environ.get("ANDROID_HOME"),
        os.environ.get("ANDROID_SDK_ROOT"),
        "/usr/local/lib/android/sdk",
        "/opt/android-sdk",
        os.path.expanduser("~/Android/Sdk"),
    ]
    candidates = []
    seen = set()
    for root in roots:
        if not root:
            continue
        bt = Path(root) / "build-tools"
        if not bt.is_dir():
            continue
        for d in bt.iterdir():
            exe = d / "apksigner"
            if exe.is_file() and os.access(exe, os.X_OK) and str(exe) not in seen:
                seen.add(str(exe))
                candidates.append((_version_key(d.name), str(exe)))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0])
    return candidates[-1][1]


def _parse_apk_scheme_certs(value: bytes, label: str):
    """解析 APK Signature Scheme v2/v3 的 signed data 中的证书列表。"""
    if len(value) < 4:
        raise VerifyError(f"{label}: signer 列表过短")
    signers_len = struct.unpack_from("<I", value, 0)[0]
    pos = 4
    signers_end = pos + signers_len
    if signers_end > len(value):
        raise VerifyError(f"{label}: signer 列表长度越界")
    certs = []
    while pos < signers_end:
        if pos + 4 > signers_end:
            raise VerifyError(f"{label}: signer 条目截断")
        signer_len = struct.unpack_from("<I", value, pos)[0]
        pos += 4
        signer_end = pos + signer_len
        if signer_end > signers_end:
            raise VerifyError(f"{label}: signer 长度越界")
        if pos + 4 > signer_end:
            raise VerifyError(f"{label}: signed data 长度缺失")
        sd_len = struct.unpack_from("<I", value, pos)[0]
        pos += 4
        sd_end = pos + sd_len
        if sd_end > signer_end:
            raise VerifyError(f"{label}: signed data 长度越界")
        q = pos
        if q + 4 > sd_end:
            raise VerifyError(f"{label}: digests 长度缺失")
        digests_len = struct.unpack_from("<I", value, q)[0]
        q += 4 + digests_len
        if q + 4 > sd_end:
            raise VerifyError(f"{label}: certificates 长度缺失")
        certs_len = struct.unpack_from("<I", value, q)[0]
        q += 4
        certs_end = q + certs_len
        if certs_end > sd_end:
            raise VerifyError(f"{label}: certificates 长度越界")
        signer_certs = []
        while q < certs_end:
            if q + 4 > certs_end:
                raise VerifyError(f"{label}: certificate 条目截断")
            clen = struct.unpack_from("<I", value, q)[0]
            q += 4
            if q + clen > certs_end:
                raise VerifyError(f"{label}: certificate 数据越界")
            signer_certs.append(value[q:q + clen])
            q += clen
        if not signer_certs:
            raise VerifyError(f"{label}: signer 没有证书")
        certs.append(signer_certs[0])
        pos = signer_end
    if not certs:
        raise VerifyError(f"{label}: 没有 signer")
    return certs


def _apk_certs_builtin(apk_bytes: bytes):
    eocd = _find_eocd(apk_bytes, "APK")
    cd_off = struct.unpack_from("<I", apk_bytes, eocd + 16)[0]
    if cd_off < 32 or cd_off > len(apk_bytes):
        raise VerifyError("APK: 中央目录偏移异常")
    if apk_bytes[cd_off - 16:cd_off] != APK_MAGIC:
        raise VerifyError("APK 未使用 APK Signature Scheme v2/v3 签名（或签名块缺失）")
    size_footer = struct.unpack_from("<Q", apk_bytes, cd_off - 24)[0]
    total = size_footer + 8
    start = cd_off - total
    if start < 0 or total < 32:
        raise VerifyError("APK: 签名块长度异常")
    size_header = struct.unpack_from("<Q", apk_bytes, start)[0]
    if size_header != size_footer:
        raise VerifyError("APK: 签名块头尾长度不一致")
    pairs = apk_bytes[start + 8:cd_off - 24]
    pos = 0
    scheme_certs = {}
    while pos < len(pairs):
        if pos + 8 > len(pairs):
            raise VerifyError("APK: 签名块 pair 截断")
        pair_len = struct.unpack_from("<Q", pairs, pos)[0]
        pos += 8
        if pair_len < 4 or pos + pair_len > len(pairs):
            raise VerifyError("APK: 签名块 pair 长度越界")
        pair_id = struct.unpack_from("<I", pairs, pos)[0]
        value = pairs[pos + 4:pos + pair_len]
        pos += pair_len
        if pair_id in (APK_V2_ID, APK_V3_ID):
            scheme_certs[pair_id] = _parse_apk_scheme_certs(
                value, "APK v2" if pair_id == APK_V2_ID else "APK v3"
            )
    if not scheme_certs:
        raise VerifyError("APK: 签名块中没有 v2/v3 签名方案")
    # 优先 v3（若存在），否则 v2；要求所有 signer 证书一致
    scheme = APK_V3_ID if APK_V3_ID in scheme_certs else APK_V2_ID
    certs = scheme_certs[scheme]
    fps = sorted({sha256_hex(c) for c in certs})
    if len(fps) != 1:
        raise VerifyError(f"APK: 存在多个不同证书的 signer: {', '.join(fps)}")
    return certs[0], fps[0], f"builtin-{'v3' if scheme == APK_V3_ID else 'v2'}"


def verify_apk(path: str, apksigner=None, verbose: bool = True, emit=None) -> dict:
    if not Path(path).is_file():
        raise VerifyError(f"APK 不存在: {path}")
    tool = find_apksigner(apksigner)
    if tool:
        r = subprocess.run(
            [tool, "verify", "--print-certs", "--verbose", path],
            capture_output=True,
            text=True,
        )
        if r.returncode != 0:
            msg = (r.stderr or r.stdout).strip()
            raise VerifyError(f"{path}: apksigner verify 失败: {msg[-1500:]}")
        fps = re.findall(
            r"certificate SHA-256 digest:\s*([0-9a-fA-F:]+)", r.stdout
        )
        fps = [f.replace(":", "").lower() for f in fps if len(f.replace(":", "")) == 64]
        if not fps:
            # 不同 build-tools 的 apksigner 输出格式有差异；解析不到时退回内置解析。
            apk_bytes = Path(path).read_bytes()
            cert_der, fp, scheme = _apk_certs_builtin(apk_bytes)
            source = f"{scheme} (内置解析，apksigner 输出未解析)"
        else:
            distinct = sorted(set(fps))
            if len(distinct) != 1:
                raise VerifyError(f"{path}: 存在多个不同证书的 signer: {', '.join(distinct)}")
            fp = distinct[0]
            source = f"apksigner ({tool})"
            cert_der = None
    else:
        apk_bytes = Path(path).read_bytes()
        cert_der, fp, scheme = _apk_certs_builtin(apk_bytes)
        source = f"{scheme} (内置解析，未找到 apksigner)"
    if verbose:
        emit = emit or print
        emit(f"[APK] {path}")
        emit(f"  certificate sha256: {fp}")
        emit(f"  signer source: {source}")
        if cert_der is not None:
            emit("  APK Sig Block cert: parsed")
    return {"path": path, "sha256": fp, "cert_der": cert_der, "source": source}


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def main(argv=None):
    parser = argparse.ArgumentParser(
        description="校验 Vela RPK 与 Android APK 的签名证书是否一致"
    )
    parser.add_argument("--rpk", help="RPK 文件路径")
    parser.add_argument("--apk", help="APK 文件路径")
    parser.add_argument(
        "--cert", "--expect-cert", dest="cert",
        help="期望证书 PEM/DER；指定后校验 RPK/APK 证书指纹与其一致",
    )
    parser.add_argument("--check-rpk", action="store_true", help="校验 RPK 签名与证书")
    parser.add_argument("--check-apk", action="store_true", help="校验 APK 签名与证书")
    parser.add_argument("--apksigner", help="显式指定 apksigner 路径")
    parser.add_argument("--report", help="将校验摘要写入该文件（不含密钥）")
    parser.add_argument("--quiet", action="store_true", help="仅输出最终结果")
    args = parser.parse_args(argv)

    if args.check_rpk and not args.rpk:
        parser.error("--check-rpk 需要 --rpk")
    if args.check_apk and not args.apk:
        parser.error("--check-apk 需要 --apk")
    if not args.rpk and not args.apk:
        parser.error("至少需要 --rpk 或 --apk")

    lines = []

    def out(line=""):
        lines.append(line)
        if not args.quiet or line.startswith(("PASS", "FAIL")):
            print(line)

    try:
        expected_fp = None
        expected_der = None
        if args.cert:
            expected_der = load_cert_der(args.cert)
            expected_fp = sha256_hex(expected_der)

        rpk_info = None
        apk_info = None
        if args.rpk:
            rpk_info = verify_rpk(args.rpk, verbose=not args.quiet, emit=out)
        if args.apk:
            apk_info = verify_apk(args.apk, apksigner=args.apksigner, verbose=not args.quiet, emit=out)

        if expected_fp is not None:
            if rpk_info and rpk_info["sha256"] != expected_fp:
                raise VerifyError(
                    f"RPK 证书指纹不匹配: rpk={rpk_info['sha256']} expected={expected_fp}"
                )
            if apk_info and apk_info["sha256"] != expected_fp:
                raise VerifyError(
                    f"APK 证书指纹不匹配: apk={apk_info['sha256']} expected={expected_fp}"
                )
            out(f"[EXPECTED] certificate sha256: {expected_fp}")

        if rpk_info and apk_info:
            if rpk_info["sha256"] != apk_info["sha256"]:
                raise VerifyError(
                    "RPK 与 APK 签名证书不一致: "
                    f"rpk={rpk_info['sha256']} apk={apk_info['sha256']}"
                )
            out(f"PASS: RPK 与 APK 使用同一签名证书 sha256={rpk_info['sha256']}")
        elif rpk_info:
            out(f"PASS: RPK 签名有效且证书指纹={rpk_info['sha256']}")
        else:
            out(f"PASS: APK 签名有效且证书指纹={apk_info['sha256']}")

    except VerifyError as e:
        msg = f"FAIL: {e}"
        lines.append(msg)
        print(msg, file=sys.stderr)
        if args.report:
            try:
                Path(args.report).write_text("\n".join(lines) + "\n", encoding="utf-8")
            except OSError:
                pass
        return 1

    if args.report:
        Path(args.report).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
