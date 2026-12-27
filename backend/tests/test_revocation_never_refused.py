"""A revocation obtains no name and may be urgent: approvals that do not combine queue it under the policy of the
most votes, and nothing that does not read refuses it."""
import base64
import json
import types

import pytest

from models import CA, AuthCertificate, Certificate, db
from models.acme_models import AcmeLocalDomain
from models.policy import ApprovalRequest, CertificatePolicy
from services import approval_gate
from tests.protocol_approval_support import requests_of
from tests.test_approval_names import operator  # noqa: F401
from tests.test_certificate_one_name import _tag, groups  # noqa: F401
from tests.test_policy_conflicts import (  # noqa: F401
    BOTH, PROD, SANDBOX, TORN, _forget_domains, _held, _order, policies)

pytestmark = pytest.mark.usefixtures('drop_new_users', 'drop_new_cas_and_certificates')
WHY = {'reason': 'keyCompromise'}
REVOKES = ('revocation',)


@pytest.fixture
def issue(auth_client, create_ca):
    def make(names=BOTH, ca_id=None):
        ca_id = ca_id or create_ca(cn=f'Revoked CA {_tag()}')['id']
        r = auth_client.post('/api/v2/certificates', json={'cn': names[0], 'san_dns': list(names), 'ca_id': ca_id})
        return ca_id, r.get_json()['data']['id']
    return make


def _revoked(app, cert_id):
    with app.app_context():
        return bool(db.session.get(Certificate, cert_id).revoked)


def _enrolment(app, create_user, cert_id):
    user = create_user()
    with app.app_context():
        row = db.session.get(Certificate, cert_id)
        enrolled = AuthCertificate(user_id=user['id'], cert_pem=base64.b64decode(row.crt), cert_serial=row.serial_number,
                                   cert_subject=row.subject)
        db.session.add(enrolled)
        db.session.commit()
        return enrolled.id


# --- approvals that do not combine

@pytest.mark.parametrize('wanted, governs', [
    (TORN, 1), (((SANDBOX, 1, 0), (PROD, 1, 1)), 0), (((SANDBOX, 2, 0), (PROD, 1, None)), 0),
    (((SANDBOX, 2, None), (PROD, 2, 1)), 1), ((*TORN, (None, 5, None)), 1)],
    ids=['votes', 'priority', 'comparable', 'comparable-group', 'no-name-left'])
@pytest.mark.parametrize('how', ['one', 'bulk', 'user'])
def test_a_certificate(app, issue, operator, create_user, policies, how, wanted, governs):  # noqa: F811
    ca_id, cert_id = issue()
    ids = policies(ca_id, *wanted, operations=REVOKES)
    if how == 'bulk':
        body = operator.post('/api/v2/certificates/bulk/revoke', json={'ids': [cert_id], **WHY}).get_json()['data']
        assert not body['failed'] and [p['id'] for p in body['pending_approval']] == [cert_id], body
    else:
        path = f'certificates/{cert_id}' if how == 'one' else f'user-certificates/{_enrolment(app, create_user, cert_id)}'
        r = operator.post(f'/api/v2/{path}/revoke', json=WHY)
        assert r.status_code == 200 and r.get_json()['data']['approval_required'], r.data
    assert _held(app, ids) == [int(i == governs) for i in range(len(ids))] and not _revoked(app, cert_id)


@pytest.mark.parametrize('general_votes, governs', [(5, 1), (1, 0)])
@pytest.mark.parametrize('others', [{'san_ip': ['192.0.2.7']}, {'cn': 'WIN11'}], ids=['ip', 'one-label'])
def test_names_that_are_not_dns_count_for_the_most_votes(app, auth_client, create_ca, operator, policies, others, general_votes, governs):  # noqa: F811
    ca_id = create_ca(cn=f'Revoked CA {_tag()}')['id']
    r = auth_client.post('/api/v2/certificates', json={'cn': 'bob.sandbox.test', 'san_dns': ['bob.sandbox.test'], 'ca_id': ca_id, **others})
    ids = policies(ca_id, (SANDBOX, 1, 0), (None, general_votes, 1), operations=REVOKES)
    r = operator.post(f"/api/v2/certificates/{r.get_json()['data']['id']}/revoke", json=WHY)
    assert r.status_code == 200 and r.get_json()['data']['approval_required'], r.data
    assert _held(app, ids) == [int(i == governs) for i in range(2)]


