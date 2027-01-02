"""Replace the key of an ACME account UCM holds at a CA (RFC 8555 §7.3.5) without ever losing the account.

The rule: a key is dropped, or replaced by the other, only on a positive proof from the CA, an answer of
the right form to a request that key signed (``_proof``). Without one, both keys stay. The next key is
stored beside the present one before the CA is told; while both are, whoever needs the key asks the CA
which one it holds (``settle``). No database lock is held during a request.
"""
import logging
import time
from datetime import datetime, timedelta

from cryptography.hazmat.primitives import serialization
from sqlalchemy import and_, false, inspect as sa_inspect, or_
from sqlalchemy.exc import SQLAlchemyError

from fips_mode import FipsRestricted
from models import db
from models.acme_client_account import AcmeClientAccount
from models.acme_models import AcmeClientOrder
from security.encryption import decrypt_text, encrypt_text
from services.acme import ca_word
from services.acme.acme_proxy_account import lock_accounts
from services.acme.jwk_thumbprint import jwk_thumbprint
from services.audit.staging import stage_audit_entry
from services.scheduler_leader import cluster_utc_now
from utils import key_algorithms
from utils.acme_jwk import jws_alg_for_key, public_jwk
from utils.db_transaction import only_read

logger = logging.getLogger(__name__)

# How long a change is taken for running, its request on the way, when nothing says it ended
LEASE_DURATION = timedelta(minutes=10)
# How long the CA may still take a request it never answered
LATE = timedelta(days=1)
# An order in one of these may still have a challenge to answer, whose proof is made from the key (§8.1)
_MAY_AWAIT = ('pending', 'processing', 'validating', 'error')
# Time one try spends reading orders at the CA; those left count as awaiting, the next try reads them
READ_FOR_SECONDS = 30
_clock = time.monotonic
# What is kept of a text of the CA, for an answer or the audit
_SAID = 300
_ABSENT = f'{ca_word.PROBLEM}accountDoesNotExist'
# The CA judged the new key itself: asked again or late, it refuses it all the same
_KEY_JUDGED = (f'{ca_word.PROBLEM}badSignatureAlgorithm', f'{ca_word.PROBLEM}badPublicKey')

BUSY = 'The key of this account is already being changed: try again in a few minutes'
MOVED = 'The key of this account changed meanwhile: read the account again'
ORDER_OVERTAKEN = 'The key of the CA account was being changed while this order opened: request the certificate again'
NO_KEY_CHANGE = ('This CA does not offer key changes (no keyChange in its directory): nothing was changed. '
                 'To use another key, add a new account')
UNCONFIRMED = ('The CA did not confirm the new key{why}. The account keeps working: UCM finds out which key the CA '
               'holds, and finishes the change by itself')
GONE = 'This account was deleted while its key was being changed'
UNDECIDED = ('The key of this account is being changed and the CA has not said which key it holds: nothing was '
             'registered, which could open another account. Try again in ten minutes, once the CA answers')
NO_ACCOUNT = ('The CA has no account any more with the present key of this account: its key was not changed. '
              'Register the account again')
_NEITHER = 'the CA has an account with neither key'
NEITHER_YET = ('The CA answers that it has no account with the present key nor with the new one. It may be late, so UCM keeps '
               'both. Try again in ten minutes: if the CA still has none, the account can be registered again')
NEXT_KEY_FIPS = ('FIPS mode does not let UCM use the new key asked for before. If the CA still holds the present key a day '
                 'after that request, UCM drops the new one: change the key again then. Otherwise, add a new account')
REGISTRATION_OVERTAKEN = ('The key of this account changed during its registration: nothing was written. Read the '
                          'account again')


class KeyChangeRefused(Exception):
    """The change did not happen, or not yet; the text says what to do, *status* is the API's."""

    def __init__(self, message, status):
        super().__init__(message)
        self.status = status


def plain(stored):
    return decrypt_text(stored) if stored else None


