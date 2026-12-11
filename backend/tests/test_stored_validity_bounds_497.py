"""A duration stored earlier (template, protocol profile, approval request) is checked against
the clock of its saving; applied later it can reach 9999-12-31T23:59:59Z. It is bounded where it
is applied: clamped to a CA that ends, refused under one without expiry, never an OverflowError (#497)."""
import base64
import uuid
from datetime import datetime, timedelta

import pytest
from cryptography import x509

from models import CA, db
from utils.validity import NO_EXPIRY_NOT_AFTER, ValidityOutOfRange, seconds_before_no_expiry

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')

PAST_THE_END = 3600  # seconds beyond the no-expiry instant, as a duration saved long ago reaches it


def _root(auth_client, **body):
    r = auth_client.post('/api/v2/cas', json={'type': 'root', 'commonName': f'SV {uuid.uuid4().hex[:8]}',
                                              'keyAlgo': 'EC', 'keySize': 256, **body})
    assert r.status_code == 201, r.get_json()
    return r.get_json()['data']


def _cert(app, ca_id):
    with app.app_context():
        return x509.load_pem_x509_certificate(base64.b64decode(db.session.get(CA, ca_id).crt))


def test_the_signing_window_clamps_or_refuses_never_overflows(app, auth_client):
    from utils.ca_signing_window import granted_not_after
    now = datetime.utcnow()
    seconds = seconds_before_no_expiry(now) + PAST_THE_END
    finite = _cert(app, _root(auth_client, validityYears=30)['id'])
    assert granted_not_after(now, seconds, finite) == finite.not_valid_after_utc.replace(tzinfo=None)
    forever = _cert(app, _root(auth_client, no_expiry=True)['id'])
    with pytest.raises(ValidityOutOfRange):
        granted_not_after(now, seconds, forever)
    # One second short of the instant still issues, and ends before it
    assert granted_not_after(now, seconds_before_no_expiry(now) - 1, forever) < NO_EXPIRY_NOT_AFTER


def test_policy_rules_read_a_far_end_without_overflow():
    from services.policy_service import PolicyEvaluationService
    violations, seconds, capped_by = PolicyEvaluationService.enforce_rules(
        [], validity_seconds=seconds_before_no_expiry() + PAST_THE_END, notify=False)
    assert violations == [] and capped_by is None


def test_an_acme_window_reads_a_far_profile_duration():
    from services.acme.requested_validity import window_error
    now = datetime.utcnow()
    assert window_error(None, now + timedelta(days=400), seconds_before_no_expiry(now) + PAST_THE_END,
                        now=now) is None


def test_scep_clamps_a_far_template_duration(app, auth_client):
    from tests.test_scep_defaults_and_template_ekus import _csr, _issue
    from models.certificate_template import CertificateTemplate
    ca = _root(auth_client, no_expiry=True)
    from tests.test_policy_algorithms_397_paths import _template
    with app.app_context():
        tid = _template(validity_seconds=seconds_before_no_expiry() + PAST_THE_END)
    try:
        with app.app_context():
            cert = _issue(app, ca['id'], _csr('sv-scep.example.test'), template=db.session.get(CertificateTemplate, tid),
                          txn=f'sv-{uuid.uuid4().hex[:8]}')
        assert cert.not_valid_after_utc.replace(tzinfo=None) < NO_EXPIRY_NOT_AFTER
    finally:
        with app.app_context():
            db.session.delete(db.session.get(CertificateTemplate, tid))
            db.session.commit()


def test_an_approved_request_past_the_end_is_refused_clearly(app, auth_client, create_user, monkeypatch):
    from tests.test_approval_on_sign_and_renew import _drop_policy, _operator, _policy
    ca = _root(auth_client, no_expiry=True)
    pid = _policy(app, ca['id'], f'sv-approval-{uuid.uuid4().hex[:6]}')
    operator = _operator(app, create_user)
    try:
        cn = f'sv-{uuid.uuid4().hex[:8]}.example.test'
        r = operator.post('/api/v2/certificates', json={
            'cn': cn, 'ca_id': ca['id'], 'san_dns': [cn], 'validity_seconds': seconds_before_no_expiry() - 600})
        assert r.status_code in (200, 201) and r.get_json()['data'].get('approval_required'), r.get_json()
        approval_id = r.get_json()['data']['approval_id']
        # Approved an hour later: the stored duration now reaches past the instant
        import utils.datetime_utils as clock
        later = clock.utc_now() + timedelta(seconds=PAST_THE_END)
        monkeypatch.setattr(clock, 'utc_now', lambda: later)
        r = auth_client.post(f'/api/v2/approvals/{approval_id}/approve', json={'comment': 'ok'})
        assert r.status_code < 500, r.get_json()
        assert 'end before 9999-12-31T23:59:59Z' in str(r.get_json()), r.get_json()
    finally:
        _drop_policy(app, pid)


