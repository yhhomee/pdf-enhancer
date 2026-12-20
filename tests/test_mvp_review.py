"""Regression cases reproduced by the independent whole-feature review."""
import errno
import io
import json
from pathlib import Path
import shutil
from PIL import Image
import pymupdf
import pytest
from test_mvp_pipeline import document, engine


def test_native_rotated_link_destination_and_full_bookmark_actions(tmp_path,engine):
    source=document(tmp_path/'native.pdf',('native','native'))
    with pymupdf.open(source) as d:
        d[1].set_cropbox(pymupdf.Rect(10,20,280,390));d[1].set_rotation(90)
        d[0].insert_link({'kind':pymupdf.LINK_GOTO,'from':pymupdf.Rect(20,20,100,50),'page':1,'to':pymupdf.Point(20,100),'zoom':2})
        d.set_toc([[1,'Position',2,{'kind':pymupdf.LINK_GOTO,'page':1,'to':pymupdf.Point(20,100),'zoom':2}],
                   [1,'External',-1,{'kind':pymupdf.LINK_URI,'uri':'https://example.invalid/'}]])
        d.saveIncr()
    with pymupdf.open(source) as d:
        expected_link=list(d[0].get_links()[0]['to']);expected_toc=d.get_toc(False)
    r=engine.run_document(source,tmp_path/'result',engine.Options(),work_dir=tmp_path/'job');assert r['status']=='ok',r
    with pymupdf.open(r['output_pdf']) as d:
        assert list(d[0].get_links()[0]['to'])==expected_link
        actual=d.get_toc(False)
        for want,got in zip(expected_toc,actual):
            assert got[3]['kind']==want[3]['kind']
            for key in ['to','zoom','uri']:
                if key in want[3]:assert got[3][key]==want[3][key]


def test_rebuilt_page_has_no_original_image_resource(tmp_path,engine):
    source=document(tmp_path/'scan.pdf')
    with pymupdf.open(source) as d:old=d.extract_image(d[0].get_images()[0][0])['image']
    r=engine.run_document(source,tmp_path/'result',engine.Options(dpi=72),work_dir=tmp_path/'job');assert r['status']=='ok',r
    with pymupdf.open(r['output_pdf']) as d:
        resources=d[0].get_images(full=True)
        assert len({x[0] for x in resources})==1
        assert all(d.extract_image(x[0])['image']!=old for x in resources)


def test_hidden_text_with_visible_vector_content_is_uncertain(tmp_path):
    from pdf_enhancer.inspector import inspect_document
    source=tmp_path/'hidden.pdf'
    with pymupdf.open() as d:
        p=d.new_page();p.insert_text((20,30),'Hidden placeholder',render_mode=3);p.draw_rect(pymupdf.Rect(20,60,300,200));d.save(source)
    r=inspect_document(source)
    assert r['pages'][0]['kind']=='uncertain_or_special'
    assert r['pages'][0]['reasons']


def test_catalog_forms_are_reported_and_blocked_without_widgets(tmp_path,engine):
    from pdf_enhancer.inspector import inspect_document
    source=document(tmp_path/'xfa.pdf',('native',))
    with pymupdf.open(source) as d:
        x=d.get_new_xref();d.update_object(x,'<< /Fields [] /XFA (unsupported form) >>');d.xref_set_key(d.pdf_catalog(),'AcroForm',f'{x} 0 R');d.saveIncr()
    inspection=inspect_document(source)
    assert inspection['document_reasons']
    r=engine.run_document(source,tmp_path/'result',engine.Options(mixed_policy='redo'),work_dir=tmp_path/'job')
    assert r['status']=='failed' and not (tmp_path/'result').exists()


def test_native_validation_render_obeys_user_pixel_budget(tmp_path,engine):
    source=document(tmp_path/'native.pdf',('native',))
    r=engine.run_document(source,tmp_path/'result',engine.Options(max_page_pixels=1),work_dir=tmp_path/'job')
    assert r['status']=='failed' and not (tmp_path/'result').exists()


def test_detector_allocation_and_ai_output_obey_user_budget(tmp_path,engine,monkeypatch):
    source=document(tmp_path/'scan.pdf')
    r=engine.run_document(source,tmp_path/'det',engine.Options(dpi=72,det_side=20000),work_dir=tmp_path/'job')
    assert r['status']=='failed' and not (tmp_path/'det').exists()
    inputs = []

    def bounded_ai(source_image, output, config):
        with Image.open(source_image) as image:
            width, height = image.size
        assert width * height * 16 <= 1_000_000
        inputs.append([width, height])
        Image.new('RGB', (width*4, height*4), 'white').save(output)
        return {'status': 'ok', 'mode': 'ai'}

    monkeypatch.setattr(engine,'enhance_ai',bounded_ai)
    r=engine.run_document(source,tmp_path/'ai',engine.Options(dpi=72,enhance='ai',max_page_pixels=1_000_000),work_dir=tmp_path/'job2')
    assert r['status']=='ok',r
    assert inputs == [r['pages'][0]['enhancement']['ai_input_size_px']]
    assert r['pages'][0]['enhancement']['ai_input_scaled_from_px'] == [301, 401]


