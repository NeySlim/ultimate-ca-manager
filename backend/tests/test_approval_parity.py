"""An approved request of the issue form gives the certificate the form would have given at once: every
field that can be asked is stored, and what the form refuses is never queued."""
import base64
import datetime
import json

import pytest
from cryptography import x509

from models import CA, Certificate, CertificateTemplate, db
from models.policy import ApprovalRequest, CertificatePolicy
from services import approval_names
from tests.fixtures.templates import delete_templates
from tests.protocol_approval_support import approve, requests_of
from tests.test_approval_names import _queued, _summary, operator  # noqa: F401
from tests.test_certificate_one_name import _tag, scoped_ca  # noqa: F401

pytestmark = pytest.mark.usefixtures('drop_new_users', 'drop_new_cas_and_certificates')
SAN_COLUMNS = ('san_dns', 'san_ip', 'san_email', 'san_uri', 'san_upn')
# Asked by the approval itself, not of the certificate
ALIASES = {'keyType': 'key_type', 'keySize': 'key_size'}


@pytest.fixture
def template(app):
    with app.app_context():
        row = CertificateTemplate(name=f'parity-{_tag()}', template_type='custom', key_type='EC-P256', validity_days=30,
                                  digest='sha256', is_active=True,
                                  extensions_template=json.dumps({'extended_key_usage': ['serverAuth']}))
        db.session.add(row)
        db.session.commit()
        template_id = row.id
    yield template_id
    with app.app_context():
        delete_templates([template_id])
        db.session.commit()


FULL = {
    'cn': 'db.prod.test', 'organization': 'Example', 'organizational_unit': 'Ops', 'country': 'fr', 'state': 'Alsace',
    'locality': 'Colmar', 'email': 'ops@prod.test', 'san_dns': ['www.prod.test'], 'san_ip': ['192.0.2.9'],
    'san_email': ['desk@prod.test'], 'san_uri': ['https://prod.test/a'], 'san_upn': ['bob@prod.test'],
    'cert_type': 'combined', 'validity_seconds': 900000, 'validity_days': 11, 'key_type': 'EC', 'key_size': '384',
    'key_usage': ['digitalSignature', 'contentCommitment'], 'extra_ekus': ['1.3.6.1.5.5.7.3.17'],
    'custom_extensions': [{'oid': '1.3.6.1.4.1.99999.1', 'critical': False, 'value': '0500'}],
    'ocsp_must_staple': True, 'description': 'Parity', 'override_unique_subject': True}
BODIES = {
    'every field': FULL,
    'the other spellings': {'cn': 'db.prod.test', 'keyType': 'RSA', 'keySize': 3072, 'validity_days': 9},
    'a curve': {'cn': 'db.prod.test', 'key_type': 'EC', 'curve': 'P-521', 'cert_type': 'client', 'email': 'a@prod.test'},
    'null fields': {'cn': 'db.prod.test', **dict.fromkeys(SAN_COLUMNS), 'organization': None, 'email': None,
                    'description': None, 'extra_ekus': None, 'custom_extensions': None, 'key_usage': None},
}


def _read(app, cert_id):
    """What the certificate says and what its row keeps, without what no two issuances share."""
    with app.app_context():
        row = db.session.get(Certificate, cert_id)
        cert = x509.load_pem_x509_certificate(base64.b64decode(row.crt))
        issuer_key_ids = (x509.SubjectKeyIdentifier.oid,)
        return {
            'subject': cert.subject.rfc4514_string(), 'key': getattr(cert.public_key(), 'key_size', None),
            'extensions': {e.oid.dotted_string: (e.critical, e.value.public_bytes()) for e in cert.extensions
                           if e.oid not in issuer_key_ids},
            'duration': cert.not_valid_after_utc - cert.not_valid_before_utc, 'hash': cert.signature_hash_algorithm.name,
            'from its start': row.valid_from.replace(microsecond=0) == cert.not_valid_before_utc.replace(tzinfo=None),
            **{c: json.loads(getattr(row, c) or '[]') for c in SAN_COLUMNS}, 'san_upn null': row.san_upn is None,
            **{c: getattr(row, c) for c in ('descr', 'cert_type', 'ocsp_must_staple', 'template_id', 'template_overrides',
                                            'subject', 'issuer')}}


@pytest.mark.parametrize('body', BODIES.values(), ids=BODIES)
@pytest.mark.parametrize('templated', [False, True], ids=['plain', 'template'])
def test_an_approved_request_gives_the_certificate_the_form_gives(app, scoped_ca, operator, auth_client, template,  # noqa: F811
                                                                  body, templated):
    ca_id, pid = scoped_ca
    with app.app_context():
        # The second of the two is the same subject: refused without the exemption, on both paths
        db.session.get(CA, ca_id).enforce_unique_subject = 'override_unique_subject' in body
        db.session.commit()
    asked = {**body, 'ca_id': ca_id, **({'template_id': template} if templated else {})}
    direct = auth_client.post('/api/v2/certificates', json=asked)
    assert direct.status_code == 201, direct.data
    approval_id = _queued(operator.post('/api/v2/certificates', json=asked))
    stored = requests_of(app, pid)[0][2]
    assert {f for f in asked if f in approval_names.CERTIFICATE_FIELDS or f in ALIASES} == set(asked)
    assert {*asked, 'ca_refid'} <= set(stored)
    approved = approve(auth_client, approval_id)
    first, second = (_read(app, i) for i in (direct.get_json()['data']['id'], approved['certificate']['id']))
    assert first['from its start'] and second == first
    if body is FULL:
        assert first['duration'] >= datetime.timedelta(seconds=900000) and first['descr'] == 'Parity'
        assert {'1.3.6.1.4.1.99999.1', '1.3.6.1.5.5.7.1.24'} <= set(first['extensions'])


