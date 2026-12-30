"""One HSM key backs one authority at most: an X.509 CA or an SSH CA, never both, never two; and what
an authority holds is signed with, taken and erased through that authority alone.

Several ``hsm_keys`` rows may name one key of a module (two providers on one token): they are told by
their public key, an authority's by its certificate, request or SSH public key besides its row. What
cannot be told from the key of an authority is refused (``HsmKeyBound``).

A binding takes the lock of the public key, then the ``hsm_keys`` row (``take_key``), and checks both
tables under them, until its commit. ``no_erasure`` spans the module's proof that it holds the key and
that commit; an erasure runs alone (``erasing``), without a database lock while the module works.
"""
import base64
import hashlib
import logging
import time
from contextlib import contextmanager
from pathlib import Path
from typing import FrozenSet, NamedTuple, Optional

from asn1crypto import keys as asn1_keys, pem as asn1_pem
from cryptography import x509
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from sqlalchemy import text, update
from sqlalchemy.exc import TimeoutError as PoolTimeout

from config.settings import Config
from models import CA, db
from models.hsm import HsmKey, HsmProvider
from models.ssh import SSHCertificateAuthority
from services.hsm.base_provider import HsmKeyNotFoundError, HsmSecretKey
from utils.foreign_algorithms import comparable_spki
from utils.ha import ha_enabled
from utils.process_lock import LockBusyError, process_lock

logger = logging.getLogger(__name__)

# Seconds an erasure waits for the authorities being made on HSM keys, and each of them for it
TURN_TIMEOUT = 60
# Advisory lock of the erasures across nodes: the ASCII of 'UCME', then 0
_ERASURE_LOCK = 0x55434D45


class HsmKeyBound(ValueError):
    """The key already backs an authority, or cannot be told from one that does (409)."""


class HsmKeysBusy(HsmKeyBound, LockBusyError):
    """An erasure and a binding met: the later one waited long enough. Or the lock cannot be had at all."""

    def __str__(self):
        said = super().__str__()
        return said if self.unavailable else f'{said} Try again shortly.'


class _Authority(NamedTuple):
    name: str
    key_id: int
    provider_id: Optional[int]
    identifier: Optional[str]  # of its key row
    spkis: FrozenSet[bytes]  # what its public key is known by, its row's last reading included


def _x509(descr):
    return f"X.509 CA '{descr or ''}'"


def _ssh(ca_type, descr):
    return f"SSH {ca_type} CA '{descr or ''}'"


def lock_key(key_id):
    """The HsmKey row, locked until the caller's transaction ends: FOR UPDATE on PostgreSQL;
    on SQLite, which has no row lock, a no-op UPDATE takes the database write lock instead."""
    if db.session.get_bind().dialect.name == 'sqlite':
        table = HsmKey.__table__
        db.session.execute(update(table).where(table.c.id == key_id).values(id=table.c.id))
    return HsmKey.query.filter_by(id=key_id).with_for_update().one_or_none()


def lock_public_key(public_key):
    """Until the commit, no other binding of this key through any row, on any node. Before ``lock_key``,
    always; SQLite needs none, ``lock_key`` taking its one write lock."""
    if db.session.get_bind().dialect.name == 'postgresql':
        digest = hashlib.sha256(_spki(public_key)).digest()
        db.session.execute(text('SELECT pg_advisory_xact_lock(:k)'),
                           {'k': int.from_bytes(digest[:8], 'big', signed=True)})


@contextmanager
def _turn(shared, purpose, most=None):
    """The erasure lock, shared by the bindings: a file for the processes of a node, and a connection of
    its own, outside the pool and the caller's transaction, for the nodes of a cluster."""
    seconds = min(most or TURN_TIMEOUT, TURN_TIMEOUT)
    path = Path(Config.DATA_DIR) / '.ucm_hsm_erasure.lock'
    with process_lock(path, timeout=seconds, shared=shared, fail_open=shared, purpose=purpose,
                      subject='operation on HSM keys', busy_error=HsmKeysBusy):
        if ha_enabled() and db.engine.dialect.name == 'postgresql':
            with _cluster_turn(shared, purpose, seconds):
                yield
        else:
            yield


