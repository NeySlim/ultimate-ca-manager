"""UCM's own HTTPS certificate: applied without a complete chain, it is applied and the answer says so."""
import pytest
from cryptography import x509

from models import AuditLog, SystemConfig, db
from models.truststore import TrustedCertificate
from tests.chain_pki_support import Pki, dn
from tests.test_https_apply_key_material import https_paths  # noqa: F401  (fixture)

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


@pytest.fixture
def apply(app, auth_client, https_paths, monkeypatch):  # noqa: F811
    import api.v2.system.https as route
    monkeypatch.setattr(route, 'restart_to_serve', lambda: ('reloading', ''))
    with app.app_context():
        before = {r.key: r.value for r in SystemConfig.query}
    yield lambda cert_id: auth_client.post('/api/v2/system/https/apply', json={'cert_id': cert_id})
    with app.app_context():
        for row in SystemConfig.query:
            if row.key not in before:
                db.session.delete(row)
            elif row.value != before[row.key]:
                row.value = before[row.key]
        db.session.commit()


@pytest.mark.parametrize('known, missing, position', [
    ('none', 'inter', 'direct'), ('inter', 'root', 'upper'), ('all', None, None)])
def test_what_the_chain_lacks_is_told(app, apply, known, missing, position):
    pki = Pki()
    with app.app_context():
        root = pki.hold(pki.root) if known == 'all' else None
        cert_id = pki.store_leaf(pki.hold(pki.inter, parent=root) if known != 'none' else None)
    r = apply(cert_id)
    assert r.status_code == 200, r.data[:300]
    body = r.get_json()
    with app.app_context():
        said = AuditLog.query.filter_by(action='https_apply').order_by(AuditLog.id.desc()).first().details
    if missing is None:
        assert body['data']['chain_gap'] is None and 'without the CA' not in said
        return
    name = dn(getattr(pki, missing))
    assert body['data']['chain_gap'] == {'missing_issuer': name, 'position': position}
    assert name in said and ('incomplete' in body['message']) is (position == 'direct')


@pytest.mark.parametrize('trusted', ['root', 'inter and root'])
def test_the_trust_store_completes_the_chain_served(app, apply, https_paths, trusted):  # noqa: F811
    pki = Pki()
    with app.app_context():
        rows = [pki.trust(pki.root)] + ([pki.trust(pki.inter)] if 'inter' in trusted else [])
        cert_id = pki.store_leaf(None if 'inter' in trusted else pki.hold(pki.inter))
    try:
        r = apply(cert_id)
        assert r.status_code == 200, r.data[:300]
        assert r.get_json()['data']['chain_gap'] is None
        served = x509.load_pem_x509_certificates(https_paths[0].read_bytes())
        assert served == [pki.leaf, pki.inter, pki.root]
    finally:
        with app.app_context():
            TrustedCertificate.query.filter(TrustedCertificate.id.in_(rows)).delete()
            db.session.commit()


@pytest.mark.parametrize('known, missing, position', [
    ('none', 'inter', 'direct'), ('inter', 'root', 'upper'), ('all', None, None)])
def test_the_name_check_tells_it_before_the_certificate_is_applied(app, auth_client, known, missing, position):
    pki = Pki()
    with app.app_context():
        root = pki.hold(pki.root) if known == 'all' else None
        cert_id = pki.store_leaf(pki.hold(pki.inter, parent=root) if known != 'none' else None)
    r = auth_client.get(f'/api/v2/system/https/name-check?cert_id={cert_id}')
    assert r.status_code == 200, r.data[:300]
    expected = {'missing_issuer': dn(getattr(pki, missing)), 'position': position} if missing else None
    assert r.get_json()['data']['chain_gap'] == expected


@pytest.mark.parametrize('error', [RuntimeError, ValueError])
def test_a_chain_that_cannot_be_checked_is_told_and_the_certificate_applied(app, apply, monkeypatch, error):
    from utils import delivered_chain

    def broken(*_a, **_k):
        raise error('no chain')
    pki = Pki()
    with app.app_context():
        cert_id = pki.store_leaf(pki.hold(pki.inter, parent=pki.hold(pki.root)))
    monkeypatch.setattr(delivered_chain, 'chain_gap', broken)
    r = apply(cert_id)
    assert r.status_code == 200, r.data[:300]
    assert r.get_json()['data']['chain_gap'] == {'missing_issuer': dn(pki.inter), 'position': 'not-built'}
    with app.app_context():
        said = AuditLog.query.filter_by(action='https_apply').order_by(AuditLog.id.desc()).first().details
    assert 'its chain could not be checked' in said and 'without the CA' not in said
