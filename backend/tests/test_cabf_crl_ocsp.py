"""CRL and OCSP of a CA in CA/Browser Forum mode (#483): BR 4.9.7, 4.9.9, 7.2 and 7.3.

What such a CA publishes passes ``lint_crl --profile BR`` and ``lint_ocsp_response``; the
settings that would break BR 4.9.7, 4.9.9 or 7.2 are refused, at activation and afterwards, and
so are a suspension and a reason outside the table of BR 7.2.2.
"""
import base64
import json
import uuid
from datetime import timedelta

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509 import ocsp

from models import CA, Certificate, SystemConfig, db
from models.crl import CRLMetadata
from services.cabf import CabfRefused, PROBLEM_TYPE, lint
from utils.datetime_utils import utc_now

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates', 'drop_new_config_rows')

JSON = 'application/json'


def _problem(response):
    body = response.get_json()
    assert response.status_code == 400 and body['type'] == PROBLEM_TYPE, body
    return {v['code'] for v in body['details']['violations']}


def _update(app, ca_id, **columns):
    with app.app_context():
        row = db.session.get(CA, ca_id)
        for name, value in columns.items():
            setattr(row, name, value)
        db.session.commit()


def _publishing(app, ca_id, **columns):
    """*ca_id* publishing its CRL in http, with *columns* set."""
    with app.app_context():
        row = db.session.get(CA, ca_id)
        row.cdp_enabled = True
        row.set_cdp_urls(['http://pki.example.com/{ca_refid}.crl'])
        for name, value in columns.items():
            setattr(row, name, value)
        db.session.commit()


@pytest.fixture
def chain(app, create_ca, create_cert):
    """A root and a subordinate publishing CRLs, and three leaves of the subordinate, before the mode."""
    root = create_ca(cn=f'CABF CRL root {uuid.uuid4().hex[:6]}')
    sub = create_ca(cn=f'CABF CRL sub {uuid.uuid4().hex[:6]}', type='intermediate', parentCAId=root['id'])
    _publishing(app, root['id'])
    _publishing(app, sub['id'])
    leaves = [create_cert(cn=f'{n}-{uuid.uuid4().hex[:6]}.example.com', ca_id=sub['id'])['id'] for n in 'abc']
    return {'root': root['id'], 'sub': sub['id'], 'leaves': leaves}


@pytest.fixture
def ocsp_validity(app):
    """The global OCSP response validity, put back after the test."""
    with app.app_context():
        row = SystemConfig.query.filter_by(key='ocsp_response_validity_hours').first()
        before = row.value if row else None

    def set_hours(hours):
        with app.app_context():
            row = SystemConfig.query.filter_by(key='ocsp_response_validity_hours').first()
            if row is None:
                db.session.add(SystemConfig(key='ocsp_response_validity_hours', value=str(hours)))
            else:
                row.value = str(hours)
            db.session.commit()
    yield set_hours
    with app.app_context():
        row = SystemConfig.query.filter_by(key='ocsp_response_validity_hours').first()
        if before is None and row is not None:
            db.session.delete(row)
        elif row is not None:
            row.value = before
        db.session.commit()


def _revoke(app, cert_id, reason, **kwargs):
    from services.cert_service import CertificateService
    with app.app_context():
        CertificateService.revoke_certificate(cert_id, reason=reason, username='test', **kwargs)


def _serial(app, cert_id):
    with app.app_context():
        crt = db.session.get(Certificate, cert_id).crt
    return x509.load_pem_x509_certificate(base64.b64decode(crt)).serial_number


def _new_crl(app, ca_id):
    from services.crl_service import CRLService
    with app.app_context():
        return x509.load_der_x509_crl(CRLService.generate_crl(ca_id).crl_der)


def _lint_ocsp_response(der):
    """ERROR and FATAL findings of pkilint's ``lint_ocsp_response``."""
    from pkilint import loader, pkix
    from pkilint.pkix import extension, name, ocsp as pkilint_ocsp
    validator = pkilint_ocsp.create_pkix_ocsp_response_validator_container(
        [pkilint_ocsp.create_response_decoder(), pkix.create_attribute_decoder(name.ATTRIBUTE_TYPE_MAPPINGS),
         pkix.create_extension_decoder(extension.EXTENSION_MAPPINGS)], [])
    results = validator.validate(loader.RFC6960OCSPResponseDocumentLoader().load_der_document(der, 'ocsp').root)
    return [fd.finding.code for r in results for fd in r.finding_descriptions
            if fd.finding.severity.name in ('ERROR', 'FATAL')]


def _ocsp(app, ca_id, serial):
    from services.ocsp_service import OCSPService
    with app.app_context():
        der, _ = OCSPService().generate_response(db.session.get(CA, ca_id), serial)
    return der, ocsp.load_der_ocsp_response(der)


# ---- what the CA publishes ------------------------------------------------------------------

def test_the_crl_of_a_ca_in_the_mode_passes_the_br_linter(app, chain):
    """BR 7.2 and 7.2.2 on a row left out of bounds (a restore): 10 days, no delta pointer, no
    invalidityDate, the compromise date in revocationDate, a reason outside the table omitted."""
    compromised, superseded, other = chain['leaves']
    since = (utc_now() - timedelta(days=2)).replace(microsecond=0)
    _revoke(app, compromised, 'keyCompromise', invalidity_at=since)
    _revoke(app, superseded, 'superseded', invalidity_at=since)
    _revoke(app, other, 'cACompromise')  # before the mode
    _update(app, chain['sub'], cabf_mode=True, crl_validity_days=30, delta_crl_enabled=True)

    crl = _new_crl(app, chain['sub'])
    assert lint.lint_crl(crl.public_bytes(serialization.Encoding.DER))[0] == []
    assert crl.next_update_utc - crl.last_update_utc == timedelta(days=10)
    with pytest.raises(x509.ExtensionNotFound):
        crl.extensions.get_extension_for_class(x509.FreshestCRL)
    entries = {e.serial_number: e for e in crl}
    for entry in entries.values():
        with pytest.raises(x509.ExtensionNotFound):
            entry.extensions.get_extension_for_class(x509.InvalidityDate)
    assert entries[_serial(app, compromised)].revocation_date_utc.replace(tzinfo=None) == since
    assert entries[_serial(app, superseded)].revocation_date_utc.replace(tzinfo=None) > since
    with pytest.raises(x509.ExtensionNotFound):
        entries[_serial(app, other)].extensions.get_extension_for_class(x509.CRLReason)
    with app.app_context():
        assert CRLMetadata.query.filter_by(ca_id=chain['sub'], is_delta=True).count() == 0


def test_a_root_in_the_mode_publishes_a_ca_compromise_on_its_arl(app, auth_client, chain):
    """A root certifies CAs only: its CRL is an ARL (cACompromise allowed, aACompromise not)."""
    _update(app, chain['root'], cabf_mode=True)
    r = auth_client.post(f'/api/v2/cas/{chain["sub"]}/revoke', content_type=JSON,
                         data=json.dumps({'reason': 'aACompromise'}))
    assert 'cabf.revocation_reason' in _problem(r)
    r = auth_client.post(f'/api/v2/cas/{chain["sub"]}/revoke', content_type=JSON,
                         data=json.dumps({'reason': 'cACompromise'}))
    assert r.status_code == 200, r.get_json()
    with app.app_context():
        latest = CRLMetadata.query.filter_by(ca_id=chain['root'], is_delta=False).order_by(
            CRLMetadata.crl_number.desc()).first()
        crl = x509.load_der_x509_crl(latest.crl_der)
    assert lint.lint_crl(latest.crl_der, authority_only=True)[0] == []
    [entry] = list(crl)
    assert entry.extensions.get_extension_for_class(x509.CRLReason).value.reason == x509.ReasonFlags.ca_compromise


