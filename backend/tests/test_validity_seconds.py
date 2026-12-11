"""Durations in seconds beside the days (#477): every REST issuance door takes
``validity_seconds``, from 60 seconds to the no-expiry instant (#497), issued to the second with the
usual 15 minutes of backdating; days alone issue what they always did."""
import base64
import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from cryptography import x509

from models import CA, Certificate, db
from models.certificate_template import CertificateTemplate
from models.policy import ApprovalRequest, CertificatePolicy
from tests.test_approval_on_sign_and_renew import _csr_row, _drop_policy, _drop_rows, _operator
from tests.test_ca_validity_window import _ca_material, _install
from utils.validity import (days_view, format_duration, requested_seconds,
                            stored_pair, stored_validity)

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates', 'drop_new_users', 'drop_new_config_rows')

HOUR = 3600
SKEW = 15 * 60


def _json(client, method, url, payload=None):
    return getattr(client, method)(url, data=json.dumps(payload or {}), content_type='application/json')


def _leaf(app, cert_id):
    with app.app_context():
        return x509.load_pem_x509_certificate(base64.b64decode(db.session.get(Certificate, cert_id).crt))


def _assert_issued_for(cert, seconds):
    """The duration counts from issuance, 15 min after the backdated notBefore, to the second; issuance
    itself happened in the last two minutes (a slow runner may take seconds to sign)."""
    not_before, not_after = cert.not_valid_before_utc, cert.not_valid_after_utc
    assert abs((not_after - not_before).total_seconds() - (seconds + SKEW)) <= 1, (not_before, not_after)
    issued = (datetime.now(timezone.utc) - not_before).total_seconds() - SKEW
    assert -1 <= issued <= 120, not_before


def _policy(app, ca_id, rules, approval=False):
    with app.app_context():
        pol = CertificatePolicy(name=f'seconds-{uuid.uuid4().hex[:8]}', policy_type='issuance', ca_id=ca_id,
                                requires_approval=approval, min_approvers=1, is_active=True, priority=100)
        pol.set_rules(rules)
        db.session.add(pol)
        db.session.commit()
        return pol.id


def _issue(client, ca, **body):
    cn = f'sec-{uuid.uuid4().hex[:8]}.example.test'
    return _json(client, 'post', '/api/v2/certificates', {'cn': cn, 'ca_id': ca['id'], 'san_dns': [cn], **body})


def _notices(response):
    return (response.get_json().get('meta') or {}).get('notices') or []


class TestTheShape:
    @pytest.mark.parametrize('body,expected', [
        ({'validity_seconds': 3600}, (3600, None)),
        ({'validity_seconds': '60'}, (60, None)),
        ({'validity_seconds': 60.0}, (60, None)),
        ({'validity_seconds': 59}, (None, 'validity_seconds must be at least 60 and end before 9999-12-31T23:59:59Z')),
        ({'validity_seconds': 2 ** 63 - 1}, (None, 'validity_seconds must be at least 60 and end before 9999-12-31T23:59:59Z')),
        ({'validity_seconds': 100 * 365 * 86400}, (100 * 365 * 86400, None)),
        ({'validity_seconds': True}, (None, 'validity_seconds must be an integer (at least 60 and end before 9999-12-31T23:59:59Z)')),
        ({'validity_seconds': 90.5}, (None, 'validity_seconds must be an integer (at least 60 and end before 9999-12-31T23:59:59Z)')),
        ({'validity_seconds': 'an hour'}, (None, 'validity_seconds must be an integer (at least 60 and end before 9999-12-31T23:59:59Z)')),
        ({'validity_days': 1, 'validity_seconds': 3600}, (3600, None)),
        ({'validity_days': 2, 'validity_seconds': 172800}, (172800, None)),
        ({'validity_days': 2, 'validity_seconds': 3600}, (None, 'validity_days and validity_seconds disagree')),
        ({'validity_days': 1, 'validity_seconds': 86401}, (None, 'validity_days and validity_seconds disagree')),
        ({'validity_days': 30}, (30 * 86400, None)),
        ({}, (365 * 86400, None)),
    ])
    def test_requested_seconds(self, body, expected):
        assert requested_seconds(body, body.get('validity_days', 365)) == expected

    def test_a_default_duration_applies_only_when_the_body_names_none(self):
        assert requested_seconds({}, 397, default_seconds=HOUR) == (HOUR, None)
        assert requested_seconds({'validity_days': 2}, 2, default_seconds=HOUR) == (172800, None)

    def test_days_are_the_ceiling_and_whole_days_store_no_seconds(self):
        assert [days_view(s) for s in (60, 86400, 86401)] == [1, 1, 2]
        assert stored_pair(HOUR) == (1, HOUR) and stored_pair(172800) == (2, None)
        assert stored_validity({'validity_days': 2}) == 172800
        assert stored_validity({'validity_days': 1, 'validity_seconds': HOUR}) == HOUR
        assert format_duration(108000) == '1 day(s) 6 hour(s)'


