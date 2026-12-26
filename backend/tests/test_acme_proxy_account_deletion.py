"""The CA account the ACME proxy is set to use is not deleted nor deactivated under it (#524),
and the setting never names an account that is not there.

Choosing the account and removing it race on databases of their own, SQLite and PostgreSQL."""
import os
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine, event, text

from models import AcmeClientAccount, AcmeClientOrder, SystemConfig, db
from services.acme.acme_proxy_account import PROXY_ACCOUNT_ID_KEY
from services.acme.outbound import UpstreamUrlRefused
from tests.seeded_rows import delete_client_accounts
from tests.test_backup_cross_installation import _bound_to
from tests.test_last_admin_concurrency import _accounts as _admins, _signed_in, _together

PG_URL = os.getenv('UCM_TEST_APP_PG_URL') or os.getenv('UCM_TEST_PG_URL')
ACCOUNTS = '/api/v2/acme/client/accounts'
SETTINGS = '/api/v2/acme/client/settings'
DEACTIVATE = 'services.acme.acme_client_service.AcmeClientService.deactivate_account'
PROXY_KEYS = (PROXY_ACCOUNT_ID_KEY, 'acme.proxy.upstream_url', 'acme.proxy.upstream_mode', 'acme.proxy_email')
WAIT_SECONDS = 2.0


def _account(**fields):
    values = dict(directory_url='https://ca.example/dir', label=f'proxy-held-{uuid.uuid4().hex[:8]}',
                  account_url=f'https://ca.example/acct/{uuid.uuid4().hex[:8]}', account_key='k',
                  email='proxy@example.com')
    values.update(fields)
    row = AcmeClientAccount(**values)
    db.session.add(row)
    db.session.commit()
    return row


def _set(key, value):
    SystemConfig.query.filter_by(key=key).delete()
    if value is not None:
        db.session.add(SystemConfig(key=key, value=value))
    db.session.commit()


def _stored():
    db.session.rollback()
    return db.session.query(SystemConfig.value).filter_by(key=PROXY_ACCOUNT_ID_KEY).scalar()


@pytest.fixture
def make(app):
    """Accounts made inside an app context; they and the proxy settings leave with the test."""
    made = []

    def account(**fields):
        row = _account(**fields)
        made.append(row.id)
        return row

    with app.app_context():
        before = {row.key: row.value for row in SystemConfig.query.filter(SystemConfig.key.in_(PROXY_KEYS))}
        for key in PROXY_KEYS:
            _set(key, None)
        yield account
        db.session.rollback()
        for key in PROXY_KEYS:
            _set(key, before.get(key))
        delete_client_accounts(AcmeClientAccount.query.filter(AcmeClientAccount.id.in_(made)),
                               synchronize_session=False)
        db.session.commit()


def _deactivate(client, account_id):
    return client.post(f'{ACCOUNTS}/{account_id}/deactivate', json={})


# --- the refusal --------------------------------------------------------------

@pytest.mark.parametrize('form', ['{n}', '0{n}', ' +{n} '])
def test_the_account_the_proxy_uses_is_not_deleted(make, auth_client, form):
    account = make()
    _set(PROXY_ACCOUNT_ID_KEY, form.format(n=account.id))   # read as the proxy reads it
    r = auth_client.delete(f'{ACCOUNTS}/{account.id}')
    assert r.status_code == 409, r.data
    message = r.get_json()['message']
    assert message.startswith('Cannot delete the ACME account: the ACME proxy uses it.')
    assert 'ACME > Client settings > ACME Proxy' in message and 'or none' in message
    assert _stored() == form.format(n=account.id)
    assert db.session.get(AcmeClientAccount, account.id) is not None


def test_the_account_goes_once_another_or_none_is_chosen(make, auth_client):
    first, second = make(), make()
    for chosen, gone in ((second.id, first.id), (None, second.id)):
        _set(PROXY_ACCOUNT_ID_KEY, str(gone))
        assert auth_client.delete(f'{ACCOUNTS}/{gone}').status_code == 409
        assert auth_client.patch(SETTINGS, json={'proxy_acme_account_id': chosen}).status_code == 200
        assert auth_client.delete(f'{ACCOUNTS}/{gone}').status_code == 200


def test_the_account_the_proxy_uses_is_not_deactivated_and_the_ca_is_not_told(make, auth_client):
    account = make()
    _set(PROXY_ACCOUNT_ID_KEY, str(account.id))
    with patch(DEACTIVATE) as told:
        r = _deactivate(auth_client, account.id)
    assert r.status_code == 409
    assert r.get_json()['message'].startswith('Cannot deactivate the ACME account: the ACME proxy uses it.')
    told.assert_not_called()


