"""Smart import of a certificate issued elsewhere for a CA waiting here (#504).

The CA in waiting (key here or in an HSM, CSR sent out) is completed by the
signed certificate, found by its public key, instead of a keyless copy being
created next to it.
"""
import base64
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from tests.seeded_rows import delete_cas

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')

EXECUTE = '/api/v2/import/execute'


def _name(cn):
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])


def _gen():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _cert(cn, key, *, issuer_cert=None, signer=None, ca=True, days=60, start=1):
    now = datetime.now(timezone.utc)
    signing_key = signer or key
    b = (x509.CertificateBuilder().subject_name(_name(cn))
         .issuer_name(issuer_cert.subject if issuer_cert is not None else _name(cn))
         .public_key(key.public_key()).serial_number(x509.random_serial_number())
         .not_valid_before(now - timedelta(days=start)).not_valid_after(now + timedelta(days=days))
         .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
         .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
         .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(signing_key.public_key()),
                        critical=False))
    return b.sign(signing_key, hashes.SHA256())


def _pem(cert):
    return cert.public_bytes(serialization.Encoding.PEM).decode()


def _enc(key):
    from security.encryption import encrypt_private_key
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption())
    return encrypt_private_key(base64.b64encode(pem).decode())


def _csr_b64(cn, key):
    csr = (x509.CertificateSigningRequestBuilder().subject_name(_name(cn))
           .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
           .sign(key, hashes.SHA256()))
    return base64.b64encode(csr.public_bytes(serialization.Encoding.PEM)).decode()


def _external_root(tag):
    key = _gen()
    return _cert(f'External Root {tag}', key), key


def _pending(app, cn, key, *, prv=True, hsm_key_id=None, descr=None):
    """A CA waiting for its certificate, as create_external_ca leaves it."""
    with app.app_context():
        from models import db, CA
        row = CA(refid=str(uuid.uuid4()), descr=descr or cn, crt='', serial=0,
                 csr=_csr_b64(cn, key), prv=_enc(key) if prv else None, hsm_key_id=hsm_key_id,
                 subject=_name(cn).rfc4514_string(), imported_from='external_csr')
        db.session.add(row)
        db.session.commit()
        return row.id


def _renewing(app, cn, cert, key):
    """An active CA holding *cert* and its *key*, with a renewal request of the same key."""
    with app.app_context():
        from models import db, CA
        from services.import_service import extract_cert_info
        info = extract_cert_info(cert)
        row = CA(refid=str(uuid.uuid4()), descr=cn, serial=0,
                 crt=base64.b64encode(_pem(cert).encode()).decode(), prv=_enc(key),
                 csr=_csr_b64(cn, key), subject=info['subject'], issuer=info['issuer'], ski=info['ski'],
                 serial_number=str(cert.serial_number), imported_from='external_csr')
        db.session.add(row)
        db.session.commit()
        return row.id


def _row(app, ca_id):
    with app.app_context():
        from models import db, CA
        db.session.expire_all()
        row = db.session.get(CA, ca_id)
        return None if row is None else dict(
            crt=row.crt, csr=row.csr, prv=row.prv, hsm_key_id=row.hsm_key_id,
            serial_number=row.serial_number, caref=row.caref)


def _cas_holding(app, cert):
    """Ids of the CAs whose certificate is *cert*."""
    der = cert.public_bytes(serialization.Encoding.DER)
    with app.app_context():
        from models import CA
        out = []
        for row in CA.query.filter_by(serial_number=str(cert.serial_number)).all():
            if row.crt and x509.load_pem_x509_certificate(base64.b64decode(row.crt)).public_bytes(
                    serialization.Encoding.DER) == der:
                out.append(row.id)
        return out


def _execute(auth_client, *certs, **options):
    r = auth_client.post(EXECUTE, json={'content': ''.join(_pem(c) for c in certs),
                                        'options': {'import_cas': True, 'import_certs': True, **options}})
    assert r.status_code == 200, r.data
    return r.get_json()['data']


def _assert_nothing_reported(data):
    """A rolled-back import reports no count, id or warning of what it undid."""
    assert [data[k] for k in ('certificates_imported', 'cas_imported', 'cas_completed', 'keys_matched',
                              'csrs_imported')] == [0] * 5, data
    assert all(v == [] for v in data['imported_ids'].values()), data
    assert data['warnings'] == [] and data['warning_details'] == [], data


