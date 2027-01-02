"""Replace the key of an ACME account UCM holds at a CA (RFC 8555 §7.3.5) without ever losing the account.

The rule: UCM keeps the present key P and the next one N until the CA proves one of them, P only once it refused N;
or until the user registers an account the CA has under neither, or wants another key while the CA holds P. No delay,
silence or absence makes a key leave by itself. ``_store``, the only writer, asks for the reason.

No database lock is held during a request.
"""
import logging
import time
from datetime import datetime, timedelta
from types import SimpleNamespace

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
# How long the CA may still take a request it never answered. The time kept of one is LEASE_DURATION early
LATE = timedelta(days=1) + LEASE_DURATION
# The task sends a request again at each pass while the next key is new, then seldom enough for LATE to go by
SOON, SELDOM = timedelta(hours=20), timedelta(days=3)
# An order in one of these may still have a challenge to answer, whose proof is made from the key (§8.1)
_MAY_AWAIT = ('pending', 'processing', 'validating', 'error')
# Time one try spends reading orders at the CA; those left count as awaiting, the next try reads them
READ_FOR_SECONDS = 30
_clock = time.monotonic
# What is kept of a text of the CA, for an answer or the audit
_SAID = 300

# What the CA says of a key: it holds the account, another one, or none; it refuses the key itself, or the request
HELD, ELSEWHERE, ABSENT, JUDGED, REFUSED = 'held', 'elsewhere', 'absent', 'judged', 'refused'
UNSAID, UNUSABLE = 'nothing', 'not approved by FIPS mode'
_PROBLEMS = {f'{ca_word.PROBLEM}accountDoesNotExist': ABSENT,
             f'{ca_word.PROBLEM}badSignatureAlgorithm': JUDGED, f'{ca_word.PROBLEM}badPublicKey': JUDGED}
# The key does not hold this account
_NOT_THIS = (ABSENT, ELSEWHERE, JUDGED)
# Why a key may leave
PROVED, CHOSEN = 'the CA proved the other key', 'the user asked for it'

BUSY = 'The key of this account is already being changed: try again in a few minutes'
MOVED = 'The key of this account changed meanwhile: read the account again'
ORDER_OVERTAKEN = 'The key of the CA account was being changed while this order opened: request the certificate again'
ORDER_TOO_SOON = ('The key of the CA account is being changed: no order was opened. Try again in {minutes} minute(s), '
                  'when UCM knows the outcome')
NO_KEY_CHANGE = ('This CA does not offer key changes (no keyChange in its directory): nothing was changed. '
                 'To use another key, add a new account')
UNCONFIRMED = ('The CA did not confirm the new key{why}. The account keeps working and UCM asks again by itself. If the '
               'change is still pending in two days, change the key again: UCM makes another one')
ONCE_MORE = '. UCM first asks the CA once more, within 25 minutes'
GONE = 'This account was deleted while its key was being changed'
UNDECIDED = ('The key of this account is being changed and the CA has not said which key it holds: nothing was '
             'registered, which could open another account. Try again once the CA answers')
NO_ACCOUNT = ('The CA has no account any more with the present key of this account: its key was not changed. '
              'Register the account again')
NEITHER = ('The CA has no account with the present key nor with the new one: UCM keeps both. If this lasts, '
           'use Register Account: UCM finds the account again or opens a new one')
FIPS_LATER = ('FIPS mode does not let UCM send the new key asked for before. Change the key again a day after that '
              'request: UCM then makes another one')
FIPS_NEVER = ('FIPS mode does not let UCM ask the CA about the new key, and the CA does not confirm the present one: '
              'nothing was changed. Turn FIPS mode off to finish the change, or add another account')
REGISTRATION_OVERTAKEN = ('The key of this account changed during its registration: nothing was written. Read the '
                          'account again')


class KeyChangeRefused(RuntimeError):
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
    return at is not None and at > cluster_utc_now() - LEASE_DURATION


def _too_old(at):
    """Whether the CA will not take any more the last request it left without an answer."""
    return at is not None and at <= cluster_utc_now() - LATE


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


def _said(resp):
    if resp.status_code == 200:
        status = ca_word.member(resp, 'status')
        return f'this account is {status[:20]}' if status else 'the answer is not one of an ACME CA'
    from services.acme.acme_client_service import AcmeClientService
    return AcmeClientService._problem_detail(resp)[:_SAID]


