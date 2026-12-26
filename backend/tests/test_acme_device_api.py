"""The administration of attested devices: the list, its CSV import, the settings, and what the rest
of UCM does with them (purge, CA deletion, backup, permissions)."""
import io
import json
from datetime import timedelta

import pytest

from models import CA, SystemConfig, db
from models.acme_device import AcmeDevice
from models.acme_models import AcmeAccount, AcmeOrder
from services.acme.devices import config, registry
from tests.acme_device_support import Client, add_device, clear, configure, running_node
from tests.protocol_approval_support import approval_policy
from utils.datetime_utils import utc_now

URL = '/api/v2/acme/devices'


@pytest.fixture(scope='module')
def ca(app, auth_client, drop_new_cas_and_certificates):
    from tests.conftest import ca_factory
    return ca_factory(auth_client)(cn='Device API Issuer')


@pytest.fixture(autouse=True)
def cleared(app):
    clear(app)
    yield
    clear(app)


def _data(answer, status=200):
    assert answer.status_code == status, answer.get_json()
    return answer.get_json()['data']


def _field(answer, status, field):
    body = answer.get_json()
    assert answer.status_code == status, body
    assert (body.get('details') or {}).get('field') == field, body


# --- the list --------------------------------------------------------------------------------

def test_a_device_is_added_read_changed_and_removed(app, auth_client):
    made = _data(auth_client.post(URL, json={
        'identifier': '\ufeff C02aBc \n', 'name': ' alice iphone ', 'san_dns': ['Alice.Example.TEST', ''],
        'san_email': ['alice@example.test', 'alice@example.test']}), 201)
    assert (made['identifier'], made['name'], made['enabled']) == ('C02aBc', 'alice iphone', True)
    assert (made['san_dns'], made['san_email'], made['created_by']) == (
        ['alice.example.test'], ['alice@example.test'], 'admin')
    one = f"{URL}/{made['id']}"
    assert _data(auth_client.get(one))['valid_certificates'] == []
    changed = _data(auth_client.patch(one, json={'enabled': False, 'san_dns': [], 'identifier': 'C02aBc'}))
    assert (changed['enabled'], changed['san_dns'], changed['name']) == (False, [], 'alice iphone')
    assert _data(auth_client.delete(one)) == {'valid_certificates': []}
    assert auth_client.get(one).status_code == 404
    assert auth_client.patch(one, json={}).status_code == 404 and auth_client.delete(one).status_code == 404


@pytest.mark.parametrize('body, field', [
    ({'name': 'x'}, 'identifier'), ({'identifier': '  ', 'name': 'x'}, 'identifier'),
    ({'identifier': 5, 'name': 'x'}, 'identifier'), ({'identifier': 'A/B', 'name': 'x'}, 'identifier'),
    ({'identifier': 'A\nB', 'name': 'x'}, 'identifier'), ({'identifier': 'A\u200bB', 'name': 'x'}, 'identifier'),
    ({'identifier': 'é' * 128, 'name': 'x'}, 'identifier'),
    ({'identifier': 'A'}, 'name'), ({'identifier': 'A', 'name': ' '}, 'name'),
    ({'identifier': 'A', 'name': 'n' * 65}, 'name'), ({'identifier': 'A', 'name': 'a\tb'}, 'name'),
    ({'identifier': 'A', 'name': 'é' * 33}, 'name'), ({'identifier': 'A', 'name': 'a\ud800'}, 'name'),
    ({'identifier': 'A', 'name': 'x', 'san_dns': 'a.test'}, 'san_dns'),
    ({'identifier': 'A', 'name': 'x', 'san_dns': ['a b']}, 'san_dns'),
    ({'identifier': 'A', 'name': 'x', 'san_dns': [f'h{i}.example.test' for i in range(21)]}, 'san_dns'),
    ({'identifier': 'A', 'name': 'x', 'san_email': ['nope']}, 'san_email'),
    ({'identifier': 'A', 'name': 'x', 'san_email': ['é@example.test']}, 'san_email'),
])
def test_a_wrong_value_is_refused_by_field(app, auth_client, body, field):
    _field(auth_client.post(URL, json=body), 400, field)
    with app.app_context():
        assert AcmeDevice.query.count() == 0


