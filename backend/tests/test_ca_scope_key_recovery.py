"""Key recovery and the CA scope (#464).

A recovery request names a certificate: an account limited to CA1 opens, lists and reads the
requests of CA1's certificates only, and a CA2 request is not found. The key leaves only while
write:key_recovery still covers the certificate's CA, read when it is downloaded.
"""
import pytest

from models import Certificate, db
from models.ca_scope import CustomRoleCAScope
from models.key_recovery import STATUS_APPROVED, STATUS_PENDING, KeyRecoveryRequest
from tests.ca_scope_b2_support import scoped  # noqa: F401 (fixture)

pytestmark = pytest.mark.usefixtures('drop_new_users')

RECOVERER = ('read:certificates', 'read:key_recovery', 'write:key_recovery')


@pytest.fixture
def recovery_of(app, scoped):  # noqa: F811
    """``make(cert_id, status, requester)``: a recovery request; removed after the test."""
    made = []

    def make(cert_id, status=STATUS_PENDING, requester=None):
        with app.app_context():
            cert = db.session.get(Certificate, cert_id)
            row = KeyRecoveryRequest(cert_id=cert.id, cert_refid=cert.refid, cert_cn=cert.subject_cn or cert.descr,
                                     reason='scope test', status=status, requested_by='scope-test',
                                     requested_by_id=requester)
            db.session.add(row)
            db.session.commit()
            made.append(row.id)
            return row.id
    yield make
    with app.app_context():
        KeyRecoveryRequest.query.filter(
            KeyRecoveryRequest.id.in_(made) | KeyRecoveryRequest.cert_id.in_([scoped.cert1, scoped.cert2])
        ).delete(synchronize_session=False)
        db.session.commit()


def test_a_request_is_opened_on_a_certificate_of_the_scope_only(scoped, recovery_of):  # noqa: F811
    client = scoped.client(scoped=RECOVERER)
    assert client.post(f'/api/v2/certificates/{scoped.cert2}/key-recovery',
                       json={'reason': 'lost'}).status_code == 404
    assert client.post(f'/api/v2/certificates/{scoped.cert1}/key-recovery',
                       json={'reason': 'lost'}).status_code == 201


def test_a_global_recoverer_needs_no_read_on_certificates(scoped, recovery_of):  # noqa: F811
    """write:key_recovery on every CA opens a request as in 3.4, without read:certificates."""
    client = scoped.client(permissions=('read:key_recovery', 'write:key_recovery'), scoped=())
    assert client.post(f'/api/v2/certificates/{scoped.cert2}/key-recovery',
                       json={'reason': 'lost'}).status_code == 201


def test_the_requests_of_another_ca_are_not_listed_nor_read(scoped, recovery_of):  # noqa: F811
    mine, other = recovery_of(scoped.cert1), recovery_of(scoped.cert2)
    client = scoped.client(scoped=RECOVERER)
    listed = client.get('/api/v2/key-recovery').get_json()
    ids = {r['id'] for r in listed['data']['requests']}
    assert mine in ids and other not in ids and listed['meta']['total'] == len(ids)
    assert client.get(f'/api/v2/key-recovery/{other}').status_code == 404
    assert client.get(f'/api/v2/key-recovery/{mine}').status_code == 200


def test_the_key_leaves_only_while_the_scope_covers_its_ca(app, scoped, recovery_of):  # noqa: F811
    user, role = scoped.account(scoped=RECOVERER)
    approved = recovery_of(scoped.cert1, STATUS_APPROVED, requester=user)
    client, _ = scoped.world.login(user)
    with app.app_context():
        # The account still reads CA1's requests, through a group; its write:key_recovery moves to CA2
        scoped.world.group(scoped=['read:key_recovery', 'read:certificates'], ca_ids=[scoped.ca1], members=[user])
        CustomRoleCAScope.query.filter_by(role_id=role).update({'ca_id': scoped.ca2})
        db.session.commit()
    r = client.post(f'/api/v2/key-recovery/{approved}/recover', json={'password': 'Recover-Pass-123!'})
    assert r.status_code == 403, r.data
    with app.app_context():
        assert db.session.get(KeyRecoveryRequest, approved).status == STATUS_APPROVED


def test_another_cas_approved_request_is_not_found_on_recovery(app, scoped, recovery_of):  # noqa: F811
    user, _role = scoped.account(scoped=RECOVERER)
    approved = recovery_of(scoped.cert2, STATUS_APPROVED, requester=user)
    client, _ = scoped.world.login(user)
    assert client.post(f'/api/v2/key-recovery/{approved}/recover',
                       json={'password': 'Recover-Pass-123!'}).status_code == 404
