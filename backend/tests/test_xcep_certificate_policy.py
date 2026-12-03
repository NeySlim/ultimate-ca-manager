"""MS-XCEP GetPolicies on the Certificate binding (#465; SQLite, and PostgreSQL with
UCM_TEST_APP_PG_URL): the TLS client certificate authenticates, before the body is read; the
holder of a valid certificate issued through Windows enrollment gets the policy of the profile
recorded on it, under the same rules as renewal on the CES Certificate binding."""
import datetime
import io
import logging

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from lxml import etree

from models import AuditLog, CA, Certificate, CertificateTemplate, db
from services.kerberos import negotiate_auth
from services.xcep import CEP_CERTIFICATE_PATH
from tests.test_windows_profile_former_ca_renewal import (  # noqa: F401
    NOT_RECOGNIZED, listener, moved_by_api, mtls_on_a2, restarts,
)
from tests.test_windows_profile_renewal import (  # noqa: F401
    _enrolled, _key, _row, _signed, directory, mtls_anchor,
)
from tests.test_windows_profile_routing import XCEP_NS, _fault, _get_policies, _policy, _profile, world  # noqa: F401
from tests.windows_profile_support import restore, set_config, snapshot
from tests.windows_profile_support import windows_profiles_restored  # noqa: F401

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')

SOAP = {'Content-Type': 'application/soap+xml; charset=utf-8'}
TLS_POLICY_REFUSED = ('Policy discovery over TLS is served only for a certificate issued under the mTLS '
                      'trusted CA, or by a former CA its profile lists')


def _der(cert):
    return cert.public_bytes(serialization.Encoding.DER)


def _cep(client, cert=None, body=None, **kwargs):
    """POST GetPolicies, *cert* as the native TLS client certificate."""
    environ = kwargs.pop('environ_base', {})
    if cert is not None:
        environ = dict(environ, peercert=_der(cert))
    return client.post(CEP_CERTIFICATE_PATH, data=_get_policies() if body is None else body,
                       environ_base=environ, headers={**SOAP, **kwargs.pop('headers', {})}, **kwargs)


def _proxied(client, cert, verify='SUCCESS', remote='127.0.0.1'):
    pem = cert.public_bytes(serialization.Encoding.PEM).decode().replace('\n', ' ').strip()
    return _cep(client, environ_base={'REMOTE_ADDR': remote},
                headers={'X-SSL-Client-Cert': pem, 'X-SSL-Client-Verify': verify})


def _top(app):
    with app.app_context():
        return db.session.query(db.func.max(AuditLog.id)).scalar() or 0


def _refusals(app, floor):
    with app.app_context():
        return [a.details for a in AuditLog.query.filter(
            AuditLog.id > floor, AuditLog.action == 'windows_enrollment.refused').order_by(AuditLog.id)]


def _friendly_name(response):
    return etree.fromstring(response.data).find(f'.//{{{XCEP_NS}}}policyFriendlyName').text


def _attributes(response, name):
    root = etree.fromstring(response.data)
    return [int(e.text) for e in root.iter(f'{{{XCEP_NS}}}{name}')]


def _cauris(response):
    root = etree.fromstring(response.data)
    return sorted(int(c.find(f'{{{XCEP_NS}}}clientAuthentication').text) for c in root.iter(f'{{{XCEP_NS}}}cAURI'))


@pytest.fixture
def held(app, client, directory):
    """A certificate of profile c04-a (not the default) issued over Kerberos, mTLS anchored on its CA."""
    old, key = _enrolled(client, directory, 'usera@C04A.TEST', 'cep-cert-host')
    with mtls_anchor(app, directory['cas']['A']['refid']):
        yield directory, old, key


# --- Criteria 1 and 2: the policy of the certificate's own profile, natively or by a trusted proxy ---

def _served(caplog):
    return [r.getMessage() for r in caplog.records if r.name == 'api.xcep_protocol' and 'served to' in r.getMessage()]


def test_the_policy_is_logged_as_served_only_when_it_is(client, held, monkeypatch, caplog):
    import api.xcep_protocol as xcep
    _world, old, _key = held
    with caplog.at_level(logging.INFO, logger='api.xcep_protocol'):
        assert _cep(client, old).status_code == 200
    assert len(_served(caplog)) == 1
    caplog.clear()
    monkeypatch.setattr(xcep, '_handle_get_policies', lambda *a, **k: xcep._fault_response('no CA', status=503))
    with caplog.at_level(logging.INFO, logger='api.xcep_protocol'):
        assert _cep(client, old).status_code == 503
    assert _served(caplog) == []



def test_the_holder_gets_the_policy_of_its_own_profile(app, client, held):
    world, old, _key_old = held
    r = _cep(client, old)
    with app.app_context():
        policy_id, default_id = _profile('c04-a').policy_id, _profile('c04-b').policy_id
    assert _policy(r) == (policy_id, ['C04 A User']) and policy_id != default_id
    assert _friendly_name(r) == 'Ultimate CA Manager - C04 A CA'


