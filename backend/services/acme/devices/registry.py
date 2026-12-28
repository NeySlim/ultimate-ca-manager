"""The authorized list: what an entry may hold, however it is written (form, API, CSV)."""
import csv
import io
import json
import unicodedata
from typing import List, NamedTuple

from models import Certificate, db
from models.acme_device import AcmeDevice
from services.acme.devices.identifier import MAX_BYTES
from utils.cert_status import current_condition
from utils.datetime_utils import utc_now
from utils.san_parse import normalize_dns_san, validate_email_san

MAX_NAME_BYTES = 64  # ub-common-name, which x509.NameAttribute counts in UTF-8 octets
MAX_SANS = 20
MAX_CSV_BYTES = 1024 * 1024
MAX_CSV_ROWS = 5000
_MAX_SAN_TEXT = 253


class InvalidEntry(ValueError):
    """A value of an entry is refused; *field* names it."""

    def __init__(self, field, message):
        super().__init__(message)
        self.field = field


def _has_control(text: str) -> bool:
    """Control, format (zero-width, bidirectional marks), surrogate and unassigned characters."""
    return any(unicodedata.category(c).startswith('C') for c in text)


def clean_identifier(value) -> str:
    """The identifier as the device attests it: its case is kept, only what surrounds it goes."""
    if not isinstance(value, str):
        raise InvalidEntry('identifier', 'The identifier must be a string')
    text = value.strip().strip('\ufeff').strip()
    if not text:
        raise InvalidEntry('identifier', 'The identifier (serial number or UDID) is required')
    if '/' in text or _has_control(text):
        raise InvalidEntry('identifier', 'The identifier holds a slash or a control character')
    if len(text.encode('utf-8')) > MAX_BYTES:
        raise InvalidEntry('identifier', f'The identifier is at most {MAX_BYTES} bytes')
    return text


def clean_name(value) -> str:
    if not isinstance(value, str):
        raise InvalidEntry('name', 'The name must be a string')
    text = value.strip().strip('\ufeff').strip()
    if not text:
        raise InvalidEntry('name', 'The name is required: it is the common name of the certificates')
    if _has_control(text):  # a lone surrogate too, which is no UTF-8
        raise InvalidEntry('name', 'The name holds a control character')
    if len(text.encode('utf-8')) > MAX_NAME_BYTES:
        raise InvalidEntry('name', f'The name is at most {MAX_NAME_BYTES} bytes in UTF-8: an accented letter '
                                   'takes two, other scripts up to four')
    return text


def _clean_list(field, value, clean) -> List[str]:
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise InvalidEntry(field, f'{field} must be a list of strings')
    found = list(dict.fromkeys(clean(v.strip()) for v in value if v.strip()))
    if len(found) > MAX_SANS:
        raise InvalidEntry(field, f'{field} holds at most {MAX_SANS} names')
    return found


def _dns(value) -> str:
    name, error = normalize_dns_san(value)
    if error:
        raise InvalidEntry('san_dns', error)
    return name.lower()


def _email(value) -> str:
    error = None if len(value) <= _MAX_SAN_TEXT else 'Invalid email address: too long'
    error = error or validate_email_san(value) or (None if value.isascii() else 'The e-mail address must be ASCII')
    if error:
        raise InvalidEntry('san_email', error)
    return value


def clean_sans(data: dict) -> dict:
    """The ``san_dns`` and ``san_email`` of *data* that are given, checked, as the columns hold them."""
    found = {}
    if 'san_dns' in data:
        found['san_dns'] = json.dumps(_clean_list('san_dns', data['san_dns'], _dns))
    if 'san_email' in data:
        found['san_email'] = json.dumps(_clean_list('san_email', data['san_email'], _email))
    return found


class ImportResult(NamedTuple):
    devices: list
    skipped: int
    errors: list


def parse_csv(raw: bytes, created_by=None) -> ImportResult:
    """New entries of a CSV (header ``identifier,name[,san_email,san_dns]``, names separated by
    spaces); an identifier already listed, or a refused row, is skipped and reported by its line."""
    if len(raw) > MAX_CSV_BYTES:
        raise InvalidEntry('file', f'The file is at most {MAX_CSV_BYTES // 1024} KB')
    try:
        text = raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        raise InvalidEntry('file', 'The file must be UTF-8 encoded') from None
    header = text.split('\n', 1)[0]
    reader = csv.reader(io.StringIO(text, newline=''), delimiter=';' if ';' in header and ',' not in header else ',')
    try:
        columns = [c.strip().lower() for c in next(reader, [])]
        if 'identifier' not in columns or 'name' not in columns:
            raise InvalidEntry('file', 'The first line must name the columns identifier and name')
        listed = {i for (i,) in db.session.query(AcmeDevice.identifier)}
        devices, errors, skipped, rows = [], [], 0, 0
        for cells in reader:
            if not any(c.strip() for c in cells):
                continue
            rows += 1
            if rows > MAX_CSV_ROWS:
                raise InvalidEntry('file', f'The file holds at most {MAX_CSV_ROWS} devices')
            row = dict(zip(columns, cells))
            try:
                identifier = clean_identifier(row.get('identifier', ''))
                if identifier in listed:
                    raise InvalidEntry('identifier', 'This device is already on the list')
                sans = clean_sans({c: row[c].split() for c in ('san_dns', 'san_email') if row.get(c)})
                devices.append(AcmeDevice(identifier=identifier, name=clean_name(row.get('name', '')),
                                          enabled=True, created_by=created_by, **sans))
                listed.add(identifier)
            except InvalidEntry as exc:
                skipped += 1
                errors.append({'line': reader.line_num, 'error': str(exc)})
    except csv.Error as exc:
        raise InvalidEntry('file', f'The file is not a readable CSV: {exc}') from None
    return ImportResult(devices, skipped, errors)


def hold(device_id: int) -> bool:
    """Take the entry for the caller's transaction before its certificates are read: a signature under
    way ends first, a later one waits, then finds no entry. An UPDATE, as SQLite has no FOR UPDATE."""
    return AcmeDevice.query.filter_by(id=device_id).update(
        {'updated_at': AcmeDevice.updated_at}, synchronize_session=False) == 1


def valid_certificates(device: AcmeDevice) -> list:
    """The certificates issued to *device* that are neither expired nor revoked, newest first."""
    from services.cert.issued_lookup import row_revoked
    rows = Certificate.query.filter(
        Certificate.subject_holder == device.subject_holder, Certificate.crt.isnot(None),
        Certificate.revoked.isnot(True), Certificate.valid_to > utc_now(),
    ).order_by(Certificate.id.desc()).all()
    return [row for row in rows if not row_revoked(row)]


def last_certificates(devices) -> dict:
    """``{device id: id of its latest certificate}``, in one query."""
    by_holder = {d.subject_holder: d.id for d in devices}
    if not by_holder:
        return {}
    rows = db.session.query(Certificate.subject_holder, db.func.max(Certificate.id)).filter(
        Certificate.subject_holder.in_(list(by_holder)), Certificate.crt.isnot(None), current_condition(),
    ).group_by(Certificate.subject_holder)
    return {by_holder[holder]: cert_id for holder, cert_id in rows}
