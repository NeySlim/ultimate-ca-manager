"""One clock per issuance: a certificate lasts exactly what was asked, however long its key takes to make, so
an approval signs what was read (RFC 5280 s4.1.2.5: both ends to the second)."""
import base64
import importlib
import math
import sys
import time
from datetime import timedelta

import pytest
from cryptography import x509

from models import CA, Certificate, db
from tests.protocol_approval_support import approval_policy
from tests.test_approval_on_sign_and_renew import _cert_row
from tests.test_approval_terms import (  # noqa: F401
    _approved, _certificate, _csr_pem, _held, _read, _templates_removed, _uploaded, held_ca, operator)
from tests.test_certificate_one_name import _tag as tag
from tests.test_related_certificates_pair import _pair
from tests.test_scep_profile_on_approval import _issued, _request
from utils.datetime_utils import CERT_NOT_BEFORE_SKEW, utc_now

pytestmark = pytest.mark.usefixtures('drop_new_users', 'drop_new_cas_and_certificates')


@pytest.fixture
def slow_keys(monkeypatch):
    from services.cert import renewal
    generate = renewal._generate_like

    def slowly(key):
        time.sleep(1.1)
        return generate(key)
    monkeypatch.setattr(renewal, '_generate_like', slowly)


@pytest.fixture
def ticking(monkeypatch):
    """Every reading of the clock is one second after the one before, by the name a module holds or the source."""
    for name in ('est_key_generator', 'ocsp_responder_renewal', 'tsa_signer_cert', 'trust_store'):
        importlib.import_module(f'services.{name}')  # one loaded later would keep the patched clock
    seconds = iter(range(10 ** 6))

    def ticked():
        return utc_now() + timedelta(seconds=next(seconds))
    for name, module in list(sys.modules.items()):
        # Not the audit log, whose entries stay behind: one dated ahead counts in every later window
        if name.split('.')[0] in ('api', 'services', 'utils') and not name.startswith('services.audit') and getattr(
                module, 'utc_now', None) is utc_now:
            monkeypatch.setattr(module, 'utc_now', ticked)


def _row_certificate(app, cert_id):
    with app.app_context():
        return x509.load_pem_x509_certificate(base64.b64decode(db.session.get(Certificate, cert_id).crt))


def _lasts(certificate, days, skew=CERT_NOT_BEFORE_SKEW):
    assert certificate.not_valid_after_utc - certificate.not_valid_before_utc == timedelta(days=days) + skew


@pytest.mark.parametrize('clock', ['slow_keys', 'ticking'])
@pytest.mark.parametrize('paired', [False, True])
def test_an_approved_renewal_lasts_what_was_read(app, auth_client, operator, create_ca, request, clock, paired):  # noqa: F811
    if paired:
        a, _b = _pair(auth_client, create_ca, f'clock{tag()}.test')
        with app.app_context():
            ca_id = CA.query.filter_by(refid=a['caref']).one().id
        cert_id = a['id']
    else:
        ca_id = create_ca(cn=f'Clock {tag()} CA')['id']
        cert_id = _cert_row(app, ca_id, f'clock{tag()}.test')
    with approval_policy(app, ca_id, f'clock-{tag()}', ['renewal']):
        approval_id = _held(operator.post(f'/api/v2/certificates/{cert_id}/renew', json={'validity_days': 10}))
        digest = _read(auth_client, approval_id)['request_summary']['terms']['digest']
        request.getfixturevalue(clock)
        _approved(auth_client, approval_id, terms_digest=digest)
    _lasts(_row_certificate(app, cert_id), 10)


def test_a_direct_renewal_lasts_what_was_asked(app, auth_client, create_ca, ticking):
    cert_id = _cert_row(app, create_ca(cn=f'Clock {tag()} CA')['id'], f'clock{tag()}.test')
    assert auth_client.post(f'/api/v2/certificates/{cert_id}/renew', json={'validity_days': 10}).status_code == 200
    _lasts(_row_certificate(app, cert_id), 10)


def test_a_form_and_a_csr_last_what_was_asked(app, auth_client, create_ca, ticking):
    ca_id = create_ca(cn=f'Clock {tag()} CA')['id']
    r = auth_client.post('/api/v2/certificates', json={'cn': 'clock.test', 'ca_id': ca_id, 'validity_days': 30})
    assert r.status_code == 201, r.data
    _lasts(_row_certificate(app, r.get_json()['data']['id']), 30)
    csr_id = _uploaded(auth_client, _csr_pem('clock.test'))
    assert auth_client.post(f'/api/v2/csrs/{csr_id}/sign', json={'ca_id': ca_id, 'validity_days': 30}).status_code == 200
    _lasts(_row_certificate(app, csr_id), 30)


