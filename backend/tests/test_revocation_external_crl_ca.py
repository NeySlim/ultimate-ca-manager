"""A managed CA listed by the external CRL of its key-less parent (#494).

A permanent entry revokes the CA for good, as a revocation in UCM does (the parent's record,
the CA's columns, the entry's date, reason and invalidityDate); certificateHold refuses its
issuance while the latest CRL lists it, and nothing else of the CRL touches the CA.
"""
import json
import logging
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from tests.conftest import get_json

pytestmark = pytest.mark.usefixtures('drop_new_users', 'drop_new_cas_and_certificates')

BASE = '/api/v2/cas'


def _key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _ca_cert(subject_cn, key, issuer_cert=None, issuer_key=None, serial=None, days_ago=1):
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, subject_cn),
                      x509.NameAttribute(NameOID.ORGANIZATION_NAME, 'Offline Org')])
    now = datetime.now(timezone.utc)
    builder = (x509.CertificateBuilder()
               .subject_name(name)
               .issuer_name(issuer_cert.subject if issuer_cert else name)
               .public_key(key.public_key())
               .serial_number(serial or x509.random_serial_number())
               .not_valid_before(now - timedelta(days=days_ago))
               .not_valid_after(now + timedelta(days=1000 if issuer_cert else 3650))
               .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
               .add_extension(x509.KeyUsage(
                   digital_signature=True, content_commitment=False, key_encipherment=False,
                   data_encipherment=False, key_agreement=False, key_cert_sign=True, crl_sign=True,
                   encipher_only=False, decipher_only=False), critical=True)
               .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False))
    if issuer_cert is not None:
        builder = builder.add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(issuer_key.public_key()), critical=False)
    return builder.sign(issuer_key or key, hashes.SHA256())


def _pem(cert):
    return cert.public_bytes(serialization.Encoding.PEM).decode()


def _key_pem(key):
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption()).decode()


def _import(auth_client, cert, key=None):
    pem = _pem(cert) + (_key_pem(key) if key is not None else '')
    r = auth_client.post(f'{BASE}/import', data={
        'pem_content': pem, 'name': f'494 {uuid.uuid4().hex[:8]}',
        'import_key': 'true' if key is not None else 'false'})
    assert r.status_code in (200, 201), r.data[:400]
    return get_json(r)['data']


def _crl(root_key, root_cert, entries=(), number=1, this_update=None, indirect=False):
    """``entries``: (serial, revoked_at, reason or None, invalidity date or None[, certificateIssuer Name])."""
    now = this_update or datetime.now(timezone.utc)
    builder = (x509.CertificateRevocationListBuilder()
               .issuer_name(root_cert.subject)
               .last_update(now).next_update(now + timedelta(days=7))
               .add_extension(x509.CRLNumber(number), critical=False))
    if indirect:
        builder = builder.add_extension(x509.IssuingDistributionPoint(
            full_name=None, relative_name=None, only_contains_user_certs=False,
            only_contains_ca_certs=False, only_some_reasons=None, indirect_crl=True,
            only_contains_attribute_certs=False), critical=True)
    for serial, revoked_at, reason, invalidity, *issuer in entries:
        rb = x509.RevokedCertificateBuilder().serial_number(serial).revocation_date(revoked_at)
        if issuer:
            rb = rb.add_extension(x509.CertificateIssuer([x509.DirectoryName(issuer[0])]), critical=True)
        if reason is not None:
            rb = rb.add_extension(x509.CRLReason(reason), critical=False)
        if invalidity is not None:
            rb = rb.add_extension(x509.InvalidityDate(invalidity.replace(tzinfo=None)), critical=False)
        builder = builder.add_revoked_certificate(rb.build())
    return builder.sign(root_key, hashes.SHA256()).public_bytes(serialization.Encoding.PEM)


def _upload(auth_client, ca_id, crl_pem):
    return auth_client.post(f'{BASE}/{ca_id}/crl', data=json.dumps({'pem_content': crl_pem.decode()}),
                            content_type='application/json')


def _get(auth_client, ca_id):
    r = auth_client.get(f'{BASE}/{ca_id}')
    assert r.status_code == 200, r.data[:300]
    return get_json(r)['data']


def _issue(auth_client, ca_id):
    return auth_client.post('/api/v2/certificates', data=json.dumps({
        'cn': f'leaf-{uuid.uuid4().hex[:8]}.example.com', 'ca_id': ca_id, 'validity_days': 30}),
        content_type='application/json')


def _iso(dt):
    return dt.astimezone(timezone.utc).replace(tzinfo=None).isoformat() + 'Z'


def _parse(value):
    return datetime.fromisoformat(value.replace('Z', '+00:00'))


def _records(app, parent_refid, serial):
    from models.revoked_serial import RevokedSerial
    from utils.serial_format import canonical_serial
    from models import db
    with app.app_context():
        db.session.expire_all()
        return RevokedSerial.query.filter_by(caref=parent_refid, serial_number=canonical_serial(serial)).all()


def _problem(app, ca_id):
    from models import CA, db
    from utils.signing_ca import signing_ca_problem
    with app.app_context():
        db.session.expire_all()
        return signing_ca_problem(db.session.get(CA, ca_id))


