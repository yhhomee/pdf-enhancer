"""A nonempty text layer must never hide an unprocessed scanned body."""
import io
from PIL import Image
import pymupdf
import pytest


def test_classifies_visible_pages_and_preserves_geometry(tmp_path):
    from pdf_enhancer.inspector import inspect_document
    image = io.BytesIO(); Image.new('RGB', (300, 400), 'white').save(image, format='PNG')
    source = tmp_path / 'classes.pdf'
    with pymupdf.open() as doc:
        p = doc.new_page(width=300, height=400); p.insert_text((20, 30), 'Native text')
        p = doc.new_page(width=300, height=400); p.insert_image(p.rect, stream=image.getvalue()); p.set_rotation(90)
        p = doc.new_page(width=300, height=400); p.insert_image(p.rect, stream=image.getvalue()); p.insert_text((20, 30), 'Header')
        p = doc.new_page(width=300, height=400); p.add_text_annot((30, 40), 'Review')
        doc.save(source)
    report = inspect_document(source)
    assert [p['kind'] for p in report['pages']] == ['native_text', 'scan_only', 'mixed', 'scan_only']
    assert report['pages'][1]['visible_size_pt'] == [400, 300]
    assert report['pages'][1]['rotation'] == 90
    assert report['pages'][2]['image_coverage'] == 1
    assert report['pages'][3]['codes'] == ['page_annotations']


def test_encrypted_document_is_rejected_without_bypass(tmp_path):
    from pdf_enhancer.inspector import inspect_document
    p = tmp_path / 'locked.pdf'
    with pymupdf.open() as doc:
        doc.new_page(); doc.save(p, encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw='owner', user_pw='reader')
    with pytest.raises(ValueError, match='[Ee]ncrypt'):
        inspect_document(p)


@pytest.mark.parametrize('permissions,message', [
    (pymupdf.PDF_PERM_PRINT, 'PDF permissions do not allow copying and modification'),
    (pymupdf.PDF_PERM_COPY | pymupdf.PDF_PERM_MODIFY, 'Encrypted PDFs are not supported'),
])
def test_readable_encrypted_pdf_reports_permission_restrictions_when_present(tmp_path, permissions, message):
    from pdf_enhancer.inspector import inspect_document
    source = tmp_path/'readable-encrypted.pdf'
    with pymupdf.open() as doc:
        doc.new_page()
        doc.save(source, encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw='owner', permissions=permissions)
    with pytest.raises(ValueError, match=message):
        inspect_document(source)


def test_damaged_text_and_forms_are_not_native(tmp_path):
    from pdf_enhancer.inspector import inspect_document
    p = tmp_path / 'special.pdf'
    with pymupdf.open() as doc:
        page = doc.new_page(); page.insert_text((20, 50), '??????????')
        page = doc.new_page(); w = pymupdf.Widget(); w.field_name = 'signature'; w.field_type = pymupdf.PDF_WIDGET_TYPE_SIGNATURE; w.rect = pymupdf.Rect(10, 10, 200, 50); page.add_widget(w)
        doc.save(p)
    kinds = [p['kind'] for p in inspect_document(p)['pages']]
    assert kinds == ['uncertain_or_special', 'scan_only']
    assert 'page_widgets' in inspect_document(p)['pages'][1]['codes']
