"""SSH validity without a ceiling of policy (#497): the CA's max_ttl is the policy, a
request beyond it is refused, and an SSH CA with max_ttl 0 may sign without expiry."""
import shutil
import subprocess
import time
from datetime import datetime, timedelta, timezone

import pytest
from cryptography.hazmat.primitives.asymmetric import ed25519
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat
from cryptography.hazmat.primitives.serialization import ssh as ssh_ser

from tests.ssh_cleanup import ssh_rows_stay_in_their_module  # noqa: F401
from tests.test_ssh import _generate_test_ssh_key, post_json, put_json

YEAR = 365 * 86400
ALL_ONES = 0xFFFFFFFFFFFFFFFF


def _iso(delta):
    return (datetime.now(timezone.utc) + delta).strftime('%Y-%m-%dT%H:%M:%SZ')


def _ca(auth_client, ca_type='host', **extra):
    r = post_json(auth_client, '/api/v2/ssh/cas', {
        'descr': f'497 {ca_type} CA', 'ca_type': ca_type, 'key_type': 'ed25519',
        'allow_any_principal': True, **extra})
    assert r.status_code == 201, r.data
    return r.get_json()['data']


def _sign(auth_client, ca, **extra):
    return post_json(auth_client, '/api/v2/ssh/certificates', {
        'ca_id': ca['id'], 'public_key': _generate_test_ssh_key(),
        'cert_type': ca['ca_type'], 'principals': ['srv.example.test'], **extra})


def _generate(auth_client, ca, **extra):
    return post_json(auth_client, '/api/v2/ssh/certificates/generate', {
        'ca_id': ca['id'], 'key_type': 'ed25519',
        'cert_type': ca['ca_type'], 'principals': ['srv.example.test'], **extra})


def _krl_query(tmp_path, krl, certificate):
    """What ``ssh-keygen -Q`` says of *certificate* against *krl*, as sshd's RevokedKeys reads it."""
    (tmp_path / 'krl').write_bytes(krl)
    (tmp_path / 'id-cert.pub').write_text(certificate)
    return subprocess.run(['ssh-keygen', '-Q', '-f', str(tmp_path / 'krl'), str(tmp_path / 'id-cert.pub')],
                          capture_output=True, text=True, timeout=30).stdout


def _valid_before(cert):
    return ssh_ser.load_ssh_public_identity(cert['certificate'].encode()).valid_before