class TestCertificatesDoor:
    def test_an_hour_is_issued_to_the_second(self, app, auth_client, create_ca):
        r = _issue(auth_client, create_ca(cn='Seconds issue CA'), validity_seconds=HOUR)
        assert r.status_code == 201, r.get_json()
        _assert_issued_for(_leaf(app, r.get_json()['data']['id']), HOUR)

    @pytest.mark.parametrize('value,status', [(59, 400), (60, 201), (2 ** 63 - 1, 400),
                                              (True, 400), (1.5, 400), ('soon', 400)])
    def test_the_bounds_and_the_shape(self, auth_client, create_ca, value, status):
        r = _issue(auth_client, create_ca(cn=f'Seconds bounds CA {uuid.uuid4().hex[:6]}'), validity_seconds=value)
        assert r.status_code == status, r.get_json()
        if status == 400:
            assert 'validity_seconds' in r.get_json()['message']

    def test_days_and_seconds_must_agree(self, auth_client, create_ca):
        ca = create_ca(cn='Seconds agree CA')
        r = _issue(auth_client, ca, validity_days=2, validity_seconds=HOUR)
        assert r.status_code == 400 and r.get_json()['message'] == 'validity_days and validity_seconds disagree'
        assert _issue(auth_client, ca, validity_days=1, validity_seconds=HOUR).status_code == 201

    def test_thirty_days_alone_are_the_certificate_they_always_were(self, app, auth_client, create_ca):
        ca = create_ca(cn='Seconds thirty days CA')
        by_days = _issue(auth_client, ca, validity_days=30)
        by_seconds = _issue(auth_client, ca, validity_seconds=30 * 86400)
        assert by_days.status_code == by_seconds.status_code == 201
        days, seconds = (_leaf(app, r.get_json()['data']['id']) for r in (by_days, by_seconds))
        _assert_issued_for(days, 30 * 86400)
        assert [e.oid for e in days.extensions] == [e.oid for e in seconds.extensions]
        assert by_days.get_json()['data']['days_remaining'] == 30

    def test_a_policy_in_seconds_caps_a_request_in_days_and_says_so(self, app, auth_client, create_ca):
        ca = create_ca(cn='Seconds policy cap CA')
        pid = _policy(app, ca['id'], {'max_validity_seconds': 43200})
        try:
            r = _issue(auth_client, ca, validity_days=2)
            assert r.status_code == 201, r.get_json()
            _assert_issued_for(_leaf(app, r.get_json()['data']['id']), 43200)
            assert _notices(r) == [f'Issued for 12 hour(s) instead of the 2 day(s) requested: policy '
                                   f'"{_policy_name(app, pid)}" caps validity at 12 hour(s).']
        finally:
            _drop_policy(app, pid)

    def test_a_ca_that_expires_in_thirty_seconds_issues_nothing(self, app, auth_client, create_ca):
        ca = create_ca(cn='Seconds dying CA')
        now = datetime.now(timezone.utc)
        _install(app, ca['id'], *_ca_material(not_before=now - timedelta(days=1), not_after=now + timedelta(seconds=30)))
        r = _issue(auth_client, ca, validity_seconds=HOUR)
        assert r.status_code == 400, r.get_json()


def _policy_name(app, pid):
    with app.app_context():
        return db.session.get(CertificatePolicy, pid).name


