"""Three explicit user modes: text follows O while visibility follows D."""
from pathlib import Path
import numpy as np
from PIL import Image
import pymupdf
import pytest
from prototype.ocr_rapid import OcrLine, OcrResult
from prototype.ai_enhance import AIError
from test_mvp_pipeline import document


@pytest.fixture
def pipeline(monkeypatch):
    from pdf_enhancer import pipeline as p
    class Engine:
        def __init__(self,**kwargs):pass
        def recognize(self,path):
            with Image.open(path) as image:
                w,h=image.size;color=image.convert('RGB').getpixel((0,0))
            text='Enhanced OCR' if color[0]<100 else 'Original OCR'
            return OcrResult('ok',(w,h),[OcrLine(text,[[w*.1,h*.1],[w*.7,h*.1],[w*.7,h*.2],[w*.1,h*.2]],.9,0)])
    def enhance(source,output,config):
        with Image.open(source) as image:Image.new('RGB',(image.width*4,image.height*4),(30,70,90)).save(output)
        return {'status':'ok','mode':'ai','tool':{'release':'test-fixture','fingerprints':{}},'output_sha256':p.sha(output)}
    monkeypatch.setattr(p,'LocalOCR',Engine);monkeypatch.setattr(p,'enhance_ai',enhance)
    return p


def run(p,tmp_path,name,**kwargs):
    source=tmp_path/'source.pdf'
    if not source.exists():document(source)
    result=p.run_document(source,tmp_path/name,p.Options(dpi=72,**kwargs),work_dir=tmp_path/'job')
    assert result['status']=='ok',result
    return result


def test_three_modes_use_selected_text_and_correct_display(tmp_path,pipeline):
    a=run(pipeline,tmp_path,'direct')
    b=run(pipeline,tmp_path,'enhanced-display',enhance='ai',ocr_source='original')
    c=run(pipeline,tmp_path,'enhanced-ocr',enhance='ai',ocr_source='enhanced')
    assert Path(a['output_txt']).read_text()=='Original OCR\n'
    assert Path(b['output_txt']).read_text()=='Original OCR\n'
    assert Path(c['output_txt']).read_text()=='Enhanced OCR\n'
    from pdf_enhancer.assembler import render_hashes
    assert render_hashes(Path(b['output_pdf']))==render_hashes(Path(c['output_pdf']))
    assert render_hashes(Path(a['output_pdf']))!=render_hashes(Path(b['output_pdf']))
    assert b['pages'][0]['ocr_cache_hit'] is True
    assert c['pages'][0]['ocr_cache_hit'] is False
    assert c['pages'][0]['ocr_source_requested']==c['pages'][0]['ocr_source_used']=='enhanced'


def test_enhanced_coordinates_are_mapped_from_four_times_ocr_canvas(tmp_path,pipeline):
    r=run(pipeline,tmp_path,'result',enhance='ai',ocr_source='enhanced')
    t=r['pages'][0]['transform']
    assert np.allclose(t['T_O_from_S'],np.diag([4,4,1]))
    assert np.allclose(np.array(t['T_P_from_D'])@t['T_D_from_S']@np.linalg.inv(t['T_O_from_S']),t['T_P_from_O'])
    with pymupdf.open(r['output_pdf']) as d:
        hit=d[0].search_for('Enhanced OCR')[0]
        assert abs(hit.x0-30.03)<1
        assert abs(hit.y0-40.07)<1
    assert r['pages'][0]['ocr_input']['size_px']==[1204,1604]


def test_enhanced_source_requires_an_enhancement(pipeline):
    with pytest.raises(ValueError,match='enhanc'):
        pipeline.Options(enhance='none',ocr_source='enhanced')