def test_a_trusted_proxy_forwards_the_certificate(app, client, directory, monkeypatch):
    """Behind a proxy the listener's anchor does not apply: the proxy verified the chain."""
    monkeypatch.setenv('UCM_TRUSTED_PROXIES', '127.0.0.1')
    old, _k = _enrolled(client, directory, 'usera@C04A.TEST', 'cep-cert-proxied')
    with app.app_context():
        policy_id = _profile('c04-a').policy_id
    assert _policy(_proxied(client, old))[0] == policy_id
    assert _fault(_proxied(client, old, verify='FAILED')) == (400, 's:Sender', 'Authentication failed')


def test_a_forwarded_certificate_from_an_untrusted_peer_is_ignored(app, client, directory, monkeypatch, caplog):
    monkeypatch.setenv('UCM_TRUSTED_PROXIES', '127.0.0.1')
    old, _k = _enrolled(client, directory, 'usera@C04A.TEST', 'cep-cert-forged')
    with caplog.at_level(logging.WARNING):
        r = _proxied(client, old, remote='203.0.113.7')
    assert _fault(r) == (400, 's:Sender', 'Authentication failed')
    assert 'XCEP: ignoring SSL_CLIENT_CERT from untrusted peer' in caplog.text


# --- Criterion 3: authentication before the body ---------------------------------------------------

class _WatchedInput(io.BytesIO):
    """The WSGI input: records every read, whatever reads it (stream, get_data, data, form)."""

    def __init__(self, data):
        super().__init__(data)
        self.reads = 0

    def read(self, *args):
        self.reads += 1
        return super().read(*args)

    def readline(self, *args):
        self.reads += 1
        return super().readline(*args)

    def readinto(self, buffer):
        self.reads += 1
        return super().readinto(buffer)


def test_no_certificate_is_refused_before_the_body_is_read(app, client, directory):
    body = _WatchedInput(b'<not-soap')
    r = client.post(CEP_CERTIFICATE_PATH, input_stream=body, content_length=len(body.getvalue()), headers=SOAP)
    assert _fault(r) == (400, 's:Sender', 'Authentication failed')
    assert body.reads == 0 and body.tell() == 0
    assert b'RelatesTo' not in r.data


def test_the_watched_input_sees_the_holder_s_body_read(client, held):
    """The watch above is live: the holder's request reads its body through it."""
    _w, old, _k = held
    body = _WatchedInput(_get_policies())
    r = client.post(CEP_CERTIFICATE_PATH, input_stream=body, content_length=len(body.getvalue()),
                    environ_base={'peercert': _der(old)}, headers=SOAP)
    assert r.status_code == 200, r.data
    assert body.reads > 0


def test_get_and_head_answer_200(client, directory):
    assert client.get(CEP_CERTIFICATE_PATH).status_code == 200
    assert client.head(CEP_CERTIFICATE_PATH).status_code == 200


def test_a_body_too_large_is_413(client, held):
    _w, old, _k = held
    from api.xcep_protocol import XCEP_MAX_BODY_BYTES
    assert _cep(client, old, body=b'x' * (XCEP_MAX_BODY_BYTES + 1)).status_code == 413


def test_the_holder_s_malformed_body_is_a_fault(client, held):
    _w, old, _k = held
    status, code, reason = _fault(_cep(client, old, body=b'<not-soap'))
    assert (status, code) == (400, 's:Sender') and reason.startswith('Malformed request')


# --- Criterion 4: refusals, each with its message; audited for a stored certificate only ------------

def _lookalike(old):
    """Self-signed with the subject and serial of *old*: stored nowhere."""
    key = _key()
    return (x509.CertificateBuilder().subject_name(old.subject).issuer_name(old.subject)
            .public_key(key.public_key()).serial_number(old.serial_number)
            .not_valid_before(old.not_valid_before_utc).not_valid_after(old.not_valid_after_utc)
            .sign(key, hashes.SHA256()))


def _twin_under_b(world, old):
    original = _row(old)
    columns = {c.name: getattr(original, c.name) for c in Certificate.__table__.columns
               if c.name not in ('id', 'refid')}
    columns.update(caref=world['cas']['B']['refid'], windows_profile_id=_profile('c04-b').id)
    db.session.add(Certificate(refid=f'{original.refid}-b', **columns))


REFUSALS = {
    'revoked': (400, 'Signing certificate has been revoked'),
    'expired': (400, 'Signing certificate has expired'),
    'superseded': (400, 'Signing certificate has been superseded by a newer one'),
    'disabled': (400, 'The Windows enrollment profile c04-a is disabled'),
    'deleted': (400, 'The Windows enrollment profile of this certificate no longer exists'),
    'two-profiles': (400, 'The certificate is recorded under several Windows enrollment profiles'),
    'no-issuing-ca': (503, 'The Windows enrollment profile c04-a has no issuing CA'),
}


