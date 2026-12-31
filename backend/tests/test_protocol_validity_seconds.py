"""Durations in seconds on the enrolment protocols (#477): ACME profiles, the ACME
window floor and the ARI window, EST, SCEP and WSTEP issue the exact duration
configured, with the usual 15 minutes of backdating; whole days issue what they did."""
import base64
import json
from datetime import datetime, timedelta, timezone

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import Encoding
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from models import CA, Certificate, SCEPRequest, SystemConfig, db
from models.certificate_template import CertificateTemplate
from services.acme import ari
from services.acme import profiles as acme_profiles
from services.acme.requested_validity import window_error
from tests.test_acme_server_rfc_conformance import (  # noqa: F401
    _csr_pem, _finalize, _iso, _ready_order, _signed, account, issuing_ca, no_caa,
)
from tests.test_wstep_template_eku import _make_csr, smartcard_template_config  # noqa: F401
from tests.windows_profile_support import restore, snapshot, windows_profiles_restored  # noqa: F401
from utils.datetime_utils import utc_now

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')

HOUR = 3600
DAY = 86400
SKEW = 15 * 60


def _assert_issued_for(cert, seconds):
    """notAfter is the duration after the issuance, to 3 s; notBefore is the issuance less the 15 min of
    backdating. The issuance is a moment ago, however slow the machine."""
    issued = cert.not_valid_before_utc + timedelta(seconds=SKEW)
    assert abs((cert.not_valid_after_utc - issued).total_seconds() - seconds) <= 3, cert.not_valid_after_utc
    assert -3 <= (datetime.now(timezone.utc) - issued).total_seconds() <= 60, cert.not_valid_before_utc


def _rsa_csr(cn):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return (x509.CertificateSigningRequestBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)]))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(cn)]), critical=False)
            .sign(key, hashes.SHA256()))


@pytest.fixture
def kept_config(app):
    """The settings a test writes, put back afterwards."""
    keys = (acme_profiles.CONFIG_KEY, acme_profiles.DEFAULT_PROFILE_KEY,
            'est_validity_days', 'est_validity_seconds')
    with app.app_context():
        saved = snapshot(keys)
    yield
    with app.app_context():
        restore(saved)


def _patch(client, url, body):
    return client.patch(url, data=json.dumps(body), content_type='application/json')


# --- ACME -------------------------------------------------------------------------

class TestAcmeWindowFloor:
    def test_a_window_under_a_minute_is_refused(self):
        now = utc_now()
        assert window_error(None, now + timedelta(seconds=30), 90 * DAY, now=now) == \
            'The requested validity is shorter than the 60 seconds a certificate must stay valid'
        assert window_error(None, now + timedelta(seconds=61), 90 * DAY, now=now) is None

    def test_the_floor_counts_from_a_later_not_before(self):
        now = utc_now()
        nb = now + timedelta(hours=1)
        assert window_error(nb, nb + timedelta(seconds=59), 90 * DAY, now=now) is not None
        assert window_error(nb, nb + timedelta(seconds=60), 90 * DAY, now=now) is None

    def test_the_profile_ceiling_is_in_seconds(self):
        now = utc_now()
        assert window_error(None, now + timedelta(hours=2), HOUR, now=now) == \
            'The requested validity exceeds the 1 hour(s) this profile allows'
        assert window_error(None, now + timedelta(hours=1), HOUR, now=now) is None
        assert window_error(None, now + timedelta(days=91), 90 * DAY, now=now) == \
            'The requested validity exceeds the 90 days this profile allows'

    def test_new_order_thirty_seconds_ahead_is_malformed(self, client, account):  # noqa: F811
        na = utc_now().replace(microsecond=0) + timedelta(seconds=30)
        r = _signed(client, account, '/acme/new-order', {
            'identifiers': [{'type': 'dns', 'value': 'thirty-seconds.example'}], 'notAfter': _iso(na)})
        assert r.status_code == 400, r.get_json()
        assert r.get_json()['type'] == 'urn:ietf:params:acme:error:malformed'