@pytest.mark.parametrize('body', [{}, {'reason': 'unspecified'}], ids=['no-reason', 'unspecified'])
def test_a_ca_revoked_by_a_ca_in_the_mode_carries_its_reason(app, auth_client, chain, ocsp_validity, body):
    """BR 7.2.2 (reasonCode of a CA certificate's entry), 7.3: the reason is required and OCSP answers it."""
    from services.ca_service import CAService
    ocsp_validity(24)
    _update(app, chain['root'], cabf_mode=True)
    r = auth_client.post(f'/api/v2/cas/{chain["sub"]}/revoke', content_type=JSON, data=json.dumps(body))
    assert 'cabf.revocation_reason_required' in _problem(r)
    with app.app_context(), pytest.raises(CabfRefused):
        CAService.revoke_ca(chain['sub'])
    with app.app_context():
        assert db.session.get(CA, chain['sub']).revoked is not True
        sub_serial = x509.load_pem_x509_certificate(
            base64.b64decode(db.session.get(CA, chain['sub']).crt)).serial_number
    r = auth_client.post(f'/api/v2/cas/{chain["sub"]}/revoke', content_type=JSON,
                         data=json.dumps({'reason': 'superseded'}))
    assert r.status_code == 200, r.get_json()
    der, response = _ocsp(app, chain['root'], sub_serial)
    assert response.certificate_status == ocsp.OCSPCertStatus.REVOKED
    assert response.revocation_reason == x509.ReasonFlags.superseded


def test_a_subscriber_revoked_without_reason_stays_allowed(app, chain):
    _update(app, chain['sub'], cabf_mode=True)
    _revoke(app, chain['leaves'][0], 'unspecified')
    with app.app_context():
        assert db.session.get(Certificate, chain['leaves'][0]).revoked is True


def test_a_ca_compromise_puts_its_date_in_the_revocation_date_of_the_arl(app, auth_client, chain):
    """BR 7.2.2 (note on revocationDate): a known compromise date backdates the entry, for a CA key too."""
    _update(app, chain['root'], cabf_mode=True)
    since = (utc_now() - timedelta(days=2)).replace(microsecond=0)
    r = auth_client.post(f'/api/v2/cas/{chain["sub"]}/revoke', content_type=JSON,
                         data=json.dumps({'reason': 'cACompromise', 'invalidity_date': since.isoformat() + 'Z'}))
    assert r.status_code == 200, r.get_json()
    crl = _new_crl(app, chain['root'])
    [entry] = list(crl)
    assert entry.revocation_date_utc.replace(tzinfo=None) == since
    with pytest.raises(x509.ExtensionNotFound):
        entry.extensions.get_extension_for_class(x509.InvalidityDate)


def test_the_ocsp_response_of_a_ca_in_the_mode_passes_the_linter(app, chain, ocsp_validity):
    """R5 (BR 4.9.9): 8 hours at least even when the setting was left at 4; the answer says what
    the CRL says (compromise date, no reason outside the table)."""
    compromised, other, _ = chain['leaves']
    since = (utc_now() - timedelta(days=2)).replace(microsecond=0)
    _revoke(app, compromised, 'keyCompromise', invalidity_at=since)
    _revoke(app, other, 'cACompromise')
    ocsp_validity(4)
    _update(app, chain['sub'], cabf_mode=True)

    der, response = _ocsp(app, chain['sub'], _serial(app, compromised))
    assert _lint_ocsp_response(der) == []
    assert response.next_update_utc - response.this_update_utc >= timedelta(hours=8)
    assert response.revocation_time_utc.replace(tzinfo=None) == since
    assert response.revocation_reason == x509.ReasonFlags.key_compromise
    der, response = _ocsp(app, chain['sub'], _serial(app, other))
    assert _lint_ocsp_response(der) == []
    assert response.certificate_status == ocsp.OCSPCertStatus.REVOKED and response.revocation_reason is None


def _held_in_the_mode(app, chain):
    """A leaf on hold under the subordinate put in the mode afterwards, as a restore leaves it."""
    leaf = chain['leaves'][0]
    _revoke(app, leaf, 'certificateHold')
    _update(app, chain['sub'], cabf_mode=True)
    return leaf


def test_ocsp_never_answers_a_suspension_for_a_ca_in_the_mode(app, chain, ocsp_validity):
    """BR 4.9.13, 7.3: no response says a certificate is suspended; the held one stays revoked."""
    ocsp_validity(24)
    leaf = _held_in_the_mode(app, chain)
    der, response = _ocsp(app, chain['sub'], _serial(app, leaf))
    assert response.certificate_status == ocsp.OCSPCertStatus.REVOKED
    assert response.revocation_reason is None
    assert _lint_ocsp_response(der) == []
    with app.app_context(), pytest.raises(CabfRefused):
        from services.crl_service import CRLService
        CRLService.generate_crl(chain['sub'])


def test_a_crl_the_mode_refuses_for_a_suspension_is_in_the_work_queue(app, auth_client, chain):
    leaf = _held_in_the_mode(app, chain)
    r = auth_client.get('/api/v2/dashboard/queue?limit=200')
    assert r.status_code == 200, r.get_json()
    data = r.get_json()['data']
    assert [i['tier'] for i in data['items'] if i['kind'] == 'crl_refused' and i['id'] == chain['sub']] == \
        ['critical'], data
    _revoke(app, leaf, 'keyCompromise')  # the hold becomes final: the CRL can be signed again
    data = auth_client.get('/api/v2/dashboard/queue?limit=200').get_json()['data']
    assert not [i for i in data['items'] if i['kind'] == 'crl_refused' and i['id'] == chain['sub']]


def _refused_in_queue(auth_client, ca_id):
    data = auth_client.get('/api/v2/dashboard/queue?limit=200').get_json()['data']
    return [i for i in data['items'] if i['kind'] == 'crl_refused' and i['id'] == ca_id]


@pytest.mark.parametrize('unlisted_by', ['no_rev_avail', 'final_record'])
def test_a_hold_the_crl_does_not_list_is_not_in_the_work_queue(app, auth_client, chain, unlisted_by):
    """The queue reads the entries the CRL carries: the gate signs it, nothing is refused."""
    from models.revoked_serial import RevokedSerial
    leaf = _held_in_the_mode(app, chain)
    with app.app_context():
        row = db.session.get(Certificate, leaf)
        if unlisted_by == 'no_rev_avail':
            row.no_rev_avail = True  # RFC 9608: never on a CRL
        else:
            db.session.add(RevokedSerial(caref=row.caref, serial_number=row.serial_number, revoked_at=utc_now(),
                                         revoke_reason='keyCompromise', valid_to=row.valid_to,
                                         certificate_id=row.id))
        db.session.commit()
    _new_crl(app, chain['sub'])
    assert not _refused_in_queue(auth_client, chain['sub'])


