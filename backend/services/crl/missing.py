"""The revocations a CRL lacks, named for the operator, and the list to take to the offline machine."""
import csv
import hashlib
import io
from typing import List, Optional

from models import CA, Certificate, db
from services.crl.content import KnownRevocation, lists_final, unlisted_revocations
from utils.datetime_utils import utc_isoformat

SHOWN = 100
_NAMED = 5
_UNNAMED = {'unknown': 'certificate not held in UCM', 'ca': 'CA'}


def fingerprint_of(missing: List[KnownRevocation]) -> str:
    """Names exactly this set of revocations: a confirmation holds for the ones that were shown."""
    serials = ','.join(str(serial) for serial in sorted(known.serial for known in missing))
    return hashlib.sha256(serials.encode()).hexdigest()[:32]


def describe(ca: CA, missing: List[KnownRevocation]) -> List[dict]:
    """Each revocation with what UCM holds under its serial: a CA, a cross-certificate, a certificate
    or nothing (its expiry is then not known). Named only to a caller who may read it."""
    from flask import has_request_context
    from auth.ca_scope import covers, read_scope_of
    from models.ca_cross_certificate import CACrossCertificate
    from services.ca.parent_confirmation import readable
    from utils.cert_issuer import same_key_refids
    from utils.serial_format import canonical_serial, serial_to_hex
    if not missing:
        return []
    refids = same_key_refids(ca)
    shows = not has_request_context() or covers(read_scope_of('read:certificates'), ca.id)
    holders = {}
    columns = [canonical_serial(known.serial) for known in missing]
    for start in range(0, len(columns), 500):
        for row in db.session.query(Certificate.id, Certificate.serial_number, Certificate.subject_cn,
                                    Certificate.descr).filter(
                Certificate.caref.in_(refids), Certificate.serial_number.in_(columns[start:start + 500])):
            holder = (row.id, row.subject_cn or row.descr) if shows else (None, None)
            holders.setdefault(row.serial_number, ('certificate', *holder))
    for row in CACrossCertificate.query.filter(CACrossCertificate.issuer_caref.in_(refids)):
        holder = (row.ca_id, row.subject) if row.ca is None or readable(row.ca) else (None, None)
        holders[canonical_serial(row.serial_number)] = ('cross_certificate', *holder)
    from services.crl.external import _managed_children
    for child, _ in _managed_children(ca):
        shown = (child.id, child.descr) if readable(child) else (None, None)
        holders[canonical_serial(child.certificate_serial)] = ('ca', *shown)
    out = []
    for known, column in zip(missing, columns):
        kind, holder_id, name = holders.get(column, ('unknown', None, None))
        out.append({
            'kind': kind, 'id': holder_id, 'name': name, 'serial_number': serial_to_hex(known.serial),
            'revoked_at': utc_isoformat(known.revoked_at), 'reason': known.reason or 'unspecified',
            'invalidity_at': utc_isoformat(known.invalidity_at),
            'expires_at': utc_isoformat(known.valid_to) if known.expiry_known else None,
            'expiry_known': known.expiry_known})
    return out


def _sentence(items, count) -> str:
    named = '; '.join(f"{item['name'] or _UNNAMED.get(item['kind'], 'certificate')} (serial {item['serial_number']}, "
                      f"revoked {(item['revoked_at'] or 'at an unknown date')[:10]})" for item in items[:_NAMED])
    return named + (f' and {count - _NAMED} more' if count > _NAMED else '')


def missing_report(ca: CA, entries: dict, previous: Optional[dict] = None) -> dict:
    """What a CRL holding *entries* would drop: the known final revocations of unexpired certificates, and
    of certificates UCM does not hold only those the CRL served until now (*previous*) still lists."""
    missing = [known for known in unlisted_revocations(ca, entries)
               if known.expiry_known or lists_final(previous or {}, known.serial)]
    items = describe(ca, missing[:SHOWN])
    named = _sentence(items, len(missing))
    return {
        'count': len(missing), 'items': items, 'fingerprint': fingerprint_of(missing) if missing else None,
        'named': named,
        'message': (f'This CRL does not list {len(missing)} revocation(s) known for CA "{ca.descr}": {named}. '
                    'Clients would accept these certificates again. Nothing was installed.') if missing else ''}


CSV_FIELDS = ('serial_number', 'revoked_at', 'reason', 'invalidity_at', 'expires_at', 'kind', 'name')


def as_csv(items: List[dict]) -> str:
    """The list as CSV, serials in hexadecimal."""
    from utils.csv_cells import csv_row
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(CSV_FIELDS)
    for item in items:
        writer.writerow(csv_row(item[field] for field in CSV_FIELDS))
    return out.getvalue()
