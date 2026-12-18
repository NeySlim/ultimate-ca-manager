"""The OPNsense import lands on what UCM already holds (#504).

A CA waiting here for its certificate is completed by the appliance's row,
found by its key; a CA or a certificate already held is not stored twice;
a certificate issued for a CSR pending here completes that request (#341).
"""
import base64
import uuid

import pytest
from cryptography import x509
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from tests.test_opnsense_import import _Session
from tests.test_smart_import_pending_ca import _cas_holding, _cert, _external_root, _gen, _pem, _pending, _row

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')

IMPORT = '/api/v2/import/opnsense/import'


def _b64(text):
    return base64.b64encode(text.encode() if isinstance(text, str) else text).decode()


def _key_pem(key):
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption())


def _ca_row(cert, descr, key=None, refid=None):
    row = {'uuid': str(uuid.uuid4()), 'refid': refid or uuid.uuid4().hex[:13], 'descr': descr,
           'crt': _b64(_pem(cert)), 'serial': '1'}
    if key is not None:
        row['prv'] = _b64(_key_pem(key))
    return row


def _cert_row(cert, descr, caref=None):
    return {'uuid': str(uuid.uuid4()), 'refid': uuid.uuid4().hex[:13], 'descr': descr,
            'crt': _b64(_pem(cert)), 'caref': caref, 'cert_type': 'server_cert'}


def _post(client, monkeypatch, ca_rows, cert_rows=()):
    from api.v2 import import_opnsense
    monkeypatch.setattr(import_opnsense, 'create_session',
                        lambda verify_ssl=True: _Session(list(ca_rows), list(cert_rows)))
    return client.post(IMPORT, json={'host': '192.0.2.10', 'port': 443, 'api_key': 'k', 'api_secret': 's',
                                     'verify_ssl': False, 'items': []})


def _import(client, monkeypatch, ca_rows, cert_rows=()):
    r = _post(client, monkeypatch, ca_rows, cert_rows)
    assert r.status_code == 200, r.data
    data = r.get_json()['data']
    _same_texts(data)
    return data


def _same_texts(data):
    """errors and messages tell the same messages, one typed entry per text, in the same order."""
    assert [m['text'] for m in data['messages']] == data['errors'], data


def _typed(data, needle):
    """The one typed entry whose text holds *needle*, as (kind, type, code, held)."""
    [entry] = [m for m in data['messages'] if needle in m['text']]
    return entry['kind'], entry['type'], entry['code'], entry['held']


def _spki(cert):
    return cert.public_key().public_bytes(serialization.Encoding.DER,
                                          serialization.PublicFormat.SubjectPublicKeyInfo)


def _cas_of_key(app, cert):
    """Ids of the CAs whose stored certificate has *cert*'s public key."""
    with app.app_context():
        from models import CA
        out = []
        for row in CA.query.all():
            if not row.crt:
                continue
            held = x509.load_pem_x509_certificate(base64.b64decode(row.crt))
            try:
                same = _spki(held) == _spki(cert)
            except UnsupportedAlgorithm:  # a GOST root another test of the module stored
                continue
            if same:
                out.append(row.id)
        return out


def _certs_holding(app, cert):
    der = cert.public_bytes(serialization.Encoding.DER)
    with app.app_context():
        from models import Certificate
        out = []
        for row in Certificate.query.filter_by(serial_number=str(cert.serial_number)).all():
            if row.crt and x509.load_pem_x509_certificate(base64.b64decode(row.crt)).public_bytes(
                    serialization.Encoding.DER) == der:
                out.append((row.id, row.caref))
        return out


def _refid(app, ca_id):
    with app.app_context():
        from models import db, CA
        return db.session.get(CA, ca_id).refid