class TestAcmeProfiles:
    def test_a_profile_in_seconds_is_read_with_its_day_ceiling(self, app, auth_client, kept_config):
        r = _patch(auth_client, '/api/v2/acme/settings', {'profiles': {
            'hour': {'description': 'one hour', 'validity_seconds': HOUR},
            'month': {'description': 'thirty days', 'validity_days': 30}}})
        assert r.status_code == 200, r.get_json()
        profiles = auth_client.get('/api/v2/acme/settings').get_json()['data']['profiles']
        assert (profiles['hour']['validity_seconds'], profiles['hour']['validity_days']) == (HOUR, 1)
        assert (profiles['month']['validity_seconds'], profiles['month']['validity_days']) == (30 * DAY, 30)
        with app.app_context():
            assert acme_profiles.issuance_params('hour')['validity_seconds'] == HOUR

    @pytest.mark.parametrize('spec,message', [
        ({'validity_seconds': 59}, 'validity_seconds must be at least 60 and end before 9999-12-31T23:59:59Z'),
        ({'validity_seconds': True}, 'validity_seconds must be an integer'),
        ({'validity_days': 2, 'validity_seconds': HOUR}, 'validity_days and validity_seconds disagree'),
    ])
    def test_the_bounds_and_the_agreement(self, auth_client, kept_config, spec, message):
        r = _patch(auth_client, '/api/v2/acme/settings', {'profiles': {'p': spec}})
        assert r.status_code == 400
        assert message in r.get_json()['message']

    def test_days_alone_sent_back_keep_the_seconds_and_other_days_drop_them(
            self, app, auth_client, kept_config):
        assert _patch(auth_client, '/api/v2/acme/settings', {'profiles': {
            'hour': {'validity_seconds': HOUR}}}).status_code == 200
        # A client that knows only days sends back what it read
        assert _patch(auth_client, '/api/v2/acme/settings', {'profiles': {
            'hour': {'description': 'renamed', 'validity_days': 1}}}).status_code == 200
        with app.app_context():
            assert acme_profiles.get_profiles()['hour']['validity_seconds'] == HOUR
        assert _patch(auth_client, '/api/v2/acme/settings', {'profiles': {
            'hour': {'validity_days': 2}}}).status_code == 200
        with app.app_context():
            assert acme_profiles.get_profiles()['hour']['validity_seconds'] == 2 * DAY

    def test_days_with_a_null_seconds_drop_them(self, app, auth_client, kept_config):
        # The interface saving an hour profile back as one day: the days alone, said so
        assert _patch(auth_client, '/api/v2/acme/settings', {'profiles': {
            'hour': {'validity_seconds': HOUR}}}).status_code == 200
        assert _patch(auth_client, '/api/v2/acme/settings', {'profiles': {
            'hour': {'validity_days': 1, 'validity_seconds': None}}}).status_code == 200
        with app.app_context():
            stored = json.loads(SystemConfig.query.filter_by(key=acme_profiles.CONFIG_KEY).first().value)
            assert 'validity_seconds' not in stored['hour']
            assert acme_profiles.get_profiles()['hour']['validity_seconds'] == DAY

    def test_stored_seconds_that_disagree_with_the_days_are_not_read(self, app, kept_config):
        # What an older node writing days alone leaves behind
        with app.app_context():
            row = SystemConfig.query.filter_by(key=acme_profiles.CONFIG_KEY).first()
            if row is None:
                row = SystemConfig(key=acme_profiles.CONFIG_KEY)
                db.session.add(row)
            row.value = json.dumps({'p': {'validity_days': 3, 'validity_seconds': HOUR}})
            db.session.commit()
            assert acme_profiles.get_profiles()['p']['validity_seconds'] == 3 * DAY

    @pytest.mark.parametrize('spec,seconds', [({'validity_seconds': HOUR}, HOUR),
                                              ({'validity_days': 30}, 30 * DAY)])
    def test_finalize_issues_the_profile_duration(self, app, account, issuing_ca, no_caa,  # noqa: F811
                                                  kept_config, spec, seconds):
        with app.app_context():
            row = SystemConfig.query.filter_by(key=acme_profiles.CONFIG_KEY).first()
            if row is None:
                row = SystemConfig(key=acme_profiles.CONFIG_KEY)
                db.session.add(row)
            row.value = json.dumps({'p': spec})
            db.session.commit()
        order_id = _ready_order(app, account, [{'type': 'dns', 'value': 'profile-seconds.example'}],
                                profile='p')
        ok, error, _, cert, _ = _finalize(
            app, order_id, _csr_pem(rsa.generate_private_key(65537, 2048), dns=['profile-seconds.example']),
            issuing_ca)
        assert ok, error
        _assert_issued_for(cert, seconds)


class TestAriWindow:
    def _cert(self, lifetime):
        now = utc_now()
        return Certificate(valid_from=now - timedelta(seconds=SKEW), valid_to=now + lifetime)

    def test_an_hour_certificate_gets_a_window_inside_its_life(self):
        c = self._cert(timedelta(hours=1))
        start, end = ari.suggested_window(c, renew_before_days=30)
        lifetime = c.valid_to - c.valid_from
        assert c.valid_from + lifetime / 3 < start < end < c.valid_to

    def test_ninety_days_keep_their_window(self):
        c = self._cert(timedelta(days=90))
        start, end = ari.suggested_window(c, renew_before_days=30)
        half = (c.valid_to - c.valid_from) * 0.02
        assert (start, end) == (c.valid_to - timedelta(days=30) - half, c.valid_to - timedelta(days=30) + half)