def stored_keys(account):
    """(present key, next key, time of its last request) as stored now, encrypted, whatever the session
    holds of *account*."""
    state = sa_inspect(account, raiseerr=False)
    if state is not None and state.identity:
        row = db.session.query(
            AcmeClientAccount.account_key, AcmeClientAccount.next_account_key, AcmeClientAccount.key_change_at,
        ).filter(AcmeClientAccount.id == state.identity[0]).first()
        if row is not None:
            return tuple(row)
    coming, at = getattr(account, 'next_account_key', None), getattr(account, 'key_change_at', None)
    return (getattr(account, 'account_key', None), coming if isinstance(coming, str) else None,
            at if isinstance(at, datetime) else None)


def read_keys(account):
    """``stored_keys``, the keys in clear."""
    present, coming, at = stored_keys(account)
    return plain(present), plain(coming), at


def _may_be_sent(at):
    """Whether the request made at *at* may still be on its way."""
    return at is not None and at >= cluster_utc_now() - LEASE_DURATION


def _load(pem):
    return serialization.load_pem_private_key(pem.encode(), password=None)


def _told(pem):
    """Type and RFC 7638 thumbprint of a key: what the audit says of it."""
    key = _load(pem)
    return f'{jws_alg_for_key(key)} {jwk_thumbprint(public_jwk(key.public_key()))}'


def _client(account, pem, directory=None):
    """A client of *account* that signs with the key *pem*, whatever is stored. FipsRestricted for a key
    FIPS mode lets sign nothing."""
    from services.acme.acme_client_service import AcmeClientService
    client, key = AcmeClientService(account=account), _load(pem)
    key_algorithms.refuse_unapproved_mldsa([key], f'the ACME account {account.label}')
    client.account_key, client.directory = key, directory
    return client


def _proof(resp):
    """What an answer proves of the key that signed the request: the account is open to it (True), or
    closed to it (False). None: nothing, as any answer that has not the form of the CA's (§7.1.2)."""
    if resp.status_code == 200:
        return {'valid': True, 'deactivated': False, 'revoked': False}.get(ca_word.member(resp, 'status'))
    return False if ca_word.refused(resp) else None


def _said(resp):
    if resp.status_code == 200:
        status = ca_word.member(resp, 'status')
        return f'this account is {status[:20]}' if status else 'the answer is not one of an ACME CA'
    from services.acme.acme_client_service import AcmeClientService
    return AcmeClientService._problem_detail(resp)[:_SAID]


def _accepted(client):
    """What the CA proves of the key of *client* for its account (``_proof``), and what it says."""
    return _ask(client)[:2]


def _ask(client):
    """``_accepted``, and the problem the CA answers to this key (``_ABSENT``: no account has it). Asked by the key (§7.3.1); a CA
    that does not name the account so is asked for the account itself."""
    try:
        url = client._get_account_url()
        resp = client._post(client._fetch_directory()['newAccount'], {'onlyReturnExisting': True}, use_jwk=True)
        named = _proof(resp) is not None and resp.headers.get('Location') == url
        problem = ca_word.member(resp, 'type') if ca_word.refused(resp) else ''
        if url and not (named or problem == _ABSENT):
            resp = client._post(url, '')  # POST-as-GET (§6.3), signed for this account
    except Exception as exc:
        return None, str(exc)[:_SAID], ''
    return _proof(resp), _said(resp), problem


def _same_account(account_id):
    """The rows of the account: the one asked, and any other with its account URL, which names one account
    whatever the address of the directory."""
    row = db.session.get(AcmeClientAccount, account_id, populate_existing=True)
    if row is None:
        return []
    twins = AcmeClientAccount.query.filter(
        AcmeClientAccount.id != row.id, AcmeClientAccount.account_url == row.account_url,
    ).populate_existing().all() if row.account_url else []
    return [row, *twins]