class TestPendingCaCompleted:
    def test_a_ca_created_by_the_external_csr_route_is_completed(self, app, auth_client, monkeypatch, caplog):
        from tests.test_ca_external_csr import _create_external, _make_external_root, _sign_csr_as_external_root
        root_key, root = _make_external_root(f'OPN Ext Root {uuid.uuid4().hex[:6]}')
        created = _create_external(auth_client, cn=f'OPN Pending {uuid.uuid4().hex[:6]}')
        signed = x509.load_pem_x509_certificate(
            _sign_csr_as_external_root(created['csr_pem'], root_key, root).encode())

        with caplog.at_level('INFO', logger='api.v2.import_opnsense'):
            data = _import(auth_client, monkeypatch, [_ca_row(signed, 'Pending on the appliance')])

        assert data['imported']['cas'] == 0 and data['cas_completed'] == 1, data
        assert any('OpnSense import complete' in m and '1 pending CAs completed' in m for m in caplog.messages)
        assert _cas_of_key(app, signed) == [created['id']]
        assert _row(app, created['id'])['csr'] is None
        with app.app_context():
            from models import AuditLog
            assert AuditLog.query.filter_by(action='ca_certificate_installed',
                                            resource_id=str(created['id'])).count() == 1

    def test_a_leaf_naming_the_appliance_refid_lands_on_the_completed_ca(self, app, auth_client, monkeypatch):
        root, root_key = _external_root('OPN Leaf 504')
        key = _gen()
        pending_id = _pending(app, 'OPN Pending Leaf 504', key)
        signed = _cert('OPN Pending Leaf 504', key, issuer_cert=root, signer=root_key)
        leaf = _cert('opn-leaf-504.example.test', _gen(), issuer_cert=signed, signer=key, ca=False)
        ca_row = _ca_row(signed, 'appliance copy')

        data = _import(auth_client, monkeypatch, [ca_row], [_cert_row(leaf, 'leaf', caref=ca_row['refid'])])

        assert data['cas_completed'] == 1 and data['imported'] == {'cas': 0, 'certificates': 1}, data
        assert _certs_holding(app, leaf) == [(_certs_holding(app, leaf)[0][0], _refid(app, pending_id))]
        assert _cas_of_key(app, signed) == [pending_id]

    def test_a_renewal_of_a_ca_imported_under_the_same_refid_is_installed(self, app, auth_client, monkeypatch):
        """The refid match does not skip a CA waiting for this certificate."""
        from tests.test_smart_import_pending_ca import _renewing
        root, root_key = _external_root('OPN Renew 504')
        key = _gen()
        current = _cert('OPN Renew 504', key, issuer_cert=root, signer=root_key, start=10)
        ca_id = _renewing(app, 'OPN Renew 504', current, key)
        renewed = _cert('OPN Renew 504', key, issuer_cert=root, signer=root_key, days=400)

        data = _import(auth_client, monkeypatch, [_ca_row(renewed, 'renewed', refid=_refid(app, ca_id))])

        assert data['cas_completed'] == 1, data
        assert _row(app, ca_id)['serial_number'] == str(renewed.serial_number)

    def test_a_matching_key_is_stored_on_a_pending_ca_without_one(self, app, auth_client, monkeypatch):
        root, root_key = _external_root('OPN Key 504')
        key = _gen()
        pending_id = _pending(app, 'OPN Key 504', key, prv=False)
        signed = _cert('OPN Key 504', key, issuer_cert=root, signer=root_key)

        data = _import(auth_client, monkeypatch, [_ca_row(signed, 'with key', key=key)])

        assert data['cas_completed'] == 1 and data['imported']['cas'] == 0, data
        assert _row(app, pending_id)['prv'] and _cas_of_key(app, signed) == [pending_id]

    @pytest.mark.parametrize('bad', ['other', 'other beside its own', 'weak'])
    def test_a_wrong_or_weak_key_refuses_the_row(self, app, auth_client, monkeypatch, bad):
        root, root_key = _external_root(f'OPN Bad Key {bad}')
        key = rsa.generate_private_key(65537, 1024) if bad == 'weak' else _gen()
        own_key = bad == 'other beside its own'
        pending_id = _pending(app, f'OPN Bad Key {bad}', key, prv=own_key)
        signed = _cert(f'OPN Bad Key {bad}', key, issuer_cert=root, signer=root_key)
        carried = key if bad == 'weak' else _gen()

        data = _import(auth_client, monkeypatch, [_ca_row(signed, f'bad {bad}', key=carried)])

        assert data['cas_completed'] == 0 and data['imported']['cas'] == 0, data
        assert any(f'bad {bad}' in e for e in data['errors']), data
        code = 'pending_weak_key' if bad == 'weak' else 'pending_key_mismatch'
        assert _typed(data, f'bad {bad}') == ('refused', 'ca', code, None), data
        [entry] = data['messages']
        assert entry['name'] == f'bad {bad}' and entry['params']['target'] == f'OPN Bad Key {bad}', entry
        assert _cas_of_key(app, signed) == []
        row = _row(app, pending_id)
        assert row['crt'] == '' and bool(row['prv']) is own_key and row['csr']

    def test_two_pending_cas_of_the_key_refuse_the_row(self, app, auth_client, monkeypatch):
        root, root_key = _external_root('OPN Twins 504')
        key = _gen()
        first = _pending(app, 'OPN Twin 504', key)
        second = _pending(app, 'OPN Twin 504', key, descr='OPN Twin 504 bis')
        signed = _cert('OPN Twin 504', key, issuer_cert=root, signer=root_key)

        data = _import(auth_client, monkeypatch, [_ca_row(signed, 'twin')])

        assert data['cas_completed'] == 0 and data['imported']['cas'] == 0, data
        assert any('cannot be determined' in e for e in data['errors']), data
        assert _typed(data, 'cannot be determined') == ('refused', 'ca', 'ambiguous_target', None), data
        assert _cas_of_key(app, signed) == []
        assert _row(app, first)['crt'] == '' and _row(app, second)['crt'] == ''

    def test_a_refused_completion_leaves_the_other_rows_imported(self, app, auth_client, monkeypatch):
        """The refused row rolls back to its savepoint, nothing more."""
        from services import import_service
        root, root_key = _external_root('OPN Partial 504')
        key = _gen()
        pending_id = _pending(app, 'OPN Partial 504', key, descr='OPN Partial Name 504')
        signed = _cert('OPN Partial 504', key, issuer_cert=root, signer=root_key)
        other_root, _ = _external_root('OPN Partial Other 504')
        real = import_service.install_on_pending_ca

        def refused(ca, *args, **kwargs):
            ca.descr = 'renamed before the refusal'
            real(ca, *args, **kwargs)
            raise import_service.LaterCertificateHeld('refused late')
        monkeypatch.setattr(import_service, 'install_on_pending_ca', refused)

        data = _import(auth_client, monkeypatch, [_ca_row(other_root, 'other root'), _ca_row(signed, 'late')])

        assert data['imported']['cas'] == 1 and data['cas_completed'] == 0, data
        assert any('refused late' in e for e in data['errors']), data
        assert _typed(data, 'refused late') == ('refused', 'ca', 'pending_later_held', None), data
        [entry] = data['messages']
        assert entry['params'] == {'target': 'OPN Partial Name 504', 'reason': 'refused late'}, entry
        row = _row(app, pending_id)
        assert row['crt'] == '' and row['csr'] and row['serial_number'] is None
        with app.app_context():
            from models import db, CA
            assert db.session.get(CA, pending_id).descr == 'OPN Partial Name 504'
        assert len(_cas_holding(app, other_root)) == 1


    @pytest.mark.parametrize('pending_first', [True, False])
    def test_a_completed_ca_is_linked_under_a_parent_the_same_import_creates(
            self, app, auth_client, monkeypatch, pending_first):
        """The rows that are not self-signed come in any order: the completed CA is chained either way.
        [False] is the control case (parent row first, chained at completion): it proves nothing alone."""
        import builtins
        from api.v2 import import_opnsense
        tag = uuid.uuid4().hex[:6]
        root, root_key = _external_root(f'OPN Order {tag}')
        int_key, key = _gen(), _gen()
        # The issuer DN carries the flag's own text: only the flag itself is rewritten
        inter = _cert(f'OPN Order Int, chained: False, renewal: {tag}', int_key, issuer_cert=root, signer=root_key)
        pending_id = _pending(app, f'OPN Order Sub {tag}', key)
        signed = _cert(f'OPN Order Sub {tag}', key, issuer_cert=inter, signer=int_key)
        root_row, int_row, sub_row = (_ca_row(root, f'root {tag}'), _ca_row(inter, f'int {tag}'),
                                      _ca_row(signed, f'sub {tag}'))
        rank = [sub_row['uuid'], int_row['uuid']] if pending_first else [int_row['uuid'], sub_row['uuid']]
        monkeypatch.setattr(import_opnsense, 'sorted', lambda ids, key: builtins.sorted(
            builtins.sorted(ids, key=lambda i: rank.index(i) if i in rank else -1), key=key), raising=False)

        data = _import(auth_client, monkeypatch, [root_row, int_row, sub_row])

        assert data['imported']['cas'] == 2 and data['cas_completed'] == 1, data
        assert _row(app, pending_id)['caref'] == int_row['refid']
        # Chained in the end: no missing-parent warning, and the audit says so
        assert not [e for e in data['errors'] if 'Issuing CA' in e], data
        with app.app_context():
            from models.audit_log import AuditLog
            [entry] = AuditLog.query.filter_by(action='ca_certificate_installed', resource_id=str(pending_id)).all()
            assert entry.details.endswith('chained: True, renewal: False)'), entry.details
            assert 'Int\\, chained: False\\, renewal: ' in entry.details, entry.details

    def test_a_signature_warning_is_dropped_once_chained_in_the_batch(self, app, auth_client, monkeypatch):
        """A CA of the issuer's name but another key fails the signature check at completion; the parent
        created later in the batch chains it by signature, so that warning is void."""
        import builtins
        from api.v2 import import_opnsense
        tag = uuid.uuid4().hex[:6]
        root, root_key = _external_root(f'OPN Sig {tag}')
        int_key, key = _gen(), _gen()
        inter = _cert(f'OPN Sig Int {tag}', int_key, issuer_cert=root, signer=root_key)
        decoy = _cert(f'OPN Sig Int {tag}', _gen())
        r = auth_client.post('/api/v2/import/execute', json={'content': _pem(decoy), 'options': {'import_cas': True}})
        assert r.status_code == 200, r.data
        pending_id = _pending(app, f'OPN Sig Sub {tag}', key)
        signed = _cert(f'OPN Sig Sub {tag}', key, issuer_cert=inter, signer=int_key)
        root_row, int_row, sub_row = (_ca_row(root, f'root {tag}'), _ca_row(inter, f'int {tag}'),
                                      _ca_row(signed, f'sub {tag}'))
        rank = [sub_row['uuid'], int_row['uuid']]
        monkeypatch.setattr(import_opnsense, 'sorted', lambda ids, key: builtins.sorted(
            builtins.sorted(ids, key=lambda i: rank.index(i) if i in rank else -1), key=key), raising=False)

        data = _import(auth_client, monkeypatch, [root_row, int_row, sub_row])

        assert data['cas_completed'] == 1, data
        assert _row(app, pending_id)['caref'] == int_row['refid']
        assert not [e for e in data['errors'] if 'signature verification failed' in e], data

    def test_a_renewal_chained_after_the_batch_does_not_inherit_the_mode(self, app, auth_client, monkeypatch):
        """Only a CA that was pending flows down the CA/Browser Forum mode, as complete_external_ca does."""
        import builtins
        from api.v2 import import_opnsense
        from tests.test_smart_import_pending_ca import _renewing
        tag = uuid.uuid4().hex[:6]
        root, root_key = _external_root(f'OPN Cabf {tag}')
        r = auth_client.post('/api/v2/import/execute', json={'content': _pem(root), 'options': {'import_cas': True}})
        assert r.status_code == 200, r.data
        [root_id] = _cas_holding(app, root)
        with app.app_context():
            from models import db, CA
            db.session.get(CA, root_id).cabf_mode = True
            db.session.commit()
        int_key, key = _gen(), _gen()
        inter = _cert(f'OPN Cabf Int {tag}', int_key, issuer_cert=root, signer=root_key)
        current = _cert(f'OPN Cabf Sub {tag}', key, issuer_cert=inter, signer=int_key, start=10)
        ca_id = _renewing(app, f'OPN Cabf Sub {tag}', current, key)
        renewed = _cert(f'OPN Cabf Sub {tag}', key, issuer_cert=inter, signer=int_key, days=400)
        int_row, sub_row = _ca_row(inter, f'int {tag}'), _ca_row(renewed, f'sub {tag}')
        rank = [sub_row['uuid'], int_row['uuid']]
        monkeypatch.setattr(import_opnsense, 'sorted', lambda ids, key: builtins.sorted(
            builtins.sorted(ids, key=lambda i: rank.index(i) if i in rank else -1), key=key), raising=False)

        data = _import(auth_client, monkeypatch, [int_row, sub_row])

        assert data['imported']['cas'] == 1 and data['cas_completed'] == 1, data
        row = _row(app, ca_id)
        assert row['caref'] == int_row['refid'] and row['serial_number'] == str(renewed.serial_number)
        with app.app_context():
            from models import db, CA
            assert db.session.get(CA, ca_id).cabf_mode is not True

    def test_a_completed_ca_left_without_parent_is_reported_once(self, app, auth_client, monkeypatch):
        """Its completion warning names the unverifiable parent; unverifiable_parents does not repeat it."""
        from tests.test_ca_parent_confirmation import _gost_pem, _serial
        tag, ski = uuid.uuid4().hex[:6], uuid.uuid4().bytes
        root_pem = _gost_pem(f'OPN Gost Root {tag}', serial=_serial(), ski=ski)
        r = auth_client.post('/api/v2/cas/import', data={'pem_content': root_pem},
                             content_type='multipart/form-data')
        assert r.status_code in (200, 201), r.data
        key = _gen()
        pending_id = _pending(app, f'OPN Gost Sub {tag}', key)
        signed = x509.load_pem_x509_certificate(_gost_pem(
            f'OPN Gost Sub {tag}', f'OPN Gost Root {tag}', serial=_serial(), aki=ski, key=key).encode())

        data = _import(auth_client, monkeypatch, [_ca_row(signed, f'gost sub {tag}')])

        assert data['cas_completed'] == 1, data
        assert _row(app, pending_id)['caref'] is None
        named = [e for e in data['errors'] if f'OPN Gost Root {tag}' in e]
        assert len(named) == 1, data
        assert _typed(data, f'OPN Gost Root {tag}') == ('note', 'ca', 'completion_warning', None), data
        [entry] = [m for m in data['messages'] if f'OPN Gost Root {tag}' in m['text']]
        assert entry['name'] == f'gost sub {tag}' and f'OPN Gost Root {tag}' in entry['params']['reason'], entry
        assert data['unverifiable_parents'] == [], data


    def test_a_parent_proposed_by_the_batch_replaces_the_not_found_warning(self, app, auth_client, monkeypatch):
        """Completed before an unverifiable parent of the batch: no "not found", one notice."""
        import builtins
        from api.v2 import import_opnsense
        from tests.test_ca_parent_confirmation import _gost_pem, _serial
        tag, ski = uuid.uuid4().hex[:6], uuid.uuid4().bytes
        parent = x509.load_pem_x509_certificate(_gost_pem(
            f'OPN Gost Int {tag}', f'OPN Gost Elsewhere {tag}', serial=_serial(), ski=ski, gost_key=True).encode())
        key = _gen()
        pending_id = _pending(app, f'OPN Gost Late {tag}', key)
        signed = x509.load_pem_x509_certificate(_gost_pem(
            f'OPN Gost Late {tag}', f'OPN Gost Int {tag}', serial=_serial(), aki=ski, key=key).encode())
        int_row, sub_row = _ca_row(parent, f'gost int {tag}'), _ca_row(signed, f'gost late {tag}')
        rank = [sub_row['uuid'], int_row['uuid']]
        monkeypatch.setattr(import_opnsense, 'sorted', lambda ids, key: builtins.sorted(
            builtins.sorted(ids, key=lambda i: rank.index(i) if i in rank else -1), key=key), raising=False)

        data = _import(auth_client, monkeypatch, [int_row, sub_row])

        assert data['imported']['cas'] == 1 and data['cas_completed'] == 1, data
        assert _row(app, pending_id)['caref'] is None
        assert not [e for e in data['errors'] if 'Issuing CA' in e], data
        [notice] = data['unverifiable_parents']
        assert notice['ca_id'] == pending_id and notice['candidate']['name'] == f'gost int {tag}', notice

    @pytest.mark.parametrize('homonyms', [True, False])
    def test_only_the_chained_ca_loses_its_not_found_warning(self, app, auth_client, monkeypatch, homonyms):
        """Two completed CAs, one chained by the batch: the other keeps its warning, same name or not."""
        import builtins
        from api.v2 import import_opnsense
        tag = uuid.uuid4().hex[:6]
        root, root_key = _external_root(f'OPN Twin {tag}')
        other_root, other_key = _external_root(f'OPN Twin Other {tag}')
        int_key, key_a, key_b = _gen(), _gen(), _gen()
        inter = _cert(f'OPN Twin Int {tag}', int_key, issuer_cert=root, signer=root_key)
        a_id = _pending(app, f'OPN Twin A {tag}', key_a, descr=f'OPN Twin {tag}')
        b_id = _pending(app, f'OPN Twin B {tag}', key_b, descr=f'OPN Twin {tag}' if homonyms else None)
        a_row = _ca_row(_cert(f'OPN Twin A {tag}', key_a, issuer_cert=inter, signer=int_key), f'a {tag}')
        b_row = _ca_row(_cert(f'OPN Twin B {tag}', key_b, issuer_cert=other_root, signer=other_key), f'b {tag}')
        int_row = _ca_row(inter, f'int {tag}')
        rank = [a_row['uuid'], b_row['uuid'], int_row['uuid']]
        monkeypatch.setattr(import_opnsense, 'sorted', lambda ids, key: builtins.sorted(
            builtins.sorted(ids, key=lambda i: rank.index(i) if i in rank else -1), key=key), raising=False)

        data = _import(auth_client, monkeypatch, [int_row, a_row, b_row])

        assert data['imported']['cas'] == 1 and data['cas_completed'] == 2, data
        assert _row(app, a_id)['caref'] == int_row['refid'] and _row(app, b_id)['caref'] is None
        [kept] = [m for m in data['messages'] if 'Issuing CA not found' in m['text']]
        assert kept['name'] == f'b {tag}', kept

