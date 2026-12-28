"""Where a revocation stands when the module that holds the CA key cannot sign: the answer comes from what
is on record of the module, which is never asked again for it."""
import pytest

from models import CA, HsmKey, db
from tests.hsm_module_support import ask_ocsp, hsm_ca, issue, module, needs_module  # noqa: F401
from tests.test_hsm_wrong_key import _fresh_lanes, _swap  # noqa: F401

pytestmark = [needs_module, pytest.mark.usefixtures('drop_new_config_rows', 'drop_new_cas_and_certificates')]


def _revoke(client, cert_id):
    r = client.post(f'/api/v2/certificates/{cert_id}/revoke', json={'reason': 'superseded'})
    assert r.status_code == 200, r.data
    return r.get_json()['data']['revocation_publication']


@pytest.mark.parametrize('distributed', [True, False])
def test_a_suspended_module_answers_no_client(app, auth_client, client, module, distributed):  # noqa: F811
    """The responder says tryLater: no revocation is told as published by OCSP."""
    provider_id, ca = hsm_ca(auth_client, module)
    first, second = (issue(auth_client, ca['id']).get_json()['data']['id'] for _ in range(2))
    assert auth_client.patch(f"/api/v2/cas/{ca['id']}", json={'cdp_enabled': distributed}).status_code == 200
    assert _revoke(auth_client, first)['status'] == 'published'
    module.change_pin('9999')
    assert ask_ocsp(app, client, ca['id']) == 'TRY_LATER'
    asked = module.logins()
    told = _revoke(auth_client, second)
    assert (told['status'], told['ocsp'], told['cause']) == ('pending', 'unavailable', 'hsm_unreachable')
    assert module.logins() == asked
    r = auth_client.put(f'/api/v2/hsm/providers/{provider_id}', json={'config': module.config(pin='9999')})
    assert r.status_code == 200, r.data
    assert auth_client.post(f"/api/v2/crl/{ca['id']}/regenerate").status_code == 200
    detail = auth_client.get(f'/api/v2/certificates/{second}').get_json()['data']
    assert detail['revocation_publication']['status'] == 'published'


def test_a_module_that_holds_another_key_is_a_mismatch(app, auth_client, module):  # noqa: F811
    """Not an outage: checking the provider would mend nothing."""
    _provider_id, ca = hsm_ca(auth_client, module)
    cert_id = issue(auth_client, ca['id']).get_json()['data']['id']
    _swap(module, app, ca['id'], 'EC-P256')
    told = _revoke(auth_client, cert_id)
    assert (told['status'], told['cause']) == ('pending', 'key_mismatch')
    with app.app_context():
        row = db.session.get(CA, ca['id'])
        assert row.crl_failure == 'key_mismatch'
        assert db.session.get(HsmKey, row.hsm_key_id).provider.failure_cause is None
