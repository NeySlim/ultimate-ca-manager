"""mTLS PEM download: include_chain / include_root apply when the caller sends them."""
import json

import pytest

from models import Certificate, db
from models.auth_certificate import AuthCertificate

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


def _post(client, url, data):
    return client.post(url, data=json.dumps(data), content_type='application/json')


def _count(response):
    assert response.status_code == 200, response.data[:200]
    return response.data.count(b'-----BEGIN CERTIFICATE-----')


@pytest.fixture
def enrolled(app, auth_client, create_ca):
    root = create_ca(cn='PEM chain root')
    inter = create_ca(cn='PEM chain intermediate', type='intermediate', parentCAId=root['id'])
    created = _post(auth_client, '/api/v2/mtls/certificates', {'password': 'changeme123', 'ca_id': inter['id'], 'name': 'pem-chain'})
    assert created.status_code == 201, created.get_json()
    data = created.get_json()['data']
    yield f'/api/v2/mtls/certificates/{data["id"]}/download'
    with app.app_context():
        AuthCertificate.query.filter_by(id=data['id']).delete()
        row = db.session.get(Certificate, data['certificate_id'])
        if row:
            db.session.delete(row)
        db.session.commit()


def test_pem_without_the_flags_is_the_certificate_alone(auth_client, enrolled):
    assert _count(_post(auth_client, enrolled, {'format': 'pem'})) == 1
    assert _count(auth_client.get(enrolled + '?format=pem')) == 1


def test_pem_with_include_chain_appends_the_intermediates(auth_client, enrolled):
    assert _count(_post(auth_client, enrolled, {'format': 'pem', 'include_chain': True})) == 2
    assert _count(auth_client.get(enrolled + '?format=pem&include_chain=true')) == 2


def test_pem_with_include_root_appends_the_root_too(auth_client, enrolled):
    body = {'format': 'pem', 'include_chain': True, 'include_root': True}
    assert _count(_post(auth_client, enrolled, body)) == 3
    assert _count(auth_client.get(enrolled + '?format=pem&include_root=true')) == 3


def test_pem_with_include_chain_false_stays_the_certificate_alone(auth_client, enrolled):
    assert _count(_post(auth_client, enrolled, {'format': 'pem', 'include_chain': False})) == 1


@pytest.fixture
def enrolled_with_its_chain(app, auth_client, create_ca):
    """An enrolment whose stored certificate already carries leaf + intermediate (imported full chain)."""
    import base64
    from models import CA
    root = create_ca(cn='PEM inline root')
    inter = create_ca(cn='PEM inline intermediate', type='intermediate', parentCAId=root['id'])
    created = _post(auth_client, '/api/v2/mtls/certificates', {'password': 'changeme123', 'ca_id': inter['id'], 'name': 'pem-inline'})
    assert created.status_code == 201, created.get_json()
    data = created.get_json()['data']
    with app.app_context():
        row = db.session.get(Certificate, data['certificate_id'])
        inter_pem = base64.b64decode(db.session.get(CA, inter['id']).crt)
        row.crt = base64.b64encode(base64.b64decode(row.crt).rstrip(b'\n') + b'\n' + inter_pem).decode()
        db.session.commit()
    yield f'/api/v2/mtls/certificates/{data["id"]}/download'
    with app.app_context():
        AuthCertificate.query.filter_by(id=data['id']).delete()
        row = db.session.get(Certificate, data['certificate_id'])
        if row:
            db.session.delete(row)
        db.session.commit()


def _subjects(response):
    from cryptography import x509
    assert response.status_code == 200, response.data[:200]
    pems = response.data.split(b'-----END CERTIFICATE-----')
    return [x509.load_pem_x509_certificate(p.strip() + b'\n-----END CERTIFICATE-----\n').subject.rfc4514_string()
            for p in pems if b'BEGIN CERTIFICATE' in p]


def test_an_imported_chain_is_cut_to_the_certificate_alone_by_default(auth_client, enrolled_with_its_chain):
    assert len(_subjects(_post(auth_client, enrolled_with_its_chain, {'format': 'pem'}))) == 1


def test_an_imported_chain_is_not_doubled_by_include_chain(auth_client, enrolled_with_its_chain):
    subjects = _subjects(_post(auth_client, enrolled_with_its_chain, {'format': 'pem', 'include_chain': True}))
    assert len(subjects) == len(set(subjects)) == 2
    assert 'PEM inline' not in subjects[0]  # the leaf comes first