class TestScope:
    def test_a_pending_ca_outside_the_write_scope_is_neither_completed_nor_named(
            self, app, auth_client, monkeypatch):
        from api.v2 import import_opnsense
        root, root_key = _external_root('OPN Scope 504')
        key = _gen()
        pending_id = _pending(app, 'OPN Scope 504', key, descr='OPN Hidden Pending 504')
        signed = _cert('OPN Scope 504', key, issuer_cert=root, signer=root_key)
        monkeypatch.setattr(import_opnsense, 'scope_of', lambda perm: frozenset({pending_id + 100000}))
        monkeypatch.setattr(import_opnsense, 'read_scope_of', lambda perm: frozenset({pending_id + 100000}))

        r = _post(auth_client, monkeypatch, [_ca_row(signed, 'scoped')])

        assert r.status_code == 200, r.data
        assert r.get_json()['data']['cas_completed'] == 0
        assert b'OPN Hidden Pending 504' not in r.data
        assert _row(app, pending_id)['crt'] == ''

    def test_the_route_refuses_a_holder_of_write_cas_on_some_cas(self, app, monkeypatch):
        from tests.ca_scope_support import World
        world = World(app)
        try:
            other = world.ca()
            role = world.role(permissions=['read:certificates', 'write:certificates'],
                              scoped=['write:cas'], ca_ids=[other])
            client, _ = world.login(world.user(custom_role=role))
            root, root_key = _external_root('OPN Route Scope 504')
            key = _gen()
            pending_id = _pending(app, 'OPN Route Scope 504', key, descr='OPN Route Hidden 504')
            signed = _cert('OPN Route Scope 504', key, issuer_cert=root, signer=root_key)

            r = _post(client, monkeypatch, [_ca_row(signed, 'route scoped')])

            assert r.status_code == 403
            assert b'OPN Route Hidden 504' not in r.data
            assert _row(app, pending_id)['crt'] == ''
        finally:
            world.clean()


