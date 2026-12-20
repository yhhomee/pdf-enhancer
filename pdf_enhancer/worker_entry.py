"""Shared internal commands for the desktop app and the Windows console worker."""
import sys

DESKTOP = '--desktop-worker'
RENDER = '--internal-render-hashes'


def main() -> int:
    # Each comparison runs in a fresh process. Keep the renderer free of UI and OCR imports.
    if sys.argv[1:2] == [RENDER] and len(sys.argv) in (3, 4):
        import hashlib
        import json
        import pymupdf
        with pymupdf.open(sys.argv[2]) as doc:
            pages = json.loads(sys.argv[3]) if len(sys.argv) == 4 else range(1, len(doc)+1)
            print(json.dumps([hashlib.sha256(doc[n-1].get_pixmap(
                dpi=96, colorspace=pymupdf.csRGB, alpha=False).samples).hexdigest() for n in pages]))
        return 0
    if sys.argv[1:2] == [DESKTOP] and len(sys.argv) == 3:
        from pdf_enhancer.desktop_worker import main as run_worker
        return run_worker(sys.argv[2])
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
