"""An approved WSTEP request is issued with the names its approver read, or not at all: the directory is
read again at the decision, and a name it gives since then was never judged."""
import json

import pytest

from models import db
from models.policy import ApprovalRequest
from services import approval_names
from services.ad_connector import lookup as ad_lookup
from tests.protocol_approval_support import approval_policy, approve, requests_of
from tests.test_windows_profile_cn_pattern_audit import SIDS, _identity, homonyms, patterned  # noqa: F401
from tests.test_windows_profile_routing import _issue, world  # noqa: F401
from tests.test_wstep_kerberos_no_template import MACHINE, _csr, _issued_count, _post, realm_a  # noqa: F401
from tests.windows_profile_support import windows_profiles_restored  # noqa: F401

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')
CHANGED = 'The WSTEP request can no longer be issued: its names changed since the approval request'


def _decided(auth_client, approval_id):
    return auth_client.post(f'/api/v2/approvals/{approval_id}/approve', json={'comment': 'ok'}).get_json()


@pytest.mark.parametrize('now, before_3_13, issued', [
    ('dc1.prod.test', False, False), ('hosta.c04a.test', False, True), ('dc1.prod.test', True, True)],
    ids=['renamed', 'unchanged', 'held-before-3.13'])
def test_a_machine_renamed_since_its_request_is_not_issued(app, client, auth_client, world, realm_a,  # noqa: F811
                                                           monkeypatch, now, before_3_13, issued):
    with approval_policy(app, world['cas']['A']['id'], 'names-kerberos') as pid:
        assert b'Pending' in _post(client, world, MACHINE, _csr(template_oid=realm_a['machine'])).data
        (approval_id, _s, data, _c), = requests_of(app, pid, 'wstep_request')
        assert data['names'] == ['CN:hosta.c04a.test', 'DNS:hosta.c04a.test']
        if before_3_13:
            with app.app_context():
                row = db.session.get(ApprovalRequest, approval_id)
                row.request_data = json.dumps({k: v for k, v in data.items() if k not in ('names', 'trigger_names')})
                db.session.commit()
        monkeypatch.setattr(ad_lookup, 'lookup_computer_dns_hostname', lambda config, sam: now)
        count = _issued_count(app, world)
        if issued:
            approve(auth_client, approval_id)
        else:
            body = _decided(auth_client, approval_id)
            assert body['message'] == 'Request closed' and body['data']['issue_error'] == CHANGED, body
            assert requests_of(app, pid, 'wstep_request')[0][1] == 'rejected'
        assert _issued_count(app, world) == count + issued


@pytest.mark.parametrize('renamed', [True, False])
def test_a_renewal_the_directory_renames_is_not_issued(app, client, auth_client, world, homonyms, monkeypatch,  # noqa: F811
                                                       renamed):
    from tests.test_windows_profile_renewal import _enrolled, _renew_xml
    by_sid = {sid: sam for sam, sid in SIDS.items()}
    monkeypatch.setattr(ad_lookup, 'lookup_account_by_sid', lambda config, sid: by_sid[sid])
    old, key = _enrolled(client, world, 'usera@C04A.TEST', 'names-usera')
    with approval_policy(app, world['cas']['A']['id'], 'names-renewal') as pid:
        assert b'Pending' in _renew_xml(client, old, key).data
        (approval_id, _s, data, _c), = requests_of(app, pid, 'wstep_request')
        assert data['operation'] == 'renew' and set(data['names']) == set(approval_names.object_names(old))
        if renamed:
            monkeypatch.setattr(ad_lookup, 'lookup_user_ad_identity',
                                lambda config, sam: dict(_identity('Domain Admin'), sam_account_name=sam))
            assert _decided(auth_client, approval_id)['data']['issue_error'] == CHANGED
        else:
            approve(auth_client, approval_id)
