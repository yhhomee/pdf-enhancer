"""Direction must describe the actual crop/classifier path, including filtering."""
from types import SimpleNamespace
import json
import numpy as np
import pytest
from PIL import Image
from prototype.ocr_rapid import LocalOCR, OcrLine, OcrResult, parse_result

WIDE=[[10,10],[100,10],[100,30],[10,30]]
TALL=[[10,10],[30,10],[30,100],[10,100]]


@pytest.mark.parametrize('box,cls,threshold,want',[
    (WIDE,('0',.99),.9,0),(WIDE,('180',.99),.9,180),
    (TALL,('0',.99),.9,90),(TALL,('180',.99),.9,270),
    (TALL,('180',.9),.9,90),
])
def test_rotation_follows_crop_and_actual_classifier_threshold(box,cls,threshold,want):
    from prototype.ocr_orientation import reading_rotation
    assert reading_rotation(np.array(box),cls,threshold)==want


def test_direction_stays_aligned_after_empty_and_low_score_filtering():
    from prototype.ocr_orientation import OrientedRapidOCR
    from rapidocr.ch_ppocr_det import TextDetOutput
    from rapidocr.ch_ppocr_cls import TextClsOutput
    from rapidocr.ch_ppocr_rec import TextRecOutput
    engine=LocalOCR().engine
    assert isinstance(engine,OrientedRapidOCR)
    box=np.array(TALL,dtype=np.float32)
    det=TextDetOutput(boxes=np.array([box,box,box]),scores=[.99]*3)
    cls=TextClsOutput(cls_res=[('0',.99),('0',.99),('180',.99)])
    rec=TextRecOutput(imgs=[np.zeros((10,30,3),np.uint8)]*3,txts=['','keep', 'keep'],scores=[.99,.1,.99],word_results=[None]*3)
    raw=engine.build_final_output(np.zeros((220,220,3),np.uint8),det,cls,rec,
        [np.zeros((10,30,3),np.uint8)]*3,{'preprocess':{'ratio_h':2.,'ratio_w':2.}})
    assert list(raw.txts)==['keep']
    assert raw.rotations_cw==[270]
    assert raw.orientation_scores==[.99]
    assert np.allclose(raw.boxes[0],np.array(TALL)*2)


@pytest.mark.parametrize('rotations,scores',[
    ([45],[.9]),([True],[.9]),(['90'],[.9]),([],[]),([90],[float('nan')]),([90],[1.1]),
])
def test_invalid_direction_metadata_is_not_accepted(rotations,scores):
    raw=SimpleNamespace(boxes=[TALL],txts=['Text'],scores=[.9],rotations_cw=rotations,orientation_scores=scores)
    assert parse_result(raw,(200,200)).status=='failed'


def test_parse_preserves_input_quad_and_direction():
    raw=SimpleNamespace(boxes=[TALL],txts=['Text'],scores=[.9],rotations_cw=[270],orientation_scores=[.99])
    r=parse_result(raw,(200,200))
    assert r.status=='ok' and r.lines[0].quad_O==TALL
    assert r.lines[0].rotation_cw==270 and r.lines[0].orientation_score==.99


def test_authenticated_cache_preserves_and_validates_direction(tmp_path):
    from pdf_enhancer.cache import save_ocr,load_ocr,fingerprint
    image=tmp_path/'image.png';Image.new('RGB',(200,200),'white').save(image)
    r=OcrResult('ok',(200,200),[OcrLine('Text',TALL,.9,0,rotation_cw=270,orientation_score=.99)])
    path=tmp_path/'ocr.json';save_ocr(path,r,image,'key')
    loaded=load_ocr(path,image,(200,200),'key')
    assert loaded and loaded.lines[0].rotation_cw==270 and loaded.lines[0].orientation_score==.99
    record=json.loads(path.read_text(encoding='utf-8'))
    record['payload']['lines'][0]['rotation_cw']=45
    record['sha256']=fingerprint(record['payload']);path.write_text(json.dumps(record),encoding='utf-8')
    assert load_ocr(path,image,(200,200),'key') is None
    del record['payload']['lines'][0]['rotation_cw']
    record['sha256']=fingerprint(record['payload']);path.write_text(json.dumps(record),encoding='utf-8')
    assert load_ocr(path,image,(200,200),'key') is None


