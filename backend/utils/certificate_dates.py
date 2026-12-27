"""Stored validity dates put back to those of the certificate they were read from.

Until 3.12 a PostgreSQL session outside UTC shifted, by its offset, the dates bound with one
(utils/pg_dates.py). The zone may have changed since, so nothing but the certificate tells a
shifted row from a right one: every row is compared, and only the ones that differ are written.
Works on any SQLAlchemy connection, and never reads a date column as a Python date.
"""
import base64
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import DateTime, Integer, String, bindparam, inspect, text

from utils.datetime_utils import to_naive_utc
from utils.serial_format import canonical_serial, serial_variants

logger = logging.getLogger(__name__)

BATCH = 2000
# Characters of the stored certificate that hold its validity, unless its issuer name is very long
_HEAD = 1600
_LAST = '9999-12-31 23:59:59'
# A zone is a whole number of quarters of an hour, 14 hours at most from UTC
_QUARTER, _WIDEST = 900, 14 * 3600
_ARMOUR = re.compile(rb'-----BEGIN (?:X\.?509 |TRUSTED )?CERTIFICATE-----([^-]*)')


@dataclass(frozen=True)
class Dates:
    table: str
    start: str
    end: str
    certificate: str


CHECKED = (
    Dates('certificate_authorities', 'valid_from', 'valid_to', 'crt'),
    Dates('certificates', 'valid_from', 'valid_to', 'crt'),
    Dates('ca_cross_certificates', 'valid_from', 'valid_to', 'crt'),
    Dates('auth_certificates', 'valid_from', 'valid_until', 'cert_pem'),
    Dates('trusted_certificates', 'not_before', 'not_after', 'certificate_pem'),
    Dates('discovered_certificates', 'not_before', 'not_after', 'pem_certificate'),
)