class TestHeldCa:
    @staticmethod
    def _held_chain(app, auth_client):
        tag = uuid.uuid4().hex[:6]
        root, root_key = _external_root(f'OPN Held {tag}')
        int_key = _gen()
        inter = _cert(f'OPN Held Int {tag}', int_key, issuer_cert=root, signer=root_key)
        held_leaf = _cert(f'held-{tag}.example.test', _gen(), issuer_cert=inter, signer=int_key, ca=False)
        r = auth_client.post('/api/v2/import/execute', json={
            'content': _pem(root) + _pem(inter) + _pem(held_leaf),
            'options': {'import_cas': True, 'import_certs': True}})
        assert r.status_code == 200 and r.get_json()['data']['cas_imported'] == 2, r.data
        return tag, root, inter, int_key, held_leaf

    def test_a_held_root_and_intermediate_are_not_stored_twice(self, app, auth_client, monkeypatch):
        tag, root, inter, int_key, held_leaf = self._held_chain(app, auth_client)
        new_leaf = _cert(f'new-{tag}.example.test', _gen(), issuer_cert=inter, signer=int_key, ca=False)
        [root_id], [int_id] = _cas_holding(app, root), _cas_holding(app, inter)
        root_row, int_row = _ca_row(root, f'appliance root {tag}'), _ca_row(inter, f'appliance int {tag}')

        data = _import(auth_client, monkeypatch, [root_row, int_row], [
            _cert_row(held_leaf, f'held leaf {tag}', caref=int_row['refid']),
            _cert_row(new_leaf, f'new leaf {tag}', caref=int_row['refid'])])

        assert data['imported'] == {'cas': 0, 'certificates': 1}, data
        assert data['skipped'] == 3, data
        assert _cas_of_key(app, root) == [root_id] and _cas_of_key(app, inter) == [int_id]
        assert len(_certs_holding(app, held_leaf)) == 1
        assert [caref for _, caref in _certs_holding(app, new_leaf)] == [_refid(app, int_id)]
        assert not any(f'held leaf {tag}' in e for e in data['errors']), data

    def test_a_held_ca_is_named_and_its_key_left_to_the_key_import(self, app, auth_client, monkeypatch):
        tag = uuid.uuid4().hex[:6]
        root, root_key = _external_root(f'OPN Held Key {tag}')
        r = auth_client.post('/api/v2/import/execute', json={'content': _pem(root), 'options': {'import_cas': True}})
        assert r.status_code == 200, r.data
        [root_id] = _cas_holding(app, root)

        data = _import(auth_client, monkeypatch, [_ca_row(root, f'keyed {tag}', key=root_key)])

        assert data['imported']['cas'] == 0 and data['skipped'] == 1, data
        assert any(f'keyed {tag}' in e and f'ID {root_id}' in e and 'private key' in e for e in data['errors'])
        assert _typed(data, f'keyed {tag}') == ('held', 'ca', 'ca_held_key_skipped', {
            'id': root_id, 'name': f'External Root OPN Held Key {tag}'}), data
        assert _row(app, root_id)['prv'] is None and _cas_of_key(app, root) == [root_id]

    def test_a_held_ca_is_named_to_a_writer_whatever_its_read_limit(self, app, auth_client, monkeypatch):
        """Importing CA rows needs write:cas, which holds read:cas on every CA (#504)."""
        from tests.ca_scope_support import World
        tag = uuid.uuid4().hex[:6]
        root, _ = _external_root(f'OPN Held Hidden {tag}')
        r = auth_client.post('/api/v2/import/execute', json={'content': _pem(root), 'options': {'import_cas': True}})
        assert r.status_code == 200, r.data
        [root_id] = _cas_holding(app, root)
        with app.app_context():
            from models import db, CA
            db.session.get(CA, root_id).descr = f'OPN Hidden Held {tag}'
            db.session.commit()
        world = World(app)
        try:
            other = world.ca()
            role = world.role(permissions=['read:certificates', 'write:certificates', 'write:cas'],
                              scoped=['read:cas'], ca_ids=[other])
            client, _ = world.login(world.user(custom_role=role))

            r = _post(client, monkeypatch, [_ca_row(root, f'appliance hidden {tag}')])

            assert r.status_code == 200, r.data
            data = r.get_json()['data']
            _same_texts(data)
            assert data['imported']['cas'] == 0 and data['skipped'] == 1, data
            assert any(f'appliance hidden {tag}' in e for e in data['errors']), data
            assert _typed(data, f'appliance hidden {tag}') == ('held', 'ca', 'ca_held', {
                'id': root_id, 'name': f'OPN Hidden Held {tag}'}), data
            assert f'ID {root_id}'.encode() in r.data, r.data
        finally:
            world.clean()

    def test_another_certificate_with_a_held_serial_is_still_refused(self, app, auth_client, monkeypatch):
        tag, root, inter, int_key, held_leaf = self._held_chain(app, auth_client)
        twin = (x509.CertificateBuilder().subject_name(held_leaf.subject).issuer_name(inter.subject)
                .public_key(_gen().public_key()).serial_number(held_leaf.serial_number)
                .not_valid_before(held_leaf.not_valid_before_utc).not_valid_after(held_leaf.not_valid_after_utc)
                .sign(int_key, held_leaf.signature_hash_algorithm))
        int_row = _ca_row(inter, f'appliance int {tag}')

        data = _import(auth_client, monkeypatch, [int_row], [_cert_row(twin, f'twin {tag}', caref=int_row['refid'])])

        assert data['imported']['certificates'] == 0, data
        assert any(f'twin {tag}' in e and 'already stored under this CA' in e for e in data['errors']), data
        assert _typed(data, f'twin {tag}') == ('refused', 'certificate', 'duplicate_serial', None), data


