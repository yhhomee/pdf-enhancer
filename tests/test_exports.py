"""Deliverables have independent page maps and publish only as a verified set."""
import json
from pathlib import Path
import pymupdf
import pytest
from test_mvp_pipeline import document, engine


def test_four_exports_keep_complete_pdf_and_selected_text_separate(tmp_path,engine):
    source=document(tmp_path/'source.pdf',('native','scan','native'))
    r=engine.run_document(source,tmp_path/'out',engine.Options(dpi=72,pages='1,3',output_scope='complete',
        export_formats=['layered','text','txt','jsonl'],naming='desktop'),work_dir=tmp_path/'work')
    assert r['status']=='ok',r
    assert set(p.name for p in (tmp_path/'out').iterdir())=={'source.layered.pdf','source.text.pdf','source.p.txt','source.jsonl'}
    with pymupdf.open(tmp_path/'out'/'source.layered.pdf') as d: assert len(d)==3
    with pymupdf.open(tmp_path/'out'/'source.text.pdf') as d:
        assert len(d)==2
        assert all(not p.get_images() and all(t['type']==0 for t in p.get_texttrace()) for p in d)
        assert d[1].get_text().strip()=='Native page 3'
    rows=[json.loads(s) for s in (tmp_path/'out'/'source.jsonl').read_text().splitlines()]
    assert [s['source_page'] for s in rows]==[1,3]
    assert [s['output_page'] for s in rows]==[1,2]
    assert rows[0]['text_source']=='native' and rows[0]['lines'][0]['confidence'] is None
    assert (tmp_path/'out'/'source.p.txt').read_text()=='Native page 1\n\fNative page 3\n'
    assert r['artifacts'][0]['source_pages']==[1,2,3]


@pytest.mark.parametrize('formats,filenames', [(['txt'],{'source.p.txt'}),
    (['jsonl'],{'source.jsonl'}),(['text'],{'source.text.pdf'})])
def test_exports_do_not_require_layered_pdf(tmp_path,engine,formats,filenames):
    source=document(tmp_path/'source.pdf',('native',))
    r=engine.run_document(source,tmp_path/'out',engine.Options(export_formats=formats,naming='desktop'),work_dir=tmp_path/'work')
    assert r['status']=='ok',r
    assert {p.name for p in (tmp_path/'out').iterdir()}==filenames
    assert 'output_pdf' not in r or formats==['text']


def test_ocr_text_pdf_is_visible_searchable_and_jsonl_preserves_coordinates(tmp_path,engine):
    source=document(tmp_path/'source.pdf')
    r=engine.run_document(source,tmp_path/'out',engine.Options(dpi=72,export_formats=['text','jsonl'],naming='desktop'),work_dir=tmp_path/'work')
    assert r['status']=='ok',r
    with pymupdf.open(tmp_path/'out'/'source.text.pdf') as d:
        p=d[0];assert p.search_for('Scanned page 123') and not p.get_images()
        assert all(t['type']==0 for t in p.get_texttrace())
        pix=p.get_pixmap();assert min(pix.samples)<100
    row=json.loads((tmp_path/'out'/'source.jsonl').read_text())
    assert row['text_source']=='ocr' and row['schema_version']==1
    assert row['lines'][0]['quad_ocr_px']==[[20,20],[200,20],[200,40],[20,40]]
    assert row['lines'][0]['confidence']==.99
    assert row['coordinate_system']=='visible_page_top_left_pt'


def test_native_rotated_crop_text_exports_match_visible_page(tmp_path,engine):
    source=document(tmp_path/'source.pdf',('native',),rotated=True)
    r=engine.run_document(source,tmp_path/'out',engine.Options(export_formats=['text','jsonl'],naming='desktop'),work_dir=tmp_path/'work')
    assert r['status']=='ok',r
    with pymupdf.open(source) as original, pymupdf.open(tmp_path/'out'/'source.text.pdf') as out:
        assert tuple(out[0].rect)==tuple(original[0].rect)
        target=original[0].search_for('Native page 1')[0]*original[0].rotation_matrix
        actual=out[0].search_for('Native page 1')[0]
        assert max(abs(a-b) for a,b in zip(actual,target))<1


def test_one_export_failure_never_publishes_other_formats(tmp_path,engine,monkeypatch):
    from pdf_enhancer import exports
    source=document(tmp_path/'source.pdf',('native',))
    def broken(*a,**kw): raise ValueError('visible text validation failed')
    monkeypatch.setattr(exports,'export_text_pdf',broken)
    r=engine.run_document(source,tmp_path/'out',engine.Options(export_formats=['layered','text'],naming='desktop'),work_dir=tmp_path/'work')
    assert r['status']=='failed' and not (tmp_path/'out').exists()
    assert 'visible text validation failed' in r['error']


def test_blank_pages_have_jsonl_records_and_txt_separators(tmp_path,engine,monkeypatch):
    from PIL import Image
    from prototype.ocr_rapid import OcrResult
    class Blank:
        def __init__(self,**kwargs):pass
        def recognize(self,path):
            with Image.open(path) as i:return OcrResult('no_text',i.size)
    monkeypatch.setattr(engine,'LocalOCR',Blank)
    source=document(tmp_path/'source.pdf',('blank','blank'))
    r=engine.run_document(source,tmp_path/'out',engine.Options(dpi=72,export_formats=['text','txt','jsonl'],naming='desktop'),work_dir=tmp_path/'work')
    assert r['status']=='ok',r
    assert (tmp_path/'out'/'source.p.txt').read_text()=='\f'
    assert len((tmp_path/'out'/'source.jsonl').read_text().splitlines())==2


def test_visible_text_pdf_preserves_unicode_with_local_fallback(tmp_path):
    from pdf_enhancer.exports import export_text_pdf
    record={'source_page':1,'page_size_pt':[400,150],'text':'Note ⁵ 中文\n',
        'lines':[{'text':'Note ⁵ 中文','quad_page_pt':[[20,20],[300,20],[300,55],[20,55]],'rotation_cw':0}]}
    result=export_text_pdf([record],tmp_path/'text.pdf')
    assert result['passed']
    with pymupdf.open(tmp_path/'text.pdf') as d:assert '⁵' in d[0].get_text() and '中文' in d[0].get_text()


@pytest.mark.parametrize('kind',['layered','text'])
def test_pdf_only_export_and_recovery_do_not_create_txt(tmp_path,engine,kind):
    from dataclasses import asdict
    from ui.jobs import reconcile_output
    from pdf_enhancer.cache import sha
    source=document(tmp_path/'source.pdf',('native',))
    options=engine.Options(export_formats=[kind],naming='desktop')
    out=tmp_path/'out';r=engine.run_document(source,out,options,work_dir=tmp_path/'work')
    assert r['status']=='ok',r
    assert {p.name for p in out.iterdir()}=={f'source.{kind}.pdf'}
    assert 'output_txt' not in r
    request={'source':str(source),'options':asdict(options),'output_dir':str(out),'work_dir':str(tmp_path/'work'),'expected_input_sha256':sha(source)}
    assert reconcile_output(request) is not None