@pytest.mark.parametrize('stored', ['not json', '"revocation"', 'null'])
def test_a_policy_whose_operations_do_not_read_governs_them_all(app, issue, operator, policies, stored):  # noqa: F811
    ca_id, cert_id = issue()
    ids = policies(ca_id, (None, 1, None), operations=REVOKES)
    with app.app_context():
        db.session.get(CertificatePolicy, ids[0]).operations = stored
        db.session.commit()
    r = operator.post(f'/api/v2/certificates/{cert_id}/revoke', json=WHY)
    assert r.status_code == 200 and _held(app, ids) == [1] and not _revoked(app, cert_id)


@pytest.mark.parametrize('mine, theirs, governs', [
    ((None, 1, 0), (None, 2, 1), 1), ((None, 1, 0), (None, 1, 1), 0), ((None, 1, None), (None, 1, 1), 1),
    ((None, 3, 0), (None, 1, None), 0)], ids=['votes', 'priority', 'comparable-group', 'comparable-votes'])
@pytest.mark.parametrize('asked', ['first', 'second'])
def test_a_pair_under_two_policies(app, issue, policies, mine, theirs, governs, asked):
    """Whichever member is asked about, the same policy holds the one request."""
    (ca_a, a), (ca_b, b) = issue(), issue()
    ids = [*policies(ca_a, mine, operations=REVOKES), *policies(ca_b, theirs, operations=REVOKES)]
    with app.app_context():
        db.session.get(CertificatePolicy, ids[1]).priority = 2
        db.session.commit()
        pair = [db.session.get(Certificate, i) for i in ((a, b) if asked == 'first' else (b, a))]
        user = types.SimpleNamespace(id=None, role='operator')
        assert approval_gate.revocation_policy_for(*pair).id == ids[governs]
        assert approval_gate.queue_revocation(user, pair[0], reason='keyCompromise', partner=pair[1])[0].id == ids[governs]
    assert _held(app, ids) == [int(i == governs) for i in range(2)]


@pytest.mark.parametrize('what', ['ca', 'ca-reason', 'cross', 'cross-reason'])
def test_a_ca_and_a_cross_certificate(app, create_ca, operator, policies, what):  # noqa: F811
    parent = create_ca(cn=f'Revoked parent {_tag()}')['id']
    sub = create_ca(cn=f'Revoked sub {_tag()}', type='intermediate', parentCAId=parent)['id']
    with app.app_context():
        db.session.get(CA, sub).subject = f'CN={BOTH[0]},CN={BOTH[1]}'
        db.session.commit()
    ids = policies(parent, *TORN, operations=REVOKES)
    if what == 'ca':
        r = operator.post(f'/api/v2/cas/{sub}/revoke', json={'reason': 'superseded'})
        assert r.status_code == 200 and r.get_json()['data']['approval_required'], r.data
    else:
        user = types.SimpleNamespace(id=None, role='operator')
        with app.app_context():
            ca, issuer = db.session.get(CA, sub), db.session.get(CA, parent)
            asked = {'reason': 'superseded', 'reason_only': what.endswith('reason')}
            if what == 'ca-reason':
                approval_gate.queue_ca_revocation(user, ca, issuer, **asked)
            else:
                approval_gate.queue_cross_revocation(user, types.SimpleNamespace(id=1, ca=ca, serial_number='1'), issuer, **asked)
    assert _held(app, ids) == [0, 1]


def test_who_cannot_queue_is_told_the_same_policy(app, request, client, acme_ca, policies):  # noqa: F811
    """ACME revokeCert waits for nobody: it names the policy, as for one policy alone."""
    from cryptography import x509
    from cryptography.hazmat.primitives.serialization import Encoding
    from tests.test_acme_server_rfc_conformance import _b64u, _signed
    from tests.test_protocol_approval_acme_renewal import new_account, order_status
    ca_id, account = acme_ca[0], new_account(app)
    with app.app_context():
        db.session.add_all(AcmeLocalDomain(domain=d, issuing_ca_id=ca_id) for d in ('sandbox.test', 'prod.test'))
        db.session.commit()
    request.addfinalizer(lambda: _forget_domains(app))
    status, order_id = order_status(client, account, list(BOTH), app)
    assert status == 'valid'
    ids = policies(ca_id, *TORN, operations=REVOKES)
    with app.app_context():
        row = _order(order_id).certificate
        cert_id, der = row.id, x509.load_pem_x509_certificate(base64.b64decode(row.crt)).public_bytes(Encoding.DER)
        name = db.session.get(CertificatePolicy, ids[1]).name
    r = _signed(client, account, '/acme/revoke-cert', {'certificate': _b64u(der), 'reason': 1})
    assert r.status_code == 403 and f'policy "{name}"' in r.get_json()['detail'], r.data
    assert _held(app, ids) == [0, 0] and not _revoked(app, cert_id)


