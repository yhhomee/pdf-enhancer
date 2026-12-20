"""Qt-free desktop requests, bounded events and authoritative output checks."""
from dataclasses import asdict
from datetime import datetime
import json
from pdf_enhancer.paths import default_job_dir
from pathlib import Path
from uuid import uuid4
from pdf_enhancer.cache import sha, write_json

VERSION = 2
MAX_EVENT_BYTES = 65536
EVENT_TYPES = {'stage_started', 'page_started', 'page_done', 'warning', 'inspection_ready', 'finished', 'control_state'}


def create_request(session: Path, action: str, source: Path, options, **fields) -> tuple[Path, dict]:
    session = Path(session).resolve()
    session.mkdir(parents=True, exist_ok=False)
    data = {'version': VERSION, 'job_id': uuid4().hex, 'action': action,
            'source': str(Path(source).expanduser().resolve()), 'options': json.loads(json.dumps(asdict(options))), **fields}
    path = session/'request.json'
    write_json(path, data)
    return path, data


def result_directory(root: Path, source: Path) -> Path:
    return Path(root).expanduser().absolute()/f'{Path(source).stem}-{datetime.now():%Y%m%d-%H%M%S}-{uuid4().hex[:8]}'


class EventStream:
    def __init__(self, job_id: str):
        self.job_id = job_id
        self.sequence = 0
        self.buffer = bytearray()

    def feed(self, chunk: bytes) -> list[dict]:
        self.buffer.extend(chunk)
        events = []
        while b'\n' in self.buffer:
            line, _, tail = self.buffer.partition(b'\n')
            self.buffer = bytearray(tail)
            if len(line) > MAX_EVENT_BYTES:
                raise ValueError('Worker event exceeds size limit')
            try:
                row = json.loads(line.decode('utf-8'))
                if (not isinstance(row, dict) or type(row.get('version')) is not int or row['version'] != VERSION or
                    row.get('job_id') != self.job_id or type(row.get('seq')) is not int or row['seq'] != self.sequence+1 or
                    not isinstance(row.get('type'), str) or row['type'] not in EVENT_TYPES or
                    type(row.get('page_count')) is not int or row['page_count'] < 0):
                    raise ValueError('Invalid worker event identity, sequence or payload')
                kind = row['type']
                page = row.get('page')
                if page is not None and (type(page) is not int or not 1 <= page <= row['page_count']):
                    raise ValueError('Invalid worker event page')
                if kind in {'page_started', 'page_done'} and page is None:
                    raise ValueError('Page event requires a page number')
                if kind in {'stage_started', 'page_started', 'page_done'} and (not isinstance(row.get('stage'), str) or not row['stage']):
                    raise ValueError('Stage event requires a stage name')
                if kind == 'finished' and (not isinstance(row.get('status'), str) or row['status'] not in {'ok','failed','cancelled'}):
                    raise ValueError('Invalid worker completion status')
                if kind == 'control_state' and (not isinstance(row.get('state'), str) or row['state'] not in {'paused','running','publish_ready','publishing'}):
                    raise ValueError('Invalid worker control state')
                if kind == 'warning' and not isinstance(row.get('message'), str):
                    raise ValueError('Warning event requires a message')
            except (UnicodeError, json.JSONDecodeError) as exc:
                raise ValueError('Invalid UTF-8 JSON worker event') from exc
            self.sequence += 1
            events.append(row)
        if len(self.buffer) > MAX_EVENT_BYTES:
            raise ValueError('Worker event exceeds size limit')
        return events

    def finish(self):
        if self.buffer:
            raise ValueError('Truncated worker event')


def reconcile_output(request: dict) -> dict | None:
    """Accept only the exact requested delivery, never a failed candidate or old file."""
    try:
        from pdf_enhancer.pipeline import Options
        from pdf_enhancer.selection import parse_pages
        from pdf_enhancer.exports import export_names
        from pdf_enhancer.delivery import delivery_record_path, directory_identity
        destination = Path(request['output_dir']).absolute()
        if destination.is_symlink() or not destination.is_dir():
            return None
        source = Path(request['source'])
        options = Options(**request['options'])
        work = Path(request.get('work_dir') or default_job_dir(request['expected_input_sha256']))
        report_path = delivery_record_path(work,destination)
        if report_path.is_symlink() or not report_path.is_file():
            return None
        record = json.loads(report_path.read_text(encoding='utf-8'))
        if (not isinstance(record,dict) or record.get('version') != 1 or
            record.get('directory_identity') != directory_identity(destination)):
            return None
        report = record['report']
        if not isinstance(report,dict) or report.get('output_directory') != str(destination):
            return None
        if (report.get('report_version') != 2 or report['status'] != 'ok' or report['stage'] != 'done' or
            not report['original_unchanged'] or not report['validation']['passed'] or
            report['input_sha256'] != request['expected_input_sha256'] or
            report['source'] != str(source.resolve()) or
            report['options'] != json.loads(json.dumps(asdict(options)))):
            return None
        count = report['source_page_count']
        if type(count) is not int or count < 1 or report['page_count'] != count:
            return None
        selected = list(parse_pages(options.pages,count))
        if report['selected_pages'] != selected:
            return None
        names = export_names(source.stem,options)
        expected_names = {names[f] for f in options.export_formats}
        if {p.name for p in destination.iterdir()} != expected_names:
            return None
        artifacts = report['artifacts']
        if len(artifacts) != len(options.export_formats) or {a['format'] for a in artifacts} != set(options.export_formats):
            return None
        hashes = {}
        for item in artifacts:
            kind = item['format']; path = destination/names[kind]
            pages = list(range(1,count+1)) if kind=='layered' and options.output_scope=='complete' else selected
            if (path.is_symlink() or not path.is_file() or Path(item['path']).absolute() != path or
                item['source_pages'] != pages or item['page_count'] != len(pages) or
                not item['validation']['passed'] or sha(path) != item['sha256']):
                return None
            hashes[path.name] = item['sha256']
        for kind,key in [('layered','output_pdf'),('text','output_text_pdf'),('txt','output_txt'),('jsonl','output_jsonl')]:
            if kind in options.export_formats:
                if report.get(key) != str(destination/names[kind]):
                    return None
            elif key in report:
                return None
        if report['output_sha256'] != hashes:
            return None
        return report
    except (OSError, ValueError, KeyError, TypeError):
        return None
