"""Sequential document processing with explicit page policy and safe publication."""
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from importlib import metadata
import json
import math
import os
from pathlib import Path
import platform
import tempfile
import shutil
import time
from uuid import uuid4
import numpy as np
from PIL import Image
import pymupdf
from prototype.ai_enhance import AIConfig, AIError, MAX_OUTPUT_PIXELS, SCALE, enhance_ai
from prototype.ocr_rapid import LocalOCR
from prototype.pdf_to_image import RenderedPage, render_page
from prototype.text_validation import normalized_content
from prototype.textlayer import prepare_ocr_geometry, write_searchable
from . import runtime
from .assembler import assemble, publish, render_hashes, validate_document
from .cache import (ENHANCEMENT_CODE, code_hashes, engine_fingerprint, fingerprint, load_ocr,
                    save_ocr, sha, write_json)
from .image_encode import encode_display
from .original import finalize_original_page, verify_original_images
from .inspector import inspect_document
from .job_lock import running_lock
from .paths import clean_jobs, default_job_dir, retention_days
from .preflight import export_render_pages, plan_pages
from .delivery import delivery_record_path, directory_identity
from .exports import native_record, ocr_record, export_names, artifact, write_text_exports
from prototype.geometry import page_transform

REPORT_CHECKPOINT_PAGES = 8
PAGE_INTERMEDIATES = (
    'source.png', 'ai-input.png', 'ai.png', 'traditional.png', 'display.png', 'display.jpg',
    'unencoded.pdf', 'page.pdf', 'page.reference.pdf',
)


@dataclass(frozen=True)
class Options:
    dpi: int | None = None
    enhance: str = 'none'
    preset: str = 'balanced'
    mixed_policy: str = 'error'
    retries: int = 1
    max_page_pixels: int = 40_000_000
    ocr_max_side: int = 2000
    det_side: int = 736
    ai_tile: int = 64
    ai_timeout: float = 300
    ocr_source: str = 'original'
    pages: str = ''
    output_scope: str = 'selected'
    ocr_language: str = 'zh-en'
    correct_orientation: bool = True
    export_formats: tuple[str, ...] = ('layered', 'txt')
    naming: str = 'legacy'
    page_failure: str = 'error'

    def __post_init__(self):
        if self.page_failure not in ('error', 'degrade'):
            raise ValueError('Invalid page failure policy')
        if not isinstance(self.pages, str) or not isinstance(self.output_scope,str) or self.output_scope not in {'selected', 'complete'}:
            raise ValueError('Invalid page selection or output scope')
        if self.ocr_language != 'zh-en' or type(self.correct_orientation) is not bool:
            raise ValueError('Only the local zh-en OCR model and a boolean orientation option are supported')
        if not isinstance(self.naming,str) or self.naming not in {'legacy', 'desktop'}:
            raise ValueError('Invalid output naming mode')
        if (not isinstance(self.export_formats, (tuple, list)) or not self.export_formats or
            any(not isinstance(f, str) or f not in {'layered','text','txt','jsonl'} for f in self.export_formats)):
            raise ValueError('Select at least one supported export format')
        formats = set(self.export_formats)
        object.__setattr__(self, 'export_formats', tuple(f for f in ('layered','text','txt','jsonl') if f in formats))
        if self.enhance not in {'none', 'traditional', 'ai'} or self.preset not in {'original', 'lossless', 'balanced', 'compact'} or self.mixed_policy not in {'error', 'preserve', 'redo'}:
            raise ValueError('Invalid enhancement, preset, or mixed-page policy')
        if self.preset == 'original' and self.enhance != 'none':
            raise ValueError('original preset requires no enhancement; choose a separate output encoding for enhanced images')
        if self.ocr_source not in {'original', 'enhanced'} or (self.ocr_source == 'enhanced' and self.enhance == 'none'):
            raise ValueError('Enhanced OCR requires an enhancement; choose --enhance traditional or ai')
        for name, low, high in [('retries', 0, 3), ('max_page_pixels', 1, 40_000_000), ('ocr_max_side', 64, 20000), ('det_side', 64, 20000)]:
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
                raise ValueError(f'Invalid {name}; expected integer {low}..{high}')
        if self.dpi is not None and (isinstance(self.dpi, bool) or not isinstance(self.dpi, int) or not 72 <= self.dpi <= 600):
            raise ValueError('DPI must be an integer between 72 and 600')
        AIConfig(tile=self.ai_tile, timeout=self.ai_timeout)

    @property
    def render_dpi(self):
        return self.dpi if self.dpi is not None else 200