def _awaiting(client, rows):
    """(number of orders of the account that await a validation, ids read at the CA as past it). What is read
    is recorded where the order's own next step allows it: the next try has fewer to read."""
    past, waiting, read, until = set(), 0, [], _clock() + READ_FOR_SECONDS
    for order in _open_orders(rows):
        state, was = None, order.status
        if _clock() < until:
            try:
                state, said = client.read_order(order)
            except Exception as exc:
                logger.warning('ACME order %s not read before a key change: %s', order.id, str(exc)[:_SAID])
        if state in (None, 'pending'):
            waiting += 1
            continue
        past.add(order.id)
        read.append((order, was, state, said.get('certificate')))
    for row in read:
        try:
            _record_read(client, *row)
        except SQLAlchemyError as exc:  # an order deleted meanwhile, or a busy database: read again next time
            db.session.rollback()
            logger.warning('ACME order read at the CA not recorded: %s', type(exc).__name__)
    return waiting, past


def _record_read(client, order, was, state, certificate):
    """Record the *state* read at the CA of an order that is still *was* here. Not everywhere: the proxy looks
    for its live orders among the pending ones, a ready one included, and an order of UCM's own read valid
    is finished from the status it has."""
    order_id, proxy = order.id, order.is_proxy_order
    if state == 'gone':
        client._record_order_gone(order)
    elif state == 'invalid':
        _move_order(order_id, was, state)
    elif state == 'ready' and not proxy:
        _move_order(order_id, was, state)
    elif state == 'valid' and proxy and isinstance(certificate, str) and certificate:
        from services.acme.acme_proxy_service import AcmeProxyService
        AcmeProxyService._persist_certificate_url(order, certificate, issued=True)


def _move_order(order_id, was, state):
    """Unless the order moved on since it was read."""
    AcmeClientOrder.query.filter(
        AcmeClientOrder.id == order_id, AcmeClientOrder.status == was,
    ).update({'status': state}, synchronize_session=False)
    db.session.commit()


def _open_orders(rows):
    """The orders of the account whose challenges may still be to answer. Not one whose certificate UCM asked
    for: it does so once the CA has validated the order (§7.4). A client of the proxy may ask sooner: its order
    is read."""
    url = rows[0].account_url
    return AcmeClientOrder.query.filter(
        AcmeClientOrder.status.in_(_MAY_AWAIT),
        or_(AcmeClientOrder.is_proxy_order.is_(True),
            and_(AcmeClientOrder.sent_csr.is_(None), AcmeClientOrder._pending_key.is_(None))),
        or_(AcmeClientOrder.expires_at.is_(None), AcmeClientOrder.expires_at > cluster_utc_now()),
        or_(AcmeClientOrder.acme_client_account_id.in_([row.id for row in rows]),
            and_(AcmeClientOrder.acme_client_account_id.is_(None),
                 AcmeClientOrder.account_url == url if url else false())),
    ).order_by(AcmeClientOrder.id).all()


def _held_by(count):
    return KeyChangeRefused(
        f'{count} order(s) of this account await a validation, which depends on the present key: wait for them '
        'to end, or delete them, then change the key', 409)


def _audit(row, action, old_pem, new_pem, username, success=True, why=''):
    stage_audit_entry(
        action=action, resource_type='acme_client_account', resource_id=str(row.id), resource_name=row.label,
        username=username, success=success,
        details=f'Key of ACME CA account {row.label}: {_told(old_pem)} to {_told(new_pem)}' + (f': {why}' if why else ''))


def _stage(account_id, old_pem, new_key, past, username):
    """Store the next key, unless an order or another change came first; the token of this change."""
    from models.generated_key import remember_generated_key
    new_pem = new_key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                    serialization.NoEncryption()).decode()
    lock_accounts()  # an order is stored under the same lock: the later of the two sees the other
    rows = _same_account(account_id)
    if not rows:
        raise KeyChangeRefused(GONE, 404)
    if plain(rows[0].account_key) != old_pem:
        raise KeyChangeRefused(MOVED, 409)
    if any(row.next_account_key for row in rows):
        raise KeyChangeRefused(BUSY, 409)
    waiting = [order for order in _open_orders(rows) if order.id not in past]
    if waiting:
        raise _held_by(len(waiting))
    remember_generated_key(new_key.public_key())  # a key pair UCM generated (BR 6.1.1.3)
    stored, token = encrypt_text(new_pem), cluster_utc_now()
    for row in rows:
        row.next_account_key, row.key_change_at = stored, token
    _audit(rows[0], 'acme_ca_account_key_change_request', old_pem, new_pem, username)
    db.session.commit()
    return new_pem, token