class TestPendingCsrCompleted:
    def test_a_certificate_row_completes_the_pending_request(self, app, auth_client, monkeypatch):
        from tests.test_csr_external_certificate import _create_csr, _csr_pem, _external_ca, _sign_externally
        tag = uuid.uuid4().hex[:6]
        csr = _create_csr(auth_client, f'opn-csr-{tag}.example.test')
        ca_key, ca_cert = _external_ca(f'OPN CSR Root {tag}')
        signed = x509.load_pem_x509_certificate(_sign_externally(ca_key, ca_cert, _csr_pem(auth_client, csr['id'])))

        data = _import(auth_client, monkeypatch, [], [_cert_row(signed, f'csr leaf {tag}')])

        assert data['imported']['certificates'] == 1, data
        assert [cid for cid, _ in _certs_holding(app, signed)] == [csr['id']]
        with app.app_context():
            from models import db, Certificate
            row = db.session.get(Certificate, csr['id'])
            assert row.prv and row.crt and row.imported_from != 'opnsense'


class TestPreview:
    """The connection test announces what the import will do with each CA row, writing nothing."""

    @staticmethod
    def _preview(client, monkeypatch, ca_rows):
        from api.v2 import import_opnsense
        monkeypatch.setattr(import_opnsense, 'create_session',
                            lambda verify_ssl=True: _Session(list(ca_rows), []))
        r = client.post('/api/v2/import/opnsense/test', json={
            'host': '192.0.2.10', 'port': 443, 'api_key': 'k', 'api_secret': 's', 'verify_ssl': False})
        assert r.status_code == 200, r.data
        return r, {item['refid']: item for item in r.get_json()['data']['items']}

    def test_a_pending_ca_a_held_ca_and_a_new_ca_are_told_apart(self, app, auth_client, monkeypatch):
        tag = uuid.uuid4().hex[:6]
        root, root_key = _external_root(f'OPN Preview {tag}')
        key = _gen()
        pending_id = _pending(app, f'OPN Preview Sub {tag}', key, descr=f'OPN Preview Waiting {tag}')
        signed = _cert(f'OPN Preview Sub {tag}', key, issuer_cert=root, signer=root_key)
        held, _ = _external_root(f'OPN Preview Held {tag}')
        r = auth_client.post('/api/v2/import/execute', json={'content': _pem(held), 'options': {'import_cas': True}})
        assert r.status_code == 200, r.data
        [held_id] = _cas_holding(app, held)
        rows = [_ca_row(signed, 'waiting'), _ca_row(held, 'held'), _ca_row(root, 'new')]

        _, items = self._preview(auth_client, monkeypatch, rows)

        waiting, kept, new = (items[row['refid']] for row in rows)
        assert waiting['status'] == 'completes' and waiting['target'] == f'OPN Preview Waiting {tag}', waiting
        assert kept['status'] == 'held' and kept['target'] == f'External Root OPN Preview Held {tag}', kept
        assert new.get('status') is None and new.get('target') is None, new
        assert _row(app, pending_id)['crt'] == '' and _cas_holding(app, held) == [held_id]

    def test_an_unreadable_key_row_has_no_status_and_does_not_fail_the_test(self, app, auth_client, monkeypatch):
        """A GOST CA under its own name but not self-signed (AKI differs from SKI): no status, still 200."""
        from tests.test_ca_parent_confirmation import _gost_pem, _serial
        tag = uuid.uuid4().hex[:6]
        gost = x509.load_pem_x509_certificate(_gost_pem(
            f'OPN Preview Gost {tag}', serial=_serial(), ski=uuid.uuid4().bytes, aki=uuid.uuid4().bytes).encode())
        root, _ = _external_root(f'OPN Preview Beside Gost {tag}')
        rows = [_ca_row(gost, 'gost'), _ca_row(root, 'new')]

        _, items = self._preview(auth_client, monkeypatch, rows)

        assert set(items) == {row['refid'] for row in rows}
        assert items[rows[0]['refid']].get('status') is None, items

    def test_a_pending_ca_outside_the_scope_is_not_announced(self, app, auth_client, monkeypatch):
        from api.v2 import import_opnsense
        tag = uuid.uuid4().hex[:6]
        root, root_key = _external_root(f'OPN Preview Scope {tag}')
        key = _gen()
        pending_id = _pending(app, f'OPN Preview Scope {tag}', key, descr=f'OPN Preview Hidden {tag}')
        signed = _cert(f'OPN Preview Scope {tag}', key, issuer_cert=root, signer=root_key)
        held, _ = _external_root(f'OPN Preview Held Hidden {tag}')
        r = auth_client.post('/api/v2/import/execute', json={'content': _pem(held), 'options': {'import_cas': True}})
        assert r.status_code == 200, r.data
        monkeypatch.setattr(import_opnsense, 'scope_of', lambda perm: frozenset({pending_id + 100000}))
        monkeypatch.setattr(import_opnsense, 'read_scope_of', lambda perm: frozenset({pending_id + 100000}))
        row, held_row = _ca_row(signed, 'scoped'), _ca_row(held, 'held hidden')

        r, items = self._preview(auth_client, monkeypatch, [row, held_row])

        assert items[row['refid']].get('status') is None
        assert items[held_row['refid']]['status'] == 'held' and items[held_row['refid']]['target'] is None
        assert f'OPN Preview Hidden {tag}'.encode() not in r.data
        assert f'OPN Preview Held Hidden {tag}'.encode() not in r.data


