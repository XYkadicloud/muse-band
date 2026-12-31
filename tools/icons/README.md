# Muse 手环图标与资产（tools/icons）

本目录是手环端图标 / 应用图标 / 默认头像的**可复现生成脚本、清单说明与许可证**。产物位于 `band/src/common/`。

## 1. 图标来源与许可证

- 来源：[phosphor-icons/core](https://github.com/phosphor-icons/core) 的 `assets/bold/*.svg`（Phosphor Icons，**bold** 字重）。
- 本地克隆：`/root/muse-band/work/icons`（浅克隆 + sparse checkout `assets/bold LICENSE`），固定提交 `2b75f3ad12b420c9504ef05df8d2564a28f8500e`（2026-01-06）。
- 许可证：**MIT**，全文见 [`LICENSE-phosphor`](./LICENSE-phosphor)。
- 只取 SVG 的 `path` 数据，由脚本自行栅格化（不依赖浏览器 / icon font / emoji）。

## 2. 图标清单（48 个 × 7 色 × 3 尺寸）

尺寸：`24`、`32`、`48`（手环设计像素；按 32px 实际尺寸验收）。
颜色（`band/src/common/icons/icons.json` 的 `colors`）：

| 名称 | 值 | 用途 |
| --- | --- | --- |
| white | `#ffffff` | 正文/默认图标 |
| gray | `#98989f` | 次要/未选中 |
| pink | `#ff6688` | 主题色预置（默认） |
| blue | `#0a84ff` | 主题色预置 |
| green | `#30d158` | 主题色预置 |
| purple | `#bf5af2` | 主题色预置 |
| orange | `#ff9f0a` | 主题色预置 |

图标名（即产物文件名，共 48 个）：
`chat-circle, chats, newspaper, target, squares-four, images, gear, power, code, image, arrow-up, caret-left, caret-right, x, warning, list, book-open, folder, clock, check, arrow-clockwise, paper-plane-tilt, plus, question, bookmark, text-aa, bell, wifi-slash, link-break, lightbulb, sidebar-simple, dots-three, caret-down, caret-up, pause, play, stop, eye, file-text, timer, sparkle, cpu, battery, disk, note-pencil, push-pin, backspace, arrow-down`

### 替代（Phosphor bold 中不存在的名字）

| 请求名 | 实际源图标 | 说明 |
| --- | --- | --- |
| `battery` | `battery-high-bold` | Phosphor 无 `battery-bold`；`battery-high` 是带可见电量的通用电池图形（另有 battery-full/low/empty 等可后续按需添加） |
| `disk` | `floppy-disk-bold` | Phosphor 无 `disk-bold`；`floppy-disk` 为软盘/存储通用图形 |

产物文件名仍使用请求名（`battery-32.png`、`disk-32.png`），`icons.json` 里每个图标的 `source` 字段记录真实源名，顶层 `substitutions` 也注明原因。

## 3. 产物结构

```
band/src/common/
├── icons/
│   ├── icons.json                 # 资源清单
│   ├── white/  gray/  pink/  blue/  green/  purple/  orange/
│   │   └── {name}-{24|32|48}.png  # 48 × 3 = 144 个/色，共 1008 个
├── icon.png                       # 192×192 应用图标（Muse 官方原图标）
├── icon_small.png                 # 96×96 小号应用图标（同源缩放）
└── avatar_default.png             # 100×100 默认头像（圆形渐变 + 「ユ」）
tools/icons/
├── build_icons.py                 # 生成脚本
├── preview.html                   # 黑底 / 白底 32px 实际尺寸预览
├── README.md                      # 本文件
└── LICENSE-phosphor               # Phosphor MIT 许可证
```

### 文件格式与体积

- 图标 PNG 为 **PNG8 索引色 + tRNS 透明**（colorType 3，alpha 量化 32 级；RGB 全部吸附为目标色，因此**无白边/杂色**，透明区 alpha=0）。Vela 官方最佳实践（`01-official-quickapp-js/guide/best-practice/business.md:193`）推荐对画质要求不高的图优先用 PNG8 以减小体积、提升帧率。
- 实测体积：**1008 个图标共 321.4 KB（329,070 bytes）**，最大单文件 `white/target-48.png` 678 bytes；每色约 45.9 KB。
- 徽标合计 29.3 KB（官方应用图标缩放后 icon.png ~22 KB、icon_small.png ~8 KB、avatar_default.png ~4.2 KB）。
- 全部资产合计约 **351 KB**，低于 600 KB 预算，因此 5 个主题色也做齐了 24/32/48 三档。

### icons.json 说明

```jsonc
{
  "meta": { "source": "phosphor-icons/core (bold)", "phosphorCommit": "…", "base": "icons/",
            "pathBase": "band/src/common/ (快应用内 /common/)", "format": "PNG8 indexed + tRNS (transparent)", … },
  "colors": { "white": "#ffffff", "gray": "#98989f", "pink": "#ff6688", … },
  "sizes": [24, 32, 48],
  "substitutions": { "battery": { "source": "battery-high", "reason": "…" }, "disk": { … } },
  "icons": {
    "chat-circle": {
      "source": "chat-circle",
      "white": { "24": "icons/white/chat-circle-24.png", "32": "…", "48": "…" },
      "gray": { … }, "pink": { … }, "blue": { … }, "green": { … }, "purple": { … }, "orange": { … }
    }
  }
}
```

- 路径相对 `band/src/common/`（快应用内即 `/common/icons/{color}/{name}-{size}.png`）。
- 访问方式示例：`manifest.icons[name][color][String(size)]` → 拼 `/common/` 前缀给 `<image src>`。

## 4. 应用图标与默认头像

| 文件 | 尺寸 | 说明 |
| --- | --- | --- |
| `band/src/common/icon.png` | 192×192 | **Muse 官方手机客户端原图标**：App Store `Muse from Meta`（bundle id `com.facebook.hatch`，artist Meta Platforms, Inc.）官方 1024×1024 素材 `tools/icons/muse_app_icon_1024.png` 直接 LANCZOS 缩放到 192（白底圆角方块 + 蓝色手写 M，保留原图圆角与描边） |
| `band/src/common/icon_small.png` | 96×96 | 同一官方源缩放到 96；Vela manifest 只要求 192×192，本文件为预留 |
| `band/src/common/avatar_default.png` | 100×100 | 圆形，135° 渐变与原型一致 `#ffb3c2 → #ff6688(60%) → #7a2b3d` + 白色「ユ」（46px 加粗，对应原型 20px/46px 比例）；圆外透明 |

- manifest 参考：`/root/vela-docs-ref/01-official-quickapp-js/guide/framework/manifest.md:11` —「icon：应用图标，提供 192x192 大小的即可」，示例路径 `/Common/icon.png`。
- 说明：应用图标按辰星补充要求使用 **Muse 官方手机客户端原图标**（来源：Apple iTunes Search/Lookup API 返回的 `artworkUrl512` 1024×1024 PNG，获取日期 2026-12-31；原图保存在 `tools/icons/muse_app_icon_1024.png`，脚本存在该文件时自动使用）。`avatar_default.png` 仍为默认渐变「ユ」头像，用于手机尚未同步头像时。
- 徽标用 4× 超采样绘制，RGB 与 alpha 分开 LANCZOS 降采样后合成（真彩 RGBA PNG，逐行自适应滤波 + zlib 9）。

## 5. 生成方法

```bash
# 依赖：python3、numpy、Pillow（pip install numpy pillow）；git
cd /root/muse-band/project
python3 tools/icons/build_icons.py
```

- Phosphor 源默认读 `/root/muse-band/work/icons`，可用 `PHOSPHOR_DIR=/path/to/core` 覆盖；目录不存在时脚本会自动稀疏浅克隆 `assets/bold` 与 `LICENSE`。
- 字体路径默认 `/usr/share/fonts/truetype/wqy/wqy-microhei.ttc`，可用 `FONT_PATH` 覆盖（脚本会校验「ユ」字形存在）。
- 应用图标来源文件：`tools/icons/muse_app_icon_1024.png`（Muse 官方原图标，1024×1024 PNG）；存在时 `icon.png`/`icon_small.png` 直接由它缩放，不再画占位徽标。
- 脚本流程：
  1. 解析 Phosphor SVG 的 `path`（支持 M/L/H/V/C/S/A/Z 及相对命令），弧与三次贝塞尔按 0.04 单位容差展平。
  2. 非零环绕扫描线填充，8×8 超采样降采样得到 alpha（与颜色无关，每图标每尺寸只栅格化一次）。
  3. alpha 量化到 32 级，按颜色生成 PNG8+tRNS（RGB 吸附主题色）。
  4. Pillow 4× 超采样绘制应用图标/头像。
  5. 写出 `icons.json`、`preview.html` 并打印体积汇总。
- 全量重建约 33 秒；脚本可重复运行（会先清理 `icons/*/*.png` 旧文件，不改动其他目录）。
- 环境备注：容器内 Playwright Chromium 启动即 `SIGBUS`（连 `chrome --version` 也崩），因此脚本改用纯 Python（numpy + Pillow）栅格化，无浏览器依赖。

## 6. 预览页

`tools/icons/preview.html`：左/上为**黑底**（手环实际观感，7 色全展示），右/下为**白底**（略去 white，因白底不可见），全部按 **32×32 实际像素**展示并标注图标名与色值；图片相对路径 `../../band/src/common/icons/...`，直接用本地浏览器打开即可。
（598 个 `<img>` 引用已校验全部存在；因容器 Chromium 无法启动，未做浏览器截图，仅静态校验。）

## 7. 抽查结论（ViewImage 放大检查）

检查方式：用 Pillow 把产物拼成 4× 最近邻放大图 / 2–4× 放大图，用 ViewImage 直接查看；抽查图存放在 `/root/muse-band/work/icons-check/`（不属于交付物）。

| 抽查图 | 内容 | 结论 |
| --- | --- | --- |
| `white32_black.png` | 全部 46 个 white 图标 @32px，黑底 4× 放大 | 46 个图形全部正确辨识，无缺笔/错弧（含圆弧较多的 chat-circle、gear、wifi-slash、link-break）；bold 字重笔画在 32px 下清晰，无糊边；无白边/杂色 |
| `pink32_black.png` | 全部 46 个 pink 图标 @32px，黑底 4× 放大 | 颜色准确 `#ff6688`，边缘抗锯齿平滑，无光晕 |
| `gray32_white.png` | 全部 46 个 gray 图标 @32px，白底 4× 放大 | 白底下无白色描边/白边，灰色 `#98989f` 对比适中，轮廓干净 |
| `white48_black.png` | white @48px，黑底 3× 放大 | 大尺寸下弧线平滑、无锯齿台阶 |
| `badges2.png` / `badges3.png` | icon.png（1×/2×）、icon_small.png（3×/1×）、avatar_default.png（2×/4×），深底与白底 | 圆角/圆形边缘干净，渐变平滑无断层；白色「ユ」居中、笔画完整（字形占图标约 64%、头像约 49%，与原型 20/46 比例一致）；四角 alpha=0，白底无杂色 |

程序化校验（全部通过）：

- 966 个 PNG 均可被 Pillow 打开，尺寸为 24/32/48，模式 `P`（索引色）；磁盘文件与 `icons.json` 清单一一对应（无遗漏、无多余）。
- 每色抽检 `gear-48.png`：alpha>0 的像素 RGB **唯一**且等于色表值（如 pink = `(255,102,136)`）；四角 alpha=0；alpha 覆盖 0–255。
- 徽标：`icon.png` 192×192、`icon_small.png` 96×96、`avatar_default.png` 100×100，四角 alpha 均为 0。
- `preview.html` 598 个图片引用全部存在。

## 8. 未决项 / 备注

- 未在真机 / 模拟器验证 PNG8+tRNS 在 Vela `<image>` 组件上的解码表现（容器无可用浏览器/模拟器环境）；若真机对 tRNS 索引透明支持异常，可把 `build_icons.py` 的 `encode_indexed_png` 换为 Pillow 保存 RGBA（体积约增至 2–3 倍，仍可能 < 600KB，需实测）。
- `battery`、`disk` 为替代字形；若后续需要 `battery-full` / `battery-empty` 等状态图标，把名字加进 `REQUESTED` 重新运行即可。
- 应用图标已换为 Muse 官方原图标（内测按要求）；正式发布是否更换由辰星决定。
- 只改动了 `band/src/common/icons/**`、`band/src/common/icon*.png`、`band/src/common/avatar_default.png`、`tools/icons/**`；未改动 `docs/` 与其他目录。