def _claim(account_id, new_pem, past):
    """Take over a change left unfinished: (new token, when it was last asked, orders that came first). No
    token when such an order holds it, or when it ended."""
    lock_accounts()
    rows = [row for row in _same_account(account_id) if plain(row.next_account_key) == new_pem]
    came = len([order for order in _open_orders(rows) if order.id not in past]) if rows else 0
    if came or not rows:
        db.session.commit()
        return None, None, came
    token, before = cluster_utc_now(), rows[0].key_change_at
    for row in rows:
        row.key_change_at = token
    db.session.commit()
    return token, before, 0


def _promote(account_id, old_pem, new_pem, username):
    """The CA accepted the next key: it becomes the key of every row of the account."""
    lock_accounts()
    written = None
    for row in _same_account(account_id):
        present, coming = plain(row.account_key), plain(row.next_account_key)
        if new_pem not in (present, coming) and present != old_pem:
            continue  # its registration was forgotten or replaced meanwhile
        if present != new_pem:
            row.account_key = row.next_account_key if coming == new_pem else encrypt_text(new_pem)
            row.account_key_algorithm = jws_alg_for_key(_load(new_pem))
            written = written or row
        row.next_account_key = row.key_change_at = None
    if written is not None:
        _audit(written, 'acme_ca_account_key_change', old_pem, new_pem, username)
    db.session.commit()
    if written is not None:
        logger.info('ACME CA account %s: key changed', account_id)


def _end(account_id, new_pem, token, drop, audit=None, since=None):
    """Give the change back while it is still this one's; *drop*: the CA refused the next key for good.
    *since*: kept with a key that stays, when a request without an answer was made."""
    rows = _still_ours(account_id, new_pem, token)
    for row in rows:
        row.key_change_at = None if drop else since
        if drop:
            row.next_account_key = None
    if audit and rows:
        audit(rows[0])
    db.session.commit()


def _still_ours(account_id, new_pem, token):
    """The rows of the account, locked, unless the change went on without the caller."""
    lock_accounts()
    return [row for row in _same_account(account_id)
            if row.key_change_at == token and plain(row.next_account_key) == new_pem]


def _known_by_neither(account_id, old_pem, new_pem, at, judged, username):
    """The CA knows neither key: it lost the account, or those who answer are late on a change it took. Nothing
    goes before LEASE_DURATION after the last request (*at*; a request without a time is given one). Then the
    next key takes over: if the CA took it, registering with it finds the account again, and if not, either key
    opens a new one. Only a key the CA refuses itself (*judged*) leaves the present one."""
    now = cluster_utc_now()
    if at is None:
        _end(account_id, new_pem, at, False, since=now)
    if at is None or at >= now - LEASE_DURATION:
        return old_pem
    if judged:
        _end(account_id, new_pem, at, True, audit=lambda row: _audit(
            row, 'acme_ca_account_key_change', old_pem, new_pem, username, False, _NEITHER))
        return old_pem
    rows = _still_ours(account_id, new_pem, at)
    for row in rows:
        row.account_key, row.account_key_algorithm = row.next_account_key, jws_alg_for_key(_load(new_pem))
        row.next_account_key = row.key_change_at = None
    if rows:
        _audit(rows[0], 'acme_ca_account_key_change', old_pem, new_pem, username,
               why=f'{_NEITHER}, the new one is kept to register the account again')
    db.session.commit()
    return new_pem if rows else None