class TestForeignKeyIntermediates:
    """An intermediate whose key pyca cannot load is refused for it only when it cross-certifies a held root."""

    @staticmethod
    def _gost(cn, issuer, **kw):
        from tests.test_ca_parent_confirmation import _gost_pem, _serial
        return _gost_pem(cn, issuer, serial=_serial(), gost_key=True, **kw)

    @staticmethod
    def _store_root(client, cn):
        from tests.test_ca_parent_confirmation import _gost_pem, _serial
        pem = _gost_pem(cn, serial=_serial())
        r = client.post('/api/v2/cas/import', data={'pem_content': pem}, content_type='multipart/form-data')
        assert r.status_code in (200, 201), r.data
        return pem

    @staticmethod
    def _subjects(app, cn):
        with app.app_context():
            from models import CA
            return CA.query.filter(CA.subject.contains(cn)).count()

    def test_one_without_a_counterpart_is_imported(self, app, auth_client, monkeypatch):
        tag = uuid.uuid4().hex[:6]
        cn = f'OPN Gost Lone {tag}'
        inter = x509.load_pem_x509_certificate(self._gost(cn, f'OPN Gost Away {tag}').encode())

        data = _import(auth_client, monkeypatch, [_ca_row(inter, f'gost lone {tag}')])

        assert data['imported']['cas'] == 1, data
        assert not [e for e in data['errors'] if 'not supported' in e], data
        assert self._subjects(app, cn) == 1

    def test_a_namesake_root_of_another_key_is_no_counterpart(self, app, auth_client, monkeypatch):
        tag = uuid.uuid4().hex[:6]
        cn = f'OPN Gost Namesake {tag}'
        self._store_root(auth_client, cn)
        inter = x509.load_pem_x509_certificate(self._gost(cn, f'OPN Gost Other {tag}').encode())

        data = _import(auth_client, monkeypatch, [_ca_row(inter, f'gost namesake {tag}')])

        assert data['imported']['cas'] == 1, data
        assert not [e for e in data['errors'] if 'not supported' in e], data
        assert self._subjects(app, cn) == 2

    def test_a_true_counterpart_keeps_the_attachment_refusal(self, app, auth_client, monkeypatch):
        tag = uuid.uuid4().hex[:6]
        cn = f'OPN Gost Cross {tag}'
        root = self._store_root(auth_client, cn)
        cross = x509.load_pem_x509_certificate(self._gost(cn, f'OPN Gost Signer {tag}', spki_from=root).encode())

        data = _import(auth_client, monkeypatch, [_ca_row(cross, f'gost cross {tag}')])

        assert data['imported']['cas'] == 0, data
        assert _typed(data, 'The key algorithm is not supported') == (
            'refused', 'ca', 'cross_certificate_refused', None), data
        assert self._subjects(app, cn) == 1

    def test_the_preview_tells_a_held_one(self, app, auth_client, monkeypatch):
        tag = uuid.uuid4().hex[:6]
        cn = f'OPN Gost Held {tag}'
        pem = self._gost(cn, f'OPN Gost Afar {tag}')
        r = auth_client.post('/api/v2/cas/import', data={'pem_content': pem, 'name': f'held gost {tag}'},
                             content_type='multipart/form-data')
        assert r.status_code in (200, 201), r.data
        row = _ca_row(x509.load_pem_x509_certificate(pem.encode()), 'again')

        _, items = TestPreview._preview(auth_client, monkeypatch, [row])

        assert items[row['refid']].get('status') == 'held', items


