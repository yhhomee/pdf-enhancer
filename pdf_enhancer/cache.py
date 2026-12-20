"""Atomic, fingerprinted original-OCR records independent of display choices."""
import hashlib
from importlib import metadata
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
import os
import re
from . import runtime
from prototype.ocr_rapid import MODEL_HASHES, OcrResult, parse_result
from prototype.geometry import legacy_horizontal


def sha(path: Path) -> str:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def fingerprint(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode('utf-8')).hexdigest()


def write_json(path: Path, value):
    candidate = path.with_name(path.name + '.tmp-' + uuid4().hex)
    with candidate.open('x', encoding='utf-8') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write('\n')
    os.replace(candidate, path)


OCR_CODE = ('prototype/ocr_rapid.py', 'prototype/ocr_orientation.py', 'prototype/geometry.py',
            'prototype/pdf_to_image.py', 'pdf_enhancer/cache.py')
ENHANCEMENT_CODE = {'ai': 'prototype/ai_enhance.py', 'traditional': 'prototype/enhance.py'}


def source_code_hashes() -> dict:
    """Build-time contents of code-sha256.json, using portable relative names."""
    return {name: sha(runtime.PROJECT_ROOT/name) for name in (*OCR_CODE, *ENHANCEMENT_CODE.values())}


def code_hashes() -> dict:
    if not runtime.frozen():
        return source_code_hashes()
    try:
        hashes = json.loads((runtime.resource_root()/'code-sha256.json').read_text(encoding='utf-8'))
    except FileNotFoundError as exc:
        raise FileNotFoundError(f'Missing packaged code fingerprint manifest: {exc}') from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f'Invalid packaged code fingerprint manifest: {exc}') from exc
    if (not isinstance(hashes, dict) or set(hashes) != {*OCR_CODE, *ENHANCEMENT_CODE.values()} or
            any(not isinstance(v, str) or not re.fullmatch('[0-9a-f]{64}', v) for v in hashes.values())):
        raise ValueError('Invalid packaged code fingerprint manifest')
    return hashes


def engine_fingerprint(hashes: dict | None = None) -> dict:
    if hashes is None:
        hashes = code_hashes()
    root = Path(metadata.distribution('rapidocr').locate_file('rapidocr'))
    models = {}
    for task, (name, expected) in MODEL_HASHES.items():
        path = root / 'models' / name
        if not path.is_file() or sha(path) != expected:
            raise ValueError(f'Local OCR model missing or changed: {name}; no download attempted')
        models[task] = {'name': name, 'sha256': expected}
    result = {'packages': {name: metadata.version(name) for name in ['rapidocr', 'onnxruntime', 'numpy', 'Pillow', 'opencv-python-headless', 'PyMuPDF']},
              'models': models, 'code': {name: hashes[name] for name in OCR_CODE}}
    if runtime.frozen():
        result['runtime'] = 'frozen'
    return result


def load_ocr(path: Path, source_image: Path, size: tuple, expected_key: str) -> OcrResult | None:
    try:
        record = json.loads(path.read_text(encoding='utf-8'))
        payload = record['payload']
        if record['cache_key'] != expected_key or record['sha256'] != fingerprint(payload) or record['source_sha256'] != sha(source_image):
            return None
        if tuple(payload['image_size_O']) != tuple(size) or payload['status'] not in {'ok', 'no_text'}:
            return None
        lines = payload['lines']
        if any('rotation_cw' not in line for line in lines):
            return None
        checked = parse_result(SimpleNamespace(boxes=[x['quad_O'] for x in lines],
                                               txts=[x['text'] for x in lines], scores=[x['score'] for x in lines],
                                               rotations_cw=[x['rotation_cw'] for x in lines],
                                               orientation_scores=[x.get('orientation_score') for x in lines]), tuple(size))
        if checked.status != payload['status'] or [x.reading_order for x in checked.lines] != [x['reading_order'] for x in lines]:
            return None
        if any(x.rotation_cw is None and not legacy_horizontal(x.quad_O) for x in checked.lines):
            return None
        return OcrResult(**{**payload, 'image_size_O': tuple(size), 'lines': checked.lines})
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def save_ocr(path: Path, result: OcrResult, source_image: Path, cache_key: str):
    payload = result.to_dict()
    write_json(path, {'payload': payload, 'sha256': fingerprint(payload), 'source_sha256': sha(source_image), 'cache_key': cache_key})
