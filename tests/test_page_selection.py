"""Page selection changes delivered pages without processing excluded scans."""
from pathlib import Path
import pymupdf
import pytest
from test_mvp_pipeline import document, engine


@pytest.mark.parametrize('expression,want', [('', (1,2,3)), ('全部', (1,2,3)),
    ('3,1-2,2', (1,2,3)), (' 1，3 ', (1,3))])
def test_page_ranges_are_normalized(expression, want):
    from pdf_enhancer.selection import parse_pages
    assert parse_pages(expression, 3) == want


@pytest.mark.parametrize('expression', ['0','-1','2-1','1,,2','1,','4','1-999999999','1.5',None,True])
def test_invalid_page_ranges_are_rejected(expression):
    from pdf_enhancer.selection import parse_pages
    with pytest.raises(ValueError): parse_pages(expression, 3)


@pytest.mark.parametrize('fields', [{'correct_orientation':1}, {'pages':[]},
    {'output_scope':'unknown'}, {'ocr_language':'fr'}, {'export_formats':'txt'},
    {'export_formats':[]}, {'export_formats':['exe']}, {'naming':'invalid'},
    {'output_scope':[]}, {'naming':[]}])
def test_untrusted_options_are_rejected(fields):
    from pdf_enhancer.pipeline import Options
    with pytest.raises(ValueError): Options(**fields)


def test_selected_scans_only_are_recognized(tmp_path, engine, monkeypatch):
    source=document(tmp_path/'source.pdf', ('scan','scan','scan'))
    original=engine.LocalOCR
    class ExcludedMustNotRun(original):
        def recognize(self,path):
            assert path.parent.name != '000002'
            return super().recognize(path)
    monkeypatch.setattr(engine,'LocalOCR',ExcludedMustNotRun)
    r=engine.run_document(source,tmp_path/'out',engine.Options(pages='1,3',dpi=72),work_dir=tmp_path/'work')
    assert r['status']=='ok',r
    with pymupdf.open(r['output_pdf']) as doc: assert len(doc)==2
    assert r['selected_pages']==[1,3]
    assert r['layered_source_pages']==[1,3]
    assert Path(r['output_txt']).read_text().count('\f')==1


def test_complete_layered_retains_excluded_page_but_txt_is_selected_only(tmp_path,engine):
    source=document(tmp_path/'source.pdf',('native','native','native'))
    r=engine.run_document(source,tmp_path/'out',engine.Options(pages='1,3',output_scope='complete'),work_dir=tmp_path/'work')
    assert r['status']=='ok',r
    with pymupdf.open(r['output_pdf']) as doc:
        assert len(doc)==3 and doc[1].get_text().strip()=='Native page 2'
    assert Path(r['output_txt']).read_text()=='Native page 1\n\fNative page 3\n'
    assert r['warnings']


def test_page_deletion_cannot_silently_drop_bookmarks(tmp_path,engine):
    source=document(tmp_path/'source.pdf',('native','native'))
    with pymupdf.open(source) as d: d.set_toc([[1,'second',2]]);d.saveIncr()
    r=engine.run_document(source,tmp_path/'out',engine.Options(pages='1'),work_dir=tmp_path/'work')
    assert r['status']=='ok' and '1 个书签' in str(r['warnings'])
    with pymupdf.open(r['output_pdf']) as d:
        assert d.get_toc() == []


@pytest.mark.parametrize('formats,expected',[(['layered'],[2]),(['jsonl'],[])])
def test_source_display_validation_never_renders_excluded_pages(tmp_path,engine,monkeypatch,formats,expected):
    source=document(tmp_path/'source.pdf',('native','native','native'))
    original=engine.render_hashes
    def limited(path,source_pages=None):
        if Path(path)==source:
            assert source_pages==expected
        return original(path) if source_pages is None else original(path,source_pages)
    monkeypatch.setattr(engine,'render_hashes',limited)
    r=engine.run_document(source,tmp_path/'out',engine.Options(pages='2',export_formats=formats),work_dir=tmp_path/'work')
    assert r['status']=='ok',r


