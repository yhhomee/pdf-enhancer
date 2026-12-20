"""Whole-document behavior across geometry, cache reuse, and recoverable failures."""
import io
import json
from pathlib import Path
from PIL import Image
import pymupdf
import pytest
from prototype.ocr_rapid import OcrLine, OcrResult


def document(path, kinds=('scan',), rotated=False):
    stream = io.BytesIO(); Image.new('RGB', (300, 400), 'white').save(stream, format='PNG')
    with pymupdf.open() as doc:
        for index, kind in enumerate(kinds):
            page = doc.new_page(width=300.3, height=400.7)
            if kind in ('scan', 'mixed'): page.insert_image(page.rect, stream=stream.getvalue())
            if kind in ('native', 'mixed'): page.insert_text((20, 35), f'Native page {index + 1}')
            if rotated: page.set_cropbox(pymupdf.Rect(10, 20, 290, 390)); page.set_rotation(90)
        doc.save(path)
    return path


@pytest.fixture
def engine(monkeypatch):
    from pdf_enhancer import pipeline
    class Engine:
        def __init__(self, **kwargs): pass
        def recognize(self, path):
            with Image.open(path) as image: size = image.size
            return OcrResult('ok', size, [OcrLine('Scanned page 123', [[20, 20], [200, 20], [200, 40], [20, 40]], 0.99, 0)])
    monkeypatch.setattr(pipeline, 'LocalOCR', Engine)
    return pipeline


def test_whole_document_preserves_native_order_and_separate_txt(tmp_path, engine):
    source = document(tmp_path/'source.pdf', ('native', 'scan', 'native'))
    original = source.read_bytes()
    r = engine.run_document(source, tmp_path/'result', engine.Options(dpi=72), work_dir=tmp_path/'job')
    assert r['status'] == 'ok', r
    with pymupdf.open(r['output_pdf']) as doc:
        assert len(doc) == 3
        assert [p.get_text().strip() for p in doc] == ['Native page 1', 'Scanned page 123', 'Native page 3']
        assert all(abs(p.rect.width - 300.3) < .001 for p in doc)
    txt = Path(r['output_txt']).read_text(encoding='utf-8')
    assert txt.split('\f') == ['Native page 1\n', 'Scanned page 123\n', 'Native page 3\n']
    assert source.read_bytes() == original
    assert [p['action'] for p in r['pages']] == ['preserve', 'ocr', 'preserve']


def test_fractional_rotated_crop_survives_compact_encoding(tmp_path, engine):
    source = document(tmp_path/'rotated.pdf', rotated=True)
    r = engine.run_document(source, tmp_path/'result', engine.Options(dpi=144, preset='compact'), work_dir=tmp_path/'job')
    assert r['status'] == 'ok', r
    with pymupdf.open(r['output_pdf']) as doc:
        assert tuple(doc[0].rect) == (0, 0, 370, 280)
        assert doc[0].rotation == 0
        assert doc[0].search_for('Scanned page 123')


def test_ai_document_with_half_turn_edge_spaces_survives_final_validation(tmp_path, engine, monkeypatch):
    source=document(tmp_path/'scan.pdf')
    class EdgeSpaceOCR:
        def __init__(self, **kwargs): pass
        def recognize(self, path):
            with Image.open(path) as image: size=image.size
            return OcrResult('ok',size,[OcrLine(' n-  /so   ',
                [[size[0]*.1,size[1]*.8],[size[0]*.9,size[1]*.8],
                 [size[0]*.9,size[1]*.84],[size[0]*.1,size[1]*.84]],
                .53,0,rotation_cw=180)])
    def fake_ai(source, output, config):
        with Image.open(source) as image:
            Image.new('RGB',(image.width*4,image.height*4),'white').save(output)
        return {'status':'ok','tool':{'release':'fixture'}}
    monkeypatch.setattr(engine,'LocalOCR',EdgeSpaceOCR)
    monkeypatch.setattr(engine,'enhance_ai',fake_ai)
    result=engine.run_document(source,tmp_path/'out',
        engine.Options(dpi=72,enhance='ai',ocr_source='enhanced',preset='balanced'),
        work_dir=tmp_path/'job')
    assert result['status']=='ok',result
    assert Path(result['output_txt']).read_text(encoding='utf-8')==' n-  /so   \n'
    with pymupdf.open(result['output_pdf']) as doc:
        assert doc[0].search_for('n-  /so',flags=0)