def _replace_display(raw: Path, image: Path, output: Path, size: tuple):
    with pymupdf.open(raw) as doc:
        page = doc[0]
        page.replace_image(page.get_images()[0][0], filename=str(image))
        doc.subset_fonts(fallback=False)
        doc.save(output, garbage=4, deflate=True, deflate_images=True, deflate_fonts=True, use_objstms=1)
    with pymupdf.open(output) as doc:
        page = doc[0]; drawn = page.get_image_info(xrefs=True)
        if len(drawn) != 1 or list((drawn[0]['width'], drawn[0]['height'])) != list(size):
            raise ValueError('Encoded display geometry mismatch')
        xref = drawn[0]['xref']
        with Image.open(image) as encoded:
            if encoded.format == 'JPEG':
                if doc.xref_get_key(xref, 'Filter')[1] != '/DCTDecode' or doc.xref_stream_raw(xref) != image.read_bytes():
                    raise ValueError('JPEG bytes were unexpectedly changed during PDF embedding')
    reference = output.with_suffix('.reference.pdf')
    with pymupdf.open() as doc:
        with pymupdf.open(raw) as original:
            page = doc.new_page(width=original[0].rect.width, height=original[0].rect.height)
        page.insert_image(page.rect, filename=str(image), keep_proportion=False)
        doc.save(reference)
    expected = render_hashes(reference)[0]
    if render_hashes(output)[0] != expected:
        raise ValueError('Encoded display changed by hidden text')
    return expected



def _enhance_ai_page(rendered: RenderedPage, options: Options) -> tuple[Path, dict]:
    ai_input = rendered.image_path
    output = ai_input.with_name('ai.png')
    w, h = rendered.image_size
    limit = min(MAX_OUTPUT_PIXELS, options.max_page_pixels)
    report = {'mode': 'ai', 'budget_limit': limit}
    if w * h * SCALE**2 > limit:
        scale = math.sqrt(limit / (w * h * SCALE**2))
        tw, th = math.floor(w * scale), math.floor(h * scale)
        if min(tw, th) < 1 or (tw * SCALE <= w and th * SCALE <= h):
            reason = ('AI input would have an axis below one pixel' if min(tw, th) < 1
                      else 'Budgeted 4x output would not exceed the base render on either axis')
            return ai_input, {**report, 'status': 'skipped', 'fallback': 'original', 'reason': reason}
        ai_input = ai_input.with_name('ai-input.png')
        with Image.open(rendered.image_path) as image:
            image.resize((tw, th), Image.Resampling.LANCZOS).save(ai_input)
        report['ai_input_scaled_from_px'] = [w, h]
        w, h = tw, th
    report['ai_input_size_px'] = [w, h]
    try:
        result = enhance_ai(ai_input, output, AIConfig(tile=options.ai_tile, timeout=options.ai_timeout))
    except AIError as exc:
        return rendered.image_path, {**exc.report, **report, 'fallback': 'original'}
    return output, {**result, **report}