def test_a_lift_in_progress_without_record_is_in_the_work_queue(app, auth_client, chain):
    """A row staged removeFromCRL is still its hold on a full CRL (RFC 5280 5.3.1): refused, and queued."""
    from models.revoked_serial import RevokedSerial
    leaf = _held_in_the_mode(app, chain)
    with app.app_context():
        row = db.session.get(Certificate, leaf)
        row.revoke_reason = 'removeFromCRL'
        RevokedSerial.query.filter_by(caref=row.caref, serial_number=row.serial_number).delete()
        db.session.commit()
    with app.app_context(), pytest.raises(CabfRefused):
        from services.crl_service import CRLService
        CRLService.generate_crl(chain['sub'])
    assert [i['tier'] for i in _refused_in_queue(auth_client, chain['sub'])] == ['critical']


def test_a_hold_under_a_record_of_the_same_key_is_in_the_work_queue(app, auth_client, chain):
    """A second record of the subordinate's key (a cross-certificate) lists its holds on the same CRL."""
    with app.app_context():
        sub = db.session.get(CA, chain['sub'])
        twin = CA(refid=str(uuid.uuid4()), descr=f'{sub.descr} twin', crt=sub.crt, subject=sub.subject,
                  issuer=sub.issuer, serial_number=sub.serial_number, caref=sub.caref, valid_from=sub.valid_from,
                  valid_to=sub.valid_to, imported_from='manual')
        db.session.add(twin)
        db.session.add(Certificate(refid=str(uuid.uuid4()), descr='held under the twin', caref=twin.refid,
                                   serial_number=format(x509.random_serial_number(), 'X'), revoked=True,
                                   revoke_reason='certificateHold', revoked_at=utc_now(),
                                   valid_to=utc_now() + timedelta(days=30)))
        sub.cabf_mode = True
        db.session.commit()
    with app.app_context(), pytest.raises(CabfRefused):
        from services.crl_service import CRLService
        CRLService.generate_crl(chain['sub'])
    assert [i['tier'] for i in _refused_in_queue(auth_client, chain['sub'])] == ['critical']


# ---- R4: revocation -------------------------------------------------------------------------

@pytest.mark.parametrize('reason,code', [('certificateHold', 'cabf.certificate_hold'),
                                         ('cACompromise', 'cabf.revocation_reason')])
def test_a_reason_the_mode_refuses_revokes_nothing(app, auth_client, chain, reason, code):
    leaf = chain['leaves'][0]
    _update(app, chain['sub'], cabf_mode=True)
    r = auth_client.post(f'/api/v2/certificates/{leaf}/revoke', content_type=JSON,
                         data=json.dumps({'reason': reason}))
    assert code in _problem(r)
    with pytest.raises(CabfRefused):
        _revoke(app, leaf, reason)
    with app.app_context():
        assert db.session.get(Certificate, leaf).revoked is not True
    r = auth_client.post(f'/api/v2/certificates/{leaf}/revoke', content_type=JSON,
                         data=json.dumps({'reason': 'keyCompromise'}))
    assert r.status_code == 200, r.get_json()


@pytest.mark.parametrize('code', [6, 9], ids=['certificateHold', 'privilegeWithdrawn'])
def test_acme_answers_bad_revocation_reason_for_a_suspension(app, client, chain, code):
    """RFC 8555 §7.6 with BR 7.2.2: the reason is refused, the certificate stays valid; privilegeWithdrawn
    is the CA's reason, not offered to the subscriber."""
    from tests.test_acme_security_paths import _build_jws, _int_to_b64, _nonce, _post_jws
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, 'cabf-revoke.example.com')])
    now = utc_now()
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(days=1))
            .not_valid_after(now + timedelta(days=30)).sign(key, hashes.SHA256()))
    with app.app_context():
        row = Certificate(refid=uuid.uuid4().hex[:13], descr='cabf-revoke.example.com',
                          caref=db.session.get(CA, chain['sub']).refid,
                          serial_number=format(cert.serial_number, 'X'),
                          crt=base64.b64encode(cert.public_bytes(serialization.Encoding.PEM)).decode())
        db.session.add(row)
        db.session.commit()
        cert_id = row.id
    _update(app, chain['sub'], cabf_mode=True)
    pub = key.public_key().public_numbers()
    jwk = {'kty': 'RSA', 'n': _int_to_b64(pub.n), 'e': _int_to_b64(pub.e)}
    path = '/acme/revoke-cert'
    der = base64.urlsafe_b64encode(cert.public_bytes(serialization.Encoding.DER)).rstrip(b'=').decode()
    r = _post_jws(client, path, _build_jws(f'http://localhost{path}', {'certificate': der, 'reason': code},
                                           key, jwk=jwk, nonce=_nonce(client)))
    assert r.status_code == 400 and 'badRevocationReason' in r.get_json()['type'], r.get_json()
    with app.app_context():
        assert db.session.get(Certificate, cert_id).revoked is not True


# ---- R1, R2, R3: CRL settings ---------------------------------------------------------------

def test_crl_settings_beyond_the_br_are_refused(app, auth_client, chain):
    _update(app, chain['sub'], cabf_mode=True)
    url = f'/api/v2/crl/{chain["sub"]}/config'
    assert 'cabf.crl_validity' in _problem(
        auth_client.post(url, content_type=JSON, data=json.dumps({'validity_days': 30})))
    assert 'cabf.crl_publish_interval' in _problem(
        auth_client.post(url, content_type=JSON, data=json.dumps({'publish_interval_hours': 120})))
    r = auth_client.post(url, content_type=JSON, data=json.dumps({'validity_days': 10,
                                                                  'publish_interval_hours': 72}))
    assert r.status_code == 200, r.get_json()
    with app.app_context():
        assert db.session.get(CA, chain['sub']).crl_validity_days == 10
    # A root certifies CAs only: 12 months
    _update(app, chain['root'], cabf_mode=True)
    url = f'/api/v2/crl/{chain["root"]}/config'
    assert auth_client.post(url, content_type=JSON, data=json.dumps({'validity_days': 365})).status_code == 200
    assert 'cabf.crl_validity' in _problem(
        auth_client.post(url, content_type=JSON, data=json.dumps({'validity_days': 366})))


def test_a_crl_cadence_keeps_a_margin_under_four_days(app, auth_client, chain):
    """BR 4.9.7 (4 days): 94 hours at most, the hourly scheduler pass adding one hour at most."""
    _update(app, chain['sub'], cabf_mode=True)
    url = f'/api/v2/crl/{chain["sub"]}/config'
    assert 'cabf.crl_publish_interval' in _problem(
        auth_client.post(url, content_type=JSON, data=json.dumps({'publish_interval_hours': 95})))
    assert auth_client.post(url, content_type=JSON,
                            data=json.dumps({'publish_interval_hours': 94})).status_code == 200


def test_a_root_cadence_beyond_94_hours_is_refused_not_capped(app, auth_client, chain):
    """BR 4.9.7 for an ARL as for a CRL: the setting is refused, never kept and silently capped."""
    from services.cabf import revocation
    _update(app, chain['root'], cabf_mode=True)
    with app.app_context():
        assert revocation.authority_only(db.session.get(CA, chain['root']))
    url = f'/api/v2/crl/{chain["root"]}/config'
    assert 'cabf.crl_publish_interval' in _problem(
        auth_client.post(url, content_type=JSON, data=json.dumps({'publish_interval_hours': 95})))
    assert auth_client.post(url, content_type=JSON,
                            data=json.dumps({'publish_interval_hours': 94})).status_code == 200