def test_an_approved_form_and_csr_last_what_was_read(app, auth_client, operator, held_ca, ticking):  # noqa: F811
    form = _held(operator.post('/api/v2/certificates', json={'cn': 'clock.test', 'ca_id': held_ca['id'], 'validity_days': 30}))
    csr_id = _uploaded(auth_client, _csr_pem('clock.test'))
    signed = _held(operator.post(f'/api/v2/csrs/{csr_id}/sign', json={'ca_id': held_ca['id'], 'validity_days': 30}))
    for approval_id in (form, signed):
        _lasts(_certificate(app, _approved(auth_client, approval_id)), 30)


def test_a_scep_certificate_lasts_what_is_read(app, auth_client, create_ca, ticking):
    request_id = _request(app, create_ca(cn=f'Clock {tag()} CA')['id'], f'clock{tag()}.test')
    assert auth_client.post(f'/api/v2/scep/{request_id}/approve', json={}).status_code == 200
    _lasts(_issued(app, request_id), 365)


def test_an_end_asked_for_is_judged_and_signed_by_one_clock(app, create_ca, ticking, monkeypatch):
    """A window as long as the policy allows, to the second, is not refused for the time its reading takes."""
    from models.policy import CertificatePolicy
    from services.cert_service import CertificateService
    ca_id = create_ca(cn=f'Clock {tag()} CA')['id']
    with app.app_context():
        ca = db.session.get(CA, ca_id)
        db.session.add(CertificatePolicy(name=f'clock-{tag()}', policy_type='issuance', ca_id=ca_id, is_active=True,
                                         rules='{"max_validity_days": 7}'))
        row = Certificate(refid=tag(), descr='clock', caref=ca.refid, source='manual',
                          csr=base64.b64encode(_csr_pem('clock.test').encode()).decode())
        db.session.add(row)
        db.session.commit()
        judged, seen = [], []
        from services.policy_service import PolicyEvaluationService
        from services.trust_store import csr_operations_mixin as trunk
        rules, not_before = PolicyEvaluationService.enforce_rules, trunk.cert_not_before
        monkeypatch.setattr(PolicyEvaluationService, 'enforce_rules', staticmethod(
            lambda *a, **k: judged.append(k['validity_seconds']) or rules(*a, **k)))
        monkeypatch.setattr(trunk, 'cert_not_before', lambda now: seen.append(now) or not_before(now))
        end = (utc_now() + timedelta(days=5)).replace(microsecond=0)
        CertificateService.sign_csr(cert_id=row.id, caref=ca.refid, validity_days=30, not_after=end)
        CertificatePolicy.query.filter_by(ca_id=ca_id).delete()
        db.session.commit()
        assert next(j for j in judged if j) == max(1, math.ceil((end - seen[0] - CERT_NOT_BEFORE_SKEW).total_seconds()))


def test_the_certificates_ucm_makes_for_itself_last_what_they_should(app, create_ca, ticking):
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    from services import est_key_generator
    from services.ocsp_responder_renewal import _renew_responder_cert
    from services.trust_store import TrustStoreService
    from services.tsa_signer_cert import issue_tsa_signer_certificate
    ca_id = create_ca(cn=f'Clock {tag()} CA')['id']
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'clock')])
    with app.app_context():
        ca = db.session.get(CA, ca_id)
        root = x509.load_pem_x509_certificate(base64.b64decode(ca.crt))
        delegate = est_key_generator._issue(ca, root, ec.generate_private_key(ec.SECP256R1()))
        _lasts(delegate if isinstance(delegate, x509.Certificate) else delegate[0], est_key_generator.LIFETIME_DAYS)
        issued = issue_tsa_signer_certificate(ca=ca, cn='clock tsa', validity_days=30)
        row = issued if hasattr(issued, 'crt') else issued[0]
        _lasts(x509.load_pem_x509_certificate(base64.b64decode(row.crt)), 30)
        _lasts(x509.load_pem_x509_certificate(base64.b64decode(_renew_responder_cert(ca, row).crt)), 30)
        key = ec.generate_private_key(ec.SECP256R1())
        pem, _ = TrustStoreService.create_ca_certificate(subject=name, private_key=key, validity_days=30)
        made = x509.load_pem_x509_certificate(pem)
        _lasts(made, 30)
        pem, _ = TrustStoreService.create_certificate(
            subject=name, ca_cert=made, ca_private_key=key, cert_type='server_cert', validity_days=5)
        _lasts(x509.load_pem_x509_certificate(pem), 5)
