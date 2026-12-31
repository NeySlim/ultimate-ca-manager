"""``import_chain`` on POST /certificates/import: the CAs of the file join the certificate, all or nothing."""
import base64
import uuid

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography import x509

from models import AuditLog, CA, Certificate, db
from models.truststore import TrustedCertificate
from tests.ca_scope_support import world  # noqa: F401  (fixture)
from tests.chain_pki_support import Pki, _stored, dn, key_pem, new_key, pem, sign

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')
URL = '/api/v2/certificates/import'


@pytest.fixture
def pki(app):
    made = Pki()
    yield made
    with app.app_context():
        db.session.rollback()
        TrustedCertificate.query.filter(TrustedCertificate.name.like(f'%{made.tag}')).delete()
        db.session.commit()


def _file(pki):
    return pem(pki.leaf) + key_pem(pki.leaf_key) + pem(pki.inter) + pem(pki.root)


def _send(client, text, **form):
    return client.post(URL, data={'pem_content': text, 'import_chain': 'true', **form})


def _stored_cas(app, pki):
    with app.app_context():
        return sorted(c.subject for c in CA.query.filter(CA.subject.like(f'%{pki.tag}%')))


def _nothing_stored(app, pki):
    with app.app_context():
        assert Certificate.query.filter(Certificate.subject.like(f'%{pki.tag}%'), Certificate.crt.isnot(None)).count() == 0
    assert _stored_cas(app, pki) == []


def test_the_chain_joins_the_certificate(app, auth_client, pki):
    with app.app_context():
        before = db.session.query(db.func.max(AuditLog.id)).scalar() or 0
    r = _send(auth_client, _file(pki))
    assert r.status_code == 201, r.data[:400]
    data = r.get_json()['data']
    assert [(c['known'], c['imported']) for c in data['file_cas']] == [(False, True), (False, True)]
    assert data['warnings'] == []
    with app.app_context():
        root = CA.query.filter_by(subject=dn(pki.root)).one()
        inter = CA.query.filter_by(subject=dn(pki.inter)).one()
        assert inter.caref == root.refid and data['caref'] == inter.refid
        assert not inter.has_private_key and not root.has_private_key
        audits = [(a.action, a.resource_name) for a in AuditLog.query.filter(AuditLog.id > before)]
        assert sorted(n for a, n in audits if a == 'import_ca') == sorted([inter.descr, root.descr])
        assert 'certificate_imported' in [a for a, _ in audits]
    export = auth_client.post(f"/api/v2/certificates/{data['id']}/export",
                              json={'format': 'pem', 'include_chain': True, 'require_chain': True})
    assert export.status_code == 200


def test_by_default_no_ca_is_added(app, auth_client, pki):
    assert auth_client.post(URL, data={'pem_content': _file(pki)}).status_code == 201
    assert _stored_cas(app, pki) == []


def test_without_write_cas_nothing_is_written(app, pki, world):  # noqa: F811
    client, _ = world.login(world.user(custom_role=world.role(['write:certificates', 'read:certificates'])))
    r = _send(client, _file(pki))
    assert r.status_code == 403 and 'write:cas' in r.get_json()['message']
    _nothing_stored(app, pki)


@pytest.mark.parametrize('value', ['yes', '1', ''])
def test_another_value_is_refused(app, auth_client, pki, value):
    r = _send(auth_client, _file(pki), import_chain=value)
    assert r.status_code == 400 and 'import_chain must be true or false' in r.get_json()['message']
    _nothing_stored(app, pki)


def test_only_the_cas_of_the_chain_are_added(app, auth_client, pki):
    stray = sign(f'Stray {pki.tag}', new_key(), ca=True)
    data = _send(auth_client, pem(stray) + _file(pki)).get_json()['data']
    assert _stored_cas(app, pki) == sorted([dn(pki.inter), dn(pki.root)])
    assert [d['code'] for d in data['warning_details']] == ['file_certificates_ignored']


def test_the_key_of_a_ca_is_never_stored(app, auth_client, pki):
    r = _send(auth_client, _file(pki) + key_pem(pki.inter_key))
    assert r.status_code == 201, r.data[:300]
    with app.app_context():
        assert not CA.query.filter_by(subject=dn(pki.inter)).one().has_private_key


def test_a_ca_already_held_is_not_doubled(app, auth_client, pki):
    with app.app_context():
        pki.hold(pki.inter)
    data = _send(auth_client, _file(pki)).get_json()['data']
    assert [(c['known'], c['imported']) for c in data['file_cas']] == [(True, False), (False, True)]
    assert _stored_cas(app, pki) == sorted([dn(pki.inter), dn(pki.root)]) and data['warnings'] == []


def test_a_ca_the_trust_store_holds_stays_there(app, auth_client, pki):
    with app.app_context():
        pki.trust(pki.root)
    data = _send(auth_client, _file(pki)).get_json()['data']
    assert [(c['known'], c['imported']) for c in data['file_cas']] == [(False, True), (True, False)]
    assert _stored_cas(app, pki) == [dn(pki.inter)] and data['warnings'] == []


def test_a_cross_certificate_joins_the_root_it_certifies(app, auth_client, pki):
    top_key = new_key()
    top = sign(f'Top {pki.tag}', top_key, ca=True)
    cross = sign(dn(pki.root)[3:], pki.root_key, top, top_key, ca=True)
    r = _send(auth_client, _file(pki) + pem(cross) + pem(top))
    assert r.status_code == 201, r.data[:300]
    data = r.get_json()['data']
    assert _stored_cas(app, pki) == sorted([dn(pki.inter), dn(pki.root), dn(top)])
    assert 'cross_certificate_attached' in [d['code'] for d in data['warning_details']]
    assert all(c['imported'] for c in data['file_cas'])