@pytest.mark.parametrize('value', ['true', 1, None])
def test_a_state_is_a_boolean(app, auth_client, value):
    assert auth_client.post(URL, json={'identifier': 'A', 'name': 'x', 'enabled': value}).status_code == 400
    _identifier, device_id = add_device(app)
    assert auth_client.patch(f'{URL}/{device_id}', json={'enabled': value}).status_code == 400
    assert auth_client.patch(f'{URL}/settings', json={'enabled': value}).status_code == 400
    assert auth_client.patch(f'{URL}/settings', json={'identifier_in_san': value}).status_code == 400


def test_an_identifier_is_listed_once_and_never_changes(app, auth_client):
    identifier, device_id = add_device(app)
    _field(auth_client.post(URL, json={'identifier': identifier, 'name': 'x'}), 409, 'identifier')
    # Its case counts: another device
    _data(auth_client.post(URL, json={'identifier': identifier.lower(), 'name': 'x'}), 201)
    _field(auth_client.patch(f'{URL}/{device_id}', json={'identifier': 'C02OTHER'}), 400, 'identifier')


def test_the_list_is_searched_filtered_and_paged(app, auth_client):
    for i in range(3):
        add_device(app, f'C02LIST{i}', name=f'phone {i}', enabled=i != 1)
    page = _data(auth_client.get(f'{URL}?per_page=2&sort_by=name&sort_order=asc'))
    assert [d['name'] for d in page['items']] == ['phone 0', 'phone 1'] and page['meta']['total'] == 3
    assert page['items'][0]['last_certificate_id'] is None
    assert [d['identifier'] for d in _data(auth_client.get(f'{URL}?search=list2'))['items']] == ['C02LIST2']
    assert _data(auth_client.get(f'{URL}?search=%25'))['meta']['total'] == 0
    meta = _data(auth_client.get(f'{URL}?enabled=false&search=list'))['meta']
    # Each state counted whatever the state asked for
    assert (meta['total'], meta['states']) == (1, {'enabled': 2, 'disabled': 1})


def test_a_viewer_has_no_access(app, viewer_client, ca):
    _identifier, device_id = add_device(app)
    answers = [viewer_client.get(URL), viewer_client.get(f'{URL}/{device_id}'), viewer_client.get(f'{URL}/settings'),
               viewer_client.post(URL, json={'identifier': 'A', 'name': 'x'}),
               viewer_client.patch(f'{URL}/{device_id}', json={'enabled': False}),
               viewer_client.delete(f'{URL}/{device_id}'),
               viewer_client.patch(f'{URL}/settings', json={'enabled': True, 'issuing_ca_id': ca['id']}),
               viewer_client.post(f'{URL}/import', data={'file': (io.BytesIO(b'identifier,name\nA,x'), 'd.csv')})]
    assert [a.status_code for a in answers] == [403] * 8


# --- the import ------------------------------------------------------------------------------

def test_a_removal_holds_the_entry_before_it_reads_the_certificates(app, auth_client, monkeypatch, tmp_path):
    """A signature starting as the certificates are read waits: none can be stored between the
    answer that names them and the end of the removal."""
    from sqlalchemy.exc import OperationalError
    from tests.test_unique_subject import _database_on_two_connections
    read, blocked = registry.valid_certificates, []

    def a_signature_starts(device):
        with db.engine.connect() as other:
            other.execute(db.text('PRAGMA busy_timeout = 200' if other.dialect.name == 'sqlite'
                                  else "SET lock_timeout = '200ms'"))
            try:  # the first statement of claim_for_issuance
                other.execute(db.text('UPDATE acme_devices SET last_issued_at = created_at WHERE id = :id'),
                              {'id': device_id})
            except OperationalError:
                blocked.append(True)
            other.rollback()
            other.invalidate()  # its timeout goes with it
        return read(device)
    with _database_on_two_connections(app, tmp_path / 'removal.db'):
        _identifier, device_id = add_device(app)
        monkeypatch.setattr(registry, 'valid_certificates', a_signature_starts)
        assert auth_client.delete(f'{URL}/{device_id}').status_code == 200
        with app.app_context():
            assert db.session.get(AcmeDevice, device_id) is None
    assert blocked == [True]


def _import(auth_client, raw):
    raw = raw if isinstance(raw, bytes) else raw.encode()
    return auth_client.post(f'{URL}/import', data={'file': (io.BytesIO(raw), 'devices.csv')},
                            content_type='multipart/form-data')