def _audits(app, action, ca_id):
    from models import db
    from models.audit_log import AuditLog
    with app.app_context():
        db.session.expire_all()
        return AuditLog.query.filter_by(action=action, resource_type='ca', resource_id=str(ca_id)).all()


@pytest.fixture()
def hierarchy(auth_client):
    """An offline root held without its key and a managed child CA that holds its own."""
    root_key = _key()
    root_cert = _ca_cert(f'494 Root {uuid.uuid4().hex[:8]}', root_key)
    root = _import(auth_client, root_cert)
    child_key = _key()
    child_cert = _ca_cert(f'494 Sub {uuid.uuid4().hex[:8]}', child_key, root_cert, root_key)
    child = _import(auth_client, child_cert, child_key)
    assert child['status'] == 'Active' and child['has_private_key'] is True
    return {'root_key': root_key, 'root_cert': root_cert, 'root': root,
            'child_key': child_key, 'child_cert': child_cert, 'child': child}


def _seconds_ago(hours):
    return (datetime.now(timezone.utc) - timedelta(hours=hours)).replace(microsecond=0)


class TestPermanentEntry:

    def test_key_compromise_with_invalidity_revokes_the_child_from_the_entry(self, app, auth_client, hierarchy):
        h = hierarchy
        revoked_at, invalidity = _seconds_ago(5), _seconds_ago(48)
        crl = _crl(h['root_key'], h['root_cert'], number=4, entries=[
            (h['child_cert'].serial_number, revoked_at, x509.ReasonFlags.key_compromise, invalidity)])
        r = _upload(auth_client, h['root']['id'], crl)
        assert r.status_code == 200, r.data[:300]
        data = get_json(r)['data']
        assert (data['revoked_cas'], data['held_cas']) == (1, 0)

        child = _get(auth_client, h['child']['id'])
        assert child['status'] == 'Revoked' and child['revoked'] is True
        assert child['revoke_reason'] == 'keyCompromise'
        assert _parse(child['revoked_at']) == revoked_at
        assert _parse(child['invalidity_at']) == invalidity
        assert _problem(app, h['child']['id']) is not None
        assert _issue(auth_client, h['child']['id']).status_code >= 400

        records = _records(app, h['root']['refid'], h['child_cert'].serial_number)
        assert len(records) == 1 and records[0].published is True and records[0].certificate_id is None
        assert records[0].revoked_at.replace(tzinfo=None) == revoked_at.replace(tzinfo=None)

        audits = _audits(app, 'ca_revoked_by_external_crl', h['child']['id'])
        assert len(audits) == 1
        assert 'keyCompromise' in audits[0].details and '#4' in audits[0].details
        assert revoked_at.replace(tzinfo=None).isoformat() in audits[0].details
        assert audits[0].username

    def test_a_pending_revocation_request_is_closed_by_the_crl(self, app, auth_client, create_user, hierarchy):
        """As a direct revocation closes it (revoke_ca): the CRL already revoked the CA."""
        from tests.test_approval_revoke_renew import _drop_policy, _login, _policy, _request
        h = hierarchy
        pid = _policy(app, h['root']['id'], f'494-moot-{uuid.uuid4().hex[:6]}', ['revocation'])
        try:
            operator, _ = _login(app, create_user)
            r = operator.post(f"{BASE}/{h['child']['id']}/revoke", data=json.dumps({'reason': 'superseded'}),
                              content_type='application/json')
            assert r.status_code in (200, 202), r.data[:300]
            approval_id = get_json(r)['data']['approval_id']
            assert _request(app, approval_id).status == 'pending'
            assert _upload(auth_client, h['root']['id'], _crl(h['root_key'], h['root_cert'], entries=[
                (h['child_cert'].serial_number, _seconds_ago(1), x509.ReasonFlags.key_compromise, None)])
            ).status_code == 200
            assert _request(app, approval_id).status == 'approved'
        finally:
            _drop_policy(app, pid)

    def test_no_reason_is_a_permanent_revocation(self, app, auth_client, hierarchy):
        h = hierarchy
        crl = _crl(h['root_key'], h['root_cert'], entries=[
            (h['child_cert'].serial_number, _seconds_ago(1), None, None)])
        assert _upload(auth_client, h['root']['id'], crl).status_code == 200
        child = _get(auth_client, h['child']['id'])
        assert child['status'] == 'Revoked' and child['revoke_reason'] == 'unspecified'
        assert len(_records(app, h['root']['refid'], h['child_cert'].serial_number)) == 1

    @pytest.mark.parametrize('reason', [None, x509.ReasonFlags.key_compromise])
    def test_ocsp_answers_the_child_as_the_served_crl_lists_it(self, app, auth_client, hierarchy, reason):
        """RFC 6960 4.2.1: revocationReason is optional; RFC 5280 5.3.1: unspecified SHOULD NOT be used.
        The parent's responder answers what its served CRL says, a reason only when the entry has one."""
        h = hierarchy
        revoked_at = _seconds_ago(3)
        assert _upload(auth_client, h['root']['id'], _crl(h['root_key'], h['root_cert'], entries=[
            (h['child_cert'].serial_number, revoked_at, reason, None)])).status_code == 200
        from models import CA, db
        from services.ocsp_service import OCSPService
        with app.app_context():
            db.session.expire_all()
            _, status, at, answered = OCSPService._status_for_serial(
                db.session.get(CA, h['root']['id']), h['child_cert'].serial_number)
        assert status == 'revoked' and answered == reason
        assert at.replace(tzinfo=None) == revoked_at.replace(tzinfo=None)

    def test_a_later_crl_without_the_entry_lifts_nothing(self, app, auth_client, hierarchy):
        h = hierarchy
        assert _upload(auth_client, h['root']['id'], _crl(h['root_key'], h['root_cert'], number=1, entries=[
            (h['child_cert'].serial_number, _seconds_ago(1), x509.ReasonFlags.superseded, None)])).status_code == 200
        assert _upload(auth_client, h['root']['id'], _crl(h['root_key'], h['root_cert'], number=2)).status_code == 200
        assert _get(auth_client, h['child']['id'])['status'] == 'Revoked'
        assert _problem(app, h['child']['id']) is not None


