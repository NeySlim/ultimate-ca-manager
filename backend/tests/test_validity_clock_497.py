"""A duration read at one clock and signed at a later one, a second or more apart: the end is
bounded or refused with a 400, never a 500, and a no-expiry request is never judged by two
readings of the clock (#497)."""
import base64
import json
import uuid
from datetime import timedelta
from unittest import mock

import pytest
from cryptography import x509

from models import CA, Certificate, db
from utils.validity import NO_EXPIRY_TEXT, seconds_before_no_expiry

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates', 'drop_new_config_rows', 'drop_new_users')


def _forever_root(auth_client):
    r = auth_client.post('/api/v2/cas', json={'type': 'root', 'commonName': f'VC {uuid.uuid4().hex[:8]}',
                                              'keyAlgo': 'EC', 'keySize': 256, 'no_expiry': True})
    assert r.status_code == 201, r.get_json()
    return r.get_json()['data']


def _csr_id(auth_client):
    r = auth_client.post('/api/v2/csrs', json={'cn': f'vc-{uuid.uuid4().hex[:8]}.example.test'})
    assert r.status_code == 201, r.get_json()
    return r.get_json()['data']['id']


def _trunk_clock_ahead(seconds):
    """The signing trunk reads a clock *seconds* ahead of the route's."""
    from utils.datetime_utils import utc_now
    return mock.patch('services.trust_store.csr_operations_mixin.utc_now',
                      lambda: utc_now() + timedelta(seconds=seconds))


class TestCsrSignedAtALaterClock:
    def test_sign_answers_400_not_500(self, app, auth_client):
        ca = _forever_root(auth_client)
        csr_id = _csr_id(auth_client)
        with _trunk_clock_ahead(30):
            r = auth_client.post(f'/api/v2/csrs/{csr_id}/sign', json={
                'ca_id': ca['id'], 'validity_seconds': seconds_before_no_expiry() - 5})
        assert r.status_code == 400, r.get_json()
        assert NO_EXPIRY_TEXT in r.get_json()['message']
        with app.app_context():
            assert not db.session.get(Certificate, csr_id).crt

    def test_bulk_sign_names_the_bound(self, auth_client):
        ca = _forever_root(auth_client)
        csr_id = _csr_id(auth_client)
        with _trunk_clock_ahead(30):
            r = auth_client.post('/api/v2/csrs/bulk/sign', json={
                'ids': [csr_id], 'ca_id': ca['id'], 'validity_seconds': seconds_before_no_expiry() - 5})
        assert r.status_code == 200, r.get_json()
        failed = r.get_json()['data']['failed']
        assert [f['id'] for f in failed] == [csr_id] and NO_EXPIRY_TEXT in failed[0]['error'], failed


class TestApprovedWithoutExpiry:
    def test_a_second_between_two_readings_does_not_cap_it(self, app, auth_client, create_user):
        """The approved request without expiry is issued, not refused by its own approving policy."""
        from tests.test_approval_on_sign_and_renew import _drop_policy, _operator, _policy
        ca = _forever_root(auth_client)
        pid = _policy(app, ca['id'], 'vc-approval')
        operator = _operator(app, create_user)
        cn = f'vc-{uuid.uuid4().hex[:8]}.example.test'
        try:
            r = operator.post('/api/v2/certificates', json={'cn': cn, 'ca_id': ca['id'], 'san_dns': [cn],
                                                            'no_expiry': True})
            assert r.status_code in (200, 201) and r.get_json()['data'].get('approval_required'), r.get_json()
            approval_id = r.get_json()['data']['approval_id']
            real, ticks = seconds_before_no_expiry, iter(range(0, 1000))

            def later_each_call(start=None):
                return real(start) - next(ticks)  # every reading one second later than the one before
            with mock.patch('api.v2.policies.seconds_before_no_expiry', later_each_call):
                r = auth_client.post(f'/api/v2/approvals/{approval_id}/approve', json={'comment': 'ok'})
            assert r.status_code == 200, r.get_json()
            assert r.get_json()['data'].get('certificate_issued'), r.get_json()['data']
        finally:
            _drop_policy(app, pid)


class TestApprovedSubCaCsr:
    def test_the_refusal_names_the_parent_ca(self, app, auth_client):
        """A sub-CA CSR approved without expiry, its parent turned to CA/Browser Forum mode since:
        refused as a CA, BR 6.3.2 covering subscriber certificates only."""
        from api.v2.policies import _issue_approved_csr
        from models.policy import ApprovalRequest
        ca = _forever_root(auth_client)
        csr_id = _csr_id(auth_client)
        with app.app_context():
            row = db.session.get(CA, ca['id'])
            row.cabf_mode = True
            data = {'csr_id': csr_id, 'ca_id': ca['id'], 'ca_refid': row.refid, 'cn': 'vc',
                    'cert_type': 'intermediate_ca', 'no_expiry': True}
            approval = ApprovalRequest(request_type='csr', request_data=json.dumps(data), ca_id=ca['id'],
                                       status='approved', required_approvals=1)
            db.session.add(approval)
            db.session.flush()
            try:
                with pytest.raises(ValueError) as refused:
                    _issue_approved_csr(approval, data)
            finally:
                db.session.rollback()
        assert str(refused.value) == 'A CA without expiry cannot be issued under a CA in CA/Browser Forum mode'


