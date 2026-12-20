"""python -B -m pdf_enhancer INPUT.pdf [options]."""
import argparse
from datetime import datetime
import json
from pathlib import Path
from uuid import uuid4
from .inspector import inspect_document
from .pipeline import Options, run_document
from .runtime import PROJECT_ROOT


def main() -> int:
    parser = argparse.ArgumentParser(description='Local whole-document OCR, optional independent enhancement, and PDF/TXT output')
    parser.add_argument('input', type=Path)
    parser.add_argument('--inspect', action='store_true', help='classify pages without OCR, cache, or output creation')
    parser.add_argument('--output-dir', type=Path, help='new final directory; existing paths are never overwritten')
    parser.add_argument('--work-dir', type=Path, help='local job/cache directory outside the shared project; reuse to retry or change compression')
    parser.add_argument('--enhance', choices=['none', 'traditional', 'ai'], default='none')
    parser.add_argument('--ocr-source', choices=['original', 'enhanced'], default='original', help='recognize the original render or the enhanced image before compression; enhanced requires --enhance traditional or ai')
    parser.add_argument('--preset', choices=['original', 'lossless', 'balanced', 'compact'], default='balanced',
                        help='original preserves native PDF image streams and only adds OCR; requires --enhance none')
    parser.add_argument('--page-failure', choices=['error', 'degrade'], default='error',
                        help='stop on page errors or keep failed OCR pages without new text')
    parser.add_argument('--mixed-policy', choices=['error', 'preserve', 'redo'], default='error', help='mixed/unreliable pages: stop, retain unmodified (may lack OCR), or rasterize and replace all old text')
    parser.add_argument('--dpi', type=int, help='whole visible page render DPI; default 200; AI input is scaled or skipped to fit the pixel budget')
    parser.add_argument('--ocr-max-side', type=int, default=2000)
    parser.add_argument('--det-side', type=int, default=736)
    parser.add_argument('--retries', type=int, default=1, help='extra OCR attempts per page, 0..3')
    parser.add_argument('--max-page-pixels', type=int, default=40_000_000)
    parser.add_argument('--ai-tile', type=int, default=64)
    parser.add_argument('--ai-timeout', type=float, default=300)
    parser.add_argument('--pages', default='', help='source page selection, e.g. 1-3,5; default all')
    parser.add_argument('--output-scope', choices=['selected','complete'], default='selected')
    parser.add_argument('--ocr-language', choices=['zh-en'], default='zh-en')
    parser.add_argument('--no-correct-orientation', action='store_true')
    parser.add_argument('--formats', nargs='+', choices=['layered','text','txt','jsonl'], default=['layered','txt'])
    parser.add_argument('--naming', choices=['legacy','desktop'], default='legacy')
    args = parser.parse_args()
    try:
        if args.inspect:
            print(json.dumps(inspect_document(args.input.expanduser().resolve()), ensure_ascii=False, indent=2))
            return 0
        options = Options(dpi=args.dpi, enhance=args.enhance, ocr_source=args.ocr_source, preset=args.preset,
                          mixed_policy=args.mixed_policy, page_failure=args.page_failure, retries=args.retries,
                          max_page_pixels=args.max_page_pixels, ocr_max_side=args.ocr_max_side,
                          det_side=args.det_side, ai_tile=args.ai_tile, ai_timeout=args.ai_timeout, pages=args.pages, output_scope=args.output_scope,
                          ocr_language=args.ocr_language, correct_orientation=not args.no_correct_orientation,
                          export_formats=args.formats, naming=args.naming)
        output = args.output_dir or PROJECT_ROOT/'outputs'/f'{args.input.stem}-{datetime.now():%Y%m%d-%H%M%S}-{uuid4().hex[:8]}'
        report = run_document(args.input, output, options, work_dir=args.work_dir)
        print(json.dumps({k: report[k] for k in ['status', 'stage', 'page_count', 'output_pdf', 'output_text_pdf', 'output_txt', 'output_jsonl', 'artifacts', 'selected_pages', 'report_path', 'degraded_pages', 'error_pages', 'error', 'elapsed_seconds', 'warnings'] if k in report}, ensure_ascii=False, indent=2))
        return 0 if report['status'] == 'ok' else 1
    except (OSError, ValueError) as exc:
        print(json.dumps({'status': 'failed', 'error': f'{type(exc).__name__}: {exc}'}, ensure_ascii=False))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
