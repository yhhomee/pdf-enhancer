"""Reading order rotates inside the fixed source quad, never the visible page."""
import numpy as np
from pathlib import Path
import pymupdf
import pytest
from PIL import Image
from prototype.ocr_rapid import OcrLine,OcrResult
from prototype.textlayer import write_searchable
from test_textlayer import blank_render


def test_four_reading_directions_preserve_text_search_and_pixels(tmp_path):
    rendered=blank_render(tmp_path)
    rows=[
        ('Horizontal tissue cells',[[40,40],[540,40],[540,80],[40,80]],0,[1,0]),
        ('Upside down repeated letters',[[40,120],[540,120],[540,160],[40,160]],180,[-1,0]),
        ('Clockwise cells',[[40,200],[80,200],[80,380],[40,380]],90,[0,1]),
        ('Counterclockwise tissue',[[140,200],[180,200],[180,380],[140,380]],270,[0,-1]),
    ]
    result=OcrResult('ok',rendered.image_size,[OcrLine(t,q,.99,i,rotation_cw=r) for i,(t,q,r,_) in enumerate(rows)])
    mapping,checks=write_searchable(rendered,result,tmp_path/'four.pdf')
    assert checks['passed']
    with pymupdf.open(tmp_path/'four.pdf') as doc:
        for span,(_,quad,rotation,direction),item in zip(doc[0].get_texttrace(),rows,mapping['lines']):
            assert np.allclose(span['dir'],direction,atol=1e-5)
            assert item['rotation_cw']==rotation
            assert np.allclose(item['canonical_quad_P'],np.array(quad)*.5)
        assert all(doc[0].search_for(text,flags=0) for text,_,_,_ in rows)
    assert 'tissue cells' in checks['extracted_text']


def test_tall_legacy_line_requires_new_direction_metadata(tmp_path):
    rendered=blank_render(tmp_path)
    line=OcrLine('tissue cells',[[40,40],[70,40],[70,350],[40,350]],.9,0)
    with pytest.raises(ValueError,match='direction'):
        write_searchable(rendered,OcrResult('ok',rendered.image_size,[line]),tmp_path/'legacy.pdf')
    assert not (tmp_path/'legacy.pdf').exists()


def test_unmeasured_off_axis_text_still_refused(tmp_path):
    rendered=blank_render(tmp_path)
    theta=np.radians(30);matrix=np.array([[np.cos(theta),-np.sin(theta)],[np.sin(theta),np.cos(theta)]])
    q=np.array([[0,0],[300,0],[300,30],[0,30]])@matrix.T+[100,50]
    line=OcrLine('Unsupported unmeasured oblique',q.tolist(),.9,0)
    with pytest.raises(ValueError,match='15'):
        write_searchable(rendered,OcrResult('ok',rendered.image_size,[line]),tmp_path/'oblique.pdf')


def test_measured_real_oblique_numeric_box_preserves_ocr_text(tmp_path):
    rendered=blank_render(tmp_path)
    quad=(np.array([[409.8080139160156,406.25],[548.8720092773438,338.75],
                    [561.1785278320312,363.75],[422.11456298828125,431.25]])-[200,200]).tolist()
    line=OcrLine('200000',quad,.9125,0,0,.6292682886123657)
    result=OcrResult('ok',rendered.image_size,[line]);before=result.to_dict()
    mapping,checks=write_searchable(rendered,result,tmp_path/'numeric.pdf')
    assert checks['passed'] and checks['strict_text_equal']
    assert result.to_dict()==before
    assert abs(mapping['lines'][0]['reading_angle_deg']+25.8913840996)<1e-6
    assert checks['line_search'][0]['max_edge_error_pt']<1


@pytest.mark.parametrize('angle',[-26,30,60,120,210,300])
def test_measured_oblique_lines_preserve_actual_reading_angle(tmp_path,angle):
    rendered=blank_render(tmp_path)
    theta=np.radians(angle);rotation=np.array([[np.cos(theta),-np.sin(theta)],[np.sin(theta),np.cos(theta)]])
    quad=np.array([[-140,-10],[140,-10],[140,10],[-140,10]])@rotation.T+[300,200]
    axis=int(np.floor((angle+45)/90)*90)%360
    line=OcrLine('Repeated tissue 200000',quad.tolist(),.99,0,axis,.99)
    result=OcrResult('ok',rendered.image_size,[line])
    mapping,checks=write_searchable(rendered,result,tmp_path/'measured.pdf')
    assert checks['passed']
    assert abs((mapping['lines'][0]['reading_angle_deg']-angle+180)%360-180)<1e-5
    with pymupdf.open(tmp_path/'measured.pdf') as doc:
        assert np.allclose(doc[0].get_texttrace()[0]['dir'],[np.cos(theta),np.sin(theta)],atol=1e-5)
        assert doc[0].search_for(line.text,flags=0)