def test_a_csv_is_imported(app, auth_client):
    add_device(app, 'C02HERE', name='kept')
    text = ('\ufeffIdentifier;Name;san_email;san_dns\r\n C02one ;alice;alice@example.test;a.example.test b.example.test\r\n'
            '\r\nC02HERE;taken;;\r\nC0/2;slash;;\r\nC02two;;;\r\nC02one;twice;;\r\nC02three;carol;;\r\n')
    done = _data(_import(auth_client, text))
    assert (done['imported'], done['skipped']) == (2, 4)
    assert [e['line'] for e in done['errors']] == [4, 5, 6, 7]
    with app.app_context():
        rows = {d.identifier: d for d in AcmeDevice.query}
        assert sorted(rows) == ['C02HERE', 'C02one', 'C02three'] and rows['C02HERE'].name == 'kept'
        assert rows['C02one'].dns_names == ['a.example.test', 'b.example.test']
        assert rows['C02one'].emails == ['alice@example.test'] and rows['C02one'].enabled is True


def test_a_csv_name_is_measured_in_bytes(app, auth_client):
    done = _data(_import(auth_client, f"identifier,name\nC02A,{'é' * 33}\nC02B,{'é' * 32}\n"))
    assert (done['imported'], [e['line'] for e in done['errors']]) == (1, [2])
    assert '64 bytes' in done['errors'][0]['error']


@pytest.mark.parametrize('raw, match', [
    (b'', 'first line'), (b'serial,name\nA,x', 'first line'), (b'\xff\xfe\x00', 'UTF-8'),
    (b'identifier,name\n' + b'x' * registry.MAX_CSV_BYTES, 'at most 1024 KB'),
    (b'identifier,name\n"' + b'x' * 200000 + b'",y', 'not a readable CSV'),
    (b'identifier,name\n' + b''.join(b'D%d,x\n' % i for i in range(registry.MAX_CSV_ROWS + 1)), 'at most 5000'),
])
def test_a_csv_that_is_refused_imports_nothing(app, auth_client, raw, match):
    answer = _import(auth_client, raw)
    assert answer.status_code == 400 and match in answer.get_json()['message']
    with app.app_context():
        assert AcmeDevice.query.count() == 0


def test_an_import_without_a_file(auth_client):
    assert auth_client.post(f'{URL}/import', data={}).status_code == 400


# --- the settings ----------------------------------------------------------------------------

def test_the_service_is_off_by_default(auth_client):
    found = _data(auth_client.get(f'{URL}/settings'))
    assert (found['enabled'], found['issuing_ca_id'], found['profile'], found['identifier_in_san']) == (
        False, None, '', False)
    assert found['directory_url'].endswith('/acme/device/directory') and found['problem']


def test_it_is_turned_on_with_a_ca_only(app, auth_client, ca):
    _field(auth_client.patch(f'{URL}/settings', json={'enabled': True}), 400, 'issuing_ca_id')
    assert auth_client.patch(f'{URL}/settings', json={'issuing_ca_id': 999999}).status_code == 404
    found = _data(auth_client.patch(f'{URL}/settings', json={
        'enabled': True, 'issuing_ca_id': ca['id'], 'identifier_in_san': True}))
    assert (found['enabled'], found['issuing_ca_id'], found['identifier_in_san'], found['problem']) == (
        True, ca['id'], True, None)
    # Chosen by its refid as well; removed while on: refused
    _data(auth_client.patch(f'{URL}/settings', json={'issuing_ca_id': ca['refid']}))
    _field(auth_client.patch(f'{URL}/settings', json={'issuing_ca_id': None}), 400, 'issuing_ca_id')
    assert _data(auth_client.patch(f'{URL}/settings', json={'enabled': False}))['enabled'] is False


@pytest.mark.parametrize('version', ['3.11', '3.11.2', None])
def test_it_is_not_turned_on_beside_an_older_node(app, auth_client, ca, version):
    configure(app, ca['id'], enabled=False)
    with running_node(app, version) as node:
        refused = auth_client.patch(f'{URL}/settings', json={'enabled': True})
        assert refused.status_code == 409 and node in refused.get_json()['message']
        assert refused.get_json()['details'] == {'nodes': [node], 'version': '3.12'}
        found = _data(auth_client.get(f'{URL}/settings'))
        assert found['enabled'] is False
        assert {'code': 'older_nodes', 'nodes': node, 'version': '3.12'} in found['warnings']
        # The other settings are free, and turning it off always is
        _data(auth_client.patch(f'{URL}/settings', json={'identifier_in_san': True}))
        configure(app, ca['id'])
        assert _data(auth_client.patch(f'{URL}/settings', json={'enabled': False}))['enabled'] is False