@contextmanager
def _cluster_turn(shared, purpose, seconds):
    from services.hsm.provider_guard import _cluster_connection
    ask = text(f"SELECT pg_try_advisory_xact_lock{'_shared' if shared else ''}(:a, 0)")
    deadline = time.monotonic() + seconds

    def late(where):
        return HsmKeysBusy(f'Another operation on HSM keys is still in progress on {where}; {purpose} was not started.')
    connection = None
    while connection is None:
        try:
            connection = _cluster_connection('erasure', wait=1)
        except PoolTimeout:  # as many callers as the pool has connections hold their turn
            if time.monotonic() >= deadline:
                raise late('this node') from None
    with connection:
        while not connection.execute(ask, {'a': _ERASURE_LOCK}).scalar():
            connection.rollback()
            if time.monotonic() >= deadline:
                raise late('another node')
            time.sleep(0.05)
        yield


@contextmanager
def no_erasure(writing=False):
    """No HSM key is erased inside the block, by this node or another. Around the module's proof that it
    holds the key of a new authority, up to that authority's commit; other bindings are not kept waiting.
    What the caller has read or cached is committed first: an erasure ends by a write, which nothing may
    hold back while its end is waited for. *writing*: the transaction is not the caller's to commit, and
    may hold the write lock of SQLite: the wait is then shorter than the 5 s an erasure has to write."""
    if not writing:
        db.session.commit()
    with _turn(True, 'taking an HSM key', 2 if writing else None):
        yield


def erasing():
    """No authority takes an HSM key inside the block. Entered outside ``no_erasure``, with nothing written."""
    return _turn(False, 'deleting an HSM key')


def prove_held(key):
    """HsmError unless the module still signs with *key* (a loaded one), for an authority whose creation
    asks it for no signature. Inside ``no_erasure``."""
    from utils.signing_hash import rsa_padding_for, signing_hash_for
    digest = signing_hash_for(key)
    x509.CertificateSigningRequestBuilder().subject_name(x509.Name([])).sign(
        key, digest, rsa_padding=rsa_padding_for(key, digest))


def take_key(key_id, public_key):
    """Before the row of a new authority on *key_id*: its key row, locked until the authority's commit so
    that concurrent X.509 and SSH bindings serialise, and still free. Refused otherwise (HsmKeyBound,
    ValueError when it is gone). Not before the module is asked for a signature: it may take long."""
    lock_public_key(public_key)
    key = lock_key(key_id)
    if key is None:
        raise ValueError(f"HSM key {key_id} not found")
    refuse_bound_key(key)
    refuse_same_token_key(key, public_key)
    return key


def holders(key_id=None, provider_id=None):
    """Names of the authorities on *key_id*, or on any key of *provider_id*: X.509 first."""
    x509 = db.session.query(CA.descr).filter(CA.hsm_key_id.isnot(None))
    ssh = db.session.query(SSHCertificateAuthority.ca_type, SSHCertificateAuthority.descr).filter(
        SSHCertificateAuthority.hsm_key_id.isnot(None))
    if key_id is not None:
        x509 = x509.filter(CA.hsm_key_id == key_id)
        ssh = ssh.filter(SSHCertificateAuthority.hsm_key_id == key_id)
    if provider_id is not None:
        x509 = x509.join(HsmKey, CA.hsm_key_id == HsmKey.id).filter(HsmKey.provider_id == provider_id)
        ssh = ssh.join(HsmKey, SSHCertificateAuthority.hsm_key_id == HsmKey.id).filter(
            HsmKey.provider_id == provider_id)
    return ([_x509(d) for (d,) in x509.order_by(CA.id)]
            + [_ssh(t, d) for t, d in ssh.order_by(SSHCertificateAuthority.id)])


