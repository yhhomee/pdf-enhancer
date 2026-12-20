<div align="center">

<img src="assets/logo.svg" alt="PDF Enhancer Logo" width="160">

# PDF Enhancer

**Turn scanned, view-only PDFs into searchable, selectable, copyable PDFs.**

100% local · Chinese + English OCR · Optional AI super-resolution · Never overwrites your originals

[![Version](https://img.shields.io/badge/version-0.1.0-2879fa?style=flat-square)](../../releases)
[![License: AGPL v3](https://img.shields.io/badge/license-AGPL--3.0-blue?style=flat-square)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.12-3776AB?style=flat-square&logo=python&logoColor=white)](requirements.txt)
[![Platform](https://img.shields.io/badge/platform-Windows%20x64%20%7C%20macOS%20arm64-lightgrey?style=flat-square)](#download--install)
[![GUI](https://img.shields.io/badge/GUI-PySide6%20%2F%20Qt-41CD52?style=flat-square&logo=qt&logoColor=white)](https://doc.qt.io/qtforpython-6/)
[![OCR](https://img.shields.io/badge/OCR-RapidOCR%20%2B%20ONNX%20Runtime-orange?style=flat-square)](https://github.com/RapidAI/RapidOCR)
[![Super-resolution](https://img.shields.io/badge/AI%20SR-Real--ESRGAN%20NCNN%20Vulkan-8A2BE2?style=flat-square)](https://github.com/xinntao/Real-ESRGAN)
[![Tests](https://img.shields.io/badge/tests-567%20passed-brightgreen?style=flat-square)](#tests)
[![Privacy](https://img.shields.io/badge/privacy-100%25%20local-success?style=flat-square)](#privacy--local-cache)

[简体中文](README.md) · **English**

</div>

---

> [!NOTE]
> **Disclaimer**
>
> This project was developed with the help of AI, using Codex and Antigravity inside Orca. It is intended for personal research only, is free and open source, and is not used for any commercial purpose.
>
> If anything in this project is inappropriate, please point it out via [Issues](../../issues) and I will address it promptly.

![PDF Enhancer main window](assets/screenshot-main.png)

> [!NOTE]
> The application UI is currently in Chinese only. Button names below are given as "English (中文)" so you can find them.

## Contents

- [What it does](#what-it-does)
- [Highlights](#highlights)
- [Download & install](#download--install)
- [Quick start](#quick-start)
- [How it works](#how-it-works)
- [Choosing a processing mode](#choosing-a-processing-mode)
- [Privacy & local cache](#privacy--local-cache)
- [FAQ](#faq)
- [Run from source](#run-from-source)
- [Build it yourself](#build-it-yourself)
- [Tests](#tests)
- [Project layout](#project-layout)
- [Third-party components & license](#third-party-components--license)

## What it does

A scanned PDF is usually just a stack of images: you can't search it, select text, or copy anything. PDF Enhancer recognizes the Chinese and English text on your machine, overlays it on the original page as an invisible text layer, and writes the result to a new folder. Your original stays untouched.

Drop in several documents at once, or process only some pages, e.g. `1-3, 5`.

## Highlights

| | |
| --- | --- |
| 🔒 **Fully local** | Parsing, recognition and enhancement all run on your machine. No document is ever uploaded. |
| 🈶 **Mixed Chinese/English OCR** | Bundled PP-OCRv6 small detection and recognition models, plus a text-orientation classifier. |
| 📄 **Four output formats** | Layered PDF, text-only PDF, standalone UTF-8 TXT, and per-page JSONL. Pick any combination. |
| 🔍 **Optional AI super-resolution** | Real-ESRGAN 4× via NCNN, GPU-accelerated (Vulkan; via MoltenVK on macOS), to help with blurry small text. |
| 🗂️ **Batch & page selection** | Files run in order, each with its own page range. Pause, resume, cancel and re-queue. |
| 🛡️ **Originals are safe** | Never overwrites originals or existing results. Output goes to a new directory; paths and symlinks are guarded. |
| ♻️ **Local cache** | Identical inputs hit the cache and skip repeated OCR. Retention is configurable, with one-click cleanup. |
| 📦 **No install needed** | Release packages bundle the runtime, OCR models and super-resolution tool. No Python required. |

## Download & install

Open **v0.1.0** on the [**Releases**](../../releases) page and pick the archive matching your machine from **Assets**. The packages already include the runtime, OCR models and super-resolution tool. The auto-generated "Source code" archives are for developers.

| System | File | How to launch |
| --- | --- | --- |
| Windows x64 | `PDFEnhancer-0.1.0-Windows-x64.zip` | Extract fully, open the "PDF 处理工具" folder, and double-click `PDFEnhancer.exe`. When moving it, copy the whole folder including `_internal`. |
| macOS, Apple Silicon | `PDFEnhancer-0.1.0-macOS-arm64.zip` | Extract with Finder, move "PDF 处理工具.app" to Applications, then open it. Keep the links inside the app bundle intact. |

> [!WARNING]
> The Windows build is unsigned. The macOS build is locally signed and not notarized by Apple. Your OS may warn that the developer cannot be verified; please confirm where you got the software.

**System requirements**

- OCR runs on the CPU.
- AI super-resolution needs a usable GPU and graphics driver; on Windows, Vulkan support is required.
- Reserve enough disk space for temporary images, cache and results when processing large files.

## Quick start

**First time?** Choose "OCR only" (仅 OCR) and "Layered PDF" (双层 PDF), then try searching for a line of small text. Also tick "TXT" if you want a recognition result you can open in a text editor.

1. Drag one or more PDFs into the file area on the left. The app inspects them automatically; follow any hints to adjust settings.
2. All pages are processed by default. To try a few pages, click "Settings" (设置) next to the file, enter `1-3, 5` under "Pages" (处理页码), then "Save and return" (保存并返回).
3. On the right, choose a processing mode and output types. Under "Save location & cache" (保存位置与缓存), pick a folder outside the app directory. By default results go to `PDF Enhancer` inside your system Documents folder.
4. Click "Start" (开始处理) at the top right. When it finishes, select the file and click "Folder" (文件夹) to see the results. Open the layered PDF, search for some text in your reader, and copy a paragraph to verify.

Multiple files are processed in order, each with its own result directory inside the same batch. You can pause, resume or cancel; the action takes effect once the current stage ends safely. Cancelled files can be re-queued when the queue is idle. Clearing the list keeps your originals and exported files.

<table>
  <tr>
    <td align="center" valign="top"><b>1 Drop PDFs</b><br><img src="assets/quickstart-1.png" width="440" alt="1 Drop PDFs"></td>
    <td align="center" valign="top"><b>2 Pick pages</b><br><img src="assets/quickstart-2.png" width="440" alt="2 Pick pages"></td>
  </tr>
  <tr>
    <td align="center" valign="top"><b>3 Choose mode</b><br><img src="assets/quickstart-3.png" width="440" alt="3 Choose mode"></td>
    <td align="center" valign="top"><b>4 See results</b><br><img src="assets/quickstart-4.png" width="440" alt="4 See results"></td>
  </tr>
</table>

## How it works

```mermaid
flowchart LR
    A["Original PDF<br/>(read-only)"] --> B["Preflight<br/>encryption / page pixels / mixed pages"]
    B --> C["Page render<br/>200 DPI default"]
    C --> D{"Mode"}
    D -- "OCR only" --> F["RapidOCR<br/>detect · orient · recognize"]
    D -- "OCR + SR" --> E["Real-ESRGAN 4×<br/>NCNN · Vulkan"]
    E --> F
    F --> G["Text-layer validation & alignment"]
    G --> H["Layered PDF"]
    G --> I["Text PDF"]
    G --> J["TXT"]
    G --> K["JSONL"]
    F -.-> L[("Local cache")]
```

## Choosing a processing mode

| Goal | Mode | Result |
| --- | --- | --- |
| Keep the scan as is, add search and copy | OCR only | Keeps the PDF's original image encoding and resolution; adds an invisible text layer to pages that need recognition. |
| Sharper display, still recognize the original | OCR + SR, source = "Original" | Recognizes the original render by default; the upscaled image is used for display. |
| Compare recognition on blurry small text | OCR + SR, source = "Upscaled" | Recognizes the upscaled result. Try one page first and compare line by line with the original-source result. |

AI super-resolution works directly on the rendered page using the native 4× model, with no traditional enhancement beforehand. The app shrinks the input or skips super-resolution to stay within a pixel budget; if it fails or is skipped, the basic render is used and the result says so.

> [!CAUTION]
> **AI can alter fine strokes.** Always check names, numbers and formulas against the original.

### Page range & text direction

- Each file has its own page range. Leave it empty or enter "全部" (all) to process every page. Pages start at 1; duplicates are merged and exported in source order.
- "Keep full document" (保留完整文档) only applies to layered PDFs. If a 10-page document has only page 2 selected, the layered PDF still has 10 pages and only page 2 is processed; other formats export page 2 only.
- A local mixed Chinese/English model is used. "Correct text orientation" is on by default; it detects text-line direction and does not rotate the whole page. Copy order for multi-column, vertical text and complex tables may differ from reading order.

### Resolution & compression

Basic rendering defaults to 200 DPI; set 72–600 DPI under "Advanced settings". In "OCR only", DPI affects only the image used for recognition. In "OCR + SR", "Enhanced compression" controls the display image in the layered PDF, separately from the image fed to OCR.

| Compression | Use case |
| --- | --- |
| Lossless | Stores the enhanced display image as PNG. Good for zoomed inspection; files can be large. |
| Balanced (default) | JPEG, capped at 288 DPI. Good for everyday reading. |
| Compact | JPEG, capped at 216 DPI. Prioritizes smaller files. |

### Output types

The four formats are independent checkboxes; on first launch, Layered PDF and TXT are selected. The table uses `lecture.pdf` as an example.

| Type | Output | Content |
| --- | --- | --- |
| Layered PDF | `lecture.layered.pdf` | Shows the page image; text is searchable and copyable. |
| Text PDF | `lecture.text.pdf` | Black text at the original positions, no scanned background; fonts and table structure are not reconstructed. |
| TXT | `lecture.p.txt` | A standalone UTF-8 text file, separated by page. Untick to skip. |
| JSONL | `lecture.jsonl` | One record per page: page number, text, text boxes, source, and recognition confidence when available. |

## Privacy & local cache

PDF handling, OCR and image enhancement all happen on your machine; documents are never uploaded. Originals and existing results are never overwritten. Cache and run records may contain file paths and recognized text, so clean them manually after processing sensitive documents.

- Click "View cache" (查看缓存) under "Save location & cache" to open the local job directory.
- Retention is 30 days by default, adjustable from 1 to 3650 days. Expired idle job caches and run records are cleaned automatically when processing starts.
- To free space immediately, click "Clean" (清理), review the estimated documents and files, then "Confirm cleanup" (确认清理). Manual cleanup skips jobs that are in use or cannot be verified safely, and keeps originals, results and settings. Re-processing a cleaned document requires recognition again.

## FAQ

<details>
<summary><b>Why can I only find the page header when searching some pages?</b></summary>

Some PDFs contain both selectable text and scanned body text. "OCR only" keeps such mixed pages as they are by default. To recognize the whole page, choose "OCR + SR" and set "Mixed pages" (混合页处理) to "Re-recognize whole page" (整页重新识别). This replaces the original text and vector objects in the output layered PDF with a page image and a new text layer. Try one page first.

</details>

<details>
<summary><b>Why did my file fail the check?</b></summary>

Encrypted files, or files that forbid copying or editing, need an unencrypted copy you are authorized to process. PDFs with forms, attachments, signatures or interactive content may not suit layered-PDF export; choose a text-type format as suggested. If you see "too many page pixels", lower the custom DPI or exclude the affected pages.

</details>

<details>
<summary><b>The job finished, but some pages are flagged. Why?</b></summary>

Check the page numbers listed in the result. If recognition fails on a few pages, the layered PDF keeps the original pages, while text outputs keep page order with the text left empty. If every page to be recognized fails, no output is exported for that document.

</details>

---

## Run from source

For developers. Run commands from the project root and use a separate **Python 3.12.12** environment on each machine, located outside the project.

### 1. Create an environment and install dependencies

**Windows PowerShell** — make sure `python` is x64 Python 3.12.12.

```powershell
python -m venv "$HOME\venvs\pdf-enhancer"
& "$HOME\venvs\pdf-enhancer\Scripts\Activate.ps1"
```

**macOS zsh** — make sure `python3.12` is arm64 Python 3.12.12.

```zsh
python3.12 -m venv "$HOME/venvs/pdf-enhancer"
source "$HOME/venvs/pdf-enhancer/bin/activate"
```

Then, on either platform, install the [runtime and test dependencies](requirements.txt):

```sh
python -m pip install -r requirements.txt
python -m pip check
```

### 2. Prepare offline models and tools

**OCR** — the RapidOCR 3.10.0 package ships the three models below. They should be in `site-packages/rapidocr/models/` of the active Python environment. For offline deployment, prepare the platform's wheels in advance and make sure these files remain after installation. The app never downloads models at run time.

```text
PP-OCRv6_det_small.onnx
PP-OCRv6_rec_small.onnx
ch_ppocr_mobile_v2.0_cls_mobile.onnx
```

**AI super-resolution** — not needed for OCR-only use. This repository keeps only a [resource manifest](tools/realesrgan-manifest.json); it does not distribute Real-ESRGAN programs, models or Windows runtime libraries. To run from source or build, download the 20220424 portable package for your platform from the [official Real-ESRGAN v0.2.5.0 release](https://github.com/xinntao/Real-ESRGAN/releases/tag/v0.2.5.0) and place the files as shown. Release packages ship with verified runtime files.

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

Copy the shared models into `tools/models/` and the current platform's program into its directory. On Windows use only the release `vcomp140.dll`, not the debug runtime. On macOS keep the executable bit. The app verifies size and SHA-256 against the manifest and never downloads or replaces files on its own.

### 3. Launch

From the project root, in the activated environment:

```sh
python -B -m ui
```

### Command line (optional)

You can call the pipeline without the GUI. See `python -B -m pdf_enhancer --help` for all options.

```sh
# Classify pages only: no OCR, no output
python -B -m pdf_enhancer lecture.pdf --inspect

# OCR pages 1–3 and 5, export layered PDF and TXT
python -B -m pdf_enhancer lecture.pdf --pages 1-3,5 --formats layered txt --output-dir ./result
```

## Build it yourself

Prepare the environment and local super-resolution tools first. The first command installs the [build dependencies](requirements-build.txt) into the in-project, Git-ignored `build/build-deps/`; skip it if the right versions are already there. Temporary build directories are removed afterward. The build uses local resources only, downloads nothing, and never overwrites existing results.

### Windows x64 · PowerShell

```powershell
python -m pip install --no-deps --target ".\build\build-deps" -r requirements-build.txt
python -B .\scripts\build_windows.py
```

Output goes to `dist/0.1.0/windows-x64/`: the `PDF 处理工具/` folder and `PDFEnhancer-0.1.0-Windows-x64.zip`.

### macOS arm64 · zsh

```zsh
python -m pip install --no-deps --target "build/build-deps" -r requirements-build.txt
python -B scripts/build_mac.py
```

Output goes to `dist/0.1.0/macos-arm64/`: `PDF 处理工具.app` and `PDFEnhancer-0.1.0-macOS-arm64.zip`.

## Tests

Run from the project root in an environment with the runtime dependencies. The full suite includes local CPU OCR inference; test pages are generated in a temporary directory. On Windows, the symlink-protection tests need an account that may create symbolic links.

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

## Project layout

```text
.
├── ui/               Desktop UI (PySide6): window, queue, per-file settings, cache cleanup
├── pdf_enhancer/     Core: preflight, rendering, OCR, cache, job locks, export and delivery
├── prototype/        Lower-level OCR, super-resolution, text layer and font code
├── scripts/          Windows / macOS build scripts and PyInstaller specs
├── tools/            Real-ESRGAN manifest (add models and binaries yourself, see above)
├── tests/            Automated tests
├── assets/           Logo and README images
├── licenses/         Third-party license texts
└── THIRD_PARTY_LICENSES.md
```

## Third-party components & license

The project uses [PyMuPDF](https://pymupdf.readthedocs.io/) for PDF handling, [PySide6 and Qt](https://doc.qt.io/qtforpython-6/) for the desktop UI, [RapidOCR](https://github.com/RapidAI/RapidOCR) and [ONNX Runtime](https://onnxruntime.ai/) for OCR, and [Real-ESRGAN](https://github.com/xinntao/Real-ESRGAN) with [NCNN](https://github.com/Tencent/ncnn) for super-resolution. Thanks to the contributors of these projects and models.

This project is licensed under the [GNU Affero General Public License v3.0](LICENSE). Licenses and notices for bundled components are in [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md).

<div align="center">

<sub>If this tool saved you from retyping scanned pages, a ⭐ Star is much appreciated.</sub>

</div>