@pytest.mark.parametrize('kind', sorted(REFUSALS))
def test_a_stored_certificate_that_may_not_renew_is_refused_and_audited(app, client, held, kind):
    world, old, _k = held
    with app.app_context():
        row = _row(old)
        if kind == 'revoked':
            row.revoked = True
        elif kind == 'expired':
            row.valid_to = datetime.datetime(2000, 1, 1)
        elif kind == 'superseded':
            row.archived = True
        elif kind == 'disabled':
            _profile('c04-a').enabled = False
        elif kind == 'deleted':
            row.windows_profile_id = 10 ** 6
        elif kind == 'two-profiles':
            _twin_under_b(world, old)
        elif kind == 'no-issuing-ca':
            _profile('c04-a').issuing_ca_refid = None
        db.session.commit()
    floor = _top(app)
    status, reason = REFUSALS[kind]
    r = _cep(client, old)
    assert _fault(r) == (status, 's:Sender' if status < 500 else 's:Receiver', reason)
    (details,) = _refusals(app, floor)
    assert details.startswith('CEP certificate request from 127.0.0.1 refused: ' + reason), details
    assert f'serial {old.serial_number}' in details


def test_a_certificate_not_yet_valid_is_refused_and_audited(app, client, held, monkeypatch):
    """Judged on the certificate's notBefore, as on the CES Certificate binding."""
    from services.cert import issued_lookup
    _w, old, _k = held
    before = old.not_valid_before_utc.replace(tzinfo=None) - datetime.timedelta(days=1)
    monkeypatch.setattr(issued_lookup, 'utc_now', lambda: before)
    floor = _top(app)
    reason = 'Signing certificate is not yet valid'
    assert _fault(_cep(client, old)) == (400, 's:Sender', reason)
    (details,) = _refusals(app, floor)
    assert details.startswith('CEP certificate request from 127.0.0.1 refused: ' + reason), details


def test_a_certificate_stored_nowhere_is_refused_without_audit(app, client, held):
    _w, old, _k = held
    floor = _top(app)
    assert _fault(_cep(client, _lookalike(old))) == (400, 's:Sender', NOT_RECOGNIZED)
    assert _refusals(app, floor) == []


def test_a_certificate_issued_another_way_is_refused(app, client, held):
    """An mTLS login certificate of the same CA: stored, not issued through Windows enrollment."""
    world, _old, _k = held
    login, _key_login = _signed(app, world['cas']['A']['id'], 'cep-cert-login', source='manual')
    floor = _top(app)
    reason = 'The certificate was not issued through Windows enrollment'
    assert _fault(_cep(client, login)) == (400, 's:Sender', reason)
    (details,) = _refusals(app, floor)
    assert reason in details and 'profile -' in details


ISSUING_CA_REVOKED = 'The issuing CA C04 A CA of the Windows enrollment profile c04-a is revoked, itself or up its chain'


def test_a_certificate_under_a_revoked_issuing_ca_is_refused_and_audited(app, client, held):
    """The CEP signs nothing, so the revoked CA of the profile is refused here (RFC 5280 6.1.3)."""
    world, old, _k = held
    with app.app_context():
        db.session.get(CA, world['cas']['A']['id']).revoked = True
        db.session.commit()
    try:
        floor = _top(app)
        assert _fault(_cep(client, old)) == (503, 's:Receiver', ISSUING_CA_REVOKED)
        (details,) = _refusals(app, floor)
        assert details.startswith('CEP certificate request from 127.0.0.1 refused: ' + ISSUING_CA_REVOKED), details
    finally:
        with app.app_context():
            db.session.get(CA, world['cas']['A']['id']).revoked = False
            db.session.commit()


# --- Criterion 5: a former CA the profile lists, as on the CES ----------------------------------------

@pytest.mark.parametrize('cut', [None, 'removed', 'ca-revoked'])
def test_a_former_ca_s_certificate_discovers_the_policy_until_cut(
        app, client, auth_client, world, directory, request, listener, cut):
    old, _k = _enrolled(client, world, 'usera@C04A.TEST', f'cep-cert-former-{cut}')
    _data, _a2, profile_id = request.getfixturevalue('moved_by_api')
    # The listener trusts A beside its anchor A2: the certificate is set aside, read by this route
    listener(world['cas']['A']['refid'])
    try:
        if cut == 'removed':
            assert auth_client.put(f'/api/v2/windows-profiles/{profile_id}',
                                   json={'renewal_ca_refids': []}).status_code == 200
        elif cut == 'ca-revoked':
            with app.app_context():
                db.session.get(CA, world['cas']['A']['id']).revoked = True
                db.session.commit()
        r = _cep(client, old)
        if cut is None:
            with app.app_context():
                assert _policy(r)[0] == _profile('c04-a').policy_id
        else:
            assert _fault(r) == (400, 's:Sender', NOT_RECOGNIZED if cut == 'removed'
                                 else 'The former CA C04 A CA of this profile is revoked')
    finally:
        with app.app_context():
            db.session.get(CA, world['cas']['A']['id']).revoked = False
            db.session.commit()