def test_a_twin_of_the_account_the_proxy_uses_is_deleted_but_not_deactivated(make, auth_client):
    """The CA knows one account behind both rows: only the deactivation reaches the proxy's."""
    used = make()
    twin = make(account_url=used.account_url)
    _set(PROXY_ACCOUNT_ID_KEY, str(used.id))
    with patch(DEACTIVATE) as told:
        r = _deactivate(auth_client, twin.id)
    assert r.status_code == 409
    message = r.get_json()['message']
    assert f'the ACME proxy uses the same account at the CA, through "{used.label}".' in message
    told.assert_not_called()
    assert auth_client.delete(f'{ACCOUNTS}/{twin.id}').status_code == 200


def test_the_inherited_upstream_url_holds_no_account(make, auth_client):
    account = make()
    _set('acme.proxy.upstream_url', account.directory_url)
    assert auth_client.delete(f'{ACCOUNTS}/{account.id}').status_code == 200
    second = make()
    with patch(DEACTIVATE, return_value=(True, 'Account deactivated')):
        assert _deactivate(auth_client, second.id).status_code == 200


# --- who writes the setting -----------------------------------------------------

@pytest.mark.parametrize('unknown', [987654321, 0, -1, 10 ** 30])
def test_an_unknown_account_is_not_stored(make, auth_client, unknown):
    account = make()
    _set(PROXY_ACCOUNT_ID_KEY, str(account.id))
    assert auth_client.patch(SETTINGS, json={'proxy_acme_account_id': unknown}).status_code == 404
    assert _stored() == str(account.id)


def test_clearing_the_registration_keeps_the_row_the_setting_names(make, auth_client):
    account = make()
    _set(PROXY_ACCOUNT_ID_KEY, str(account.id))
    assert auth_client.post('/api/v2/acme/client/proxy/unregister', json={}).status_code == 200
    assert auth_client.patch(SETTINGS, json={'reset_proxy_account': True}).status_code == 200
    db.session.expire_all()
    assert _stored() == str(account.id) and db.session.get(AcmeClientAccount, account.id) is not None


# --- both at once -----------------------------------------------------------------

@contextmanager
def _database(backend, tmp_path):
    if backend == 'sqlite':
        path = tmp_path / 'proxy-account.db'
        conn = sqlite3.connect(path)
        conn.execute('PRAGMA journal_mode=WAL')   # as installed: readers never wait on the writer
        conn.close()
        yield f'sqlite:///{path}'
        return
    schema = f'proxy_account_{uuid.uuid4().hex[:8]}'
    admin = create_engine(PG_URL)
    with admin.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    try:
        yield f"{PG_URL}{'&' if '?' in PG_URL else '?'}options=-csearch_path%3D{schema}"
    finally:
        with admin.begin() as conn:
            conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        admin.dispose()


@pytest.fixture(params=['sqlite', pytest.param('postgresql', marks=[
    pytest.mark.postgres, pytest.mark.skipif(not PG_URL, reason='UCM_TEST_APP_PG_URL not set')])])
def race(app, request, tmp_path):
    """(engine, a signed-in client per thread, the account id) on a database of its own."""
    if request.param == 'sqlite' and app.config.get('DATABASE_TYPE') == 'postgresql':
        pytest.skip('the application runs on PostgreSQL in this step')
    with _database(request.param, tmp_path) as url, \
            _bound_to(app, url, is_postgresql=request.param == 'postgresql') as engine:
        _admins(app, ['proxy-a', 'proxy-b'])
        clients = _signed_in(app, 'proxy-a'), _signed_in(app, 'proxy-b')
        with app.app_context():
            account_id = _account().id
            db.session.remove()
        yield engine, clients, account_id


@contextmanager
def _held_before(engine, prefix):
    """The first statement starting with *prefix* waits, before it runs, for `release` or the delay."""
    reached, release, armed = threading.Event(), threading.Event(), [True]

    def before(_conn, _cursor, statement, *_args):
        if armed and ' '.join(statement.split()).startswith(prefix):
            armed.clear()
            reached.set()
            release.wait(WAIT_SECONDS)

    event.listen(engine, 'before_cursor_execute', before)
    try:
        yield reached, release
    finally:
        event.remove(engine, 'before_cursor_execute', before)


def _outcome(app, account_id):
    with app.app_context():
        found = db.session.get(AcmeClientAccount, account_id)
        row = found and (found.account_url, found.account_key)
        stored = db.session.query(SystemConfig.value).filter_by(key=PROXY_ACCOUNT_ID_KEY).scalar()
        db.session.remove()
        return row, stored


