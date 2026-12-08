"""SCEP on a profile with an RA certificate (#481): GetCACert serves the RA, the profile's CA
and its parents; a request is decrypted with the key its recipient identifier names (current
RA, previous RA, or the CA), and CertRep is signed by that recipient; a failure before the
recipient is known is signed by the current RA; GetNextCACert stays signed by the CA."""
import base64
import hashlib
import json
import logging
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import asn1crypto.cms
import asn1crypto.core
import asn1crypto.x509
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.serialization import pkcs7
from cryptography.x509.oid import NameOID

import fips_mode
from models import CA, SCEPRequest, SystemConfig, db
from models.scep import ScepProfile
from models.scep_ra_cert import ScepRaCert
from services.scep import ra_cert
from services.scep.crypto_helpers import create_degenerate_pkcs7, create_signed_pkcs7
from tests.test_scep_fips import _envelope
from tests.test_scep_rfc8894_operations import (
    FAIL_INFO_OID, MESSAGE_TYPE_OID, PKI_STATUS_OID, SENDER_NONCE_OID, TRANSACTION_ID_OID,
    _client_identity, _decrypt_response, _response_attributes,
)

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates', 'drop_new_config_rows')

CHALLENGE = 'ra protocol challenge'
SUCCESS, FAILURE, PENDING = '0', '2', '3'
BAD_ALG, BAD_MESSAGE_CHECK, BAD_REQUEST = '0', '1', '2'
_DIGESTS = {'sha256': hashes.SHA256, 'sha384': hashes.SHA384, 'sha512': hashes.SHA512}


@pytest.fixture(scope='module')
def chain(create_ca):
    root = create_ca(cn='SCEP RA protocol root')
    sub = create_ca(cn='SCEP RA protocol sub', type='intermediate', parentCAId=root['id'])
    return root['id'], sub['id']


def _profile(auth_client, app, ca_id, *, ra=True, auto_approve=True):
    tag = uuid.uuid4().hex[:8]
    r = auth_client.post('/api/v2/scep/profiles', data=json.dumps({
        'name': f'ra-proto-{tag}', 'url_slug': f'ra-proto-{tag}', 'ca_id': ca_id,
        'auto_approve': auto_approve, 'challenge_password': CHALLENGE}),
        content_type='application/json')
    assert r.status_code == 200, r.data
    profile = r.get_json()['data']
    with app.app_context():
        db.session.get(ScepProfile, profile['id']).ra_enabled = ra
        db.session.commit()
    return profile['id'], profile['url_slug']


@pytest.fixture
def ra_profile(auth_client, app, chain):
    return _profile(auth_client, app, chain[1])


def _ca_cert(ca_id):
    return x509.load_pem_x509_certificate(base64.b64decode(db.session.get(CA, ca_id).crt))


def _current_ra(app, profile_id):
    with app.app_context():
        return ra_cert.ra_for_profile(db.session.get(ScepProfile, profile_id))[1]


def _url(slug, operation):
    return f'/scep/{slug}/pkiclient.exe?operation={operation}'


def _attrs(txn, message_type):
    return [
        {'type': TRANSACTION_ID_OID, 'values': [asn1crypto.core.PrintableString(txn)]},
        {'type': MESSAGE_TYPE_OID, 'values': [asn1crypto.core.PrintableString(str(message_type))]},
        {'type': SENDER_NONCE_OID, 'values': [asn1crypto.core.OctetString(secrets.token_bytes(16))]},
    ]


def _pkcs_req(recipient, identity, *, transport='oaep-sha256', cipher='aes128', txn=None,
              message_type=19):
    cert, key = identity
    csr = (x509.CertificateSigningRequestBuilder().subject_name(cert.subject)
           .add_attribute(x509.oid.AttributeOID.CHALLENGE_PASSWORD, CHALLENGE.encode())
           .sign(key, hashes.SHA256()))
    payload = _envelope(csr.public_bytes(serialization.Encoding.DER), [(recipient, transport)], cipher)
    return create_signed_pkcs7(payload, key, cert,
                               signed_attributes=_attrs(txn or secrets.token_hex(8), message_type))


