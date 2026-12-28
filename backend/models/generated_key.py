"""Keys UCM generated, whatever row held them since (#483, BR 6.1.1.3).

Independent of certificates and CAs (no foreign key): a re-key, a deletion or a renewal never
forgets that UCM generated a key, so a CA in CA/Browser Forum mode keeps refusing it.
origin: 'generated' where UCM generated it; 'presumed' for a key UCM held when upgrading to 3.7,
whose origin was not recorded before (migration 192).
"""
import logging

from sqlalchemy.exc import IntegrityError

from models import db
from utils.datetime_utils import utc_now, utc_isoformat
from utils.serial_format import CANONICAL_MIGRATION

logger = logging.getLogger(__name__)


class GeneratedKeyRecord(db.Model):
    __tablename__ = 'generated_keys'

    id = db.Column(db.Integer, primary_key=True)
    # SHA-256 of the SubjectPublicKeyInfo (utils/spki_digest.py)
    public_key_sha256 = db.Column(db.String(64), nullable=False, unique=True, index=True)
    origin = db.Column(db.String(16), nullable=False, default='generated', server_default='generated')
    created_at = db.Column(db.DateTime, default=utc_now)

    def to_dict(self):
        return {'id': self.id, 'public_key_sha256': self.public_key_sha256, 'origin': self.origin,
                'created_at': utc_isoformat(self.created_at)}


def generated_key_digest(public_key) -> str:
    """The SPKI digest a key is recorded under; raises when it cannot be computed (fail-closed)."""
    from utils.spki_digest import public_key_sha256
    try:
        return public_key_sha256(public_key)
    except Exception as exc:
        logger.error("Generated key not recorded: %s", exc)
        raise


def remember_generated_digests(origins: dict) -> None:
    """Records each digest of *origins* (digest: origin) not recorded yet, in the caller's
    transaction; one recorded meanwhile by another worker is kept as it is."""
    if origins:
        db.session.flush()
        _insert_absent([{'public_key_sha256': d, 'origin': o} for d, o in origins.items()])


def remember_generated_key(public_key, origin: str = 'generated') -> bool:
    """Record *public_key* once, in the caller's transaction. Only a concurrent insertion of
    the same key is absorbed; any other failure raises (fail-closed)."""
    db.session.flush()
    _insert_absent([{'public_key_sha256': generated_key_digest(public_key), 'origin': origin}])
    return True


def remember_generated_spkis(spkis) -> None:
    """Records the keys of these DER SubjectPublicKeyInfo. Nothing pending is flushed: a refused row is
    its caller's to handle."""
    import hashlib
    if spkis:
        with db.session.no_autoflush:
            _insert_absent([{'public_key_sha256': hashlib.sha256(spki).hexdigest(), 'origin': 'generated'}
                            for spki in sorted(spkis)])


def _insert_absent(rows) -> None:
    """A write before any read: on SQLite it waits for the write lock instead of failing on a
    snapshot read meanwhile, provided the caller read nothing earlier in the same transaction;
    a key already recorded is left as it is (ON CONFLICT DO NOTHING)."""
    if db.session.connection().dialect.name == 'postgresql':
        from sqlalchemy.dialects.postgresql import insert
    else:
        from sqlalchemy.dialects.sqlite import insert
    now = utc_now()
    db.session.execute(insert(GeneratedKeyRecord.__table__)
                       .values([dict(row, created_at=now) for row in rows])
                       .on_conflict_do_nothing(index_elements=['public_key_sha256']))


def generated_key_origin(public_key):
    """'generated' or 'presumed' for a recorded key, None otherwise."""
    from utils.spki_digest import public_key_sha256
    row = GeneratedKeyRecord.query.filter_by(public_key_sha256=public_key_sha256(public_key)).first()
    return row.origin if row is not None else None


def key_generated_by_ucm(public_key) -> bool:
    return generated_key_origin(public_key) is not None


# The _migrations row of step 192, named as migrations._from_2_254.recorded names it, so a
# restore reading it imports no migration
RECORDING_STEP = f'{CANONICAL_MIGRATION}/192_generated_keys'


def recording_began_at():
    """When step 192 ran on this database (naive UTC), None where it never ran."""
    from datetime import datetime
    from sqlalchemy import text
    try:
        with db.session.begin_nested():
            applied = db.session.execute(text("SELECT applied_at FROM _migrations WHERE name = :n"),
                                         {'n': RECORDING_STEP}).scalar()
    except Exception:  # noqa: BLE001 - no registry: nothing was held before the recording
        return None
    if applied is None or isinstance(applied, datetime):
        return applied.replace(tzinfo=None) if applied is not None else None
    try:
        return datetime.fromisoformat(str(applied)).replace(tzinfo=None)
    except ValueError:
        return None


# Set once the keys older nodes generated during the upgrade to 3.7 are recorded
OLDER_NODES_RECORDED = 'cabf.older_node_keys_recorded'
# (model name, imported_from values whose key UCM generated), as step 192 reads them
_GENERATED_ROWS = (('Certificate', ('generated', 'csr_generated')), ('CA', ('generated', 'external_csr')))


def record_older_node_keys() -> None:
    """Once no node older than 3.7 runs: the keys such a node generated after step 192 ran (HA
    rolling update) were never recorded. Rows created since then that hold a key UCM made (no
    import source, or one saying UCM generated it) are recorded as step 192 does. Done once.
    A single node ran step 192 itself, so no older node wrote after it: nothing to presume."""
    import base64
    from utils.ha import ha_enabled
    from cryptography import x509
    from sqlalchemy import or_
    import models
    from models import SystemConfig
    if SystemConfig.query.filter_by(key=OLDER_NODES_RECORDED).first() is not None:
        return
    began = recording_began_at() if ha_enabled() else None
    found = {}
    for name, values in _GENERATED_ROWS if began is not None else ():
        model = getattr(models, name)
        held = (model.prv.isnot(None)) & (model.prv != '') & model.imported_from.is_(None)
        rows = model.query.with_entities(model.crt, model.csr, model.imported_from).filter(
            model.created_at >= began, or_(model.imported_from.in_(values), held)).yield_per(200)
        for crt, csr, imported_from in rows:
            for value, load in ((crt, x509.load_pem_x509_certificate), (csr, x509.load_pem_x509_csr)):
                try:
                    digest = generated_key_digest(load(base64.b64decode(value)).public_key())
                except Exception:  # noqa: BLE001 - absent or unreadable: the next source
                    continue
                if found.get(digest) != 'generated':
                    found[digest] = 'generated' if imported_from in values else 'presumed'
                break
    digests = sorted(found)
    for start in range(0, len(digests), 500):
        remember_generated_digests({d: found[d] for d in digests[start:start + 500]})
    try:
        with db.session.begin_nested():
            db.session.add(SystemConfig(key=OLDER_NODES_RECORDED, value=utc_isoformat(utc_now())))
    except IntegrityError:  # a concurrent first entry set it: the same keys are recorded
        pass


def remember_held_hsm_key(hsm_key, public_key) -> None:
    """An existing HSM key bound to a new CA: a recorded origin stays; a row older than step 192,
    whose origin went unrecorded, is 'presumed'; a key read from the token since is not UCM's."""
    if generated_key_origin(public_key) is not None:
        return
    began = recording_began_at()
    if began is not None and hsm_key.created_at is not None and hsm_key.created_at < began:
        remember_generated_key(public_key, origin='presumed')