def _audited(app, action, ca_id):
    with app.app_context():
        from models import AuditLog
        return AuditLog.query.filter_by(action=action, resource_id=str(ca_id)).count()


@pytest.fixture
def hsm_key(app, request):
    """A stub HSM key whose public key is cached, backed by a local key."""
    suffix = uuid.uuid4().hex[:8]
    real_key = _gen()
    pub_pem = real_key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()
    cached = getattr(request, 'param', True)
    with app.app_context():
        from models import db
        from models.hsm import HsmProvider, HsmKey
        provider = HsmProvider(name=f'pending-504-{suffix}', type='pkcs11', config='{}')
        db.session.add(provider)
        db.session.commit()
        key = HsmKey(provider_id=provider.id, key_identifier=f'k-{suffix}', label=f'pending-504-{suffix}',
                     algorithm='RSA-2048', key_type='asymmetric', purpose='signing',
                     public_key_pem=pub_pem if cached else None)
        db.session.add(key)
        db.session.commit()
        ids = provider.id, key.id
    yield {'id': ids[1], 'key': real_key, 'pub_pem': pub_pem}
    with app.app_context():
        from models import db, CA
        from models.hsm import HsmProvider, HsmKey
        db.session.rollback()
        delete_cas(CA.query.filter_by(hsm_key_id=ids[1]))
        HsmKey.query.filter_by(id=ids[1]).delete()
        HsmProvider.query.filter_by(id=ids[0]).delete()
        db.session.commit()