def _send(client, new_pem):
    """Ask the CA for the change: (whether it refused it, why, whether it judged the new key itself). Its
    agreement is not a proof: ``_accepted`` says which key it holds."""
    new_key = _load(new_pem)
    url = client._fetch_directory().get('keyChange')
    if not url:
        return True, NO_KEY_CHANGE, False
    # §7.3.5: signed by the new key, its jwk, the url of the outer JWS and no nonce
    inner = client._flattened_jws(
        new_key, {'alg': client._detect_key_algorithm(new_key), 'jwk': client._build_jwk(new_key), 'url': url},
        {'account': client._get_account_url(), 'oldKey': client._build_jwk(client._get_account_key())})
    try:
        resp = client._post(url, inner)
    except Exception as exc:
        return False, str(exc)[:_SAID], False
    why = _said(resp)
    if resp.status_code == 200 or not ca_word.refused(resp):
        return False, '' if resp.status_code == 200 else why, False
    if resp.status_code == 409:
        return True, f'The CA already has an account with this new key ({why}): try again, UCM makes another key', False
    return (True, f'The CA refused the new key: {why}. Choose another key type, or ask the CA',
            ca_word.member(resp, 'type') in _KEY_JUDGED)


def _nothing_pending():
    """Whether the session holds nothing of the caller: a commit or a rollback here is then only ours."""
    session = db.session()
    return not (session.new or session.dirty or session.deleted) and only_read()


def settle(account_id, directory=None, finish=False, username='system'):
    """Find out which of the two stored keys the CA holds, and the PEM to sign with; None without a next key.

    *finish*: when it still holds the present one, ask for the change again, so that both sides end on the
    same key. For a caller with changes of its own in the session, it only tells the key: nothing is
    written, committed or rolled back. Never raises: what fails is left for the next use."""
    return _settle(account_id, directory, finish, username)[0]


def _settle(account_id, directory, finish, username):
    """``settle``, and what holds the change back: the refusal to give, or None."""
    new_pem, ours = None, False
    try:
        ours = _nothing_pending()
        account = db.session.get(AcmeClientAccount, account_id)
        old_pem, new_pem, at = read_keys(account) if account is not None else (None, None, None)
        if not (old_pem and new_pem):
            return None, None
        try:
            new = _client(account, new_pem, directory)
        except FipsRestricted:
            if finish and ours:
                _judge_present_alone(account, old_pem, new_pem, at, directory, username)
            return old_pem, None
        if _accepted(new)[0]:
            return (_taken(account_id, old_pem, new_pem, username) if ours else new_pem), None
        if not (finish and ours):
            return old_pem, None
        old = _client(account, old_pem, new.directory)
        held, _why, problem = _ask(old)
        if problem == _ABSENT:
            # The next key is asked about again: the CA may have made the change since the first answer
            held_next, _why, problem = _ask(new)
            if held_next:
                return _taken(account_id, old_pem, new_pem, username), None
            if problem == _ABSENT or problem in _KEY_JUDGED:
                return _known_by_neither(account_id, old_pem, new_pem, at, problem != _ABSENT, username), (
                    KeyChangeRefused(NEITHER_YET, 502))
        if not (held and account.account_url):
            return old_pem, None
        waiting, past = _awaiting(old, _same_account(account_id))
        if waiting:
            return old_pem, _held_by(waiting)
        token, before, came = _claim(account_id, new_pem, past)
        if token is None:
            return None, _held_by(came) if came else None
        refused, why, judged = _send(old, new_pem)
        if _accepted(new)[0]:
            return _taken(account_id, old_pem, new_pem, username), None
        # An earlier request without an answer may still be taken, unless the CA judged the key itself
        drop = refused and (judged or before is not None and before < token - LATE) and bool(_accepted(old)[0])
        # Kept as no longer on its way: nobody is sending
        since = (before or token - LEASE_DURATION) if refused else None
        _end(account_id, new_pem, token, drop, since=since,
             audit=(lambda row: _audit(row, 'acme_ca_account_key_change', old_pem, new_pem, username, False, why))
             if drop else None)
        return old_pem, None
    except Exception as exc:
        if ours:
            db.session.rollback()
        logger.error('ACME CA account %s: unfinished key change not settled: %s', account_id, type(exc).__name__)
        return None, None


