"""One admission policy for desktop inspection and actual processing."""
import math
import pymupdf
from .selection import parse_pages


def page_action(page: dict, policy: str) -> str:
    if page['kind'] == 'native_text':
        return 'preserve'
    if page['kind'] == 'scan_only':
        return 'ocr'
    return {'error': 'blocked', 'preserve': 'preserve', 'redo': 'ocr'}[policy]


def export_render_pages(page_count: int, selected: list[int], options) -> tuple[list[int], list[int]]:
    layered_pages = list(range(1, page_count + 1)) if options.output_scope == 'complete' else selected
    if 'layered' in options.export_formats:
        return layered_pages, layered_pages
    return layered_pages, selected if 'text' in options.export_formats else []


def plan_pages(inspection: dict, options) -> dict:
    pages = inspection['pages']
    selected = list(parse_pages(options.pages, len(pages)))
    selected_set = set(selected)
    actions = [page_action(page, options.mixed_policy) if n in selected_set else 'preserve'
               for n, page in enumerate(pages, 1)]
    layered_pages, hash_pages = export_render_pages(len(pages), selected, options)
    layered = 'layered' in options.export_formats
    errors, issues, warnings = [], [], []
    blocked = set()

    def reject(code, reason, *numbers):
        errors.append(reason)
        issues.append({'code':code, 'pages':list(numbers)})
        blocked.update(numbers)

    retained = set(layered_pages) if layered else set()
    if layered:
        for code, reason in zip(inspection['document_codes'], inspection['document_reasons'], strict=True):
            reject(code, reason)
        if len(retained) < len(pages):
            if inspection['named_destinations']:
                reject('named_destinations_subset', 'Page deletion with named references is unsupported')
            if inspection['open_action']:
                warnings.append('仅导出部分页，已移除文档打开时的跳转。')
            bookmarks = sum(row[2] > 0 and row[2] not in retained for row in inspection['outline'])
            links = sum(link['kind'] == pymupdf.LINK_GOTO and link.get('page', -1)+1 not in retained
                        for n in retained for link in pages[n-1]['links'])
            if bookmarks or links:
                warnings.append(f'已移除指向未导出页的 {bookmarks} 个书签和 {links} 个链接。')

    hashed = set(hash_pages)
    normalized = set()
    for n in selected:
        page = pages[n-1]
        changed = page['rotation'] or page['cropbox'] != page['mediabox']
        for code in page['codes']:
            if code in {'page_annotations', 'page_widgets', 'page_scan_links'}:
                if not layered or (code == 'page_annotations' and not changed):
                    continue
            reject(code, f'Page {n}: {code}', n)
            actions[n-1] = 'blocked'
        if actions[n-1] == 'blocked' and n not in blocked:
            reject('mixed_pages', f'Page {n} needs an explicit mixed-page policy', n)
        if actions[n-1] == 'ocr' and changed and layered:
            normalized.add(n)

    for n, page in enumerate(pages, 1):
        needs_ocr = actions[n-1] == 'ocr'
        if options.preset == 'original' and needs_ocr and page['kind'] != 'scan_only':
            reject('original_mode_replace_text', f'Original display mode cannot replace existing text on page {n}', n)
        if n in normalized and (page['links'] or inspection['named_destinations'] or
                                any(item[2] == n for item in inspection['outline'])):
            reject('rebuilt_page_references', f'Page {n}: links or bookmarks on a cropped/rotated rebuilt page', n)
        if n in retained:
            for link in page['links']:
                target = link.get('page', -1) + 1
                if link.get('kind') == pymupdf.LINK_GOTO and target in normalized:
                    reject('rebuilt_page_references', 'Internal link targets a cropped/rotated rebuilt page', target)
        dpi = max(96 if n in hashed else 0, options.render_dpi if needs_ocr else 0)
        width, height = page['visible_size_pt']
        if dpi and math.ceil(width*dpi/72)*math.ceil(height*dpi/72) > options.max_page_pixels:
            reject('page_pixel_budget', f'Page {n} exceeds max_page_pixels before rendering at {dpi} DPI', n)
    return {'selected_pages':selected, 'allowed': not errors, 'actions': actions, 'issues':issues, 'warnings':warnings, 'errors': errors, 'error_pages': sorted(blocked)}
