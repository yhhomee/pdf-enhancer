"""Assemble visible pages, validate in fresh render processes, publish exclusively."""
import errno
import json
import os
from pathlib import Path
import shutil
import subprocess
import numpy as np
import pymupdf
from . import runtime, worker_entry
from prototype.text_validation import normalized_content, validate_text_page


def render_hashes(path: Path, source_pages=None) -> list[str]:
    args = runtime.worker_command(worker_entry.RENDER, path)
    if source_pages is not None:
        args.append(json.dumps(source_pages))
    # On Windows, inheriting the desktop worker's stdin can signal EOF to its control reader.
    proc = subprocess.run(args, stdin=runtime.child_stdin(), creationflags=runtime.NO_WINDOW,
                          capture_output=True, text=True, check=True)
    return json.loads(proc.stdout)


def _select_pages(doc, numbers):
    # select() updates links, but can leave a dead parent above valid bookmarks.
    output = {n:i for i,n in enumerate(numbers)}
    toc = []
    levels = [0]
    original = doc.get_toc(simple=False)
    for level, title, target, dest in original:
        levels = levels[:level]
        if target > 0 and target not in output:
            levels.append(levels[-1])
            continue
        levels.append(levels[-1]+1)
        if target > 0:
            dest['page'] = output[target]
            target = output[target]+1
        toc.append([levels[-1], title, target, dest])
    doc.xref_set_key(doc.pdf_catalog(), 'OpenAction', 'null')
    doc.select([n-1 for n in numbers])
    if len(toc) != len(original):
        doc.set_toc(toc, collapse=0)
    if any(link['kind'] == pymupdf.LINK_GOTO and not 0 <= link.get('page', -1) < len(doc)
           for page in doc for link in page.get_links()):
        raise ValueError('Invalid internal link after page selection')


def assemble(source: Path, replacements: dict[int, Path], candidate: Path, inspection: dict,
             *, preserve_image_streams=False, source_pages=None, flatten_annotations=False):
    # Save a modified in-memory copy; keep native page/link/outline references intact.
    # insert_pdf + a simple TOC rebuild loses destination positions and URI actions.
    with pymupdf.open(source) as doc:
        for index, path in replacements.items():
            page = doc[index]
            width, height = inspection['pages'][index]['visible_size_pt']
            if flatten_annotations and page.first_annot is not None:
                # The raster already contains annotation appearances. Keep links.
                for annot in list(page.annots()):
                    page.delete_annot(annot)
            page.set_rotation(0)
            page.set_mediabox(pymupdf.Rect(0, 0, width, height))
            stream = doc.get_new_xref()
            doc.update_object(stream, '<<>>'); doc.update_stream(stream, b'')
            page.set_contents(stream)
            # Assign a fresh dictionary to THIS page, leaving shared resources alone.
            doc.xref_set_key(page.xref, 'Resources', '<<>>')
            page = doc.reload_page(page)
            with pymupdf.open(path) as replacement:
                if replacement[0].get_contents():
                    page.show_pdf_page(page.rect, replacement, 0, keep_proportion=False)
        if source_pages is not None and source_pages != list(range(1, len(doc)+1)):
            _select_pages(doc, source_pages)
        doc.subset_fonts(fallback=False)
        doc.save(candidate, garbage=4, deflate=not preserve_image_streams,
                 deflate_images=not preserve_image_streams, deflate_fonts=True, use_objstms=1)


def validate_document(candidate: Path, inspection: dict, expected_texts: list[str],
                      expected_pixels: list[str], page_records: list[dict]) -> dict:
    pixels = render_hashes(candidate)
    checks = []
    with pymupdf.open(candidate) as doc:
        if len(doc) != inspection['page_count']:
            raise ValueError('Final PDF page count mismatch')
        for i, page in enumerate(doc):
            record = page_records[i]
            item = {'page': i + 1,
                    'geometry': bool(np.allclose([page.rect.width, page.rect.height], inspection['pages'][i]['visible_size_pt'], atol=.001, rtol=0)),
                    'display': pixels[i] == expected_pixels[i]}
            if record['action'] == 'ocr':
                text = validate_text_page(page, expected_texts[i], record['transform']['lines'], render_mode=3)
                item.update(text=text['text_matches'], hidden_only=text['render_mode'], rotation=page.rotation == 0,
                            characters=text['character_count'] == record['text_character_count'],
                            texttrace_alignment=text['texttrace_alignment'], searchable=text['searchable'])
            else:
                item['text'] = normalized_content(page.get_text(sort=False)) == normalized_content(expected_texts[i])
            if not all(value for key, value in item.items() if key != 'page'):
                raise ValueError(f'Final PDF validation failed: {item}')
            checks.append(item)
    return {'passed': True, 'pages': checks, 'render_dpi': 96, 'separate_render_process': True}


def publish(staging: Path, destination: Path, *, on_reserved=None):
    """Exclusively reserve a directory, register it, then install validated files.

    Validation is finished before reservation. A normal publication error rolls back
    only files installed by this invocation. Recovery must check the local
    completion record and every expected artifact after a process crash.
    """
    destination.mkdir(exist_ok=False)
    owned = []
    try:
        if on_reserved is not None:
            on_reserved()
        paths = sorted(staging.iterdir())
        for source in paths:
            target = destination / source.name
            # Hard-link installation is same-volume, atomic, and cannot clobber.
            try:
                os.link(source, target)
                owned.append((target, target.stat().st_ino))
            except OSError as exc:
                if exc.errno not in {errno.ENOTSUP, errno.EOPNOTSUPP, errno.EXDEV, errno.EPERM, errno.ENOSYS}:
                    raise
                # FAT/exFAT and some mounted volumes do not support hard links.
                with target.open('xb') as stream, source.open('rb') as original:
                    owned.append((target, os.fstat(stream.fileno()).st_ino))
                    shutil.copyfileobj(original, stream)
                    stream.flush()
                    os.fsync(stream.fileno())
        staging_files = list(staging.iterdir())
        for path in staging_files:
            path.unlink()
        staging.rmdir()
    except BaseException:
        for path, inode in owned:
            if path.is_file() and not path.is_symlink() and path.stat().st_ino == inode:
                path.unlink()
        try:
            destination.rmdir()
        except OSError:
            pass
        raise
