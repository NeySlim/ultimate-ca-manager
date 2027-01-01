"""Replace the key of an ACME account UCM holds at a CA (RFC 8555 §7.3.5) without ever losing the account.

The invariant: a key the CA may know is always stored. The next key is written beside the present one
before the CA is told, takes its place once the CA accepts it, and is dropped only on a certain refusal.
While both are stored, whoever needs the key asks the CA which one it knows (``settle``), so a change cut
at any point costs nothing. No database lock is held during a request.
"""
import logging
from datetime import timedelta

from cryptography.hazmat.primitives import serialization
from sqlalchemy import and_, false, inspect as sa_inspect, or_

from models import db
from models.acme_client_account import AcmeClientAccount
from models.acme_models import AcmeClientOrder
from security.encryption import decrypt_text, encrypt_text
from services.acme.acme_proxy_account import lock_accounts
from services.acme.jwk_thumbprint import jwk_thumbprint
from services.audit.staging import stage_audit_entry
from services.scheduler_leader import cluster_utc_now
from utils.acme_jwk import jws_alg_for_key, public_jwk

logger = logging.getLogger(__name__)

# How long a change is taken for running when nothing says it ended; no use of the account waits for it
LEASE_DURATION = timedelta(minutes=10)
# An order in one of these may still have a challenge to answer, whose proof is made from the key (§8.1)
_MAY_AWAIT = ('pending', 'processing', 'validating', 'error')
# Orders read at the CA to tell those that await a validation; the others count as awaiting one
_READ_LIMIT = 25
_PROBLEM = 'urn:ietf:params:acme:error:'
# The CA judged the new key itself: asked again or late, it refuses it all the same
_KEY_JUDGED = (f'{_PROBLEM}badSignatureAlgorithm', f'{_PROBLEM}badPublicKey')

BUSY = 'The key of this account is already being changed: try again in a few minutes'
MOVED = 'The key of this account changed meanwhile: read the account again'
ORDER_OVERTAKEN = 'The key of the CA account was being changed while this order opened: request the certificate again'
NO_KEY_CHANGE = ('This CA does not offer key changes (no keyChange in its directory): nothing was changed. '
                 'To use another key, add a new account')
UNCONFIRMED = ('The CA did not confirm the new key. The account keeps working: UCM finds out which key the CA '
               'holds, and finishes the change by itself')


class KeyChangeRefused(Exception):
    """The change did not happen, or not yet; the text says what to do, *status* is the API's."""

    def __init__(self, message, status):
        super().__init__(message)
        self.status = status


def plain(stored):
    return decrypt_text(stored) if stored else None


def stored_keys(account):
    """(present, next) as stored now, encrypted, whatever the session holds of *account*."""
    state = sa_inspect(account, raiseerr=False)
    if state is not None and state.identity:
        row = db.session.query(AcmeClientAccount.account_key, AcmeClientAccount.next_account_key).filter(
            AcmeClientAccount.id == state.identity[0]).first()
        if row is not None:
            return tuple(row)
    coming = getattr(account, 'next_account_key', None)
    return getattr(account, 'account_key', None), coming if isinstance(coming, str) else None


def _load(pem):
    return serialization.load_pem_private_key(pem.encode(), password=None)


def _told(pem):
    """Type and RFC 7638 thumbprint of a key: what the audit says of it."""
    key = _load(pem)
    return f'{jws_alg_for_key(key)} {jwk_thumbprint(public_jwk(key.public_key()))}'


def _client(account, pem, directory=None):
    """A client of *account* that signs with the key *pem*, whatever is stored."""
    from services.acme.acme_client_service import AcmeClientService
    client = AcmeClientService(account=account)
    client.account_key, client.directory = _load(pem), directory
    return client


def _accepted(client):
    """Whether the CA holds the key of *client* for its account, and what it says: True, False, or None
    without an answer. By the key (§7.3.1); a CA that answers neither yes nor no is asked for the account."""
    try:
        url = client._get_account_url()
        resp = client._post(client._fetch_directory()['newAccount'], {'onlyReturnExisting': True}, use_jwk=True)
        known = resp.status_code == 200 and resp.headers.get('Location') == url
        unknown = _problem_type(resp) == f'{_PROBLEM}accountDoesNotExist'
        if url and not (known or unknown):
            resp = client._post(url, '')  # POST-as-GET (§6.3), signed for this account
    except Exception as exc:
        return None, str(exc)
    if resp.status_code == 200:
        status = _member(resp, 'status') or 'valid'
        return status == 'valid', f'this account is {status}'
    refused = 400 <= resp.status_code < 500 and resp.status_code not in (408, 429)
    return (False if refused else None), client._problem_detail(resp)


def _member(resp, name):
    try:
        return str(resp.json().get(name) or '')
    except Exception:  # not a JSON object: an intermediary answered
        return ''


def _problem_type(resp):
    return _member(resp, 'type')


