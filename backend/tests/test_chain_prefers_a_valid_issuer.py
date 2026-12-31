"""Several certificates of one CA key may complete a chain (ISRG Root X1 and its cross-certificate by the
expired DST Root X3): the one in its validity period is taken, then the self-signed one."""
import itertools

import pytest
from cryptography import x509

from models import Certificate, db
from models.truststore import TrustedCertificate
from tests.chain_pki_support import Pki, dn, new_key, pem, sign

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')
EXPIRED = -0.5  # days: from yesterday to twelve hours ago


@pytest.fixture
def pki(app):
    made = Pki()
    made.old_key = new_key()
    made.old_root = sign(f'Old root {made.tag}', made.old_key, ca=True, days=EXPIRED)
    yield made
    with app.app_context():
        db.session.rollback()
        TrustedCertificate.query.filter(TrustedCertificate.name.like(f'%{made.tag}')).delete()
        db.session.commit()


def _root(pki, days):
    return sign(f'Root {pki.tag}', pki.root_key, ca=True, days=days)


def _cross(pki, days):
    """The root's key and name, certified by the old root."""
    return sign(f'Root {pki.tag}', pki.root_key, pki.old_root, pki.old_key, ca=True, days=days)


def _hold(pki, certs, where):
    for cert, place in zip(certs, where):
        (pki.hold if place == 'managed' else pki.trust)(cert)


@pytest.mark.parametrize('days, taken', [
    ({'root': 30, 'cross': EXPIRED}, 'root'), ({'root': EXPIRED, 'cross': 30}, 'cross'),
    ({'root': 30, 'cross': 30}, 'root'), ({'root': EXPIRED, 'cross': EXPIRED}, 'root')])
@pytest.mark.parametrize('order', ['root first', 'cross first'])
@pytest.mark.parametrize('where', list(itertools.product(['managed', 'trust'], repeat=2)), ids='-'.join)
def test_the_issuer_taken(app, pki, days, taken, order, where):
    from api.v2.certificates.export import _resolve_issuer_cert
    certs = {'root': _root(pki, days['root']), 'cross': _cross(pki, days['cross'])}
    names = ['root', 'cross'] if order == 'root first' else ['cross', 'root']
    with app.app_context():
        _hold(pki, [certs[n] for n in names], where)
        assert _resolve_issuer_cert(pki.inter) == certs[taken]


def test_equal_ones_are_taken_in_a_stable_order(app, pki):
    from api.v2.certificates.export import _resolve_issuer_cert
    first, second = _root(pki, 30), _root(pki, 30)
    with app.app_context():
        _hold(pki, [first, second], ['trust', 'trust'])
        assert _resolve_issuer_cert(pki.inter) == first
        pki.hold(second)
        assert _resolve_issuer_cert(pki.inter) == second  # a managed CA before the trust store


def test_every_chain_ends_on_the_valid_root(app, auth_client, pki):
    from services.https_binding import with_ca_chain
    root = _root(pki, 30)
    with app.app_context():
        _hold(pki, [pki.old_root, _cross(pki, EXPIRED), root], ['trust'] * 3)
        inter = pki.hold(pki.inter)
        cert_id = pki.store_leaf(inter)
        row = db.session.get(Certificate, cert_id)
        served = with_ca_chain(row, pem(pki.leaf))
    assert x509.load_pem_x509_certificates(served.encode()) == [pki.leaf, pki.inter, root]
    r = auth_client.get(f'/api/v2/certificates/{cert_id}/export?format=pem&include_chain=true&include_root=true')
    assert x509.load_pem_x509_certificates(r.data) == [pki.leaf, pki.inter, root]
    from models import CA
    with app.app_context():
        ca_id = CA.query.filter_by(subject=dn(pki.inter)).first().id
    r = auth_client.get(f'/api/v2/cas/{ca_id}/export?format=pem&include_chain=true')
    assert x509.load_pem_x509_certificates(r.data) == [pki.inter, root]
