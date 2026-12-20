"""Original display mode adds OCR without resampling or rewriting image streams."""
import hashlib
import io
from pathlib import Path
from PIL import Image, ImageDraw
import pymupdf
import pytest
from test_mvp_pipeline import document, engine


def scan_pdf(path, *, encoding='jpeg', rotation=0, cropped=False, multiple=False, alpha=False):
    image = Image.new('RGBA' if alpha else 'RGB', (900,1200), (245,240,220,190) if alpha else (245,240,220))
    draw = ImageDraw.Draw(image)
    draw.rectangle((40,70,250,500),fill=(10,40,220,220) if alpha else (10,40,220))
    draw.ellipse((450,650,830,1100),fill=(200,40,30,100) if alpha else (200,40,30))
    stream = io.BytesIO();image.save(stream,format='JPEG' if encoding=='jpeg' else 'PNG',quality=97)
    with pymupdf.open() as doc:
        page=doc.new_page(width=300.3,height=400.7)
        rect=pymupdf.Rect(0,0,150.15,400.7) if multiple else page.rect
        if encoding=='jpeg':page.insert_image(rect,stream=stream.getvalue())
        else:page.insert_image(rect,pixmap=pymupdf.Pixmap(stream.getvalue()))
        if multiple:
            second=io.BytesIO();Image.new('RGB',(77,133),(30,180,100)).save(second,format='PNG')
            page.insert_image(pymupdf.Rect(150.15,0,300.3,400.7),stream=second.getvalue())
        page.draw_line((2,2),(290,390),color=(.2,.3,.4))
        if cropped:page.set_cropbox(pymupdf.Rect(11.5,23.5,280.1,370.2))
        page.set_rotation(rotation)
        doc.save(path,deflate=False)
    return path


def image_streams(path, page=0):
    with pymupdf.open(path) as doc:
        return {tuple(item[2:5])+(hashlib.sha256(doc.xref_stream_raw(item[0])).hexdigest(),
                 hashlib.sha256(doc.xref_stream_raw(item[1])).hexdigest() if item[1] else None)
                for item in doc[page].get_images(full=True)}


def pixels(path, page=0):
    with pymupdf.open(path) as doc:
        return doc[page].get_pixmap(dpi=96, colorspace=pymupdf.csRGB, alpha=False).samples


@pytest.mark.parametrize('config',[
    {}, {'rotation':90,'cropped':True}, {'rotation':180,'cropped':True}, {'rotation':270,'cropped':True},
    {'encoding':'raw'}, {'multiple':True}, {'encoding':'raw','alpha':True},
],ids=['jpeg','rot90-crop','rot180-crop','rot270-crop','uncompressed','multiple-images','alpha-mask'])
def test_original_pdf_pixels_resolution_and_image_streams_survive_ocr(tmp_path,engine,config):
    source=scan_pdf(tmp_path/'source.pdf',**config); original=source.read_bytes()
    report=engine.run_document(source,tmp_path/'out',engine.Options(dpi=72,preset='original'),work_dir=tmp_path/'work')
    assert report['status']=='ok',report
    result=Path(report['output_pdf'])
    assert image_streams(result)==image_streams(source)
    assert pixels(result)==pixels(source) and source.read_bytes()==original
    assert Path(report['output_txt']).read_text(encoding='utf-8')=='Scanned page 123\n'
    assert report['pages'][0]['encoding']['preset']=='original'
    assert report['pages'][0]['encoding']['resampling']=='none'
    with pymupdf.open(result) as doc:
        assert doc[0].search_for('Scanned page 123')
        assert all(span['type']==3 for span in doc[0].get_texttrace())


def test_original_output_never_calls_display_encoder(tmp_path,engine,monkeypatch):
    def forbidden(*args,**kwargs):raise RuntimeError('Original PDF images must not be re-encoded')
    monkeypatch.setattr(engine,'encode_display',forbidden)
    report=engine.run_document(scan_pdf(tmp_path/'source.pdf'),tmp_path/'out',engine.Options(dpi=72,preset='original'),work_dir=tmp_path/'work')
    assert report['status']=='ok',report


@pytest.mark.parametrize('enhance',['ai','traditional'])
def test_original_preset_cannot_silently_discard_an_enhancement(enhance):
    from pdf_enhancer.pipeline import Options
    with pytest.raises(ValueError,match='original'):
        Options(preset='original',enhance=enhance)


def test_original_mode_handles_native_and_empty_pages(tmp_path,engine,monkeypatch):
    from prototype.ocr_rapid import OcrResult
    class BlankOCR:
        def __init__(self,**kwargs):pass
        def recognize(self,path):
            with Image.open(path) as image:return OcrResult('no_text',image.size,[])
    monkeypatch.setattr(engine,'LocalOCR',BlankOCR)
    source=document(tmp_path/'source.pdf',('native','blank'))
    report=engine.run_document(source,tmp_path/'out',engine.Options(dpi=72,preset='original'),work_dir=tmp_path/'work')
    assert report['status']=='ok',report
    assert all(pixels(source,i)==pixels(report['output_pdf'],i) for i in range(2))
    assert Path(report['output_txt']).read_text(encoding='utf-8')=='Native page 1\n\f'


def test_original_mode_rejects_replacing_existing_mixed_text_but_allows_preserve(tmp_path,engine):
    from pdf_enhancer.inspector import inspect_document
    from pdf_enhancer.preflight import plan_pages
    source=document(tmp_path/'mixed.pdf',('mixed',))
    plan=plan_pages(inspect_document(source),engine.Options(preset='original',mixed_policy='redo'))
    assert not plan['allowed'] and plan['error_pages']==[1]
    assert any('original' in error.lower() for error in plan['errors'])
    report=engine.run_document(source,tmp_path/'out',engine.Options(preset='original',mixed_policy='preserve'),work_dir=tmp_path/'work')
    assert report['status']=='ok' and pixels(source)==pixels(report['output_pdf'])