def test_a_delta_crl_is_refused_in_the_mode(app, auth_client, chain):
    from services.crl_service import CRLService
    _update(app, chain['sub'], cabf_mode=True)
    assert 'cabf.delta_crl' in _problem(auth_client.post(
        f'/api/v2/crl/{chain["sub"]}/delta-config', content_type=JSON, data=json.dumps({'enabled': True})))
    _update(app, chain['sub'], delta_crl_enabled=True)
    _new_crl(app, chain['sub'])
    assert 'cabf.delta_crl' in _problem(auth_client.post(f'/api/v2/crl/{chain["sub"]}/delta/regenerate'))
    with app.app_context(), pytest.raises(CabfRefused):
        CRLService.generate_delta_crl(chain['sub'])


def test_the_scheduler_publishes_a_subordinate_in_the_mode_every_three_days(app, chain):
    """R1 (BR 4.9.7): a new CRL every 4 days at least, without a cadence set."""
    from services.crl_scheduler_task import CRLSchedulerTask
    _new_crl(app, chain['sub'])
    with app.app_context():
        latest = CRLMetadata.query.filter_by(ca_id=chain['sub'], is_delta=False).order_by(
            CRLMetadata.crl_number.desc()).first()
        latest.this_update = utc_now() - timedelta(hours=73)
        db.session.commit()
        assert CRLSchedulerTask.should_regenerate_crl(chain['sub'])[0] is False
    _update(app, chain['sub'], cabf_mode=True)
    with app.app_context():
        assert CRLSchedulerTask.should_regenerate_crl(chain['sub'])[0] is True


def test_a_root_with_live_subscriber_certificates_publishes_a_crl_of_ten_days(app, auth_client, chain,
                                                                              create_cert):
    """BR 7.2: an ARL covers CA certificates only; a root still holding a valid subscriber
    certificate (issued before the mode) publishes a CRL of 10 days, and its preflight says why."""
    leaf = create_cert(cn=f'root-leaf-{uuid.uuid4().hex[:6]}.example.com', ca_id=chain['root'])['id']
    found = _findings(auth_client, chain['root'])
    assert found.get('cabf.root_subscriber_certificates') == 'warning', found
    r = auth_client.get(f'/api/v2/cas/{chain["root"]}/cabf-preflight')
    [warning] = [f for f in r.get_json()['data']['findings'] if f['code'] == 'cabf.root_subscriber_certificates']
    assert warning['message'].startswith('1 ')
    _update(app, chain['root'], cabf_mode=True)
    url = f'/api/v2/crl/{chain["root"]}/config'
    assert 'cabf.crl_validity' in _problem(
        auth_client.post(url, content_type=JSON, data=json.dumps({'validity_days': 365})))
    crl = _new_crl(app, chain['root'])
    assert crl.next_update_utc - crl.last_update_utc <= timedelta(days=10)
    _revoke(app, leaf, 'keyCompromise')
    assert auth_client.post(url, content_type=JSON, data=json.dumps({'validity_days': 365})).status_code == 200
    assert 'cabf.root_subscriber_certificates' not in _findings(auth_client, chain['root'])


def test_a_live_subscriber_under_a_record_of_the_root_key_counts(app, chain, create_cert):
    """BR 7.2: a second record of the root's key (a cross-certificate) issues under the same CRL."""
    from services.cabf import revocation
    leaf = create_cert(cn=f'twin-leaf-{uuid.uuid4().hex[:6]}.example.com', ca_id=chain['root'])['id']
    with app.app_context():
        root = db.session.get(CA, chain['root'])
        twin = CA(refid=str(uuid.uuid4()), descr=f'{root.descr} twin', crt=root.crt, subject=root.subject,
                  issuer=root.issuer, serial_number=root.serial_number, valid_from=root.valid_from,
                  valid_to=root.valid_to, imported_from='manual')
        db.session.add(twin)
        db.session.get(Certificate, leaf).caref = twin.refid
        root.cabf_mode = True
        db.session.commit()
        assert revocation.live_subscriber_certificates(root) == 1
        assert revocation.max_validity_days(root) == revocation.MAX_CRL_VALIDITY_DAYS


@pytest.mark.parametrize('own,expected', [(None, 72), (200, 94), (24, 24)])
def test_a_root_in_the_mode_publishes_every_94_hours_at_most(app, chain, own, expected):
    """BR 4.9.7: the cadence is capped in the mode, an ARL of a root as a CRL."""
    from services.cabf import revocation
    _update(app, chain['root'], cabf_mode=True, crl_publish_interval_hours=own)
    with app.app_context():
        root = db.session.get(CA, chain['root'])
        assert revocation.authority_only(root)
        assert revocation.publish_interval_hours(root) == expected


def test_a_ca_compromise_keeps_its_reason_on_a_crl_of_ten_days(app, auth_client, chain, create_cert):
    """BR 7.2.2: the entry of a CA certificate says cACompromise, on the root's ARL as on its CRL;
    a root still covering a subscriber certificate takes it for the CA certificate too."""
    from services.cabf import revocation
    create_cert(cn=f'later-leaf-{uuid.uuid4().hex[:6]}.example.com', ca_id=chain['root'])
    _update(app, chain['root'], cabf_mode=True)
    with app.app_context():
        assert not revocation.authority_only(db.session.get(CA, chain['root']))
    r = auth_client.post(f'/api/v2/cas/{chain["sub"]}/revoke', content_type=JSON,
                         data=json.dumps({'reason': 'cACompromise'}))
    assert r.status_code == 200, r.get_json()
    crl = _new_crl(app, chain['root'])
    assert crl.next_update_utc - crl.last_update_utc <= timedelta(days=10)
    [entry] = list(crl)
    assert entry.extensions.get_extension_for_class(x509.CRLReason).value.reason == x509.ReasonFlags.ca_compromise


# ---- R5: OCSP setting -----------------------------------------------------------------------

def test_an_ocsp_validity_below_eight_hours_is_refused_in_the_mode(app, auth_client, chain, ocsp_validity):
    _update(app, chain['sub'], cabf_mode=True)
    r = auth_client.patch('/api/v2/settings/general', content_type=JSON,
                          data=json.dumps({'ocsp_response_validity_hours': 4}))
    assert 'cabf.ocsp_validity' in _problem(r)
    r = auth_client.patch('/api/v2/settings/general', content_type=JSON,
                          data=json.dumps({'ocsp_response_validity_hours': 8}))
    assert r.status_code == 200, r.get_json()


# ---- activation -----------------------------------------------------------------------------

def _findings(auth_client, ca_id):
    r = auth_client.get(f'/api/v2/cas/{ca_id}/cabf-preflight')
    assert r.status_code == 200, r.get_json()
    return {f['code']: f['severity'] for f in r.get_json()['data']['findings']}


def test_an_ocsp_validity_of_four_hours_refuses_the_activation(app, auth_client, chain, ocsp_validity):
    ocsp_validity(4)
    r = auth_client.patch(f'/api/v2/cas/{chain["root"]}', content_type=JSON, data=json.dumps({'cabfMode': True}))
    assert r.status_code == 409, r.get_json()
    assert 'cabf.ocsp_validity' in {f['code'] for f in r.get_json()['details']['findings']}
    with app.app_context():
        assert db.session.get(CA, chain['root']).cabf_mode is False