class _IssuerAndSubject(asn1crypto.core.Sequence):
    """RFC 8894 §3.3.3, the content of a GetCertInitial."""
    _fields = [('issuer', asn1crypto.x509.Name), ('subject', asn1crypto.x509.Name)]


def _get_cert_initial(recipient, identity, issuer, txn, transport='oaep-sha256'):
    cert, key = identity
    payload = _IssuerAndSubject({
        'issuer': asn1crypto.x509.Name.load(issuer.subject.public_bytes()),
        'subject': asn1crypto.x509.Name.load(cert.subject.public_bytes())}).dump()
    envelope = _envelope(payload, [(recipient, transport)], 'aes128')
    return create_signed_pkcs7(envelope, key, cert, signed_attributes=_attrs(txn, 20))


def _post(client, slug, message):
    return client.post(_url(slug, 'PKIOperation'), data=message,
                       content_type='application/x-pki-message')


def _signed_by(body, cert):
    """True when the CMS SignedData in *body* is signed by *cert*'s key and names it as signer."""
    signed = asn1crypto.cms.ContentInfo.load(body)['content']
    (info,) = signed['signer_infos']
    sid = info['sid'].chosen
    named = asn1crypto.x509.Certificate.load(cert.public_bytes(serialization.Encoding.DER))
    if sid['serial_number'].native != cert.serial_number or sid['issuer'].dump() != named.issuer.dump():
        return False
    digest = _DIGESTS[info['digest_algorithm']['algorithm'].native]
    content = signed['encap_content_info']['content'].native or b''
    attrs = {a['type'].native: a['values'][0].native for a in info['signed_attrs']}
    if attrs['message_digest'] != hashlib.new(digest.name, content).digest():
        return False
    raw = info['signed_attrs'].dump()
    try:
        cert.public_key().verify(info['signature'].native, b'\x31' + raw[1:],
                                 padding.PKCS1v15(), digest())
    except Exception:
        return False
    return True


def _issued(body, identity):
    degenerate = asn1crypto.cms.ContentInfo.load(_decrypt_response(body, identity[1], identity[0]))
    (only,) = degenerate['content']['certificates']
    return x509.load_der_x509_certificate(only.chosen.dump())


def _lookalike(public_key):
    """A certificate for *public_key* under a name and serial UCM never issued."""
    signer = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'stale recipient')])
    now = datetime.now(timezone.utc)
    return (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(public_key)
            .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(minutes=1))
            .not_valid_after(now + timedelta(days=1)).sign(signer, hashes.SHA256()))


def _set_config(key, value):
    row = SystemConfig.query.filter_by(key=key).first()
    if value is None:
        if row is not None:
            db.session.delete(row)
    elif row is None:
        db.session.add(SystemConfig(key=key, value=value))
    else:
        row.value = value
    db.session.commit()


@pytest.fixture
def getcacert_chain(app):
    with app.app_context():
        row = SystemConfig.query.filter_by(key='scep_getcacert_chain').first()
        saved = row.value if row is not None else None

    def _set(value):
        with app.app_context():
            _set_config('scep_getcacert_chain', value)
    yield _set
    _set(saved)