def test_est_says_why_a_stored_duration_past_the_end_is_refused(app, client, auth_client):
    from tests.test_est_rfc7030 import EST_PASSWORD, EST_USER, _basic_auth, _make_csr, _post_csr, _set_config
    ca = _root(auth_client, no_expiry=True)
    keys = ('est_enabled', 'est_ca_refid', 'est_username', 'est_password', 'est_validity_days',
            'est_validity_seconds')
    from models.system_config import SystemConfig
    with app.app_context():
        previous = {k: getattr(SystemConfig.query.filter_by(key=k).first(), 'value', None) for k in keys}
        for key, value in (('est_enabled', 'true'), ('est_ca_refid', db.session.get(CA, ca['id']).refid),
                           ('est_username', EST_USER), ('est_password', EST_PASSWORD),
                           ('est_validity_days', str(seconds_before_no_expiry() // 86400 + 1))):
            _set_config(key, value)
        row = SystemConfig.query.filter_by(key='est_validity_seconds').first()
        if row is not None:
            db.session.delete(row)
            db.session.commit()
    try:
        r = _post_csr(client, 'simpleenroll', _make_csr('sv-est.example.test')[0], headers=_basic_auth())
        assert r.status_code == 400 and b'end before 9999-12-31T23:59:59Z' in r.data, r.data
    finally:
        with app.app_context():
            for key, value in previous.items():
                row = SystemConfig.query.filter_by(key=key).first()
                if value is None:
                    if row is not None:
                        db.session.delete(row)
                else:
                    _set_config(key, value)
            db.session.commit()


def test_wstep_says_why_a_stored_duration_past_the_end_is_refused(app, auth_client):
    from cryptography.hazmat.primitives import serialization
    from tests.test_policy_algorithms_397_paths import _cleanup, _rsa, _template, _wstep_csr
    from models.ca_template_pin import CATemplatePin
    from services.wstep import wstep_service
    ca = _root(auth_client, no_expiry=True)
    with app.app_context():
        tid = _template(validity_seconds=seconds_before_no_expiry() + PAST_THE_END)
    try:
        with app.app_context():
            db.session.add(CATemplatePin(ca_id=ca['id'], template_id=tid))
            db.session.commit()
            cert_pem, err = wstep_service.issue(
                db.session.get(CA, ca['id']), _wstep_csr(_rsa(2048), 'sv-wstep.example.test')
                .public_bytes(serialization.Encoding.DER), validity_days=30, profile=None)
            assert cert_pem is None and 'end before 9999-12-31T23:59:59Z' in err, err
    finally:
        _cleanup(app, ca['id'], template_ids=[tid])


@pytest.mark.parametrize('ends', [False, True])
def test_a_renewal_judged_a_moment_earlier_never_overflows(app, auth_client, monkeypatch, ends):
    """The duration is bounded at one instant, the end computed at the next: clamped to a CA
    that ends, refused under one without expiry, never an OverflowError nor the instant itself."""
    from models import Certificate
    from services.cert import renewal
    from utils.datetime_utils import utc_now
    ca = _root(auth_client, **({'validityYears': 30} if ends else {'no_expiry': True}))
    cn = f'sv-{uuid.uuid4().hex[:8]}.example.test'
    r = auth_client.post('/api/v2/certificates', json={'cn': cn, 'ca_id': ca['id'], 'san_dns': [cn],
                                                       'validity_days': 30})
    assert r.status_code == 201, r.get_json()
    later = utc_now() + timedelta(seconds=30)
    monkeypatch.setattr(renewal, 'utc_now', lambda: later)
    with app.app_context():
        cert = db.session.get(Certificate, r.get_json()['data']['id'])
        if ends:
            renewal.renew_certificate_in_place(cert, validity_seconds=seconds_before_no_expiry() - 1)
            leaf = x509.load_pem_x509_certificate(base64.b64decode(db.session.get(Certificate, cert.id).crt))
            assert leaf.not_valid_after_utc == _cert(app, ca['id']).not_valid_after_utc
        else:
            with pytest.raises(renewal.RenewalError) as e:
                renewal.renew_certificate_in_place(cert, validity_seconds=seconds_before_no_expiry() - 1)
            assert e.value.status == 400 and 'end before 9999-12-31T23:59:59Z' in str(e.value)


def test_a_renewal_without_a_duration_stays_finite_when_the_clock_moves(app, auth_client, monkeypatch):
    """The original's span, near the no-expiry instant, renews finite even when a second passes
    between the duration and the signature: clamped, never refused at random."""
    from models import Certificate
    from services.cert import renewal
    from utils.datetime_utils import utc_now
    ca = _root(auth_client, no_expiry=True)
    cn = f'sv-{uuid.uuid4().hex[:8]}.example.test'
    r = auth_client.post('/api/v2/certificates', json={'cn': cn, 'ca_id': ca['id'], 'san_dns': [cn],
                                                       'validity_seconds': seconds_before_no_expiry() - 5})
    assert r.status_code == 201, r.get_json()
    later = utc_now() + timedelta(seconds=30)
    monkeypatch.setattr(renewal, 'utc_now', lambda: later)
    with app.app_context():
        cert = db.session.get(Certificate, r.get_json()['data']['id'])
        renewal.renew_certificate_in_place(cert)
        leaf = x509.load_pem_x509_certificate(base64.b64decode(db.session.get(Certificate, cert.id).crt))
        assert leaf.not_valid_after_utc.replace(tzinfo=None) < NO_EXPIRY_NOT_AFTER.replace(tzinfo=None)
        assert leaf.not_valid_after_utc.year == 9999
