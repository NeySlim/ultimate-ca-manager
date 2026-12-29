"""Another certificate still valid of a compromised CA key, issued by a CA held here with its key: every door
attaches it, so that it can be revoked, and nothing ever serves it. On SQLite and on PostgreSQL."""
import base64
import uuid
from datetime import timedelta
from types import SimpleNamespace

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes

from models import CA, RevokedSerial, db
from models.ca_cross_certificate import CACrossCertificate
from models.compromised_key import CompromisedKeyRecord
from services.ca import list_prefetch
from services.ca.cross_certs import attach_certificate
from services.compromised_keys import PROBLEM_TYPE, compromised_among
from services.crl import CRLService
from services.import_service import ImportConflict, attach_to_revoke
from services.smart_import.importer import SmartImporter
from tests.conftest import get_json
from tests.test_cross_import_opnsense import _row, _run
from tests.test_revocation_external_crl_ca import BASE, _import, _key, _pem
from tests.test_revocation_external_crl_ca import _ca_cert as _long_ca_cert
from utils.datetime_utils import utc_now

pytestmark = pytest.mark.usefixtures('drop_new_users', 'drop_new_cas_and_certificates')


def _ca_cert(*args, days=None, **kwargs):
    """As the CRL tests make it, ending *days* after its start when given."""
    cert = _long_ca_cert(*args, **kwargs)
    if days is None:
        return cert
    builder = (x509.CertificateBuilder().subject_name(cert.subject).issuer_name(cert.issuer)
               .public_key(cert.public_key()).serial_number(cert.serial_number)
               .not_valid_before(cert.not_valid_before_utc)
               .not_valid_after(cert.not_valid_before_utc + timedelta(days=days)))
    for extension in cert.extensions:
        builder = builder.add_extension(extension.value, extension.critical)
    return builder.sign(args[3], hashes.SHA256())


@pytest.fixture
def root(auth_client):
    key = _key()
    cert = _ca_cert(f'Left Root {uuid.uuid4().hex[:8]}', key)
    return dict(_import(auth_client, cert, key), key=key, cert=cert)


def _held(client, root, self_signed):
    key, cn = _key(), f'Left Sub {uuid.uuid4().hex[:8]}'
    issuer = () if self_signed else (root['cert'], root['key'])
    cert = _ca_cert(cn, key, *issuer, days_ago=30)
    ca = _import(client, cert, key)
    other = _ca_cert(cn, key, root['cert'], root['key'], days_ago=60)
    return SimpleNamespace(id=ca['id'], key=key, cn=cn, cert=cert, other=other)


@pytest.fixture(params=['intermediate', 'root'])
def exposed(request, auth_client, root):
    """A CA whose key is out, and ``other``, the certificate its key had before from the held root."""
    ca = _held(auth_client, root, request.param == 'root')
    if request.param == 'intermediate':
        _ok(auth_client.post(f'{BASE}/{ca.id}/revoke', json={'reason': 'keyCompromise'}))
    else:  # a root is on no CRL: its key falls with a cross-certificate
        first = _ca_cert(ca.cn, ca.key, root['cert'], root['key'])
        xid = _ok(_attach(auth_client, ca.id, first), 201)['id']
        _ok(auth_client.post(f'{_crosses(ca.id)}/{xid}/revoke', json={'reason': 'keyCompromise'}))
    return ca


def _ok(r, status=200):
    assert r.status_code == status, r.data[:500]
    return get_json(r)['data']


def _crosses(ca_id):
    return f'{BASE}/{ca_id}/cross-certificates'


def _attach(client, ca_id, cert, **extra):
    return client.post(_crosses(ca_id), json={'certificate': _pem(cert), **extra})


def _form(client, route, cert, mode):
    return client.post(route, data={'pem_content': _pem(cert), 'import_key': 'false', 'cross_mode': mode})


def _by_import(route, mode):
    return lambda client, ca, _mp: _ok(_form(client, route, ca.other, mode), 201)['warnings']


def _bundle(client, ca, _mp):
    result = SmartImporter().execute(_pem(ca.other))
    assert (result.cas_imported, result.errors) == (0, []), vars(result)
    assert [d['code'] for d in result.warning_details] == ['cross_certificate_attached']
    return result.warnings