class TestPendingCaCompleted:
    def test_software_key(self, app, auth_client):
        root, root_key = _external_root('Soft 504')
        key = _gen()
        pending_id = _pending(app, 'Pending Soft 504', key)
        before = _row(app, pending_id)
        signed = _cert('Pending Soft 504', key, issuer_cert=root, signer=root_key)

        data = _execute(auth_client, signed)

        assert data['success'] is True, data
        assert data['cas_imported'] == 0 and data['cas_completed'] == 1
        assert data['imported_ids']['completed_cas'] == [pending_id]
        assert _cas_holding(app, signed) == [pending_id]
        row = _row(app, pending_id)
        assert row['crt'] and row['csr'] is None and row['prv'] == before['prv']
        assert row['serial_number'] == str(signed.serial_number)
        assert _audited(app, 'ca_certificate_installed', pending_id) == 1
        assert not any('Skipped duplicate' in w for w in data['warnings'])

    def test_hsm_key_read_from_the_stored_request(self, app, auth_client, hsm_key):
        root, root_key = _external_root('HSM 504')
        pending_id = _pending(app, 'Pending HSM 504', hsm_key['key'], prv=False, hsm_key_id=hsm_key['id'])
        signed = _cert('Pending HSM 504', hsm_key['key'], issuer_cert=root, signer=root_key)

        data = _execute(auth_client, signed)

        assert data['success'] is True, data
        assert _cas_holding(app, signed) == [pending_id]
        row = _row(app, pending_id)
        assert row['crt'] and row['csr'] is None
        assert row['hsm_key_id'] == hsm_key['id'] and row['prv'] is None

    @pytest.mark.parametrize('hsm_key', [False], indirect=True)
    def test_unreachable_hsm_is_an_error_never_a_keyless_ca(self, app, auth_client, hsm_key):
        from services.hsm.base_provider import HsmOperationError
        root, root_key = _external_root('HSM Down 504')
        pending_id = _pending(app, 'Pending HSM Down 504', hsm_key['key'], prv=False, hsm_key_id=hsm_key['id'])
        signed = _cert('Pending HSM Down 504', hsm_key['key'], issuer_cert=root, signer=root_key)

        with patch('services.hsm.HsmService.get_public_key', side_effect=HsmOperationError('unreachable')):
            data = _execute(auth_client, signed)

        assert data['success'] is False
        assert any('Pending HSM Down 504' in e for e in data['errors']), data
        assert _cas_holding(app, signed) == []
        row = _row(app, pending_id)
        assert row['crt'] == '' and row['csr']

    def test_subject_changed_by_the_signer(self, app, auth_client):
        root, root_key = _external_root('Renamed 504')
        key = _gen()
        pending_id = _pending(app, 'Pending As Requested 504', key)
        signed = _cert('Pending As Signed 504', key, issuer_cert=root, signer=root_key)

        data = _execute(auth_client, signed)

        assert data['success'] is True, data
        assert _cas_holding(app, signed) == [pending_id]

    def test_leaf_of_the_bundle_is_linked_to_the_completed_ca(self, app, auth_client):
        root, root_key = _external_root('Bundle 504')
        key = _gen()
        pending_id = _pending(app, 'Pending Bundle 504', key)
        signed = _cert('Pending Bundle 504', key, issuer_cert=root, signer=root_key)
        leaf = _cert('leaf-504.example.com', _gen(), issuer_cert=signed, signer=key, ca=False)

        data = _execute(auth_client, signed, leaf)

        assert data['success'] is True, data
        with app.app_context():
            from models import db, CA, Certificate
            refid = db.session.get(CA, pending_id).refid
            stored = Certificate.query.filter_by(serial_number=str(leaf.serial_number)).one()
            assert stored.caref == refid

    def test_renewal_request_of_an_active_ca_is_fulfilled_not_skipped(self, app, auth_client):
        root, root_key = _external_root('Renewal 504')
        key = _gen()
        first = _cert('Active Renewing 504', key, issuer_cert=root, signer=root_key, start=30)
        with app.app_context():
            from models import db, CA
            from services.import_service import extract_cert_info
            info = extract_cert_info(first)
            row = CA(refid=str(uuid.uuid4()), descr='Active Renewing 504', serial=0,
                     crt=base64.b64encode(_pem(first).encode()).decode(), prv=_enc(key),
                     csr=_csr_b64('Active Renewing 504', key), subject=info['subject'],
                     issuer=info['issuer'], ski=info['ski'], serial_number=str(first.serial_number),
                     imported_from='external_csr')
            db.session.add(row)
            db.session.commit()
            ca_id = row.id
        renewed = _cert('Active Renewing 504', key, issuer_cert=root, signer=root_key)

        data = _execute(auth_client, renewed)

        assert data['success'] is True, data
        assert not any('Skipped duplicate' in w for w in data['warnings']), data
        row = _row(app, ca_id)
        assert row['serial_number'] == str(renewed.serial_number) and row['csr'] is None

    def test_current_certificate_of_a_renewing_ca_is_a_duplicate(self, app, auth_client):
        root, root_key = _external_root('Current 504')
        key = _gen()
        current = _cert('Active Current 504', key, issuer_cert=root, signer=root_key)
        with app.app_context():
            from models import db, CA
            from services.import_service import extract_cert_info
            info = extract_cert_info(current)
            row = CA(refid=str(uuid.uuid4()), descr='Active Current 504', serial=0,
                     crt=base64.b64encode(_pem(current).encode()).decode(), prv=_enc(key),
                     csr=_csr_b64('Active Current 504', key), subject=info['subject'],
                     issuer=info['issuer'], ski=info['ski'], serial_number=str(current.serial_number),
                     imported_from='external_csr')
            db.session.add(row)
            db.session.commit()
            ca_id = row.id

        data = _execute(auth_client, current)

        assert any('Skipped duplicate' in w for w in data['warnings']), data
        assert _row(app, ca_id)['csr'], 'the renewal request is still outstanding'

    def test_cross_certificate_of_a_renewing_ca_is_skipped_and_the_batch_imported(self, app, auth_client):
        """Same key, another issuer: not installed on the renewing CA, the rest of the batch is imported."""
        root, root_key = _external_root('Cross Renewing 504')
        other_root, other_key = _external_root('Cross Other 504')
        key = _gen()
        current = _cert('Active Cross 504', key, issuer_cert=root, signer=root_key)
        with app.app_context():
            from models import db, CA
            from services.import_service import extract_cert_info
            info = extract_cert_info(current)
            row = CA(refid=str(uuid.uuid4()), descr='Active Cross 504', serial=0,
                     crt=base64.b64encode(_pem(current).encode()).decode(), prv=_enc(key),
                     csr=_csr_b64('Active Cross 504', key), subject=info['subject'],
                     issuer=info['issuer'], ski=info['ski'], serial_number=str(current.serial_number),
                     imported_from='external_csr')
            db.session.add(row)
            db.session.commit()
            ca_id = row.id
        cross = _cert('Active Cross 504', key, issuer_cert=other_root, signer=other_key)
        unrelated = _cert('Unrelated Cross Batch 504', _gen(), issuer_cert=root, signer=root_key)

        data = _execute(auth_client, cross, unrelated)

        assert data['success'] is True, data
        assert any('Skipped duplicate' in w for w in data['warnings']), data
        assert len(_cas_holding(app, unrelated)) == 1 and data['cas_completed'] == 0
        row = _row(app, ca_id)
        assert row['serial_number'] == str(current.serial_number) and row['csr']


    def test_older_certificate_of_a_renewing_ca_is_a_duplicate(self, app, auth_client):
        """An earlier certificate of the same key and issuer is no answer to the renewal request."""
        root, root_key = _external_root('Older 504')
        key = _gen()
        current = _cert('Active Older 504', key, issuer_cert=root, signer=root_key, start=1)
        ca_id = _renewing(app, 'Active Older 504', current, key)
        before = _row(app, ca_id)
        older = _cert('Active Older 504', key, issuer_cert=root, signer=root_key, start=200)

        data = _execute(auth_client, older)

        assert data['cas_completed'] == 0 and data['imported_ids']['completed_cas'] == [], data
        assert any('Skipped duplicate' in w for w in data['warnings']), data
        assert _row(app, ca_id) == before

    def test_expired_older_certificate_is_skipped_and_the_batch_imported(self, app, auth_client):
        root, root_key = _external_root('Expired Older 504')
        key = _gen()
        current = _cert('Active Expired Older 504', key, issuer_cert=root, signer=root_key, start=1)
        ca_id = _renewing(app, 'Active Expired Older 504', current, key)
        before = _row(app, ca_id)
        expired = _cert('Active Expired Older 504', key, issuer_cert=root, signer=root_key, start=400, days=-30)
        unrelated = _cert('Unrelated Expired Batch 504', _gen(), issuer_cert=root, signer=root_key)

        data = _execute(auth_client, expired, unrelated)

        assert data['success'] is True, data
        assert data['cas_completed'] == 0 and len(_cas_holding(app, unrelated)) == 1, data
        assert _row(app, ca_id) == before


