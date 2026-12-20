"""Strict source-page selection shared by preflight, CLI and desktop."""
import re


def page_ranges(expression: str, page_count: int | None = None) -> tuple[tuple[int, int], ...]:
    """Validate a draft without expanding ranges or requiring an inspection."""
    if not isinstance(expression, str) or (page_count is not None and (type(page_count) is not int or page_count < 1)):
        raise ValueError('Invalid page selection or document page count')
    value = expression.strip().replace('，', ',')
    if value in {'', '全部'}:
        return ((1, page_count),) if page_count is not None else ()
    ranges = []
    for part in value.split(','):
        match = re.fullmatch(r'\s*([0-9]+)\s*(?:-\s*([0-9]+)\s*)?', part)
        if match is None:
            raise ValueError('Invalid page range; use 1-3, 5 or 全部')
        first, last = int(match[1]), int(match[2] or match[1])
        if not 1 <= first <= last or (page_count is not None and last > page_count):
            raise ValueError(f'Page range outside 1..{page_count} or reversed')
        ranges.append((first, last))
    return tuple(ranges)


def parse_pages(expression: str, page_count: int) -> tuple[int, ...]:
    if type(page_count) is not int or page_count < 1:
        raise ValueError('Invalid page selection or document page count')
    selected = set()
    for first, last in page_ranges(expression, page_count):
        selected.update(range(first, last + 1))
    return tuple(sorted(selected))
