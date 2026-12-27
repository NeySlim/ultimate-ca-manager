"""Stored validity dates put back to those of the certificate they were read from.

Until 2.254.10 a PostgreSQL session outside UTC shifted, by its offset, the dates bound with one
(utils/pg_dates.py). The zone may have changed since, so nothing but the certificate tells a
shifted row from a right one: every row is compared, and only the ones that differ are written.
Works on any SQLAlchemy connection, and never reads a date column as a Python date.
"""
import base64
import logging
import re
import struct
import time
from calendar import timegm
from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy import DateTime, Integer, bindparam, inspect, text

from utils.datetime_utils import to_naive_utc

logger = logging.getLogger(__name__)

BATCH = 2000
# Characters of the stored certificate that hold its validity, unless its issuer name is very long
_HEAD = 1600
_LAST = '9999-12-31 23:59:59'
# A zone is 14 hours at most from UTC, in seconds
_WIDEST = 14 * 3600
_ARMOUR = re.compile(rb'-----BEGIN (?:X\.?509 |TRUSTED )?CERTIFICATE-----([^-]*)')


@dataclass(frozen=True)
class Dates:
    table: str
    start: str
    end: str
    certificate: str
    ssh: bool = False


CHECKED = (
    Dates('certificate_authorities', 'valid_from', 'valid_to', 'crt'),
    Dates('certificates', 'valid_from', 'valid_to', 'crt'),
    Dates('ca_cross_certificates', 'valid_from', 'valid_to', 'crt'),
    Dates('auth_certificates', 'valid_from', 'valid_until', 'cert_pem'),
    Dates('trusted_certificates', 'not_before', 'not_after', 'certificate_pem'),
    Dates('discovered_certificates', 'not_before', 'not_after', 'pem_certificate'),
    # A revoked SSH certificate leaves the KRL with its row, which can be deleted once it has expired
    Dates('ssh_certificates', 'valid_from', 'valid_to', 'certificate', ssh=True),
)


@dataclass
class Outcome:
    checked: int = 0
    corrected: dict = field(default_factory=dict)   # table: rows written
    unread: dict = field(default_factory=dict)      # table: ids whose certificate cannot be read, left alone
    prolonged: int = 0                              # revocation records no certificate dates, kept longer
    out_of_range: int = 0                           # dates past year 9999 brought back before the comparison

    def __bool__(self):
        return bool(self.corrected or self.out_of_range or self.prolonged)

    @property
    def unreadable(self):
        return sum(map(len, self.unread.values()))

    def describe(self):
        written = ', '.join(f'{table} {rows}' for table, rows in sorted(self.corrected.items()))
        return (f'{self.checked} certificate(s) compared with their stored dates, '
                + (f'corrected: {written}' if written else 'none to correct')
                + (f'; {self.out_of_range} date(s) past year 9999 brought back' if self.out_of_range else '')
                + (f'; {self.prolonged} revocation record(s) without a certificate kept 12 hours longer'
                   if self.prolonged else '')
                + (f'; {self.unreadable} unreadable certificate(s) left as they are' if self.unreadable else ''))

    def add(self, table, rows):
        if rows:
            self.corrected[table] = self.corrected.get(table, 0) + rows


def _der_time(stamp):
    """The DER of a YYYYMMDDHHMMSS instant as RFC 5280 s4.1.2.5 encodes it in a Validity."""
    if '1950' <= stamp[:4] < '2050':
        return b'\x17\x0d' + stamp[2:].encode() + b'Z'
    return b'\x18\x0f' + stamp.encode() + b'Z'