def _proof(resp):
    """What an answer says of the key that signed the request. An answer that has not the form of the CA's
    (§7.1.2, §6.7) says nothing."""
    if resp.status_code == 200:
        return {'valid': HELD, 'deactivated': REFUSED, 'revoked': REFUSED}.get(ca_word.member(resp, 'status'), UNSAID)
    return _PROBLEMS.get(ca_word.member(resp, 'type'), REFUSED) if ca_word.refused(resp) else UNSAID


def _ask(client):
    """(what the CA says of the key of *client* for its account, its words). Asked by the key (§7.3.1); a CA that
    does not name the account so is asked for the account itself."""
    if client is None:
        return UNUSABLE, ''
    try:
        url = client._get_account_url()
        resp = client._post(client._fetch_directory()['newAccount'], {'onlyReturnExisting': True}, use_jwk=True)
        says = _proof(resp)
        # The address alone will do; of an account without one here, to be compared with, not from a page
        if resp.status_code == 200 and ca_word.gives_account(resp) and (url or resp.text.strip()[:1] in ('', '{')):
            says = HELD
        if not url or says in (ABSENT, JUDGED) or says == HELD and resp.headers.get('Location') == url:
            return says, _said(resp)
        resp = client._post(url, '')  # POST-as-GET (§6.3), signed for this account
        own = _proof(resp)
        return ELSEWHERE if says == HELD and own in (ABSENT, REFUSED) else own, _said(resp)
    except Exception as exc:
        return UNSAID, str(exc)[:_SAID]


def _look(look, both=True):
    """Ask the CA about the next key then, unless it holds it, the present one. When it does not know that one, the
    next is asked about again: the CA may have made the change since the first answer."""
    look.present, look.coming, look.why = None, _ask(look.new)[0], ''
    if both and look.coming != HELD:
        look.present, look.why = _ask(look.old)
        if look.present in (ABSENT, REFUSED):
            look.coming = _ask(look.new)[0]
    return look


def _look_at(account, directory=None, both=True):
    """The change under way of *account* and what the CA says of its keys (``_look``), None without one."""
    old_pem, new_pem, at = read_keys(account)
    if not (old_pem and new_pem):
        return None

    def client(pem):
        try:
            return _client(account, pem, directory)
        except FipsRestricted:
            return None
    return _look(SimpleNamespace(account_id=sa_inspect(account).identity[0], old=client(old_pem), new=client(new_pem),
                                 old_pem=old_pem, new_pem=new_pem, at=at), both)


def _refusal(look, why=''):
    """Why the change is not finished, and what to do."""
    if look.coming == UNUSABLE:
        return KeyChangeRefused(FIPS_LATER if look.present == HELD else FIPS_NEVER, 409)
    if look.present == ABSENT and look.coming in _NOT_THIS:
        return KeyChangeRefused(NEITHER, 502)
    if look.present not in (HELD, UNSAID, None) and look.coming != UNSAID:
        return KeyChangeRefused(f'The CA accepts neither the present key ({look.why}) nor the new one: UCM keeps both. '
                                'If this lasts, add another account', 502)
    return KeyChangeRefused(UNCONFIRMED.format(why=f' ({why})' if why else ''), 502)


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
    elif state == 'invalid' or state == 'ready' and not proxy:  # unless the order moved on since it was read
        AcmeClientOrder.query.filter(AcmeClientOrder.id == order_id, AcmeClientOrder.status == was).update(
            {'status': state}, synchronize_session=False)
        db.session.commit()
    elif state == 'valid' and proxy and isinstance(certificate, str) and certificate:
        from services.acme.acme_proxy_service import AcmeProxyService
        AcmeProxyService._persist_certificate_url(order, certificate, issued=True)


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


def _store(rows, present, coming, at, why=None, url=None, refused=None):
    """Write the keys of *rows*, *present* None to leave it. The only writer: a key leaves PROVED or CHOSEN."""
    for row in rows:
        keys = plain(row.account_key), plain(row.next_account_key)
        if {*keys} - {None, present or keys[0], coming} and why not in (PROVED, CHOSEN):
            raise RuntimeError('a key of an ACME account leaves without a reason')
        if present and present != keys[0]:
            row.account_key, row.account_key_algorithm = encrypt_text(present), jws_alg_for_key(_load(present))
        if coming != keys[1]:
            row.next_account_key = encrypt_text(coming) if coming else None
        row.key_change_at, row.key_change_refused_at, row.account_url = at, refused, url or row.account_url