def test_what_can_be_asked_of_the_form_is_known():
    """A field added to the form is added here, in FULL or BODIES, and stored; one removed is noticed."""
    asked = {f for body in BODIES.values() for f in body} | {'ca_id', 'template_id', 'ca_refid', 'no_expiry'}
    assert asked == set(approval_names.CERTIFICATE_FIELDS)


# --- never queued when it is refused at once

@pytest.mark.parametrize('field', [*SAN_COLUMNS, 'san'])
@pytest.mark.parametrize('empty', [',', [''], [' ', ''], ' '])
def test_a_field_that_names_nothing_is_refused(app, scoped_ca, operator, auth_client, field, empty):  # noqa: F811
    ca_id, pid = scoped_ca
    for client in (operator, auth_client):
        r = client.post('/api/v2/certificates', json={'cn': 'db.prod.test', 'ca_id': ca_id, field: empty})
        assert r.status_code == 400 and field in r.get_json()['message'], r.data
    assert requests_of(app, pid) == []


@pytest.mark.parametrize('key', [{'key_type': 'Ed25519'}, {'key_type': 'rsa', 'key_size': 1024},
                                 {'key_type': 'EC', 'curve': 'secp192r1'}, {'key_type': 'RSA', 'key_size': 2048}],
                         ids=['ed25519', 'short', 'curve', 'policy'])
def test_a_key_the_form_refuses_is_not_queued(app, scoped_ca, operator, auth_client, key):  # noqa: F811
    ca_id, pid = scoped_ca
    with app.app_context():
        policy = db.session.get(CertificatePolicy, pid)
        policy.rules = json.dumps({**policy.get_rules(), 'allowed_key_types': ['EC-P256', 'EC-P384']})
        db.session.commit()
    answers = [c.post('/api/v2/certificates', json={'cn': 'db.prod.test', 'ca_id': ca_id, **key}) for c in (operator, auth_client)]
    assert [r.status_code for r in answers] == [400, 400], [r.data for r in answers]
    assert answers[0].get_json()['message'] == answers[1].get_json()['message']
    assert requests_of(app, pid) == []


@pytest.mark.parametrize('kept', [None, ',', ''])
def test_a_request_kept_with_empty_names_is_issued(app, scoped_ca, auth_client, kept):  # noqa: F811
    """3.12 queued a null or blank field the issuance then could not read: no vote could ever issue it."""
    ca_id, pid = scoped_ca
    with app.app_context():
        row = ApprovalRequest(request_type='certificate', policy_id=pid, ca_id=ca_id, status='pending', required_approvals=1,
                              request_data=json.dumps({'cn': 'db.prod.test', 'ca_id': ca_id, **dict.fromkeys(SAN_COLUMNS, kept)}))
        db.session.add(row)
        db.session.commit()
        approval_id = row.id
    issued = approve(auth_client, approval_id)
    assert _read(app, issued['certificate']['id'])['san_dns'] == ['db.prod.test']


# --- what the approver reads beside the names

def test_the_summary_says_what_else_the_certificate_would_be(app, scoped_ca, operator, auth_client, template):  # noqa: F811
    ca_id, _pid = scoped_ca
    summary = _summary(auth_client, _queued(operator.post('/api/v2/certificates', json={
        **FULL, 'ca_id': ca_id, 'template_id': template, 'organization': 'Exa\u3164mple'})))['request_summary']
    assert summary['template_id'] == template and summary['template_name'].startswith('parity-')
    assert summary['key_type'] == 'EC-P384'
    assert summary['organization'] == ['Exa\ufffdmple'] and summary['organizational_unit'] == ['Ops']
    assert summary['custom_extensions'] == [{'oid': '1.3.6.1.4.1.99999.1', 'critical': False, 'value': '0500'}]
    assert summary['extra_ekus'] == ['1.3.6.1.5.5.7.3.17']
    assert summary['ocsp_must_staple'] is True and summary['override_unique_subject'] is True


def test_the_summary_stays_empty_of_what_was_not_asked(app, scoped_ca, operator, auth_client):  # noqa: F811
    ca_id, _pid = scoped_ca
    summary = _summary(auth_client, _queued(operator.post(
        '/api/v2/certificates', json={'cn': 'db.prod.test', 'ca_id': ca_id})))['request_summary']
    assert [summary[f] for f in ('template_id', 'template_name', 'key_type', 'related_certificate')] == [None] * 4
    assert summary['organization'] == summary['organizational_unit'] == summary['custom_extensions'] == []
    assert summary['ocsp_must_staple'] is False and summary['override_unique_subject'] is False