class TestPolicyRule:
    @pytest.mark.parametrize('value', [59, True, 'a day', 2 ** 63 - 1])
    def test_the_rule_is_checked_on_save(self, auth_client, value):
        r = _json(auth_client, 'post', '/api/v2/policies', {
            'name': f'bad-seconds-{uuid.uuid4().hex[:6]}', 'policy_type': 'issuance', 'is_active': False,
            'rules': {'max_validity_seconds': value}})
        assert r.status_code == 400 and 'max_validity_seconds' in r.get_json()['message']

    def test_a_day_path_capped_under_a_day_is_refused(self, app):
        """CAs and cross-signatures stay in whole days: a cap under one day refuses them."""
        from services.policy_service import PolicyEvaluationService, SystemPolicy as _PolicyView
        policy = _PolicyView('half-day', {'max_validity_seconds': 43200})
        with app.app_context():
            violations, days, capped_by = PolicyEvaluationService.enforce_rules([policy], validity_days=3)
            assert days == 3 and capped_by == 'half-day'
            assert violations == ['Policy "half-day" caps validity at 12 hour(s), shorter than the '
                                  'one day this certificate allows']
            violations, days, _ = PolicyEvaluationService.enforce_rules(
                [_PolicyView('day-and-half', {'max_validity_seconds': 129600})], validity_days=3)
            assert (violations, days) == ([], 1)
            assert PolicyEvaluationService.enforce_rules(
                [_PolicyView('both', {'max_validity_seconds': 43200, 'max_validity_days': 1})],
                validity_seconds=86400)[1] == 43200


class TestCsrDoors:
    def test_sign_an_hour(self, app, auth_client, create_ca):
        ca = create_ca(cn='Seconds sign CA')
        csr_id = _csr_row(app, f'sec-sign-{ca["id"]}.example.test')
        r = _json(auth_client, 'post', f'/api/v2/csrs/{csr_id}/sign', {'ca_id': ca['id'], 'validity_seconds': HOUR})
        assert r.status_code == 200, r.get_json()
        _assert_issued_for(_leaf(app, csr_id), HOUR)

    def test_sign_refuses_a_disagreement(self, app, auth_client, create_ca):
        ca = create_ca(cn='Seconds sign disagree CA')
        csr_id = _csr_row(app, f'sec-sign-no-{ca["id"]}.example.test')
        r = _json(auth_client, 'post', f'/api/v2/csrs/{csr_id}/sign',
                  {'ca_id': ca['id'], 'validity_days': 3, 'validity_seconds': HOUR})
        assert r.status_code == 400 and 'disagree' in r.get_json()['message']

    def test_an_intermediate_ca_is_signed_in_whole_days(self, app, auth_client, create_ca):
        """A CA stays in whole days, one day at least."""
        ca = create_ca(cn='Seconds sign sub CA')
        csr_id = _csr_row(app, f'sec-sign-sub-{ca["id"]}.example.test')
        r = _json(auth_client, 'post', f'/api/v2/csrs/{csr_id}/sign',
                  {'ca_id': ca['id'], 'cert_type': 'intermediate_ca', 'validity_seconds': HOUR})
        assert r.status_code == 400 and 'whole number of days' in r.get_json()['message'], r.get_json()
        with app.app_context():
            assert not db.session.get(Certificate, csr_id).crt

    def test_the_signing_trunk_refuses_a_ca_under_whole_days(self, app, create_ca):
        """The trunk an approval replays: a CA in seconds is refused there too."""
        from services.cert_service import CertificateService
        ca = create_ca(cn='Seconds trunk sub CA')
        csr_id = _csr_row(app, f'sec-trunk-sub-{ca["id"]}.example.test')
        with app.app_context():
            with pytest.raises(ValueError, match='whole number of days'):
                CertificateService.sign_csr(cert_id=csr_id, caref=db.session.get(CA, ca['id']).refid,
                                            validity_days=1, validity_seconds=HOUR,
                                            cert_type='intermediate_ca', username='admin')
            db.session.rollback()

    def test_a_seconds_policy_does_not_cut_an_intermediate_ca_under_a_day(self, app, auth_client, create_ca):
        ca = create_ca(cn='Seconds sign sub CA capped')
        _policy(app, ca['id'], {'max_validity_seconds': 12 * HOUR})
        csr_id = _csr_row(app, f'sec-sign-sub-cap-{ca["id"]}.example.test')
        r = _json(auth_client, 'post', f'/api/v2/csrs/{csr_id}/sign',
                  {'ca_id': ca['id'], 'cert_type': 'intermediate_ca', 'validity_days': 30})
        assert r.status_code == 400 and 'one day' in r.get_json()['message'], r.get_json()
        with app.app_context():
            assert not db.session.get(Certificate, csr_id).crt

    def test_bulk_sign_an_hour(self, app, auth_client, create_ca):
        ca = create_ca(cn='Seconds bulk sign CA')
        csr_id = _csr_row(app, f'sec-bulk-{ca["id"]}.example.test')
        r = _json(auth_client, 'post', '/api/v2/csrs/bulk/sign',
                  {'ids': [csr_id], 'ca_id': ca['id'], 'validity_seconds': HOUR})
        assert r.status_code == 200 and r.get_json()['data']['success'] == [csr_id], r.get_json()
        _assert_issued_for(_leaf(app, csr_id), HOUR)

    def test_sign_on_a_ca_that_expires_in_thirty_seconds_is_refused(self, app, auth_client, create_ca):
        ca = create_ca(cn='Seconds sign dying CA')
        now = datetime.now(timezone.utc)
        _install(app, ca['id'], *_ca_material(not_before=now - timedelta(days=1), not_after=now + timedelta(seconds=30)))
        csr_id = _csr_row(app, f'sec-sign-dying-{ca["id"]}.example.test')
        r = _json(auth_client, 'post', f'/api/v2/csrs/{csr_id}/sign', {'ca_id': ca['id'], 'validity_seconds': HOUR})
        assert r.status_code == 400 and 'expires in' in r.get_json()['message'], r.get_json()
        with app.app_context():
            assert not db.session.get(Certificate, csr_id).crt