@dataclass
class Outcome:
    checked: int = 0
    corrected: dict = field(default_factory=dict)   # table: rows written
    unreadable: int = 0                             # rows whose certificate cannot be read, left alone
    out_of_range: int = 0                           # dates past year 9999 brought back before the comparison

    def __bool__(self):
        return bool(self.corrected or self.out_of_range)

    def describe(self):
        written = ', '.join(f'{table} {rows}' for table, rows in sorted(self.corrected.items()))
        return (f'{self.checked} certificate(s) compared with their stored dates, '
                + (f'corrected: {written}' if written else 'none to correct')
                + (f'; {self.out_of_range} date(s) past year 9999 brought back' if self.out_of_range else '')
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


def _certificate_dates(blob):
    """(notBefore, notAfter) of a stored certificate as naive UTC, None when it cannot be read."""
    from cryptography import x509
    from utils.trust_pem import _relabelled
    try:
        raw = bytes(blob) if isinstance(blob, (bytes, memoryview)) else blob.encode()
        if b'-----' not in raw:
            raw = base64.b64decode(raw)
        cert = x509.load_pem_x509_certificate(_relabelled(raw))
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


def _differing(rows, postgres):
    """{id: (stored notBefore, stored notAfter)} of the rows the head of their certificate does not confirm."""
    out = {}
    for row_id, start, end, head in rows:
        if start and end:
            validity = _der_time(start[:14]) + _der_time(end[:14])
            if (not postgres or start.endswith('AD') and end.endswith('AD')) and validity in _head_der(head):
                continue
        out[row_id] = (start, end)
    return out


def _write_dates(conn, dates, postgres, wrong):
    """The dates as they were read are part of the condition: a row renewed meanwhile keeps its own."""
    sets = ', '.join(f'{c} = CASE WHEN {c} IS NULL THEN NULL ELSE {{{name}}} END'
                     for c, name in ((dates.start, 'start'), (dates.end, 'end')))
    where = (f"id = {{id}} AND COALESCE({_stamp(postgres, dates.start)}, '') = {{was_start}} "
             f"AND COALESCE({_stamp(postgres, dates.end)}, '') = {{was_end}}")
    names = ('id', 'start', 'end', 'was_start', 'was_end')
    if not postgres:
        conn.execute(text(f'UPDATE {dates.table} SET {sets} WHERE {where}'.format(**{n: f':{n}' for n in names})
                          ).bindparams(bindparam('start', type_=DateTime), bindparam('end', type_=DateTime)), wrong)
        return
    # One statement a page rather than one a row
    kinds = dict(zip(names, ('bigint[]', 'timestamp[]', 'timestamp[]', 'text[]', 'text[]')))
    arrays = ', '.join(f'CAST(:{n} AS {kinds[n]})' for n in names)
    conn.execute(text(f'UPDATE {dates.table} SET {sets} FROM unnest({arrays}) AS v (v_id, v_start, v_end, v_was_start, '
                      f'v_was_end) WHERE {where}'.format(**{n: f'v.v_{n}' for n in names})),
                 {n: [row[n] for row in wrong] for n in names})


def _check_table(conn, dates, postgres, outcome, after_batch, on_corrected):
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
        differing = _differing(rows, postgres)
        wrong = []
        if differing:
            for row_id, blob in conn.execute(whole, {'ids': list(differing)}).fetchall():
                was_start, was_end = differing[row_id]
                true = _certificate_dates(blob)
                if true is None:
                    outcome.unreadable += bool(blob)
                    continue
                expected = [d.strftime('%Y%m%d%H%M%S').zfill(14) + ('AD' if postgres else '') for d in true]
                if all(was in (None, now) for was, now in zip((was_start, was_end), expected)):
                    continue
                wrong.append({'id': row_id, 'start': true[0], 'end': true[1],
                              'was_start': was_start or '', 'was_end': was_end or ''})
        if wrong:
            _write_dates(conn, dates, postgres, wrong)
            outcome.add(dates.table, len(wrong))
            on_corrected(dates, wrong)
        after_batch(outcome.checked)


def _zone_shift(seconds):
    """The offset of a zone when *seconds* is one, within a minute, else 0."""
    offset = round(seconds / _QUARTER) * _QUARTER
    return offset if 0 < abs(offset) <= _WIDEST and abs(seconds - offset) <= 60 else 0


# Where the certificate of a revocation record may be, and the column of its issuer
_HOLDERS = (('certificates', 'caref'), ('certificate_authorities', 'caref'), ('ca_cross_certificates', 'issuer_caref'))


def _held_ends(conn, tables, records):
    """``(record, the end stored with its certificate)`` for *records*, their serials read as numbers: a
    cross-certificate may keep its own in hexadecimal, and so may a row of an earlier release."""
    wanted = {}
    for r in records:
        wanted.setdefault((r.caref, canonical_serial(r.serial_number)), []).append(r)
    spelled = sorted({s for _, serial in wanted for s in (
        serial_variants(int(serial)) if serial.isdigit() else {serial})})
    for table, issuer in _HOLDERS:
        if table not in tables:
            continue
        for row in conn.execute(text(
                f'SELECT {issuer} AS issuer, serial_number, valid_to FROM {table} WHERE serial_number IN :spelled'
        ).bindparams(bindparam('spelled', expanding=True)).columns(valid_to=DateTime), {'spelled': spelled}):
            for record in wanted.get((row.issuer, canonical_serial(row.serial_number)), ()):
                yield record, row.valid_to


def _revocation_records(conn, tables):
    """The CRL keeps a revocation record until the date copied from its certificate (RFC 5280 s3.3),
    that of a CA or a cross-certificate included."""
    records = conn.execute(text(
        'SELECT id, caref, serial_number, valid_to FROM revoked_serials '
        'WHERE serial_number IS NOT NULL AND valid_to IS NOT NULL').columns(id=Integer, valid_to=DateTime)).fetchall()
    ends = {}
    for start in range(0, len(records), BATCH):
        for record, held in _held_ends(conn, tables, records[start:start + BATCH]):
            if held:
                ends.setdefault(record, set()).add(held)
    # One that is the end of a certificate of this serial stays, whatever another holds
    shifted = {record.id: held for record, all_held in ends.items() if record.valid_to not in all_held
               for held in sorted(all_held) if abs((record.valid_to - held).total_seconds()) <= _WIDEST}
    _write(conn, 'revoked_serials', 'valid_to', [{'id': row_id, 'at': held} for row_id, held in shifted.items()])
    return len(shifted)


def _scep_rejections(conn):
    """The time of a SCEP refusal, bound with an offset too: put right when the audit entry
    written with it is a whole zone away, left as it is without that proof."""
    from models.audit_log import AuditLog
    refused = text(
        "SELECT id, approved_at FROM scep_requests WHERE status = 'rejected' AND approved_at IS NOT NULL "
        f'AND id > :after ORDER BY id LIMIT {BATCH}').columns(id=Integer, approved_at=DateTime)
    # Page by page and not as a join: on tables without statistics it is planned row against row
    entries = text(
        "SELECT resource_id, timestamp FROM audit_logs WHERE action = 'scep_reject' "
        "AND resource_type = 'scep_request' AND resource_id IN :ids "
        # The predicate of the index on the entries of one resource
        f'AND {AuditLog.RESOURCE_ID_BYTES[conn.dialect.name]} <= {AuditLog.RESOURCE_ID_INDEXED}'
    ).bindparams(bindparam('ids', expanding=True)).columns(resource_id=String, timestamp=DateTime)
    shifted, after = [], 0
    while rows := conn.execute(refused, {'after': after}).fetchall():
        after = rows[-1][0]
        audited = {}
        for resource_id, at in conn.execute(entries, {'ids': [str(row_id) for row_id, _ in rows]}):
            audited.setdefault(resource_id, []).append(at)
        for row_id, decided in rows:
            found = [(decided - at).total_seconds() for at in audited.get(str(row_id), ()) if at]
            zones = {_zone_shift(seconds) for seconds in found} - {0}
            if len(zones) == 1 and not any(abs(seconds) <= 60 for seconds in found):
                shifted.append({'id': row_id, 'at': decided - timedelta(seconds=zones.pop())})
    _write(conn, 'scep_requests', 'approved_at', shifted)
    return len(shifted)


def _write(conn, table, column, rows):
    if rows:
        conn.execute(text(f'UPDATE {table} SET {column} = :at WHERE id = :id').bindparams(
            bindparam('at', type_=DateTime)), rows)


_MARK = 'expiry_alerts.webhooks_mark'  # services.notification.scheduler.EXPIRY_WEBHOOKS_MARK_KEY


class _Unannounced:
    """East of UTC a certificate expired before its stored date: one whose true end the last
    expiry pass has already gone by was never announced. The mark goes back before it."""

    def __init__(self, conn, present):
        value = conn.execute(text('SELECT value FROM system_config WHERE key = :k'), {'k': _MARK}).scalar() \
            if 'system_config' in present else None
        try:
            self.mark = to_naive_utc(datetime.fromisoformat(value)) if value else None
        except ValueError:
            self.mark = None
        self.first = None

    def __call__(self, dates, wrong):
        if self.mark is None or dates.table != 'certificates':
            return
        passed = self.mark.strftime('%Y%m%d%H%M%S')
        # An end further off than any zone is not a shift: it announces nothing
        missed = [w['end'] for w in wrong if w['end'] <= self.mark and w['was_end'][:14] > passed
                  and datetime.strptime(w['was_end'][:14], '%Y%m%d%H%M%S') - w['end'] <= timedelta(seconds=_WIDEST)]
        self.first = min(missed + ([self.first] if self.first else []), default=None)

    def store(self, conn):
        if self.first is not None:
            conn.execute(text('UPDATE system_config SET value = :v WHERE key = :k'),
                         {'v': (self.first - timedelta(seconds=1)).isoformat(), 'k': _MARK})


def correct(conn, after_batch=lambda _checked: None):
    """Compare every stored validity with its certificate and write the rows that differ. Idempotent."""
    inspector, postgres, outcome = inspect(conn), conn.dialect.name == 'postgresql', Outcome()
    tables = set(inspector.get_table_names())
    present = {name: {c['name'] for c in inspector.get_columns(name)}
               for name in tables & {*(d.table for d in CHECKED), 'revoked_serials', 'scep_requests',
                                     'audit_logs', 'system_config'}}
    if postgres:
        outcome.out_of_range = _bring_into_range(conn, present)
    unannounced = _Unannounced(conn, present)
    for dates in CHECKED:
        if {dates.start, dates.end, dates.certificate} <= present.get(dates.table, set()):
            _check_table(conn, dates, postgres, outcome, after_batch, unannounced)
    unannounced.store(conn)
    if {'revoked_serials', 'certificates'} <= tables:
        outcome.add('revoked_serials', _revocation_records(conn, tables))
    if {'scep_requests', 'audit_logs'} <= tables:
        outcome.add('scep_requests', _scep_rejections(conn))
    return outcome


# Set while nodes of a rolling update still run a version that shifts dates (HA)
RECHECK_KEY = 'certificate_dates_recheck'


def _others(conn):
    from migration_runner import nodes_on_another_version
    from utils.ha import ha_enabled
    return ha_enabled() and 'cluster_nodes' in inspect(conn).get_table_names() and nodes_on_another_version(conn)


def expect_recheck(conn):
    """HA rolling update: while a node of another version beats, a second comparison is due once it is gone."""
    if _others(conn):
        conn.execute(text("INSERT INTO system_config (key, value, encrypted, updated_at) VALUES "
                          "(:k, '1', false, CURRENT_TIMESTAMP AT TIME ZONE 'UTC') ON CONFLICT (key) DO NOTHING"),
                     {'k': RECHECK_KEY})


def recheck_after_rolling_update():
    """Scheduler task (HA): the comparison again, once, when no node of another version is left."""
    from models import db
    with db.engine.begin() as conn:
        due = text('SELECT 1 FROM system_config WHERE key = :k')
        if conn.execute(due, {'k': RECHECK_KEY}).first() is None:
            return {'status': 'current'}
        others = _others(conn)
        if others:
            return {'status': 'waiting', 'nodes': others}
        outcome = correct(conn)
        conn.execute(text('DELETE FROM system_config WHERE key = :k'), {'k': RECHECK_KEY})
    logger.info('Stored dates after the rolling update: %s', outcome.describe())
    return {'status': 'done', 'corrected': outcome.corrected}