class TestHold:

    def test_hold_refuses_then_lifts_then_becomes_permanent(self, app, auth_client, hierarchy):
        h = hierarchy
        serial = h['child_cert'].serial_number
        held_at = _seconds_ago(3)
        r = _upload(auth_client, h['root']['id'], _crl(h['root_key'], h['root_cert'], number=1, entries=[
            (serial, held_at, x509.ReasonFlags.certificate_hold, None)]))
        data = get_json(r)['data']
        assert (data['revoked_cas'], data['held_cas']) == (0, 1)
        child = _get(auth_client, h['child']['id'])
        assert child['on_hold'] is True and child['revoke_reason'] == 'certificateHold'
        assert _parse(child['revoked_at']) == held_at
        assert 'hold' in _problem(app, h['child']['id'])
        assert _issue(auth_client, h['child']['id']).status_code >= 400
        assert _records(app, h['root']['refid'], serial) == []
        assert len(_audits(app, 'ca_held_by_external_crl', h['child']['id'])) == 1

        # The next CRL no longer lists it: issuance comes back
        assert _upload(auth_client, h['root']['id'], _crl(h['root_key'], h['root_cert'], number=2)).status_code == 200
        child = _get(auth_client, h['child']['id'])
        assert child['status'] == 'Active' and child['on_hold'] is False
        assert _problem(app, h['child']['id']) is None
        assert _issue(auth_client, h['child']['id']).status_code in (200, 201)

        # Held again, then revoked for good by a later CRL
        _upload(auth_client, h['root']['id'], _crl(h['root_key'], h['root_cert'], number=3, entries=[
            (serial, held_at, x509.ReasonFlags.certificate_hold, None)]))
        assert _problem(app, h['child']['id']) is not None
        r = _upload(auth_client, h['root']['id'], _crl(h['root_key'], h['root_cert'], number=4, entries=[
            (serial, _seconds_ago(1), x509.ReasonFlags.key_compromise, None)]))
        assert get_json(r)['data']['revoked_cas'] == 1
        child = _get(auth_client, h['child']['id'])
        assert child['status'] == 'Revoked' and child['revoke_reason'] == 'keyCompromise' and child['on_hold'] is False
        assert len(_records(app, h['root']['refid'], serial)) == 1

    def test_a_ca_on_hold_can_be_revoked_for_good_in_ucm(self, app, auth_client, hierarchy):
        """RFC 5280 5.2.4: a hold may become a permanent revocation; the UI offers it (on_hold)."""
        h = hierarchy
        serial = h['child_cert'].serial_number
        _upload(auth_client, h['root']['id'], _crl(h['root_key'], h['root_cert'], entries=[
            (serial, _seconds_ago(1), x509.ReasonFlags.certificate_hold, None)]))
        r = auth_client.post(f"{BASE}/{h['child']['id']}/revoke", data=json.dumps({'reason': 'keyCompromise'}),
                             content_type='application/json')
        assert r.status_code == 200, r.data[:300]
        child = _get(auth_client, h['child']['id'])
        assert child['status'] == 'Revoked' and child['revoke_reason'] == 'keyCompromise'
        assert child['on_hold'] is False
        assert len(_records(app, h['root']['refid'], serial)) == 1
        # The parent's OCSP answers the revocation made in UCM, not the hold the CRL still lists
        from models import CA, db
        from services.ocsp_service import OCSPService
        with app.app_context():
            db.session.expire_all()
            _, status, _, answered = OCSPService._status_for_serial(db.session.get(CA, h['root']['id']), serial)
        assert status == 'revoked' and answered == x509.ReasonFlags.key_compromise

    def test_the_signing_key_of_a_ca_on_hold_is_refused_as_on_hold(self, app, auth_client, hierarchy):
        h = hierarchy
        _upload(auth_client, h['root']['id'], _crl(h['root_key'], h['root_cert'], entries=[
            (h['child_cert'].serial_number, _seconds_ago(1), x509.ReasonFlags.certificate_hold, None)]))
        from models import CA, db
        from services.hsm.ca_key_loader import get_ca_signing_key
        with app.app_context():
            with pytest.raises(ValueError, match='on hold'):
                get_ca_signing_key(db.session.get(CA, h['child']['id']))