class TestTrunk:
    def test_a_clamp_under_a_minute_is_refused_whatever_the_unit(self, app):
        from cryptography.hazmat.primitives import serialization
        from services.trust_store.trust_store_service import TrustStoreService
        from tests.test_ca_validity_window import _csr
        now = datetime.now(timezone.utc)
        ca_cert, ca_key = _ca_material(not_before=now - timedelta(days=1), not_after=now + timedelta(seconds=30))
        with app.app_context():
            for duration in ({'validity_days': 30}, {'validity_seconds': HOUR}):
                with pytest.raises(ValueError, match='expires in'):
                    TrustStoreService.sign_csr(csr_pem=_csr().public_bytes(serialization.Encoding.PEM),
                                               ca_cert=ca_cert, ca_private_key=ca_key, **duration)


def _cert_for(app, ca_id, seconds):
    from services.cert_service import CertificateService
    cn = f'sec-renew-{uuid.uuid4().hex[:8]}.example.test'
    with app.app_context():
        ca = db.session.get(CA, ca_id)
        row = CertificateService.create_certificate(descr=cn, caref=ca.refid, dn={'CN': cn}, cert_type='server_cert',
                                                    key_type='2048', validity_seconds=seconds, username='admin')
        db.session.commit()
        return row.id


class TestRenewal:
    def test_renew_for_an_hour(self, app, auth_client, create_ca):
        cert_id = _cert_for(app, create_ca(cn='Seconds renew CA')['id'], 30 * 86400)
        r = _json(auth_client, 'post', f'/api/v2/certificates/{cert_id}/renew', {'validity_seconds': HOUR})
        assert r.status_code == 200, r.get_json()
        _assert_issued_for(_leaf(app, cert_id), HOUR)

    @pytest.mark.parametrize('seconds', [36 * HOUR, 23 * HOUR + 50 * 60, 30 * 86400, 86400])
    def test_renewed_without_a_duration_for_its_own(self, app, auth_client, create_ca, seconds):
        """Not cut to whole days: 36 hours stay 36 hours, 23 h 50 do not grow to a day."""
        cert_id = _cert_for(app, create_ca(cn=f'Seconds renew own {seconds}')['id'], seconds)
        r = _json(auth_client, 'post', f'/api/v2/certificates/{cert_id}/renew', {})
        assert r.status_code == 200, r.get_json()
        _assert_issued_for(_leaf(app, cert_id), seconds)

    def test_an_hour_long_certificate_renews_for_an_hour(self, app, auth_client, create_ca):
        cert_id = _cert_for(app, create_ca(cn='Seconds renew hour CA')['id'], HOUR)
        _assert_issued_for(_leaf(app, cert_id), HOUR)
        r = _json(auth_client, 'post', f'/api/v2/certificates/{cert_id}/renew', {})
        assert r.status_code == 200, r.get_json()
        _assert_issued_for(_leaf(app, cert_id), HOUR)

    def test_renew_refuses_a_disagreement(self, app, auth_client, create_ca):
        cert_id = _cert_for(app, create_ca(cn='Seconds renew disagree CA')['id'], HOUR)
        r = _json(auth_client, 'post', f'/api/v2/certificates/{cert_id}/renew',
                  {'validity_days': 2, 'validity_seconds': HOUR})
        assert r.status_code == 400 and 'disagree' in r.get_json()['message']

    def test_bulk_renewal_refuses_a_duration_in_seconds(self, app, auth_client, create_ca):
        cert_id = _cert_for(app, create_ca(cn='Seconds bulk renew CA')['id'], HOUR)
        r = _json(auth_client, 'post', '/api/v2/certificates/bulk/renew', {'ids': [cert_id], 'validity_seconds': HOUR})
        assert r.status_code == 400


