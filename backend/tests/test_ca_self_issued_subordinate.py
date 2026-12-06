"""A subordinate CA carrying exactly its parent's DN (RFC 5280 self-issued) is an intermediate (#475).

Its subject equals its issuer, but its parent's key signed it: it is not a root, it lists under
its parent, it can be revoked there, and it is not offered a same-key reissue.
"""
import base64
import uuid
from types import SimpleNamespace
from xml.etree.ElementTree import Element, SubElement

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization

from models import CA, db
from tests.fixtures.cross_pki import key_pem, make_cert, new_key
from tests.test_ca_non_positive_serial import SERIALS, with_serial
from utils.key_codec import store_pem_bytes

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')

KEYS = {'rsa': {'keyAlgo': 'RSA', 'keySize': 2048}, 'p521': {'keyAlgo': 'ECDSA', 'keySize': 'secp521r1'}}


def _body(cn, kind, **extra):
    return {'commonName': cn, 'organization': 'Same DN Org', 'country': 'FR', 'state': 'IDF',
            'locality': 'Paris', 'hashAlgorithm': 'auto', **KEYS[kind], **extra}


def _create(auth_client, body):
    r = auth_client.post('/api/v2/cas', json=body)
    assert r.status_code in (200, 201), r.data
    return r.get_json()['data']


def _listed(auth_client, ca_id):
    r = auth_client.get('/api/v2/cas')
    assert r.status_code == 200, r.get_json()
    return next(c for c in r.get_json()['data'] if c['id'] == ca_id)


def _store(app, cert, key=None, *, caref=None):
    with app.app_context():
        ca = CA(refid=str(uuid.uuid4()), descr=cert.subject.rfc4514_string(),
                crt=base64.b64encode(cert.public_bytes(serialization.Encoding.PEM)).decode(),
                prv=store_pem_bytes(key_pem(key).encode()) if key is not None else None,
                subject=cert.subject.rfc4514_string(), issuer=cert.issuer.rfc4514_string(),
                serial_number=str(cert.serial_number), caref=caref, imported_from='manual',
                ski=cert.extensions.get_extension_for_class(x509.SubjectKeyIdentifier)
                .value.key_identifier.hex(':').upper(),
                valid_from=cert.not_valid_before_utc.replace(tzinfo=None),
                valid_to=cert.not_valid_after_utc.replace(tzinfo=None))
        db.session.add(ca)
        db.session.commit()
        return ca.id, ca.refid


@pytest.mark.parametrize('kind', sorted(KEYS))
def test_a_subordinate_with_its_parent_dn_is_an_intermediate(app, auth_client, kind):
    cn = f'Same DN {kind} {uuid.uuid4().hex[:6]}'
    root = _create(auth_client, _body(cn, kind, type='root', validityYears=10))
    sub = _create(auth_client, _body(cn, kind, type='intermediate', parentCAId=root['id'], validityYears=5))
    with app.app_context():
        row = db.session.get(CA, sub['id'])
        assert row.subject == row.issuer == db.session.get(CA, root['id']).subject

    listed = _listed(auth_client, sub['id'])
    assert listed['type'] == 'intermediate' and listed['is_root'] is False
    assert listed['parent_id'] == root['id']
    detail = auth_client.get(f'/api/v2/cas/{sub["id"]}').get_json()['data']
    assert detail['type'] == 'intermediate' and detail['is_root'] is False
    assert detail['parent_id'] == root['id']
    parent = _listed(auth_client, root['id'])
    assert parent['type'] == 'root' and parent['is_root'] is True

    found = auth_client.get('/api/v2/search', query_string={'q': cn, 'limit': 20}).get_json()['data']['cas']
    assert {c['id']: c['is_root'] for c in found} == {root['id']: True, sub['id']: False}
    recent = {c['id']: c['is_root'] for c in auth_client.get('/api/v2/dashboard/recent-cas?limit=50')
              .get_json()['data']}
    assert recent[sub['id']] is False and recent[root['id']] is True
    with app.test_request_context():
        from services.report_service import ReportService
        items = {i['id']: i['is_root'] for i in ReportService._generate_ca_hierarchy({})['items']}
    assert items[sub['id']] is False and items[root['id']] is True

    # guard: decided by issuing_ca
    r = auth_client.post(f'/api/v2/cas/{sub["id"]}/revoke', json={'reason': 'superseded'})
    assert r.status_code == 200, r.get_json()


def test_a_self_issued_subordinate_whose_parent_is_not_held_is_not_called_a_root(app, auth_client):
    cn = f'Same DN orphan {uuid.uuid4().hex[:6]}'
    root_key, sub_key = new_key(), new_key()
    sub_id, _ = _store(app, make_cert(cn, sub_key, cn, root_key), sub_key)
    listed = _listed(auth_client, sub_id)
    assert listed['type'] == 'intermediate' and listed['is_root'] is False
    found = auth_client.get('/api/v2/search', query_string={'q': cn}).get_json()['data']['cas']
    assert [(c['id'], c['is_root']) for c in found] == [(sub_id, False)]
    r = auth_client.post(f'/api/v2/cas/{sub_id}/revoke', json={'reason': 'superseded'})
    assert r.status_code == 400, r.get_json()
    assert 'not held' in r.get_json()['message'] and 'root' not in r.get_json()['message'].split(':')[0].lower()