class TestCompletedBeforeItsParent:
    """In a bundle of CAs only, the intermediates are taken last listed first: a CA waiting here
    listed after its parent is completed before that parent exists, then linked with the batch."""

    @staticmethod
    def _flowed(monkeypatch):
        from services.cabf import activation
        calls, real = [], activation.flow_down_linked

        def spy(cas):
            calls.append([ca.id for ca in cas])
            return real(cas)
        monkeypatch.setattr(activation, 'flow_down_linked', spy)
        return calls

    def test_the_completed_ca_is_linked_under_its_parent_of_the_batch(self, app, auth_client, monkeypatch):
        tag = uuid.uuid4().hex[:6]
        root, root_key = _external_root(f'SI Order {tag}')
        int_key, key = _gen(), _gen()
        # The issuer DN carries the flag's own text: only the flag itself is rewritten
        inter = _cert(f'SI Order Int, chained: False, renewal: {tag}', int_key, issuer_cert=root, signer=root_key)
        pending_id = _pending(app, f'SI Order Sub {tag}', key)
        signed = _cert(f'SI Order Sub {tag}', key, issuer_cert=inter, signer=int_key)
        flowed = self._flowed(monkeypatch)

        data = _execute(auth_client, inter, signed)

        assert data['cas_imported'] == 1 and data['cas_completed'] == 1, data
        [inter_id] = _cas_holding(app, inter)
        with app.app_context():
            from models import db, CA
            inter_refid = db.session.get(CA, inter_id).refid
        assert _row(app, pending_id)['caref'] == inter_refid
        assert not [w for w in data['warnings'] if 'Issuing CA' in w], data['warnings']
        assert data['unverifiable_parents'] == []
        # One flow-down for the batch, the created and the completed CA together
        assert sorted(flowed[-1]) == sorted([inter_id, pending_id]), flowed
        with app.app_context():
            from models.audit_log import AuditLog
            [entry] = AuditLog.query.filter_by(action='ca_certificate_installed', resource_id=str(pending_id)).all()
            assert entry.details.endswith('chained: True, renewal: False)'), entry.details
            assert 'Int\\, chained: False\\, renewal: ' in entry.details, entry.details

    def test_a_renewal_linked_with_the_batch_does_not_inherit_the_mode(self, app, auth_client, monkeypatch):
        tag = uuid.uuid4().hex[:6]
        root, root_key = _external_root(f'SI Renew {tag}')
        int_key, key = _gen(), _gen()
        inter = _cert(f'SI Renew Int {tag}', int_key, issuer_cert=root, signer=root_key)
        current = _cert(f'SI Renew Sub {tag}', key, issuer_cert=inter, signer=int_key, start=10)
        ca_id = _renewing(app, f'SI Renew Sub {tag}', current, key)
        renewed = _cert(f'SI Renew Sub {tag}', key, issuer_cert=inter, signer=int_key, days=400)
        flowed = self._flowed(monkeypatch)

        data = _execute(auth_client, inter, renewed)

        assert data['cas_imported'] == 1 and data['cas_completed'] == 1, data
        [inter_id] = _cas_holding(app, inter)
        with app.app_context():
            from models import db, CA
            assert _row(app, ca_id)['caref'] == db.session.get(CA, inter_id).refid
        assert inter_id in flowed[-1] and ca_id not in flowed[-1], flowed

    def test_a_parent_proposed_by_the_batch_replaces_the_not_found_warning(self, app, auth_client):
        """Completed before an unverifiable parent of the batch: no "not found", one notice."""
        from tests.test_ca_parent_confirmation import _gost_pem, _serial
        tag, ski = uuid.uuid4().hex[:6], uuid.uuid4().bytes
        parent_pem = _gost_pem(f'SI Gost Int {tag}', f'SI Gost Elsewhere {tag}', serial=_serial(), ski=ski,
                               gost_key=True)
        key = _gen()
        pending_id = _pending(app, f'SI Gost Sub {tag}', key)
        signed_pem = _gost_pem(f'SI Gost Sub {tag}', f'SI Gost Int {tag}', serial=_serial(), aki=ski, key=key)

        r = auth_client.post(EXECUTE, json={'content': parent_pem + signed_pem, 'options': {'import_cas': True}})

        assert r.status_code == 200, r.data
        data = r.get_json()['data']
        assert data['cas_imported'] == 1 and data['cas_completed'] == 1, data
        assert _row(app, pending_id)['caref'] is None
        assert not [w for w in data['warnings'] if 'Issuing CA' in w], data['warnings']
        [notice] = data['unverifiable_parents']
        assert notice['ca_id'] == pending_id and notice['candidate']['name'] == f'SI Gost Int {tag}', notice

    @pytest.mark.parametrize('homonyms', [True, False])
    def test_only_the_chained_ca_loses_its_not_found_warning(self, app, auth_client, homonyms):
        """Two completed CAs, one chained by the batch: the other keeps its warning, same name or not."""
        tag = uuid.uuid4().hex[:6]
        root, root_key = _external_root(f'SI Twin {tag}')
        other_root, other_key = _external_root(f'SI Twin Other {tag}')
        int_key, key_a, key_b = _gen(), _gen(), _gen()
        inter = _cert(f'SI Twin Int {tag}', int_key, issuer_cert=root, signer=root_key)
        a_id = _pending(app, f'SI Twin A {tag}', key_a, descr=f'SI Twin {tag}')
        b_id = _pending(app, f'SI Twin B {tag}', key_b, descr=f'SI Twin {tag}' if homonyms else None)
        signed_a = _cert(f'SI Twin A {tag}', key_a, issuer_cert=inter, signer=int_key)
        signed_b = _cert(f'SI Twin B {tag}', key_b, issuer_cert=other_root, signer=other_key)

        data = _execute(auth_client, inter, signed_a, signed_b)

        assert data['cas_imported'] == 1 and data['cas_completed'] == 2, data
        assert _row(app, a_id)['caref'] is not None and _row(app, b_id)['caref'] is None
        [kept] = [w for w in data['warnings'] if 'Issuing CA not found' in w]
        assert kept.startswith(f"CA '{f'SI Twin {tag}' if homonyms else f'SI Twin B {tag}'}': "), kept


