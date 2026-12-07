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


def remember_generated_key(public_key, origin: str = 'generated') -> bool:
    """Record *public_key* once, in a savepoint of the caller's transaction. Only a concurrent
    insertion of the same key is absorbed; any other failure raises (fail-closed)."""
    from utils.spki_digest import public_key_sha256
    db.session.flush()
    try:
        digest = public_key_sha256(public_key)
    except Exception as exc:
        logger.error("Generated key not recorded: %s", exc)
        raise
    try:
        with db.session.begin_nested():
            if GeneratedKeyRecord.query.filter_by(public_key_sha256=digest).first() is None:
                db.session.add(GeneratedKeyRecord(public_key_sha256=digest, origin=origin))
        return True
    except IntegrityError:  # recorded meanwhile by another worker
        return True


def generated_key_origin(public_key):
    """'generated' or 'presumed' for a recorded key, None otherwise."""
    from utils.spki_digest import public_key_sha256
    row = GeneratedKeyRecord.query.filter_by(public_key_sha256=public_key_sha256(public_key)).first()
    return row.origin if row is not None else None


def key_generated_by_ucm(public_key) -> bool:
    return generated_key_origin(public_key) is not None


def recording_began_at():
    """When step 192 ran on this database (naive UTC), None where it never ran."""
    from datetime import datetime
    from sqlalchemy import text
    from migrations._from_2_254 import recorded
    try:
        with db.session.begin_nested():
            applied = db.session.execute(text("SELECT applied_at FROM _migrations WHERE name = :n"),
                                         {'n': recorded('192_generated_keys')}).scalar()
    except Exception:  # noqa: BLE001 - no registry: nothing was held before the recording
        return None
    if applied is None or isinstance(applied, datetime):
        return applied.replace(tzinfo=None) if applied is not None else None
    try:
        return datetime.fromisoformat(str(applied)).replace(tzinfo=None)
    except ValueError:
        return None


def remember_held_hsm_key(hsm_key, public_key) -> None:
    """An existing HSM key bound to a new CA: a recorded origin stays; a row older than step 192,
    whose origin went unrecorded, is 'presumed'; a key read from the token since is not UCM's."""
    if generated_key_origin(public_key) is not None:
        return
    began = recording_began_at()
    if began is not None and hsm_key.created_at is not None and hsm_key.created_at < began:
        remember_generated_key(public_key, origin='presumed')