def _ocr_budget(size, options):
    """Bound the locked RapidOCR 3.10 global resize/padding and min-side tensor.

    Use its actual integer + round-to-32 rules: rounding a short side upward as
    an estimate can underestimate the detector's later min-side enlargement.
    This is a pixel bound; model weights and other buffers require extra memory.
    """
    w, h = size
    def snap(value):
        return int(round(int(value)/32)*32)
    def check(a, b):
        if min(a, b) <= 0 or a*b > options.max_page_pixels:
            raise ValueError('OCR preprocessor/detector tensor exceeds max_page_pixels before allocation')
    check(w, h)
    if max(w, h) > options.ocr_max_side:
        scale = options.ocr_max_side/max(w, h)
        w, h = snap(w*scale), snap(h*scale)
        check(w, h)
    if min(w, h) < 30:
        scale = 30/min(w, h)
        w, h = snap(w*scale), snap(h*scale)
        check(w, h)
    if h <= 30 or w/h > 8:
        h = max(int(w/8), 30)*2
        check(w, h)
    scale = max(1, options.det_side/min(w, h))
    dw, dh = snap(w*scale), snap(h*scale)
    check(dw, dh)
    return {'global_size_bound': [w, h], 'detector_size_bound': [dw, dh], 'max_pixels': options.max_page_pixels}


def run_document(source: Path, output_dir: Path, options: Options,
                 *, work_dir: Path | None = None, event_callback=None,
                 expected_input_sha256: str | None = None, control=None, verify_delivery=None) -> dict:
    source = Path(source).expanduser().resolve()
    output_dir = Path(output_dir).expanduser().absolute()
    # lexists also refuses dangling symlinks. Never resolve through destination.
    if os.path.lexists(output_dir):
        raise FileExistsError(f'Refusing to overwrite {output_dir}')
    if not source.is_file():
        raise FileNotFoundError(source)
    input_hash = sha(source)
    if expected_input_sha256 is not None and input_hash != expected_input_sha256:
        raise ValueError('Input file changed since inspection; inspect again')
    default = default_job_dir(input_hash)
    work = Path(work_dir or default).expanduser().resolve()
    runtime.check_destination(work)
    resolved_output = output_dir.resolve()
    runtime.check_destination(resolved_output, output=True)
    if resolved_output.is_relative_to(default.parent.resolve()) or source.is_relative_to(default.parent.resolve()):
        raise ValueError('Input and output must be outside the default cache directory')
    if work == resolved_output or work.is_relative_to(resolved_output) or resolved_output.is_relative_to(work):
        raise ValueError('Output and work directories must be separate')
    work.mkdir(parents=True, exist_ok=True)
    with running_lock(work) as recovered_pid:
        warnings = clean_jobs(retention_days())[1] if work_dir is None else []
        report = _run_job(source, output_dir, options, work, input_hash, event_callback, control,
                          recovered_pid=recovered_pid, cleanup_warnings=warnings)
        # Manual cleanup can remove the delivery record as soon as this lock is released.
        if report['status'] == 'ok' and verify_delivery is not None:
            return verify_delivery(report)
        return report


def _cleanup_page_intermediates(job: Path, pages: list[dict]) -> list[str]:
    warnings = []
    for page in pages:
        folder = job/f"{page['page']:06d}"
        try:
            if folder.is_symlink() or not folder.is_dir():
                continue
            if page['status'] == 'degraded':
                shutil.rmtree(folder)
                continue
        except OSError as exc:
            warnings.append(f'Page {page["page"]}: could not inspect intermediates for cleanup: {exc}')
            continue
        for name in PAGE_INTERMEDIATES:
            try:
                (folder/name).unlink(missing_ok=True)
            except OSError as exc:
                warnings.append(f'Page {page["page"]}: could not remove intermediate {name}: {exc}')
    return warnings


