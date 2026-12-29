"""The final revocations of unexpired certificates outlive the CA that made them.

A CA deleted leaves them to another record of its name and key, else in ``kept_revocations``; the CA
imported or restored later takes them back in its register before it signs a CRL (RFC 5280 §3.3).
"""
import logging
from datetime import datetime
from typing import List

from sqlalchemy import delete, insert, select, update

from models import CA, RevokedSerial, db
from models.kept_revocation import KeptRevocation
from models.revoked_serial import NO_KNOWN_EXPIRY
from utils.crl_issuer import crl_issuer_key_of_stored
from utils.datetime_utils import utc_now
from utils.serial_format import canonical_serial

logger = logging.getLogger(__name__)

KEPT = KeptRevocation.__table__
RECORDS = RevokedSerial.__table__
COPIED = ('serial_number', 'revoked_at', 'revoke_reason', 'invalidity_at', 'valid_to', 'public_key_sha256',
          'published')
BATCH = 500


def to_keep(ca: CA) -> list:
    """The final revocations deleting *ca* must not lose: its register, the CA certificates and the rows
    without a record, and the external CRL whose entries are not in the register yet."""
    from services.crl.content import KnownRevocation, is_final, known_final_revocations
    from services.crl.external import stored_entries
    from services.crl.register import _facts, _pending_rows, fits_register
    from models.crl import CRLMetadata
    if not ca.crt:
        return []
    known = known_final_revocations(ca, refids=[ca.refid])
    seen = {one.serial for one in known}
    for row_id, _ in _pending_rows([ca.id]):
        for serial, entry in (stored_entries(db.session.get(CRLMetadata, row_id)) or {}).items():
            revoked_at, reason, invalidity_at = _facts(entry)
            if serial > 0 and serial not in seen and is_final(reason) and fits_register(serial):
                seen.add(serial)
                known.append(KnownRevocation(serial, revoked_at, reason, invalidity_at, NO_KNOWN_EXPIRY, ca.refid))
    return known


def keep_revocations(ca: CA, leaving=()) -> int:
    """Before *ca* and its register are deleted, with the CAs of refids *leaving*: its final revocations pass
    to a record of the same name and key that stays, else are kept for its return. Returns how many. No commit."""
    known, issuer_key = to_keep(ca), crl_issuer_key_of_stored(ca.crt)
    if not known or issuer_key is None:
        return 0
    digests = {serial: (digest, published) for serial, digest, published in db.session.query(
        RevokedSerial.serial_number, RevokedSerial.public_key_sha256, RevokedSerial.published)
        .filter(RevokedSerial.caref == ca.refid)}
    now = utc_now()
    db.session.execute(delete(KEPT).where(KEPT.c.valid_to <= now))
    rows = []
    for one in known:
        column = canonical_serial(one.serial)
        digest, published = digests.get(column, (None, None))
        rows.append(dict(
            issuer_key=issuer_key, serial_number=column, revoked_at=one.revoked_at or now,
            revoke_reason=one.reason, invalidity_at=one.invalidity_at, valid_to=one.valid_to or NO_KNOWN_EXPIRY,
            public_key_sha256=digest, published=published, created_at=now))
    connection = db.session.connection()
    for start in range(0, len(rows), BATCH):
        _keep(connection, rows[start:start + BATCH])
    from utils.cert_issuer import same_key_refids
    leaving = {ca.refid, *leaving}
    others = [refid for refid in same_key_refids(ca) if refid not in leaving]
    staying = CA.query.filter(CA.refid.in_(others)).order_by(CA.id).first() if others else None
    if staying is not None:
        take_back(staying, leaving=leaving)
    return len(known)


def _keep(connection, rows) -> None:
    """A serial already kept takes the later deletion's facts, the register's last word. One statement for all
    the rows, never one per batch: compiling its values would hold SQLite's write lock for seconds."""
    if connection.dialect.name == 'postgresql':
        from sqlalchemy.dialects.postgresql import insert as upsert
    else:
        from sqlalchemy.dialects.sqlite import insert as upsert
    statement = upsert(KEPT)
    connection.execute(statement.on_conflict_do_update(
        index_elements=['issuer_key', 'serial_number'],
        set_={name: statement.excluded[name] for name in COPIED if name != 'serial_number'}), rows)