class TestApprovedCertificateRequest:
    def test_a_certificate_is_never_refused_as_a_ca(self, app, auth_client):
        """The certificate path issues end-entity certificates only: a stored ``cert_type`` naming a
        sub-CA does not turn the CA/Browser Forum refusal into the one of a CA."""
        from api.v2.policies import _issue_approved_certificate
        from models.policy import ApprovalRequest
        ca = _forever_root(auth_client)
        with app.app_context():
            row = db.session.get(CA, ca['id'])
            row.cabf_mode = True
            data = {'cn': 'vc.example.test', 'ca_id': ca['id'], 'san_dns': ['vc.example.test'],
                    'cert_type': 'intermediate_ca', 'no_expiry': True}
            approval = ApprovalRequest(request_type='certificate', request_data=json.dumps(data),
                                       ca_id=ca['id'], status='approved', required_approvals=1)
            db.session.add(approval)
            db.session.flush()
            try:
                with pytest.raises(ValueError) as refused:
                    _issue_approved_certificate(approval)
            finally:
                db.session.rollback()
        assert str(refused.value).startswith('A certificate without expiry cannot be issued'), str(refused.value)

class TestCaCreatedAtALaterClock:
    @pytest.mark.parametrize('past', [timedelta(days=2), timedelta(microseconds=500000)])
    def test_a_root_never_reaches_the_no_expiry_instant(self, app, auth_client, past):
        """Days accepted at the route's clock, signed at a later one: a 400 naming the bound, never
        an OverflowError in a 500 (past year 9999) nor a finite root signed in its last second."""
        from utils.validity import NO_EXPIRY_NOT_AFTER
        days = (seconds_before_no_expiry() - 1) // 86400
        signed_at = NO_EXPIRY_NOT_AFTER - timedelta(days=days) + past  # the end: the instant plus *past*
        with mock.patch('services.trust_store.ca_certificate_creation_mixin.utc_now', lambda: signed_at):
            r = auth_client.post('/api/v2/cas', json={'type': 'root', 'commonName': f'VC {uuid.uuid4().hex[:8]}',
                                                      'keyAlgo': 'EC', 'keySize': 256, 'validityDays': days})
        assert r.status_code == 400 and NO_EXPIRY_TEXT in r.get_json()['message'], r.get_json()


def _late_clock(days, past):
    from utils.validity import NO_EXPIRY_NOT_AFTER
    return NO_EXPIRY_NOT_AFTER - timedelta(days=days) + past  # *days* from it ends at the instant plus *past*


class TestTsaSignerAtALaterClock:
    @pytest.mark.parametrize('past', [timedelta(days=2), timedelta(microseconds=500000)])
    def test_the_signer_never_reaches_the_no_expiry_instant(self, app, auth_client, past):
        """Under a CA without expiry the one-click clamp cuts nothing: a 400 naming the bound,
        never an OverflowError in a 500 nor a finite signer ending at 99991231235959Z."""
        ca = _forever_root(auth_client)
        days = (seconds_before_no_expiry() - 1) // 86400
        with mock.patch('services.tsa_signer_cert.utc_now', lambda: _late_clock(days, past)):
            r = auth_client.post('/api/v2/tsa/signer-certificate',
                                 json={'ca_id': ca['id'], 'validity_days': days, 'select': False})
        assert r.status_code == 400 and NO_EXPIRY_TEXT in r.get_json()['message'], r.get_json()


class TestCrossSignedAtALaterClock:
    def test_the_issuer_expiry_notice_does_not_overflow(self, app, auth_client, create_ca):
        """The issuer's end cuts the cross-certificate; the notice that says so reads the
        requested end bounded, not ``now + timedelta`` past year 9999 after the commit."""
        issuer = create_ca(cn=f'VC cross issuer {uuid.uuid4().hex[:6]}')
        subject = create_ca(cn=f'VC cross subject {uuid.uuid4().hex[:6]}')
        days = (seconds_before_no_expiry() - 1) // 86400
        with mock.patch('services.ca.cross_signing.utc_now', lambda: _late_clock(days, timedelta(days=2))):
            r = auth_client.post(f"/api/v2/cas/{issuer['id']}/cross-sign",
                                 json={'subject_ca_id': subject['id'], 'validity_days': days})
        assert r.status_code == 201, r.get_json()
        assert r.get_json()['data']['warnings'], r.get_json()