class TestGetCACert:

    @pytest.mark.parametrize('chain_setting', [None, 'true'])
    def test_an_ra_profile_serves_the_ra_its_ca_and_the_root(self, app, client, chain, ra_profile,
                                                             getcacert_chain, chain_setting):
        getcacert_chain(chain_setting)
        _pid, slug = ra_profile
        response = client.get(_url(slug, 'GetCACert'))
        assert response.status_code == 200, response.data
        assert response.content_type == 'application/x-x509-ca-ra-cert'
        served = pkcs7.load_der_pkcs7_certificates(response.data)
        ra = _current_ra(app, ra_profile[0])
        with app.app_context():
            expected = {ra.serial_number, _ca_cert(chain[1]).serial_number, _ca_cert(chain[0]).serial_number}
        assert len(served) == 3 and {c.serial_number for c in served} == expected

    @pytest.mark.parametrize('chain_setting', [None, 'true'])
    def test_a_profile_without_ra_is_unchanged(self, app, auth_client, client, chain,
                                               getcacert_chain, chain_setting):
        getcacert_chain(chain_setting)
        pid, slug = _profile(auth_client, app, chain[1], ra=False)
        response = client.get(_url(slug, 'GetCACert'))
        assert response.status_code == 200
        with app.app_context():
            sub, root = _ca_cert(chain[1]), _ca_cert(chain[0])
            assert ScepRaCert.query.filter_by(profile_id=pid).count() == 0
        if chain_setting:
            assert response.content_type == 'application/x-x509-ca-ra-cert'
            assert response.data == create_degenerate_pkcs7([sub, root])
        else:
            assert response.content_type == 'application/x-x509-ca-cert'
            assert response.data == sub.public_bytes(serialization.Encoding.DER)

    def test_no_ra_available_is_a_503(self, app, client, ra_profile, monkeypatch):
        def offline(*args, **kwargs):
            raise ValueError('the CA is offline')
        monkeypatch.setattr(ra_cert, '_issue', offline)
        _pid, slug = ra_profile
        for operation in ('GetCACert', 'PKIOperation'):
            response = (client.get(_url(slug, operation)) if operation == 'GetCACert'
                        else _post(client, slug, b'0'))
            assert response.status_code == 503, (operation, response.data)
            assert b'has no RA certificate available' in response.data
            assert b'offline' not in response.data
        assert client.get(_url(slug, 'GetCACaps')).status_code == 200