def take_back(ca: CA, connection=None, leaving=()) -> int:
    """The revocations kept for *ca*'s name and key join its register; returns how many. One the register
    holds already keeps the graver reason, the records of the refids *leaving* aside. No commit."""
    from services.cert.issued_lookup import gravest_records_by_serial, record_reason_replaceable
    from utils.cert_issuer import same_key_refids
    connection = connection if connection is not None else db.session.connection()
    if not ca.refid or not ca.crt or connection.execute(select(KEPT.c.id).limit(1)).first() is None:
        return 0
    issuer_key = crl_issuer_key_of_stored(ca.crt)
    # Locked: of two records of the key arriving together, one takes them
    kept = connection.execute(select(KEPT).where(KEPT.c.issuer_key == issuer_key).order_by(KEPT.c.id)
                              .with_for_update()).all() if issuer_key else []
    if not kept:
        return 0
    now, fresh = utc_now(), []
    refids = [refid for refid in same_key_refids(ca) if refid not in leaving]
    alive = [row for row in kept if row.valid_to > now]
    for start in range(0, len(alive), BATCH):
        chunk = alive[start:start + BATCH]
        held = gravest_records_by_serial(connection.execute(select(RECORDS).where(
            RECORDS.c.caref.in_(refids), RECORDS.c.serial_number.in_([row.serial_number for row in chunk]))
            .order_by(RECORDS.c.id)).all())
        for row in chunk:
            record = held.get(row.serial_number)
            if record is None:
                fresh.append({name: getattr(row, name) for name in COPIED} | {'caref': ca.refid, 'created_at': now})
            elif record_reason_replaceable(record, row.revoke_reason):
                connection.execute(update(RECORDS).where(RECORDS.c.id == record.id).values(
                    revoked_at=row.revoked_at, revoke_reason=row.revoke_reason, invalidity_at=row.invalidity_at))
    if fresh:
        connection.execute(insert(RECORDS), fresh)
    connection.execute(delete(KEPT).where(KEPT.c.issuer_key == issuer_key))
    logger.info('CA %s: %s revocation(s) kept since its deletion are back in its register', ca.descr, len(alive))
    return len(alive)


def take_back_all() -> int:
    """After a restore, whose archive may carry kept revocations of a CA that is here."""
    if db.session.query(KeptRevocation.id).first() is None:
        return 0
    return sum(take_back(ca) for ca in CA.query.filter(CA.crt.isnot(None), CA.crt != '').order_by(CA.id).all())


def restore_kept(rows) -> int:
    """The archive's kept revocations join those kept here, the graver of the two; ``take_back_all`` follows."""
    from datetime import datetime
    from services.cert.issued_lookup import revocation_order
    from types import SimpleNamespace
    connection, count = db.session.connection(), 0
    for row in rows:
        values = {name: row.get(name) for name in (*COPIED, 'issuer_key')}
        for name in ('revoked_at', 'invalidity_at', 'valid_to'):
            values[name] = datetime.fromisoformat(values[name]) if values[name] else None
        values['serial_number'] = canonical_serial(values['serial_number'])
        here = connection.execute(select(KEPT).where(
            KEPT.c.issuer_key == values['issuer_key'], KEPT.c.serial_number == values['serial_number'])).first()
        if here is None or revocation_order(SimpleNamespace(**values, id=0)) < revocation_order(here):
            _keep(connection, [{**values, 'created_at': utc_now()}])
        count += 1
    return count


def on_flush(session) -> None:
    """After a flush that gave a CA its certificate, whichever route wrote it."""
    from sqlalchemy import inspect
    arrived: List[CA] = [obj for obj in (*session.new, *session.dirty) if isinstance(obj, CA) and obj.crt
                         and inspect(obj).attrs.crt.history.has_changes()]
    if arrived:
        with session.no_autoflush:
            for ca in arrived:
                take_back(ca, session.connection())