class TestWhatTouchesNothing:

    def test_an_old_serial_of_the_ca_leaves_it_intact(self, app, auth_client, hierarchy):
        h = hierarchy
        from models import CA, db
        old_serial = h['child_cert'].serial_number + 1
        with app.app_context():
            # A renewal can leave the column on the previous certificate's serial
            db.session.get(CA, h['child']['id']).serial_number = str(old_serial)
            db.session.commit()
        crl = _crl(h['root_key'], h['root_cert'], entries=[
            (old_serial, _seconds_ago(1), x509.ReasonFlags.key_compromise, None)])
        assert get_json(_upload(auth_client, h['root']['id'], crl))['data']['revoked_cas'] == 0
        assert _get(auth_client, h['child']['id'])['status'] == 'Active'
        assert _problem(app, h['child']['id']) is None

    @pytest.mark.parametrize('flaw', ['signature', 'issuer', 'older'])
    def test_a_refused_crl_touches_no_ca(self, app, auth_client, hierarchy, flaw):
        h = hierarchy
        entries = [(h['child_cert'].serial_number, _seconds_ago(1), x509.ReasonFlags.key_compromise, None)]
        if flaw == 'older':
            assert _upload(auth_client, h['root']['id'], _crl(h['root_key'], h['root_cert'], number=5)).status_code == 200
            crl = _crl(h['root_key'], h['root_cert'], number=6, entries=entries,
                       this_update=datetime.now(timezone.utc) - timedelta(days=2))
        elif flaw == 'signature':
            crl = _crl(_key(), h['root_cert'], entries=entries)
        else:
            other_key = _key()
            crl = _crl(other_key, _ca_cert('494 Someone Else', other_key), entries=entries)
        assert _upload(auth_client, h['root']['id'], crl).status_code >= 400
        assert _get(auth_client, h['child']['id'])['status'] == 'Active'
        assert _records(app, h['root']['refid'], h['child_cert'].serial_number) == []
        assert _audits(app, 'ca_revoked_by_external_crl', h['child']['id']) == []

    def test_remove_from_crl_in_a_base_crl_is_ignored_with_a_warning(self, app, auth_client, hierarchy, caplog):
        h = hierarchy
        crl = _crl(h['root_key'], h['root_cert'], entries=[
            (h['child_cert'].serial_number, _seconds_ago(1), x509.ReasonFlags.remove_from_crl, None)])
        with caplog.at_level(logging.WARNING):
            r = _upload(auth_client, h['root']['id'], crl)
        assert r.status_code == 200
        assert (get_json(r)['data']['revoked_cas'], get_json(r)['data']['held_cas']) == (0, 0)
        assert any('removeFromCRL' in rec.getMessage() for rec in caplog.records if rec.levelno == logging.WARNING)
        assert _get(auth_client, h['child']['id'])['status'] == 'Active'
        assert _problem(app, h['child']['id']) is None


    def test_remove_from_crl_after_a_hold_lifts_it_with_its_audit(self, app, auth_client, hierarchy):
        """In a base CRL the entry is ignored: the CA is no longer listed, so the hold is lifted."""
        h = hierarchy
        serial = h['child_cert'].serial_number
        assert _upload(auth_client, h['root']['id'], _crl(h['root_key'], h['root_cert'], number=1, entries=[
            (serial, _seconds_ago(2), x509.ReasonFlags.certificate_hold, None)])).status_code == 200
        r = _upload(auth_client, h['root']['id'], _crl(h['root_key'], h['root_cert'], number=2, entries=[
            (serial, _seconds_ago(1), x509.ReasonFlags.remove_from_crl, None)]))
        assert r.status_code == 200
        assert get_json(r)['data']['held_cas'] == 0
        assert _get(auth_client, h['child']['id'])['on_hold'] is False
        assert _problem(app, h['child']['id']) is None
        assert len(_audits(app, 'ca_hold_lifted_by_external_crl', h['child']['id'])) == 1