def test_the_crl_settings_and_a_suspension_block_the_activation(app, auth_client, chain):
    assert not {'cabf.crl_validity', 'cabf.delta_crl', 'cabf.certificate_hold',
                'cabf.crl_publish_interval'} & set(_findings(auth_client, chain['sub']))
    _update(app, chain['sub'], crl_validity_days=30, delta_crl_enabled=True, crl_publish_interval_hours=120)
    _revoke(app, chain['leaves'][0], 'certificateHold')
    found = _findings(auth_client, chain['sub'])
    for code in ('cabf.crl_validity', 'cabf.delta_crl', 'cabf.certificate_hold', 'cabf.crl_publish_interval'):
        assert found.get(code) == 'blocker', found
    # A root's CRL may last 12 months; automatic regeneration off is a warning
    _update(app, chain['root'], crl_validity_days=30, cdp_enabled=False)
    found = _findings(auth_client, chain['root'])
    assert 'cabf.crl_validity' not in found and found.get('cabf.crl_not_published') == 'blocker'


def test_crl_publication_is_required_to_turn_the_mode_on_and_stays_on(app, auth_client, chain):
    """BR 4.9.7: the CA publishes a CRL; automatic regeneration is not switched off in the mode."""
    _update(app, chain['sub'], cdp_enabled=False)
    r = auth_client.patch(f'/api/v2/cas/{chain["sub"]}', content_type=JSON, data=json.dumps({'cabfMode': True}))
    assert r.status_code == 409, r.get_json()
    [message] = [f['message'] for f in r.get_json()['details']['findings'] if f['code'] == 'cabf.crl_not_published']
    assert 'every 4 days' in message and '12 months' not in message  # a root's ARL too (BR 4.9.7)
    _update(app, chain['sub'], cdp_enabled=True)
    assert 'cabf.crl_not_published' not in _findings(auth_client, chain['sub'])
    _update(app, chain['sub'], cabf_mode=True)
    r = auth_client.patch(f'/api/v2/cas/{chain["sub"]}', content_type=JSON, data=json.dumps({'cdp_enabled': False}))
    assert r.status_code == 409 and '4.9.7' in r.get_json()['message'], r.get_json()
    r = auth_client.post(f'/api/v2/crl/{chain["sub"]}/auto-regen', content_type=JSON,
                         data=json.dumps({'enabled': False}))
    assert r.status_code == 409 and '4.9.7' in r.get_json()['message'], r.get_json()
    with app.app_context():
        assert db.session.get(CA, chain['sub']).cdp_enabled is True
    r = auth_client.patch(f'/api/v2/cas/{chain["sub"]}', content_type=JSON,
                          data=json.dumps({'cabfMode': False, 'cdp_enabled': False}))
    assert r.status_code == 200, r.get_json()
    with app.app_context():
        row = db.session.get(CA, chain['sub'])
        assert (row.cabf_mode, row.cdp_enabled) == (False, False)


def _cross_of_root(app, root_id, certified_id, recorded):
    """A revoked cross-certificate the root signed for *certified_id* (cACompromise), with the root's
    record of it or, as a restore without records leaves it, the flag of its row alone."""
    from models.ca_cross_certificate import CACrossCertificate
    from models.revoked_serial import RevokedSerial
    from tests.fixtures.cross_pki import make_cert, new_key
    cert = make_cert(f'cross {uuid.uuid4().hex[:6]}', new_key(), 'some root', new_key())
    with app.app_context():
        root = db.session.get(CA, root_id)
        crt = base64.b64encode(cert.public_bytes(serialization.Encoding.PEM)).decode()
        db.session.add(CACrossCertificate(
            ca_id=certified_id, crt=crt, fingerprint_sha256=cert.fingerprint(hashes.SHA256()).hex(),
            subject=cert.subject.rfc4514_string(), issuer=root.subject, issuer_caref=root.refid,
            serial_number=str(cert.serial_number), valid_from=utc_now() - timedelta(days=1),
            valid_to=utc_now() + timedelta(days=300), revoked=True, revoked_at=utc_now(),
            revoke_reason='cACompromise'))
        if recorded:
            db.session.add(RevokedSerial(caref=root.refid, serial_number=str(cert.serial_number),
                                         revoked_at=utc_now(), revoke_reason='cACompromise',
                                         valid_to=utc_now() + timedelta(days=300)))
        db.session.commit()
    return cert.serial_number


def _deleted_sub_of_root(app, auth_client, create_ca, root_id):
    """A subordinate of the root revoked for cACompromise before the mode, then deleted: its record stays."""
    from services.ca_service import CAService
    gone = create_ca(cn=f'CABF gone sub {uuid.uuid4().hex[:6]}', type='intermediate', parentCAId=root_id)
    with app.app_context():
        serial = x509.load_pem_x509_certificate(base64.b64decode(db.session.get(CA, gone['id']).crt)).serial_number
    r = auth_client.post(f'/api/v2/cas/{gone["id"]}/revoke', content_type=JSON,
                         data=json.dumps({'reason': 'cACompromise'}))
    assert r.status_code == 200, r.get_json()
    with app.app_context():
        assert CAService.delete_ca(gone['id'])
    return serial


def test_a_crl_of_ten_days_keeps_ca_compromise_of_crosses_and_deleted_cas(app, auth_client, chain, create_ca,
                                                                          create_cert):
    """BR 7.2.2: a CA certificate's entry carries its reason, a cross-certificate or a deleted
    subordinate's as a stored subordinate's, on the root's CRL of 10 days."""
    gone = _deleted_sub_of_root(app, auth_client, create_ca, chain['root'])
    cross = _cross_of_root(app, chain['root'], chain['sub'], recorded=True)
    create_cert(cn=f'live-leaf-{uuid.uuid4().hex[:6]}.example.com', ca_id=chain['root'])
    _update(app, chain['root'], cabf_mode=True)
    crl = _new_crl(app, chain['root'])
    assert crl.next_update_utc - crl.last_update_utc <= timedelta(days=10)
    entries = {e.serial_number: e for e in crl}
    for serial in (gone, cross):
        assert entries[serial].extensions.get_extension_for_class(x509.CRLReason).value.reason == \
            x509.ReasonFlags.ca_compromise


def test_ocsp_answers_ca_compromise_of_crosses_and_deleted_cas(app, auth_client, chain, create_ca, create_cert,
                                                              ocsp_validity):
    """BR 7.3 with 7.2.2: OCSP answers what the CRL lists, from the cross row alone too."""
    ocsp_validity(24)
    gone = _deleted_sub_of_root(app, auth_client, create_ca, chain['root'])
    cross = _cross_of_root(app, chain['root'], chain['sub'], recorded=False)
    create_cert(cn=f'live-leaf-{uuid.uuid4().hex[:6]}.example.com', ca_id=chain['root'])
    _update(app, chain['root'], cabf_mode=True)
    for serial in (gone, cross):
        _, response = _ocsp(app, chain['root'], serial)
        assert response.certificate_status == ocsp.OCSPCertStatus.REVOKED
        assert response.revocation_reason == x509.ReasonFlags.ca_compromise, serial