class TestMaxTtlIsThePolicy:
    def test_a_24_year_range_under_a_100_year_host_ca_is_issued_to_the_second(self, auth_client):
        ca = _ca(auth_client, max_ttl=100 * YEAR)
        end = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(days=24 * 365)
        r = _sign(auth_client, ca, valid_to=end.strftime('%Y-%m-%dT%H:%M:%SZ'))
        assert r.status_code == 201, r.data
        assert _valid_before(r.get_json()['data']) == int(end.timestamp())

    def test_a_range_beyond_max_ttl_is_refused(self, auth_client):
        ca = _ca(auth_client, max_ttl=20 * YEAR)
        r = _sign(auth_client, ca, valid_to=_iso(timedelta(days=24 * 365)))
        assert r.status_code == 400 and 'max_ttl' in r.get_json()['message']

    @pytest.mark.parametrize('issue', [_sign, _generate])
    def test_an_explicit_duration_beyond_max_ttl_is_refused(self, auth_client, issue):
        ca = _ca(auth_client, max_ttl=3600, default_ttl=1800)
        r = issue(auth_client, ca, validity_seconds=7200)
        assert r.status_code == 400 and 'max_ttl' in r.get_json()['message']

    def test_the_default_of_an_existing_ca_beyond_max_ttl_is_brought_down(self, app, auth_client):
        ca = _ca(auth_client, max_ttl=3600, default_ttl=1800)
        from models import db
        from models.ssh import SSHCertificateAuthority
        with app.app_context():  # a CA saved before the rule
            db.session.get(SSHCertificateAuthority, ca['id']).default_ttl = 86400
            db.session.commit()
        r = _sign(auth_client, ca)
        assert r.status_code == 201, r.data
        assert _valid_before(r.get_json()['data']) <= int(time.time()) + 3600 + 1

    @pytest.mark.parametrize('save', ['create', 'update'])
    def test_a_default_beyond_max_ttl_is_refused_when_saved(self, auth_client, save):
        if save == 'create':
            r = post_json(auth_client, '/api/v2/ssh/cas', {
                'descr': '497 bad CA', 'ca_type': 'user', 'key_type': 'ed25519',
                'allow_any_principal': True, 'default_ttl': '2d', 'max_ttl': '1d'})
        else:
            ca = _ca(auth_client, ca_type='user', max_ttl='7d', default_ttl='1d')
            r = put_json(auth_client, f'/api/v2/ssh/cas/{ca["id"]}', {'default_ttl': '8d'})
        assert r.status_code == 400 and 'max_ttl' in r.get_json()['message']

    @pytest.mark.parametrize('ca_type,type_default', [('user', 86400), ('host', YEAR)])
    def test_a_max_ttl_alone_brings_the_type_default_within_it(self, auth_client, ca_type, type_default):
        short = _ca(auth_client, ca_type=ca_type, max_ttl=3600)
        assert (short['max_ttl'], short['default_ttl']) == (3600, 3600)
        wide = _ca(auth_client, ca_type=ca_type, max_ttl=100 * YEAR)
        assert (wide['max_ttl'], wide['default_ttl']) == (100 * YEAR, type_default)

    def test_a_100_year_max_ttl_is_kept(self, auth_client):
        ca = _ca(auth_client, max_ttl='100y', default_ttl='30y')
        assert (ca['max_ttl'], ca['default_ttl']) == (100 * YEAR, 30 * YEAR)
        r = _sign(auth_client, ca)
        assert r.status_code == 201, r.data
        assert abs(_valid_before(r.get_json()['data']) - (int(time.time()) + 30 * YEAR)) <= 5


class TestTechnicalBounds:
    @pytest.mark.parametrize('issue', [_sign, _generate])
    @pytest.mark.parametrize('fields', [
        {'validity_seconds': 2 ** 63 - 1},
        {'validity_seconds': 10 ** 7 * 86400},
        {'validity_seconds': 1e400},
        {'valid_to': '9999-12-31T23:59:59Z'},
        {'valid_to': '9999-12-31T23:59:59-05:00'},
        {'valid_from': '9999-12-30T00:00:00Z', 'valid_to': '9999-12-31T23:59:59Z'},
    ])
    def test_an_end_at_or_past_9999_is_a_400(self, auth_client, issue, fields):
        ca = _ca(auth_client)
        r = issue(auth_client, ca, **fields)
        assert r.status_code == 400, r.data

    def test_an_end_just_before_9999_is_issued(self, auth_client):
        ca = _ca(auth_client)
        r = _sign(auth_client, ca, valid_to='9999-12-31T23:59:58Z')
        assert r.status_code == 201, r.data
        assert r.get_json()['data']['no_expiry'] is False