def _still_ours(account_id, new_pem, at):
    """The rows of the account, locked, unless the change went on without the caller."""
    lock_accounts()
    return [row for row in _same_account(account_id)
            if row.key_change_at == at and plain(row.next_account_key) == new_pem]


def _keep(look, pem, why, username, said='', url=None):
    """End the change with the key *pem*; whether it still was this one. A next key the CA proved takes over
    whatever happened meanwhile, but where it did already: another may be on its way since."""
    if pem == look.new_pem and why == PROVED:
        lock_accounts()
        rows = [row for row in _same_account(look.account_id)
                if plain(row.account_key) == look.old_pem or plain(row.next_account_key) == pem]
    else:
        rows = _still_ours(look.account_id, look.new_pem, look.at)
    _store(rows, pem, None, None, why, url)
    if rows:
        _audit(rows[0], 'acme_ca_account_key_change', look.old_pem, look.new_pem, username, pem == look.new_pem, said)
    db.session.commit()
    return bool(rows)


def _stage(look, new_pem, past, username):
    """Store the key about to be sent, the one under way or another, unless an order or a change came first."""
    lock_accounts()  # an order is stored under the same lock: the later of the two sees the other
    rows = _same_account(look.account_id)
    if not rows:
        raise KeyChangeRefused(GONE, 404)
    if plain(rows[0].account_key) != look.old_pem:
        raise KeyChangeRefused(MOVED, 409)
    if rows[0].key_change_at != look.at or any(plain(r.next_account_key) not in (None, look.new_pem) for r in rows) \
            or plain(rows[0].next_account_key) != look.new_pem:
        raise KeyChangeRefused(BUSY, 409)
    waiting = [order for order in _open_orders(rows) if order.id not in past]
    if waiting:
        raise _held_by(len(waiting))
    another, look.at = new_pem != look.new_pem, cluster_utc_now()
    look.refused = None if another else rows[0].key_change_refused_at
    if another:
        from models.generated_key import remember_generated_key
        remember_generated_key(_load(new_pem).public_key())  # a key pair UCM generated (BR 6.1.1.3)
        _audit(rows[0], 'acme_ca_account_key_change_request', look.old_pem, new_pem, username)
    _store(rows, None, new_pem, look.at, CHOSEN if another else None)
    look.new_pem = new_pem
    db.session.commit()


def _send(look):
    """Ask the CA for the change: what it says of the next key (§7.3.5), and its words. HELD: it answers the account
    itself, or a conflict that names it. A 200 without the account proves nothing."""
    client, new_key = look.old, _load(look.new_pem)
    url = client._fetch_directory().get('keyChange')
    if not url:
        return REFUSED, NO_KEY_CHANGE
    # Signed by the new key, its jwk, the url of the outer JWS and no nonce
    jwk = client._build_jwk(new_key)
    inner = client._flattened_jws(
        new_key, {'alg': client._detect_key_algorithm(new_key), 'jwk': jwk, 'url': url},
        {'account': client._get_account_url(), 'oldKey': client._build_jwk(client._get_account_key())})
    try:
        resp = client._post(url, inner)
    except Exception as exc:
        return UNSAID, str(exc)[:_SAID]
    says, why = _proof(resp), _said(resp)
    if resp.status_code == 200:
        told = ca_word.body_of(resp).get('key')
        return (HELD if says == HELD and told in (None, jwk) else UNSAID), ''
    if resp.status_code == 409 and says != UNSAID:
        if resp.headers.get('Location') == client._get_account_url():
            return HELD, ''
        return REFUSED, f'The CA already has an account with this new key ({why}): try again, UCM makes another key'
    return says, why if says == UNSAID else f'The CA refused the new key: {why}. Choose another key type, or ask the CA'