CHOOSE = {
    'settings': lambda client, n: client.patch(SETTINGS, json={'proxy_acme_account_id': n}),
    'register': lambda client, n: client.post('/api/v2/acme/client/proxy/register',
                                              json={'acme_account_id': n, 'email': 'ops@example.com'}),
}
REMOVE = {
    'delete': lambda client, n: client.delete(f'{ACCOUNTS}/{n}'),
    'deactivate': lambda client, n: _deactivate(client, n),
}
# Where each request is stopped: once it has decided, before its write
CASES = {
    'deletion first': 'DELETE FROM acme_client_accounts',
    'choice first': 'INSERT INTO system_config',
}


@pytest.mark.parametrize('held', CASES)
@pytest.mark.parametrize('how', CHOOSE)
@pytest.mark.parametrize('removal', REMOVE)
def test_a_choice_and_a_removal_at_once_leave_no_dangling_id(app, race, removal, how, held):
    engine, (one, two), account_id = race

    def delete():
        if held == 'choice first':
            assert reached.wait(10)
        return REMOVE[removal](one, account_id)

    def choose():
        if held == 'deletion first':
            assert reached.wait(10)
        return CHOOSE[how](two, account_id)

    with patch('services.acme.acme_client_service.AcmeClientService.register_account',
               return_value=(True, 'ok', 'https://ca.example/acct/new')), \
            patch(DEACTIVATE, return_value=(True, 'Account deactivated')), \
            _held_before(engine, CASES[held]) as (reached, _release):
        deleted, chosen = _together(delete, choose)
    row, stored = _outcome(app, account_id)
    if held == 'deletion first':
        assert deleted.status_code == 200 and chosen.status_code == {'settings': 404, 'register': 400}[how], chosen.data
        assert row is None and stored is None
    else:
        assert deleted.status_code == 409 and chosen.status_code == 200, (deleted.data, chosen.data)
        assert row is not None and stored == str(account_id)


@pytest.mark.parametrize('through', ['itself', 'its twin', 'itself, registered again'])
def test_an_account_chosen_while_the_ca_deactivates_it_stays_without_its_registration(app, race, through):
    engine, (one, two), account_id = race
    chosen = account_id
    if through == 'its twin':
        with app.app_context():
            chosen = _account(account_url=db.session.get(AcmeClientAccount, account_id).account_url,
                              label='the-twin').id
            db.session.remove()

    def upstream(_self):
        # The CA answers; meanwhile another administrator chooses the account
        answers = _together(lambda: CHOOSE['settings'](two, chosen))
        assert answers[0].status_code == 200, answers[0].data
        if through == 'itself, registered again':
            with engine.begin() as conn:
                conn.execute(text("UPDATE acme_client_accounts SET account_url = 'https://ca.example/acct/again'"))
        return True, 'Account deactivated'

    with patch(DEACTIVATE, upstream):
        r = _deactivate(one, account_id)
    message = r.get_json()['message']
    assert r.status_code == 409 and 'was deactivated at the CA' in message
    assert ('"the-twin"' in message) == (through == 'its twin')
    # The row the setting names stays; its dead credentials do not
    assert _outcome(app, chosen) == ((None, None), str(chosen))
    assert _outcome(app, account_id)[0] == (None, None)


def test_a_twin_of_a_deactivated_account_keeps_no_dead_registration(make, auth_client):
    account, other = make(), make()
    twin_id = make(account_url=account.account_url).id
    account_id, other_id, other_url = account.id, other.id, other.account_url
    with patch(DEACTIVATE, return_value=(True, 'Account deactivated')):
        assert _deactivate(auth_client, account_id).status_code == 200
    db.session.expire_all()
    twin, other = db.session.get(AcmeClientAccount, twin_id), db.session.get(AcmeClientAccount, other_id)
    assert db.session.get(AcmeClientAccount, account_id) is None
    assert (twin.account_url, twin.account_key) == (None, None)
    assert (other.account_url, other.account_key) == (other_url, 'k')


# --- the order of the locks -------------------------------------------------------

def _is_account_lock(statement):
    return statement.endswith('FOR UPDATE') or statement.startswith('UPDATE acme_client_accounts SET id = id')