# --- EST --------------------------------------------------------------------------

class TestEst:
    URL = '/api/v2/est/config'

    def _sign(self, app, ca_id):
        from api.est_protocol import sign_est_csr
        with app.app_context():
            pem, _serial = sign_est_csr(db.session.get(CA, ca_id), _rsa_csr('est-seconds.example.test'))
            db.session.commit()
        return x509.load_pem_x509_certificate(pem.encode() if isinstance(pem, str) else pem)

    def test_an_hour_is_issued_to_the_second(self, app, auth_client, create_ca, kept_config):
        r = _patch(auth_client, self.URL, {'validity_seconds': HOUR})
        assert r.status_code == 200, r.get_json()
        got = auth_client.get(self.URL).get_json()['data']
        assert (got['validity_seconds'], got['validity_days']) == (HOUR, 1)
        _assert_issued_for(self._sign(app, create_ca(cn='EST seconds CA')['id']), HOUR)

    def test_thirty_days_alone_are_unchanged(self, app, auth_client, create_ca, kept_config):
        assert _patch(auth_client, self.URL, {'validity_days': 30}).status_code == 200
        got = auth_client.get(self.URL).get_json()['data']
        assert (got['validity_seconds'], got['validity_days']) == (30 * DAY, 30)
        _assert_issued_for(self._sign(app, create_ca(cn='EST days CA')['id']), 30 * DAY)

    @pytest.mark.parametrize('body,message', [
        ({'validity_seconds': 59}, 'validity_seconds must be at least 60 and end before 9999-12-31T23:59:59Z'),
        ({'validity_seconds': 'soon'}, 'validity_seconds must be an integer'),
        ({'validity_days': 2, 'validity_seconds': HOUR}, 'validity_days and validity_seconds disagree'),
    ])
    def test_the_bounds_and_the_agreement(self, auth_client, kept_config, body, message):
        r = _patch(auth_client, self.URL, body)
        assert r.status_code == 400 and message in r.get_json()['message']

    def test_days_alone_sent_back_keep_the_seconds(self, app, auth_client, kept_config):
        assert _patch(auth_client, self.URL, {'validity_seconds': HOUR}).status_code == 200
        assert _patch(auth_client, self.URL, {'validity_days': 1}).status_code == 200
        assert auth_client.get(self.URL).get_json()['data']['validity_seconds'] == HOUR
        assert _patch(auth_client, self.URL, {'validity_days': 2}).status_code == 200
        assert auth_client.get(self.URL).get_json()['data']['validity_seconds'] == 2 * DAY

    def test_stored_seconds_that_disagree_with_the_days_are_not_read(self, app, auth_client, kept_config):
        # What an older node, or a restored archive, writing days alone leaves behind
        with app.app_context():
            restore({'est_validity_days': '3', 'est_validity_seconds': str(HOUR)})
        got = auth_client.get(self.URL).get_json()['data']
        assert (got['validity_seconds'], got['validity_days']) == (3 * DAY, 3)

    def test_an_archive_with_days_alone_restores_days_alone(self, app, auth_client, kept_config):
        """A 3.6 archive over an EST set to one hour: its day, not the hour left behind."""
        from api.est_protocol import est_validity
        from services.backup import BackupService
        assert _patch(auth_client, self.URL, {'validity_seconds': HOUR}).status_code == 200
        with app.app_context():
            BackupService()._restore_settings(
                {'configuration': {'settings': {'est_validity_days': '1'}}}, {'settings': 0})
            db.session.commit()
            assert est_validity() == (1, DAY)


# --- SCEP -------------------------------------------------------------------------

def _scep_issue(app, ca_id, template):
    from services.scep.scep_service import SCEPService
    csr = _rsa_csr('scep-seconds.example.test')
    with app.app_context():
        ca = db.session.get(CA, ca_id)
        tpl = db.session.get(CertificateTemplate, template) if template else None
        svc = SCEPService(ca_refid=ca.refid, auto_approve=True, template=tpl)
        req = SCEPRequest(transaction_id=f'scep-seconds-{template}', ca_refid=ca.refid,
                          csr=base64.b64encode(csr.public_bytes(serialization.Encoding.DER)).decode(),
                          status='pending', subject=csr.subject.rfc4514_string())
        db.session.add(req)
        db.session.flush()
        refid = svc._auto_approve_request(req, csr)
        db.session.commit()
        row = Certificate.query.filter_by(refid=refid).first()
        cert = x509.load_pem_x509_certificate(base64.b64decode(row.crt))
        db.session.delete(req)
        db.session.commit()
        return cert


