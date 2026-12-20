<div align="center">

<img src="assets/logo.svg" alt="PDF Enhancer Logo" width="160">

# PDF 处理工具 · PDF Enhancer

**把只能翻看的扫描 PDF，变成可搜索、可选取、可复制的 PDF。**

全程在本机运行 · 中英文识别 · 可选 AI 超分 · 不覆盖原件

[![Version](https://img.shields.io/badge/version-0.1.0-2879fa?style=flat-square)](../../releases)
[![License: AGPL v3](https://img.shields.io/badge/license-AGPL--3.0-blue?style=flat-square)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.12-3776AB?style=flat-square&logo=python&logoColor=white)](requirements.txt)
[![Platform](https://img.shields.io/badge/platform-Windows%20x64%20%7C%20macOS%20arm64-lightgrey?style=flat-square)](#下载与安装)
[![GUI](https://img.shields.io/badge/GUI-PySide6%20%2F%20Qt-41CD52?style=flat-square&logo=qt&logoColor=white)](https://doc.qt.io/qtforpython-6/)
[![OCR](https://img.shields.io/badge/OCR-RapidOCR%20%2B%20ONNX%20Runtime-orange?style=flat-square)](https://github.com/RapidAI/RapidOCR)
[![Super-resolution](https://img.shields.io/badge/AI%20SR-Real--ESRGAN%20NCNN%20Vulkan-8A2BE2?style=flat-square)](https://github.com/xinntao/Real-ESRGAN)
[![Tests](https://img.shields.io/badge/tests-567%20passed-brightgreen?style=flat-square)](#自动化测试)
[![Privacy](https://img.shields.io/badge/privacy-100%25%20local-success?style=flat-square)](#隐私与本机缓存)

**简体中文** · [English](README.en.md)

</div>

---

> [!NOTE]
> **项目声明**
>
> 本项目由 AI 辅助开发，在 Orca 中使用 Codex 和 Antigravity 完成。项目仅用于个人科研，免费开源，不涉及任何商业用途。
>
> 如果项目中有不当之处，欢迎通过 [Issues](../../issues) 及时指出，我会尽快处理。

![PDF 处理工具主界面](assets/screenshot-main.png)

## 目录

- [它能做什么](#它能做什么)
- [亮点](#亮点)
- [下载与安装](#下载与安装)
- [快速开始](#快速开始)
- [工作原理](#工作原理)
- [如何选择处理方式](#如何选择处理方式)
- [隐私与本机缓存](#隐私与本机缓存)
- [常见问题](#常见问题)
- [从源码运行](#从源码运行)
- [自行构建](#自行构建)
- [自动化测试](#自动化测试)
- [项目结构](#项目结构)
- [第三方组件与许可证](#第三方组件与许可证)

## 它能做什么

扫描得到的 PDF 通常只是一叠图片：不能搜索，不能选取，更不能复制。PDF 处理工具在本机识别其中的中英文，把文字作为不可见的文字层叠加到原页面上，并把结果写入新文件夹。原件保持不变。

你可以一次拖入多份文档，也可以只处理其中几页，例如 `1-3, 5`。

## 亮点

| | |
| --- | --- |
| 🔒 **完全本地** | 解析、识别和增强都在本机完成，不上传任何文档。 |
| 🈶 **中英混合识别** | 内置 PP-OCRv6 small 检测与识别模型，另含文字方向分类。 |
| 📄 **四种输出** | 双层 PDF、纯文本 PDF、独立 UTF-8 TXT、按页记录的 JSONL，可独立勾选。 |
| 🔍 **可选 AI 超分** | Real-ESRGAN 4× 模型，借助 GPU（Vulkan；macOS 经 MoltenVK）提升模糊小字的识别效果。 |
| 🗂️ **批量与选页** | 多文件按序处理，每份文件可单独设置页码范围；支持暂停、继续、取消和重新加入。 |
| 🛡️ **不动原件** | 不覆盖原件和已有成品；输出写入新目录，路径与符号链接受保护。 |
| ♻️ **本机缓存** | 相同输入命中缓存即可跳过重复识别；缓存保留天数可调，也可一键清理。 |
| 📦 **免安装** | 发布包自带运行环境、OCR 模型和超分工具，无需安装 Python。 |

## 下载与安装

在本仓库的 [**Releases**](../../releases) 页面打开 **v0.1.0**，从 **Assets** 中选择与你的电脑匹配的压缩包。成品已包含运行环境、OCR 模型和超分工具。GitHub 自动生成的「Source code」压缩包供开发者使用。

| 系统 | 下载文件 | 启动方式 |
| --- | --- | --- |
| Windows x64 | `PDFEnhancer-0.1.0-Windows-x64.zip` | 完整解压，打开「PDF 处理工具」文件夹，双击 `PDFEnhancer.exe`。移动时请连同 `_internal` 整个文件夹一起复制。 |
| macOS，Apple Silicon | `PDFEnhancer-0.1.0-macOS-arm64.zip` | 用 Finder 解压，将「PDF 处理工具.app」移入「应用程序」后打开。请保留应用包内的链接。 |

> [!WARNING]
> Windows 版未签名，macOS 版使用本地签名，未经 Apple 公证。系统可能提示无法验证开发者，请先核实软件来源。

**系统要求**

- OCR 使用 CPU 运行。
- AI 超分需要可用的 GPU 和相应图形驱动；Windows 上需支持 Vulkan。
- 处理大文件时，请为临时图像、缓存和成品预留足够的磁盘空间。

## 快速开始

**第一次使用**，建议先选「仅 OCR」和「双层 PDF」，试着搜索一行小字。如果还需要一份可在文本编辑器里打开的识别结果，同时勾选「TXT」。

1. 将一份或多份 PDF 拖入左侧文件区。程序会自动检查文件，若有提示，按提示调整设置。
2. 默认处理全部页面。要试用几页，点击文件旁的「设置」，在「处理页码」中输入 `1-3, 5`，再点「保存并返回」。
3. 在右侧选择处理方式和保存类型。在「保存位置与缓存」中指定程序目录外的文件夹；首次使用时默认保存到系统「文档」下的 `PDF Enhancer` 文件夹。
4. 点击右上角「开始处理」。结束后选中相应文件，点击「文件夹」查看结果。打开双层 PDF，用阅读器的搜索功能定位原文，再复制一段文字核对。

多份文件按顺序处理，同一批次下每份文件各有独立的结果目录。可以暂停、继续或取消，当前阶段安全结束后操作才会生效。已取消的文件可在队列空闲时点击「重新加入」。清除列表会保留原件和已导出的文件。

<table>
  <tr>
    <td align="center" valign="top"><b>1 拖入 PDF</b><br><img src="assets/quickstart-1.png" width="440" alt="1 拖入 PDF"></td>
    <td align="center" valign="top"><b>2 选择页码</b><br><img src="assets/quickstart-2.png" width="440" alt="2 选择页码"></td>
  </tr>
  <tr>
    <td align="center" valign="top"><b>3 选择方式</b><br><img src="assets/quickstart-3.png" width="440" alt="3 选择方式"></td>
    <td align="center" valign="top"><b>4 查看结果</b><br><img src="assets/quickstart-4.png" width="440" alt="4 查看结果"></td>
  </tr>
</table>

## 工作原理

```mermaid
flowchart LR
    A["PDF 原件<br/>(只读)"] --> B["预检<br/>加密 / 页面像素 / 混合页"]
    B --> C["页面渲染<br/>默认 200 DPI"]
    C --> D{"处理方式"}
    D -- "仅 OCR" --> F["RapidOCR<br/>检测 · 方向 · 识别"]
    D -- "OCR＋超分" --> E["Real-ESRGAN 4×<br/>NCNN · Vulkan"]
    E --> F
    F --> G["文字层校验与对齐"]
    G --> H["双层 PDF"]
    G --> I["纯文本 PDF"]
    G --> J["TXT"]
    G --> K["JSONL"]
    F -.-> L[("本机缓存")]
```

## 如何选择处理方式

| 目标 | 处理方式 | 结果 |
| --- | --- | --- |
| 保留扫描件原貌，增加搜索和复制功能 | 仅 OCR | 保留 PDF 原图的编码和分辨率，在需要识别的页面添加不可见的文字层。 |
| 提高清晰度，仍按原图识别 | OCR＋超分，识别来源选「原图」 | 默认用原始渲染图识别，超分图用于显示。 |
| 比较模糊小字的识别效果 | OCR＋超分，识别来源选「超分后图像」 | 用超分结果识别。建议先选一页，与原图识别结果逐行比较。 |

AI 超分直接处理页面渲染图，使用原生 4× 模型，不预先做传统增强。程序会按像素预算缩小输入或跳过超分；超分失败或跳过时改用基础渲染图，并在结果中提示。

> [!CAUTION]
> **AI 可能改变细小笔画。** 请对照原件复核姓名、数字和公式。

### 页面范围与文字方向

- 每份文件可以分别设置页码。留空或输入「全部」处理所有页。页码从 1 开始，重复页会合并，按原文顺序导出。
- 「保留完整文档」仅对双层 PDF 生效。比如一本 10 页的文档只选第 2 页，在此模式下双层 PDF 仍有 10 页，只有第 2 页参与处理；其他格式仅导出第 2 页。
- 使用本地中英混合模型。「纠正文本方向」默认开启，它判断文字行方向，不旋转整页。多栏、竖排和复杂表格的复制顺序可能与阅读顺序不同。

### 分辨率与压缩

基础渲染默认为 200 DPI，可在「高级设置」中指定 72–600 DPI。「仅 OCR」下，调整 DPI 只影响识别用的渲染图。「OCR＋超分」下，「增强压缩」控制双层 PDF 的显示图，与送入 OCR 的图像分开处理。

| 增强压缩 | 适用场景 |
| --- | --- |
| 无损 | 用 PNG 保存增强后的显示图，适合放大检查，文件可能较大。 |
| 平衡（默认） | JPEG，分辨率上限 288 DPI，适合日常阅读。 |
| 紧凑 | JPEG，分辨率上限 216 DPI，适合优先减小文件体积。 |

### 保存类型

四种格式可以独立勾选，初次启动默认选择双层 PDF 和 TXT。下表以 `讲义.pdf` 为例。

| 保存类型 | 成品 | 内容 |
| --- | --- | --- |
| 双层 PDF | `讲义.layered.pdf` | 显示页面图像，可搜索和复制文字。 |
| 纯文本 PDF | `讲义.text.pdf` | 在原页面位置显示黑色文字，不含扫描底图，不复原字体或表格结构。 |
| TXT | `讲义.p.txt` | 单独的 UTF-8 文本文件，按页分隔。取消勾选即不导出。 |
| JSONL | `讲义.jsonl` | 每页一条记录，包含页码、文字、文字框、来源和可用的识别置信度。 |

## 隐私与本机缓存

PDF 处理、文字识别和图像增强都在本机完成，程序不会上传文档。原件和已有成品不会被覆盖。缓存及运行记录可能包含文件路径和识别文字，处理敏感文档后可以手动清理。

- 在「保存位置与缓存」中点击「查看缓存」可打开本机任务目录。
- 默认保留 30 天，可设置为 1–3650 天。开始处理时会自动清理过期的空闲任务缓存和运行记录。
- 如需立即释放空间，点击「清理」，查看预计可清理的文档和文件数量，再点击「确认清理」。手动清理会跳过正在使用或无法安全确认的任务，保留原件、成品和设置。清理后再次处理同一文档时需要重新识别。

## 常见问题

<details>
<summary><b>为什么有的页面只能搜到页眉？</b></summary>

有些 PDF 同时包含可选文字和扫描正文。「仅 OCR」默认保留这类混合页。需要识别整页时，可以选「OCR＋超分」，将「混合页处理」设为「整页重新识别」。这会在输出的双层 PDF 中将原文字和矢量对象替换为页面图像及新文字层，建议先试一页。

</details>

<details>
<summary><b>为什么文件没有通过检查？</b></summary>

加密或禁止复制、修改的文件需要提供有权处理的未加密副本。含表单、附件、签名或交互内容的 PDF 可能不适合导出双层 PDF，请根据提示选择文本类格式。遇到「页面像素过多」时，可调低自定义 DPI 或排除对应页面。

</details>

<details>
<summary><b>任务完成了，为什么还有页面提示？</b></summary>

请检查结果中标出的页码。个别页面识别失败时，双层 PDF 会保留原页，文本类输出会保留页序并留空相应文字。所有待识别页面均失败时，不会导出该文档的成品。

</details>

---

## 从源码运行

以下步骤供开发者使用。请在项目根目录执行命令，每台机器使用独立的 **Python 3.12.12** 环境，环境目录放在项目外。

### 1. 创建环境并安装依赖

**Windows PowerShell**，确认 `python` 指向 x64 的 Python 3.12.12。

```powershell
python -m venv "$HOME\venvs\pdf-enhancer"
& "$HOME\venvs\pdf-enhancer\Scripts\Activate.ps1"
```

**macOS zsh**，确认 `python3.12` 为 arm64 的 Python 3.12.12。

```zsh
python3.12 -m venv "$HOME/venvs/pdf-enhancer"
source "$HOME/venvs/pdf-enhancer/bin/activate"
```

激活后在任一平台安装[运行和测试依赖](requirements.txt)。

```sh
python -m pip install -r requirements.txt
python -m pip check
```

### 2. 准备离线模型和工具

**OCR**　RapidOCR 3.10.0 安装包自带以下三个模型，应位于当前 Python 环境的 `site-packages/rapidocr/models/` 中。离线部署时可预先准备对应平台的依赖安装包，确保安装后保留这三个文件。程序在处理时不会自动补下载。

```text
PP-OCRv6_det_small.onnx
PP-OCRv6_rec_small.onnx
ch_ppocr_mobile_v2.0_cls_mobile.onnx
```

**AI 超分**　仅使用 OCR 时无需单独准备超分工具。源码仓库只保留[资源清单](tools/realesrgan-manifest.json)，不分发 Real-ESRGAN 程序、模型或 Windows 运行库。需要源码运行或自行构建时，请从 [Real-ESRGAN v0.2.5.0 官方 Release](https://github.com/xinntao/Real-ESRGAN/releases/tag/v0.2.5.0) 下载对应平台的 20220424 便携包，并按下列目录放入项目。发布成品会随 Release 压缩包提供已经核验的运行文件。

```text
tools/
├── realesrgan-manifest.json
├── models/
│   ├── realesrgan-x4plus.bin
│   └── realesrgan-x4plus.param
├── realesrgan-ncnn-vulkan-20220424-windows/
│   ├── realesrgan-ncnn-vulkan.exe
│   └── vcomp140.dll
└── realesrgan-ncnn-vulkan-20220424-macos/
    └── realesrgan-ncnn-vulkan
```

从下载包中复制通用模型到 `tools/models/`，复制当前平台程序到对应目录。Windows 只使用正式的 `vcomp140.dll`，不要复制调试版运行库。macOS 上请保留程序的可执行权限。程序会按清单校验大小和 SHA-256，不会自动下载或替换文件。

### 3. 启动程序

在已激活的环境中，从项目根目录运行：

```sh
python -B -m ui
```

### 命令行（可选）

不使用界面时，可直接调用处理流程。完整参数见 `python -B -m pdf_enhancer --help`。

```sh
# 只检查页面类型，不做 OCR，也不生成输出
python -B -m pdf_enhancer 讲义.pdf --inspect

# 识别第 1–3、5 页，导出双层 PDF 和 TXT
python -B -m pdf_enhancer 讲义.pdf --pages 1-3,5 --formats layered txt --output-dir ./结果
```

## 自行构建

先准备好上述环境和本机超分工具。第一条命令将[构建依赖](requirements-build.txt)安装到项目内、已被 Git 忽略的 `build/build-deps/`；已有对应版本时可直接运行第二条命令。构建临时目录会在完成后自动删除，构建使用本机资源，不自动下载工具，也不会覆盖已有成品。

### Windows x64 · PowerShell

```powershell
python -m pip install --no-deps --target ".\build\build-deps" -r requirements-build.txt
python -B .\scripts\build_windows.py
```

输出到 `dist/0.1.0/windows-x64/`，包含 `PDF 处理工具/` 和 `PDFEnhancer-0.1.0-Windows-x64.zip`。

### macOS arm64 · zsh

```zsh
python -m pip install --no-deps --target "build/build-deps" -r requirements-build.txt
python -B scripts/build_mac.py
```

输出到 `dist/0.1.0/macos-arm64/`，包含 `PDF 处理工具.app` 和 `PDFEnhancer-0.1.0-macOS-arm64.zip`。

## 自动化测试

在项目根目录使用已安装运行依赖的环境。完整测试包含本地 CPU OCR 推理，测试页面在临时目录中生成。Windows 上的链接保护测试需要当前账户具备创建符号链接的权限。

**Windows PowerShell**

```powershell
$previousPlatform = $env:QT_QPA_PLATFORM
try {
    $env:QT_QPA_PLATFORM = "offscreen"
    python -B -m pytest -q
} finally {
    $env:QT_QPA_PLATFORM = $previousPlatform
}
```

**macOS zsh**

```zsh
QT_QPA_PLATFORM=offscreen python -B -m pytest -q
```

## 项目结构

```text
.
├── ui/               桌面界面（PySide6）：窗口、队列、逐文件设置、缓存清理
├── pdf_enhancer/     处理核心：预检、渲染、OCR、缓存、任务锁、导出与交付
├── prototype/        OCR、超分、文字层与字体等底层实现
├── scripts/          Windows / macOS 构建脚本与 PyInstaller spec
├── tools/            Real-ESRGAN 资源清单（模型与程序需自行放入，见上文）
├── tests/            自动化测试
├── assets/           Logo 与 README 配图
├── licenses/         第三方许可证原文
└── THIRD_PARTY_LICENSES.md
```

## 第三方组件与许可证

项目使用 [PyMuPDF](https://pymupdf.readthedocs.io/) 处理 PDF，使用 [PySide6 与 Qt](https://doc.qt.io/qtforpython-6/) 构建桌面界面，使用 [RapidOCR](https://github.com/RapidAI/RapidOCR) 和 [ONNX Runtime](https://onnxruntime.ai/) 运行 OCR，使用 [Real-ESRGAN](https://github.com/xinntao/Real-ESRGAN) 与 [NCNN](https://github.com/Tencent/ncnn) 进行图像超分。感谢这些项目及模型的贡献者。

本项目采用 [GNU Affero General Public License v3.0](LICENSE)。随附组件各自适用的许可及声明见[第三方许可说明](THIRD_PARTY_LICENSES.md)。

<div align="center">

<sub>如果这个工具帮你省下了手动录入的时间，欢迎点一个 ⭐ Star。</sub>

</div>