class TestNoExpiry:
    @pytest.mark.parametrize('issue', [_sign, _generate])
    def test_max_ttl_0_signs_all_ones(self, app, auth_client, issue):
        ca = _ca(auth_client, ca_type='user')
        r = issue(auth_client, ca, no_expiry=True)
        assert r.status_code == 201, r.data
        cert = r.get_json()['data']
        assert _valid_before(cert) == ALL_ONES
        assert cert['no_expiry'] is True and cert['valid_to'].startswith('9999-12-31T23:59:59')
        listed = auth_client.get(f'/api/v2/ssh/certificates?ca_id={ca["id"]}').get_json()['data']
        assert [c['no_expiry'] for c in listed if c['id'] == cert['id']] == [True]
        assert auth_client.get(f'/api/v2/ssh/certificates/{cert["id"]}').get_json()['data']['status'] == 'valid'
        from models import AuditLog
        with app.app_context():
            entry = AuditLog.query.filter_by(resource_type='ssh_certificate', resource_id=str(cert['id'])).order_by(AuditLog.id.desc()).first()
            assert 'without expiry' in entry.details

    def test_a_ca_with_max_ttl_refuses_it(self, auth_client):
        ca = _ca(auth_client, max_ttl=100 * YEAR)
        r = _sign(auth_client, ca, no_expiry=True)
        assert r.status_code == 400 and 'max_ttl' in r.get_json()['message']

    @pytest.mark.parametrize('fields', [{'validity_seconds': 3600}, {'valid_to': '2099-01-01T00:00:00Z'},
                                        {'no_expiry': 'yes'}])
    def test_it_takes_no_duration_and_is_a_boolean(self, auth_client, fields):
        ca = _ca(auth_client)
        r = _sign(auth_client, ca, **({'no_expiry': True} | fields))
        assert r.status_code == 400, r.data

    @pytest.mark.skipif(not shutil.which('ssh-keygen'), reason='ssh-keygen not available')
    def test_revoke_then_delete_and_the_krl(self, app, auth_client, tmp_path):
        ca = _ca(auth_client, ca_type='user')
        cert = _sign(auth_client, ca, no_expiry=True).get_json()['data']
        refused = auth_client.delete(f'/api/v2/ssh/certificates/{cert["id"]}')
        assert refused.status_code == 409
        message = refused.get_json()['message']
        assert 'Revoke it first' in message and '9999' not in message
        assert post_json(auth_client, f'/api/v2/ssh/certificates/{cert["id"]}/revoke',
                         {'reason': 'test'}).status_code == 200
        krl = auth_client.get(f'/api/v2/ssh/cas/{ca["id"]}/krl')
        assert krl.status_code == 200 and krl.data
        assert auth_client.delete(f'/api/v2/ssh/certificates/{cert["id"]}').status_code == 204
        # Deleted, it stays revoked: nothing else would ever end it
        krl = auth_client.get(f'/api/v2/ssh/cas/{ca["id"]}/krl')
        assert krl.status_code == 200 and 'REVOKED' in _krl_query(tmp_path, krl.data, cert['certificate'])
        assert auth_client.delete(f'/api/v2/ssh/cas/{ca["id"]}').status_code in (200, 204)
        from models.ssh import SSHRevocationTombstone
        with app.app_context():
            assert SSHRevocationTombstone.query.filter_by(ssh_ca_id=ca['id']).count() == 0


class TestDecodeAndImport:
    @staticmethod
    def _imported_ca_and_cert(auth_client, valid_before):
        key = ed25519.Ed25519PrivateKey.generate()
        pem = key.private_bytes(Encoding.PEM, PrivateFormat.OpenSSH, NoEncryption()).decode()
        r = post_json(auth_client, '/api/v2/ssh/cas/import', {
            'private_key': pem, 'descr': '497 import CA', 'ca_type': 'user', 'allow_any_principal': True})
        assert r.status_code == 201, r.data
        subject = ed25519.Ed25519PrivateKey.generate().public_key()
        # What ssh-keygen -s signs without -V: valid from 0, valid before all-1s
        cert = (ssh_ser.SSHCertificateBuilder().public_key(subject).serial(7)
                .type(ssh_ser.SSHCertificateType.USER).key_id(b'forever')
                .valid_principals([b'alice']).valid_after(0).valid_before(valid_before).sign(key))
        return r.get_json()['data'], cert.public_bytes().decode()

    @pytest.mark.parametrize('valid_before', [ALL_ONES, 253402300800, 2 ** 40])
    def test_a_certificate_without_end_decodes_and_imports(self, auth_client, valid_before):
        ca, text = self._imported_ca_and_cert(auth_client, valid_before)
        decoded = post_json(auth_client, '/api/v2/ssh/certificates/verify', {'certificate': text})
        assert decoded.status_code == 200, decoded.data
        assert decoded.get_json()['data']['valid_to'].startswith('9999-12-31T23:59:59')
        imported = post_json(auth_client, '/api/v2/ssh/certificates/import',
                             {'certificate': text, 'ssh_ca_id': ca['id']})
        assert imported.status_code == 201, imported.data
        assert imported.get_json()['data']['no_expiry'] is True