@pytest.fixture
def drop_new_mtls(app):
    """The enrolments a test made for the admin: left behind, they let it require mTLS."""
    from models.auth_certificate import AuthCertificate
    with app.app_context():
        floor = db.session.query(db.func.max(AuthCertificate.id)).scalar() or 0
    yield
    with app.app_context():
        AuthCertificate.query.filter(AuthCertificate.id > floor).delete()
        db.session.commit()


@pytest.mark.usefixtures('drop_new_mtls')
class TestMtlsDoors:
    def test_enrol_for_an_hour(self, app, auth_client, create_ca):
        ca = create_ca(cn='Seconds mTLS CA')
        r = _json(auth_client, 'post', '/api/v2/mtls/certificates',
                  {'password': 'changeme123', 'ca_id': ca['id'], 'name': 'sec-mtls', 'validity_seconds': HOUR})
        assert r.status_code == 201, r.get_json()
        _assert_issued_for(_leaf(app, r.get_json()['data']['certificate_id']), HOUR)

    def test_admin_generates_for_an_hour(self, app, auth_client, create_ca):
        ca = create_ca(cn='Seconds admin mTLS CA')
        r = _json(auth_client, 'post', '/api/v2/users/1/mtls/certificates',
                  {'mode': 'generate', 'ca_id': ca['id'], 'name': 'sec-admin-mtls',
                   'password': 'changeme123', 'validity_seconds': HOUR})
        assert r.status_code == 201, r.get_json()
        _assert_issued_for(_leaf(app, r.get_json()['data']['cert_id']), HOUR)

    def test_enrol_refuses_a_minute_less_a_second(self, auth_client, create_ca):
        ca = create_ca(cn='Seconds mTLS floor CA')
        r = _json(auth_client, 'post', '/api/v2/mtls/certificates',
                  {'password': 'changeme123', 'ca_id': ca['id'], 'name': 'sec-mtls-59', 'validity_seconds': 59})
        assert r.status_code == 400 and 'validity_seconds' in r.get_json()['message']

    def test_the_policy_cap_binds_the_mtls_path(self, app, auth_client, create_ca):
        """The cap used to be computed and thrown away: the certificate came out for the days asked."""
        ca = create_ca(cn='Seconds mTLS cap CA')
        pid = _policy(app, ca['id'], {'max_validity_days': 5})
        try:
            r = _json(auth_client, 'post', '/api/v2/mtls/certificates',
                      {'password': 'changeme123', 'ca_id': ca['id'], 'name': 'sec-mtls-cap', 'validity_days': 30})
            assert r.status_code == 201, r.get_json()
            _assert_issued_for(_leaf(app, r.get_json()['data']['certificate_id']), 5 * 86400)
            assert _notices(r) and '5 day(s)' in _notices(r)[0]
        finally:
            _drop_policy(app, pid)