def _opnsense(client, ca, monkeypatch):
    body = _run(client, monkeypatch, [_row(ca.other, 'before')])
    assert (body['imported']['cas'], body['cross_certificates_attached']) == (0, 1), body
    assert [m['code'] for m in body['messages']] == ['cross_compromised']
    return [m['text'] for m in body['messages']]


DOORS = {'attach': lambda client, ca, _mp: _ok(_attach(client, ca.id, ca.other, served=True), 201)['warnings'],
         'bundle': _bundle, 'opnsense': _opnsense,
         **{f'{route} {mode}': _by_import(f'/api/v2/{route}/import', mode)
            for route in ('cas', 'certificates') for mode in ('auto', 'attach', 'replace')}}


def _others(ca_id):
    return CACrossCertificate.query.filter_by(ca_id=ca_id, revoked=False).all()


@pytest.mark.parametrize('door', DOORS.values(), ids=DOORS)
def test_it_is_attached_never_served_and_revoked_from_the_ca(app, auth_client, root, exposed, monkeypatch, door):
    with app.app_context():
        warnings = door(auth_client, exposed, monkeypatch)
    assert any('never served' in w and 'evoke it' in w for w in warnings), warnings
    with app.app_context():
        ca = db.session.get(CA, exposed.id)
        assert ca.certificate_serial == exposed.cert.serial_number  # what the CA holds is not replaced
        row, = _others(ca.id)
        assert (row.serial_number, row.served) == (str(exposed.other.serial_number), False)
        xid, fingerprint = row.id, row.fingerprint_sha256
    left = [e for e in _ok(auth_client.get(f'{BASE}/{exposed.id}/key-certificates'))
            if not e['revoked'] and not e['expired']]
    assert [(e['fingerprint_sha256'], e['action']) for e in left if e['action'] == 'revoke'] == [(fingerprint, 'revoke')]

    r = auth_client.patch(f'{_crosses(exposed.id)}/{xid}', json={'served': True})
    body = get_json(r)
    assert (r.status_code, body['type'], body['details']['code']) == (409, PROBLEM_TYPE, 'ca_key_compromised'), body
    _ok(auth_client.post(f'{BASE}/{exposed.id}/key-certificates/revoke',
                         json={'certificates': [fingerprint], 'reason': 'keyCompromise'}))
    with app.app_context():
        assert _others(exposed.id) == []
        crl = x509.load_der_x509_crl(CRLService.generate_crl(root['id']).crl_der)
        assert crl.get_revoked_certificate_by_serial_number(exposed.other.serial_number) is not None


@pytest.mark.parametrize('route', ['cas', 'certificates'])
def test_refuse_leaves_it_out(app, auth_client, exposed, route):
    assert _form(auth_client, f'/api/v2/{route}/import', exposed.other, 'refuse').status_code == 409
    with app.app_context():
        assert _others(exposed.id) == []


@pytest.mark.parametrize('door', ['attach', 'cas auto', 'cas attach', 'cas replace', 'certificates auto'])
def test_an_issuer_that_revokes_nothing_here_keeps_the_refusal(app, auth_client, root, exposed, monkeypatch, door):
    with app.app_context():
        db.session.get(CA, root['id']).prv = None
        db.session.commit()
    if door == 'attach':
        r = _attach(auth_client, exposed.id, exposed.other)
    else:
        route, mode = door.split()
        r = _form(auth_client, f'/api/v2/{route}/import', exposed.other, mode)
    assert r.status_code == 409, r.data[:400]
    with app.app_context():
        assert _others(exposed.id) == []


