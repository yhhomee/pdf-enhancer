"""Conservative page classification; ambiguous pages require an explicit policy."""
from pathlib import Path
import math
import pymupdf


def inspect_document(source: Path) -> dict:
    with pymupdf.open(source) as doc:
        if not doc.is_pdf:
            raise ValueError('Input must be a PDF')
        encrypted_error = 'Encrypted PDFs are not supported in this MVP; supply an authorized unencrypted copy'
        if doc.needs_pass or doc.is_encrypted:
            raise ValueError(encrypted_error)
        required = pymupdf.PDF_PERM_COPY | pymupdf.PDF_PERM_MODIFY
        if doc.permissions & required != required:
            raise ValueError('PDF permissions do not allow copying and modification')
        if doc.metadata.get('encryption'):
            raise ValueError(encrypted_error)
        if not len(doc):
            raise ValueError('PDF has no pages')
        document_reasons = []
        catalog = doc.pdf_catalog()
        document_codes = []
        if doc.xref_get_key(catalog, 'AcroForm')[0] != 'null':
            document_codes.append('document_forms')
            document_reasons.append('document-level forms/XFA are unsupported')
        action_type, action = doc.xref_get_key(catalog, 'OpenAction')
        if action_type == 'xref':
            action = doc.xref_object(int(action.split()[0])).lstrip()
        simple_jump = action.startswith('[') or (
            doc.xref_get_key(catalog, 'OpenAction/S')[1] == '/GoTo'
            and doc.xref_get_key(catalog, 'OpenAction/Next')[0] == 'null')
        if (doc.xref_get_key(catalog, 'Names/JavaScript')[0] != 'null' or
                (action_type != 'null' and not simple_jump)):
            document_codes.append('document_javascript')
            document_reasons.append('document JavaScript or unsupported open action')
        if doc.embfile_count() or doc.get_sigflags() > 0 or doc.get_ocgs():
            document_codes.append('document_attachments_signatures_layers')
            document_reasons.append('attachments, signatures, or optional-content layers are unsupported')
        pages = []
        for index, page in enumerate(doc):
            rect = page.rect
            area = rect.width * rect.height
            reasons = []
            codes = []
            links = page.get_links()
            if 'document_javascript' not in document_codes and any(
                    doc.xref_get_key(xref, 'A/S')[1] == '/JavaScript'
                    or doc.xref_get_key(xref, 'A/Next')[0] != 'null'
                    or doc.xref_get_key(xref, 'AA')[0] != 'null'
                    for xref, _, _ in page.annot_xrefs() if xref > 0):
                document_codes.append('document_javascript')
                document_reasons.append('annotation script or unsupported additional action')
            if page.first_annot is not None:
                codes.append('page_annotations')
            if page.first_widget is not None:
                codes.append('page_widgets')
            if codes:
                # Classify the page body without widget labels or annotation drawings.
                # This inspection handle is never saved.
                doc.xref_set_key(page.xref, 'Annots', 'null')
                page = doc.reload_page(page)
            if not math.isfinite(area) or area <= 0 or area * (96 / 72) ** 2 > 40_000_000:
                codes.append('page_size')
                reasons.append('unsupported visible page size')
            images = page.get_image_info()
            # get_image_info reports actual drawings, including inline images.
            coverage = min(1.0, sum(max(0, ((pymupdf.Rect(x['bbox']) * page.rotation_matrix) & rect).get_area()) for x in images) / area) if area > 0 else 0
            text = page.get_text(sort=False)
            chars = ''.join(text.split())
            bad = sum(c in '\ufffd\x00?' or (ord(c) < 32) for c in chars)
            if chars and bad / len(chars) > 0.2:
                reasons.append('unreliable extractable text')
            if chars and any(span['type'] == 3 or span.get('opacity', 1) == 0 for span in page.get_texttrace()):
                reasons.append('hidden or transparent text layer requires review')
            text_area = sum((pymupdf.Rect(block[:4]) * page.rotation_matrix & rect).get_area()
                            for block in page.get_text('blocks') if block[6] == 0)
            text_coverage = min(1.0, text_area/area) if area > 0 else 0
            drawings = page.get_drawings()
            if chars and text_coverage < .05 and any(item['rect'].get_area() > area*.1 for item in drawings):
                reasons.append('sparse text with a substantial vector body requires review')
            if not chars and not images and drawings:
                reasons.append('vector-only content is not a confirmed blank scan')
            kind = 'uncertain_or_special' if reasons else 'mixed' if chars and images else 'native_text' if chars else 'scan_only'
            if 'page_annotations' in codes:
                reasons.append('annotations require explicit preservation review')
            if 'page_widgets' in codes:
                reasons.append('form/signature widgets are unsupported')
            if doc.xref_get_key(page.xref, 'UserUnit')[1] not in ('null', '1'):
                codes.append('page_userunit')
                reasons.append('non-default UserUnit is unsupported')
            if links and not chars:
                codes.append('page_scan_links')
                reasons.append('links on a scan require preservation review')
            if kind == 'mixed':
                reasons.append('drawn images and existing text may contain unrecognized scanned body')
            pages.append({'page': index + 1, 'kind': kind, 'reasons': reasons, 'codes': codes,
                          'visible_size_pt': [rect.width, rect.height], 'rotation': page.rotation,
                          'mediabox': list(page.mediabox), 'cropbox': list(page.cropbox),
                          'text_characters': len(chars), 'text_coverage': text_coverage, 'image_coverage': coverage,
                          'image_drawings': len(images),
                          'links': [{k: list(v) if isinstance(v, (pymupdf.Rect, pymupdf.Point)) else v
                                     for k, v in link.items()} for link in links]})
        return {'page_count': len(doc), 'pages': pages, 'outline': doc.get_toc(),
                'document_reasons': document_reasons, 'document_codes': document_codes,
                'open_action': action_type != 'null',
                'named_destinations': any(doc.xref_get_key(doc.pdf_catalog(), key)[0] != 'null' for key in ['Names/Dests', 'Dests']),
                'embedded_files': doc.embfile_count(),
                'limitations': ['Page classification is heuristic; mixed/uncertain pages follow the configured policy',
                                'Document-level attachments, tags, layers and metadata are not guaranteed preserved']}