class TestPkiOperation:

    @pytest.mark.parametrize('transport,cipher', [
        ('v15', 'aes128'), ('oaep-sha256', 'aes128'), ('oaep-sha256', 'aes256'), ('v15', 'aes256')])
    def test_encrypted_to_the_ra_is_answered_by_the_ra(self, app, client, chain, ra_profile,
                                                       transport, cipher):
        _pid, slug = ra_profile
        ra = _current_ra(app, ra_profile[0])
        identity = _client_identity('ra device')
        response = _post(client, slug, _pkcs_req(ra, identity, transport=transport, cipher=cipher))
        assert response.status_code == 200
        assert _response_attributes(response.data)[PKI_STATUS_OID] == SUCCESS
        assert _signed_by(response.data, ra)
        with app.app_context():
            sub = _ca_cert(chain[1])
        assert not _signed_by(response.data, sub)
        leaf = _issued(response.data, identity)
        leaf.verify_directly_issued_by(sub)  # the CA issues, the RA only answers

    def test_encrypted_to_the_ca_is_accepted_and_answered_by_the_ca(self, app, client, chain,
                                                                    ra_profile, caplog):
        _pid, slug = ra_profile
        ra = _current_ra(app, ra_profile[0])
        with app.app_context():
            sub = _ca_cert(chain[1])
        identity = _client_identity('ca device')
        with caplog.at_level(logging.WARNING):
            response = _post(client, slug, _pkcs_req(sub, identity))
        assert _response_attributes(response.data)[PKI_STATUS_OID] == SUCCESS
        assert _signed_by(response.data, sub) and not _signed_by(response.data, ra)
        _issued(response.data, identity).verify_directly_issued_by(sub)
        assert any('not the RA' in r.getMessage() for r in caplog.records)

    def test_previous_ra_then_get_cert_initial_after_approval(self, app, auth_client, client, chain):
        pid, slug = _profile(auth_client, app, chain[1], auto_approve=False)
        first = _current_ra(app, pid)
        with app.app_context():
            second = ra_cert.ra_for_profile(db.session.get(ScepProfile, pid), force=True)[1]
            sub = _ca_cert(chain[1])
        assert second.serial_number != first.serial_number
        served = pkcs7.load_der_pkcs7_certificates(client.get(_url(slug, 'GetCACert')).data)
        assert first.serial_number not in {c.serial_number for c in served}

        identity, txn = _client_identity('polling device'), secrets.token_hex(8)
        response = _post(client, slug, _pkcs_req(first, identity, txn=txn))
        assert _response_attributes(response.data)[PKI_STATUS_OID] == PENDING
        assert _signed_by(response.data, first)

        with app.app_context():
            request_id = SCEPRequest.query.filter_by(transaction_id=txn).one().id
        approved = auth_client.post(f'/api/v2/scep/{request_id}/approve')
        assert approved.status_code == 200, approved.data

        for recipient in (first, second):
            response = _post(client, slug, _get_cert_initial(recipient, identity, sub, txn))
            assert _response_attributes(response.data)[PKI_STATUS_OID] == SUCCESS
            assert _signed_by(response.data, recipient)
            _issued(response.data, identity).verify_directly_issued_by(sub)

    @pytest.mark.parametrize('transport', ['v15', 'oaep-sha256'])
    def test_a_revoked_ra_is_bad_message_check(self, app, client, ra_profile, transport, caplog):
        from models import Certificate
        from services.cert_service import CertificateService
        pid, slug = ra_profile
        revoked = _current_ra(app, pid)
        with app.app_context():
            row = Certificate.query.filter_by(source='scep_ra',
                                              serial_number=str(revoked.serial_number)).one()
            CertificateService.revoke_certificate(row.id, reason='keyCompromise', username='admin')
        with caplog.at_level(logging.WARNING):
            response = _post(client, slug, _pkcs_req(revoked, _client_identity('late'), transport=transport))
        attrs = _response_attributes(response.data)
        assert (attrs[PKI_STATUS_OID], attrs[FAIL_INFO_OID]) == (FAILURE, BAD_MESSAGE_CHECK)
        # Its name is known: no attempt with the CA key (v1.5 would answer at random)
        assert not any('legacy client' in r.getMessage() for r in caplog.records)
        assert any('RA certificate this endpoint does not serve' in r.getMessage() for r in caplog.records)
        current = _current_ra(app, pid)
        assert current.serial_number != revoked.serial_number
        assert _signed_by(response.data, current)

    def test_a_failure_before_decryption_is_signed_by_the_current_ra(self, app, client, ra_profile):
        _pid, slug = ra_profile
        ra = _current_ra(app, ra_profile[0])
        response = _post(client, slug, _pkcs_req(ra, _client_identity('odd'), message_type=99))
        attrs = _response_attributes(response.data)
        assert (attrs[PKI_STATUS_OID], attrs[FAIL_INFO_OID]) == (FAILURE, BAD_REQUEST)
        assert _signed_by(response.data, ra)

    def test_an_unknown_recipient_is_tried_with_the_ca_key_only(self, app, client, chain, ra_profile):
        _pid, slug = ra_profile
        ra = _current_ra(app, ra_profile[0])
        with app.app_context():
            sub = _ca_cert(chain[1])
        # A stale name over the CA's key: the legacy single-recipient attempt, as without RA
        response = _post(client, slug, _pkcs_req(_lookalike(sub.public_key()), _client_identity('a')))
        assert _response_attributes(response.data)[PKI_STATUS_OID] == SUCCESS
        assert _signed_by(response.data, sub)
        # A stale name over the RA's key: never tried blindly
        response = _post(client, slug, _pkcs_req(_lookalike(ra.public_key()), _client_identity('b')))
        attrs = _response_attributes(response.data)
        assert (attrs[PKI_STATUS_OID], attrs[FAIL_INFO_OID]) == (FAILURE, BAD_MESSAGE_CHECK)
        assert _signed_by(response.data, ra)

    @pytest.mark.parametrize('endpoint', ['ra turned off', 'global', 'another profile'])
    def test_an_ra_of_the_ca_is_never_tried_with_the_ca_key(self, app, client, ra_profile,
                                                            chain, endpoint, caplog):
        pid, slug = ra_profile
        ra = _current_ra(app, pid)
        with app.app_context():
            if endpoint == 'another profile':
                # Same CA, its own profile without RA: the first profile's RA is not its own
                tag = uuid.uuid4().hex[:8]
                other = ScepProfile(name=f'other-{tag}', url_slug=f'other-{tag}',
                                    ca_refid=db.session.get(ScepProfile, pid).ca_refid)
                db.session.add(other)
                slug = other.url_slug
            else:
                db.session.get(ScepProfile, pid).ra_enabled = False
            db.session.commit()
            saved = {k: (SystemConfig.query.filter_by(key=k).first() or SimpleNamespace(value=None)).value
                     for k in ('scep_ca_id', 'scep_enabled')}
            if endpoint == 'global':
                _set_config('scep_ca_id', str(chain[1]))
                _set_config('scep_enabled', 'true')
        url = f'/scep/{slug}/pkiclient.exe' if endpoint != 'global' else '/scep/pkiclient.exe'
        try:
            with caplog.at_level(logging.WARNING):
                response = client.post(f'{url}?operation=PKIOperation',
                                       data=_pkcs_req(ra, _client_identity('off')),
                                       content_type='application/x-pki-message')
        finally:
            with app.app_context():
                for k, v in saved.items():
                    _set_config(k, v)
        attrs = _response_attributes(response.data)
        assert (attrs[PKI_STATUS_OID], attrs[FAIL_INFO_OID]) == (FAILURE, BAD_MESSAGE_CHECK)
        assert not any('legacy client' in r.getMessage() for r in caplog.records)
        # A valid RA, not one out of service: the log says this endpoint does not serve it
        assert any('RA certificate this endpoint does not serve' in r.getMessage() for r in caplog.records)

    def test_fips_refuses_pkcs1v15_to_the_ra(self, app, client, ra_profile, monkeypatch):
        _pid, slug = ra_profile
        ra = _current_ra(app, ra_profile[0])
        monkeypatch.setattr(fips_mode, 'enabled', lambda: True)
        response = _post(client, slug, _pkcs_req(ra, _client_identity('fips v15'), transport='v15'))
        attrs = _response_attributes(response.data)
        assert (attrs[PKI_STATUS_OID], attrs[FAIL_INFO_OID]) == (FAILURE, BAD_ALG)
        assert _signed_by(response.data, ra)
        response = _post(client, slug, _pkcs_req(ra, _client_identity('fips oaep')))
        assert _response_attributes(response.data)[PKI_STATUS_OID] == SUCCESS
        assert _signed_by(response.data, ra)