def _issue_by_door(app, client, ca, door, body):
    """The certificate a door issues for *body*, by its id."""
    if door in ('sign', 'bulk_sign'):
        csr_id = _csr_row(app, f'sec-{door.replace("_", "-")}-{uuid.uuid4().hex[:6]}.example.test')
        url, payload = ((f'/api/v2/csrs/{csr_id}/sign', {'ca_id': ca['id'], **body}) if door == 'sign'
                        else ('/api/v2/csrs/bulk/sign', {'ids': [csr_id], 'ca_id': ca['id'], **body}))
        r = _json(client, 'post', url, payload)
        assert r.status_code == 200 and not (r.get_json()['data'].get('failed') or []), r.get_json()
        return csr_id
    if door == 'renew':
        cert_id = _cert_for(app, ca['id'], 90 * 86400)
        assert _json(client, 'post', f'/api/v2/certificates/{cert_id}/renew', body).status_code == 200
        return cert_id
    if door == 'mtls':
        r = _json(client, 'post', '/api/v2/mtls/certificates',
                  {'password': 'changeme123', 'ca_id': ca['id'], 'name': f'sec-{uuid.uuid4().hex[:6]}', **body})
        assert r.status_code == 201, r.get_json()
        return r.get_json()['data']['certificate_id']
    r = _json(client, 'post', '/api/v2/users/1/mtls/certificates',
              {'mode': 'generate', 'ca_id': ca['id'], 'name': f'sec-{uuid.uuid4().hex[:6]}',
               'password': 'changeme123', **body})
    assert r.status_code == 201, r.get_json()
    return r.get_json()['data']['cert_id']


@pytest.mark.usefixtures('drop_new_mtls')
@pytest.mark.parametrize('door', ['sign', 'bulk_sign', 'renew', 'mtls', 'admin_mtls'])
def test_thirty_days_alone_issue_what_they_always_did_at_each_door(app, auth_client, create_ca, door):
    """Same duration, same backdating and same extensions as thirty days asked in seconds."""
    ca = create_ca(cn=f'Seconds days door CA {door}')
    by_days = _leaf(app, _issue_by_door(app, auth_client, ca, door, {'validity_days': 30}))
    by_seconds = _leaf(app, _issue_by_door(app, auth_client, ca, door, {'validity_seconds': 30 * 86400}))
    _assert_issued_for(by_days, 30 * 86400)
    assert [e.oid for e in by_days.extensions] == [e.oid for e in by_seconds.extensions]


class TestTemplates:
    def _create(self, client, **body):
        r = _json(client, 'post', '/api/v2/templates', {'name': f'sec-tpl-{uuid.uuid4().hex[:8]}',
                                                       'template_type': 'web_server', **body})
        assert r.status_code == 201, r.get_json()
        return r.get_json()['data']['id']

    def _read(self, client, tid):
        data = client.get(f'/api/v2/templates/{tid}').get_json()['data']
        return data['validity_days'], data['validity_seconds']

    def test_an_hour_long_template_reads_back_and_keeps_its_hour(self, auth_client):
        tid = self._create(auth_client, validity_seconds=HOUR)
        assert self._read(auth_client, tid) == (1, HOUR)
        assert _json(auth_client, 'put', f'/api/v2/templates/{tid}', {'validity_days': 1}).status_code == 200
        assert self._read(auth_client, tid) == (1, HOUR)
        assert _json(auth_client, 'put', f'/api/v2/templates/{tid}', {'validity_days': 2}).status_code == 200
        assert self._read(auth_client, tid) == (2, 172800)

    def test_a_day_template_reads_its_seconds_too(self, auth_client):
        assert self._read(auth_client, self._create(auth_client, validity_days=3)) == (3, 3 * 86400)

    def test_a_disagreement_is_refused(self, auth_client):
        r = _json(auth_client, 'post', '/api/v2/templates', {'name': f'sec-tpl-{uuid.uuid4().hex[:8]}',
                                                            'template_type': 'web_server',
                                                            'validity_days': 2, 'validity_seconds': HOUR})
        assert r.status_code == 400 and 'disagree' in r.get_json()['message']

    def test_its_hour_is_the_default_of_an_issuance(self, app, auth_client, create_ca):
        tid = self._create(auth_client, validity_seconds=HOUR)
        r = _issue(auth_client, create_ca(cn='Seconds template CA'), template_id=tid)
        assert r.status_code == 201, r.get_json()
        _assert_issued_for(_leaf(app, r.get_json()['data']['id']), HOUR)

    def test_export_and_import_keep_the_hour(self, app, auth_client):
        tid = self._create(auth_client, validity_seconds=HOUR)
        with app.app_context():
            from api.v2.templates import _template_export_dict
            exported = _template_export_dict(db.session.get(CertificateTemplate, tid))
        assert (exported['validity_days'], exported['validity_seconds']) == (1, HOUR)
        exported['name'] = f'sec-tpl-imported-{uuid.uuid4().hex[:8]}'
        r = auth_client.post('/api/v2/templates/import', data={'json_content': json.dumps([exported])})
        assert r.status_code in (200, 201), r.get_json()
        with app.app_context():
            row = CertificateTemplate.query.filter_by(name=exported['name']).one()
            assert (row.validity_days, row.validity_seconds) == (1, HOUR)