def test_a_deleted_subscriber_revoked_for_ca_compromise_stays_without_reason(app, chain, create_cert):
    """The record of a subscriber certificate (it names its key) never reads as a CA's."""
    from services.cert_service import CertificateService
    leaf = create_cert(cn=f'old-leaf-{uuid.uuid4().hex[:6]}.example.com', ca_id=chain['root'])['id']
    serial = _serial(app, leaf)
    _revoke(app, leaf, 'cACompromise')  # before the mode
    with app.app_context():
        CertificateService.delete_certificate(leaf, username='test')
    create_cert(cn=f'live-leaf-{uuid.uuid4().hex[:6]}.example.com', ca_id=chain['root'])
    _update(app, chain['root'], cabf_mode=True)
    entries = {e.serial_number: e for e in _new_crl(app, chain['root'])}
    with pytest.raises(x509.ExtensionNotFound):
        entries[serial].extensions.get_extension_for_class(x509.CRLReason)


def test_the_ca_certificate_serials_are_read_once_per_crl_and_per_ocsp_response(
        app, auth_client, chain, create_ca, create_cert, ocsp_validity, monkeypatch):
    from asn1crypto import ocsp as asn1_ocsp
    from services.cabf import revocation
    from services.ocsp_service import OCSPService
    from tests.test_ocsp_service import _build_asn1_request, _cert_id
    ocsp_validity(24)
    gone = _deleted_sub_of_root(app, auth_client, create_ca, chain['root'])
    cross = _cross_of_root(app, chain['root'], chain['sub'], recorded=True)
    _update(app, chain['root'], cabf_mode=True)
    real, calls = revocation.ca_certificate_serials, []
    monkeypatch.setattr(revocation, 'ca_certificate_serials', lambda ca: calls.append(ca.id) or real(ca))
    assert {gone, cross} <= {e.serial_number for e in _new_crl(app, chain['root'])}
    assert len(calls) == 1
    calls.clear()
    with app.app_context():
        ca = db.session.get(CA, chain['root'])
        ca_cert = x509.load_pem_x509_certificate(base64.b64decode(ca.crt))
        base = _cert_id(ca_cert, ca_cert, hashes.SHA1())
        ids = [asn1_ocsp.CertId({'hash_algorithm': base['hash_algorithm'], 'issuer_name_hash': base['issuer_name_hash'],
                                 'issuer_key_hash': base['issuer_key_hash'], 'serial_number': s}) for s in (gone, cross)]
        parsed = OCSPService().parse_request_details(_build_asn1_request(ids))
        _, statuses = OCSPService().generate_multi_response(ca=ca, request_items=parsed.requests)
    assert list(statuses) == ['revoked', 'revoked']
    assert len(calls) == 1


def _ca_serial(app, ca_id):
    with app.app_context():
        return x509.load_pem_x509_certificate(base64.b64decode(db.session.get(CA, ca_id).crt)).serial_number


def test_a_ca_certificate_revoked_without_a_reason_blocks_the_mode_until_it_has_one(app, auth_client, chain):
    """BR 7.2.2 reasonCode, 7.3 revocationReason: a CA certificate's entry carries its reason; one revoked
    before the mode without a reason its CRL would publish is given one first."""
    from services.ca_service import CAService
    with app.app_context():
        CAService.revoke_ca(chain['sub'], reason='unspecified', username='test')
    assert _findings(auth_client, chain['root']).get('cabf.ca_revocation_reason_missing') == 'blocker'
    url = f'/api/v2/cas/{chain["sub"]}/revoke'
    assert auth_client.post(url, content_type=JSON, data=json.dumps({})).status_code == 409
    assert 'cabf.revocation_reason_required' in _problem(
        auth_client.post(url, content_type=JSON, data=json.dumps({'reason': 'unspecified'})))
    r = auth_client.post(url, content_type=JSON, data=json.dumps({'reason': 'cessationOfOperation'}))
    assert r.status_code == 200, r.get_json()
    assert 'cabf.ca_revocation_reason_missing' not in _findings(auth_client, chain['root'])
    # A reason its CRL publishes stays: the revocation is not restated
    assert auth_client.post(url, content_type=JSON, data=json.dumps({'reason': 'superseded'})).status_code == 409
    _update(app, chain['root'], cabf_mode=True)
    (entry,) = [e for e in _new_crl(app, chain['root']) if e.serial_number == _ca_serial(app, chain['sub'])]
    assert entry.extensions.get_extension_for_class(x509.CRLReason).value.reason == \
        x509.ReasonFlags.cessation_of_operation
    _der, response = _ocsp(app, chain['root'], _ca_serial(app, chain['sub']))
    assert response.revocation_reason == x509.ReasonFlags.cessation_of_operation


def _signed_outside(app, ca_id, *, days, hold_serial=None, number=999):
    """A CRL of *ca_id* signed with its key outside UCM (the key of an offline CA)."""
    from cryptography.hazmat.primitives.serialization import load_pem_private_key
    from security.encryption import decrypt_private_key
    with app.app_context():
        row = db.session.get(CA, ca_id)
        cert = x509.load_pem_x509_certificate(base64.b64decode(row.crt))
        key = load_pem_private_key(base64.b64decode(decrypt_private_key(row.prv)), None)
    now = utc_now()
    builder = (x509.CertificateRevocationListBuilder().issuer_name(cert.subject)
               .last_update(now).next_update(now + timedelta(days=days))
               .add_extension(x509.CRLNumber(number), critical=False)
               .add_extension(x509.AuthorityKeyIdentifier.from_issuer_subject_key_identifier(
                   cert.extensions.get_extension_for_class(x509.SubjectKeyIdentifier).value), critical=False))
    if hold_serial is not None:
        builder = builder.add_revoked_certificate(
            x509.RevokedCertificateBuilder().serial_number(hold_serial).revocation_date(now)
            .add_extension(x509.CRLReason(x509.ReasonFlags.certificate_hold), critical=False).build())
    return builder.sign(key, hashes.SHA256()).public_bytes(serialization.Encoding.PEM).decode()


def test_a_crl_signed_outside_ucm_for_an_offline_ca_in_the_mode_is_checked(app, auth_client, chain):
    """BR 4.9.13, 7.2: an uploaded CRL is refused as the gate refuses one it would sign."""
    _update(app, chain['sub'], cabf_mode=True)
    refused = _signed_outside(app, chain['sub'], days=30, hold_serial=_serial(app, chain['leaves'][0]))
    conform = _signed_outside(app, chain['sub'], days=7, number=1000)
    _update(app, chain['sub'], offline=True, offline_mode='password_protected')
    url = f'/api/v2/cas/{chain["sub"]}/crl'
    codes = _problem(auth_client.post(url, content_type=JSON, data=json.dumps({'pem_content': refused})))
    assert 'cabf.certificate_hold' in codes, codes
    with app.app_context():
        assert not CRLMetadata.query.filter_by(ca_id=chain['sub'], is_external=True).count()
    r = auth_client.post(url, content_type=JSON, data=json.dumps({'pem_content': conform}))
    assert r.status_code == 200, r.get_json()


def _due_in_queue(auth_client, ca_id, kind='crl_due'):
    data = auth_client.get('/api/v2/dashboard/queue?limit=200').get_json()['data']
    return [i['tier'] for i in data['items'] if i['kind'] == kind and i['id'] == ca_id]