def _authorities():
    """Every authority on an HSM key, revoked, expired and offline ones included: X.509 first."""
    row = HsmKey.provider_id, HsmKey.key_identifier, HsmKey.public_key_pem
    x509_rows = (db.session.query(CA.descr, CA.crt, CA.csr, CA.hsm_key_id, *row)
                 .outerjoin(HsmKey, CA.hsm_key_id == HsmKey.id).filter(CA.hsm_key_id.isnot(None)).order_by(CA.id))
    model = SSHCertificateAuthority
    ssh_rows = (db.session.query(model.ca_type, model.descr, model.public_key, model.hsm_key_id, *row)
                .outerjoin(HsmKey, model.hsm_key_id == HsmKey.id).filter(model.hsm_key_id.isnot(None))
                .order_by(model.id))

    def authority(name, own, key_id, provider_id, identifier, pem):
        return _Authority(name, key_id, provider_id, identifier, frozenset({own, spki_of_pem(pem)} - {None}))
    return ([authority(_x509(descr), _spki_of_ca(crt, csr), *key) for descr, crt, csr, *key in x509_rows]
            + [authority(_ssh(ca_type, descr), _spki_of_ssh(public), *key) for ca_type, descr, public, *key in ssh_rows])


def _refuse_untold(authorities):
    """HsmKeyBound for an authority whose public key nothing gives: any key may be its own."""
    for authority in authorities:
        if not authority.spkis:
            raise HsmKeyBound(f"UCM does not know the public key of the {authority.name}, which any HSM key may be: "
                              f"sync the keys of the HSM provider of '{label_of(authority.key_id)}', then try again")


def expected_spki(key):
    """What tells the key of this row from the others its identifier may stand for: the public key its authority
    certifies, else the one UCM read, else None. Reads alone: what the caller has not written stays so."""
    with db.session.no_autoflush:
        for crt, csr in db.session.query(CA.crt, CA.csr).filter(CA.hsm_key_id == key.id):
            if spki := _spki_of_ca(crt, csr):
                return spki
        for (public,) in db.session.query(SSHCertificateAuthority.public_key).filter(
                SSHCertificateAuthority.hsm_key_id == key.id):
            if spki := _spki_of_ssh(public):
                return spki
    return spki_of_pem(key.public_key_pem)


def token_key_holders(key, reread=False):
    """Names of the authorities whose key *key* names, through its row or another. A public key UCM lacks,
    or any with *reread*, is asked of the module (its HsmError goes up). HsmKeyBound when nothing tells, or
    with *reread* when the module does not: what UCM read before may be another key's by now. A key the
    module says is symmetric is nobody's. What was read is kept on the row, not flushed; with *reread* only
    for a refusal: nothing is written, even by a query, before the module has deleted."""
    authorities = _authorities()
    held = [a.name for a in authorities if a.key_id == key.id]
    # A symmetric key is nobody's, but a module signs and erases by identifier, whatever the row says it is
    if held or not authorities or (key.key_type == 'symmetric' and not key.public_key_pem
                                   and all(a.identifier != key.key_identifier for a in authorities)):
        return held
    known = spki_of_pem(key.public_key_pem)
    told = known
    if reread or known is None:
        from services.hsm.hsm_service import HsmService
        try:
            pem = HsmService.read_public_key(key)
        except HsmSecretKey:
            return []
        told = spki_of_pem(pem)
    held = [a.name for a in authorities if a.spkis & {known, told}]
    if known is None and told is not None and (held or not reread):
        key.public_key_pem = pem
    if not held:
        if told is None:
            raise HsmKeyBound(f"UCM cannot tell HSM key '{key.label}' from the key of a CA: the module gives no public "
                              f"key for it. Restore its public key in the module, then sync the keys of the provider")
        _refuse_untold(authorities)
    return held


