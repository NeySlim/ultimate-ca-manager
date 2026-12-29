"""Why the last CRL of a CA could not be signed, kept on its row for every node to read.

``generate_crl`` notes it when it fails and clears it when it signs. A state the CA row already
tells (offline, no key, awaiting its certificate) is read from the row, never stored.
"""
import logging
from typing import Optional

from models import CA, db
from utils.datetime_utils import utc_now

logger = logging.getLogger(__name__)

HSM_UNREACHABLE = 'hsm_unreachable'
KEY_UNREADABLE = 'key_unreadable'
KEY_MISMATCH = 'key_mismatch'
REFUSED = 'refused'
CRL_UNREADABLE = 'crl_unreadable'
SIGNING_ERROR = 'signing_error'
# What the CA row says by itself
AWAITING_CERTIFICATE = 'awaiting_certificate'
OFFLINE = 'ca_offline'
NO_KEY = 'no_key'

# With one of these the CA key signs nothing, OCSP answers included
KEY_FAILURES = (HSM_UNREACHABLE, KEY_UNREADABLE, KEY_MISMATCH)


def failure_cause(ca, exc) -> str:
    """The cause *exc* gives for a CRL of *ca* not signed: a code, never the text of the exception."""
    from fips_mode import FipsRestricted
    from services.crl.generation import CRLSigningKeyMismatch
    from services.crl.numbering import CRLNumbersExhausted
    from services.crl.register import RegisterIncomplete
    from services.hsm.base_provider import HsmError, HsmWrongKey
    from sqlalchemy.exc import SQLAlchemyError
    from utils.encryption import SecretUnreadable
    if isinstance(exc, (CRLSigningKeyMismatch, HsmWrongKey)):
        return KEY_MISMATCH
    if isinstance(exc, SecretUnreadable):
        return KEY_UNREADABLE
    if isinstance(exc, RegisterIncomplete):
        return CRL_UNREADABLE
    if isinstance(exc, FipsRestricted):
        return REFUSED
    if isinstance(exc, CRLNumbersExhausted):
        return SIGNING_ERROR
    if isinstance(exc, HsmError):
        return HSM_UNREACHABLE
    # A module names its own faults in its own exceptions; only the database's are told apart
    if ca.uses_hsm and not isinstance(exc, (SQLAlchemyError, OSError)):
        return HSM_UNREACHABLE
    return SIGNING_ERROR


def state_block(ca) -> Optional[str]:
    """Why UCM signs no CRL for *ca* whatever it tries, as the row says it; None otherwise."""
    if not ca.crt:
        return AWAITING_CERTIFICATE
    if ca.offline:
        return OFFLINE
    if not ca.has_private_key:
        return NO_KEY
    return None


def signing_block(ca) -> Optional[str]:
    """Why no CRL of *ca* is signed now: its state, else the cause of its last failure, else the outage on
    record of the module holding its key, else None."""
    return state_block(ca) or ca.crl_failure or _module_block(ca)


def signing_blocks(cas) -> dict:
    """``{ca.id: signing_block(ca)}``, the modules read in one query whatever the number of CAs."""
    from models.hsm import HsmKey, HsmProvider
    blocks = {ca.id: state_block(ca) or ca.crl_failure for ca in cas}
    keys = {ca.hsm_key_id for ca in cas if blocks[ca.id] is None and ca.uses_hsm}
    failing = {key for (key,) in db.session.query(HsmKey.id).join(
        HsmProvider, HsmKey.provider_id == HsmProvider.id).filter(
        HsmKey.id.in_(keys), HsmProvider.failure_cause.isnot(None), HsmProvider.failure_cause != '')} if keys else ()
    return {ca.id: blocks[ca.id] or (HSM_UNREACHABLE if ca.hsm_key_id in failing else None) for ca in cas}


def key_block(ca) -> Optional[str]:
    """Why the CA key signs nothing now, OCSP answers included; None when it signs. The failure of a CRL
    the CA does not distribute says nothing of today: no CRL is signed again to clear it."""
    stored = ca.crl_failure if ca.cdp_enabled and ca.crl_failure in KEY_FAILURES else None
    return state_block(ca) or stored or _module_block(ca)


def _module_block(ca) -> Optional[str]:
    """HSM_UNREACHABLE while the provider of the key is suspended or failing (services/hsm/provider_guard.py)."""
    if not ca.uses_hsm:
        return None
    from models.hsm import HsmKey, HsmProvider
    cause = db.session.query(HsmProvider.failure_cause).join(HsmKey, HsmKey.provider_id == HsmProvider.id).filter(
        HsmKey.id == ca.hsm_key_id).scalar()
    return HSM_UNREACHABLE if cause else None


def note_failure(ca_id: int, exc, delta=False) -> None:
    """Keep the cause of a failed CRL on the CA row; of a *delta*, only a key that does not sign: the
    complete CRL stands. Drops what the failed signing left in the session, then commits; never raises."""
    try:
        db.session.rollback()
        ca = db.session.get(CA, ca_id)
        if ca is None or state_block(ca) is not None:
            return
        cause = failure_cause(ca, exc)
        if ca.crl_failure == cause or (delta and cause not in KEY_FAILURES):
            return  # the first failure dates it
        CA.query.filter_by(id=ca_id).update(
            {'crl_failure': cause, 'crl_failed_at': utc_now()}, synchronize_session=False)
        db.session.commit()
    except Exception as e:  # noqa: BLE001 - the failure itself is what the caller reports
        db.session.rollback()
        logger.error("CRL failure of CA %s not noted: %s", ca_id, type(e).__name__)


def clear_failure(ca, delta=False) -> None:
    """A CRL was signed for *ca*. A *delta* proves its key signs, not that the complete CRL can be made:
    any other cause stays. No commit."""
    if ca.crl_failure is not None and not (delta and ca.crl_failure not in KEY_FAILURES):
        ca.crl_failure = None
        ca.crl_failed_at = None