def _head_der(head):
    """The first bytes of the DER in the first characters of a stored certificate; b'' when unclear."""
    try:
        raw = bytes(head) if isinstance(head, (bytes, memoryview)) else head.encode()
        if b'-----' not in raw:
            raw = base64.b64decode(raw[:len(raw) // 4 * 4])
        body = _ARMOUR.search(raw).group(1).translate(None, b'\r\n \t')
        return base64.b64decode(body[:len(body) // 4 * 4])
    except Exception:  # noqa: BLE001 - the whole certificate is parsed instead
        return b''


def _ssh_validity(start, end):
    """The validity of an OpenSSH certificate as it encodes it: two uint64 in a row, seconds of the epoch."""
    try:
        return struct.pack('>QQ', *(timegm(time.strptime(at[:14], '%Y%m%d%H%M%S')) for at in (start, end)))
    except (ValueError, struct.error):  # before 1970: the whole certificate is parsed instead
        return None


def _head_ssh(head):
    try:
        body = head.split()[1]
        return base64.b64decode(body[:len(body) // 4 * 4])
    except Exception:  # noqa: BLE001 - the whole certificate is parsed instead
        return b''


def _ssh_dates(text_):
    """The validity of a stored OpenSSH certificate, None when it cannot be read or has no end."""
    from cryptography.hazmat.primitives.serialization import ssh
    try:
        cert = ssh.load_ssh_public_identity(text_.strip().encode())
        return tuple(datetime.fromtimestamp(at, tz=timezone.utc).replace(tzinfo=None)
                     for at in (cert.valid_after, cert.valid_before))
    except Exception:  # noqa: BLE001
        return None


def _certificate_dates(blob):
    """(notBefore, notAfter) of a stored certificate as naive UTC, None when it cannot be read."""
    from cryptography import x509
    try:
        raw = bytes(blob) if isinstance(blob, (bytes, memoryview)) else blob.encode()
        if b'-----' not in raw:
            raw = base64.b64decode(raw)
        # As the product reads it: RFC 1421 headers and the X509 CERTIFICATE label included
        cert = x509.load_pem_x509_certificate(raw)
        return to_naive_utc(cert.not_valid_before_utc), to_naive_utc(cert.not_valid_after_utc)
    except Exception:  # noqa: BLE001
        return None


def _stamp(postgres, column):
    # The era keeps a date before year 1 apart; SQLite has none
    return f"to_char({column}, 'YYYYMMDDHH24MISSBC')" if postgres else f"strftime('%Y%m%d%H%M%S', {column})"


def _bring_into_range(conn, present):
    """PostgreSQL alone stores the dates past year 9999 a shift made; Python can read none of them."""
    count = 0
    columns = [(d.table, c) for d in CHECKED for c in (d.start, d.end)] + [('revoked_serials', 'valid_to')]
    for table, column in columns:
        if column in present.get(table, ()):
            count += conn.execute(text(
                f"UPDATE {table} SET {column} = TIMESTAMP '{_LAST}' WHERE {column} >= TIMESTAMP '10000-01-01'")).rowcount
            count += conn.execute(text(
                f"UPDATE {table} SET {column} = TIMESTAMP '0001-01-01' WHERE {column} < TIMESTAMP '0001-01-01'")).rowcount
    return count


def _differing(rows, postgres, ssh=False):
    """{id: (stored notBefore, stored notAfter)} of the rows the head of their certificate does not confirm."""
    out = {}
    for row_id, start, end, head in rows:
        if start and end:
            validity = _ssh_validity(start, end) if ssh else _der_time(start[:14]) + _der_time(end[:14])
            if (not postgres or start.endswith('AD') and end.endswith('AD')) and validity and validity in (
                    _head_ssh(head) if ssh else _head_der(head)):
                continue
        out[row_id] = (start, end)
    return out


def _write_dates(conn, dates, postgres, wrong):
    """How many rows were written. The dates as they were read are part of the condition: a row renewed
    meanwhile keeps its own."""
    sets = ', '.join(f'{c} = CASE WHEN {c} IS NULL THEN NULL ELSE {{{name}}} END'
                     for c, name in ((dates.start, 'start'), (dates.end, 'end')))
    where = (f"id = {{id}} AND COALESCE({_stamp(postgres, dates.start)}, '') = {{was_start}} "
             f"AND COALESCE({_stamp(postgres, dates.end)}, '') = {{was_end}}")
    names = ('id', 'start', 'end', 'was_start', 'was_end')
    if not postgres:
        return conn.execute(
            text(f'UPDATE {dates.table} SET {sets} WHERE {where}'.format(**{n: f':{n}' for n in names})
                 ).bindparams(bindparam('start', type_=DateTime), bindparam('end', type_=DateTime)), wrong).rowcount
    # One statement a page rather than one a row
    kinds = dict(zip(names, ('bigint[]', 'timestamp[]', 'timestamp[]', 'text[]', 'text[]')))
    arrays = ', '.join(f'CAST(:{n} AS {kinds[n]})' for n in names)
    return conn.execute(
        text(f'UPDATE {dates.table} SET {sets} FROM unnest({arrays}) AS v (v_id, v_start, v_end, v_was_start, '
             f'v_was_end) WHERE {where}'.format(**{n: f'v.v_{n}' for n in names})),
        {n: [row[n] for row in wrong] for n in names}).rowcount


def _check_table(conn, dates, postgres, outcome):
    start, end = _stamp(postgres, dates.start), _stamp(postgres, dates.end)
    # An unknown date stays unknown: only a stored one can be shifted
    page = text(f'SELECT id, {start}, {end}, substr({dates.certificate}, 1, {_HEAD}) FROM {dates.table} '
                f'WHERE id > :after AND {dates.certificate} IS NOT NULL '
                f'AND ({dates.start} IS NOT NULL OR {dates.end} IS NOT NULL) ORDER BY id LIMIT {BATCH}')
    whole = text(f'SELECT id, {dates.certificate} FROM {dates.table} WHERE id IN :ids').bindparams(
        bindparam('ids', expanding=True))
    after = 0
    while rows := conn.execute(page, {'after': after}).fetchall():
        after = rows[-1][0]
        outcome.checked += len(rows)
        differing = _differing(rows, postgres, dates.ssh)
        wrong = []
        if differing:
            for row_id, blob in conn.execute(whole, {'ids': list(differing)}).fetchall():
                was_start, was_end = differing[row_id]
                true = _ssh_dates(blob) if dates.ssh else _certificate_dates(blob)
                if true is None:
                    if blob:
                        outcome.unread.setdefault(dates.table, []).append(row_id)
                    continue
                expected = [d.strftime('%Y%m%d%H%M%S').zfill(14) + ('AD' if postgres else '') for d in true]
                if all(was in (None, now) for was, now in zip((was_start, was_end), expected)):
                    continue
                wrong.append({'id': row_id, 'start': true[0], 'end': true[1],
                              'was_start': was_start or '', 'was_end': was_end or ''})
        if wrong:
            outcome.add(dates.table, _write_dates(conn, dates, postgres, wrong))


# Where the certificate of a revocation record may be, and the column of its issuer
_HOLDERS = (('certificates', 'caref'), ('certificate_authorities', 'caref'), ('ca_cross_certificates', 'issuer_caref'))


def _held_records(conn, tables):
    """``(record, table, row)`` for each revocation record and the row that holds its certificate, their
    serials read as numbers: one is stored in decimal or in hexadecimal."""
    from utils.serial_format import serial_to_int, unambiguous_serial_spellings

    def number(serial):
        read = serial_to_int(serial)
        return serial if read is None else read
    records = conn.execute(text('SELECT id, caref, serial_number, valid_to FROM revoked_serials').columns(
        id=Integer, valid_to=DateTime)).fetchall()
    for start in range(0, len(records), 500):
        batch = {}
        for r in records[start:start + 500]:
            batch.setdefault((r.caref, number(r.serial_number)), []).append(r)
        spellings = sorted({s for _, serial in batch for s in (
            unambiguous_serial_spellings(serial) if isinstance(serial, int) else [serial])})
        for table, issuer in _HOLDERS:
            if table not in tables:
                continue
            for row in conn.execute(text(
                f"SELECT id, {issuer} AS issuer, serial_number, valid_to, COALESCE(crt, '') <> '' AS certified "
                f'FROM {table} WHERE serial_number IN :spellings').bindparams(
                    bindparam('spellings', expanding=True)).columns(id=Integer, valid_to=DateTime),
                    {'spellings': spellings}):
                for record in batch.get((row.issuer, number(row.serial_number)), ()):
                    yield record, table, row


def _revocation_records(conn, tables):
    """The CRL keeps a revocation record until the date copied from its certificate (RFC 5280 s3.3),
    that of a CA or a cross-certificate included."""
    shifted = {record.id: row.valid_to for record, _, row in _held_records(conn, tables)
               if record.valid_to and row.valid_to and record.valid_to != row.valid_to
               and abs((record.valid_to - row.valid_to).total_seconds()) <= _WIDEST}
    if not shifted:
        return 0
    return conn.execute(text('UPDATE revoked_serials SET valid_to = :at WHERE id = :id').bindparams(
        bindparam('at', type_=DateTime)), [{'id': row_id, 'at': held} for row_id, held in shifted.items()]).rowcount


def _prolong_unverified_records(conn, tables, unread):
    """PostgreSQL, once: a record whose certificate is gone may end hours early, shifted west of UTC. It is
    kept 12 hours longer: an entry that outlives its certificate harms nothing (RFC 5280 s3.3). *unread*:
    ``{table: ids}`` of the certificates that do not read."""
    broken = {table: set(ids) for table, ids in unread.items()}
    verified = {record.id for record, table, row in _held_records(conn, tables)
                if row.certified and row.id not in broken.get(table, ())}
    return conn.execute(text(
        f"UPDATE revoked_serials SET valid_to = LEAST(valid_to + INTERVAL '12 hours', TIMESTAMP '{_LAST}') "
        f"WHERE valid_to < TIMESTAMP '{_LAST}' AND id <> ALL(CAST(:verified AS bigint[]))"),
        {'verified': sorted(verified)}).rowcount


def correct(conn):
    """Compare every stored validity with its certificate and write the rows that differ. Idempotent."""
    inspector, postgres, outcome = inspect(conn), conn.dialect.name == 'postgresql', Outcome()
    tables = set(inspector.get_table_names())
    present = {name: {c['name'] for c in inspector.get_columns(name)}
               for name in tables & {*(d.table for d in CHECKED), 'revoked_serials'}}
    if postgres:
        outcome.out_of_range = _bring_into_range(conn, present)
    for dates in CHECKED:
        if {dates.start, dates.end, dates.certificate} <= present.get(dates.table, set()):
            _check_table(conn, dates, postgres, outcome)
    if {'revoked_serials', 'certificates'} <= tables:
        outcome.add('revoked_serials', _revocation_records(conn, tables))
    return outcome


# Set once this database was gone through: it describes the database, no backup carries it
DONE_KEY = 'certificate_dates_corrected'


def correct_once(engine):
    """At start, before anything reads a date: the comparison, once per PostgreSQL database.
    SQLite never shifted one. The setting is committed with the rows: a cut start begins again."""
    if engine.dialect.name != 'postgresql':
        return None
    with engine.begin() as conn:
        if conn.execute(text('SELECT 1 FROM system_config WHERE key = :k'), {'k': DONE_KEY}).first():
            return None
        started = time.monotonic()
        outcome = correct(conn)
        outcome.prolonged = _prolong_unverified_records(conn, set(inspect(conn).get_table_names()), outcome.unread)
        conn.execute(text('INSERT INTO system_config (key, value, encrypted, updated_at) '
                          "VALUES (:k, 'true', false, LOCALTIMESTAMP) ON CONFLICT (key) DO NOTHING"), {'k': DONE_KEY})
    logger.info('Stored dates: %s (%.1f s)', outcome.describe(), time.monotonic() - started)
    return outcome
