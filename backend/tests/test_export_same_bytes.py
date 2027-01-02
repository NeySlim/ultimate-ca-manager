"""The exports give the bytes and headers they gave when they loaded whole tables
(tests/export_old_code.py)."""
import base64
import uuid
from datetime import datetime, timedelta

import pytest
from sqlalchemy import delete, func, insert, update

from auth.ca_scope import ALL
from models import CA, AuditLog, Certificate, CertificateTemplate, DiscoveredCertificate, db
from models.truststore import TrustedCertificate
from tests import export_old_code as old
from tests import report_dataset
from tests.ca_scope_b2_support import scoped  # noqa: F401 (fixture)

MARK = 'eqx-'
NOW = datetime(2026, 5, 1, 12, 0, 0)


@pytest.fixture(scope='module')
def pems():
    return report_dataset.pems()


def _cleanup():
    Certificate.query.filter(Certificate.descr.like(f'{MARK}%')).delete(synchronize_session=False)
    DiscoveredCertificate.query.filter(DiscoveredCertificate.target.like(f'{MARK}%')).delete(
        synchronize_session=False)
    TrustedCertificate.query.filter(TrustedCertificate.name.like(f'{MARK}%')).delete(synchronize_session=False)
    CertificateTemplate.query.filter(CertificateTemplate.name.like(f'{MARK}%')).delete(synchronize_session=False)
    db.session.commit()


