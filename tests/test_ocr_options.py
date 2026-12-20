"""Disabling classification must not erase crop geometry or reuse enabled OCR."""
from pathlib import Path
import numpy as np
import pytest
from PIL import Image
from test_mvp_pipeline import document, engine


def test_disabled_classifier_still_maps_vertical_crops():
    from prototype.ocr_rapid import LocalOCR
    from rapidocr.ch_ppocr_det import TextDetOutput
    from rapidocr.ch_ppocr_cls import TextClsOutput
    from rapidocr.ch_ppocr_rec import TextRecOutput
    ocr=LocalOCR(correct_orientation=False)
    box=np.array([[10,10],[30,10],[30,100],[10,100]],dtype=np.float32)
    raw=ocr.engine.build_final_output(np.zeros((200,200,3),np.uint8),
        TextDetOutput(boxes=np.array([box]),scores=[.99]), TextClsOutput(),
        TextRecOutput(imgs=[np.zeros((10,30,3),np.uint8)],txts=['Text'],scores=[.99],word_results=[None]),
        [np.zeros((10,30,3),np.uint8)],{'preprocess':{'ratio_h':1.,'ratio_w':1.}})
    assert raw.rotations_cw==[90]
    assert not ocr.params['Global']['use_cls']


def test_orientation_settings_cannot_share_ocr_cache(tmp_path,engine,monkeypatch):
    source=document(tmp_path/'source.pdf')
    a=engine.run_document(source,tmp_path/'on',engine.Options(dpi=72),work_dir=tmp_path/'work')
    assert a['status']=='ok',a
    original=engine.LocalOCR
    class Disabled(original):
        def __init__(self,**kwargs):
            assert kwargs['correct_orientation'] is False
    monkeypatch.setattr(engine,'LocalOCR',Disabled)
    b=engine.run_document(source,tmp_path/'off',engine.Options(dpi=72,correct_orientation=False),work_dir=tmp_path/'work')
    assert b['status']=='ok',b
    assert not b['pages'][0]['ocr_cache_hit']
    assert b['pages'][0]['ocr_cache_key']!=a['pages'][0]['ocr_cache_key']


def test_unknown_local_language_does_not_download():
    from prototype.ocr_rapid import LocalOCR
    with pytest.raises(ValueError,match='language'): LocalOCR(language='fr')


@pytest.mark.ocr
def test_real_cpu_ocr_without_classifier(tmp_path):
    import pymupdf
    from prototype.ocr_rapid import LocalOCR
    image=tmp_path/'text.png'
    with pymupdf.open() as d:
        p=d.new_page(width=450,height=140)
        p.insert_text((20,70),'Local OCR direction 123',fontsize=27)
        p.get_pixmap(dpi=144).save(image)
    r=LocalOCR(correct_orientation=False).recognize(image)
    assert r.status=='ok',r.error
    assert 'direction' in ' '.join(line.text for line in r.lines).lower()
    assert all(line.rotation_cw==0 for line in r.lines)