def _ask_for_it(look, new_pem, username):
    """Send the next key *new_pem*, kept beside the present one which the CA holds: None once the CA proved it, else
    the refusal to give."""
    waiting, past = _awaiting(look.old, _same_account(look.account_id))
    if waiting:
        return _held_by(waiting)
    unanswered = look.at or (cluster_utc_now() if look.new_pem else None)
    try:
        _stage(look, new_pem, past, username)
    except KeyChangeRefused as exc:
        db.session.rollback()
        return exc
    says, why = _send(look)
    if says == HELD or _look(look).coming == HELD:
        look.coming = HELD
        return None if _take(look, username) else _refusal(
            look, 'the CA took the new key, the database did not record it')
    # Unless the CA judges the key itself, a request it never answered may still be taken after this refusal, which may
    # be that of a copy of one it took: the key goes at the second in a row, a pass later
    refused = look.present == HELD and says == REFUSED and (look.refused or unanswered is None or _too_old(unanswered))
    if look.present == HELD and says == JUDGED or refused and look.refused and not _may_be_sent(look.refused):
        _keep(look, look.old_pem, PROVED, username, why)
        return KeyChangeRefused(why, 502)
    rows, at = _still_ours(look.account_id, new_pem, look.at), look.at - LEASE_DURATION  # nobody is sending any more
    _store(rows, None, new_pem, at if refused or says == UNSAID else min(at, unanswered or at),
           refused=(look.refused or look.at) if refused else None)
    if rows and username != 'system':
        _audit(rows[0], 'acme_ca_account_key_change', look.old_pem, new_pem, username, False,
               why or 'not confirmed by the CA')
    db.session.commit()
    return KeyChangeRefused(why + ONCE_MORE, 502) if refused else _refusal(look, why)


def _take(look, username):
    """The CA holds the next key: it is the one to sign with even when the database refuses the write (False)."""
    try:
        if _keep(look, look.new_pem, PROVED, username):
            logger.info('ACME CA account %s: key changed', look.account_id)
        return True
    except Exception as exc:
        db.session.rollback()
        logger.error('ACME CA account %s: new key not recorded yet: %s', look.account_id, type(exc).__name__)
        return False


def _finish(look, username):
    """Go on with the change under way: None once it is made, else the refusal to give."""
    if look.coming == HELD:
        _take(look, username)
        return None
    if look.present != HELD or look.new is None:
        return _refusal(look)
    return _ask_for_it(look, look.new_pem, username)


def _nothing_pending():
    """Whether the session holds nothing of the caller: a commit or a rollback here is then only ours."""
    session = db.session()
    return not (session.new or session.dirty or session.deleted) and only_read()


def settle(account_id, directory=None, finish=False, username='system'):
    """The PEM to sign with, the next key once the CA holds it; None without a change under way.

    *finish*: when it still holds the present one, ask for the change again. For a caller with changes of its own in
    the session, nothing is written, committed or rolled back. Never raises: what fails is left for the next use."""
    ours = False
    try:
        ours = _nothing_pending()
        account = db.session.get(AcmeClientAccount, account_id)
        if account is None or not account.next_account_key:
            return None
        look = _look_at(account, directory, both=finish and ours)
        if ours and (finish or look.coming == HELD):
            _finish(look, username)
        return look.new_pem if look.coming == HELD else look.old_pem
    except Exception as exc:
        if ours:
            db.session.rollback()
        logger.error('ACME CA account %s: unfinished key change not settled: %s', account_id, type(exc).__name__)
        return None