def test_a_ca_waiting_for_its_certificate_is_completed(app, auth_client, pki):
    csr = x509.CertificateSigningRequestBuilder().subject_name(pki.inter.subject).sign(pki.inter_key, hashes.SHA256())
    with app.app_context():
        waiting = CA(refid=str(uuid.uuid4()), descr=f'Waiting {pki.tag}', subject=dn(pki.inter), issuer='', serial=0,
                     crt='', prv=_stored(pki.inter_key),
                     csr=base64.b64encode(csr.public_bytes(serialization.Encoding.PEM)).decode())
        db.session.add(waiting)
        db.session.commit()
        waiting_id = waiting.id
    r = _send(auth_client, _file(pki))
    assert r.status_code == 201, r.data[:400]
    with app.app_context():
        done = db.session.get(CA, waiting_id)
        assert done.crt and CA.query.filter_by(subject=dn(pki.inter)).count() == 1
        assert r.get_json()['data']['caref'] == done.refid
    assert all(c['imported'] for c in r.get_json()['data']['file_cas'])


def test_a_refused_certificate_leaves_no_ca(app, auth_client, pki):
    """The certificate is here already and must not be updated: 409, and the CAs of the file are not kept."""
    with app.app_context():
        pki.store_leaf()
    r = _send(auth_client, _file(pki), update_existing='false')
    assert r.status_code == 409
    assert _stored_cas(app, pki) == []


def test_a_failed_commit_leaves_no_ca(app, auth_client, pki, monkeypatch):
    from api.v2.certificates import cert_import
    from utils.response import error_response

    def refused(*_args, **_kw):
        db.session.rollback()
        return False, error_response('Failed to import certificate', 500)
    monkeypatch.setattr(cert_import, 'safe_commit', refused)
    assert _send(auth_client, _file(pki)).status_code == 500
    _nothing_stored(app, pki)


def test_the_chain_of_a_ca_joins_it(app, auth_client, pki):
    r = _send(auth_client, pem(pki.inter) + pem(pki.root))
    assert r.status_code == 201, r.data[:300]
    assert _stored_cas(app, pki) == sorted([dn(pki.inter), dn(pki.root)])
    with app.app_context():
        root = CA.query.filter_by(subject=dn(pki.root)).one()
        assert CA.query.filter_by(subject=dn(pki.inter)).one().caref == root.refid


def test_an_import_that_changes_nothing_still_adds_the_chain(app, auth_client, pki):
    """The CA is held as it is, so its import commits nothing of its own: its root is added all the same."""
    with app.app_context():
        pki.hold(pki.inter)
    r = _send(auth_client, pem(pki.inter) + pem(pki.root))
    assert r.status_code == 200, r.data[:300]
    assert _stored_cas(app, pki) == sorted([dn(pki.inter), dn(pki.root)])
    assert r.get_json()['data']['file_cas'][0]['imported'] is True


def test_the_chain_survives_a_rollback_inside_a_successful_import(app, auth_client, pki, monkeypatch):
    """Another request installed the CA meanwhile: the route rolls back, answers 200, and the root is there."""
    from api.v2.certificates import cert_import
    from services.import_service import CertificateAlreadyHeld
    with app.app_context():
        pki.hold(pki.inter)
    renewed = sign(dn(pki.inter)[3:], pki.inter_key, pki.root, pki.root_key, ca=True, days=60)

    def meanwhile(*_args, **_kw):
        raise CertificateAlreadyHeld()
    monkeypatch.setattr(cert_import, 'update_ca_from_import', meanwhile)
    monkeypatch.setattr(cert_import, 'holds_later_certificate', lambda *a, **k: False)
    r = _send(auth_client, pem(renewed) + pem(pki.root))
    assert r.status_code == 200, r.data[:300]
    assert _stored_cas(app, pki) == sorted([dn(pki.inter), dn(pki.root)])


def test_subscribers_hear_of_the_cas_once_the_import_holds(app, auth_client, pki, monkeypatch):
    from services import webhook_service
    heard = []
    monkeypatch.setattr(webhook_service, 'emit_ca_created', lambda ca, **kw: heard.append(ca['subject']))
    assert _send(auth_client, _file(pki)).status_code == 201
    assert sorted(heard) == sorted([dn(pki.inter), dn(pki.root)])


def test_a_ca_key_known_as_compromised_is_not_added(app, auth_client, pki, monkeypatch):
    from services import import_service
    monkeypatch.setattr(import_service, 'new_ca_refusal',
                        lambda ca: 'its key is compromised' if ca.subject == dn(pki.root) else '')
    data = _send(auth_client, _file(pki)).get_json()['data']
    assert _stored_cas(app, pki) == [dn(pki.inter)]
    assert {d['code'] for d in data['warning_details']} == {'ca_key_refused', 'file_cas_not_imported'}


def test_an_account_that_may_not_read_the_trust_store_learns_nothing_of_it(app, pki, world):  # noqa: F811
    """The same file, the root in the trust store or not: the same answer, and the root is added both times."""
    client, _ = world.login(world.user(custom_role=world.role(
        ['write:certificates', 'read:certificates', 'write:cas', 'read:cas'])))
    told = []
    for trusted in (False, True):
        made = Pki(f'{pki.tag}{int(trusted)}')
        if trusted:
            with app.app_context():
                made.trust(made.root)
        data = _send(client, _file(made)).get_json()['data']
        told.append((data['warnings'], [(c['known'], c['imported'], c['in_chain']) for c in data['file_cas']]))
        assert dn(made.root) in _stored_cas(app, made)
    assert told[0] == told[1]
    assert [imported for _known, imported, _in_chain in told[0][1]] == [True, True]