def erased_with(provider, key_identifier):
    """(names, names): the authorities whose key goes when *provider* deletes *key_identifier*, and those
    whose key may, on a module UCM cannot tell from this one. The provider types say what goes."""
    from services.hsm.hsm_service import HsmService
    registry = HsmService._provider_registry
    kind, target, sure, maybe = registry.get(provider.type), provider.target(), [], []
    for authority in _authorities():
        other = db.session.get(HsmProvider, authority.provider_id) if authority.provider_id else None
        other_kind = registry.get(other.type) if other is not None else None
        # Two types name their keys in ways that do not compare, unless one is the other
        if kind is None or other_kind is None or not (issubclass(kind, other_kind) or issubclass(other_kind, kind)):
            continue
        goes = kind.erases_too(key_identifier, target, authority.identifier, other.target())
        if goes is not False:
            (sure if goes else maybe).append(authority.name)
    return sure, maybe


def refuse_signing(key):
    """HsmKeyBound unless *key* is of no authority: theirs sign through them, where a CA in the
    CA/Browser Forum mode checks first."""
    held = token_key_holders(key)
    if held:
        raise HsmKeyBound(f"Cannot sign with HSM key '{key.label}': it backs the {summary(held)}, "
                          f"and signs through it only")


def refuse_erasure(key):
    """HsmKeyBound unless the module can delete *key* without the key of any authority, by the module's own
    reading. False when it answers that it holds nothing there: the row alone is left. Inside ``erasing``."""
    own = holders(key_id=key.id)
    if own:
        raise HsmKeyBound(f"Cannot delete key: it backs the {summary(own)}")
    provider = key.provider
    # Deleting a provider asks its module nothing; refused while one of its rows backs an authority
    way_out = '' if holders(provider_id=provider.id) else (
        f". If its provider is a duplicate, delete HSM provider '{provider.name}' instead: "
        f"the keys stay in the module")
    try:
        held = token_key_holders(key, reread=True)
    except HsmKeyNotFoundError:
        return False
    if held:
        raise HsmKeyBound(f"Cannot delete key: in the module, it is the key of the {summary(held)}{way_out}")
    taken, maybe = erased_with(provider, key.key_identifier)
    if taken:
        raise HsmKeyBound(f"Cannot delete key: the module deletes all it holds under this name at once, the key of the "
                          f"{summary(taken)} included. Keep it while that CA is in use{way_out}")
    if maybe:
        raise HsmKeyBound(f"Cannot delete key: UCM cannot tell whether HSM provider '{provider.name}' opens the module "
                          f"where the key of the {summary(maybe)} has the same name, and would be destroyed too. If it is "
                          f"another module, delete the key with the module's own tools, then sync the keys{way_out}")
    return True


def bound_key_ids():
    """Ids of every key an X.509 or an SSH CA holds."""
    ids = {r[0] for r in db.session.query(CA.hsm_key_id).filter(CA.hsm_key_id.isnot(None))}
    return ids | {r[0] for r in db.session.query(SSHCertificateAuthority.hsm_key_id).filter(
        SSHCertificateAuthority.hsm_key_id.isnot(None))}


def shared_keys():
    """{key id: holders} for every key more than one authority holds."""
    ids = [r[0] for r in db.session.query(CA.hsm_key_id).filter(CA.hsm_key_id.isnot(None))]
    ids += [r[0] for r in db.session.query(SSHCertificateAuthority.hsm_key_id).filter(
        SSHCertificateAuthority.hsm_key_id.isnot(None))]
    return {key_id: holders(key_id=key_id) for key_id in sorted(set(ids)) if ids.count(key_id) > 1}


def label_of(key_id):
    key = db.session.get(HsmKey, key_id)
    return key.label if key is not None else f'#{key_id}'


