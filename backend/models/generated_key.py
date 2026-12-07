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


def remember_generated_key(public_key) -> bool:
    """Record *public_key* once, in a savepoint of the caller's transaction. Only a concurrent
    insertion of the same key is absorbed; any other failure raises (fail-closed)."""
    from utils.spki_digest import public_key_sha256
    db.session.flush()
    try:
        digest = public_key_sha256(public_key)
    except Exception as exc:
        logger.error("Generated key not recorded: %s", exc)
        return False
    try:
        with db.session.begin_nested():
            if GeneratedKeyRecord.query.filter_by(public_key_sha256=digest).first() is None:
                db.session.add(GeneratedKeyRecord(public_key_sha256=digest, origin='generated'))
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