def _same_account(account_id):
    """The rows of the account: the one asked, and any other holding the same account of the same CA."""
    row = db.session.get(AcmeClientAccount, account_id, populate_existing=True)
    if row is None:
        return []
    twins = AcmeClientAccount.query.filter(
        AcmeClientAccount.id != row.id, AcmeClientAccount.directory_url == row.directory_url,
        AcmeClientAccount.account_url == row.account_url).populate_existing().all() if row.account_url else []
    return [row, *twins]


def _awaiting(client, rows):
    """(number of orders of the account that await a validation, ids read at the CA as past it)."""
    past, waiting = set(), 0
    for number, order in enumerate(_open_orders(rows)):
        try:
            state = client.fetch_order_state(order) if number < _READ_LIMIT else 'pending'
        except Exception as exc:
            logger.warning('ACME order %s not read before a key change: %s', order.id, exc)
            state = 'pending'
        if state == 'pending':
            waiting += 1
        else:
            past.add(order.id)
    return waiting, past


def _open_orders(rows):
    url = rows[0].account_url
    return AcmeClientOrder.query.filter(
        AcmeClientOrder.status.in_(_MAY_AWAIT),
        or_(AcmeClientOrder.expires_at.is_(None), AcmeClientOrder.expires_at > cluster_utc_now()),
        or_(AcmeClientOrder.acme_client_account_id.in_([row.id for row in rows]),
            and_(AcmeClientOrder.acme_client_account_id.is_(None),
                 AcmeClientOrder.account_url == url if url else false())),
    ).order_by(AcmeClientOrder.id).all()