class TestIndirectCrl:
    """RFC 5280 5.3.3: in an indirect CRL an entry belongs to the issuer its certificateIssuer names,
    and the entries after it inherit that issuer; only the CRL issuer's own entries touch its CAs."""

    def _other(self):
        return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f'494 Other issuer {uuid.uuid4().hex[:8]}')])

    @pytest.mark.parametrize('reason', [x509.ReasonFlags.key_compromise, x509.ReasonFlags.certificate_hold])
    def test_an_entry_of_another_issuer_leaves_the_child_intact(self, app, auth_client, hierarchy, reason):
        h = hierarchy
        serial = h['child_cert'].serial_number
        crl = _crl(h['root_key'], h['root_cert'], indirect=True, entries=[
            (serial, _seconds_ago(1), reason, None, self._other())])
        r = _upload(auth_client, h['root']['id'], crl)
        assert r.status_code == 200, r.data[:300]
        assert (get_json(r)['data']['revoked_cas'], get_json(r)['data']['held_cas']) == (0, 0)
        child = _get(auth_client, h['child']['id'])
        assert child['status'] == 'Active' and child['on_hold'] is False
        assert _problem(app, h['child']['id']) is None
        assert _records(app, h['root']['refid'], serial) == []

    def test_ocsp_ignores_an_entry_of_another_issuer(self, app, auth_client, hierarchy):
        h = hierarchy
        crl = _crl(h['root_key'], h['root_cert'], indirect=True, entries=[
            (4242, _seconds_ago(2), x509.ReasonFlags.key_compromise, None, self._other()),
            (4343, _seconds_ago(1), x509.ReasonFlags.key_compromise, None, h['root_cert'].subject)])
        assert _upload(auth_client, h['root']['id'], crl).status_code == 200
        from services.crl import CRLService
        with app.app_context():
            assert CRLService.get_external_revocation(h['root']['id'], 4242) is None
            assert CRLService.get_external_revocation(h['root']['id'], 4343) is not None

    def test_a_following_entry_inherits_the_other_issuer(self, app, auth_client, hierarchy):
        h = hierarchy
        serial = h['child_cert'].serial_number
        crl = _crl(h['root_key'], h['root_cert'], indirect=True, entries=[
            (serial - 1, _seconds_ago(2), x509.ReasonFlags.key_compromise, None, self._other()),
            (serial, _seconds_ago(1), x509.ReasonFlags.key_compromise, None)])
        assert get_json(_upload(auth_client, h['root']['id'], crl))['data']['revoked_cas'] == 0
        assert _get(auth_client, h['child']['id'])['status'] == 'Active'

    def test_an_entry_naming_the_crl_issuer_again_applies(self, app, auth_client, hierarchy):
        h = hierarchy
        serial = h['child_cert'].serial_number
        crl = _crl(h['root_key'], h['root_cert'], indirect=True, entries=[
            (serial, _seconds_ago(2), x509.ReasonFlags.key_compromise, None, self._other()),
            (serial, _seconds_ago(1), x509.ReasonFlags.key_compromise, None, h['root_cert'].subject)])
        assert get_json(_upload(auth_client, h['root']['id'], crl))['data']['revoked_cas'] == 1
        assert _get(auth_client, h['child']['id'])['status'] == 'Revoked'


class TestBelowAndAfter:

    def test_the_signing_key_says_a_revocation_above_before_its_own_hold(self, app, auth_client):
        """Lifting a hold gives nothing back under a revoked CA: the key loader names the revocation."""
        root_key, a_key, b_key = _key(), _key(), _key()
        root_cert = _ca_cert(f'494 R {uuid.uuid4().hex[:8]}', root_key)
        a_cert = _ca_cert(f'494 A {uuid.uuid4().hex[:8]}', a_key, root_cert, root_key)
        b_cert = _ca_cert(f'494 B {uuid.uuid4().hex[:8]}', b_key, a_cert, a_key)
        root, a = _import(auth_client, root_cert), _import(auth_client, a_cert)
        b = _import(auth_client, b_cert, b_key)
        assert _upload(auth_client, root['id'], _crl(root_key, root_cert, entries=[
            (a_cert.serial_number, _seconds_ago(2), x509.ReasonFlags.key_compromise, None)])).status_code == 200
        assert _upload(auth_client, a['id'], _crl(a_key, a_cert, entries=[
            (b_cert.serial_number, _seconds_ago(1), x509.ReasonFlags.certificate_hold, None)])).status_code == 200
        from models import CA, db
        from services.hsm.ca_key_loader import get_ca_signing_key
        with app.app_context():
            with pytest.raises(ValueError, match='is revoked and can no longer sign'):
                get_ca_signing_key(db.session.get(CA, b['id']))

    def test_the_signing_key_of_a_ca_below_a_hold_names_the_hold_above(self, app, auth_client, hierarchy):
        h = hierarchy
        grandchild = self._grandchild(auth_client, h)
        _upload(auth_client, h['root']['id'], _crl(h['root_key'], h['root_cert'], entries=[
            (h['child_cert'].serial_number, _seconds_ago(1), x509.ReasonFlags.certificate_hold, None)]))
        from models import CA, db
        from services.hsm.ca_key_loader import get_ca_signing_key
        with app.app_context():
            with pytest.raises(ValueError, match='or a CA above it is on hold'):
                get_ca_signing_key(db.session.get(CA, grandchild['id']))

    def _grandchild(self, auth_client, h):
        key = _key()
        cert = _ca_cert(f'494 Issuing {uuid.uuid4().hex[:8]}', key, h['child_cert'], h['child_key'])
        return _import(auth_client, cert, key)

    @pytest.mark.parametrize('reason', [x509.ReasonFlags.key_compromise, x509.ReasonFlags.certificate_hold])
    def test_a_grandchild_is_refused_by_the_existing_chain_rule(self, app, auth_client, hierarchy, reason):
        h = hierarchy
        grandchild = self._grandchild(auth_client, h)
        assert _problem(app, grandchild['id']) is None
        _upload(auth_client, h['root']['id'], _crl(h['root_key'], h['root_cert'], entries=[
            (h['child_cert'].serial_number, _seconds_ago(1), reason, None)]))
        held = reason == x509.ReasonFlags.certificate_hold
        assert _problem(app, grandchild['id']) == ('A CA above this one is on hold' if held
                                                   else 'A CA above this one is revoked')
        assert _issue(auth_client, grandchild['id']).status_code >= 400
        data = _get(auth_client, grandchild['id'])
        assert data['revoked_in_chain'] is True and data['on_hold_in_chain'] is held
        from models import CA, db
        with app.app_context():
            assert db.session.get(CA, grandchild['id']).revoked_in_chain is True

    def test_a_child_imported_after_the_crl_arrives_revoked(self, app, auth_client):
        root_key = _key()
        root_cert = _ca_cert(f'494 Late Root {uuid.uuid4().hex[:8]}', root_key)
        root = _import(auth_client, root_cert)
        child_key = _key()
        child_cert = _ca_cert(f'494 Late Sub {uuid.uuid4().hex[:8]}', child_key, root_cert, root_key)
        revoked_at = _seconds_ago(2)
        assert _upload(auth_client, root['id'], _crl(root_key, root_cert, entries=[
            (child_cert.serial_number, revoked_at, x509.ReasonFlags.ca_compromise, None)])).status_code == 200
        child = _import(auth_client, child_cert, child_key)
        assert child['status'] == 'Revoked' and child['revoke_reason'] == 'cACompromise'
        assert _parse(child['revoked_at']) == revoked_at
        assert _problem(app, child['id']) is not None
        assert len(_records(app, root['refid'], child_cert.serial_number)) == 1

    def test_a_child_imported_while_on_hold_is_refused(self, app, auth_client):
        root_key = _key()
        root_cert = _ca_cert(f'494 Late Hold Root {uuid.uuid4().hex[:8]}', root_key)
        root = _import(auth_client, root_cert)
        child_key = _key()
        child_cert = _ca_cert(f'494 Late Hold Sub {uuid.uuid4().hex[:8]}', child_key, root_cert, root_key)
        assert _upload(auth_client, root['id'], _crl(root_key, root_cert, entries=[
            (child_cert.serial_number, _seconds_ago(2), x509.ReasonFlags.certificate_hold, None)])).status_code == 200
        child = _import(auth_client, child_cert, child_key)
        assert child['on_hold'] is True
        assert _problem(app, child['id']) is not None
        assert _records(app, root['refid'], child_cert.serial_number) == []