class TestNotCompleted:
    def test_ca_certificate_without_a_pending_ca_is_a_new_ca(self, app, auth_client):
        root, root_key = _external_root('New 504')
        signed = _cert('Brand New 504', _gen(), issuer_cert=root, signer=root_key)

        data = _execute(auth_client, signed)

        assert data['cas_imported'] == 1 and data['cas_completed'] == 0
        assert _cas_holding(app, signed) == data['imported_ids']['cas']

    def test_same_subject_other_key_is_a_new_ca(self, app, auth_client):
        root, root_key = _external_root('Homonym 504')
        pending_id = _pending(app, 'Pending Homonym 504', _gen())
        signed = _cert('Pending Homonym 504', _gen(), issuer_cert=root, signer=root_key)

        data = _execute(auth_client, signed)

        assert data['cas_imported'] == 1 and data['cas_completed'] == 0
        assert pending_id not in _cas_holding(app, signed)
        assert _row(app, pending_id)['crt'] == ''

    def test_two_pending_candidates_are_an_error(self, app, auth_client):
        root, root_key = _external_root('Twins 504')
        key = _gen()
        first = _pending(app, 'Pending Twin 504', key)
        second = _pending(app, 'Pending Twin 504', key, descr='Pending Twin 504 bis')
        signed = _cert('Pending Twin 504', key, issuer_cert=root, signer=root_key)

        data = _execute(auth_client, signed)

        assert data['success'] is False
        assert data['errors'] and _cas_holding(app, signed) == []
        assert _row(app, first)['crt'] == '' and _row(app, second)['crt'] == ''

    def test_a_later_failure_leaves_nothing_of_the_completion(self, app, auth_client):
        from services.smart_import.importer import SmartImporter
        root, root_key = _external_root('Late 504')
        key = _gen()
        pending_id = _pending(app, 'Pending Late 504', key)
        signed = _cert('Pending Late 504', key, issuer_cert=root, signer=root_key)
        leaf = _cert('late-504.example.com', _gen(), issuer_cert=signed, signer=key, ca=False)

        with patch.object(SmartImporter, '_import_certificates', side_effect=RuntimeError('boom')):
            data = _execute(auth_client, signed, leaf)

        assert data['success'] is False
        _assert_nothing_reported(data)
        row = _row(app, pending_id)
        assert row['crt'] == '' and row['csr'] and row['serial_number'] is None
        assert _audited(app, 'ca_certificate_installed', pending_id) == 0

    def test_a_refused_batch_reports_nothing_imported(self, app, auth_client):
        """A new root, then a certificate two CAs wait for: the root is rolled back, so not reported."""
        root, root_key = _external_root('Refused Batch 504')
        key = _gen()
        _pending(app, 'Pending Refused 504', key)
        _pending(app, 'Pending Refused 504', key, descr='Pending Refused 504 bis')
        signed = _cert('Pending Refused 504', key, issuer_cert=root, signer=root_key)

        data = _execute(auth_client, root, signed)

        assert data['success'] is False and data['errors'], data
        _assert_nothing_reported(data)
        assert _cas_holding(app, root) == []