def test_an_offline_ca_in_the_mode_past_its_crl_cadence_is_in_the_work_queue(app, auth_client, chain):
    """BR 4.9.7: a new CRL every 4 days stays due while the CA is offline, which the scheduler skips."""
    _new_crl(app, chain['sub'])
    _update(app, chain['sub'], cabf_mode=True, offline=True, offline_mode='password_protected')
    with app.app_context():
        latest = CRLMetadata.query.filter_by(ca_id=chain['sub']).order_by(CRLMetadata.crl_number.desc()).first()
        latest.this_update = utc_now() - timedelta(hours=95)
        db.session.commit()
    assert _due_in_queue(auth_client, chain['sub']) == ['critical']
    _update(app, chain['sub'], cabf_mode=False)
    assert _due_in_queue(auth_client, chain['sub']) == []


def test_a_revocation_its_crl_missed_is_regenerated_by_the_scheduler_and_queued(app, auth_client, chain,
                                                                                  monkeypatch):
    """BR 4.9.7: a new CRL within 24 hours of a revocation, even when the one at revocation failed."""
    from services.crl_scheduler_task import CRLSchedulerTask
    from services.crl_service import CRLService
    _update(app, chain['sub'], cabf_mode=True)
    _new_crl(app, chain['sub'])
    real = CRLService.generate_crl

    def failing(*args, **kwargs):
        raise RuntimeError('HSM unavailable')
    monkeypatch.setattr(CRLService, 'generate_crl', staticmethod(failing))
    _revoke(app, chain['leaves'][0], 'keyCompromise')
    monkeypatch.setattr(CRLService, 'generate_crl', staticmethod(real))
    with app.app_context():
        assert CRLSchedulerTask.should_regenerate_crl(chain['sub'])[0] is True
    assert _due_in_queue(auth_client, chain['sub'], 'revocation_unpublished') == ['critical']
    with app.app_context():
        CRLSchedulerTask.execute()
        assert CRLSchedulerTask.should_regenerate_crl(chain['sub'])[0] is False
    assert _serial(app, chain['leaves'][0]) in {e.serial_number for e in _latest_crl(app, chain['sub'])}
    assert _due_in_queue(auth_client, chain['sub'], 'revocation_unpublished') == []


def _latest_crl(app, ca_id):
    with app.app_context():
        row = CRLMetadata.query.filter_by(ca_id=ca_id, is_delta=False).order_by(CRLMetadata.crl_number.desc()).first()
        return x509.load_der_x509_crl(row.crl_der)


def _commit_elsewhere(app, sql, ca_id):
    """*sql* committed on a connection of its own, as a concurrent request would."""
    from sqlalchemy import text
    with db.engine.connect() as conn:
        conn.execute(text(sql), {'id': ca_id})
        conn.commit()


def test_a_switch_off_racing_the_activation_sees_the_mode(app, auth_client, chain, monkeypatch):
    """The switch-off judges the mode as the activation committed it."""
    from services.cabf import revocation
    real, calls = revocation.cdp_off_refusal, []

    def concurrent_activation(ca, enabled, mode_after=None):
        if not calls:
            _commit_elsewhere(app, 'UPDATE certificate_authorities SET cabf_mode = true WHERE id = :id',
                              chain['sub'])
        calls.append(1)
        return real(ca, enabled, mode_after)
    monkeypatch.setattr(revocation, 'cdp_off_refusal', concurrent_activation)
    r = auth_client.post(f'/api/v2/crl/{chain["sub"]}/auto-regen', content_type=JSON,
                         data=json.dumps({'enabled': False}))
    assert r.status_code == 409 and '4.9.7' in r.get_json()['message'], r.get_json()
    calls.clear()
    _update(app, chain['sub'], cabf_mode=False)
    r = auth_client.patch(f'/api/v2/cas/{chain["sub"]}', content_type=JSON, data=json.dumps({'cdp_enabled': False}))
    assert r.status_code == 409 and '4.9.7' in r.get_json()['message'], r.get_json()
    with app.app_context():
        row = db.session.get(CA, chain['sub'])
        assert row.cdp_enabled is True


@pytest.mark.parametrize('mode', [True, False], ids=['in-mode', 'out-of-mode'])
@pytest.mark.parametrize('validity,age,fresh_in_mode', [
    (24, 15, True), (24, 17, False),     # 16 hours or more: at least 8 hours before nextUpdate
    (168, 95, True), (168, 97, False),   # and 4 days after thisUpdate at the latest
    (12, 5, True), (12, 7, False),       # under 16 hours: before half of the validity
])
def test_a_cached_ocsp_response_is_renewed_when_the_br_say(app, chain, mode, validity, age, fresh_in_mode):
    """BR 4.9.10: a CA in the mode provides an updated OCSP response before nextUpdate."""
    from models.ocsp import OCSPResponse
    from services.ocsp_service import OCSPService
    _update(app, chain['sub'], cabf_mode=mode)
    serial = f'{uuid.uuid4().int:x}'[:20]
    this_update = utc_now() - timedelta(hours=age)
    with app.app_context():
        db.session.add(OCSPResponse(ca_id=chain['sub'], cert_serial=f'{serial}:sha256', response_der=b'cached',
                                    status='good', this_update=this_update,
                                    next_update=this_update + timedelta(hours=validity)))
        db.session.commit()
        try:
            cached = OCSPService().get_cached_response(chain['sub'], serial)
        finally:
            OCSPResponse.query.filter_by(cert_serial=f'{serial}:sha256').delete()
            db.session.commit()
    assert cached == (b'cached' if fresh_in_mode or not mode else None)


def _unreasoned_cross(app, root_id, certified_id):
    """(xid, serial, revocation date): a cross-certificate the root signed, revoked before the mode
    without a reason its CRL would publish."""
    from models.ca_cross_certificate import CACrossCertificate
    from models.revoked_serial import RevokedSerial
    serial = _cross_of_root(app, root_id, certified_id, recorded=True)
    with app.app_context():
        row = CACrossCertificate.query.filter_by(serial_number=str(serial)).one()
        record = RevokedSerial.query.filter_by(serial_number=str(serial)).one()
        row.revoke_reason = record.revoke_reason = 'unspecified'
        db.session.commit()
        return row.id, serial, record.revoked_at


def test_a_cross_certificate_revoked_without_a_reason_blocks_the_mode_until_it_has_one(app, auth_client, chain):
    """BR 7.2.2, 7.3: a cross-certificate's entry carries its reason, given through its own revoke route."""
    from models.revoked_serial import RevokedSerial
    xid, serial, revoked_at = _unreasoned_cross(app, chain['root'], chain['sub'])
    r = auth_client.get(f'/api/v2/cas/{chain["root"]}/cabf-preflight')
    (finding,) = [f for f in r.get_json()['data']['findings'] if f['code'] == 'cabf.cross_revocation_reason_missing']
    assert finding['severity'] == 'blocker'
    assert f'/api/v2/cas/{chain["sub"]}/cross-certificates/{xid}/revoke' in finding['message']
    assert 'cabf.ca_revocation_reason_missing' not in _findings(auth_client, chain['root'])
    url = f'/api/v2/cas/{chain["sub"]}/cross-certificates/{xid}/revoke'
    assert auth_client.post(url, content_type=JSON, data=json.dumps({})).status_code == 409
    assert 'cabf.revocation_reason_required' in _problem(
        auth_client.post(url, content_type=JSON, data=json.dumps({'reason': 'unspecified'})))
    r = auth_client.post(url, content_type=JSON, data=json.dumps({'reason': 'cessationOfOperation'}))
    assert r.status_code == 200, r.get_json()
    with app.app_context():
        record = RevokedSerial.query.filter_by(serial_number=str(serial)).one()
        assert record.revoke_reason == 'cessationOfOperation' and record.revoked_at == revoked_at
    assert 'cabf.cross_revocation_reason_missing' not in _findings(auth_client, chain['root'])
    assert auth_client.post(url, content_type=JSON, data=json.dumps({'reason': 'superseded'})).status_code == 409
    _update(app, chain['root'], cabf_mode=True)  # its other blockers (CAA, profile) are not this test's
    (entry,) = [e for e in _new_crl(app, chain['root']) if e.serial_number == serial]
    assert entry.extensions.get_extension_for_class(x509.CRLReason).value.reason == \
        x509.ReasonFlags.cessation_of_operation