@pytest.fixture
def park(app, pems):
    names = sorted(pems)
    text = {name: base64.b64decode(pems[name]).decode() for name in names}
    with app.app_context():
        _cleanup()
        # Entries added from here are a suffix of the hash chain: removed together, it stays whole
        last_entry = db.session.query(func.max(AuditLog.id)).scalar() or 0
        certs = []
        for i in range(23):
            crt = pems[names[i % len(names)]]
            if i == 5:
                crt = base64.b64encode(b'not a certificate').decode()
            if i == 6:  # two blocks, the second with no newline at its end
                crt = base64.b64encode((text[names[0]] + text[names[1]].rstrip()).encode()).decode()
            certs.append(dict(refid=str(uuid.uuid4()), descr=f'{MARK}{i}', prv='key', serial_number=str(9000 + i),
                              crt=None if i == 7 else crt, csr='csr' if i == 7 else None,
                              version_of_id=999_999 if i == 8 else None, archived=i == 9, revoked=False,
                              renewed_times=0, no_rev_avail=False))
        db.session.execute(insert(Certificate.__table__), certs)
        db.session.execute(insert(AuditLog.__table__), [dict(
            timestamp=NOW - timedelta(seconds=i // 3), username=[None, '=cmd()', 'é"x,y'][i % 3], action='create',
            resource_type='eqx', resource_id=str(i), resource_name=None, details=f'line\n{i}' if i % 4 else None,
            ip_address='192.0.2.1', user_agent='ua', success=bool(i % 2), foreign_resource=i % 5 == 0,
            entry_hash=None, prev_hash=None) for i in range(37)])
        current, earlier = (Certificate(refid=str(uuid.uuid4()), descr=f'{MARK}{n}') for n in ('now', 'then'))
        db.session.add_all([current, earlier])
        db.session.flush()
        earlier.version_of_id, earlier.replaced_at = current.id, NOW
        db.session.execute(insert(DiscoveredCertificate.__table__), [dict(
            target=f'{MARK}{i}.example', port=443, sni_hostname='' if i % 2 else 'sni.example',
            subject=f'=CN={i}' if i % 3 else None, issuer='CN=é', serial_number=str(i),
            not_before=NOW - timedelta(days=100), not_after=None if i == 4 else NOW + timedelta(days=i * 30 - 200),
            fingerprint_sha256='ab' * 32, pem_certificate=text[names[0]], presented_chain=text[names[1]],
            status=['unmanaged', 'managed', 'error'][i % 3], ucm_certificate_id=earlier.id if i == 2 else None,
            first_seen=NOW, last_seen=NOW - timedelta(minutes=i // 2), last_changed_at=NOW if i % 4 == 0 else None,
            previous_fingerprint=None, dns_hostname='dns.example' if i % 2 else None,
            san_dns_names='["a.example", "b.example"]' if i % 2 else '[]', san_ip_addresses='["192.0.2.2"]',
            san_emails='[]', san_uris='[]', scan_error='boom' if i % 5 == 0 else None,
            protocol=None if i % 2 else 'smtp') for i in range(17)])
        anchors = []
        for i in range(19):
            pem = text[names[i % len(names)]]
            if i == 3:
                pem = 'not a certificate'
            if i == 4:
                pem = 'Bag Attributes\n' + text[names[0]]  # the block of another row
            anchors.append(dict(name=f'{MARK}{(i * 7) % 5}', certificate_pem=pem, fingerprint_sha256=f'{i:064x}',
                                purpose=['root_ca', 'intermediate_ca', 'system'][i % 3], subject=f'CN={i}',
                                not_after=NOW + timedelta(days=(i - 9) * 40)))
        db.session.execute(insert(TrustedCertificate.__table__), anchors)
        db.session.execute(insert(CertificateTemplate.__table__), [dict(
            name=f'{MARK}{i} é', description=None if i % 2 else 'd', template_type='custom', key_type='RSA-2048',
            validity_days=90, validity_seconds=3600 if i % 5 == 0 else None, digest='sha256',
            dn_template='{"CN": "x"}', extensions_template='{}', is_system=i == 1, is_active=True,
            pinned_subject_fields='{"O": "x"}' if i % 3 == 0 else None,
            custom_extensions='[{"oid": "1.2"}]' if i % 4 == 0 else None) for i in range(11)])
        db.session.commit()
        db.session.remove()
        try:
            yield
        finally:
            db.session.rollback()
            AuditLog.query.filter(AuditLog.id > last_entry).delete(synchronize_session=False)
            _cleanup()


@pytest.fixture(autouse=True)
def small_slices(monkeypatch):
    """Several slices for a handful of rows."""
    try:
        import utils.export_slices as export_slices
    except ImportError:  # the code before it read in slices
        return
    monkeypatch.setattr(export_slices, 'SLICE', 3)


def _same(response, headers, body):
    assert response.status_code == 200, response.data
    got = {k: v for k, v in response.headers.items()
           if k in ('Content-Disposition', 'Content-Type') or k.startswith('X-Skipped')}
    assert got == headers
    assert response.data == body


@pytest.mark.parametrize('fmt', ['pem', 'p7b', 'pkcs7'])
def test_certificates(app, auth_client, park, fmt):
    with app.app_context():
        headers, body = old.certificates('pem' if fmt == 'pem' else 'p7b', ALL)
    assert headers['X-Skipped-Certificates-Count'] >= '1'
    _same(auth_client.get(f'/api/v2/certificates/export?format={fmt}'), headers, body)
    _same(auth_client.post('/api/v2/certificates/export', json={'format': fmt}), headers, body)


def test_certificates_of_a_limited_caller(app, auth_client, scoped, park):  # noqa: F811
    client = scoped.client(scoped=('read:certificates',), permissions=())
    with app.app_context():
        headers, body = old.certificates('pem', frozenset({scoped.ca1}))
    _same(client.get('/api/v2/certificates/export'), headers, body)
    assert body.count(b'BEGIN CERTIFICATE') == 1


def test_certificates_refused_format(auth_client, park):
    r = auth_client.get('/api/v2/certificates/export?format=pkcs12')
    assert r.status_code == 400 and b'only supports PEM and P7B' in r.data


@pytest.mark.parametrize('fmt', ['json', 'csv'])
@pytest.mark.parametrize('limit', [50000, 10])
def test_audit(app, auth_client, park, fmt, limit):
    with app.app_context():
        headers, body = old.audit(fmt, limit, resource_type=['eqx'])
    _same(auth_client.get(f'/api/v2/audit/export?format={fmt}&resource_type=eqx&limit={limit}'), headers, body)


def test_audit_empty(app, auth_client, park):
    with app.app_context():
        headers, body = old.audit('json', 100, resource_type=['nothing'])
    _same(auth_client.get('/api/v2/audit/export?resource_type=nothing'), headers, body)
    assert body == b'[]'


@pytest.mark.parametrize('fmt', ['json', 'csv'])
@pytest.mark.parametrize('query, filters', [
    (f'search={MARK}', {'search': MARK}),
    (f'search={MARK}&status=managed&status=error', {'search': MARK, 'status': ['managed', 'error']}),
    ('search=nothing-at-all', {'search': 'nothing-at-all'}),
])
def test_discovery(app, auth_client, park, fmt, query, filters):
    with app.app_context():
        headers, body, details = old.discovery(fmt, **filters)
    _same(auth_client.get(f'/api/v2/discovery/export?format={fmt}&{query}'), headers, body)
    with app.app_context():
        last = AuditLog.query.filter_by(action='discovery_export').order_by(AuditLog.id.desc()).first()
        assert (last.resource_type, last.details) == ('discovery', details)


@pytest.mark.parametrize('fmt', ['pem', 'p7b'])
@pytest.mark.parametrize('purposes', [None, ['root_ca'], ['root_ca', 'system']])
def test_truststore(app, auth_client, park, fmt, purposes):
    query = ''.join(f'&purpose={p}' for p in purposes or ())
    with app.app_context():
        headers, body = old.truststore(fmt, purposes)
    _same(auth_client.get(f'/api/v2/truststore/export?format={fmt}{query}'), headers, body)


def test_truststore_nothing(auth_client, park):
    r = auth_client.get('/api/v2/truststore/export?purpose=nothing')
    assert r.status_code == 404


def test_templates(app, auth_client, park):
    with app.app_context():
        headers, body = old.templates()
    assert body.count(b'"name"') >= 10
    _same(auth_client.get('/api/v2/templates/export'), headers, body)


def _at_first_pause(monkeypatch, statement):
    """The first pause of an export, before it reads any row it listed, runs *statement*."""
    import utils.export_slices as export_slices
    done = []

    def change():
        if not done:
            done.append(True)
            db.session.execute(statement)
            db.session.commit()
    monkeypatch.setattr(export_slices, 'give_turn', change)


def _gone(model, condition):
    return delete(model).where(condition)


def _changed(model, condition, **values):
    return update(model.__table__).where(condition).values(**values)


def _discovery_as_asked_after(app, client, fmt, query, **filters):
    response = client.get(f'/api/v2/discovery/export?format={fmt}&{query}')
    with app.app_context():
        headers, body, details = old.discovery(fmt, **filters)
        last = AuditLog.query.filter_by(action='discovery_export').order_by(AuditLog.id.desc()).first()
        assert last.details == details
    _same(response, headers, body)
    return details


# A row gone between the listing and its slice is absent: the file of a second later


@pytest.mark.parametrize('fmt', ['pem', 'p7b'])
def test_a_certificate_removed_while_read_is_left_out(app, auth_client, park, monkeypatch, fmt):
    _at_first_pause(monkeypatch, _gone(Certificate, Certificate.descr == f'{MARK}12'))
    response = auth_client.get(f'/api/v2/certificates/export?format={fmt}')
    with app.app_context():
        _same(response, *old.certificates(fmt, ALL))


def test_certificates_leaving_the_scope_while_read(app, scoped, park, monkeypatch):  # noqa: F811
    client = scoped.client(scoped=('read:certificates',), permissions=())
    ca1 = db.session.query(CA.refid).filter_by(id=scoped.ca1).scalar()
    theirs = [i for (i,) in db.session.query(Certificate.id).filter_by(caref=ca1)]
    db.session.execute(_changed(Certificate, Certificate.descr.in_([f'{MARK}{i}' for i in range(8, 14)]), caref=ca1))
    db.session.commit()
    _at_first_pause(monkeypatch, _changed(Certificate, Certificate.descr == f'{MARK}12', caref=None))
    response = client.get('/api/v2/certificates/export')
    _same(response, *old.certificates('pem', frozenset({scoped.ca1})))
    try:  # then all of them: the answer of a scope with nothing to export
        _at_first_pause(monkeypatch, _changed(Certificate, Certificate.caref == ca1, caref=None))
        response = client.get('/api/v2/certificates/export')
        assert (response.status_code, response.get_json()['message']) == (404, 'No certificates to export')
    finally:
        db.session.execute(_changed(Certificate, Certificate.id.in_(theirs), caref=ca1))
        db.session.commit()


@pytest.mark.parametrize('fmt', ['json', 'csv'])
@pytest.mark.parametrize('which', [AuditLog.resource_id == '20', AuditLog.id > 0], ids=['one', 'all'])
def test_audit_entries_purged_while_read_are_left_out(app, auth_client, park, monkeypatch, fmt, which):
    _at_first_pause(monkeypatch, _gone(AuditLog, (AuditLog.resource_type == 'eqx') & which))
    response = auth_client.get(f'/api/v2/audit/export?format={fmt}&resource_type=eqx')
    with app.app_context():
        _same(response, *old.audit(fmt, 50000, resource_type=['eqx']))


@pytest.mark.parametrize('fmt', ['json', 'csv'])
@pytest.mark.parametrize('which, left', [(f'{MARK}9.example', 16), (f'{MARK}%', 0)], ids=['one', 'all'])
def test_discovered_removed_while_read_are_left_out(app, auth_client, park, monkeypatch, fmt, which, left):
    _at_first_pause(monkeypatch, _gone(DiscoveredCertificate, DiscoveredCertificate.target.like(which)))
    details = _discovery_as_asked_after(app, auth_client, fmt, f'search={MARK}', search=MARK)
    assert details.endswith(f': {left} certificates')


def test_discovered_leaving_the_filter_while_read_is_left_out(app, auth_client, park, monkeypatch):
    _at_first_pause(monkeypatch, _changed(DiscoveredCertificate,
                                          DiscoveredCertificate.target == f'{MARK}9.example', status='managed'))
    _discovery_as_asked_after(app, auth_client, 'csv', f'search={MARK}&status=unmanaged',
                              search=MARK, status=['unmanaged'])


def test_discovered_count_past_the_cap(app, park, monkeypatch):
    """The audit entry says how many match, not how many the file caps at."""
    from services.discovery_service import DiscoveryService
    with app.app_context():
        _at_first_pause(monkeypatch, _gone(DiscoveredCertificate, DiscoveredCertificate.target == f'{MARK}0.example'))
        items, count = DiscoveryService().export_items(5, search=MARK)
        assert (len(list(items)), count()) == (4, 17)


@pytest.mark.parametrize('fmt', ['pem', 'p7b'])
@pytest.mark.parametrize('statement', [
    lambda: _gone(TrustedCertificate, TrustedCertificate.fingerprint_sha256 == f'{15:064x}'),
    lambda: _changed(TrustedCertificate, TrustedCertificate.fingerprint_sha256 == f'{15:064x}', purpose='system'),
], ids=['removed', 'leaves the purpose'])
def test_an_anchor_gone_while_read_is_left_out(app, auth_client, park, monkeypatch, fmt, statement):
    _at_first_pause(monkeypatch, statement())
    response = auth_client.get(f'/api/v2/truststore/export?format={fmt}&purpose=root_ca')
    with app.app_context():
        _same(response, *old.truststore(fmt, ['root_ca']))


def test_every_anchor_gone_while_read(auth_client, park, monkeypatch):
    _at_first_pause(monkeypatch, _changed(TrustedCertificate, TrustedCertificate.purpose == 'root_ca',
                                          purpose='system'))
    response = auth_client.get('/api/v2/truststore/export?purpose=root_ca')
    assert (response.status_code, response.get_json()['message']) == (404, 'No certificates found matching criteria')


@pytest.mark.parametrize('statement', [
    lambda: _gone(CertificateTemplate, CertificateTemplate.name == f'{MARK}9 é'),
    lambda: _changed(CertificateTemplate, CertificateTemplate.name == f'{MARK}9 é', is_system=True),
    lambda: _gone(CertificateTemplate, CertificateTemplate.is_system.is_(False)),
], ids=['removed', 'turned system', 'all'])
def test_a_template_gone_while_read_is_left_out(app, auth_client, park, monkeypatch, statement):
    _at_first_pause(monkeypatch, statement())
    response = auth_client.get('/api/v2/templates/export')
    with app.app_context():
        _same(response, *old.templates())


@pytest.mark.parametrize('url, rows', [
    ('/api/v2/certificates/export', 22), ('/api/v2/audit/export?resource_type=eqx', 37),
    (f'/api/v2/discovery/export?search={MARK}', 17), ('/api/v2/truststore/export', 19),
    ('/api/v2/templates/export', 10),
])
def test_an_export_gives_a_turn_between_slices(auth_client, park, monkeypatch, url, rows):
    import utils.export_slices as export_slices
    turns = []
    monkeypatch.setattr(export_slices, 'give_turn', lambda: turns.append(True))
    assert auth_client.get(url).status_code == 200
    assert len(turns) >= rows // 3 + 1