@pytest.mark.parametrize('pages,scope,blocked', [
    ('1', 'selected', []), ('1', 'complete', []),
    ('3', 'selected', [3]), ('', 'selected', [3]),
])
def test_admission_checks_annotations_only_on_selected_pages(tmp_path, pages, scope, blocked):
    from pdf_enhancer.inspector import inspect_document
    from pdf_enhancer.pipeline import Options
    from pdf_enhancer.preflight import plan_pages
    source = document(tmp_path/'annotated.pdf', ('native', 'native', 'native'))
    with pymupdf.open(source) as doc:
        doc[2].set_rotation(90)
        doc[2].add_text_annot((30, 40), 'Review')
        doc.saveIncr()
    plan = plan_pages(inspect_document(source), Options(pages=pages, output_scope=scope))
    assert plan['error_pages'] == blocked
    assert plan['allowed'] == (not blocked)


@pytest.mark.parametrize('formats,allowed', [
    (('txt',), True), (('jsonl',), True), (('text',), True), (('layered', 'txt'), False),
])
def test_attachment_admission_depends_on_layered_export(tmp_path, formats, allowed):
    from pdf_enhancer.inspector import inspect_document
    from pdf_enhancer.pipeline import Options
    from pdf_enhancer.preflight import plan_pages
    source = document(tmp_path/'attached.pdf', ('native',))
    with pymupdf.open(source) as doc:
        doc.embfile_add('notes.txt', b'Review notes')
        doc.saveIncr()
    inspection = inspect_document(source)
    assert inspection['document_reasons']
    assert plan_pages(inspection, Options(export_formats=formats))['allowed'] == allowed


@pytest.mark.parametrize('kind,formats,scope,pages,budget,blocked', [
    ('native', ('txt',), 'selected', '1', 1_000_000, []),
    ('native', ('txt',), 'selected', '2', 1_000_000, []),
    ('native', ('layered',), 'selected', '1', 1_000_000, []),
    ('native', ('layered',), 'complete', '1', 1_000_000, [2]),
    ('native', ('text',), 'selected', '2', 1_000_000, [2]),
    ('native', ('text',), 'selected', '1', 1_000_000, []),
    ('scan', ('txt', 'jsonl'), 'selected', '2', 1_100_000, []),
    ('scan', ('text',), 'selected', '2', 1_100_000, [2]),
])
def test_pixel_budget_follows_actual_render_pages(tmp_path, kind, formats, scope, pages, budget, blocked):
    from pdf_enhancer.inspector import inspect_document
    from pdf_enhancer.pipeline import Options
    from pdf_enhancer.preflight import plan_pages
    source = document(tmp_path/'oversize.pdf', ('native', kind))
    with pymupdf.open(source) as doc:
        doc[1].set_mediabox(pymupdf.Rect(0, 0, 1000, 1000))
        doc.saveIncr()
    plan = plan_pages(inspect_document(source), Options(
        pages=pages, export_formats=formats, output_scope=scope, dpi=72, max_page_pixels=budget))
    assert plan['error_pages'] == blocked
    assert plan['allowed'] == (not blocked)


@pytest.mark.parametrize('reference', ['bookmark', 'internal_link'])
@pytest.mark.parametrize('formats,scope,blocked', [
    (('txt',), 'complete', []), (('text',), 'selected', []),
    (('layered',), 'complete', [2]),
])
def test_reference_geometry_applies_only_to_layered_export(tmp_path, reference, formats, scope, blocked):
    from pdf_enhancer.inspector import inspect_document
    from pdf_enhancer.pipeline import Options
    from pdf_enhancer.preflight import plan_pages
    source = document(tmp_path/'references.pdf', ('native', 'mixed'))
    with pymupdf.open(source) as doc:
        doc[1].set_rotation(90)
        if reference == 'bookmark':
            doc.set_toc([[1, 'Rotated page', 2]])
        else:
            doc[0].insert_link({'kind': pymupdf.LINK_GOTO, 'from': pymupdf.Rect(20, 20, 100, 40),
                                'page': 1, 'to': pymupdf.Point(20, 30)})
        doc.saveIncr()
    plan = plan_pages(inspect_document(source), Options(
        pages='2', export_formats=formats, output_scope=scope, mixed_policy='redo'))
    assert plan['error_pages'] == blocked
    assert plan['allowed'] == (not blocked)