@pytest.mark.parametrize('ended', ['expired', 'revoked by its issuer'])
def test_one_with_nothing_left_to_revoke_is_not_left_valid(app, auth_client, root, exposed, ended):
    cert = exposed.other
    if ended == 'expired':
        cert = _ca_cert(exposed.cn, exposed.key, root['cert'], root['key'], days_ago=60, days=30)
    else:
        with app.app_context():
            db.session.add(RevokedSerial(caref=root['refid'], serial_number=str(cert.serial_number),
                                         revoked_at=utc_now(), revoke_reason='superseded',
                                         valid_to=utc_now() + timedelta(days=90)))
            db.session.commit()
    for mode in ('auto', 'replace'):
        r = _form(auth_client, '/api/v2/cas/import', cert, mode)
        if ended != 'expired' and mode == 'auto':  # attached as its issuer left it
            data = _ok(r, 201)
            assert (data['cross_certificate']['revoked'], data['warnings']) == (True, [])
        else:
            assert r.status_code == 409, r.data[:400]
    with app.app_context():
        assert _others(exposed.id) == []


def test_a_key_is_known_by_the_register_or_by_a_revocation(app, root):
    keys = {name: uuid.uuid4().hex * 2 for name in ('register', 'record', 'superseded', 'unknown')}
    with app.app_context():
        for number, (name, reason) in enumerate((('record', 'keyCompromise'), ('superseded', 'superseded'))):
            db.session.add(RevokedSerial(caref=root['refid'], serial_number=str(number), revoked_at=utc_now(),
                                         revoke_reason=reason, public_key_sha256=keys[name],
                                         valid_to=utc_now() + timedelta(days=90)))
        db.session.flush()
        # A revocation leaves its key in the register too: taken out, its record alone still tells it
        CompromisedKeyRecord.query.filter_by(public_key_sha256=keys['record']).delete()
        db.session.add(CompromisedKeyRecord(public_key_sha256=keys['register'], source='local'))
        db.session.flush()
        assert compromised_among([*keys.values(), None]) == {keys['register'], keys['record']}
        db.session.rollback()


def test_a_served_one_is_served_no_more_once_its_key_is_out(app, client, auth_client, root):
    """The CA itself is not revoked: only the register says its key is out."""
    ca = _held(auth_client, root, self_signed=True)
    served = _ok(_attach(auth_client, ca.id, ca.other, served=True), 201)
    second = _ok(_attach(auth_client, ca.id, _ca_cert(ca.cn, ca.key, root['cert'], root['key'])), 201)

    def seen():
        with app.app_context():
            row = db.session.get(CA, ca.id)
            chain = auth_client.get(f'{BASE}/{ca.id}/chain-variants')
            export = auth_client.get(f"{BASE}/{ca.id}/export?format=pem&include_chain=true"
                                     f"&chain_variant=cross:{served['id']}")
            return (row.id in list_prefetch.build([row])['cross_served'], row.to_dict()['cross_certificate_served'],
                    [v['servable'] for v in _ok(chain) if v['id'] == f"cross:{served['id']}"], export.status_code,
                    client.get(f"/ca/{row.refid}/cross/{served['id']}.cer").status_code)
    assert seen() == (True, True, [True], 200, 200)
    _ok(auth_client.post(f"{_crosses(ca.id)}/{second['id']}/revoke", json={'reason': 'keyCompromise'}))
    assert seen() == (False, False, [False], 400, 404)
    row = next(r for r in _ok(auth_client.get(_crosses(ca.id))) if r['id'] == served['id'])
    assert (row['key_compromised'], row['servable'], row['revoked']) == (True, False, False)


def test_a_second_opnsense_import_says_it_is_held(app, auth_client, exposed, monkeypatch):
    with app.app_context():
        _opnsense(auth_client, exposed, monkeypatch)
        body = _run(auth_client, monkeypatch, [_row(exposed.other, 'before')])
    assert [(m['kind'], m['code']) for m in body['messages']] == [('held', 'ca_held')], body
    assert body['messages'][0]['held']['id'] == exposed.id
    assert body['cross_certificates_attached'] == 0


def test_one_its_issuer_revoked_already_is_not_to_be_revoked(app, auth_client, root, exposed, monkeypatch):
    with app.app_context():
        door = _ok(_attach(auth_client, exposed.id, exposed.other), 201)
        _ok(auth_client.post(f"{_crosses(exposed.id)}/{door['id']}/revoke", json={'reason': 'keyCompromise'}))
        db.session.delete(db.session.get(CACrossCertificate, door['id']))
        db.session.commit()
        body = _run(auth_client, monkeypatch, [_row(exposed.other, 'before')])
        assert body['cross_certificates_attached'] == 1 and body['messages'] == [], body
        row = CACrossCertificate.query.filter_by(ca_id=exposed.id, serial_number=str(exposed.other.serial_number)).one()
        assert row.revoked and not row.served