def test_get_next_ca_cert_stays_signed_by_the_ca(app, auth_client, client, create_ca):
    cn = f'SCEP RA next {uuid.uuid4().hex[:8]}'
    current = create_ca(cn=cn, validityYears=5)
    successor = create_ca(cn=cn, validityYears=10)
    pid, slug = _profile(auth_client, app, current['id'])
    ra = _current_ra(app, pid)
    response = client.get(_url(slug, 'GetNextCACert'))
    assert response.status_code == 200, response.data
    with app.app_context():
        ca, next_ca = _ca_cert(current['id']), _ca_cert(successor['id'])
    assert _signed_by(response.data, ca) and not _signed_by(response.data, ra)
    inner = asn1crypto.cms.ContentInfo.load(response.data)['content']['encap_content_info']['content'].native
    assert [c.serial_number for c in pkcs7.load_der_pkcs7_certificates(inner)] == [next_ca.serial_number]


def test_an_issuance_is_audited_with_its_profile_and_recipient(app, client, chain, ra_profile):
    """#481: as WSTEP, a SCEP issuance writes certificate.issued, naming the profile and whether
    the request was encrypted to the RA or to the CA."""
    from models.audit_log import AuditLog
    _pid, slug = ra_profile
    ra = _current_ra(app, ra_profile[0])
    with app.app_context():
        sub = _ca_cert(chain[1])
        floor = db.session.query(db.func.max(AuditLog.id)).scalar() or 0
    expected = []
    for recipient, name, method in ((ra, 'audit ra device', 'RA'), (sub, 'audit ca device', 'CA')):
        identity = _client_identity(name)
        response = _post(client, slug, _pkcs_req(recipient, identity))
        assert _response_attributes(response.data)[PKI_STATUS_OID] == SUCCESS
        leaf = _issued(response.data, identity)
        expected.append(('certificate.issued', leaf.subject.rfc4514_string(), True,
                         f'SCEP enrollment from 127.0.0.1: serial {leaf.serial_number} '
                         f'(profile {slug}, encrypted to the {method})'))
    with app.app_context():
        rows = AuditLog.query.filter(AuditLog.id > floor, AuditLog.resource_type == 'certificate',
                                     AuditLog.action == 'certificate.issued').order_by(AuditLog.id).all()
        assert [(r.action, r.resource_name, r.success, r.details) for r in rows] == expected
        assert all(r.username == 'scep' and r.resource_id for r in rows)


