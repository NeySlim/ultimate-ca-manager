"""The generic HSM signing route never signs with the key of an authority (#483): what that key
signs goes through its authority, where a CA in the CA/Browser Forum mode checks it first."""
import base64
import uuid

import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from models import CA, db
from tests.test_issue_366_hsm_ecdsa_der import _hsm_ec_key

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


def _bind(app, key_id, cabf_mode=True):
    with app.app_context():
        ca = CA(refid=str(uuid.uuid4()), descr=f'HSM bound {uuid.uuid4().hex[:6]}', serial=0, crt='',
                hsm_key_id=key_id, cabf_mode=cabf_mode)
        db.session.add(ca)
        db.session.commit()
        return ca.id


@pytest.mark.parametrize('cabf_mode', [True, False], ids=['in-mode', 'out-of-mode'])
def test_the_sign_route_refuses_the_key_of_an_authority(app, auth_client, cabf_mode):
    with _hsm_ec_key(app, 'EC-P256', raw=True) as (key_id, _public_key, _digest):
        ca_id = _bind(app, key_id, cabf_mode)
        try:
            r = auth_client.post(f'/api/v2/hsm/keys/{key_id}/sign',
                                 json={'data': base64.b64encode(b'tbs').decode()})
            assert r.status_code == 409, r.get_json()
            assert 'X.509 CA' in r.get_json()['message']
            from models import AuditLog
            with app.app_context():
                (entry,) = AuditLog.query.filter_by(action='hsm_key_used_sign', resource_id=str(key_id)).all()
                assert entry.success is False and 'X.509 CA' in entry.details
        finally:
            with app.app_context():
                db.session.delete(db.session.get(CA, ca_id))
                db.session.commit()


def test_the_service_refuses_it_outside_the_authority_and_signs_for_it(app):
    from services.hsm import HsmService
    from services.hsm.hsm_private_key import load_hsm_private_key
    from services.hsm.key_binding import HsmKeyBound
    with _hsm_ec_key(app, 'EC-P256', raw=True) as (key_id, public_key, digest):
        ca_id = _bind(app, key_id)
        try:
            with app.app_context():
                with pytest.raises(HsmKeyBound):
                    HsmService.sign(key_id, b'tbs')
                signature = load_hsm_private_key(key_id).sign(b'tbs', ec.ECDSA(digest))
                public_key.verify(signature, b'tbs', ec.ECDSA(digest))
        finally:
            with app.app_context():
                db.session.delete(db.session.get(CA, ca_id))
                db.session.commit()


def test_a_second_row_of_the_same_token_key_is_refused_too(app, auth_client):
    """Two key rows naming one token key (same public key) are one key: the unbound row signs nothing."""
    from models.hsm import HsmKey
    with _hsm_ec_key(app, 'EC-P256', raw=True) as (key_id, _public_key, _digest):
        ca_id = _bind(app, key_id)
        with app.app_context():
            bound = db.session.get(HsmKey, key_id)
            twin = HsmKey(provider_id=bound.provider_id, key_identifier=f'{bound.key_identifier}-twin',
                          label=f'{bound.label}-twin', algorithm=bound.algorithm, key_type='asymmetric',
                          purpose='signing', public_key_pem=bound.public_key_pem)
            db.session.add(twin)
            db.session.commit()
            twin_id = twin.id
        try:
            r = auth_client.post(f'/api/v2/hsm/keys/{twin_id}/sign', json={'data': base64.b64encode(b'tbs').decode()})
            assert r.status_code == 409 and 'X.509 CA' in r.get_json()['message'], r.get_json()
            from services.hsm import HsmService
            from services.hsm.key_binding import HsmKeyBound
            with app.app_context(), pytest.raises(HsmKeyBound):
                HsmService.sign(twin_id, b'tbs')
        finally:
            with app.app_context():
                db.session.delete(db.session.get(CA, ca_id))
                db.session.query(HsmKey).filter_by(id=twin_id).delete()
                db.session.commit()
