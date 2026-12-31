"""The CAs of a file joining the certificate imported from it, in the transaction that stores it."""
import base64
import logging

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from sqlalchemy import event

from models import CA, db
from models.ca import clear_request_caches
from services.smart_import.importer import SmartImporter
from utils.db_transaction import safe_commit

logger = logging.getLogger(__name__)
_STAGED, _STORED, _LOST = 'staged', 'stored', 'lost'
# Said of every CA the store has already, which the answer lists as known
_DUPLICATE = 'Skipped duplicate CA: '


class ChainImport:
    """Stages CAs by the rules of the Smart Import; the caller's commit stores them, its rollback drops them.

    ``close`` ends the watch it keeps on the session's outcome."""

    def __init__(self, certs, username):
        self.certs, self.username, self.state = certs, username, None
        self.session = db.session()
        event.listen(self.session, 'after_commit', self._committed)
        event.listen(self.session, 'after_rollback', self._rolled_back)

    def close(self):
        event.remove(self.session, 'after_commit', self._committed)
        event.remove(self.session, 'after_rollback', self._rolled_back)

    def _committed(self, session):
        # A savepoint decides nothing: the root transaction may still roll back
        if self.state == _STAGED and not session.in_nested_transaction():
            self.state = _STORED

    def _rolled_back(self, session):
        if self.state == _STAGED and not session.in_nested_transaction():
            self.state = _LOST
            clear_request_caches()  # they may name a CA that is gone

    def stage(self):
        self.importer = SmartImporter()
        pem = ''.join(c.public_bytes(serialization.Encoding.PEM).decode('ascii') for c in self.certs)
        self.result = self.importer.stage_cas(pem, self.username)
        self.state = _STAGED

    def settle(self):
        """After a successful import: an error response, or None once the CAs are stored and announced.

        An import that wrote nothing of its own committed nothing, and one that lost a race rolled back
        before it answered: the CAs are stored here then."""
        if self.state == _LOST:
            self.stage()
        if self.state == _STAGED:
            ok, err = safe_commit(logger, 'Failed to import the CAs of the file', deadlock_retry=True)
            if not ok:
                return err
        self.importer.announce_cas(self.result, self.username)
        return None

    def stored(self):
        """The SHA-256 of each CA certificate this import added, attached or installed."""
        ids = self.result.imported_ids
        held = [ca.crt for ca in CA.query.filter(CA.id.in_(ids['cas'] + ids['completed_cas']))]
        return {_digest(crt) for crt in held + [row.crt for _, row in self.importer._attached_cross]}

    def notes(self):
        """``(sentences, details)`` the Smart Import has on these CAs."""
        return [w for w in self.result.warnings if not w.startswith(_DUPLICATE)], self.result.warning_details


def _digest(stored):
    return x509.load_pem_x509_certificate(base64.b64decode(stored)).fingerprint(hashes.SHA256()).hex()


def read_hsm_keys_first(cert):
    """Before staging beside a CA certificate: the public key of an HSM key bound to a CA of its name, whose
    first lookup is cached with a commit that would store the CAs before the import is decided."""
    from services.hsm import HsmService
    for ca in CA.query.filter(CA.subject == cert.subject.rfc4514_string(), CA.hsm_key_id.isnot(None)).all():
        try:
            HsmService.get_public_key(ca.hsm_key_id)
        except Exception as e:  # noqa: BLE001  # unreachable: the import itself says so
            logger.debug('HSM key of CA %s not read before the import: %s', ca.id, e)