def test_enhanced_compression_cache_and_changed_pixels(tmp_path,pipeline,monkeypatch):
    a=run(pipeline,tmp_path,'first',enhance='ai',ocr_source='enhanced')
    class NoEngine:
        def __init__(self,**kwargs):raise RuntimeError('OCR must be cached')
    monkeypatch.setattr(pipeline,'LocalOCR',NoEngine)
    b=run(pipeline,tmp_path,'compact',enhance='ai',ocr_source='enhanced',preset='compact')
    assert b['pages'][0]['ocr_cache_hit'] and Path(a['output_txt']).read_bytes()==Path(b['output_txt']).read_bytes()
    def changed(source,output,config):
        with Image.open(source) as image:Image.new('RGB',(image.width*4,image.height*4),(40,70,90)).save(output)
        return {'status':'ok','mode':'ai','tool':{'release':'test-fixture','fingerprints':{}},'output_sha256':pipeline.sha(output)}
    monkeypatch.setattr(pipeline,'enhance_ai',changed)
    c=pipeline.run_document(tmp_path/'source.pdf',tmp_path/'changed',pipeline.Options(dpi=72,enhance='ai',ocr_source='enhanced'),work_dir=tmp_path/'job')
    assert c['status']=='failed' and not (tmp_path/'changed').exists()


def test_enhanced_fallback_uses_original_cache_and_records_actual_source(tmp_path,pipeline,monkeypatch):
    direct=run(pipeline,tmp_path,'direct')
    run(pipeline,tmp_path,'enhanced',enhance='ai',ocr_source='enhanced')
    def failed(*a,**k):raise AIError({'status':'failed','error':'GPU unavailable'})
    monkeypatch.setattr(pipeline,'enhance_ai',failed)
    r=run(pipeline,tmp_path,'fallback',enhance='ai',ocr_source='enhanced')
    assert r['pages'][0]['ocr_source_requested']=='enhanced'
    assert r['pages'][0]['ocr_source_used']=='original'
    assert r['pages'][0]['ocr_cache_hit']
    assert Path(r['output_txt']).read_bytes()==Path(direct['output_txt']).read_bytes()
    assert any('OCR' in message for message in r['warnings'])


def test_original_cache_survives_display_change(tmp_path,pipeline,monkeypatch):
    first=run(pipeline,tmp_path,'first')
    class NoEngine:
        def __init__(self,**kwargs):raise RuntimeError('original OCR must be cached')
    monkeypatch.setattr(pipeline,'LocalOCR',NoEngine)
    r=run(pipeline,tmp_path,'display',enhance='ai',ocr_source='original')
    assert r['pages'][0]['ocr_cache_hit']
    assert Path(r['output_txt']).read_bytes()==Path(first['output_txt']).read_bytes()


def test_cli_ocr_source_flag_and_invalid_combination(tmp_path):
    from test_mvp_cli import command
    source=document(tmp_path/'source.pdf',('native',))
    r=command('--help');assert '--ocr-source' in r.stdout
    r=command(source,'--ocr-source','enhanced','--enhance','none','--output-dir',tmp_path/'out')
    assert r.returncode==1 and not (tmp_path/'out').exists()


def test_existing_positional_options_keep_their_preset():
    from pdf_enhancer.pipeline import Options
    options=Options(72,'none','compact')
    assert options.preset=='compact'
    assert options.ocr_source=='original'


def test_packaged_cache_tracks_only_the_used_enhancement(tmp_path, pipeline, monkeypatch):
    import sys
    from pdf_enhancer import cache
    options = dict(enhance='ai', ocr_source='enhanced', export_formats=['txt'])
    run(pipeline, tmp_path, 'source', **options)
    hashes = cache.source_code_hashes()
    manifest = tmp_path/'code-sha256.json'
    cache.write_json(manifest, hashes)
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    monkeypatch.setattr(sys, '_MEIPASS', str(tmp_path), raising=False)
    monkeypatch.setattr(cache, 'source_code_hashes', lambda: pytest.fail('source read in frozen mode'))
    assert not run(pipeline, tmp_path, 'frozen', **options)['pages'][0]['ocr_cache_hit']
    hashes['prototype/enhance.py'] = '1'*64
    cache.write_json(manifest, hashes)
    assert run(pipeline, tmp_path, 'reused', **options)['pages'][0]['ocr_cache_hit']
    hashes['prototype/ai_enhance.py'] = '2'*64
    cache.write_json(manifest, hashes)
    assert not run(pipeline, tmp_path, 'changed', **options)['pages'][0]['ocr_cache_hit']