def _judge_present_alone(account, old_pem, new_pem, at, directory, username):
    """FIPS mode lets the next key sign nothing, so the CA cannot be asked about it. It goes once the CA holds the
    present one LATE after the last request (*at*); a request without a time is given one."""
    if not _accepted(_client(account, old_pem, directory))[0]:
        return
    now = cluster_utc_now()
    drop = at is not None and at < now - LATE
    _end(account.id, new_pem, at, drop, since=at or now - LEASE_DURATION, audit=(lambda row: _audit(
        row, 'acme_ca_account_key_change', old_pem, new_pem, username, False, 'FIPS mode refuses the new key'))
        if drop else None)


def _taken(account_id, old_pem, new_pem, username):
    """The CA holds the next key: it is the one to sign with even when the database refuses the write."""
    try:
        _promote(account_id, old_pem, new_pem, username)
    except Exception as exc:
        db.session.rollback()
        logger.error('ACME CA account %s: new key not recorded yet: %s', account_id, type(exc).__name__)
    return new_pem


def finish_before_order(account):
    """An unfinished change ends before the account opens an order, whose proofs depend on the key.
    True when there was one: what the caller loaded of the key is to be read again."""
    if not stored_keys(account)[1]:
        return False
    settle(sa_inspect(account).identity[0], finish=True)
    return True


def registration_refusal(client):
    """Why the account of *client* cannot register now, else None: signed with a key the CA replaced, the
    registration would open another account."""
    account = client.account
    if not finish_before_order(account):
        return None
    client.account_key = None
    present, coming, _at = read_keys(account)
    if not coming:
        return None
    # Without its URL, the account the CA holds under the present key is found again by registering
    if not account.account_url and _accepted(_client(account, present))[0]:
        return None
    return UNDECIDED


def same_keys(account, keys):
    """Whether the account still has the keys *keys*, those the caller signed with, and no change on its
    way. Held until the caller's commit."""
    state = sa_inspect(account, raiseerr=False)
    if keys is None or state is None or not state.identity:
        return True
    lock_accounts()
    now = read_keys(account)
    return now == keys and not (now[1] and _may_be_sent(now[2]))


def finish_left_changes():
    """Scheduler: the changes nobody is making any more. Returns how many ended."""
    now = cluster_utc_now()
    left = [n for (n,) in db.session.query(AcmeClientAccount.id).filter(
        AcmeClientAccount.next_account_key.isnot(None),
        or_(AcmeClientAccount.key_change_at.is_(None), AcmeClientAccount.key_change_at < now - LEASE_DURATION))]
    for account_id in left:
        settle(account_id, finish=True)
    return len(left) - AcmeClientAccount.query.filter(
        AcmeClientAccount.id.in_(left), AcmeClientAccount.next_account_key.isnot(None)).count() if left else 0


def change_key(account_id, key_type=None, username=None):
    """Replace the key of a registered account by a new one of *key_type*, by default the present type."""
    if db.session.get(AcmeClientAccount, account_id) is None:
        raise KeyChangeRefused('ACME account not found', 404)
    try:
        _change_key(account_id, key_type, username)
    except KeyChangeRefused:
        raise
    except Exception:
        db.session.rollback()
        if _deleted(account_id):
            raise KeyChangeRefused(GONE, 404) from None
        raise
    if _deleted(account_id):
        raise KeyChangeRefused(GONE, 404)


def _deleted(account_id):
    return not db.session.query(AcmeClientAccount.id).filter(AcmeClientAccount.id == account_id).count()


def _unconfirmed(why):
    return KeyChangeRefused(UNCONFIRMED.format(why=f' ({why})' if why else ''), 502)


def _fips_refuses(pem):
    try:
        key_algorithms.refuse_unapproved_mldsa([_load(pem)], 'an ACME account')
    except FipsRestricted:
        return True
    return False


def _signer(account, old_pem):
    """A client that signs with the present key, or the refusal to give."""
    try:
        return _client(account, old_pem)
    except FipsRestricted:
        raise KeyChangeRefused(f'FIPS mode does not let the present key ({account.held_key_algorithm()}) sign its own '
                               'replacement: nothing was changed. To use another key, add a new account', 400) from None
    except ValueError:
        raise KeyChangeRefused('The present key of this account cannot be read: nothing was changed', 400) from None