# --- what does not read

def _spoil(app, cert_id, pid, what):
    with app.app_context():
        if what == 'names':
            db.session.get(Certificate, cert_id).crt = 'bm90IGEgY2VydGlmaWNhdGU='
        else:
            db.session.get(CertificatePolicy, pid).rules = json.dumps(
                {'rules': [1], 'restrictions': {'san_restrictions': 5}, 'pattern': {'san_restrictions': {'dns_pattern': 5}}}[what])
        db.session.commit()


UNREADABLE = ('names', 'rules', 'restrictions', 'pattern')


@pytest.mark.parametrize('how, what', [(h, w) for h in ('one', 'bulk', 'user') for w in UNREADABLE
                                       if (h, w) != ('user', 'names')])  # an enrolment is known by its certificate
def test_what_does_not_read_is_queued_and_can_be_approved(app, issue, operator, auth_client, create_user, policies,  # noqa: F811
                                                          how, what):
    ca_id, cert_id = issue()
    enrolment = _enrolment(app, create_user, cert_id) if how == 'user' else None
    ids = policies(ca_id, (SANDBOX, 1, None), operations=REVOKES)
    _spoil(app, cert_id, ids[0], what)
    if how == 'bulk':
        body = operator.post('/api/v2/certificates/bulk/revoke', json={'ids': [cert_id], **WHY}).get_json()['data']
        assert not body['failed'], body
        approval_id = body['pending_approval'][0]['approval_id']
    else:
        path = f'certificates/{cert_id}' if how == 'one' else f'user-certificates/{enrolment}'
        r = operator.post(f'/api/v2/{path}/revoke', json=WHY)
        assert r.status_code == 200, r.data
        approval_id = r.get_json()['data']['approval_id']
    assert _held(app, ids) == [1] and not _revoked(app, cert_id)
    with app.app_context():
        summary = db.session.get(ApprovalRequest, approval_id).to_dict()['request_summary']
        assert summary['names'] and not summary['unreadable'], summary
    r = auth_client.post(f'/api/v2/approvals/{approval_id}/approve', json={})
    assert r.status_code == 200 and _revoked(app, cert_id), r.data


@pytest.mark.parametrize('what', UNREADABLE)
def test_an_administrator_revokes_whatever_does_not_read(app, issue, auth_client, policies, what):
    ca_id, cert_id = issue()
    ids = policies(ca_id, (SANDBOX, 1, None), operations=REVOKES)
    _spoil(app, cert_id, ids[0], what)
    r = auth_client.post(f'/api/v2/certificates/{cert_id}/revoke', json=WHY)
    assert r.status_code == 200 and _revoked(app, cert_id), r.data


@pytest.mark.parametrize('how', ['one', 'bulk'])
def test_an_unreadable_certificate_no_policy_may_hold_is_revoked_at_once(app, issue, operator, create_ca, policies, how):  # noqa: F811
    _ca_id, cert_id = issue()
    elsewhere = create_ca(cn=f'Revoked other {_tag()}')['id']
    ids = policies(elsewhere, (None, 1, None), operations=REVOKES) + policies(_ca_id, (None, 1, None), operations=('issuance',))
    _spoil(app, cert_id, ids[0], 'names')
    path, body = (f'{cert_id}/revoke', WHY) if how == 'one' else ('bulk/revoke', {'ids': [cert_id], **WHY})
    assert operator.post(f'/api/v2/certificates/{path}', json=body).status_code == 200
    assert _held(app, ids) == [0, 0] and _revoked(app, cert_id)


@pytest.mark.parametrize('wanted, spoilt, governs', [
    # the unreadable policy may hold it; the one whose pattern covers no name does not
    (((SANDBOX, 1, 0), (PROD, 2, 1), ('*.other.test', 5, 1)), 0, 1),
    (((SANDBOX, 3, 0), (PROD, 2, 1), ('*.other.test', 5, 1)), 0, 0),
    (((SANDBOX, 1, None), (PROD, 1, 1)), 0, 1)])
def test_an_unreadable_policy_takes_part_and_the_most_demanding_holds(app, issue, policies, wanted, spoilt, governs):
    ca_id, cert_id = issue()
    ids = policies(ca_id, *wanted, operations=REVOKES)
    _spoil(app, cert_id, ids[spoilt], 'rules')
    with app.app_context():
        assert approval_gate.revocation_policy_for(db.session.get(Certificate, cert_id)).id == ids[governs]