def refuse_node_local_in_ha(provider):
    """HaRestricted for a new CA on a token only one node reaches: SoftHSM, a local smart card reader."""
    from services import compliance_signer
    from utils.ha import refuse_reader_in_ha, refuse_softhsm_in_ha
    if compliance_signer.softhsm_provider(provider):
        refuse_softhsm_in_ha()
    elif compliance_signer.local_reader_provider(provider):
        refuse_reader_in_ha()


def refuse_bound_key(key):
    """HsmKeyBound naming the authority that holds *key*; call it with the row locked."""
    held = holders(key_id=key.id)
    if held:
        raise HsmKeyBound(f"HSM key '{key.label}' already backs the {held[0]}: "
                          f"an HSM key backs one authority only")


def summary(names, limit=5):
    """'A, B (+2 more)' for a refusal message."""
    more = '' if len(names) <= limit else f' (+{len(names) - limit} more)'
    return ', '.join(names[:limit]) + more


def _spki(public_key):
    return public_key.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)


def spki_of_pem(pem):
    """DER SubjectPublicKeyInfo of a stored public key, a PKCS#1 one of an earlier version included;
    as it is for an algorithm the loaded library lacks. None when it holds no public key."""
    try:
        der = asn1_pem.unarmor(pem.encode() if isinstance(pem, str) else pem)[2]
    except (TypeError, ValueError):
        return None
    try:
        return _spki(serialization.load_der_public_key(der))
    except (UnsupportedAlgorithm, ValueError):
        pass
    try:
        info = asn1_keys.PublicKeyInfo.load(der, strict=True)
        return der if info['algorithm']['algorithm'].native and info['public_key'].contents else None
    except (TypeError, ValueError):
        return None


def _spki_of_ca(crt, csr):
    """Of its certificate, or of its request while it has none."""
    try:
        return comparable_spki(x509.load_pem_x509_certificate(base64.b64decode(crt)) if crt
                               else x509.load_pem_x509_csr(base64.b64decode(csr or '')))
    except (TypeError, ValueError):
        return None


def _spki_of_ssh(public_key):
    try:
        return _spki(serialization.load_ssh_public_key((public_key or '').encode()))
    except (UnsupportedAlgorithm, ValueError):
        return None


def holder_of_public_key(spki):
    """Name of the authority that holds the token key with this public key, else None."""
    return next((a.name for a in _authorities() if spki in a.spkis), None)


def taken_key_ids():
    """Ids of the bound key rows and of every other row whose stored public key is an authority's. No
    module is read: a row without one stays in, and is judged when it is used."""
    authorities = _authorities()
    taken = {a.key_id for a in authorities}
    wanted = frozenset().union(*(a.spkis for a in authorities))
    if wanted:
        taken |= {key_id for key_id, pem in db.session.query(HsmKey.id, HsmKey.public_key_pem).filter(
            HsmKey.id.notin_(taken), HsmKey.public_key_pem.isnot(None)) if spki_of_pem(pem) in wanted}
    return taken


def shared_token_keys():
    """{(key id, key id): (holder, holder)} for two bound key rows naming one token key (same public key)."""
    by_spki = {}
    for authority in _authorities():
        for spki in authority.spkis:
            by_spki.setdefault(spki, {}).setdefault(authority.key_id, authority.name)
    pairs = {}
    for names in by_spki.values():
        ids = sorted(names)
        for i, first in enumerate(ids):
            for second in ids[i + 1:]:
                pairs[(first, second)] = names[first], names[second]
    return pairs


def refuse_same_token_key(key, public_key):
    """HsmKeyBound when an authority on another key row holds *public_key*: it is the same token key."""
    spki, others = _spki(public_key), [a for a in _authorities() if a.key_id != key.id]
    for other in others:
        if spki in other.spkis:
            raise HsmKeyBound(f"HSM key '{key.label}' is the token key of HSM key '{label_of(other.key_id)}', "
                              f"which backs the {other.name}: an HSM key backs one authority only")
    _refuse_untold(others)