class TestATombstoneKeepsGuarding:
    """A deleted revoked certificate without expiry stays in the KRL: no certificate UCM issues or
    imports may bear what that KRL line revokes, and the refusal names no expiry to wait for."""

    @staticmethod
    def _ca_with_key(auth_client):
        key = ed25519.Ed25519PrivateKey.generate()
        pem = key.private_bytes(Encoding.PEM, PrivateFormat.OpenSSH, NoEncryption()).decode()
        r = post_json(auth_client, '/api/v2/ssh/cas/import', {
            'private_key': pem, 'descr': '497 tombstone CA', 'ca_type': 'user',
            'allow_any_principal': True, 'allow_custom_key_id': True})
        assert r.status_code == 201, r.data
        return r.get_json()['data'], key

    @staticmethod
    def _forever(key, serial, key_id):
        subject = ed25519.Ed25519PrivateKey.generate().public_key()
        cert = (ssh_ser.SSHCertificateBuilder().public_key(subject).serial(serial)
                .type(ssh_ser.SSHCertificateType.USER).key_id(key_id.encode())
                .valid_principals([b'alice']).valid_after(0).valid_before(ALL_ONES).sign(key))
        return cert.public_bytes().decode()

    @staticmethod
    def _finite(key, key_id):
        subject = ed25519.Ed25519PrivateKey.generate().public_key()
        cert = (ssh_ser.SSHCertificateBuilder().public_key(subject).serial(0)
                .type(ssh_ser.SSHCertificateType.USER).key_id(key_id.encode())
                .valid_principals([b'alice']).valid_after(0).valid_before(int(time.time()) + YEAR).sign(key))
        return cert.public_bytes().decode()

    @staticmethod
    def _import(auth_client, ca, text):
        r = post_json(auth_client, '/api/v2/ssh/certificates/import', {'certificate': text, 'ssh_ca_id': ca['id']})
        assert r.status_code == 201, r.data
        return r.get_json()['data']['id']

    def test_every_finite_bearer_to_wait_for_is_named(self, app, auth_client):
        ca, key = self._ca_with_key(auth_client)
        first = self._import(auth_client, ca, self._finite(key, 'twice-497'))
        # A second finite serial 0 bearer, as an upgrade from 2.x or a restore leaves one
        import uuid
        from models import db
        from models.ssh import SSHCertificate
        with app.app_context():
            row = db.session.get(SSHCertificate, first)
            twin = SSHCertificate(**{c.name: getattr(row, c.name) for c in SSHCertificate.__table__.columns
                                     if c.name not in ('id', 'refid')})
            twin.refid = str(uuid.uuid4())
            db.session.add(twin)
            db.session.commit()
            second = twin.id
        assert post_json(auth_client, f'/api/v2/ssh/certificates/{first}/revoke',
                         {'reason': 'test'}).status_code == 200
        r = _sign(auth_client, ca, key_id='twice-497')
        assert r.status_code == 400, r.data
        message = r.get_json()['message']
        assert f'delete certificates #{first}, #{second} once they have expired' in message, message

    @pytest.mark.parametrize('forever_deleted', [False, True])
    def test_no_expiry_to_wait_for_while_another_bearer_never_ends(self, app, auth_client, forever_deleted):
        # The oldest revoked bearer ends, but another bearer, or its tombstone, never does
        ca, key = self._ca_with_key(auth_client)
        finite = self._import(auth_client, ca, self._finite(key, 'both-497'))
        # A second serial 0 bearer, as an upgrade from 2.x or a restore leaves one
        import uuid
        from models import db
        from models.ssh import SSHCertificate
        with app.app_context():
            row = db.session.get(SSHCertificate, finite)
            twin = SSHCertificate(**{c.name: getattr(row, c.name) for c in SSHCertificate.__table__.columns
                                     if c.name not in ('id', 'refid')})
            twin.refid, twin.valid_to = str(uuid.uuid4()), datetime(9999, 12, 31, 23, 59, 59)
            db.session.add(twin)
            db.session.commit()
            forever = twin.id
        assert post_json(auth_client, f'/api/v2/ssh/certificates/{forever}/revoke',
                         {'reason': 'test'}).status_code == 200
        assert auth_client.get(f'/api/v2/ssh/certificates/{finite}').get_json()['data']['revoked'] is True
        if forever_deleted:
            assert auth_client.delete(f'/api/v2/ssh/certificates/{forever}').status_code == 204
        for r in (_sign(auth_client, ca, key_id='both-497'),
                  post_json(auth_client, '/api/v2/ssh/certificates/import',
                            {'certificate': self._forever(key, 5, 'both-497'), 'ssh_ca_id': ca['id']})):
            assert r.status_code == 400, r.data
            message = r.get_json()['message']
            assert "revokes key ID 'both-497' for good" in message and 'once it has expired' not in message

    @staticmethod
    def _import_revoke_delete(auth_client, ca, text):
        imported = post_json(auth_client, '/api/v2/ssh/certificates/import',
                             {'certificate': text, 'ssh_ca_id': ca['id']})
        assert imported.status_code == 201, imported.data
        cert_id = imported.get_json()['data']['id']
        assert post_json(auth_client, f'/api/v2/ssh/certificates/{cert_id}/revoke',
                         {'reason': 'test'}).status_code == 200
        return cert_id

    def test_the_key_id_of_a_deleted_serial_0_certificate_stays_refused(self, auth_client):
        ca, key = self._ca_with_key(auth_client)
        cert_id = self._import_revoke_delete(auth_client, ca, self._forever(key, 0, 'alice-497'))
        before = _sign(auth_client, ca, key_id='alice-497')
        assert before.status_code == 400, before.data
        assert 'once it has expired' not in before.get_json()['message']
        assert auth_client.delete(f'/api/v2/ssh/certificates/{cert_id}').status_code == 204
        signed = _sign(auth_client, ca, key_id='alice-497')
        assert signed.status_code == 400, signed.data
        message = signed.get_json()['message']
        assert "revokes key ID 'alice-497'" in message and 'once it has expired' not in message
        again = post_json(auth_client, '/api/v2/ssh/certificates/import',
                          {'certificate': self._forever(key, 0, 'alice-497'), 'ssh_ca_id': ca['id']})
        assert again.status_code == 400, again.data
        assert 'once it has expired' not in again.get_json()['message']

    def test_the_serial_of_a_deleted_certificate_cannot_be_imported_again(self, auth_client):
        ca, key = self._ca_with_key(auth_client)
        text = self._forever(key, 7, 'serial-7')
        cert_id = self._import_revoke_delete(auth_client, ca, text)
        assert auth_client.delete(f'/api/v2/ssh/certificates/{cert_id}').status_code == 204
        again = post_json(auth_client, '/api/v2/ssh/certificates/import',
                          {'certificate': text, 'ssh_ca_id': ca['id']})
        assert again.status_code == 400, again.data
        assert 'serial 7' in again.get_json()['message']
        # A serial of no tombstone still imports
        other = post_json(auth_client, '/api/v2/ssh/certificates/import',
                          {'certificate': self._forever(key, 8, 'serial-8'), 'ssh_ca_id': ca['id']})
        assert other.status_code == 201, other.data