class TestApprovals:
    def test_an_issuance_approved_is_issued_to_the_second(self, app, auth_client, create_ca, create_user):
        ca = create_ca(cn='Seconds approval issue CA')
        pid = _policy(app, ca['id'], {}, approval=True)
        operator = _operator(app, create_user)
        try:
            r = _issue(operator, ca, validity_seconds=HOUR)
            assert r.status_code == 200, r.get_json()
            approval_id = r.get_json()['data']['approval_id']
            r = _json(auth_client, 'post', f'/api/v2/approvals/{approval_id}/approve', {'comment': 'ok'})
            assert r.status_code == 200 and r.get_json()['data']['certificate_issued'] is True, r.get_json()
            with app.app_context():
                cert_id = db.session.get(ApprovalRequest, approval_id).certificate_id
            _assert_issued_for(_leaf(app, cert_id), HOUR)
        finally:
            _drop_policy(app, pid)

    def test_a_signature_approved_is_issued_to_the_second(self, app, auth_client, create_ca, create_user):
        ca = create_ca(cn='Seconds approval sign CA')
        pid = _policy(app, ca['id'], {}, approval=True)
        csr_id = _csr_row(app, f'sec-approval-sign-{ca["id"]}.example.test')
        operator = _operator(app, create_user)
        try:
            r = _json(operator, 'post', f'/api/v2/csrs/{csr_id}/sign', {'ca_id': ca['id'], 'validity_seconds': HOUR})
            approval_id = r.get_json()['data']['approval_id']
            with app.app_context():
                stored = json.loads(db.session.get(ApprovalRequest, approval_id).request_data)
            assert (stored['validity_days'], stored['validity_seconds']) == (1, HOUR)
            # The approver reads the hour asked, not a day
            summary = auth_client.get(f'/api/v2/approvals/{approval_id}').get_json()['data']['request_summary']
            assert (summary['validity_days'], summary['validity_seconds']) == (1, HOUR)
            r = _json(auth_client, 'post', f'/api/v2/approvals/{approval_id}/approve', {'comment': 'ok'})
            assert r.status_code == 200 and r.get_json()['data']['certificate_issued'] is True, r.get_json()
            _assert_issued_for(_leaf(app, csr_id), HOUR)
        finally:
            _drop_policy(app, pid)
            _drop_rows(app, csr_id)

    def test_a_renewal_approved_is_issued_to_the_second(self, app, auth_client, create_ca, create_user):
        ca = create_ca(cn='Seconds approval renew CA')
        cert_id = _cert_for(app, ca['id'], 30 * 86400)
        pid = _policy(app, ca['id'], {}, approval=True)
        operator = _operator(app, create_user)
        try:
            r = _json(operator, 'post', f'/api/v2/certificates/{cert_id}/renew', {'validity_seconds': HOUR})
            approval_id = r.get_json()['data']['approval_id']
            r = _json(auth_client, 'post', f'/api/v2/approvals/{approval_id}/approve', {'comment': 'ok'})
            assert r.status_code == 200, r.get_json()
            _assert_issued_for(_leaf(app, cert_id), HOUR)
        finally:
            _drop_policy(app, pid)
            _drop_rows(app, cert_id)