def test_a_renewal_is_audited_with_the_old_serial(app, client, ra_profile):
    """#481: a RenewalReq signed by the certificate it renews writes certificate.renewed."""
    from models.audit_log import AuditLog
    _pid, slug = ra_profile
    ra = _current_ra(app, ra_profile[0])
    identity = _client_identity('audit renewed device')
    old = _issued(_post(client, slug, _pkcs_req(ra, identity)).data, identity)
    with app.app_context():
        floor = db.session.query(db.func.max(AuditLog.id)).scalar() or 0
    response = _post(client, slug, _pkcs_req(ra, (old, identity[1]), message_type=17))
    assert _response_attributes(response.data)[PKI_STATUS_OID] == SUCCESS
    new = _issued(response.data, (old, identity[1]))
    with app.app_context():
        (row,) = AuditLog.query.filter(AuditLog.id > floor, AuditLog.resource_type == 'certificate').all()
        assert (row.action, row.details) == ('certificate.renewed', (
            f'SCEP renewal from 127.0.0.1: old serial {old.serial_number}, new serial {new.serial_number} '
            f'(profile {slug}, encrypted to the RA)'))


def test_a_refused_renewal_of_a_stored_certificate_is_audited(app, client, ra_profile):
    """#481: as WSTEP's Certificate binding, a renewal refused to a certificate stored here, its key
    proven by the request's signature, writes a failed certificate.renewed with the reason."""
    from models.audit_log import AuditLog
    _pid, slug = ra_profile
    ra = _current_ra(app, ra_profile[0])
    identity = _client_identity('audit superseded device')
    old = _issued(_post(client, slug, _pkcs_req(ra, identity)).data, identity)
    assert _response_attributes(_post(client, slug, _pkcs_req(ra, (old, identity[1]), message_type=17)).data)[
        PKI_STATUS_OID] == SUCCESS
    with app.app_context():
        floor = db.session.query(db.func.max(AuditLog.id)).scalar() or 0
    response = _post(client, slug, _pkcs_req(ra, (old, identity[1]), message_type=17))
    assert _response_attributes(response.data)[PKI_STATUS_OID] == FAILURE
    with app.app_context():
        (row,) = AuditLog.query.filter(AuditLog.id > floor).all()
        assert (row.action, row.resource_type, row.success, row.username, row.details) == (
            'certificate.renewed', 'certificate', False, 'scep',
            'SCEP renewal refused from 127.0.0.1: Renewal: signer certificate has been superseded by a newer '
            f'one (old serial {old.serial_number}, profile {slug}, encrypted to the RA)')
    # A signer UCM never issued is refused without an entry: anonymous refusals would fill the log
    stranger = _client_identity('audit stranger device')
    with app.app_context():
        floor = db.session.query(db.func.max(AuditLog.id)).scalar() or 0
    response = _post(client, slug, _pkcs_req(ra, stranger, message_type=17))
    assert _response_attributes(response.data)[PKI_STATUS_OID] == FAILURE
    with app.app_context():
        assert AuditLog.query.filter(AuditLog.id > floor).all() == []


@pytest.mark.parametrize('stage', ['content', 'replay', 'gate', 'issuance', 'flush', 'intune', 'subject',
                                   'commit'])
