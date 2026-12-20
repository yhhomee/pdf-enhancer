"""Measured local font selection for unchanged Unicode OCR lines. Never downloads."""
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import re
import sys
import unicodedata
import pymupdf


def embedded_cid_widths(doc, font_xref: int):
    """Read the integer widths actually emitted for our new Identity-H font.

    FreeType advances retain more precision than the embedded PDF /W table;
    fitting very long rotated lines with the former accumulates endpoint drift.
    These objects are generated here by insert_font, not imported source fonts.
    """
    if doc.xref_get_key(font_xref, 'Encoding')[1] != '/Identity-H':
        return None
    descendants = doc.xref_get_key(font_xref, 'DescendantFonts')[1]
    match = re.search(r'(\d+)\s+\d+\s+R', descendants)
    if match is None:
        raise ValueError('Embedded CID font has no descendant')
    descendant = int(match[1])
    kind, value = doc.xref_get_key(descendant, 'W')
    if kind == 'xref':
        value = doc.xref_object(int(value.split()[0]))
    default_kind, default_value = doc.xref_get_key(descendant, 'DW')
    default = float(default_value) if default_kind != 'null' else 1000.
    widths = {}
    if kind == 'null':
        return widths, default
    tokens = re.findall(r'\[|\]|[-+]?(?:\d+(?:\.\d*)?|\.\d+)', value)
    stack = [[]]
    for token in tokens:
        if token == '[':
            child = []; stack[-1].append(child); stack.append(child)
        elif token == ']':
            if len(stack) <= 1:
                raise ValueError('Invalid embedded font width array')
            stack.pop()
        else:
            stack[-1].append(float(token))
    if len(stack) != 1 or len(stack[0]) != 1 or not isinstance(stack[0][0], list):
        raise ValueError('Invalid embedded font width array')
    items = stack[0][0]
    index = 0
    while index < len(items):
        start = int(items[index]); values = items[index+1]
        if isinstance(values, list):
            widths.update({start+i: width for i, width in enumerate(values)})
            index += 2
        else:
            end = int(values); width = items[index+2]
            widths.update({i: width for i in range(start, end+1)})
            index += 3
    return widths, default


def encoded_text_length(font, text: str, cid_widths) -> float:
    if cid_widths is None:
        return font.text_length(text, fontsize=1)
    widths, default = cid_widths
    return sum(widths.get(font.has_glyph(ord(char)), default) for char in text)/1000


def local_font_candidates() -> list[Path]:
    if sys.platform == 'darwin':
        return [Path('/System/Library/Fonts/Supplemental/Arial Unicode.ttf'),
                Path('/Library/Fonts/Arial Unicode.ttf'),
                Path('/System/Library/Fonts/Apple Symbols.ttf')]
    if sys.platform == 'win32':
        root = Path(os.environ.get('WINDIR', 'C:/Windows'))/'Fonts'
        return [root/'seguisym.ttf', root/'segoeui.ttf', root/'arial.ttf', root/'arialuni.ttf']
    return []


@dataclass
class MeasuredFont:
    font: pymupdf.Font
    resource: str
    source: str

    def covers(self, text: str) -> bool:
        return all(self.font.has_glyph(ord(c)) for c in text)

    def record(self) -> dict:
        return {'name':self.font.name, 'resource':self.resource, 'source':self.source,
                'sha256':hashlib.sha256(self.font.buffer).hexdigest()}


class LocalFonts:
    def __init__(self):
        self.primary = MeasuredFont(pymupdf.Font('cjk'), 'OCRFont', 'PyMuPDF bundled cjk font buffer')
        self._loaded = []
        self._candidates = None
        self._tried = set()

    def choose(self, text: str) -> list[tuple[MeasuredFont, str]]:
        if self.primary.covers(text):
            return [(self.primary, text)]
        for entry in self._loaded:
            if entry.covers(text):
                return [(entry, text)]
        if self._candidates is None:
            self._candidates = local_font_candidates()
        for path in self._candidates:
            if path in self._tried:
                continue
            self._tried.add(path)
            try:
                font = pymupdf.Font(fontfile=str(path))
            except (OSError, RuntimeError, ValueError, pymupdf.mupdf.FzErrorBase):
                continue
            entry = MeasuredFont(font, f'OCRFallback{len(self._loaded)+1}', str(path))
            self._loaded.append(entry)
            if entry.covers(text):
                return [(entry, text)]
        candidates = [self.primary, *self._loaded]
        runs = []
        missing = set()
        for char in text:
            entry = next((candidate for candidate in candidates if candidate.covers(char)), None)
            if entry is None:
                missing.add(ord(char))
            elif runs and runs[-1][0] is entry:
                runs[-1][1].append(char)
            else:
                runs.append((entry, [char]))
        if missing:
            codes = ', '.join(f'U+{code:04X} ({unicodedata.name(chr(code), "UNKNOWN")})' for code in sorted(missing))
            raise ValueError(f'OCR text contains characters unavailable in the local PDF font: {codes}')
        return [(entry, ''.join(chars)) for entry, chars in runs]

    def records(self, resources) -> list[dict]:
        entries = {entry.resource: entry for entry in [self.primary, *self._loaded]}
        return [entries[name].record() for name in resources]