def test_failed_run_directory_creation_releases_job_lock(tmp_path,engine):
    source=document(tmp_path/'scan.pdf');job=tmp_path/'job';job.mkdir();(job/'runs').write_text('not a directory')
    with pytest.raises(OSError):engine.run_document(source,tmp_path/'first',engine.Options(dpi=72),work_dir=job)
    assert not (job/'running.lock').exists()
    (job/'runs').unlink()
    r=engine.run_document(source,tmp_path/'second',engine.Options(dpi=72),work_dir=job);assert r['status']=='ok',r


def test_valid_ocr_record_from_other_settings_is_not_reused(tmp_path,engine,monkeypatch):
    source=document(tmp_path/'scan.pdf');job=tmp_path/'job'
    a=engine.run_document(source,tmp_path/'a',engine.Options(dpi=72,det_side=736),work_dir=job)
    b=engine.run_document(source,tmp_path/'b',engine.Options(dpi=72,det_side=800),work_dir=job)
    assert a['status']==b['status']=='ok'
    cache=job/'cache';shutil.copyfile(cache/a['pages'][0]['ocr_cache_key']/'ocr.json',cache/b['pages'][0]['ocr_cache_key']/'ocr.json')
    class Failed:
        def __init__(self,**kwargs):raise RuntimeError('OCR unavailable')
    monkeypatch.setattr(engine,'LocalOCR',Failed)
    r=engine.run_document(source,tmp_path/'result',engine.Options(dpi=72,det_side=800),work_dir=job)
    assert r['status']=='failed' and not (tmp_path/'result').exists()


def test_publication_works_without_hard_links(tmp_path,monkeypatch):
    import pdf_enhancer.assembler as a
    staging=tmp_path/'staging';staging.mkdir();(staging/'a.pdf').write_bytes(b'pdf');(staging/'report.json').write_text('{}')
    def no_links(*args):raise OSError(errno.ENOTSUP,'hard links unsupported')
    monkeypatch.setattr(a.os,'link',no_links)
    a.publish(staging,tmp_path/'result')
    assert (tmp_path/'result'/'a.pdf').read_bytes()==b'pdf'
    assert (tmp_path/'result'/'report.json').read_text()=='{}'


def test_publication_failure_report_is_consistent_and_diagnostic_is_local(tmp_path,engine,monkeypatch):
    source=document(tmp_path/'native.pdf',('native',))
    def fail(*a,**k):raise OSError('target volume unavailable')
    monkeypatch.setattr(engine,'publish',fail)
    r=engine.run_document(source,tmp_path/'out',engine.Options(),work_dir=tmp_path/'job')
    assert r['status']=='failed' and r['stage']=='publish'
    diagnostic=Path(r['report_path']);assert diagnostic.is_relative_to(tmp_path/'job')
    assert json.loads(diagnostic.read_text())['status']=='failed'
    assert list(diagnostic.parent.iterdir()) == [diagnostic]
    assert not (tmp_path/'out').exists()


def test_rotated_full_page_image_coverage_is_one(tmp_path):
    from pdf_enhancer.inspector import inspect_document
    source=tmp_path/'rotated.pdf'
    stream=io.BytesIO();Image.new('RGB',(250,450),'white').save(stream,format='PNG')
    with pymupdf.open() as d:
        p=d.new_page(width=250,height=450);p.insert_image(p.rect,stream=stream.getvalue(),keep_proportion=False);p.set_rotation(90);d.save(source)
    assert inspect_document(source)['pages'][0]['image_coverage']==pytest.approx(1)


def test_detector_budget_accounts_for_short_side_rounding_down():
    from pdf_enhancer.pipeline import _ocr_budget, Options
    # Pinned global resize: 220x4000 -> 96x1984; detector min-side 736
    # then needs approximately 736x15200 (>10 million pixels).
    with pytest.raises(ValueError,match='tensor'):
        _ocr_budget((220,4000),Options(max_page_pixels=10_000_000))


def test_redo_of_rotated_mixed_page_with_outgoing_link_is_rejected(tmp_path,engine):
    source=document(tmp_path/'linked.pdf',('mixed',),rotated=True)
    with pymupdf.open(source) as d:
        d[0].insert_link({'kind':pymupdf.LINK_URI,'from':pymupdf.Rect(20,20,100,40),'uri':'https://example.invalid/'});d.saveIncr()
    r=engine.run_document(source,tmp_path/'result',engine.Options(dpi=72,mixed_policy='redo'),work_dir=tmp_path/'job')
    assert r['status']=='failed' and not (tmp_path/'result').exists()


def test_sparse_native_header_with_vector_body_requires_explicit_choice(tmp_path):
    from pdf_enhancer.inspector import inspect_document
    source=tmp_path/'vector.pdf'
    with pymupdf.open() as d:
        p=d.new_page(width=300,height=400);p.insert_text((20,30),'Header');p.draw_rect(pymupdf.Rect(20,60,280,380));d.save(source)
    assert inspect_document(source)['pages'][0]['kind']=='uncertain_or_special'