def test_four_times_enhanced_ocr_rotated_line_survives_compact_pipeline(tmp_path,monkeypatch):
    from test_mvp_pipeline import document
    from pdf_enhancer import pipeline as p
    class Engine:
        def __init__(self,**kwargs):pass
        def recognize(self,path):
            with Image.open(path) as image:w,h=image.size
            return OcrResult('ok',(w,h),[OcrLine('Repeated tissue cells',[[w*.2,h*.2],[w*.3,h*.2],[w*.3,h*.8],[w*.2,h*.8]],.99,0,rotation_cw=270)])
    def enhance(source,output,config):
        with Image.open(source) as image:Image.new('RGB',(image.width*4,image.height*4),'white').save(output)
        return {'status':'ok','tool':{'release':'fixture'}}
    monkeypatch.setattr(p,'LocalOCR',Engine);monkeypatch.setattr(p,'enhance_ai',enhance)
    r=p.run_document(document(tmp_path/'source.pdf'),tmp_path/'out',p.Options(dpi=72,enhance='ai',ocr_source='enhanced',preset='compact'),work_dir=tmp_path/'job')
    assert r['status']=='ok',r
    t=r['pages'][0]['transform']
    assert np.allclose(t['T_O_from_S'],np.diag([4,4,1]))
    assert t['lines'][0]['rotation_cw']==270
    with pymupdf.open(r['output_pdf']) as doc:
        hit=doc[0].search_for('Repeated tissue cells',flags=0)[0]
        assert np.max(np.abs(np.array(list(hit))-[60.06,80.14,90.09,320.56]))<1
        assert np.allclose(doc[0].get_texttrace()[0]['dir'],[0,-1],atol=1e-5)
    assert Path(r['output_txt']).read_text(encoding='utf-8')=='Repeated tissue cells\n'


def test_long_rotated_line_uses_actual_embedded_pdf_advance_widths(tmp_path):
    from prototype.pdf_to_image import RenderedPage
    image=tmp_path/'source.png';Image.new('RGB',(400,2000),'white').save(image)
    rendered=RenderedPage(image,(400,2000),(200,1000),{})
    text='can  a i  s a a       e     a'
    line=OcrLine(text,[[40,40],[80,40],[80,1940],[40,1940]],.9,0,rotation_cw=90)
    _,checks=write_searchable(rendered,OcrResult('ok',rendered.image_size,[line]),tmp_path/'long.pdf')
    assert checks['passed']
    assert checks['line_search'][0]['max_edge_error_pt']<1


def test_half_turn_line_with_edge_spaces_keeps_search_and_full_box(tmp_path):
    rendered=blank_render(tmp_path)
    text=' n-  /so   '
    quad=[[60,300],[540,300],[540,320],[60,320]]
    line=OcrLine(text,quad,.53,0,rotation_cw=180)
    output=tmp_path/'edge-spaces.pdf'
    _,checks=write_searchable(rendered,OcrResult('ok',rendered.image_size,[line]),output)
    assert checks['passed']
    assert checks['line_search'][0]['max_edge_error_pt']<1
    with pymupdf.open(output) as doc:
        assert doc[0].get_text(sort=False).strip()==text.strip()
        assert doc[0].search_for(text.strip(),flags=0)


def test_duplicate_edge_space_lines_validate_each_own_box(tmp_path):
    rendered=blank_render(tmp_path)
    text=' n-  /so   '
    rows=[
        OcrLine(text,[[60,40],[540,40],[540,60],[60,60]],.53,0,rotation_cw=0),
        OcrLine(text,[[60,300],[540,300],[540,320],[60,320]],.53,1,rotation_cw=180),
    ]
    _,checks=write_searchable(rendered,OcrResult('ok',rendered.image_size,rows),tmp_path/'duplicate.pdf')
    assert checks['passed']
    assert all(row['max_edge_error_pt']<1 for row in checks['line_search'])


def test_edge_space_fallback_does_not_change_color_display_validation(tmp_path):
    rendered=blank_render(tmp_path)
    y,x=np.indices((800,1200))
    pixels=np.stack(((x*3+y)%256,(x+y*5)%256,(x*7+y*2)%256),axis=-1).astype(np.uint8)
    display=tmp_path/'color.png'
    Image.fromarray(pixels).save(display)
    line=OcrLine(' n-  /so   ',[[60,300],[540,300],[540,320],[60,320]],.53,0,rotation_cw=180)
    output=tmp_path/'color-searchable.pdf'
    _,checks=write_searchable(rendered,OcrResult('ok',rendered.image_size,[line]),output,
                              display_image=display)
    assert checks['passed'],checks
    assert checks['checks']['visible_pixels_unchanged']


def test_skewed_vertical_quad_uses_absolute_direction_and_rejects_missing(tmp_path):
    from prototype.pdf_to_image import RenderedPage
    image=tmp_path/'source.png';Image.new('RGB',(1400,1400),'white').save(image)
    rendered=RenderedPage(image,(1400,1400),(700,700),{})
    quad=[[971,321],[1081,947],[1021,958],[912,331]]
    line=OcrLine('Quick tissue sample 123456789',quad,.99,0,rotation_cw=270)
    mapping,checks=write_searchable(rendered,OcrResult('ok',rendered.image_size,[line]),tmp_path/'skew.pdf')
    assert checks['passed']
    with pymupdf.open(tmp_path/'skew.pdf') as doc:
        direction=doc[0].get_texttrace()[0]['dir']
        assert direction[1]<-.95
    assert abs(mapping['lines'][0]['reading_angle_deg']+100)<1
    line.rotation_cw=None
    with pytest.raises(ValueError,match='direction'):
        write_searchable(rendered,OcrResult('ok',rendered.image_size,[line]),tmp_path/'unknown.pdf')