class TestRacesUnderTheCaLock:
    """What another request did to the waiting CA before its lock is read again under it (#504)."""

    def test_the_certificate_installed_meanwhile_skips_the_row_and_keeps_its_leaves(
            self, app, auth_client, monkeypatch):
        from tests.test_ca_completion_lock import _b64 as _crt, _race
        from tests.test_ca_import_later_certificate import _ca, _signed, _state
        cn = f'OPN Lock Same {uuid.uuid4().hex[:6]}'
        ca_id, held, key, root, root_key = _ca(app, cn, csr=True, held_days=200)
        c2 = _signed(cn, key, root, root_key, 10)
        leaf = _cert(f'opn-lock-{uuid.uuid4().hex[:6]}.example.test', _gen(), issuer_cert=c2, signer=key, ca=False)
        raced = _race(monkeypatch, ca_id, commit=False, crt=_crt(c2), serial_number=str(c2.serial_number), csr=None)
        ca_row = _ca_row(c2, f'{cn} copy')

        data = _import(auth_client, monkeypatch, [ca_row], [_cert_row(leaf, f'{cn} leaf', caref=ca_row['refid'])])

        assert raced, 'the CA row was never locked'
        assert data['cas_completed'] == 0 and data['imported'] == {'cas': 0, 'certificates': 1}, data
        assert data['skipped'] == 1, data
        assert any('already held' in e for e in data['errors']), data
        assert _typed(data, 'already held') == ('held', 'ca', 'held_meanwhile', {'id': ca_id, 'name': cn}), data
        assert [caref for _, caref in _certs_holding(app, leaf)] == [_refid(app, ca_id)]
        assert _state(app, ca_id)['crt'] == _crt(held)  # the simulated write is rolled back with the row
        with app.app_context():
            from models import AuditLog
            assert AuditLog.query.filter_by(action='ca_certificate_installed',
                                            resource_id=str(ca_id)).count() == 0

    @pytest.mark.parametrize('readable', [True, False])
    def test_the_row_held_meanwhile_gives_the_ca_id_only_within_the_read_scope(
            self, app, auth_client, monkeypatch, readable):
        from api.v2 import import_opnsense
        from tests.test_ca_completion_lock import _b64 as _crt, _race
        from tests.test_ca_import_later_certificate import _ca, _signed
        cn = f'OPN Lock Scope {uuid.uuid4().hex[:6]}'
        ca_id, _held, key, root, root_key = _ca(app, cn, csr=True, held_days=200)
        c2 = _signed(cn, key, root, root_key, 10)
        _race(monkeypatch, ca_id, commit=False, crt=_crt(c2), serial_number=str(c2.serial_number), csr=None)
        if not readable:
            monkeypatch.setattr(import_opnsense, 'read_scope_of', lambda perm: frozenset({ca_id + 100000}))

        data = _import(auth_client, monkeypatch, [_ca_row(c2, f'{cn} copy')], [])

        held = [e for e in data['errors'] if 'already held' in e]
        assert held, data
        assert any(f'(ID {ca_id})' in e for e in held) is readable, held
        expected = {'id': ca_id, 'name': cn} if readable else None
        assert _typed(data, 'already held') == ('held', 'ca', 'held_meanwhile', expected), data

    @pytest.mark.parametrize('race, code', [({'offline': True}, 'pending_offline'),
                                            ({'prv': 'another key'}, 'pending_key_changed'),
                                            ('deleted', 'pending_deleted'), ('changed', 'pending_changed')])
    def test_a_waiting_ca_changed_under_its_lock_refuses_the_row_typed(
            self, app, auth_client, monkeypatch, race, code):
        from services import import_service
        from tests.test_ca_completion_lock import _race
        cn = f'OPN Lock Race {uuid.uuid4().hex[:6]}'
        root, root_key = _external_root(cn)
        key = _gen()
        pending_id = _pending(app, cn, key)
        if isinstance(race, str):
            # Deleted: the lock finds no row; changed: as the lock of another install path answers
            real = import_service.lock_ca_row

            def lock(i):
                if i != pending_id:
                    return real(i)
                if race == 'changed':
                    raise import_service.CAChangedMeanwhile('This CA changed meanwhile')
            monkeypatch.setattr(import_service, 'lock_ca_row', lock)
        else:
            _race(monkeypatch, pending_id, commit=False, **race)

        data = _import(auth_client, monkeypatch, [_ca_row(_cert(cn, key, issuer_cert=root, signer=root_key),
                                                          f'{cn} raced')])

        assert data['cas_completed'] == 0 and data['imported']['cas'] == 0, data
        assert _typed(data, f'{cn} raced') == ('refused', 'ca', code, None), data
        assert data['messages'][0]['params']['target'] == cn, data
        assert _row(app, pending_id)['crt'] == ''

    def test_a_deadlock_under_the_ca_lock_answers_409_try_again(self, app, auth_client, monkeypatch):
        from tests.test_ca_completion_lock import _deadlock
        tag = uuid.uuid4().hex[:6]
        root, root_key = _external_root(f'OPN Deadlock {tag}')
        key = _gen()
        _pending(app, f'OPN Deadlock {tag}', key)
        _deadlock(monkeypatch)

        r = _post(auth_client, monkeypatch, [_ca_row(_cert(f'OPN Deadlock {tag}', key, issuer_cert=root,
                                                            signer=root_key), 'deadlocked')])

        assert r.status_code == 409, r.data
        assert 'Try again' in r.get_json()['message'], r.data

    def test_a_deadlock_at_the_commit_answers_409_try_again(self, app, auth_client, monkeypatch):
        from sqlalchemy.exc import OperationalError
        from models import db
        real_commit = db.session.commit

        class Deadlock(Exception):
            sqlstate = '40P01'

        def commit():
            monkeypatch.setattr(db.session, 'commit', real_commit)
            raise OperationalError('COMMIT', {}, Deadlock())
        root, _ = _external_root(f'OPN Deadlock Commit {uuid.uuid4().hex[:6]}')
        monkeypatch.setattr(db.session, 'commit', commit)

        r = _post(auth_client, monkeypatch, [_ca_row(root, 'deadlocked at the commit')])

        monkeypatch.undo()
        assert r.status_code == 409, r.data
        assert 'Try again' in r.get_json()['message'], r.data
        assert _cas_of_key(app, root) == []

    def test_a_ca_completed_meanwhile_is_a_renewal_for_the_mode(self, app, auth_client, monkeypatch):
        """Pending when found, holding an earlier certificate at the lock: the CA/B Forum mode does
        not flow down to it, as complete_external_ca decides on the locked row."""
        from tests.test_ca_completion_lock import _b64 as _crt, _race
        from services.cabf import activation
        tag = uuid.uuid4().hex[:6]
        root, root_key = _external_root(f'OPN Lock Pending {tag}')
        key = _gen()
        pending_id = _pending(app, f'OPN Lock Pending {tag}', key)
        c1 = _cert(f'OPN Lock Pending {tag}', key, issuer_cert=root, signer=root_key, start=30)
        c2 = _cert(f'OPN Lock Pending {tag}', key, issuer_cert=root, signer=root_key, start=1)
        raced = _race(monkeypatch, pending_id, commit=False, crt=_crt(c1), serial_number=str(c1.serial_number))
        flowed, real = [], activation.flow_down_linked

        def flow_down(cas):
            flowed.extend(ca.id for ca in cas)
            return real(cas)
        monkeypatch.setattr(activation, 'flow_down_linked', flow_down)

        data = _import(auth_client, monkeypatch, [_ca_row(c2, 'renewed meanwhile')])

        assert raced, 'the CA row was never locked'
        assert data['cas_completed'] == 1, data
        assert pending_id not in flowed