def test_one_revoked_already_with_constraints_is_not_to_be_revoked_either(app, auth_client, root, monkeypatch):
    key, cn = _key(), f'Left Sub {uuid.uuid4().hex[:8]}'
    ca = _import(auth_client, _ca_cert(cn, key, root['cert'], root['key'], days_ago=30), key)
    plain = _ca_cert(cn, key, root['cert'], root['key'], days_ago=60)
    builder = (x509.CertificateBuilder().subject_name(plain.subject).issuer_name(plain.issuer)
               .public_key(plain.public_key()).serial_number(plain.serial_number)
               .not_valid_before(plain.not_valid_before_utc).not_valid_after(plain.not_valid_after_utc)
               .add_extension(x509.NameConstraints([x509.DNSName('left.example')], None), True))
    for extension in plain.extensions:
        builder = builder.add_extension(extension.value, extension.critical)
    other = builder.sign(root['key'], hashes.SHA256())
    _ok(auth_client.post(f"{BASE}/{ca['id']}/revoke", json={'reason': 'keyCompromise'}))
    with app.app_context():
        door = _ok(_attach(auth_client, ca['id'], other), 201)
        _ok(auth_client.post(f"{_crosses(ca['id'])}/{door['id']}/revoke", json={'reason': 'keyCompromise'}))
        db.session.delete(db.session.get(CACrossCertificate, door['id']))
        db.session.commit()
        body = _run(auth_client, monkeypatch, [_row(other, 'before')])
        assert body['cross_certificates_attached'] == 1 and body['messages'] == [], body


def test_a_bundle_says_it_is_held_or_revoked_already(app, auth_client, root, exposed):
    with app.app_context():
        SmartImporter().execute(_pem(exposed.other))
        db.session.commit()
        again = SmartImporter().execute(_pem(exposed.other))
        assert [d['code'] for d in again.warning_details] == ['cross_certificate_held'], vars(again)
        assert again.warnings[0].startswith('Already held by CA'), again.warnings
        row = CACrossCertificate.query.filter_by(serial_number=str(exposed.other.serial_number)).one()
        _ok(auth_client.post(f'{_crosses(exposed.id)}/{row.id}/revoke', json={'reason': 'keyCompromise'}))
        db.session.delete(db.session.get(CACrossCertificate, row.id))
        db.session.commit()
        after = SmartImporter().execute(_pem(exposed.other))
        assert [d['code'] for d in after.warning_details] == ['cross_certificate_attached']
        assert after.warnings[0].endswith('Its issuer has revoked it already'), after.warnings


def test_the_ca_named_is_the_one_that_has_it(app, auth_client, root, monkeypatch):
    """The certificate is attached to an intermediate; a self-signed copy of its key, held too, is not named."""
    ca = _held(auth_client, root, False)
    with app.app_context():
        attach_certificate(db.session.get(CA, ca.id), ca.other)
        copy = _ca_cert(ca.cn, ca.key)
        db.session.add(CA(refid=str(uuid.uuid4()), descr='Left copy', subject=copy.subject.rfc4514_string(),
                          issuer=copy.issuer.rfc4514_string(), serial_number=format(copy.serial_number, 'X'),
                          crt=base64.b64encode(_pem(copy).encode()).decode()))
        db.session.commit()
        assert CA.query.filter_by(subject=copy.subject.rfc4514_string()).count() == 2
        _ok(auth_client.post(f'{BASE}/{ca.id}/revoke', json={'reason': 'keyCompromise', 'certificates': []}))
        assert attach_to_revoke_holder(ca.other) == ca.id
        body = _run(auth_client, monkeypatch, [_row(ca.other, 'before')])
    [message] = body['messages']
    assert (message['kind'], message['held']['id']) == ('held', ca.id), body


def attach_to_revoke_holder(cert):
    with pytest.raises(ImportConflict) as refused:
        attach_to_revoke(cert)
    db.session.rollback()
    return refused.value.held.id