class TestScope:
    def test_pending_ca_outside_the_scope_is_neither_completed_nor_named(self, app):
        from flask import g
        from services.smart_import.importer import SmartImporter
        root, root_key = _external_root('Scope 504')
        key = _gen()
        pending_id = _pending(app, 'Pending Hidden 504', key, descr='Hidden Pending Name 504')
        signed = _cert('Pending Hidden 504', key, issuer_cert=root, signer=root_key)

        with app.test_request_context('/'):
            g.permissions = ['write:certificates', 'read:certificates']
            g.ca_scope = {'write:cas': frozenset({pending_id + 100000}),
                          'read:cas': frozenset({pending_id + 100000})}
            result = SmartImporter().execute(_pem(signed), options={'import_cas': True}, username='scoped')

        assert result.cas_completed == 0
        assert 'Hidden Pending Name 504' not in repr(result.to_dict())
        assert _row(app, pending_id)['crt'] == ''

    def test_route_refuses_a_holder_without_write_cas_on_every_ca(self, app):
        from tests.ca_scope_support import World
        world = World(app)
        try:
            other = world.ca()
            role = world.role(permissions=['read:certificates', 'write:certificates'],
                              scoped=['write:cas'], ca_ids=[other])
            client, _ = world.login(world.user(custom_role=role))
            root, root_key = _external_root('Route Scope 504')
            key = _gen()
            pending_id = _pending(app, 'Pending Route 504', key, descr='Route Pending Name 504')
            signed = _cert('Pending Route 504', key, issuer_cert=root, signer=root_key)

            r = client.post(EXECUTE, json={'content': _pem(signed), 'options': {'import_cas': True}})

            assert r.status_code == 403
            assert b'Route Pending Name 504' not in r.data
            assert _row(app, pending_id)['crt'] == ''
        finally:
            world.clean()