def test_mixed_requires_explicit_policy_and_redo_has_no_old_text(tmp_path, engine):
    source = document(tmp_path/'mixed.pdf', ('mixed',))
    r = engine.run_document(source, tmp_path/'blocked', engine.Options(dpi=72), work_dir=tmp_path/'job')
    assert r['status'] == 'failed' and not (tmp_path/'blocked').exists()
    assert r['error_pages'] == [1]
    r = engine.run_document(source, tmp_path/'redo', engine.Options(dpi=72, mixed_policy='redo'), work_dir=tmp_path/'job')
    assert r['status'] == 'ok', r
    with pymupdf.open(r['output_pdf']) as doc:
        assert doc[0].get_text().strip() == 'Scanned page 123'
    assert r['warnings']


def test_compression_change_reuses_ocr_but_changed_dpi_invalidates(tmp_path, engine, monkeypatch):
    source = document(tmp_path/'scan.pdf')
    r = engine.run_document(source, tmp_path/'first', engine.Options(dpi=72), work_dir=tmp_path/'job'); assert r['status']=='ok',r
    class NoEngine:
        def __init__(self, **kwargs): raise RuntimeError('OCR must not run for a compression-only change')
    monkeypatch.setattr(engine,'LocalOCR',NoEngine)
    r = engine.run_document(source, tmp_path/'second', engine.Options(dpi=72,preset='compact'), work_dir=tmp_path/'job')
    assert r['status']=='ok' and r['pages'][0]['ocr_cache_hit'],r
    r = engine.run_document(source, tmp_path/'third', engine.Options(dpi=144), work_dir=tmp_path/'job')
    assert r['status']=='failed' and not (tmp_path/'third').exists()


def test_corrupt_cache_is_not_used(tmp_path, engine, monkeypatch):
    source=document(tmp_path/'scan.pdf')
    r=engine.run_document(source,tmp_path/'first',engine.Options(dpi=72),work_dir=tmp_path/'job');assert r['status']=='ok',r
    for path in (tmp_path/'job'/'cache').rglob('ocr.json'):path.write_text('{}',encoding='utf-8')
    class Failed:
        def __init__(self,**kwargs): raise RuntimeError('OCR unavailable')
    monkeypatch.setattr(engine,'LocalOCR',Failed)
    r=engine.run_document(source,tmp_path/'second',engine.Options(dpi=72),work_dir=tmp_path/'job')
    assert r['status']=='failed' and not (tmp_path/'second').exists()
    assert Path(r['report_path']).exists()


def test_retry_and_failure_report_without_partial_delivery(tmp_path, engine, monkeypatch):
    source=document(tmp_path/'scan.pdf'); good=engine.LocalOCR
    class Retry(good):
        def recognize(self,path):
            if not hasattr(self,'failed'):
                self.failed=True
                with Image.open(path) as image:return OcrResult('failed',image.size,error='temporary OCR failure')
            return super().recognize(path)
    monkeypatch.setattr(engine,'LocalOCR',Retry)
    r=engine.run_document(source,tmp_path/'retry',engine.Options(dpi=72,retries=1),work_dir=tmp_path/'job')
    assert r['status']=='ok' and r['pages'][0]['ocr_attempts']==2,r
    class AlwaysFail(good):
        def recognize(self,path):return OcrResult('failed',(300,400),error='persistent failure')
    monkeypatch.setattr(engine,'LocalOCR',AlwaysFail)
    r=engine.run_document(source,tmp_path/'failed',engine.Options(dpi=144,retries=1),work_dir=tmp_path/'job')
    assert r['status']=='failed' and r['error_pages']==[1] and not (tmp_path/'failed').exists()
    assert r['pages'][0]['ocr_attempts']==2