def _change_key(account_id, key_type, username):
    from services.acme.acme_client_service import ACCOUNT_KEY_TYPES, account_key_type_refusal

    account = db.session.get(AcmeClientAccount, account_id)
    if not account.is_registered():
        raise KeyChangeRefused('Account is not registered with the CA: register it first', 400)
    refusal = account_key_type_refusal(key_type) if key_type is not None else None
    if refusal:
        raise KeyChangeRefused(f'Invalid account_key_algorithm: {refusal}', 400)
    if account.next_account_key:
        if _may_be_sent(account.key_change_at):
            raise KeyChangeRefused(BUSY, 409)
        coming, asked_for = plain(account.next_account_key), account.next_key_algorithm()
        held_back = _settle(account_id, None, True, username)[1]
        present, left, _at = read_keys(account)
        if left and held_back:
            raise held_back
        if left:
            _signer(account, present)  # refused: nothing finishes the change
            if _fips_refuses(left):
                raise KeyChangeRefused(NEXT_KEY_FIPS, 409)
            raise _unconfirmed('')
        if present == coming and key_type in (None, asked_for) and not held_back:
            return  # the change asked before, finished now
        db.session.refresh(account)

    old_pem = plain(account.account_key)
    client = _signer(account, old_pem)
    if key_type is None:
        key_type = account.held_key_algorithm()
        refusal = account_key_type_refusal(key_type)
        if refusal:
            raise KeyChangeRefused(f'Choose the type of the new key: it {refusal}', 400)
    try:
        offered = client._fetch_directory().get('keyChange')
    except Exception as exc:
        logger.warning('ACME CA account %s: directory not read: %s', account_id, str(exc)[:_SAID])
        raise KeyChangeRefused('The directory of the CA cannot be read: nothing was changed. Try again later',
                               502) from None
    if not offered:
        raise KeyChangeRefused(NO_KEY_CHANGE, 400)
    accepted, why, problem = _ask(client)
    if problem == _ABSENT:
        raise KeyChangeRefused(NO_ACCOUNT, 502)
    if not accepted:
        raise KeyChangeRefused(
            f'The CA does not accept the present key of this account ({why}): nothing was changed' if accepted is False
            else f'The CA did not confirm the present key ({why}): nothing was changed. Try again later', 502)
    waiting, past = _awaiting(client, _same_account(account_id))
    if waiting:
        raise _held_by(waiting)

    new_key = key_algorithms.generate(ACCOUNT_KEY_TYPES[key_type])
    try:
        new_pem, token = _stage(account_id, old_pem, new_key, past, username)
    except Exception:
        db.session.rollback()
        raise
    refused, why, _judged = _send(client, new_pem)
    new = _client(account, new_pem, client.directory)
    accepted = _accepted(new)[0]
    held, _said_of_old, problem = (None, '', '') if accepted else _ask(client)
    if problem == _ABSENT:  # asked again, as in _settle
        accepted, _said_of_new, problem = _ask(new)
    absent = problem == _ABSENT
    if accepted:
        try:
            _promote(account_id, old_pem, new_pem, username)
            return
        except Exception as exc:
            db.session.rollback()
            logger.error('ACME CA account %s: new key not recorded yet: %s', account_id, type(exc).__name__)
            refused, why = False, 'the CA took the new key, the database did not record it'
    # Every request made was answered, but one replayed on the way may have been taken before the refusal. A
    # CA that knows neither key may be late on the change it just took: no key goes for that
    drop = refused and bool(held)
    why = _NEITHER if absent else why
    _end(account_id, new_pem, token, drop, since=token if absent else None, audit=lambda row: _audit(
        row, 'acme_ca_account_key_change', old_pem, new_pem, username, False, why or 'not confirmed by the CA'))
    if absent:
        raise KeyChangeRefused(NEITHER_YET, 502)
    raise KeyChangeRefused(why, 502) if drop else _unconfirmed(why)