def _refuse_awaiting(count):
    raise KeyChangeRefused(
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
    if not rows or plain(rows[0].account_key) != old_pem:
        raise KeyChangeRefused(MOVED, 409)
    if any(row.next_account_key for row in rows):
        raise KeyChangeRefused(BUSY, 409)
    waiting = [order for order in _open_orders(rows) if order.id not in past]
    if waiting:
        _refuse_awaiting(len(waiting))
    remember_generated_key(new_key.public_key())  # a key pair UCM generated (BR 6.1.1.3)
    stored, token = encrypt_text(new_pem), cluster_utc_now()
    for row in rows:
        row.next_account_key, row.key_change_at = stored, token
    _audit(rows[0], 'acme_ca_account_key_change_request', old_pem, new_pem, username)
    db.session.commit()
    return new_pem, token


def _claim(account_id, new_pem, past):
    """Take over a change left unfinished: (new token, when it was last asked); (None, None) when it ended,
    or when an order came first."""
    lock_accounts()
    rows = [row for row in _same_account(account_id) if plain(row.next_account_key) == new_pem]
    if rows and any(order.id not in past for order in _open_orders(rows)):
        rows = []
    token, before = cluster_utc_now(), rows[0].key_change_at if rows else None
    for row in rows:
        row.key_change_at = token
    db.session.commit()
    return (token, before) if rows else (None, None)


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
    *since*: kept with a key that stays, the time from which a request without an answer is too old."""
    lock_accounts()
    rows = [row for row in _same_account(account_id)
            if row.key_change_at == token and plain(row.next_account_key) == new_pem]
    for row in rows:
        row.key_change_at = None if drop else since
        if drop:
            row.next_account_key = None
    if audit and rows:
        audit(rows[0])
    db.session.commit()


def _send(client, new_pem):
    """Ask the CA for the change: (made, why, whether the CA judged the new key itself). *made* is None
    without an answer: the CA may have made the change, or make it later."""
    new_key = _load(new_pem)
    url = client._fetch_directory().get('keyChange')
    if not url:
        return False, NO_KEY_CHANGE, False
    # §7.3.5: signed by the new key, its jwk, the url of the outer JWS and no nonce
    inner = client._flattened_jws(
        new_key, {'alg': client._detect_key_algorithm(new_key), 'jwk': client._build_jwk(new_key), 'url': url},
        {'account': client._get_account_url(), 'oldKey': client._build_jwk(client._get_account_key())})
    try:
        resp = client._post(url, inner)
    except Exception as exc:
        return None, str(exc), False
    if resp.status_code == 200:
        return True, '', False
    why = client._problem_detail(resp)
    kind = _problem_type(resp)
    if resp.status_code == 409:
        # §7.3.5: Location names the account that holds the key, this one when an earlier request was taken
        if resp.headers.get('Location') == client._get_account_url():
            return True, '', False
        return False, f'The CA already has an account with this new key ({why}): try again, UCM makes another key', False
    if not (400 <= resp.status_code < 500 and kind.startswith(_PROBLEM)):
        return None, why, False  # an intermediary or a failure: the CA may have made the change
    if kind == f'{_PROBLEM}rateLimited' or resp.status_code == 429:
        return False, f'The CA limits requests for now ({why}): try again later', False
    return False, f'The CA refused the new key: {why}. Choose another key type, or ask the CA', kind in _KEY_JUDGED


def settle(account_id, directory=None, finish=False, username='system'):
    """Find out which of the two stored keys the CA holds, and the PEM to sign with; None without a next key.

    *finish*: when it still holds the present one, ask for the change again. Once the CA answers, no
    earlier request can take effect later, unseen. Never raises: what fails is left for the next use."""
    new_pem = None
    try:
        account = db.session.get(AcmeClientAccount, account_id)
        present, coming = stored_keys(account) if account is not None else (None, None)
        if not (present and coming):
            return None
        old_pem, new_pem = plain(present), plain(coming)
        new = _client(account, new_pem, directory)
        if _accepted(new)[0]:
            return _taken(account_id, old_pem, new_pem, username)
        if not finish:
            return old_pem
        old = _client(account, old_pem, new.directory)
        if not _accepted(old)[0]:
            return old_pem
        waiting, past_orders = _awaiting(old, _same_account(account_id))
        if waiting:
            return old_pem
        token, before = _claim(account_id, new_pem, past_orders)
        if token is None:
            return None
        made, why, judged = _send(old, new_pem)
        if made or _accepted(new)[0]:
            return _taken(account_id, old_pem, new_pem, username)
        # An earlier request went unanswered and may still be taken: the next key goes once the CA judged
        # it, or LEASE_DURATION after that request, and only while the present one is accepted
        past = before is not None and before < token - LEASE_DURATION
        drop = made is False and (judged or past) and bool(_accepted(old)[0])
        _end(account_id, new_pem, token, drop, since=None if made is None else before or token,
             audit=(lambda row: _audit(row, 'acme_ca_account_key_change', old_pem, new_pem, username, False, why))
             if drop else None)
        return old_pem
    except Exception as exc:
        db.session.rollback()
        logger.error('ACME CA account %s: unfinished key change not settled: %s', account_id, type(exc).__name__)
        return None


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


def order_may_be_stored(account, keys):
    """Whether the keys are still *keys*, those the order was opened with: held until the commit that stores it."""
    state = sa_inspect(account, raiseerr=False)
    if keys is None or state is None or not state.identity:
        return True
    lock_accounts()
    return tuple(plain(value) for value in stored_keys(account)) == keys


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
    from services.acme.acme_client_service import ACCOUNT_KEY_TYPES, account_key_type_refusal
    from utils import key_algorithms

    account = db.session.get(AcmeClientAccount, account_id)
    if account is None:
        raise KeyChangeRefused('ACME account not found', 404)
    if not account.is_registered():
        raise KeyChangeRefused('Account is not registered with the CA: register it first', 400)
    refusal = account_key_type_refusal(key_type) if key_type is not None else None
    if refusal:
        raise KeyChangeRefused(f'Invalid account_key_algorithm: {refusal}', 400)
    if account.next_account_key:
        if account.key_change_at is not None and account.key_change_at >= cluster_utc_now() - LEASE_DURATION:
            raise KeyChangeRefused(BUSY, 409)
        coming, asked_for = plain(account.next_account_key), account.next_key_algorithm()
        settle(account_id, finish=True, username=username)
        present, left = (plain(value) for value in stored_keys(account))
        if left:
            raise KeyChangeRefused(UNCONFIRMED, 502)
        if present == coming and key_type in (None, asked_for):
            return  # the change asked before, finished now
        db.session.refresh(account)
    if key_type is None:
        key_type = account.held_key_algorithm()
        refusal = account_key_type_refusal(key_type)
        if refusal:
            raise KeyChangeRefused(f'Choose the type of the new key: it {refusal}', 400)

    old_pem = plain(account.account_key)
    try:
        client = _client(account, old_pem)
    except ValueError:
        raise KeyChangeRefused('The present key of this account cannot be read: nothing was changed', 400) from None
    try:
        offered = client._fetch_directory().get('keyChange')
    except Exception as exc:
        logger.warning('ACME CA account %s: directory not read: %s', account_id, exc)
        raise KeyChangeRefused('The directory of the CA cannot be read: nothing was changed. Try again later',
                               502) from None
    if not offered:
        raise KeyChangeRefused(NO_KEY_CHANGE, 400)
    accepted, why = _accepted(client)
    if not accepted:
        raise KeyChangeRefused(
            f'The CA does not accept the present key of this account ({why}): nothing was changed' if accepted is False
            else f'The CA did not answer ({why}): nothing was changed. Try again later', 502)
    waiting, past = _awaiting(client, _same_account(account_id))
    if waiting:
        _refuse_awaiting(waiting)

    new_key = key_algorithms.generate(ACCOUNT_KEY_TYPES[key_type])
    try:
        new_pem, token = _stage(account_id, old_pem, new_key, past, username)
    except Exception:
        db.session.rollback()
        raise
    made, why, _judged = _send(client, new_pem)
    if made or _accepted(_client(account, new_pem, client.directory))[0]:
        try:
            _promote(account_id, old_pem, new_pem, username)
            return
        except Exception as exc:
            db.session.rollback()
            logger.error('ACME CA account %s: new key not recorded yet: %s', account_id, type(exc).__name__)
            made, why = None, 'the CA took the new key, the database did not record it'
    # The one request made was answered: its refusal is certain
    _end(account_id, new_pem, token, drop=made is False, audit=lambda row: _audit(
        row, 'acme_ca_account_key_change', old_pem, new_pem, username, False, why))
    raise KeyChangeRefused(why if made is False else UNCONFIRMED, 502)