@pytest.mark.parametrize('column', ['is_active', 'requires_approval'])
def test_a_policy_that_holds_nothing_holds_no_unreadable_certificate(app, issue, policies, column):
    ca_id, cert_id = issue()
    ids = policies(ca_id, (None, 1, None), operations=REVOKES)
    _spoil(app, cert_id, ids[0], 'names')
    with app.app_context():
        row = db.session.get(Certificate, cert_id)
        assert approval_gate.revocation_policy_for(row).id == ids[0]
        setattr(db.session.get(CertificatePolicy, ids[0]), column, False)
        db.session.commit()
        assert approval_gate.revocation_policy_for(row) is None


@pytest.mark.parametrize('what, governs', [('names', 0), ('rules', 1)])
def test_an_issuing_ca_that_cannot_be_told_may_be_any(app, issue, policies, what, governs):
    """A certificate that does read and is of no CA held here falls under no policy of a CA."""
    from tests.test_certificate_one_name import _cert, _directory, _stored
    from tests.test_policy_conflicts import KEY
    ca_id, cert_id = issue()
    ids = [*policies(ca_id, (None, 2, None), operations=REVOKES), *policies(None, (SANDBOX, 1, None), operations=REVOKES)]
    _spoil(app, cert_id, ids[1], what)
    with app.app_context():
        crt = db.session.get(Certificate, cert_id).crt if what == 'names' else _stored(_cert(KEY, _directory('x.sandbox.test')))
        assert approval_gate.revocation_policy_for(Certificate(id=0, crt=crt)).id == ids[governs]


def test_an_unreadable_member_does_not_block_its_pair(app, issue, policies):
    (ca_a, a), (ca_b, b) = issue(['free.test']), issue()
    ids = policies(ca_b, (SANDBOX, 1, None), operations=REVOKES)
    _spoil(app, b, None, 'names')
    user = types.SimpleNamespace(id=None, role='operator')
    for asked, partner in ((a, b), (b, a)):
        with app.app_context():
            policy, _approval = approval_gate.queue_revocation(
                user, db.session.get(Certificate, asked), reason='keyCompromise', partner=db.session.get(Certificate, partner))
            assert policy.id == ids[0]
    assert len(requests_of(app, ids[0])) == 2


@pytest.mark.parametrize('template_id, crt, held', [
    ('not an id', None, True), (None, None, False), (None, 'bm90IGEgY2VydGlmaWNhdGU=', False)])
def test_an_unreadable_template_may_be_any(app, issue, policies, template_id, crt, held):
    from models import CertificateTemplate
    ca_id, cert_id = issue()
    ids = policies(ca_id, (None, 1, None), operations=REVOKES)
    with app.app_context():
        template = CertificateTemplate(name=f'revoked-{_tag()}', template_type='server', extensions_template='{}')
        db.session.add(template)
        db.session.flush()
        db.session.get(CertificatePolicy, ids[0]).template_id = template.id
        db.session.commit()
        try:
            stored = db.session.get(Certificate, cert_id)
            row = Certificate(id=0, crt=crt or stored.crt, caref=stored.caref, template_id=template_id)
            found = approval_gate.revocation_policy_for(row)
            assert (found and found.id) == (ids[0] if held else None)
        finally:
            db.session.rollback()
            db.session.get(CertificatePolicy, ids[0]).template_id = None
            db.session.delete(template)
            db.session.commit()


@pytest.mark.parametrize('role', ['operator', 'admin'])
def test_an_unreadable_ca_certificate(app, create_ca, policies, role):
    parent, ca_id = (create_ca(cn=f'Revoked CA {_tag()}')['id'] for _ in range(2))
    ids = policies(parent, (None, 1, None), operations=REVOKES)
    with app.app_context():
        ca, issuer = db.session.get(CA, ca_id), db.session.get(CA, parent)
        ca.crt = 'bm90IGEgY2VydGlmaWNhdGU='
        db.session.commit()
        user = types.SimpleNamespace(id=None, role=role)
        policy, approval = approval_gate.queue_ca_revocation(user, ca, issuer, reason='keyCompromise')
        assert (policy and policy.id) == (ids[0] if role == 'operator' else None)
        if approval is not None:
            from api.v2.policies import _approval_target_gone
            assert _approval_target_gone(approval) is None


from tests.test_protocol_approval_acme import acme_ca  # noqa: E402,F401