@pytest.fixture
def scep_template(app):
    made = []

    def make(**validity):
        with app.app_context():
            tpl = CertificateTemplate(name=f'SCEP seconds {len(made)}-{id(made)}', template_type='custom',
                                      extensions_template=json.dumps({}), is_active=True, **validity)
            db.session.add(tpl)
            db.session.commit()
            made.append(tpl.id)
            return tpl.id
    yield make
    from tests.fixtures.templates import delete_templates
    with app.app_context():
        delete_templates(made)
        db.session.commit()


class TestScep:
    def test_a_template_of_an_hour_issues_an_hour_backdated(self, app, create_ca, scep_template):
        tpl = scep_template(validity_days=1, validity_seconds=HOUR)
        _assert_issued_for(_scep_issue(app, create_ca(cn='SCEP seconds CA')['id'], tpl), HOUR)

    def test_a_template_of_thirty_days_issues_thirty_days_backdated(self, app, create_ca, scep_template):
        tpl = scep_template(validity_days=30)
        _assert_issued_for(_scep_issue(app, create_ca(cn='SCEP days CA')['id'], tpl), 30 * DAY)


# --- WSTEP ------------------------------------------------------------------------

def _set_template_validity(app, days, seconds):
    with app.app_context():
        tpl = CertificateTemplate.query.filter_by(name='WSTEP Smartcard Logon').first()
        tpl.validity_days, tpl.validity_seconds = days, seconds
        db.session.commit()


def _wstep_issue(app, ca_id, **validity):
    from services.wstep import wstep_service
    csr, _ = _make_csr('seconds-user.example.test', ekus=[ExtendedKeyUsageOID.CLIENT_AUTH])
    with app.app_context():
        pem, err = wstep_service.issue(db.session.get(CA, ca_id), csr.public_bytes(Encoding.DER),
                                       profile=None, **validity)
    assert err is None, err
    return x509.load_pem_x509_certificate(pem.encode())


class TestWstep:
    def test_the_matched_template_of_an_hour_issues_an_hour(self, app, smartcard_template_config):  # noqa: F811
        _set_template_validity(app, 1, HOUR)
        try:
            _assert_issued_for(_wstep_issue(app, smartcard_template_config['id'], validity_days=30), HOUR)
        finally:
            _set_template_validity(app, 365, None)

    def test_the_profile_seconds_apply_without_a_template_duration(self, app, smartcard_template_config):  # noqa: F811
        _set_template_validity(app, None, None)
        try:
            _assert_issued_for(_wstep_issue(app, smartcard_template_config['id'], validity_days=1,
                                            validity_seconds=HOUR), HOUR)
            _assert_issued_for(_wstep_issue(app, smartcard_template_config['id'], validity_days=30), 30 * DAY)
        finally:
            _set_template_validity(app, 365, None)

    def test_the_protocol_reads_the_profile_duration(self):
        from api.wstep_protocol import _validity_seconds
        from models import WindowsEnrollmentProfile
        assert _validity_seconds(WindowsEnrollmentProfile(validity_days=1, validity_seconds=4 * HOUR)) == 4 * HOUR
        assert _validity_seconds(WindowsEnrollmentProfile(validity_days=30)) == 30 * DAY
        assert _validity_seconds(None) == 365 * DAY

    def test_a_policy_cap_applies_after_the_hour_floor(self, app, smartcard_template_config):  # noqa: F811
        """#477: the floor raises 15 minutes to an hour, a policy capping at 30 minutes still wins."""
        from models.policy import CertificatePolicy
        _set_template_validity(app, 1, 15 * 60)
        with app.app_context():
            pol = CertificatePolicy(name='wstep-floor-cap', policy_type='issuance',
                                    ca_id=smartcard_template_config['id'], is_active=True, priority=100)
            pol.set_rules({'max_validity_seconds': 30 * 60})
            db.session.add(pol)
            db.session.commit()
            pid = pol.id
        try:
            _assert_issued_for(_wstep_issue(app, smartcard_template_config['id'], validity_days=30), 30 * 60)
        finally:
            _set_template_validity(app, 365, None)
            with app.app_context():
                db.session.delete(db.session.get(CertificatePolicy, pid))
                db.session.commit()

    def test_the_issuing_ca_expiry_applies_after_the_hour_floor(self, app, smartcard_template_config,  # noqa: F811
                                                                monkeypatch):
        """#477: a CA certificate ending in 40 minutes ends the hour the floor gives."""
        from utils import ca_signing_window
        end = utc_now() + timedelta(minutes=40)
        monkeypatch.setattr(ca_signing_window, 'clamp_not_after', lambda wanted, _ca: min(wanted, end))
        _set_template_validity(app, 1, 15 * 60)
        try:
            _assert_issued_for(_wstep_issue(app, smartcard_template_config['id'], validity_days=30), 40 * 60)
        finally:
            _set_template_validity(app, 365, None)