def test_a_set_aside_certificate_still_opens_no_login(app, client, world, directory, request, listener,
                                                       monkeypatch):
    from services.mtls_auth_service import MTLSAuthService
    seen = []
    monkeypatch.setattr(MTLSAuthService, 'authenticate_certificate',
                        staticmethod(lambda info: seen.append(info) or (None, None, 'Certificate not enrolled')))
    old, _k = _enrolled(client, world, 'usera@C04A.TEST', 'cep-cert-former-login')
    request.getfixturevalue('moved_by_api')
    listener(world['cas']['A']['refid'])
    assert _cep(client, old).status_code == 200
    client.post('/api/v2/auth/login/mtls', environ_base={'peercert': _der(old)})
    assert seen == []


# --- Criterion 6: rule A5 of the native listener ------------------------------------------------------

def test_a_native_certificate_outside_the_mtls_anchor_is_refused(app, client, directory, monkeypatch):
    """Anchored on S, never listed: refused natively and audited; behind a trusted proxy, served."""
    old, _k = _enrolled(client, directory, 'usera@C04A.TEST', 'cep-cert-a5')
    floor = _top(app)
    with mtls_anchor(app, directory['cas']['S']['refid']):
        assert _fault(_cep(client, old)) == (400, 's:Sender', TLS_POLICY_REFUSED)
        monkeypatch.setenv('UCM_TRUSTED_PROXIES', '127.0.0.1')
        assert _proxied(client, old).status_code == 200
    (details,) = _refusals(app, floor)
    assert TLS_POLICY_REFUSED in details and 'profile c04-a' in details


# --- Criterion 7: the subject is taken from the certificate being renewed ----------------------------

def test_every_template_announces_the_subject_of_the_existing_certificate(client, held):
    _w, old, _k = held
    r = _cep(client, old)
    assert _attributes(r, 'subjectNameFlags') == [0x00010009]
    assert _attributes(r, 'enrollmentFlags') == [0x40]


@pytest.mark.parametrize('template_type, ad_derived, kerberos', [
    ('web_server', False, 0x18000000), ('usr_cert', True, 0x82000000), ('usr_cert', False, 0x00010001)])
def test_the_certificate_binding_leaves_the_kerberos_issuance_as_it_was(template_type, ad_derived, kerberos):
    """The issuance on the Kerberos binding reads ``subject_name_flags``, which keeps its values."""
    from services.wstep.wstep_service import _subject_source
    from services.xcep.policy_builder import announced_subject_name_flags, subject_name_flags
    template = CertificateTemplate(name='t', template_type=template_type, ad_derived_subject=ad_derived)
    assert subject_name_flags(template) == kerberos
    assert announced_subject_name_flags(template, 'kerberos') == kerberos
    assert announced_subject_name_flags(template, 'account') == 0x00010001
    assert announced_subject_name_flags(template, 'certificate') == 0x00010009
    expected = 'machine' if template_type == 'web_server' else 'directory' if ad_derived else 'request'
    assert _subject_source(template) == expected


def test_an_unknown_binding_is_refused():
    from services.xcep.policy_builder import announced_subject_name_flags
    with pytest.raises(ValueError):
        announced_subject_name_flags(CertificateTemplate(name='t', template_type='usr_cert'), 'anonymous')


# --- Criterion 8: the CES URIs announced -------------------------------------------------------------

@pytest.mark.parametrize('fips, expected', [(None, [2, 4, 8]), ('FIPS refusal', [4, 8])])
def test_kerberos_is_announced_only_where_it_would_serve(client, held, monkeypatch, fips, expected):
    _w, old, _k = held
    monkeypatch.setattr(negotiate_auth, 'fips_refusal', lambda: fips)
    r = _cep(client, old)
    assert r.status_code == 200, r.data
    assert _cauris(r) == expected


# --- Criterion 11: the XCEP switch ----------------------------------------------------------------------

def test_xcep_turned_off_answers_503(app, client, held):
    _w, old, _k = held
    with app.app_context():
        saved = snapshot(('xcep_enabled',))
        set_config('xcep_enabled', 'false')
    try:
        r = _cep(client, old)
        assert (r.status_code, r.get_data(as_text=True)) == (503, 'XCEP disabled')
    finally:
        with app.app_context():
            restore(saved)
