"""Portable page text records and verified text-only deliverables."""
import json
from pathlib import Path
import numpy as np
import pymupdf
from prototype.fonts import LocalFonts
from prototype.geometry import quad_axis
from prototype.textlayer import line_geometry, place_line
from prototype.text_validation import validate_text_page
from .cache import sha


def native_record(source: Path, index: int) -> dict:
    with pymupdf.open(source) as doc:
        page = doc[index]
        lines = []
        for block in page.get_text('dict')['blocks']:
            if block['type'] != 0:
                continue
            for line in block['lines']:
                text = ''.join(span['text'] for span in line['spans'])
                if not text.strip():
                    continue
                q = pymupdf.recover_line_quad(line)
                points = [point * page.rotation_matrix for point in (q.ul,q.ur,q.lr,q.ll)]
                quad = [[p.x,p.y] for p in points]
                lines.append({'text':text, 'quad_page_pt':quad, 'reading_order':len(lines),
                              'rotation_cw':quad_axis(quad), 'confidence':None, 'quad_ocr_px':None})
        return {'schema_version':1, 'source_page':index+1, 'text_source':'native',
                'page_size_pt':[page.rect.width,page.rect.height], 'coordinate_system':'visible_page_top_left_pt',
                'text':page.get_text(sort=False), 'lines':lines}


def ocr_record(source_page: int, page_size, result, transform, requested, used) -> dict:
    lines = []
    by_order = {line.reading_order: line for line in result.lines}
    for mapping in transform['lines']:
        line = by_order[mapping['reading_order']]
        lines.append({'text':line.text, 'quad_page_pt':mapping['canonical_quad_P'],
                      'quad_ocr_px':line.quad_O, 'confidence':line.score,
                      'reading_order':line.reading_order, 'rotation_cw':line.rotation_cw,
                      'affine_fit_residual_pt':mapping['affine_fit_residual_pt']})
    return {'schema_version':1, 'source_page':source_page, 'text_source':'ocr',
            'page_size_pt':list(page_size), 'coordinate_system':'visible_page_top_left_pt',
            'text':'\n'.join(line['text'] for line in lines)+('\n' if lines else ''), 'lines':lines,
            'ocr_image_size_px':list(result.image_size_O), 'ocr_source_requested':requested,
            'ocr_source_used':used, 'engine_version':result.engine_version, 'model_id':result.model_id}


def export_text_pdf(records: list[dict], path: Path) -> dict:
    fonts = LocalFonts()
    page_mappings = []
    with pymupdf.open() as doc:
        for record in records:
            page = doc.new_page(width=record['page_size_pt'][0], height=record['page_size_pt'][1])
            widths = {}
            mappings = []
            page_mappings.append(mappings)
            for index, line in enumerate(record['lines']):
                geometry = line_geometry(line['quad_page_pt'], line['rotation_cw'])
                if geometry is None:
                    raise ValueError('Degenerate geometry in text PDF export record')
                geometry['reading_order'] = line.get('reading_order', index)
                mappings.append(place_line(page, fonts, widths, line['text'], geometry, render_mode=0))
        doc.subset_fonts(fallback=False)
        doc.save(path,garbage=4,deflate=True,deflate_fonts=True)
    checks = []
    with pymupdf.open(path) as doc:
        if len(doc) != len(records):
            raise ValueError('Text PDF page count mismatch')
        for page, record, mappings in zip(doc, records, page_mappings):
            text = validate_text_page(page, record['text'], mappings, render_mode=0)
            if (page.get_images() or not text['render_mode'] or not text['text_matches'] or
                not np.allclose([page.rect.width,page.rect.height],record['page_size_pt'],atol=.001,rtol=0)):
                raise ValueError('Text PDF visible content or geometry mismatch')
            if not text['texttrace_alignment'] or not text['searchable']:
                raise ValueError(f'Text PDF alignment or search check failed on source page {record["source_page"]}: '
                                 f'{text["line_search"]}')
            checks.append({'source_page':record['source_page'],'passed':True,'line_search':text['line_search']})
    return {'passed':True,'pages':checks,'visible_text':True,'no_images':True}


def artifact(kind, path, destination, source_pages, validation):
    return {'format':kind, 'path':str(destination/path.name), 'page_count':len(source_pages),
            'source_pages':source_pages, 'sha256':sha(path), 'validation':validation}


def export_names(stem, options):
    return {'layered':f'{stem}_searchable.pdf' if options.naming=='legacy' else f'{stem}.layered.pdf',
            'text':f'{stem}.text.pdf', 'txt':f'{stem}_searchable.txt' if options.naming=='legacy' else f'{stem}.p.txt',
            'jsonl':f'{stem}.jsonl'}


def write_text_exports(records, staging, destination, stem, options):
    names = export_names(stem, options)
    pages = [r['source_page'] for r in records]
    rows = [{**record, 'output_page':i+1} for i,record in enumerate(records)]
    artifacts = []
    for kind in options.export_formats:
        if kind=='layered':
            continue
        path = staging/names[kind]
        if kind=='text':
            validation = export_text_pdf(records,path)
        elif kind=='txt':
            text = '\f'.join(r['text'] for r in records)
            path.write_text(text,encoding='utf-8',newline='\n')
            if path.read_text(encoding='utf-8') != text:
                raise ValueError('TXT content mismatch')
            validation = {'passed':True}
        else:
            with path.open('x',encoding='utf-8',newline='\n') as stream:
                for row in rows:
                    stream.write(json.dumps(row,ensure_ascii=False,allow_nan=False)+'\n')
            checked = [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()]
            if checked != rows:
                raise ValueError('JSONL content mismatch')
            validation = {'passed':True,'schema_version':1}
        artifacts.append(artifact(kind,path,destination,pages,validation))
    return artifacts