def finish_before_order(account):
    """Before the account opens an order, whose proofs depend on the key, settle on the one the CA holds.
    True when a change was under way: what the caller loaded of the key is to be read again. Raises
    KeyChangeRefused when the CA has an account with neither: only the user opens another; and while a request may
    be on its way, which would lose the order (``same_keys``)."""
    look = _look_at(account)
    if look is None:
        return False
    if look.coming == HELD and _nothing_pending():
        _take(look, 'system')
    _present, coming, at = read_keys(account)
    if coming and _may_be_sent(at):
        left = at + LEASE_DURATION - cluster_utc_now()
        raise KeyChangeRefused(ORDER_TOO_SOON.format(minutes=-(-left // timedelta(minutes=1))), 409)
    if look.present == ABSENT and look.coming in (*_NOT_THIS, UNUSABLE):
        raise _refusal(look)
    return True


def registration(client, directory, chosen):
    """How the account of *client* registers now: (refusal, change, keys). Without a change under way, as any
    account: (None, None, None). With one, no account is opened as long as the CA may hold one of the two keys:
    *keys* is None to only find it. Under neither, the keys to open one with, in turn, when a user has *chosen*
    it (their name); ``registered`` then ends the change."""
    look = _look_at(client.account, directory)
    if look is None:
        return None, None, None
    client.account_key = None
    if look.coming == HELD or look.present == HELD:
        if _nothing_pending() and (chosen or look.coming == HELD):
            _finish(look, chosen or 'system')
        return None, look, None
    if look.coming == UNUSABLE or look.old is None:
        return FIPS_NEVER, None, None
    if look.present not in (ABSENT, ELSEWHERE) or look.coming not in _NOT_THIS:
        return UNDECIDED if UNSAID in (look.present, look.coming) else str(_refusal(look)), None, None
    if not chosen:
        return NEITHER, None, None
    return None, look, ([look.new_pem] if look.coming == ELSEWHERE
                        else [look.old_pem] if look.coming == JUDGED or look.present == ELSEWHERE
                        else [look.new_pem, look.old_pem])


def registered(look, pem, url, username):
    """The user opened the account *url* with the key *pem*, as the CA had neither. False: the change went on."""
    return _keep(look, pem, CHOSEN, username, 'the CA had an account with neither key, registered again', url)


def refuses_the_key(resp):
    """Whether the CA refuses the key that signed, whatever was asked."""
    return _proof(resp) == JUDGED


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
    left = AcmeClientAccount.query.filter(
        AcmeClientAccount.next_account_key.isnot(None),
        or_(AcmeClientAccount.key_change_at.is_(None), AcmeClientAccount.key_change_at <= now - LEASE_DURATION)).all()
    left = [(row.id, row.key_change_at is None or row.key_change_refused_at is not None
             or row.key_change_at <= now - SELDOM or _made_since(row, now - SOON)) for row in left]
    for account_id, again in left:
        settle(account_id, finish=again)
    return sum(not db.session.query(AcmeClientAccount.next_account_key).filter_by(id=account_id).scalar()
               for account_id, _again in left)


def _made_since(row, when):
    """Whether the next key of *row* was made after *when*."""
    from models.generated_key import GeneratedKeyRecord, generated_key_digest
    try:
        digest = generated_key_digest(_load(plain(row.next_account_key)).public_key())
    except Exception:  # unreadable here: settle says so
        return False
    return db.session.query(GeneratedKeyRecord.id).filter(
        GeneratedKeyRecord.public_key_sha256 == digest, GeneratedKeyRecord.created_at > when).count() > 0


def change_key(account_id, key_type=None, username=None):
    """Replace the key of a registered account by a new one of *key_type*, by default the present type."""
    def deleted():
        return not db.session.query(AcmeClientAccount.id).filter(AcmeClientAccount.id == account_id).count()
    if deleted():
        raise KeyChangeRefused('ACME account not found', 404)
    try:
        _change_key(account_id, key_type, username)
    except KeyChangeRefused:
        raise
    except Exception:
        db.session.rollback()
        if not deleted():
            raise
    if deleted():
        raise KeyChangeRefused(GONE, 404)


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
        coming, look = account.next_key_algorithm(), _look_at(account)
        if look.coming != HELD:
            _signer(account, look.old_pem)
            if look.present != HELD:
                raise _refusal(look)
        # The CA holds the present key and will not take the next one any more: the user asks for another
        if look.coming == HELD or not _too_old(look.at):
            refusal, wanted = _finish(look, username), key_type in (None, coming)
            if refusal and (wanted or read_keys(account)[1]):
                raise refusal
            if wanted:
                return
            db.session.refresh(account)
        elif key_type is None and not account_key_type_refusal(coming):
            key_type = coming

    old_pem, new_pem, at = read_keys(account)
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
    says, why = _ask(client)
    if says != HELD:
        raise KeyChangeRefused(
            (NEITHER if new_pem else NO_ACCOUNT) if says == ABSENT
            else f'The CA did not confirm the present key ({why}): nothing was changed. Try again later' if says == UNSAID
            else f'The CA does not accept the present key of this account ({why}): nothing was changed', 502)
    made = key_algorithms.generate(ACCOUNT_KEY_TYPES[key_type]).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
    refusal = _ask_for_it(SimpleNamespace(
        account_id=account_id, old=client, new=_client(account, made, client.directory), old_pem=old_pem,
        new_pem=new_pem, at=at, present=says, why=''), made, username)
    if refusal:
        raise refusal
