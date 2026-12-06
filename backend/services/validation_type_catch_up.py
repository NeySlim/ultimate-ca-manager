"""Catch-up of certificates.validation_type (#477) after an HA rolling update.

Step 187 fills the rows present at the upgrade and notes the highest id it saw under CURSOR_KEY;
a node older than 3.7 keeps inserting rows without the type. Once none beats, the elected node
reads the rows above the cursor once, in batches, then writes DONE: no row is read twice.
"""
import logging

from sqlalchemy import select, update

from models import Certificate, db
from models.system_config import SystemConfig

logger = logging.getLogger(__name__)

CURSOR_KEY = 'validation_type_catch_up_after_id'
DONE = 'done'
# The first version whose writes record the type (the listener on Certificate.crt)
RECORDED_FROM = '3.7-dev'
BATCH = 500


def _type_of(crt):
    import base64
    from cryptography import x509
    from utils.qc_statements import certificate_validation_type
    try:
        return certificate_validation_type(x509.load_pem_x509_certificate(base64.b64decode(crt)))
    except Exception:
        return None  # unreadable rows stay NULL, as the write path leaves them


def scheduled_catch_up() -> int:
    """Elected node: the type of the rows an older node wrote, once no such node beats."""
    from auth.api_key_networks import nodes_not_enforcing
    row = SystemConfig.query.filter_by(key=CURSOR_KEY).first()
    if row is None or row.value == DONE or nodes_not_enforcing(RECORDED_FROM):
        return 0
    cursor, done = int(row.value or 0), 0
    try:
        while True:
            rows = db.session.execute(
                select(Certificate.id, Certificate.crt)
                .where(Certificate.id > cursor, Certificate.validation_type.is_(None),
                       Certificate.crt.isnot(None), Certificate.crt != '')
                .order_by(Certificate.id).limit(BATCH)).all()
            if not rows:
                break
            for cert_id, crt in rows:
                kind = _type_of(crt)
                if kind:
                    # Only over the crt read: a certificate rewritten meanwhile has its own type
                    done += db.session.execute(
                        update(Certificate)
                        .where(Certificate.id == cert_id, Certificate.validation_type.is_(None),
                               Certificate.crt == crt)
                        .values(validation_type=kind)
                        .execution_options(synchronize_session=False)).rowcount
            cursor = rows[-1][0]
            row.value = str(cursor)
            db.session.commit()
        row.value = DONE
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    if done:
        logger.info('Validation type recorded on %d certificate(s) written by an older node', done)
    return done