@pytest.mark.ocr
def test_real_cpu_ocr_retains_four_reading_directions(tmp_path):
    import pymupdf
    from prototype.pdf_to_image import RenderedPage
    from prototype.textlayer import write_searchable
    image=tmp_path/'mixed.png'
    with pymupdf.open() as doc:
        page=doc.new_page(width=1000,height=800)
        for text,point,rotation in [('Horizontal baseline 123',(60,80),0),('Upside baseline 234',(900,180),180),
                                    ('Upwards baseline 345',(160,700),90),('Downwards baseline 456',(700,250),270)]:
            page.insert_text(point,text,fontname='helv',fontsize=30,rotate=rotation)
        page.get_pixmap(dpi=144,alpha=False).save(image)
    r=LocalOCR().recognize(image)
    assert r.status=='ok',r.error
    for label,want in [('Horizontal',0),('Upside',180),('Upwards',270),('Downwards',90)]:
        line=next(line for line in r.lines if label.lower() in line.text.lower())
        assert line.rotation_cw==want
    _,checks=write_searchable(RenderedPage(image,(2000,1600),(1000,800),{}),r,tmp_path/'searchable.pdf')
    assert checks['passed']


@pytest.mark.parametrize('classification,want',[(('0',.99),90),(('180',.99),270)])
def test_skewed_vertical_first_edge_contributes_to_absolute_direction(classification,want):
    from prototype.ocr_orientation import reading_rotation
    quad=[[971,321],[1081,947],[1021,958],[912,331]]
    assert reading_rotation(quad,classification,.9)==want


@pytest.mark.parametrize('field,value',[
    ('rotation_cw',None),('both',None),('orientation_score',None),('orientation_score',True),
    ('orientation_score','0.8'),('orientation_score','missing'),
])
def test_partial_or_unmeasured_vertical_cache_is_a_miss(tmp_path,field,value):
    from pdf_enhancer.cache import save_ocr,load_ocr,fingerprint
    image=tmp_path/'image.png';Image.new('RGB',(1400,1400),'white').save(image)
    quad=[[971,321],[1081,947],[1021,958],[912,331]]
    result=OcrResult('ok',(1400,1400),[OcrLine('Text',quad,.9,0,270,.99)])
    path=tmp_path/'ocr.json';save_ocr(path,result,image,'key')
    record=json.loads(path.read_text(encoding='utf-8'))
    if field=='both':
        record['payload']['lines'][0].update(rotation_cw=None,orientation_score=None)
    elif value=='missing':del record['payload']['lines'][0][field]
    else:record['payload']['lines'][0][field]=value
    record['sha256']=fingerprint(record['payload']);path.write_text(json.dumps(record),encoding='utf-8')
    assert load_ocr(path,image,(1400,1400),'key') is None


@pytest.mark.ocr
def test_real_cpu_skewed_vertical_lines_keep_absolute_reading_axis(tmp_path):
    import io
    import pymupdf
    from PIL import ImageDraw,ImageFont
    from prototype.pdf_to_image import RenderedPage
    from prototype.textlayer import write_searchable
    font=ImageFont.truetype(io.BytesIO(pymupdf.Font('cjk').buffer),44)
    strip=Image.new('RGB',(1000,90),'white')
    ImageDraw.Draw(strip).text((15,15),'Quick tissue sample 123456789',font=font,fill='black')
    engine=LocalOCR()
    for angle,want in [(80,90),(100,90),(260,270)]:
        rotated=strip.rotate(-angle,expand=True,fillcolor='white')
        canvas=Image.new('RGB',(1400,1400),'white')
        canvas.paste(rotated,((1400-rotated.width)//2,(1400-rotated.height)//2))
        image=tmp_path/f'skew-{angle}.png';canvas.save(image)
        result=engine.recognize(image)
        assert result.status=='ok',result.error
        line=next(line for line in result.lines if 'tissue' in line.text.lower())
        assert line.rotation_cw==want
        mapping,checks=write_searchable(RenderedPage(image,(1400,1400),(700,700),{}),result,tmp_path/f'skew-{angle}.pdf')
        assert checks['passed']
        item=mapping['lines'][line.reading_order]
        assert abs((item['reading_angle_deg']-angle+180)%360-180)<2