class TestPreview:
    def test_analysis_leaves_the_pending_ca_alone_and_unnamed(self, app, auth_client):
        root, root_key = _external_root('Preview 504')
        key = _gen()
        pending_id = _pending(app, 'Pending Preview 504', key, descr='Preview Pending Name 504')
        signed = _cert('Pending Preview 504', key, issuer_cert=root, signer=root_key)

        r = auth_client.post('/api/v2/import/analyze', json={'content': _pem(signed)})

        assert r.status_code == 200, r.data
        assert b'Preview Pending Name 504' not in r.data
        assert _row(app, pending_id)['crt'] == ''


def test_a_failure_after_the_commit_keeps_the_counts(app, monkeypatch):
    """The import is committed: a cross-certificate announcement that raises afterwards cancels nothing."""
    from services.ca import cross_certs
    from services.smart_import.importer import SmartImporter
    from tests.fixtures.cross_pki import build_cross_pki, pem
    pki = build_cross_pki()
    calls = []

    def failing_announce(*args, **kwargs):
        calls.append(args)
        raise RuntimeError('announce failed')

    monkeypatch.setattr(cross_certs, 'announce', failing_announce)
    with app.app_context():
        SmartImporter().execute(pem(pki.root_b))
        result = SmartImporter().execute(pem(pki.root_a) + pem(pki.cross_b))
        from models import CA
        stored = CA.query.filter_by(descr=pki.name_a).count()
    assert calls, 'the cross-certificate was attached and announced'
    assert result.success and result.cas_imported == 1 and stored == 1, result.to_dict()
    assert any(d['code'] == 'cross_certificate_attached' for d in result.warning_details), result.to_dict()


def test_one_failing_announcement_spares_the_other_cas(app, monkeypatch):
    """Each CA created is announced on its own: the first one raising does not silence the next."""
    import services.webhook_service as webhooks
    from services.smart_import.importer import SmartImporter
    from tests.fixtures.cross_pki import build_cross_pki, pem
    pki = build_cross_pki()
    announced = []

    def first_fails(ca, **kwargs):
        announced.append(ca['id'])
        if len(announced) == 1:
            raise RuntimeError('webhook failed')

    monkeypatch.setattr(webhooks, 'emit_ca_created', first_fails)
    with app.app_context():
        result = SmartImporter().execute(pem(pki.root_a) + pem(pki.root_b))
    assert result.success and result.cas_imported == 2, result.to_dict()
    assert sorted(announced) == sorted(result.imported_ids['cas'])


def test_a_database_error_in_one_step_spares_the_next(app, monkeypatch):
    """A step that fails in the database is rolled back: on PostgreSQL the next one still reads it."""
    import services.webhook_service as webhooks
    from sqlalchemy import text
    from models import db
    from services.smart_import.importer import SmartImporter
    from tests.fixtures.cross_pki import build_cross_pki, pem
    pki = build_cross_pki()
    announced, read = [], []

    def first_breaks(ca, **kwargs):
        announced.append(ca['id'])
        if len(announced) == 1:
            db.session.execute(text('SELECT * FROM no_such_table_504'))
        read.append(db.session.execute(text('SELECT 1')).scalar())

    monkeypatch.setattr(webhooks, 'emit_ca_created', first_breaks)
    with app.app_context():
        result = SmartImporter().execute(pem(pki.root_a) + pem(pki.root_b))
    assert result.success and result.cas_imported == 2, result.to_dict()
    assert len(announced) == 2 and read == [1], (announced, read)


def test_a_database_error_in_one_deferred_step_spares_the_next(app):
    """Deferred.run_after_commit rolls a failed step back: on PostgreSQL the next one still reads."""
    from sqlalchemy import text
    from models import db
    from services.ca.deferred import Deferred
    deferred, read = Deferred(), []
    deferred.after_commit(lambda: db.session.execute(text('SELECT * FROM no_such_table_504_deferred')))
    deferred.after_commit(lambda: read.append(db.session.execute(text('SELECT 1')).scalar()))
    with app.app_context():
        deferred.run_after_commit()
        db.session.rollback()
    assert read == [1], read
