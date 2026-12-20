# Windows x64 onedir. Run via scripts/build_windows.py.
from importlib import metadata
from pathlib import Path
import sys

from PyInstaller.utils.hooks import copy_metadata
from PyInstaller.utils.win32 import versioninfo as vi

sys.path.insert(0, SPECPATH)
from build_windows import NAME, PROJECT, make_icon
from pdf_enhancer.distribution import VERSION, ensure_build_path, runtime_metadata

ensure_build_path(PROJECT, workpath)
ensure_build_path(PROJECT, DISTPATH)
sys.path.insert(0, str(PROJECT))
from pdf_enhancer.cache import engine_fingerprint, sha, source_code_hashes, write_json
from prototype.ai_enhance import AIConfig, resolve_tool

ocr = engine_fingerprint()
tool = resolve_tool(AIConfig())
code = Path(workpath)/'code-sha256.json'
write_json(code, source_code_hashes())
icon = make_icon(Path(workpath))

datas = [(str(code), '.'), (str(icon), 'ui'), (str(PROJECT/'tools/realesrgan-manifest.json'), 'tools')]
package_metadata = []
for name in runtime_metadata(PROJECT):
    package_metadata.extend(copy_metadata(name))
rapid = Path(metadata.distribution('rapidocr').locate_file('rapidocr'))
for name in ('config.yaml', 'default_models.yaml'):
    datas.append((str(rapid/name), 'rapidocr'))
for model in ocr['models'].values():
    datas.append((str(rapid/'models'/model['name']), 'rapidocr/models'))

# The original bundle includes a debug DLL. Only ship the release runtime.
binary = Path(tool['binary'])
tool_dir = str(binary.parent.relative_to(PROJECT))
binaries = [(str(binary), tool_dir), (str(binary.parent/'vcomp140.dll'), tool_dir)]
for ext in ('bin', 'param'):
    datas.append((str(Path(tool['model_dir'])/(tool['model']+'.'+ext)), 'tools/models'))


def version_info(name):
    number = (*map(int, VERSION.split('.')), 1)
    strings = [vi.StringStruct('ProductName', NAME), vi.StringStruct('FileDescription', name),
               vi.StringStruct('OriginalFilename', name+'.exe'), vi.StringStruct('ProductVersion', VERSION),
               vi.StringStruct('FileVersion', VERSION+'.1')]
    return vi.VSVersionInfo(vi.FixedFileInfo(filevers=number, prodvers=number), [
        vi.StringFileInfo([vi.StringTable('080404B0', strings)]),
        vi.VarFileInfo([vi.VarStruct('Translation', [2052, 1200])])])


# Keep the worker's stdin/stdout pipes and independent render entry point.
gui = Analysis([str(PROJECT/'ui/__main__.py')], pathex=[str(PROJECT)])
worker = Analysis([str(PROJECT/'pdf_enhancer/worker_entry.py')], pathex=[str(PROJECT)],
                  datas=datas + package_metadata, binaries=binaries,
                  hiddenimports=['rapidocr.main', 'rapidocr.inference_engine.onnxruntime'])
main = EXE(PYZ(gui.pure), gui.scripts, [], name='PDFEnhancer', exclude_binaries=True,
           console=False, icon=str(icon), version=version_info('PDFEnhancer'), upx=False)
helper = EXE(PYZ(worker.pure), worker.scripts, [], name='pdf-worker', exclude_binaries=True,
             contents_directory='.', console=True, icon=str(icon), version=version_info('pdf-worker'), upx=False)
# The worker lives beside its libraries in the GUI's _internal directory.
app = COLLECT(main, [('pdf-worker.exe', helper.name, 'DATA')], gui.binaries, worker.binaries,
              gui.datas, worker.datas, name=NAME, upx=False)

root = Path(DISTPATH)/NAME/'_internal'
for source, folder in binaries + datas:
    if sha(root/folder/Path(source).name) != sha(Path(source)):
        raise SystemExit(f'Packaged file changed: {source}')