class TestTwinRecord:

    def test_a_crl_installed_on_the_twin_revokes_the_child(self, app, auth_client, hierarchy):
        h = hierarchy
        from models import CA, db
        with app.app_context():
            first = db.session.get(CA, h['root']['id'])
            twin = CA(refid=f'494-twin-{uuid.uuid4().hex[:10]}', descr=f'{first.descr} twin', serial=0,
                      prv=None, crt=first.crt, subject=first.subject, issuer=first.issuer,
                      ocsp_enabled=True, cdp_enabled=True)
            db.session.add(twin)
            db.session.commit()
            twin_id = twin.id
        crl = _crl(h['root_key'], h['root_cert'], entries=[
            (h['child_cert'].serial_number, _seconds_ago(1), x509.ReasonFlags.key_compromise, None)])
        r = _upload(auth_client, twin_id, crl)
        assert r.status_code == 200, r.data[:300]
        assert get_json(r)['data']['revoked_cas'] == 1
        assert _get(auth_client, h['child']['id'])['status'] == 'Revoked'
        assert _problem(app, h['child']['id']) is not None


class TestHighAvailability:

    def test_a_crl_installed_by_another_node_lifts_the_hold_here(self, app, auth_client, hierarchy):
        """The entries cached by this process belong to one CRL row: a newer row, written by any
        node, is read from the database at the next issuance."""
        h = hierarchy
        from services.crl import external
        _upload(auth_client, h['root']['id'], _crl(h['root_key'], h['root_cert'], number=1, entries=[
            (h['child_cert'].serial_number, _seconds_ago(1), x509.ReasonFlags.certificate_hold, None)]))
        assert _problem(app, h['child']['id']) is not None
        with external._ENTRY_CACHE_GUARD:
            stale = external._ENTRY_CACHE.get(h['root']['id'])
        assert stale is not None
        _upload(auth_client, h['root']['id'], _crl(h['root_key'], h['root_cert'], number=2))
        # This process never saw the second upload: its cache still holds the first CRL
        with external._ENTRY_CACHE_GUARD:
            external._ENTRY_CACHE[h['root']['id']] = stale
        assert _problem(app, h['child']['id']) is None


