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


def test_an_account_chosen_while_the_ca_deactivates_it_stays_without_its_registration(app, race):
    _engine, (one, two), account_id = race

    def upstream(_self):
        # The CA answers; meanwhile another administrator chooses the account
        answers = _together(lambda: CHOOSE['settings'](two, account_id))
        assert answers[0].status_code == 200, answers[0].data
        return True, 'Account deactivated'

    with patch(DEACTIVATE, upstream):
        r = _deactivate(one, account_id)
    assert r.status_code == 409 and 'was deactivated at the CA' in r.get_json()['message']
    # The row the setting names stays; its dead credentials do not
    assert _outcome(app, account_id) == ((None, None), str(account_id))