@pytest.mark.parametrize('version', ['3.12-dev', '3.12-rc1', '3.12', '3.13'])
def test_it_is_turned_on_beside_an_updated_node(app, auth_client, ca, version):
    with running_node(app, version):
        found = _data(auth_client.patch(f'{URL}/settings', json={'enabled': True, 'issuing_ca_id': ca['id']}))
        assert found['enabled'] and 'older_nodes' not in {w['code'] for w in found['warnings']}


@pytest.mark.parametrize('column', ['cabf_mode', 'offline'])
def test_a_ca_that_cannot_issue_them_is_refused(app, auth_client, ca, column):
    with app.app_context():
        setattr(db.session.get(CA, ca['id']), column, True)
        db.session.commit()
    try:
        _field(auth_client.patch(f'{URL}/settings', json={'issuing_ca_id': ca['id']}), 400, 'issuing_ca_id')
    finally:
        with app.app_context():
            setattr(db.session.get(CA, ca['id']), column, False)
            db.session.commit()


@pytest.fixture
def profiles(app):
    """Two ACME profiles, one of them on a server-only template."""
    from models.certificate_template import CertificateTemplate
    with app.app_context():
        row = SystemConfig.query.filter_by(key='acme_profiles').first()
        before = row.value if row else None
        template = CertificateTemplate(name='device server only', template_type='custom', extensions_template=json.dumps(
            {'key_usage': ['digitalSignature'], 'extended_key_usage': ['serverAuth']}))
        db.session.add(template)
        db.session.flush()
        if row is None:
            row = SystemConfig(key='acme_profiles')
            db.session.add(row)
        row.value = json.dumps({'phones': {'validity_days': 30}, 'servers': {'template_id': template.id}})
        db.session.commit()
        template_id = template.id
    yield
    with app.app_context():
        row = SystemConfig.query.filter_by(key='acme_profiles').one()
        if before is None:
            db.session.delete(row)
        else:
            row.value = before
        db.session.delete(db.session.get(CertificateTemplate, template_id))
        db.session.commit()


def test_a_profile_must_grant_client_authentication(auth_client, profiles):
    _field(auth_client.patch(f'{URL}/settings', json={'profile': 'servers'}), 400, 'profile')
    _field(auth_client.patch(f'{URL}/settings', json={'profile': 'nowhere'}), 400, 'profile')
    assert _data(auth_client.patch(f'{URL}/settings', json={'profile': 'phones'}))['profile'] == 'phones'


def test_a_profile_in_use_is_not_removed(auth_client, profiles):
    _data(auth_client.patch(f'{URL}/settings', json={'profile': 'phones'}))
    answer = auth_client.patch('/api/v2/acme/settings', json={'profiles': {'other': {'validity_days': 30}}})
    assert answer.status_code == 409 and 'phones' in answer.get_json()['message']


def test_the_warnings(app, auth_client, ca, monkeypatch):
    configure(app, ca['id'])
    codes = lambda: {w['code'] for w in _data(auth_client.get(f'{URL}/settings'))['warnings']}  # noqa: E731
    assert not codes() & {'approval_policy', 'ca_post_quantum'}
    with approval_policy(app, ca['id'], 'four eyes'):
        found = _data(auth_client.get(f'{URL}/settings'))['warnings']
        assert {'code': 'approval_policy', 'policy': 'four eyes'} in found
    monkeypatch.setattr(CA, 'key_type', property(lambda _self: 'ML-DSA-65'))
    assert 'ca_post_quantum' in codes()


def test_the_issuing_ca_of_the_devices_is_not_deleted(app, auth_client, create_ca):
    chosen = create_ca(cn='Device Issuer In Use')
    configure(app, chosen['id'])
    refused = auth_client.delete(f"/api/v2/cas/{chosen['id']}")
    assert refused.status_code in (400, 409) and 'ACME device certificates' in refused.get_json()['message']
    clear(app)


def test_the_cabf_mode_warns_of_the_devices(app, ca):
    from services.cabf.bindings import binding_findings
    configure(app, ca['id'])
    with app.app_context():
        found = binding_findings(db.session.get(CA, ca['id']))
    assert 'cabf.bound_acme_devices' in {f['code'] if isinstance(f, dict) else f.code for f in found if f}


# --- the accounts ----------------------------------------------------------------------------

def test_the_accounts_list_shows_the_mark(app, auth_client, ca):
    configure(app, ca['id'])
    client = Client(app.test_client())
    rows = _data(auth_client.get('/api/v2/acme/accounts'))
    marks = {r['account_id']: r['device_attestation'] for r in rows}
    assert marks[client.account_id] is True


