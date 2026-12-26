"""The key of a CA in the CA/Browser Forum mode signs no timestamp token (#483, BR 7.1.2.3): /tsa
answers 503, the dashboard does not count that path, and the setting is refused without a dedicated
signer, as the preflight's cabf.bound_tsa says."""
import json
import uuid

import pytest
from asn1crypto import tsp

from models import CA, db
from tests.test_tsa_dedicated_signer_default import KEY, _post, tsa  # noqa: F401 (fixture)

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


def _ca(app, create_ca, mode):
    ca = create_ca(cn=f'CABF TSA {uuid.uuid4().hex[:6]}')
    with app.app_context():
        row = db.session.get(CA, ca['id'])
        row.cabf_mode = mode  # set on the row: the mode's own activation is tested elsewhere
        db.session.commit()
        return row.refid


@pytest.mark.parametrize('mode', [True, False], ids=['in-mode', 'out-of-mode'])
def test_tsa_does_not_sign_with_the_key_of_a_ca_in_the_mode(app, client, create_ca, tsa, mode):
    from services.tsa_service import tsa_ca_certificate_path_ready
    tsa(tsa_ca_refid=_ca(app, create_ca, mode), **{KEY: 'false'})
    r = _post(client, b'cabf')
    if mode:
        assert r.status_code == 503 and r.data == b'TSA configuration invalid'
    else:
        assert r.status_code == 200
        assert tsp.TimeStampResp.load(r.data)['status']['status'].native == 'granted'
    with app.app_context():
        assert tsa_ca_certificate_path_ready() is not mode


@pytest.mark.parametrize('strict', [True, False], ids=['dedicated-required', 'ca-signs'])
def test_a_ca_in_the_mode_is_not_chosen_without_a_dedicated_signer(app, auth_client, create_ca, tsa, strict):
    tsa(**{KEY: 'true' if strict else 'false'})
    refid = _ca(app, create_ca, True)
    r = auth_client.patch('/api/v2/tsa/config', content_type='application/json',
                          data=json.dumps({'ca_refid': refid}))
    assert r.status_code == 400 and 'BR 7.1.2.3' in r.get_json()['message'], r.get_json()
    plain = _ca(app, create_ca, False)
    r = auth_client.patch('/api/v2/tsa/config', content_type='application/json',
                          data=json.dumps({'ca_refid': plain}))
    assert r.status_code == 200, r.get_json()


@pytest.mark.parametrize('with_ca', [True, False], ids=['ca-named', 'signer-alone'])
def test_dropping_the_dedicated_signer_of_a_ca_in_the_mode_is_refused(app, auth_client, create_ca, tsa, with_ca):
    """The same answer whether the request names the unchanged CA or the signer alone."""
    refid = _ca(app, create_ca, True)
    tsa(tsa_ca_refid=refid, tsa_signer_cert_refid=str(uuid.uuid4()), **{KEY: 'true'})
    r = auth_client.patch('/api/v2/tsa/config', json={'signer_cert_refid': '', **({'ca_refid': refid} if with_ca else {})})
    assert r.status_code == 400 and 'BR 7.1.2.3' in r.get_json()['message'], r.get_json()
