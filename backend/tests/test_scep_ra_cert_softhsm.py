"""A CA whose key is on an HSM (SoftHSM) issues the RA certificate of a SCEP profile (#481):
the RA is signed through the provider, its own key generated and kept in UCM."""
import base64
import uuid
from unittest.mock import patch

from cryptography import x509

from models import CA, Certificate, db
from models.scep import ScepProfile
from services.scep import ra_cert
from tests.test_hsm_brainpool import _drop_provider, _mk_provider_row, needs_softhsm, softhsm  # noqa: F401


@needs_softhsm
def test_an_hsm_ca_issues_the_ra(app, auth_client, softhsm):  # noqa: F811
    real = softhsm()
    pid = _mk_provider_row(app, 'pkcs11', f'ra-softhsm-{uuid.uuid4().hex[:6]}')
    ca_id = profile_id = None
    try:
        with patch('services.hsm.HsmService._get_provider_instance', return_value=real):
            r = auth_client.post('/api/v2/cas', json={
                'type': 'root', 'commonName': f'ra-hsm-root-{uuid.uuid4().hex[:6]}.test',
                'organization': 'T', 'validityYears': 5, 'hsm_provider_id': pid,
                'hsm_key_label': f'ra-{uuid.uuid4().hex[:6]}', 'hsm_key_algorithm': 'RSA-3072'})
            assert r.status_code in (200, 201), r.get_json()
            ca_id = r.get_json()['data']['id']
            with app.app_context():
                ca = db.session.get(CA, ca_id)
                assert ca.hsm_key_id and not ca.prv
                profile = ScepProfile(name=f'ra-hsm-{ca_id}', url_slug=f'ra-hsm-{ca_id}',
                                      ca_refid=ca.refid, ra_enabled=True)
                db.session.add(profile)
                db.session.commit()
                profile_id = profile.id
                key, cert = ra_cert.ra_for_profile(profile)
                cert.verify_directly_issued_by(
                    x509.load_pem_x509_certificate(base64.b64decode(ca.crt)))
                usage = cert.extensions.get_extension_for_class(x509.KeyUsage).value
                assert usage.digital_signature and usage.key_encipherment
                assert key.public_key().public_numbers() == cert.public_key().public_numbers()
                # The CA's key never decrypts here: only the RA can
                assert [c.role for c in ra_cert.decrypt_candidates(profile)] == ['current']
    finally:
        with app.app_context():
            if profile_id:
                for row in Certificate.query.filter_by(source='scep_ra', caref=db.session.get(CA, ca_id).refid):
                    row.revoked = True
                db.session.delete(db.session.get(ScepProfile, profile_id))
                db.session.commit()
                for row in Certificate.query.filter_by(source='scep_ra', caref=db.session.get(CA, ca_id).refid):
                    db.session.delete(row)
                db.session.commit()
        if ca_id:
            with patch('services.hsm.HsmService._get_provider_instance', return_value=real):
                auth_client.delete(f'/api/v2/cas/{ca_id}')
        _drop_provider(app, pid)