def test_an_unused_device_account_is_purged_after_a_day(app, ca):
    from services.acme.order_purge import purge_unused_device_accounts
    configure(app, ca['id'])
    unused, recent, ordering = (Client(app.test_client()) for _ in range(3))
    ordinary = Client(app.test_client(), '/acme/new-account')
    ordering.order('C02SOME')
    with app.app_context():
        for one in (unused, ordering, ordinary):
            AcmeAccount.query.filter_by(account_id=one.account_id).one().created_at = utc_now() - timedelta(days=2)
        db.session.commit()
        purge_unused_device_accounts()
        left = {a.account_id for a in AcmeAccount.query}
    assert unused.account_id not in left
    assert {recent.account_id, ordering.account_id, ordinary.account_id} <= left


def test_the_purge_empties_a_backlog_in_short_transactions(app, ca, monkeypatch):
    from sqlalchemy import event
    from services.acme import order_purge
    configure(app, ca['id'])
    clients = [Client(app.test_client()) for _ in range(5)]
    for one in clients:
        one.order('C02SOME')
    names = {one.account_id for one in clients}
    commits = []

    def committed(session):
        commits.append(session)
    with app.app_context():
        for account in AcmeAccount.query.filter(AcmeAccount.account_id.in_(names)):
            account.created_at = utc_now() - timedelta(days=8)
            for order in account.orders:
                order.expires = utc_now() - timedelta(days=1)
        db.session.commit()
        event.listen(db.session, 'after_commit', committed)
        try:
            assert order_purge.purge_expired_orders(limit=2)['orders'] >= 5 and len(commits) >= 3
            assert order_purge.purge_unused_device_accounts(limit=2, passes=1) == 2
            assert order_purge.purge_unused_device_accounts(limit=2) >= 3
        finally:
            event.remove(db.session, 'after_commit', committed)
        assert not names & {a.account_id for a in AcmeAccount.query}


def test_a_purge_ends_at_its_last_pass(app, ca):
    from services.acme import order_purge
    configure(app, ca['id'])
    one = Client(app.test_client())
    with app.app_context():
        order_purge.purge_expired_orders()  # what other tests left
    for _ in range(4):
        one.order('C02SOME')
    with app.app_context():
        AcmeOrder.query.filter_by(account_id=one.account_id).update({'expires': utc_now() - timedelta(days=1)})
        db.session.commit()
        assert order_purge.purge_expired_orders(limit=1, passes=3)['orders'] == 3
        assert order_purge.purge_expired_orders(limit=1)['orders'] == 1


# --- backup ----------------------------------------------------------------------------------

def _restore(app, raw, **options):
    from services.backup.backup_service import BackupService
    with app.app_context():
        return BackupService().restore_backup(raw, 'Device-Backup-Pass-1', **options)


def test_a_backup_carries_the_devices_the_marks_and_the_settings(app, auth_client, ca):
    from services.backup.backup_service import BackupService
    configure(app, ca['id'], identifier_in_san=True)
    marked = Client(app.test_client())
    identifier, _id = add_device(app, san_dns=['a.example.test'])
    with app.app_context():
        raw = BackupService().create_backup('Device-Backup-Pass-1')
        refid = db.session.get(CA, ca['id']).refid
    clear(app)
    _restore(app, raw, mode='merge')
    with app.app_context():
        rows = {d.identifier: d for d in AcmeDevice.query}
        assert rows[identifier].dns_names == ['a.example.test'] and rows[identifier].enabled is True
        assert AcmeAccount.query.filter_by(account_id=marked.account_id).one().device_attestation is True
        found = config.load()
        assert (found.enabled, found.ca_refid, found.identifier_in_san) == (True, refid, True)
        assert AcmeOrder.query.filter_by(account_id=marked.account_id).count() == 0


def test_an_archive_without_the_mark_does_not_turn_a_device_account_into_an_ordinary_one(app, ca):
    from services.backup.backup_service import BackupService
    configure(app, ca['id'])
    marked = Client(app.test_client())

    def mark(value):
        with app.app_context():
            AcmeAccount.query.filter_by(account_id=marked.account_id).one().device_attestation = value
            db.session.commit()
    mark(False)
    with app.app_context():
        raw = BackupService().create_backup('Device-Backup-Pass-1')
    mark(True)
    _restore(app, raw, mode='merge')
    with app.app_context():
        assert AcmeAccount.query.filter_by(account_id=marked.account_id).one().device_attestation is True
