from pathlib import Path
import pymupdf
import pytest
from test_mvp_pipeline import document, engine
from pdf_enhancer.preflight import plan_pages
from pdf_enhancer.inspector import inspect_document
from pdf_enhancer.pipeline import Options


@pytest.mark.parametrize('preset,formats', [('original', ('layered',)), ('lossless', ('layered',)),
                                            ('original', ('text','txt','jsonl'))])
def test_annotated_scan_gets_ocr_and_validated_pixels(tmp_path, engine, preset, formats):
    source = document(tmp_path/'scan.pdf')
    with pymupdf.open(source) as doc:
        doc[0].add_text_annot((30, 40), 'review')
        doc.saveIncr()
    opts = Options(preset=preset, mixed_policy='preserve', export_formats=formats, dpi=72)
    assert plan_pages(inspect_document(source), opts)['actions'] == ['ocr']
    report = engine.run_document(source, tmp_path/'out', opts, work_dir=tmp_path/'work')
    assert report['status'] == 'ok', report.get('error')
    if 'layered' in formats:
        with pymupdf.open(report['output_pdf']) as doc:
            assert doc[0].search_for('Scanned')
            assert bool(doc[0].first_annot) == (preset == 'original')
            if preset == 'original':
                assert engine.render_hashes(source) == engine.render_hashes(report['output_pdf'])
            else:
                assert len(set(doc[0].get_pixmap(annots=False).samples)) > 1
    else:
        assert Path(report['output_txt']).read_text().strip() == 'Scanned page 123'


@pytest.mark.parametrize('subset', [True, False])
def test_open_action_and_targets_after_selection(tmp_path, engine, subset):
    source = document(tmp_path/'links.pdf', ('native',)*3)
    with pymupdf.open(source) as d:
        d.xref_set_key(d.pdf_catalog(), 'OpenAction', f'[{d[1].xref} 0 R /Fit]')
        d.set_toc([[1,'excluded',2],[2,'kept',3]])
        for n in (1,2):
            d[0].insert_link({'kind':1,'page':n,'from':pymupdf.Rect(10,n*20,30,n*20+10),'to':pymupdf.Point(20,50)})
        d.saveIncr()
    report = engine.run_document(source, tmp_path/'out', Options(pages='1,3' if subset else ''), work_dir=tmp_path/'work')
    assert report['status'] == 'ok', report.get('error')
    with pymupdf.open(report['output_pdf']) as d:
        assert (d.xref_get_key(d.pdf_catalog(), 'OpenAction')[0]=='null') == subset
        assert d.get_toc() == ([[1,'kept',2]] if subset else [[1,'excluded',2],[2,'kept',3]])
        assert [l['page'] for l in d[0].get_links()] == ([1] if subset else [1,2])
    if subset:
        assert '1 个书签' in str(report['warnings']) and '1 个链接' in str(report['warnings'])


def test_js_action_and_rotated_annotation_report_separate_issues(tmp_path):
    source = document(tmp_path/'special.pdf', rotated=True)
    with pymupdf.open(source) as d:
        d.xref_set_key(d.pdf_catalog(), 'OpenAction', '<</S/JavaScript/JS()>>')
        d[0].add_text_annot((30,40),'review')
        d.saveIncr()
    inspection = inspect_document(source)
    plan = plan_pages(inspection, Options())
    assert not plan['allowed'] and len(plan['errors']) == len(plan['issues'])
    assert {i['code'] for i in plan['issues']} == {'document_javascript','page_annotations'}
    assert plan_pages(inspection, Options(export_formats=('txt',)))['actions'] == ['ocr']


@pytest.mark.parametrize('special', ['widget', 'link'])
def test_text_only_allows_interactive_scan(tmp_path, special):
    source = document(tmp_path/'special.pdf')
    with pymupdf.open(source) as d:
        if special == 'widget':
            w = pymupdf.Widget()
            w.field_name = 'test'
            w.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
            w.rect = pymupdf.Rect(10,10,50,50)
            d[0].add_widget(w)
        else:
            d[0].insert_link({'kind':2,'from':pymupdf.Rect(10,10,50,50),'uri':'https://example.invalid'})
        d.saveIncr()
    inspection = inspect_document(source)
    assert not plan_pages(inspection, Options())['allowed']
    assert plan_pages(inspection, Options(export_formats=('txt',)))['actions'] == ['ocr']


def test_named_destinations_still_block_subset(tmp_path):
    source = document(tmp_path/'named.pdf', ('native', 'native'))
    with pymupdf.open(source) as doc:
        doc.xref_set_key(doc.pdf_catalog(), 'Dests', f'<</here [{doc[1].xref} 0 R /Fit]>>')
        doc.saveIncr()
    plan = plan_pages(inspect_document(source), Options(pages='1'))
    assert not plan['allowed'] and plan['issues'] == [{'code':'named_destinations_subset','pages':[]}]


def test_annotation_action_cannot_reintroduce_document_script(tmp_path):
    source = document(tmp_path/'action.pdf')
    with pymupdf.open(source) as doc:
        annot = doc[0].add_text_annot((30,40),'review')
        doc.xref_set_key(annot.xref,'A','<</S/JavaScript/JS()>>')
        doc.saveIncr()
    plan = plan_pages(inspect_document(source), Options())
    assert not plan['allowed'] and plan['issues'][0]['code'] == 'document_javascript'
