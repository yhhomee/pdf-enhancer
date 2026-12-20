# macOS arm64 onedir bundle. Run via scripts/build_mac.py.
from importlib import metadata
from pathlib import Path
import platform
import sys

from PyInstaller.utils.hooks import copy_metadata

project = Path(SPECPATH).parent.resolve()
if sys.platform != 'darwin' or platform.machine() != 'arm64' or sys.version_info[:3] != (3, 12, 12):
    raise SystemExit('Use the macOS arm64 Python 3.12.12 project environment')
# Retain runtime distribution metadata for model lookup, cache keys and job reports.
sys.path.insert(0, str(project))
from pdf_enhancer.distribution import VERSION, ensure_build_path, runtime_metadata
ensure_build_path(project, workpath)
ensure_build_path(project, DISTPATH)
datas = []
for name in runtime_metadata(project):
    datas.extend(copy_metadata(name))
from pdf_enhancer.cache import engine_fingerprint, source_code_hashes, write_json
from prototype.ai_enhance import AIConfig, resolve_tool

ocr = engine_fingerprint()
tool = resolve_tool(AIConfig())
code = Path(workpath)/'code-sha256.json'
write_json(code, source_code_hashes())
datas.append((str(code), '.'))
rapid = Path(metadata.distribution('rapidocr').locate_file('rapidocr'))
for name in ('config.yaml', 'default_models.yaml'):
    datas.append((str(rapid/name), 'rapidocr'))
for model in ocr['models'].values():
    datas.append((str(rapid/'models'/model['name']), 'rapidocr/models'))

binary = Path(tool['binary'])
binaries = [(str(binary), str(binary.parent.relative_to(project)))]
datas.append((str(project/'tools/realesrgan-manifest.json'), 'tools'))
for ext in ('bin', 'param'):
    datas.append((str(Path(tool['model_dir'])/(tool['model']+'.'+ext)), 'tools/models'))

a = Analysis([str(project/'ui/__main__.py')], pathex=[str(project)],
             binaries=binaries, datas=datas, hiddenimports=['rapidocr.main', 'rapidocr.inference_engine.onnxruntime'])
# The pinned arm64 Python binding embeds its CPU runtime. Keep all provider
# plugins and re-evaluate this exact exclusion when the wheel changes.
binaries = [entry for entry in a.binaries if entry[0] != 'onnxruntime/capi/libonnxruntime.1.32.0.dylib']
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='PDFEnhancer',
          console=False, target_arch='arm64', upx=False)

from PySide6.QtGui import QImage

icon = Path(workpath)/'pdf-enhancer.png'
if not QImage(str(project/'ui/pdf-enhancer.svg')).save(str(icon)):
    raise SystemExit('Could not render the application icon')
app = BUNDLE(exe, binaries, a.datas, name='PDF 处理工具.app', icon=str(icon), version=VERSION,
             bundle_identifier='local.pdfenhancer.desktop',
             info_plist={'CFBundleDevelopmentRegion': 'zh_CN', 'CFBundleVersion': '4'})