def test_an_imported_chain_with_include_root_has_no_duplicate(auth_client, enrolled_with_its_chain):
    body = {'format': 'pem', 'include_chain': True, 'include_root': True}
    subjects = _subjects(_post(auth_client, enrolled_with_its_chain, body))
    assert len(subjects) == len(set(subjects)) == 3
    assert 'PEM inline' not in subjects[0]


def test_the_list_says_whether_ucm_holds_the_key(app, auth_client, enrolled):
    """#534: the export dialog offers the key from this field."""
    enrolment = int(enrolled.split('/')[-2])

    def held():
        rows = auth_client.get('/api/v2/mtls/certificates').get_json()['data']
        return next(r['has_private_key'] for r in rows if r['id'] == enrolment)

    assert held() is True
    with app.app_context():
        from services.mtls_enrollment import certificate_row_for
        row = certificate_row_for(db.session.get(AuthCertificate, enrolment))
        row.prv = None
        db.session.commit()
    assert held() is False


def test_the_list_reads_the_certificates_once_however_many(app, auth_client, create_ca):
    """One query for the enrolments, one for their certificates, one for their revocations."""
    import base64
    from datetime import datetime
    from sqlalchemy import event
    from models import CA, RevokedSerial
    from services.mtls_enrollment import certificate_row_for
    ca = create_ca(cn='mTLS list queries')
    made = []

    def enrol(count):
        for _ in range(count):
            created = _post(auth_client, '/api/v2/mtls/certificates', {'password': 'changeme123', 'ca_id': ca['id'], 'name': 'list-queries'})
            assert created.status_code == 201, created.get_json()
            made.append(created.get_json()['data'])

    def read():
        seen = []

        def listener(_conn, _cursor, statement, *_args):
            if 'certificates' in statement or 'revoked_serials' in statement:
                seen.append(statement)
        with app.app_context():
            engine = db.engine
        event.listen(engine, 'before_cursor_execute', listener)
        try:
            rows = auth_client.get('/api/v2/mtls/certificates').get_json()['data']
        finally:
            event.remove(engine, 'before_cursor_execute', listener)
        return seen, {r['id']: r for r in rows}

    try:
        enrol(1)
        few, _ = read()
        enrol(3)
        with app.app_context():
            # Each way an enrolment names its certificate, and a revocation only the record of the serial tells
            legacy = db.session.get(AuthCertificate, made[1]['id'])
            legacy.cert_pem = None
            bare = certificate_row_for(db.session.get(AuthCertificate, made[2]['id']))
            bare.prv = None
            held = certificate_row_for(db.session.get(AuthCertificate, made[3]['id']))
            from utils.serial_format import canonical_serial
            from cryptography import x509
            serial = x509.load_pem_x509_certificate(base64.b64decode(held.crt)).serial_number
            db.session.add(RevokedSerial(caref=db.session.get(CA, ca['id']).refid, serial_number=canonical_serial(serial),
                                         revoked_at=datetime(2026, 1, 1), valid_to=datetime(2036, 1, 1), revoke_reason='keyCompromise'))
            db.session.commit()
        many, rows = read()
        shown = [(rows[m['id']]['has_private_key'], rows[m['id']]['revoked'], rows[m['id']]['key_type']) for m in made]
        kind = shown[0][2]
        assert kind
        assert shown == [(True, False, kind), (True, False, kind), (False, False, kind), (True, True, kind)]
        assert len(few) == len(many) == 3, many
    finally:
        with app.app_context():
            for m in made:
                AuthCertificate.query.filter_by(id=m['id']).delete()
            RevokedSerial.query.filter_by(caref=db.session.get(CA, ca['id']).refid).delete()
            db.session.commit()


def test_an_enrolment_whose_certificate_is_gone_stays_listed(app, auth_client, enrolled):
    enrolment = int(enrolled.split('/')[-2])
    with app.app_context():
        from services.mtls_enrollment import certificate_row_for
        row = certificate_row_for(db.session.get(AuthCertificate, enrolment))
        db.session.delete(row)
        db.session.commit()
    rows = auth_client.get('/api/v2/mtls/certificates').get_json()['data']
    assert [(r['has_private_key'], r['revoked']) for r in rows if r['id'] == enrolment] == [(False, False)]