def _run_job(source, output_dir, options, work, input_hash, event_callback=None, control=None, *, recovered_pid=None, cleanup_warnings):
    from .control import TaskCancelled
    job = work/'runs'/uuid4().hex
    job.mkdir(parents=True)
    report = {'status': 'running', 'stage': 'preflight', 'source': str(source), 'input_sha256': input_hash,
              'timestamp': datetime.now(timezone.utc).isoformat(), 'options': asdict(options),
              'completed_page_count':0, 'render_dpi': options.render_dpi, 'pages': [], 'error_pages': [], 'degraded_pages': [], 'warnings': cleanup_warnings,
              'report_path': str(job/'report.json'), 'work_directory': str(work),
              'environment': {'os': platform.platform(), 'architecture': platform.machine(), 'python': platform.python_version(),
                              'packages': {d.metadata['Name']: d.version for d in metadata.distributions()}},
              'reader_checks': 'pending; native reader selection/copy/search not performed',
              'limitations': ['Direction-aware affine OCR lines including oblique angles; unmeasured legacy lines limited to +/-15 degrees; no layout reconstruction, vertical typesetting or deskew',
                              'No target-MB guarantee, encrypted input, forms or signatures',
                              'AI may alter glyphs; neither OCR source guarantees transcription accuracy',
                              'Interrupted publication requires its local completion record and verification of every selected artifact']}
    if recovered_pid is not None:
        report['warnings'].append(f'Recovered stale running.lock from PID {recovered_pid}, which no longer exists')
    start = time.perf_counter()
    staging = None
    def emit(kind, **fields):
        if kind=='page_done':
            report['completed_page_count'] += 1
        if event_callback is not None:
            event_callback({'type': kind, 'selected_page_count':report.get('selected_page_count',0),
                            'completed_page_count':report['completed_page_count'], 'page_count': report.get('inspection', {}).get('page_count', 0), **fields})
    def stage(name, page=None):
        emit('stage_started', stage=name, page=page)
        checkpoint()
    def control_event(state):
        emit('control_state', state=state)
    def checkpoint():
        if control is not None:
            control.checkpoint(control_event)
    try:
        stage('preflight')
        inspection = inspect_document(source)
        report['inspection'] = inspection
        report['limitations'].extend(inspection['limitations'])
        if set(options.export_formats) & {'text','txt','jsonl'}:
            report['limitations'].append('Text-only exports contain selected-page text and do not carry interactive links, bookmarks or named destinations')
        admission = plan_pages(inspection, options)
        report['issues'] = admission['issues']
        report['warnings'].extend(admission['warnings'])
        actions = admission['actions']
        selected = admission['selected_pages']
        layered_pages, hash_pages = export_render_pages(inspection['page_count'], selected, options)
        report.update(selected_pages=selected, selected_page_count=len(selected), layered_source_pages=layered_pages)
        if options.output_scope == 'complete' and len(selected) < inspection['page_count']:
            report['warnings'].append('完整文档仅适用于双层PDF；纯文本PDF、TXT和JSONL仅包含选中页。')
        if not admission['allowed']:
            report['error_pages'] = admission['error_pages']
            raise ValueError('; '.join(admission['errors']))
        stage('source_validation')
        original_pixels = [None] * inspection['page_count']
        hashes = render_hashes(source,hash_pages) if hash_pages else []
        for n,digest in zip(hash_pages,hashes):
            original_pixels[n-1] = digest
        report['stage'] = 'pages'
        code = code_hashes() if 'ocr' in actions else None
        provenance = engine_fingerprint(code) if code else None
        report['ocr_fingerprint'] = provenance
        engine = None
        replacements, texts, pixels, records = {}, [], [], {}
        for index, page in enumerate(inspection['pages']):
            row = {'selected': index+1 in selected, 'page': index+1, 'kind': page['kind'], 'action': actions[index], 'status': 'running', 'stage': 'start'}
            report['pages'].append(row)
            warning_start = len(report['warnings'])
            try:
                if not row['selected'] and ('layered' not in options.export_formats or index+1 not in layered_pages):
                    row.update(status='skipped',stage='done')
                    texts.append('');pixels.append(None)
                    continue
                if row['selected']:
                    emit('page_started', page=index+1, stage='start')
                checkpoint()
                if actions[index] == 'preserve':
                    with pymupdf.open(source) as doc:
                        texts.append(doc[index].get_text(sort=False))
                    if row['selected']:
                        records[index+1] = native_record(source,index)
                    pixels.append(original_pixels[index])
                    row.update(status='ok', stage='done')
                    if row['selected']:
                        emit('page_done', page=index+1, stage='done')
                    if row['selected'] and page['kind'] != 'native_text':
                        report['warnings'].append(f'Page {index+1} preserved by the mixed-page policy; scanned body may remain unsearchable')
                    continue
                if page['kind'] in {'mixed', 'uncertain_or_special'}:
                    warning = f'Page {index+1} rasterized for OCR by redo policy'
                    if 'layered' in options.export_formats:
                        warning += '; original vector/text objects are replaced in the layered PDF'
                    report['warnings'].append(warning)
                width, height = page['visible_size_pt']
                budget = math.ceil(width*options.render_dpi/72) * math.ceil(height*options.render_dpi/72)
                if budget > options.max_page_pixels:
                    raise ValueError(f'Page exceeds max_page_pixels={options.max_page_pixels} before raster allocation')
                folder = job/f'{index+1:06d}'; folder.mkdir()
                row['stage'] = 'render'
                stage('render', index+1)
                rendered = render_page(source, index+1, folder/'source.png', options.render_dpi)
                row['source'] = rendered.source
                display = rendered.image_path
                row['stage'] = 'enhancement'
                stage('enhancement', index+1)
                row['enhancement'] = {'mode': options.enhance, 'status': 'skipped'}
                if options.enhance == 'ai':
                    display, enhancement = _enhance_ai_page(rendered, options)
                    row['enhancement'] = enhancement
                    if enhancement.get('fallback') == 'original':
                        if enhancement['status'] == 'skipped':
                            report['warnings'].append(f'第 {index+1} 页超出 AI 像素预算，已跳过超分，使用 {options.render_dpi} DPI 渲染图。')
                        else:
                            report['warnings'].append(f'Page {index+1}: AI failed; using the {options.render_dpi} DPI base render.')
                elif options.enhance == 'traditional':
                    from prototype.enhance import EnhanceConfig, enhance_image
                    display = folder/'traditional.png'
                    row['enhancement'] = enhance_image(rendered.image_path, display, EnhanceConfig())
                checkpoint()
                used = 'enhanced' if options.ocr_source == 'enhanced' and display != rendered.image_path else 'original'
                ocr_rendered = rendered
                if used == 'enhanced':
                    with Image.open(display) as image:
                        ocr_size = image.size
                    ocr_rendered = RenderedPage(display, ocr_size, rendered.page_size,
                                                {'input_mode': 'enhanced full visible canvas', 'source_S': rendered.source})
                elif options.ocr_source == 'enhanced':
                    report['warnings'].append(f'Page {index+1}: enhanced OCR unavailable; original OCR used after enhancement fallback')
                row.update(ocr_source_requested=options.ocr_source, ocr_source_used=used,
                           ocr_input={'path': str(ocr_rendered.image_path), 'size_px': list(ocr_rendered.image_size),
                                      'sha256': sha(ocr_rendered.image_path)})
                identity = {'input': input_hash, 'page': index+1, 'dpi': options.render_dpi,
                            'max_side': options.ocr_max_side, 'det_side': options.det_side, 'engine': provenance,
                            'language':options.ocr_language, 'correct_orientation':options.correct_orientation}
                if used == 'enhanced':
                    implementation = code[ENHANCEMENT_CODE[options.enhance]]
                    identity.update(ocr_source='enhanced', ocr_image_sha256=row['ocr_input']['sha256'],
                                    enhancement={'mode': options.enhance, 'implementation_sha256': implementation,
                                                 'config': row['enhancement'].get('config'),
                                                 'ai_tile': options.ai_tile if options.enhance == 'ai' else None,
                                                 'tool': row['enhancement'].get('tool')})
                key = fingerprint(identity)
                cache = work/'cache'/key
                cache.mkdir(parents=True, exist_ok=True)
                row['stage'] = 'ocr'
                stage('ocr', index+1)
                row['ocr_allocation_budget'] = _ocr_budget(ocr_rendered.image_size, options)
                result = load_ocr(cache/'ocr.json', ocr_rendered.image_path, ocr_rendered.image_size, key)
                row.update(ocr_cache_hit=result is not None, ocr_attempts=0, ocr_cache_key=key)
                if result is None:
                    for attempt in range(options.retries+1):
                        checkpoint()
                        row['ocr_attempts'] = attempt+1
                        try:
                            if engine is None:
                                engine = LocalOCR(max_side=options.ocr_max_side, det_side=options.det_side,
                                                  correct_orientation=options.correct_orientation, language=options.ocr_language)
                            result = engine.recognize(ocr_rendered.image_path)
                            if result.status == 'failed':
                                raise RuntimeError(result.error)
                            save_ocr(cache/'ocr.json', result, ocr_rendered.image_path, key)
                            break
                        except (TaskCancelled, OSError, MemoryError):
                            raise
                        except Exception as exc:
                            checkpoint()
                            row.setdefault('ocr_errors', []).append(f'{type(exc).__name__}: {exc}')
                            if attempt == options.retries:
                                raise
                row['ocr_status'] = result.status
                write_json(folder/'ocr.json', result.to_dict())
                row['stage'] = 'textlayer'
                stage('textlayer', index+1)
                if 'layered' not in options.export_formats:
                    placements, warnings = prepare_ocr_geometry(result, page_transform(ocr_rendered.image_size, rendered.page_size))
                    transform = {'lines': [geometry for _, geometry in placements], 'warnings': warnings}
                    row['transform'] = transform
                    row['warnings'] = warnings
                    row['ocr_status'] = 'ok' if placements else 'no_text'
                    report['warnings'].extend(f'Page {index+1}: {warning}' for warning in warnings)
                    records[index+1] = ocr_record(index+1,rendered.page_size,result,transform,options.ocr_source,used)
                    texts.append(records[index+1]['text']);pixels.append(original_pixels[index])
                    row.update(status='ok',stage='done')
                    emit('page_done',page=index+1,stage='done')
                    continue
                raw = folder/'unencoded.pdf'
                preserve_original = options.preset == 'original'
                display_args = {'display_pdf':(source, index)} if preserve_original else {'display_image':display}
                if used == 'original' and display != rendered.image_path and 'ai_input_scaled_from_px' in row['enhancement']:
                    display_args['display_rounding_px'] = SCALE
                transform, validation = write_searchable(ocr_rendered, result, raw, **display_args)
                row['warnings'] = transform['warnings']
                row['ocr_status'] = 'ok' if transform['lines'] else 'no_text'
                report['warnings'].extend(f'Page {index+1}: {warning}' for warning in row['warnings'])
                row['stage'] = 'encoding'
                stage('encoding', index+1)
                final = folder/'page.pdf'
                if preserve_original:
                    finalize_original_page(raw, final)
                    images = verify_original_images(source, final, index)
                    pixel_hash = render_hashes(final)[0]
                    if pixel_hash != original_pixels[index]:
                        raise ValueError(f'Original PDF visible pixels changed on page {index+1}')
                    encoding = {'preset':'original', 'format':'original_pdf', 'resampling':'none',
                                'image_streams_preserved':True, 'images':images, 'page_size_pt':list(rendered.page_size)}
                    transform['image_size_S'] = list(rendered.image_size)
                else:
                    encoded = folder/('display.png' if options.preset == 'lossless' else 'display.jpg')
                    encoding = encode_display(display, encoded, rendered.page_size, options.preset)
                    pixel_hash = _replace_display(raw, encoded, final, tuple(encoding['size_px']))
                    dw, dh = encoding['size_px']; sw, sh = rendered.image_size; ow, oh = ocr_rendered.image_size
                    transform.update(T_O_from_S=np.diag([ow/sw, oh/sh, 1]).tolist(),
                                     T_D_from_S=np.diag([dw/sw, dh/sh, 1]).tolist(),
                                     image_size_S=[sw, sh],
                                     T_P_from_D=np.diag([width/dw, height/dh, 1]).tolist(),
                                     image_size_D=[dw, dh], display_image_path=str(encoded),
                                     display_geometry='same full visible canvas; integer pixel rounding recorded separately on each axis')
                if not preserve_original and 'page_annotations' in page['codes']:
                    report['warnings'].append(f'第 {index+1} 页批注已合并到图像，无法单独编辑。')
                records[index+1] = ocr_record(index+1,rendered.page_size,result,transform,options.ocr_source,used)
                row.update(transform=transform, validation=validation, encoding=encoding,
                           ocr_lines=[line['text'] for line in records[index+1]['lines']])
                with pymupdf.open(final) as doc:
                    text = doc[0].get_text(sort=False)
                    if normalized_content(text) != normalized_content('\n'.join(row['ocr_lines'])):
                        raise ValueError('Encoded page lost OCR text')
                    row['text_character_count'] = sum(len(x['chars']) for x in doc[0].get_texttrace())
                texts.append('\n'.join(row['ocr_lines']) + ('\n' if row['ocr_lines'] else ''))
                pixels.append(pixel_hash); replacements[index] = final
                row.update(status='ok', stage='done')
                emit('page_done', page=index+1, stage='done')
                write_json(folder/'status.json', row)
            except TaskCancelled:
                row.update(status='cancelled')
                raise
            except Exception as exc:
                row.update(status='failed', error=f'{type(exc).__name__}: {exc}')
                if (options.page_failure != 'degrade' or actions[index] != 'ocr'
                        or isinstance(exc, (OSError, MemoryError)) or row['stage'] in {'start', 'done'}):
                    report['error_pages'].append(index+1)
                    raise
                checkpoint()
                with pymupdf.open(source) as doc:
                    texts.append(doc[index].get_text(sort=False))
                pixels.append(original_pixels[index])
                records[index+1] = {'schema_version':1, 'source_page':index+1, 'text_source':'none',
                                    'coordinate_system':'visible_page_top_left_pt', 'degraded':True,
                                    'page_size_pt':page['visible_size_pt'], 'text':'', 'lines':[]}
                actions[index] = 'preserve'
                row.update(status='degraded', action='preserve')
                del report['warnings'][warning_start:]
                report['degraded_pages'].append(index+1)
                report['warnings'].append(f'第 {index+1} 页处理失败，未生成新的识别文字。')
                emit('page_done', page=index+1, stage='done')
            finally:
                if row['status'] in {'ok', 'skipped', 'degraded'} and (index == 0 or (index + 1) % REPORT_CHECKPOINT_PAGES == 0):
                    write_json(job/'report.json', report)
        if report['degraded_pages'] and 'ocr' not in actions:
            report['error_pages'] = report['degraded_pages'].copy()
            raise ValueError('All OCR pages failed')
        report['stage'] = 'assemble'
        stage('assemble')
        output_dir.parent.mkdir(parents=True, exist_ok=True)
        if os.name == 'nt' and runtime.frozen():
            # AppContainer can deny mkdtemp's explicit 0700 ACL and cause repeated retries.
            # Inherit the unique run directory's ACL only if the private ACL is denied.
            candidate = job/('delivery-' + uuid4().hex)
            try:
                candidate.mkdir(mode=0o700)
            except PermissionError:
                candidate.mkdir()
            staging = candidate
        else:
            staging = Path(tempfile.mkdtemp(prefix='.'+output_dir.name+'.tmp-', dir=job))
        artifacts = []
        names = export_names(source.stem,options)
        stage('validate')
        if 'layered' in options.export_formats:
            pdf = staging/names['layered']
            assemble(source,replacements,pdf,inspection,preserve_image_streams=(options.preset == 'original' or any(actions[n-1]=='preserve' for n in layered_pages)),
                     source_pages=layered_pages, flatten_annotations=options.preset != 'original')
            output_indices = [n-1 for n in layered_pages]
            output_inspection = {**inspection,'page_count':len(output_indices),'pages':[inspection['pages'][i] for i in output_indices]}
            validation = validate_document(pdf,output_inspection,[texts[i] for i in output_indices],
                                           [pixels[i] for i in output_indices],[report['pages'][i] for i in output_indices])
            # Original and retained pages must keep their native image streams.
            for output_index,source_page in enumerate(layered_pages):
                if options.preset == 'original' or actions[source_page-1] == 'preserve':
                    verify_original_images(source,pdf,source_page-1,output_index)
            if options.preset == 'original':
                validation['original_image_streams_preserved'] = True
            artifacts.append(artifact('layered',pdf,output_dir,layered_pages,validation))
        artifacts.extend(write_text_exports([records[n] for n in selected],staging,output_dir,source.stem,options))
        report.update(report_version=2, source_page_count=inspection['page_count'], artifacts=artifacts,
                      validation={'passed':True,'artifacts':{a['format']:a['validation'] for a in artifacts}})
        if 'layered' in options.export_formats:
            report['validation'].update(artifacts[0]['validation'])
        for kind,key in [('layered','output_pdf'),('text','output_text_pdf'),('txt','output_txt'),('jsonl','output_jsonl')]:
            if kind in options.export_formats:
                report[key] = str(output_dir/names[kind])
        report['original_unchanged'] = sha(source) == input_hash
        if not report['original_unchanged']:
            raise ValueError('Input file changed during processing; output not published')
        report.update(status='ok',stage='done',page_count=inspection['page_count'],output_directory=str(output_dir),
                      output_sha256={Path(a['path']).name:a['sha256'] for a in artifacts})
        report['elapsed_seconds'] = time.perf_counter()-start
        completed_report = dict(report)
        def register_delivery():
            path = delivery_record_path(work,output_dir)
            path.parent.mkdir(parents=True,exist_ok=True)
            write_json(path,{'version':1,'directory_identity':directory_identity(output_dir),'report':completed_report})
        report.update(status='running', stage='publish')
        if control is not None:
            control.begin_publish(control_event)
        stage('publish')
        publish(staging, output_dir, on_reserved=register_delivery)
        report.update(status='ok', stage='done')
        staging = None
    except Exception as exc:
        report.update(status='cancelled' if isinstance(exc, TaskCancelled) else 'failed',
                      error=f'{type(exc).__name__}: {exc}')
        for key in ('output_pdf','output_txt','output_text_pdf','output_jsonl','artifacts','output_sha256'):
            report.pop(key,None)
    finally:
        report['elapsed_seconds'] = time.perf_counter()-start
        write_json(job/'report.json', report)
    if report['status'] == 'ok':
        cleanup_warnings = _cleanup_page_intermediates(job, report['pages'])
    else:
        # These directories were created exclusively for this run. Keep the
        # terminal report and the separate, reusable OCR cache.
        cleanup_warnings = []
        folders = [job/f"{row['page']:06d}" for row in report['pages']]
        if staging is not None:
            folders.append(staging)
        for folder in folders:
            try:
                if not folder.is_symlink() and folder.is_dir():
                    shutil.rmtree(folder)
            except OSError as exc:
                cleanup_warnings.append(f'无法清理中间文件：{exc}')
    if cleanup_warnings:
        report['warnings'].extend(cleanup_warnings)
        try:
            write_json(job/'report.json', report)
        except OSError as exc:
            report['warnings'].append(f'Could not save cleanup warnings to the run report: {exc}')
    try:
        emit('finished', status=report['status'], stage=report['stage'])
    except Exception as exc:
        report['notification_error'] = f'{type(exc).__name__}: {exc}'
        write_json(job/'report.json', report)
    return report