def test_a_self_issued_subordinate_is_not_offered_a_same_key_reissue(app, auth_client):
    cn = f'Same DN serial {uuid.uuid4().hex[:6]}'
    root_key, sub_key = new_key(), new_key()
    root = make_cert(cn, root_key)
    _, root_ref = _store(app, root, root_key)
    der = with_serial(make_cert(cn, sub_key, cn, root_key), root_key, SERIALS['zero'])
    sub_id, _ = _store(app, x509.load_der_x509_certificate(der), sub_key, caref=root_ref)
    issue = _listed(auth_client, sub_id)['conformity_issues'][0]
    assert issue['action'] == 'reissue_by_parent'
    # guard: serial_reissue also checks the signature
    r = auth_client.post(f'/api/v2/cas/{sub_id}/reissue-same-key', json={})
    assert r.status_code == 409, r.get_json()
    assert 'not a self-signed root' in r.get_json()['message']


def test_roots_stay_roots_and_a_ca_without_certificate_does_not_fail(app, auth_client):
    created = _create(auth_client, _body(f'Plain root {uuid.uuid4().hex[:6]}', 'rsa', type='root', validityYears=10))
    cn = f'Imported root {uuid.uuid4().hex[:6]}'
    imported_id, _ = _store(app, make_cert(cn, new_key()))
    pending = _create(auth_client, _body(f'Pending {uuid.uuid4().hex[:6]}', 'rsa', type='external'))
    for ca_id in (created['id'], imported_id):
        listed = _listed(auth_client, ca_id)
        assert listed['type'] == 'root' and listed['is_root'] is True
    listed = _listed(auth_client, pending['id'])
    assert listed['type'] == 'intermediate' and listed['is_root'] is False


def test_an_unreadable_certificate_falls_back_on_the_names(app):
    with app.app_context():
        root = CA(subject='CN=X', issuer='CN=X', crt=base64.b64encode(b'not a certificate').decode())
        assert root.is_root is True
        assert CA(subject='CN=X', issuer='CN=X', crt=root.crt, caref='parent').is_root is False
        assert CA(subject='CN=X', issuer=None, crt='').is_root is False


def _same_dn_pair(tag):
    cn = f'Same DN {tag} {uuid.uuid4().hex[:6]}'
    root_key, sub_key = new_key(), new_key()
    return cn, make_cert(cn, root_key), make_cert(cn, sub_key, cn, root_key), sub_key


def _pem(cert):
    return cert.public_bytes(serialization.Encoding.PEM).decode()


def test_smart_import_parses_and_links_a_self_issued_subordinate(app):
    from services.smart_import.importer import SmartImporter
    from services.smart_import.parser import SmartParser
    cn, root, sub, sub_key = _same_dn_pair('smart')
    parsed = {o.serial_number: o.is_self_signed for o in SmartParser().parse(_pem(sub) + _pem(root))}
    assert parsed == {str(root.serial_number): True, str(sub.serial_number): False}
    with app.app_context():
        result = SmartImporter().execute(_pem(sub) + _pem(root))
        assert result.success, result.errors
        rows = {int(r.serial_number): r for r in CA.query.filter(CA.subject == root.subject.rfc4514_string())}
        assert rows[sub.serial_number].caref == rows[root.serial_number].refid
        assert rows[sub.serial_number].is_root is False and rows[root.serial_number].is_root is True
        # Imported again: a duplicate, not a cross-certificate of itself
        again = SmartImporter().execute(_pem(sub))
        codes = [w['code'] for w in again.to_dict()['warning_details']]
        assert 'cross_certificate_attached' not in codes, codes
        assert any('Skipped duplicate CA' in w for w in again.warnings), again.warnings
        assert CA.query.filter(CA.subject == root.subject.rfc4514_string()).count() == 2
        assert not rows[sub.serial_number].cross_certificates
        # A root of the subordinate's key is not its duplicate: the stored subordinate is no root
        own_root = make_cert(cn, sub_key)
        third = SmartImporter().execute(_pem(own_root))
        assert not any('Skipped duplicate CA' in w for w in third.warnings), third.warnings
        assert CA.query.filter_by(serial_number=str(own_root.serial_number)).count() == 1


def test_the_opnsense_parser_does_not_take_it_for_a_root():
    from services.opnsense.parser import ParserMixin
    _, root, sub, _ = _same_dn_pair('opnsense')
    flags = []
    for cert in (root, sub):
        element = Element('ca')
        SubElement(element, 'refid').text = uuid.uuid4().hex
        SubElement(element, 'crt').text = base64.b64encode(_pem(cert).encode()).decode()
        flags.append(ParserMixin()._parse_ca_element(element)['is_root'])
    assert flags == [True, False]