@pytest.mark.parametrize('dpi,expected_size', [(None, [835, 1114]), (144, [601, 802])])
def test_ai_failure_falls_back_to_original_without_traditional(tmp_path,engine,monkeypatch,dpi,expected_size):
    from prototype.ai_enhance import AIError
    source=document(tmp_path/'scan.pdf')
    def fail(*a,**k):raise AIError({'status':'failed','error':'GPU unavailable'})
    monkeypatch.setattr(engine,'enhance_ai',fail)
    r=engine.run_document(source,tmp_path/'fallback',engine.Options(dpi=dpi,enhance='ai',ocr_source='enhanced'),work_dir=tmp_path/'job')
    assert r['status']=='ok',r
    row = r['pages'][0]
    assert row['enhancement']['fallback']=='original'
    assert row['encoding']['source_size_px'] == row['ocr_input']['size_px'] == expected_size
    assert row['ocr_source_used'] == 'original'
    assert any(f'{dpi or 200} DPI' in warning for warning in r['warnings'])


def test_a3_ai_input_is_scaled_with_original_ocr_and_valid_search_geometry(tmp_path, engine, monkeypatch):
    from prototype.ai_enhance import MAX_OUTPUT_PIXELS, SCALE
    source = document(tmp_path/'a3.pdf')
    with pymupdf.open(source) as doc:
        doc[0].set_mediabox(pymupdf.Rect(0, 0, 842, 1191))
        doc.saveIncr()
    inputs = []

    def ai(source_image, output, config):
        with Image.open(source_image) as image:
            width, height = image.size
            inputs.append([width, height])
        assert width * height * SCALE**2 <= MAX_OUTPUT_PIXELS
        Image.new('RGB', (width*SCALE, height*SCALE), (240, 245, 250)).save(output)
        return {'status': 'ok', 'mode': 'ai'}

    monkeypatch.setattr(engine, 'enhance_ai', ai)
    report = engine.run_document(source, tmp_path/'a3-out', engine.Options(enhance='ai'), work_dir=tmp_path/'job')
    assert report['status'] == 'ok', report
    assert report['render_dpi'] == 200
    row = report['pages'][0]
    assert row['ocr_input']['size_px'] == [2339, 3309]
    assert row['enhancement']['ai_input_scaled_from_px'] == row['ocr_input']['size_px']
    assert inputs == [row['enhancement']['ai_input_size_px']]
    width, height = inputs[0]
    assert width * 3309 != height * 2339  # LANCZOS input has an integer-rounded canvas.
    assert report['validation']['passed']


def test_ai_skip_keeps_base_render_when_upscale_would_not_add_pixels(tmp_path, engine, monkeypatch):
    source = document(tmp_path/'scan.pdf')

    def must_not_launch(*args):
        pytest.fail('AI should be skipped')

    monkeypatch.setattr(engine, 'enhance_ai', must_not_launch)
    base_size = [835, 1114]
    # The OCR tensor rounds to 832×1120; the budgeted AI output is 832×1112.
    options = engine.Options(enhance='ai', ocr_source='enhanced', max_page_pixels=932_000)
    report = engine.run_document(source, tmp_path/'skipped', options, work_dir=tmp_path/'job')
    assert report['status'] == 'ok', report
    row = report['pages'][0]
    assert row['enhancement']['status'] == 'skipped'
    assert row['enhancement']['fallback'] == row['ocr_source_used'] == 'original'
    assert row['encoding']['source_size_px'] == row['ocr_input']['size_px'] == base_size
    assert any('已跳过超分' in warning and '200 DPI' in warning for warning in report['warnings'])


def test_oversize_ai_base_render_is_rejected_at_preflight_but_lower_dpi_passes(tmp_path, engine):
    from pdf_enhancer.inspector import inspect_document
    from pdf_enhancer.preflight import plan_pages
    source = document(tmp_path/'a0.pdf')
    with pymupdf.open(source) as doc:
        doc[0].set_mediabox(pymupdf.Rect(0, 0, 2384, 3370))
        doc.saveIncr()
    inspection = inspect_document(source)
    assert engine.Options(enhance='ai', dpi=144).render_dpi == 144
    assert plan_pages(inspection, engine.Options(enhance='ai', dpi=72))['allowed']
    result = plan_pages(inspection, engine.Options(enhance='ai'))
    assert result['error_pages'] == [1]
    assert '200 DPI' in result['errors'][0]


