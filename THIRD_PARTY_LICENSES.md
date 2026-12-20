# PDF 处理工具 · 第三方组件与许可

本应用按 [GNU Affero General Public License 第 3 版](LICENSE) 发布。第三方代码、模型、动态库和数据各自保留原作者的版权及许可条件。下文列出组件来源和适用条款，具体版权声明、授权条件及免责声明见各组件的许可原文。

在取得安装包的 GitHub Release 页面选择同一版本的 **Source code**，即可获取应用源码和构建脚本。源码中的 `requirements.txt` 列出运行及测试依赖，`requirements-build.txt` 列出构建工具。下方提供上游源码入口。再分发时请保留相应的许可、署名和通知，并按适用条款提供对应源码及修改说明。

## PDF 引擎和 Python 运行时

| 组件 | 提供方与许可 | 对应源码 |
|---|---|---|
| PyMuPDF 1.27.2.3、MuPDF 1.27.2 | Artifex Software, Inc. 及贡献者。本应用使用 [AGPLv3 开源许可](https://artifex.com/licensing)。个别文件另有标注，例如该版 PyMuPDF 的 `__init__.py` 标为 [GPL-3.0-only](licenses/GPL-3.0.txt)。 | [PyMuPDF 源码发行包](https://pypi.org/project/pymupdf/1.27.2.3/#files) · [MuPDF 源码包](https://mupdf.com/downloads/archive/mupdf-1.27.2-source.tar.gz) |
| CPython 3.12.12 | Python Software Foundation 及历代版权人。适用 PSF License 和 Python 发行包所附的历史许可及第三方声明。 | [Python 3.12.12](https://www.python.org/downloads/release/python-31212/) · [许可与版权](https://docs.python.org/3.12/license.html) |

## Qt 桌面界面

本应用动态加载 The Qt Company Ltd. 及贡献者提供的 Qt 6.10.1、PySide6-Essentials 6.10.1 和 Shiboken6 6.10.1，使用 Qt Core、Gui、Widgets 及相应平台插件。适用的开源组件按 [GNU LGPL 第 3 版](licenses/LGPL-3.0.txt) 使用，须与 [GNU GPL 第 3 版](licenses/GPL-3.0.txt) 合读。各插件内的第三方代码保留其各自的许可。

- **源码**可从 [Qt 6.10.1](https://download.qt.io/official_releases/qt/6.10/6.10.1/single/) 和 [Qt for Python 6.10.1（含 Shiboken）](https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.10.1-src/) 获取。
- **替换和调试**时，用户可以按照 LGPL 修改或替换相应库、重新链接并运行应用，也可以为调试这些修改进行逆向工程。请在应用副本上操作，使用与原来接口、平台及架构兼容的库。Windows 版的动态库位于应用目录下的 `_internal/`，macOS 版位于应用包的 `Contents/Frameworks/`。保留原有相对路径、插件目录和符号链接。修改 macOS 应用包后可能需要重新签名。
- **重新构建**时，可在独立 Python 环境中使用兼容的 Qt、PySide6 和 Shiboken6 构建，按照项目 README 的平台说明重新打包。参见 [Qt 的开源分发说明](https://www.qt.io/development/open-source-lgpl-obligations)。

## OCR 引擎与模型

[RapidOCR 3.10.0](https://pypi.org/project/rapidocr/3.10.0/) 的工程代码由 RapidOCR Authors 提供，Copyright © 2021 RapidOCR Authors。代码和下列三个模型均适用 [Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0)。原始模型权重的版权归百度及相应的 PaddleOCR 权利人所有。RapidOCR 将上游模型转换或重新封装为 ONNX 格式，并提供配置和元数据。

| 任务 | 本应用使用的模型文件 | 上游模型与来源 |
|---|---|---|
| 检测文字区域 | `PP-OCRv6_det_small.onnx` | [PP-OCRv6 small detection](https://huggingface.co/PaddlePaddle/PP-OCRv6_small_det_onnx) |
| 识别文字 | `PP-OCRv6_rec_small.onnx` | [PP-OCRv6 small recognition](https://huggingface.co/PaddlePaddle/PP-OCRv6_small_rec_onnx) |
| 判断文字方向 | `ch_ppocr_mobile_v2.0_cls_mobile.onnx` | [PaddleOCR 文字方向分类模型](https://github.com/PaddlePaddle/PaddleOCR/blob/main/docs/version2.x/ppocr/model_list.en.md) |

转换版本的具体来源和署名见 RapidOCR 所附的 `MODEL_LICENSES.md` 第 6、7 节及其 `default_models.yaml`。源代码见 [RapidOCR](https://github.com/RapidAI/RapidOCR) 和 [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR)。再分发时保留 Apache 2.0 全文和适用的上游通知，对自行修改的文件注明更改。

[ONNX Runtime 1.32.0](https://github.com/microsoft/onnxruntime) 用于执行模型推理。Copyright © Microsoft Corporation，按 MIT 许可发布。运行时所含其他组件的声明见其 `ThirdPartyNotices.txt`。

## 图像处理与几何计算

| 组件与源码 | 版权和许可 |
|---|---|
| [opencv-python-headless 4.12.0.88](https://pypi.org/project/opencv-python-headless/4.12.0.88/) | Olli-Pekka Heinisuo 及贡献者的 Python 打包脚本采用 MIT。[OpenCV 4.12.0](https://github.com/opencv/opencv/tree/4.12.0) 核心库采用 Apache-2.0。上游二进制包所附 [FFmpeg](https://ffmpeg.org/legal.html) 采用 LGPLv2.1。其他组件见 `LICENSE-3RD-PARTY.txt`。 |
| [NumPy 2.2.6](https://github.com/numpy/numpy/tree/v2.2.6) | NumPy Developers，BSD-3-Clause。随平台提供的数值库及运行库声明见 NumPy 的 `LICENSE.txt`。 |
| [Pillow 12.0.0](https://github.com/python-pillow/Pillow/tree/12.0.0) | Pillow 和原 Python Imaging Library 的作者及贡献者，包括 Secret Labs AB 和 Fredrik Lundh。采用 MIT-CMU，图像编解码库的许可见 Pillow 附带的 `LICENSE`。 |
| [Shapely 2.2.0](https://github.com/shapely/shapely) | Sean C. Gillies、Casper van der Wel 及 Shapely 贡献者，BSD-3-Clause。随包的 [GEOS](https://libgeos.org/) 采用 LGPLv2.1，见 `LICENSE_GEOS`。 |
| [pyclipper 1.4.0](https://github.com/fonttools/pyclipper) | Gregor Ratajc、Lukas Treyer、Maxime Chalton，MIT。 |

## AI 超分辨率

程序在本机调用独立的 `realesrgan-ncnn-vulkan` 可执行文件。工具及模型来源为 [Real-ESRGAN v0.2.5.0 提供的 20220424 便携包](https://github.com/xinntao/Real-ESRGAN/releases/tag/v0.2.5.0)。源码仓库只跟踪资源清单，开发者从该官方 Release 准备本地文件，发布成品另行随 Release 压缩包提供所核验的文件。

| 组件 | 归属与许可 |
|---|---|
| [Real-ESRGAN](https://github.com/xinntao/Real-ESRGAN) | Copyright © 2021 Xintao Wang。项目代码采用 [BSD-3-Clause](licenses/Real-ESRGAN.txt)。 |
| [Real-ESRGAN-ncnn-vulkan](https://github.com/xinntao/Real-ESRGAN-ncnn-vulkan) | Copyright © 2021 Xintao Wang。工具沿用了 [realsr-ncnn-vulkan](https://github.com/nihui/realsr-ncnn-vulkan) 的代码，Copyright © 2019 nihui。两份 [MIT 许可及署名](licenses/Real-ESRGAN-ncnn-vulkan.txt) 一并保留。 |
| [ncnn](https://github.com/Tencent/ncnn) | Copyright © 2017 Tencent。推理引擎采用 BSD-3-Clause，其包含的第三方组件另有许可，详见 [ncnn 许可原文](licenses/ncnn.txt)。 |
| [MoltenVK](https://github.com/KhronosGroup/MoltenVK) | Copyright © The Brenwill Workshop Ltd. 及贡献者。macOS 版 `realesrgan-ncnn-vulkan` 静态链接此库以将 Vulkan 调用转译至 Metal，采用 [Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0)。 |
| `realesrgan-x4plus.bin` 和 `realesrgan-x4plus.param` | 来自上述便携包的通用 4 倍超分模型权重及网络参数。模型的使用和再分发须依据权利人对模型文件的授权。上表中源代码的许可本身不能证明对全部模型文件的再分发权。 |

## Windows 运行库

Windows 版发布包原样随附 Microsoft Visual C++ 运行库，包括超分工具使用的 OpenMP 运行库 `vcomp140.dll`（14.31.31103.0）及随 Python、Qt 等组件附带的其他 Microsoft 运行库。© Microsoft Corporation. All rights reserved. 这些二进制文件受相应的 Microsoft 软件许可条款约束，不得修改，本项目的开源许可不授予其再分发权。下游如需再分发，请遵守 [Microsoft Visual C++ 文件分发要求](https://learn.microsoft.com/en-us/cpp/windows/redistributing-visual-cpp-files) 和[对应版本的可分发文件清单](https://learn.microsoft.com/en-us/visualstudio/releases/2022/redistribution)。

## 其他 Python 依赖

以下为直接或间接依赖。各平台实际包含的文件可能不同。原作者及贡献者保留各自的版权。

| 组件与源码 | 许可和附加说明 |
|---|---|
| [certifi 2026.11.20](https://pypi.org/project/certifi/2026.11.20/#files)、[tqdm 4.70.1](https://pypi.org/project/tqdm/4.70.1/#files) | certifi 包含源自 Mozilla 的根证书数据，采用 [MPL-2.0](https://www.mozilla.org/en-US/MPL/2.0/)。tqdm 按文件适用 MPL-2.0 和 MIT，详见其 `LICENCE`。 |
| [charset-normalizer 3.5.3](https://github.com/jawah/charset_normalizer)、[colorlog 6.12.0](https://github.com/borntyping/python-colorlog)、[PyYAML 6.0.4](https://github.com/yaml/pyyaml)、[six 1.17.0](https://github.com/benjaminp/six)、[urllib3 2.8.0](https://github.com/urllib3/urllib3) | MIT |
| [colorama 0.4.6](https://github.com/tartley/colorama)（Windows）、[idna 3.20](https://github.com/kjd/idna)、[protobuf 7.36.2](https://github.com/protocolbuffers/protobuf) | BSD-3-Clause |
| [OmegaConf 2.4.0](https://github.com/hydra-ecosystem/omegaconf) | BSD-3-Clause，保留 ANTLR Project 的独立署名及许可。 |
| [FlatBuffers 25.12.19](https://github.com/google/flatbuffers)、[Requests 2.34.2](https://github.com/psf/requests) | Apache-2.0，另见 Requests 的 `NOTICE`。 |
| [packaging 26.3](https://github.com/pypa/packaging) | Apache-2.0 或 BSD-2-Clause |

## 测试与构建工具

普通用户无需单独安装这些工具。

- 测试使用 [pytest 8.4.2](https://github.com/pytest-dev/pytest)、[pluggy 1.7.0](https://github.com/pytest-dev/pluggy)、[iniconfig 2.3.1](https://github.com/pytest-dev/iniconfig)（MIT）及 [Pygments 2.21.0](https://github.com/pygments/pygments)（BSD-2-Clause）。
- 构建使用 [setuptools 84.2.1](https://github.com/pypa/setuptools)（MIT）、[PyInstaller 6.22.3](https://pyinstaller.org/en/stable/license.html)（GPLv2 附打包例外，部分文件为 Apache-2.0）和 [pyinstaller-hooks-contrib 2026.11](https://pypi.org/project/pyinstaller-hooks-contrib/2026.11/)（标准钩子 GPL-2.0-or-later，运行时钩子 Apache-2.0）。打包例外不改变应用所用依赖的许可。
- 构建辅助库包括 [altgraph 0.17.5](https://pypi.org/project/altgraph/0.17.5/)、[macholib 1.16.4](https://pypi.org/project/macholib/1.16.4/)、[pefile 2023.2.7](https://pypi.org/project/pefile/2023.2.7/)（MIT）和 [pywin32-ctypes 0.2.3](https://pypi.org/project/pywin32-ctypes/0.2.3/)（BSD-3-Clause）。