def test_a_tsa_chain_ending_on_it_does_not_reach_a_root(monkeypatch):
    from services import tsa_service
    _, root, sub, sub_key = _same_dn_pair('tsa')
    leaf = make_cert('TSA leaf', new_key(), sub.subject.rfc4514_string()[3:], sub_key, ca=False)
    record = SimpleNamespace(descr='TSA', subject='CN=TSA leaf', subject_cn='TSA leaf', common_name='TSA leaf',
                             serial_number='1')
    monkeypatch.setattr(tsa_service, 'configured_signer_refid', lambda: 'tsa-signer')
    for chain, reaches in (([sub], False), ([sub, root], True)):
        monkeypatch.setattr(tsa_service, '_load_signer_certificate', lambda _r, c=chain: (record, leaf, None, c))
        assert tsa_service.describe_configured_signer()['chain_to_root'] is reaches


def _ed25519_cert(cn, key, signer):
    from datetime import datetime, timedelta, timezone
    from cryptography.x509.oid import NameOID
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    now = datetime.now(timezone.utc)
    return (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(days=1))
            .not_valid_after(now + timedelta(days=365))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(signer.public_key()), critical=False)
            .sign(signer, None))


def test_a_root_the_fips_module_cannot_verify_stays_a_root(app, auth_client, monkeypatch):
    import fips_mode
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric import ed25519
    from utils import cert_issuer
    cn = f'Ed25519 under FIPS {uuid.uuid4().hex[:6]}'
    root_key, sub_key = ed25519.Ed25519PrivateKey.generate(), ed25519.Ed25519PrivateKey.generate()
    root_id, root_ref = _store(app, _ed25519_cert(cn, root_key, root_key), root_key)
    sub_id, _ = _store(app, _ed25519_cert(cn, sub_key, root_key), sub_key)
    child_id, _ = _store(app, _ed25519_cert(cn, sub_key, sub_key), sub_key, caref=root_ref)
    real = cert_issuer.verify_certificate_signature

    def module(cert, public_key):
        # The FIPS module rejects every Ed25519 signature, valid or not
        if isinstance(public_key, ed25519.Ed25519PublicKey):
            raise InvalidSignature()
        return real(cert, public_key)
    monkeypatch.setattr(cert_issuer, 'verify_certificate_signature', module)
    monkeypatch.setattr(fips_mode, 'enabled', lambda: True)
    monkeypatch.setattr(fips_mode, 'module_approves', lambda algorithm: False)
    assert _listed(auth_client, root_id)['type'] == 'root'
    # Unverifiable, not disproved: the key identifiers and a recorded parent still decide (#475)
    assert _listed(auth_client, sub_id)['type'] == 'intermediate'
    assert _listed(auth_client, child_id)['type'] == 'intermediate'


def test_reports_and_notifications_call_it_an_intermediate(app):
    from services.notification.templates import NotificationTemplatesMixin
    from services.reporting.formatters import collect_report_data
    from services.reporting.sections_infra import _add_ca_section
    _, root, sub, sub_key = _same_dn_pair('report')
    root_id, _ = _store(app, root)
    sub_id, _ = _store(app, sub, sub_key)

    class Pdf:
        rows = []

        def get_y(self):
            return 0

        def table_row(self, _widths, row, _i):
            self.rows.append(row)

        def __getattr__(self, _name):
            return lambda *a, **k: None
    with app.app_context():
        data = collect_report_data(ca_where=(CA.id.in_([root_id, sub_id]),))
        assert (data['root_cas'], data['intermediate_cas']) == (1, 1)
        pdf = Pdf()
        _add_ca_section(pdf, data)
        assert sorted(r[2] for r in pdf.rows) == ['Intermediate', 'Root']
        html = NotificationTemplatesMixin._render_ca_created_template(db.session.get(CA, sub_id))
        assert 'Intermediate CA' in html and 'Root CA' not in html


def test_the_opnsense_import_does_not_order_it_with_the_roots():
    from api.v2.import_opnsense import _is_self_signed
    _, root, sub, _ = _same_dn_pair('opnsense order')
    encoded = [base64.b64encode(_pem(c).encode()).decode() for c in (root, sub)]
    assert [_is_self_signed(e) for e in encoded] == [True, False]


def test_a_self_issued_subordinate_without_aki_is_disproved_by_its_signature(app, auth_client):
    from datetime import datetime, timedelta, timezone
    from cryptography.hazmat.primitives import hashes
    from cryptography.x509.oid import NameOID
    cn = f'Same DN no AKI {uuid.uuid4().hex[:6]}'
    root_key, sub_key = new_key(), new_key()
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    now = datetime.now(timezone.utc)
    # No AKI and no caref: only its own signature, which fails, tells it from a root
    sub = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(sub_key.public_key())
           .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(days=1))
           .not_valid_after(now + timedelta(days=365))
           .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
           .add_extension(x509.SubjectKeyIdentifier.from_public_key(sub_key.public_key()), critical=False)
           .sign(root_key, hashes.SHA256()))
    sub_id, _ = _store(app, sub, sub_key)
    listed = _listed(auth_client, sub_id)
    assert listed['type'] == 'intermediate' and listed['is_root'] is False