class TestCertificateInstall:

    def test_a_certificate_installed_after_the_crl_revoked_it_arrives_revoked(self, app, auth_client, hierarchy):
        """The renewal of a sub-CA under an offline root (#298): the certificate POSTed to the CA was
        already revoked for good by the root's served CRL, so the CA comes out revoked."""
        h = hierarchy
        renewed = _ca_cert(h['child_cert'].subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value,
                           h['child_key'], h['root_cert'], h['root_key'], days_ago=0)
        revoked_at = _seconds_ago(4)
        r = _upload(auth_client, h['root']['id'], _crl(h['root_key'], h['root_cert'], entries=[
            (renewed.serial_number, revoked_at, x509.ReasonFlags.key_compromise, None)]))
        assert get_json(r)['data']['revoked_cas'] == 0  # not the CA's certificate yet
        r = auth_client.post(f"{BASE}/{h['child']['id']}/certificate",
                             data=json.dumps({'pem_content': _pem(renewed)}), content_type='application/json')
        assert r.status_code == 200, r.data[:400]
        assert get_json(r)['data']['status'] == 'Revoked'
        child = _get(auth_client, h['child']['id'])
        assert child['status'] == 'Revoked' and child['revoke_reason'] == 'keyCompromise'
        assert _parse(child['revoked_at']) == revoked_at
        assert _problem(app, h['child']['id']) is not None
        assert _issue(auth_client, h['child']['id']).status_code >= 400
        assert len(_records(app, h['root']['refid'], renewed.serial_number)) == 1


class TestCost:

    def _queries(self, app, fn):
        from sqlalchemy import event
        from models import db
        from tests.own_thread import on_this_thread
        seen = []

        @on_this_thread
        def hook(conn, cursor, statement, *a):
            seen.append(statement)
        with app.app_context():
            event.listen(db.engine, 'before_cursor_execute', hook)
            try:
                fn()
            finally:
                event.remove(db.engine, 'before_cursor_execute', hook)
        return len(seen)

    def test_the_ca_list_does_not_pay_per_ca_for_an_external_crl(self, app, auth_client, hierarchy):
        """Once a CRL is uploaded, listing the CAs costs the same whatever their number: the issuer's
        latest CRL is looked up once per issuer, and not at all for an issuer that serves none."""
        h = hierarchy
        assert _upload(auth_client, h['root']['id'], _crl(h['root_key'], h['root_cert'])).status_code == 200

        def listing():
            assert auth_client.get(BASE).status_code == 200
        small = self._queries(app, listing)
        for i in range(6):
            key = _key()
            _import(auth_client, _ca_cert(f'494 Sibling {i} {uuid.uuid4().hex[:6]}', key,
                                          h['root_cert'], h['root_key']), key)
            other_key = _key()
            other_root = _ca_cert(f'494 Other Root {i} {uuid.uuid4().hex[:6]}', other_key)
            _import(auth_client, other_root)
            leaf_key = _key()
            _import(auth_client, _ca_cert(f'494 Other Sub {i} {uuid.uuid4().hex[:6]}', leaf_key,
                                          other_root, other_key), leaf_key)
        big = self._queries(app, listing)
        assert big <= small + 4, (small, big)


def _revoked_root_and_child(auth_client, reason=x509.ReasonFlags.key_compromise):
    """A key-less root whose served CRL already lists a child CA certificate UCM does not hold yet."""
    root_key = _key()
    root_cert = _ca_cert(f'494 Path Root {uuid.uuid4().hex[:8]}', root_key)
    root = _import(auth_client, root_cert)
    child_key = _key()
    child_cert = _ca_cert(f'494 Path Sub {uuid.uuid4().hex[:8]}', child_key, root_cert, root_key)
    revoked_at = _seconds_ago(2)
    assert _upload(auth_client, root['id'], _crl(root_key, root_cert, entries=[
        (child_cert.serial_number, revoked_at, reason, None)])).status_code == 200
    return root, child_cert, child_key, revoked_at


def _stored_revoked(app, refid):
    from models import CA, db
    with app.app_context():
        db.session.expire_all()
        row = CA.query.filter_by(refid=refid).one()
        return bool(row.revoked), row.revoke_reason, row.id


def _raw_ca(app, cert, key, caref):
    """A CA row inserted as is: no import step applies what the issuer revoked."""
    import base64
    from models import CA, db
    from utils.key_codec import store_pem_bytes
    with app.app_context():
        row = CA(refid=f'494-raw-{uuid.uuid4().hex[:10]}', descr=f'494 raw {uuid.uuid4().hex[:6]}',
                 serial=0, crt=base64.b64encode(_pem(cert).encode()).decode(),
                 prv=store_pem_bytes(base64.b64encode(_key_pem(key).encode()).decode()),
                 subject=cert.subject.rfc4514_string(), issuer=cert.issuer.rfc4514_string(),
                 serial_number=str(cert.serial_number), caref=caref)
        db.session.add(row)
        db.session.commit()
        return row.id