def test_every_refusal_of_a_stored_renewal_is_audited(app, client, ra_profile, monkeypatch, stage):
    """#481: as WSTEP's Certificate binding, a renewal of a certificate stored here refused after
    the renewal checks (policy or names, transaction replayed with another key, policies unreadable,
    signing, flush, Intune notice, subject taken or any failure at commit) writes a failed entry."""
    from models.audit_log import AuditLog
    from services import protocol_approval
    from services.cert.unique_subject import SubjectTaken
    from services.scep.scep_service import SCEPService
    _pid, slug = ra_profile
    ra = _current_ra(app, ra_profile[0])
    identity = _client_identity(f'audit {stage} refused device')
    old = _issued(_post(client, slug, _pkcs_req(ra, identity)).data, identity)
    txn = None
    if stage == 'content':
        monkeypatch.setattr(SCEPService, '_content_refusal', lambda self, csr, renewal_of: 'Policy violation: no')
        reason = 'Policy violation: no'
    elif stage == 'replay':
        # Another device's transaction, so another key
        txn = secrets.token_hex(8)
        other = _client_identity('audit replay other device')
        assert _response_attributes(_post(client, slug, _pkcs_req(ra, other, txn=txn)).data)[
            PKI_STATUS_OID] == SUCCESS
        reason = 'transactionID already used with a different key'
    elif stage == 'gate':
        def unreadable(*args, **kwargs):
            raise protocol_approval.ApprovalGateUnavailable('policies unreadable')
        monkeypatch.setattr(protocol_approval, 'gate_protocol_issuance', unreadable)
        reason = 'policies unreadable'
    elif stage == 'issuance':
        def fail(self, *args, **kwargs):
            raise RuntimeError('signing failed')
        monkeypatch.setattr(SCEPService, '_auto_approve_request', fail)
        reason = 'signing failed'
    elif stage == 'flush':
        signed = SCEPService._auto_approve_request

        def then_flush_fails(self, *args, **kwargs):
            refid = signed(self, *args, **kwargs)

            def broken(session, *a, **k):
                raise RuntimeError('flush failed')
            monkeypatch.setattr(type(db.session), 'flush', broken)
            return refid
        monkeypatch.setattr(SCEPService, '_auto_approve_request', then_flush_fails)
        reason = 'flush failed'
    elif stage == 'intune':
        from tests.test_scep_intune_validation import _FakeIntuneClient
        built = SCEPService.__init__

        def with_intune(self, *args, **kwargs):
            built(self, *args, **kwargs)
            self.intune_client = _FakeIntuneClient(notify_ok=False)
        monkeypatch.setattr(SCEPService, '__init__', with_intune)
        reason = 'Intune success notification failed: notify failed'
    elif stage == 'subject':
        def taken(self):
            raise SubjectTaken('CN=x', 'ab12')
        monkeypatch.setattr(SCEPService, '_count_issuance', taken)
        reason = 'the subject CN=x is already carried by certificate serial ab12'
    else:
        def down(self):
            raise RuntimeError('database down')
        monkeypatch.setattr(SCEPService, '_count_issuance', down)
        reason = 'database down'
    from models import Certificate
    with app.app_context():
        floor = db.session.query(db.func.max(AuditLog.id)).scalar() or 0
        stored = Certificate.query.count()
    response = _post(client, slug, _pkcs_req(ra, (old, identity[1]), message_type=17, txn=txn))
    assert _response_attributes(response.data)[PKI_STATUS_OID] == FAILURE
    with app.app_context():
        # The entry's commit stores nothing of the refused renewal
        assert Certificate.query.count() == stored
        (row,) = AuditLog.query.filter(AuditLog.id > floor).all()
        assert (row.action, row.resource_type, row.success, row.username, row.details) == (
            'certificate.renewed', 'certificate', False, 'scep',
            f'SCEP renewal refused from 127.0.0.1: {reason} '
            f'(old serial {old.serial_number}, profile {slug}, encrypted to the RA)')
