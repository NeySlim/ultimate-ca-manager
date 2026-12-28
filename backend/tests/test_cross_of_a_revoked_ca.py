"""Once a CA is revoked, UCM presents none of its cross-certificates, nor a revoked one, anywhere:
its key would stay accepted through them (RFC 5280 §3.3, §6.1)."""
import base64
from types import SimpleNamespace

import pytest
from cryptography import x509
from cryptography.hazmat.primitives.serialization import Encoding, pkcs7

from models import CA, db
from models.ca_cross_certificate import CACrossCertificate
from tests.fixtures.ca_key_world import build_key_world
from tests.fixtures.cross_pki import openssl_verify, pem

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


@pytest.fixture
def world(app, auth_client):
    return build_key_world(app, served=True)


@pytest.fixture(params=['revoked', 'recorded by the parent only', 'cross revoked'])
def withdrawn(request, app, auth_client, world):
    """The three states a cross-certificate must not be presented in; the CA's stay is without its cross."""
    from models import RevokedSerial
    with app.app_context():
        ca = db.session.get(CA, world.ca)
        if request.param == 'revoked':
            ca.revoked, ca.revoke_reason = True, 'superseded'
        elif request.param == 'cross revoked':
            db.session.get(CACrossCertificate, world.ids['r2']).revoked = True
        else:
            db.session.add(RevokedSerial(caref=db.session.get(CA, world.r1).refid, valid_to=ca.valid_to,
                                         serial_number=str(world.current.serial_number), revoke_reason='superseded'))
        db.session.commit()
    return world


def _pems(raw):
    return [c.fingerprint(c.signature_hash_algorithm) for c in x509.load_pem_x509_certificates(raw)]


def _has_cross(raw, world):
    return any(c.serial_number == world.by_r2.serial_number for c in x509.load_pem_x509_certificates(raw))


def test_it_is_presented_while_nothing_is_revoked(app, auth_client, world):
    r = auth_client.get(f'/api/v2/certificates/{world.leaf_id}/export?format=pem&include_chain=true')
    assert r.status_code == 200 and _has_cross(r.data, world)


def test_the_default_export_of_a_leaf_leaves_it_out(app, auth_client, withdrawn):
    r = auth_client.get(f'/api/v2/certificates/{withdrawn.leaf_id}/export?format=pem&include_chain=true')
    assert r.status_code == 200 and not _has_cross(r.data, withdrawn)
    with app.app_context():
        r2 = base64.b64decode(db.session.get(CA, withdrawn.r2).crt).decode()
    chain = [pem(c) for c in x509.load_pem_x509_certificates(r.data)[1:]]
    assert not openssl_verify(withdrawn.leaf, [r2], chain)[0]


@pytest.mark.parametrize('path', ['certificates', 'cas'])
def test_a_chain_asked_through_it_is_refused(auth_client, withdrawn, path):
    ident = withdrawn.leaf_id if path == 'certificates' else withdrawn.ca
    r = auth_client.get(f"/api/v2/{path}/{ident}/export?format=pem&include_chain=true"
                        f"&chain_variant=cross:{withdrawn.ids['r2']}")
    assert r.status_code == 400, r.data
    assert 'revoked' in r.get_json()['message']


def test_it_stays_exportable_alone(auth_client, withdrawn):
    r = auth_client.get(f"/api/v2/cas/{withdrawn.ca}/cross-certificates/{withdrawn.ids['r2']}/export")
    assert r.status_code == 200 and _has_cross(r.data, withdrawn)


def test_aia_serves_the_ca_certificate_alone(app, client, withdrawn):
    with app.app_context():
        refid = db.session.get(CA, withdrawn.ca).refid
    served = x509.load_der_x509_certificate(client.get(f'/ca/{refid}.cer').data)
    assert served.serial_number == withdrawn.current.serial_number
    bundle = {c.serial_number for c in pkcs7.load_der_pkcs7_certificates(client.get(f'/ca/{refid}.p7c').data)}
    assert withdrawn.by_r2.serial_number not in bundle
    assert client.get(f"/ca/{refid}/cross/{withdrawn.ids['r2']}.cer").status_code == 404


def test_no_protocol_offers_it(app, withdrawn):
    """ACME (default and alternates), EST cacerts, SCEP GetCACert, deployments."""
    from models import Certificate
    from services.deploy.service import DeployService
    from services.scep.scep_service import SCEPService
    from utils.ca_chain import AUTO, anchor_chain, chain_variants, issuer_chain
    ref = f"cross:{withdrawn.ids['r2']}"
    with app.app_context():
        ca = db.session.get(CA, withdrawn.ca)
        assert all(link.cross is None for link in issuer_chain(ca, AUTO))
        assert all(link.cross is None for link in anchor_chain(ca))
        assert ref not in {v['id'] for v in chain_variants(ca) if v['servable']}
        leaf = db.session.get(Certificate, withdrawn.leaf_id)
        assert DeployService.push_chain_variant(leaf, ref) == 'auto'
        with pytest.raises(ValueError):
            DeployService.check_chain_variant(leaf, ref)
        scep = SimpleNamespace(ca=ca, ca_cert=x509.load_pem_x509_certificate(base64.b64decode(ca.crt)))
        assert withdrawn.by_r2.serial_number not in {c.serial_number for c in SCEPService.get_ca_chain(scep)}


def test_it_cannot_be_served_again(auth_client, withdrawn):
    r = auth_client.patch(f"/api/v2/cas/{withdrawn.ca}/cross-certificates/{withdrawn.ids['r2']}", json={'served': True})
    assert r.status_code == 409, r.data
    row = auth_client.get(f"/api/v2/cas/{withdrawn.ca}/cross-certificates/{withdrawn.ids['r2']}").get_json()['data']
    assert row['servable'] is False


def test_the_list_of_cas_says_no_cross_is_served(auth_client, withdrawn):
    rows = {c['id']: c for c in auth_client.get('/api/v2/cas').get_json()['data']}
    detail = auth_client.get(f'/api/v2/cas/{withdrawn.ca}').get_json()['data']
    for shown in (rows[withdrawn.ca], detail):
        assert shown['cross_certificate_served'] is False, shown