@pytest.mark.parametrize('body', [
    {'environment': 'staging'},
    {'directory_url': ''},
    {'proxy_acme_account_id': '{n}'},
    {'reset_proxy_account': True},
    {'proxy_eab_kid': 'kid'},
    {'proxy_eab_hmac_key': 'aGVsbG8'},
], ids=lambda body: next(iter(body)))
def test_the_settings_lock_the_accounts_before_they_write(make, auth_client, body):
    account = make()
    _set(PROXY_ACCOUNT_ID_KEY, str(account.id))
    body = {key: account.id if value == '{n}' else value for key, value in body.items()}
    before = {key: db.session.query(SystemConfig.value).filter_by(key=key).scalar()
              for key in ('acme.client.email', 'acme.client.environment', 'acme.client.directory_url')}
    default = [row.id for row in AcmeClientAccount.query.filter_by(is_default=True)]
    try:
        first = _first_write(lambda: auth_client.patch(SETTINGS, json={'email': 'a@example.com', **body}))
        assert _is_account_lock(first), first
    finally:
        db.session.rollback()
        for key, value in before.items():
            _set(key, value)
        for row in AcmeClientAccount.query:
            row.is_default = row.id in default
        db.session.commit()


@pytest.mark.parametrize('field', ['directory_url', 'proxy_upstream_url'])
def test_the_name_of_an_upstream_is_resolved_with_nothing_locked(make, auth_client, monkeypatch, field):
    """A slow resolver must not hold the accounts, nor the whole database under SQLite."""
    make()
    seen = []

    def refuse(url, **_kw):
        seen.append('resolved')
        raise UpstreamUrlRefused('no such host', 'unresolvable')

    monkeypatch.setattr('api.v2.acme_client.settings.validate_upstream_directory_url', refuse)
    body = {'email': 'a@example.com', 'environment': 'staging', field: 'https://ca.example.com/dir'}
    first = _first_write(lambda: auth_client.patch(SETTINGS, json=body), status=400)
    assert seen == ['resolved']
    assert first is None, first


def test_making_an_account_the_default_locks_the_accounts_before_it_writes(make, auth_client):
    default = [row.id for row in AcmeClientAccount.query.filter_by(is_default=True)]
    account_id = make().id
    try:
        first = _first_write(lambda: auth_client.patch(
            f'{ACCOUNTS}/{account_id}', json={'label': f'moved-{uuid.uuid4().hex[:8]}', 'is_default': True}))
        assert _is_account_lock(first), first
    finally:
        db.session.rollback()
        for row in AcmeClientAccount.query:
            row.is_default = row.id in default
        db.session.commit()


def _first_write(call, status=200):
    """The first statement of the request that writes, or locks, an account or a setting."""
    seen = []

    def before(_conn, _cursor, statement, *_args):
        statement = ' '.join(statement.split())
        if statement.endswith('FOR UPDATE') or (
                statement.startswith(('INSERT', 'UPDATE', 'DELETE'))
                and ('acme_client_accounts' in statement or 'system_config' in statement)):
            seen.append(statement)

    db.session.commit()
    event.listen(db.engine, 'before_cursor_execute', before)
    try:
        r = call()
    finally:
        event.remove(db.engine, 'before_cursor_execute', before)
    assert r.status_code == status, r.data
    return seen[0] if seen else None


@pytest.mark.parametrize('body, status', [
    ({'proxy_acme_account_id': 'removed', 'directory_url': ''}, 404),
    ({'proxy_acme_account_id': 'promoted', 'environment': 'staging'}, 200),
], ids=['chooses the removed one', 'chooses the promoted one'])
@pytest.mark.parametrize('old_directory', ['removed', 'promoted'])
def test_the_settings_and_the_deletion_of_the_default_account_do_not_deadlock(app, race, body, status, old_directory):
    """The deletion writes the removed row, then the one it makes the default; the settings write both too."""
    engine, (one, two), promoted = race
    with app.app_context():
        removed = _account(directory_url='https://other.example/dir', is_default=True).id
        urls = {'removed': 'https://other.example/dir', 'promoted': 'https://ca.example/dir'}
        _set('acme.client.directory_url', urls[old_directory])
        db.session.remove()
    ids = {'removed': removed, 'promoted': promoted}
    body = {'directory_url': '', **body, 'proxy_acme_account_id': ids[body['proxy_acme_account_id']]}

    def change():
        assert reached.wait(10)
        return two.patch(SETTINGS, json=body)

    # Stopped once it holds its locks, before it writes the other row
    with _held_before(engine, 'UPDATE acme_client_orders SET') as (reached, _release):
        deleted, changed = _together(lambda: one.delete(f'{ACCOUNTS}/{removed}'), change)
    assert (deleted.status_code, changed.status_code) == (200, status), (deleted.data, changed.data)
    assert _outcome(app, removed)[0] is None and _outcome(app, promoted)[0] is not None