def test_the_reason_of_a_revoked_cross_certificate_waits_for_its_approval(app, auth_client, chain, create_user,
                                                                         drop_new_users):
    """The revocation policies of the issuer hold a reason given afterwards as they hold the revocation."""
    from models.revoked_serial import RevokedSerial
    from tests.test_approval_revoke_renew import _drop_policy, _json, _login, _policy
    xid, serial, _revoked_at = _unreasoned_cross(app, chain['root'], chain['sub'])
    pid = _policy(app, chain['root'], 'xc-reason', ['revocation'])
    try:
        operator, _ = _login(app, create_user)
        url = f'/api/v2/cas/{chain["sub"]}/cross-certificates/{xid}/revoke'
        r = _json(operator, 'post', url, {'reason': 'cessationOfOperation'})
        assert r.status_code == 200 and r.get_json()['data']['approval_required'] is True, r.get_json()
        with app.app_context():
            assert RevokedSerial.query.filter_by(serial_number=str(serial)).one().revoke_reason == 'unspecified'
        r = _json(auth_client, 'post', f"/api/v2/approvals/{r.get_json()['data']['approval_id']}/approve", {})
        assert r.status_code == 200, r.get_json()
        with app.app_context():
            db.session.expire_all()
            assert RevokedSerial.query.filter_by(serial_number=str(serial)).one().revoke_reason == \
                'cessationOfOperation'
    finally:
        _drop_policy(app, pid)


def test_the_reason_goes_to_the_record_of_the_parent_not_to_a_namesake_serial(app, auth_client, chain, create_ca):
    """A serial is unique per issuer only (RFC 5280 4.1.2.2): another issuer's record of the same number stays."""
    from models.revoked_serial import RevokedSerial
    from services.ca_service import CAService
    other = create_ca(cn=f'CABF other issuer {uuid.uuid4().hex[:6]}')
    serial = _ca_serial(app, chain['sub'])
    with app.app_context():
        column = db.session.get(CA, chain['sub']).serial_number
        other_refid = db.session.get(CA, other['id']).refid
        db.session.add(RevokedSerial(caref=other_refid, serial_number=column, revoked_at=utc_now(),
                                     revoke_reason='unspecified', valid_to=utc_now() + timedelta(days=30)))
        db.session.commit()
        CAService.revoke_ca(chain['sub'], reason='unspecified', username='test')
    r = auth_client.post(f'/api/v2/cas/{chain["sub"]}/revoke', content_type=JSON,
                         data=json.dumps({'reason': 'cessationOfOperation'}))
    assert r.status_code == 200, r.get_json()
    with app.app_context():
        reasons = {rec.caref: rec.revoke_reason for rec in RevokedSerial.query.filter_by(serial_number=column)}
        root_refid = db.session.get(CA, chain['root']).refid
    assert reasons == {other_refid: 'unspecified', root_refid: 'cessationOfOperation'}, serial


def test_an_invalid_reason_for_a_revoked_ca_is_a_bad_request(app, auth_client, chain):
    from services.ca_service import CAService
    with app.app_context():
        CAService.revoke_ca(chain['sub'], reason='unspecified', username='test')
    r = auth_client.post(f'/api/v2/cas/{chain["sub"]}/revoke', content_type=JSON,
                         data=json.dumps({'reason': 'noSuchReason'}))
    assert r.status_code == 400 and 'noSuchReason' in r.get_json()['message'], r.get_json()


def test_the_reason_of_a_revoked_ca_waits_for_its_approval(app, auth_client, chain, create_user, drop_new_users):
    """The policies that hold the revocation of a CA hold a reason given afterwards."""
    from services.ca_service import CAService
    from tests.test_approval_revoke_renew import _drop_policy, _json, _login, _policy
    with app.app_context():
        CAService.revoke_ca(chain['sub'], reason='unspecified', username='test')
    pid = _policy(app, chain['root'], 'ca-reason', ['revocation'])
    try:
        operator, _ = _login(app, create_user)
        r = _json(operator, 'post', f'/api/v2/cas/{chain["sub"]}/revoke', {'reason': 'cessationOfOperation'})
        assert r.status_code == 200 and r.get_json()['data']['approval_required'] is True, r.get_json()
        with app.app_context():
            assert db.session.get(CA, chain['sub']).revoke_reason == 'unspecified'
        approval_id = r.get_json()['data']['approval_id']
        # The approver reads a reason for a CA already revoked, not a revocation
        detail = auth_client.get(f'/api/v2/approvals/{approval_id}').get_json()['data']
        summary = detail['request_summary']
        assert summary['reason_only'] is True and summary['reason'] == 'cessationOfOperation', summary
        assert detail['requester_comment'].startswith('Revocation reason request: '), detail['requester_comment']
        r = _json(auth_client, 'post', f"/api/v2/approvals/{approval_id}/approve", {})
        assert r.status_code == 200, r.get_json()
        with app.app_context():
            db.session.expire_all()
            assert db.session.get(CA, chain['sub']).revoke_reason == 'cessationOfOperation'
    finally:
        _drop_policy(app, pid)


def test_a_revocation_under_another_record_of_the_key_makes_the_crl_due(app, auth_client, chain):
    """The work queue reads the records of the CA's key, as the scheduler regenerating the CRL does."""
    from models.revoked_serial import RevokedSerial
    from services.crl_scheduler_task import CRLSchedulerTask
    _new_crl(app, chain['sub'])
    with app.app_context():
        sub = db.session.get(CA, chain['sub'])
        twin = CA(refid=str(uuid.uuid4()), descr='twin record', crt=sub.crt, subject=sub.subject,
                  issuer=sub.issuer, serial=0, imported_from='import')
        db.session.add(twin)
        db.session.add(RevokedSerial(caref=twin.refid, serial_number='12345', revoked_at=utc_now() + timedelta(seconds=2),
                                     revoke_reason='keyCompromise', valid_to=utc_now() + timedelta(days=30)))
        db.session.commit()
        assert CRLSchedulerTask.should_regenerate_crl(chain['sub'])[0] is True
    assert _due_in_queue(auth_client, chain['sub'], 'revocation_unpublished') == ['critical']


def test_a_keyless_ca_is_never_a_critical_crl_due(app, auth_client, chain):
    """The scheduler cannot regenerate the CRL of a CA holding no key: listed, as a warning."""
    _new_crl(app, chain['sub'])
    with app.app_context():
        row = CRLMetadata.query.filter_by(ca_id=chain['sub']).order_by(CRLMetadata.crl_number.desc()).first()
        row.next_update = utc_now() - timedelta(hours=1)
        db.session.get(CA, chain['sub']).prv = None
        db.session.commit()
    assert _due_in_queue(auth_client, chain['sub']) == ['warning']
