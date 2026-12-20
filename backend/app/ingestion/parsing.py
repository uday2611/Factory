"""Bounded CSV/JSON parsing, record validation, and duplicate reporting."""

import csv
import hashlib
import io
import json
import re
from dataclasses import dataclass, field

from pydantic import ValidationError

from app.config import Settings
from app.ingestion.contracts import INPUT_SCHEMAS, InputRecord
from app.schemas import ImportIssue, ImportResponse, TableImportCounts
from app.synthetic.schema import OBSERVATION_SCHEMA

MAX_FILES = 20
MAX_ISSUES = 100


@dataclass(frozen=True)
class ImportFile:
    name: str
    content: bytes


@dataclass(frozen=True)
class ParsedRecord:
    table: str
    file: str
    row: int
    raw: dict
    model: InputRecord
    external_id: str
    canonical_hash: str

    @property
    def source_system(self) -> str:
        return f"synthetic-{OBSERVATION_SCHEMA[self.table].source_system.lower()}"

    @property
    def source_key(self) -> tuple[str, str, str]:
        return self.source_system, self.table, self.external_id


@dataclass
class ImportLog:
    tables: dict[str, TableImportCounts] = field(default_factory=dict)
    errors: list[ImportIssue] = field(default_factory=list)
    issue_count: int = 0
    file_errors: int = 0
    status_code: int = 200

    def counts(self, table: str) -> TableImportCounts:
        return self.tables.setdefault(table, TableImportCounts())

    @property
    def received(self) -> int:
        return sum(counts.received for counts in self.tables.values())

    def issue(
        self,
        file: str,
        table: str | None,
        row: int | None,
        code: str,
        message: str,
        field_name: str | None = None,
        status: int = 422,
    ) -> None:
        if table is None:
            self.file_errors += 1
        else:
            self.counts(table).invalid += 1
        priority = {200: 0, 422: 1, 409: 2, 413: 3}
        if priority[status] > priority[self.status_code]:
            self.status_code = status
        self.issue_count += 1
        if len(self.errors) < MAX_ISSUES:
            self.errors.append(
                ImportIssue(
                    file=file[:150],
                    table=table,
                    row=row,
                    field=field_name,
                    code=code,
                    message=message,
                )
            )

    def record_issue(
        self,
        record: ParsedRecord,
        code: str,
        message: str,
        field_name: str | None = None,
        status: int = 422,
    ) -> None:
        self.issue(record.file, record.table, record.row, code, message, field_name, status)

    def response(self) -> ImportResponse:
        rejected = self.status_code != 200
        if rejected:
            for counts in self.tables.values():
                counts.inserted = 0
        return ImportResponse(
            status="rejected" if rejected else "imported",
            received=self.received,
            inserted=sum(counts.inserted for counts in self.tables.values()),
            duplicates=sum(counts.duplicates for counts in self.tables.values()),
            invalid=self.file_errors + sum(counts.invalid for counts in self.tables.values()),
            tables=self.tables,
            errors=self.errors,
            errors_truncated=self.issue_count > len(self.errors),
        )


def unique_json_object(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("JSON object contains a duplicate field")
        result[key] = value
    return result


def reject_json_constant(_value: str) -> None:
    raise ValueError("Non-finite JSON numbers are not allowed")


def raw_rows(content: bytes, extension: str, table: str):
    text = content.decode("utf-8-sig")
    if extension == "json":
        rows = json.loads(
            text,
            object_pairs_hook=unique_json_object,
            parse_constant=reject_json_constant,
        )
        if not isinstance(rows, list):
            raise ValueError("JSON must contain an array of record objects")
        yield from enumerate(rows, 1)
        return

    reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)
    fields = reader.fieldnames or []
    schema = INPUT_SCHEMAS[table].model_fields
    required = {name for name, model_field in schema.items() if model_field.is_required()}
    if len(fields) != len(set(fields)):
        raise ValueError("CSV contains duplicate column names")
    if not required.issubset(fields) or set(fields) - set(schema):
        raise ValueError("CSV header must contain required columns and only supported columns")
    yield from enumerate(reader, 2)


def parse_files(
    files: list[ImportFile],
    settings: Settings,
    log: ImportLog,
) -> dict[str, list[ParsedRecord]]:
    parsed: dict[str, list[ParsedRecord]] = {table: [] for table in INPUT_SCHEMAS}
    seen: dict[tuple[str, str, str], ParsedRecord] = {}
    if not files or len(files) > MAX_FILES:
        log.issue("upload", None, None, "file_count", f"Provide between 1 and {MAX_FILES} files")
        return parsed
    if sum(len(file.content) for file in files) > settings.import_max_request_bytes:
        log.issue(
            "upload",
            None,
            None,
            "request_too_large",
            "Combined file size exceeds limit",
            status=413,
        )
        return parsed
    for file in files:
        filename = file.name
        match = re.fullmatch(r"([a-z_]+)\.(csv|json)", filename)
        if match is None or match[1] not in INPUT_SCHEMAS:
            log.issue(
                filename,
                None,
                None,
                "unsupported_file",
                "Use a supported observation table name ending in .csv or .json",
            )
            continue
        table, extension = match.groups()
        if len(file.content) > settings.import_max_file_bytes:
            log.issue(
                filename,
                table,
                None,
                "file_too_large",
                "File exceeds configured byte limit",
                status=413,
            )
            continue
        row_found = False
        try:
            for number, raw in raw_rows(file.content, extension, table):
                row_found = True
                counts = log.counts(table)
                counts.received += 1
                if log.received > settings.import_max_rows:
                    log.issue(
                        filename,
                        table,
                        number,
                        "too_many_rows",
                        "Import exceeds row limit",
                        status=413,
                    )
                    return parsed
                if not isinstance(raw, dict) or None in raw:
                    log.issue(
                        filename,
                        table,
                        number,
                        "invalid_record",
                        "Expected a record with the declared fields",
                    )
                    continue
                try:
                    model = INPUT_SCHEMAS[table].model_validate(raw)
                except ValidationError as exc:
                    error = exc.errors(include_input=False, include_context=False)[0]
                    name = ".".join(str(part) for part in error["loc"]) or None
                    log.issue(filename, table, number, "invalid_value", error["msg"], name)
                    continue
                canonical = json.dumps(
                    model.model_dump(mode="json"),
                    sort_keys=True,
                    separators=(",", ":"),
                    allow_nan=False,
                )
                external_id = getattr(model, OBSERVATION_SCHEMA[table].primary_key)
                record = ParsedRecord(
                    table,
                    filename,
                    number,
                    raw,
                    model,
                    external_id,
                    hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
                )
                previous = seen.get(record.source_key)
                if previous is not None:
                    if previous.canonical_hash == record.canonical_hash:
                        counts.duplicates += 1
                    else:
                        log.record_issue(
                            record,
                            "duplicate_conflict",
                            "Repeated identifier has different normalized values",
                            OBSERVATION_SCHEMA[table].primary_key,
                            status=409,
                        )
                    continue
                seen[record.source_key] = record
                parsed[table].append(record)
        except (UnicodeDecodeError, csv.Error, ValueError, RecursionError) as exc:
            message = (
                str(exc)
                if isinstance(exc, ValueError)
                and not isinstance(
                    exc,
                    (json.JSONDecodeError, UnicodeDecodeError),
                )
                else "Malformed or unsupported file content"
            )
            log.issue(filename, table, None, "invalid_file", message[:200])
            continue
        if not row_found:
            log.issue(filename, table, None, "empty_file", "File contains no records")
    return parsed