class TestOtherImporters:
    """Every route that creates a CA from a certificate applies what the issuer already revoked."""

    def test_the_opnsense_route_imports_the_child_revoked(self, app, auth_client, monkeypatch):
        import base64
        from api.v2 import import_opnsense
        from tests.test_opnsense_import import _Session
        root, child_cert, child_key, revoked_at = _revoked_root_and_child(auth_client)
        refid = uuid.uuid4().hex[:13]
        row = {'uuid': str(uuid.uuid4()), 'refid': refid, 'descr': f'494 opn {refid}', 'serial': '1',
               'crt': base64.b64encode(_pem(child_cert).encode()).decode(),
               'prv': base64.b64encode(_key_pem(child_key).encode()).decode()}
        monkeypatch.setattr(import_opnsense, 'create_session', lambda verify_ssl=True: _Session([row], []))
        r = auth_client.post('/api/v2/import/opnsense/import', json={
            'host': '192.0.2.10', 'port': 443, 'api_key': 'k', 'api_secret': 's',
            'verify_ssl': False, 'items': []})
        assert r.status_code == 200, r.data[:400]
        revoked, reason, ca_id = _stored_revoked(app, refid)
        assert (revoked, reason) == (True, 'keyCompromise')
        assert len(_records(app, root['refid'], child_cert.serial_number)) == 1
        assert _parse(_get(auth_client, ca_id)['revoked_at']) == revoked_at

    def test_the_opnsense_service_imports_the_child_revoked(self, app, auth_client):
        import base64
        from models import CA, db
        from services.opnsense import importer
        root, child_cert, child_key, _ = _revoked_root_and_child(auth_client, x509.ReasonFlags.ca_compromise)
        refid = uuid.uuid4().hex[:13]
        with app.app_context():
            stats = importer.ImportMixin().import_cas([{
                'refid': refid, 'descr': f'494 opn svc {refid}', 'is_root': False,
                'crt': base64.b64encode(_pem(child_cert).encode()).decode(),
                'subject': child_cert.subject.rfc4514_string(), 'issuer': child_cert.issuer.rfc4514_string()}])
            assert stats['imported'] == 1, stats
        try:
            revoked, reason, _ = _stored_revoked(app, refid)
            assert (revoked, reason) == (True, 'cACompromise')
            assert len(_records(app, root['refid'], child_cert.serial_number)) == 1
        finally:
            with app.app_context():
                CA.query.filter_by(refid=refid).delete()
                db.session.commit()

    def test_a_ca_stored_by_a_path_that_applies_nothing_cannot_sign(self, app, auth_client):
        """The issuance guard reads the issuer's served CRL itself: a CA row written without the
        import step (direct insert here) is still refused, and so is a CA below it."""
        from models import CA, db
        from services.hsm.ca_key_loader import get_ca_signing_key
        root, child_cert, child_key, _ = _revoked_root_and_child(auth_client)
        grand_key = _key()
        grand_cert = _ca_cert(f'494 Path Grand {uuid.uuid4().hex[:8]}', grand_key, child_cert, child_key)
        ids = [_raw_ca(app, child_cert, child_key, root['refid'])]
        ids.append(_raw_ca(app, grand_cert, grand_key, _get(auth_client, ids[0])['refid']))
        assert _records(app, root['refid'], child_cert.serial_number) == []
        assert _problem(app, ids[0]) == 'CA is revoked'
        assert _problem(app, ids[1]) == 'A CA above this one is revoked'
        with app.app_context():
            for ca_id in ids:
                with pytest.raises(ValueError):
                    get_ca_signing_key(db.session.get(CA, ca_id))
        assert _issue(auth_client, ids[0]).status_code >= 400
        assert _get(auth_client, ids[0])['status'] == 'Revoked'
        # Revoking it again in UCM records what the CRL says, not a second date
        r = auth_client.post(f'{BASE}/{ids[0]}/revoke', data=json.dumps({'reason': 'superseded'}),
                             content_type='application/json')
        assert r.status_code == 409, r.data[:300]
        records = _records(app, root['refid'], child_cert.serial_number)
        assert len(records) == 1 and records[0].revoke_reason == 'keyCompromise'

    def test_a_revocation_policy_does_not_queue_a_ca_its_issuer_crl_revoked(self, app, auth_client, create_user):
        from tests.test_approval_revoke_renew import _drop_policy, _login, _policy
        root, child_cert, child_key, _ = _revoked_root_and_child(auth_client)
        ca_id = _raw_ca(app, child_cert, child_key, root['refid'])
        pid = _policy(app, root['id'], f'494-rv-{uuid.uuid4().hex[:6]}', ['revocation'])
        try:
            operator, _ = _login(app, create_user)
            r = operator.post(f'{BASE}/{ca_id}/revoke', data=json.dumps({'reason': 'superseded'}),
                              content_type='application/json')
            assert r.status_code == 409, r.data[:300]
            assert _stored_revoked(app, _get(auth_client, ca_id)['refid'])[:2] == (True, 'keyCompromise')
        finally:
            _drop_policy(app, pid)


def test_the_picker_list_of_an_unreadable_ca_says_its_hold(app):
    """A CA the caller may issue from but not read (#464) still tells a hold from a revocation."""
    from tests.ca_scope_support import World
    world = World(app)
    try:
        ca_id = world.ca()
        user = world.user(custom_role=world.role(scoped=['write:certificates'], ca_ids=[ca_id]))
        client, _ = world.login(user)
        r = client.get('/api/v2/cas?for=write:certificates&per_page=100')
        assert r.status_code == 200, r.data[:300]
        row = next(c for c in r.get_json()['data'] if c['id'] == ca_id)
        assert 'subject' not in row                       # the reduced picker shape
        assert {'on_hold', 'on_hold_in_chain'} <= set(row)
    finally:
        world.clean()