def test_existing_output_and_source_mutation_are_never_published(tmp_path,engine,monkeypatch):
    source=document(tmp_path/'scan.pdf'); out=tmp_path/'existing';out.mkdir();(out/'keep').write_text('keep')
    with pytest.raises(FileExistsError):engine.run_document(source,out,engine.Options(),work_dir=tmp_path/'job')
    assert (out/'keep').read_text()=='keep'
    old=engine.LocalOCR
    class Mutate(old):
        def recognize(self,path):
            result=super().recognize(path);source.write_bytes(source.read_bytes()+b'\n');return result
    monkeypatch.setattr(engine,'LocalOCR',Mutate)
    r=engine.run_document(source,tmp_path/'mutated',engine.Options(dpi=72),work_dir=tmp_path/'job2')
    assert r['status']=='failed' and not (tmp_path/'mutated').exists()


def test_native_cross_page_links_and_outline_survive(tmp_path,engine):
    source=document(tmp_path/'native.pdf',('native','native'))
    with pymupdf.open(source) as d:
        d[0].insert_link({'kind':pymupdf.LINK_GOTO,'from':pymupdf.Rect(20,20,100,40),'page':1,'to':pymupdf.Point(0,0)})
        d.set_toc([[1,'Second',2]]);d.saveIncr()
    r=engine.run_document(source,tmp_path/'result',engine.Options(),work_dir=tmp_path/'job')
    assert r['status']=='ok',r
    with pymupdf.open(r['output_pdf']) as d:
        assert d[0].get_links()[0]['page']==1
        assert d.get_toc()==[[1,'Second',2]]


def test_blank_page_and_hard_pixel_budget(tmp_path,engine,monkeypatch):
    source=document(tmp_path/'blank.pdf',('blank',))
    class Blank:
        def __init__(self,**kwargs):pass
        def recognize(self,path):
            with Image.open(path) as image:return OcrResult('no_text',image.size)
    monkeypatch.setattr(engine,'LocalOCR',Blank)
    r=engine.run_document(source,tmp_path/'result',engine.Options(dpi=72),work_dir=tmp_path/'job')
    assert r['status']=='ok' and r['pages'][0]['ocr_status']=='no_text',r
    assert Path(r['output_txt']).read_text()==''
    r=engine.run_document(source,tmp_path/'overbudget',engine.Options(dpi=600,max_page_pixels=1000),work_dir=tmp_path/'smalljob')
    assert r['status']=='failed' and not (tmp_path/'overbudget').exists()


def test_traditional_mode_keeps_original_ocr_and_page_geometry(tmp_path,engine):
    source=document(tmp_path/'scan.pdf')
    r=engine.run_document(source,tmp_path/'result',engine.Options(dpi=72,enhance='traditional'),work_dir=tmp_path/'job')
    assert r['status']=='ok',r
    assert r['pages'][0]['enhancement']['geometry_changed'] is False
    with pymupdf.open(r['output_pdf']) as d:assert d[0].get_text().strip()=='Scanned page 123'


def test_signature_widget_cannot_be_bypassed_by_redo(tmp_path,engine):
    source=tmp_path/'signed.pdf'
    with pymupdf.open() as d:
        p=d.new_page();w=pymupdf.Widget();w.field_name='signature';w.field_type=pymupdf.PDF_WIDGET_TYPE_SIGNATURE;w.rect=pymupdf.Rect(10,10,100,40);p.add_widget(w);d.save(source)
    r=engine.run_document(source,tmp_path/'result',engine.Options(mixed_policy='redo'),work_dir=tmp_path/'job')
    assert r['status']=='failed' and not (tmp_path/'result').exists()


def test_publish_collision_does_not_touch_other_files(tmp_path,monkeypatch):
    from pdf_enhancer.assembler import publish
    staging=tmp_path/'staging';staging.mkdir();(staging/'a.pdf').write_bytes(b'pdf');(staging/'report.json').write_text('{}')
    destination=tmp_path/'target';destination.mkdir();(destination/'keep').write_bytes(b'original')
    with pytest.raises(FileExistsError):publish(staging,destination)
    assert (destination/'keep').read_bytes()==b'original'
    assert not (destination/'a.pdf').exists()
