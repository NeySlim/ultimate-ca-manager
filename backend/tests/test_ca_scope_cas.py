"""The CA routes and the CA scope (#464).

An account limited to CA1 lists, reads and exports CA1 only; CA2 answers 404 as if absent, and
no list, count or export carries a byte of it. ``?for=<permission>`` narrows the list to the CAs
the caller holds that permission on. A holder of read:cas on every CA sees both, as before.
"""
import base64
import uuid

import pytest

from models import Certificate, CertificateTemplate, db
from tests.ca_scope_b2_support import MARK, scoped  # noqa: F401 (fixture)

pytestmark = pytest.mark.usefixtures('drop_new_users')

READ = ('read:certificates', 'read:cas')


def _ids(r):
    assert r.status_code == 200, r.data
    return {row['id'] for row in r.get_json()['data']}


def test_the_list_holds_the_readable_cas_only(scoped):  # noqa: F811
    client = scoped.client(scoped=READ)
    r = client.get('/api/v2/cas')
    assert _ids(r) & {scoped.ca1, scoped.ca2} == {scoped.ca1}
    assert r.get_json()['meta']['total'] == len(r.get_json()['data'])
    assert MARK.encode() not in r.data


def test_the_list_counts_only_the_readable_certificates(scoped):  # noqa: F811
    # Reads both CAs, the certificates of CA1 only
    client = scoped.client(scoped=('read:certificates',), permissions=('read:cas',))
    rows = {row['id']: row for row in client.get('/api/v2/cas').get_json()['data']}
    assert rows[scoped.ca1]['certs'] == 1 and rows[scoped.ca2]['certs'] == 0
    assert client.get(f'/api/v2/cas/{scoped.ca2}').get_json()['data']['certs'] == 0
    assert client.get(f'/api/v2/cas/{scoped.ca1}').get_json()['data']['certs'] == 1


def test_for_narrows_the_list_to_the_cas_of_that_permission(scoped):  # noqa: F811
    client = scoped.client(scoped=READ + ('write:certificates',), permissions=())
    assert _ids(client.get('/api/v2/cas?for=write:certificates')) & {scoped.ca1, scoped.ca2} == {scoped.ca1}
    assert client.get('/api/v2/cas?for=not a permission').status_code == 400


def test_for_lists_the_cas_of_that_permission_without_read_on_cas(scoped):  # noqa: F811
    """A picker's list needs no read:cas: the CAs the caller holds the permission on, and only
    the fields a picker shows; the full list keeps read:cas."""
    client = scoped.client(scoped=('read:certificates',), permissions=())
    r = client.get('/api/v2/cas?for=read:certificates')
    assert _ids(r) == {scoped.ca1}
    assert MARK.encode() not in r.data
    row = r.get_json()['data'][0]
    assert {'id', 'refid', 'descr', 'status', 'valid_to', 'parent_id', 'has_private_key'} <= set(row)
    assert 'crl_validity_days' not in row and 'certs' not in row
    assert _ids(client.get('/api/v2/cas?for=write:certificates')) == set()
    assert client.get('/api/v2/cas').status_code == 403


@pytest.mark.parametrize('wanted', ['foo:bar', 'read:nothing', 'grant:certificates', 'read:*', 'read'])
def test_for_names_a_real_permission(scoped, wanted):  # noqa: F811
    client = scoped.client(scoped=READ)
    assert client.get(f'/api/v2/cas?for={wanted}').status_code == 400


@pytest.mark.parametrize('wanted', ['read:audit', 'read:settings', 'read:acme', 'write:cas'])
def test_for_names_a_permission_limitable_to_cas(auth_client, scoped, wanted):  # noqa: F811
    for client in (scoped.client(scoped=READ), auth_client):
        assert client.get(f'/api/v2/cas?for={wanted}').status_code == 400


def test_a_global_reader_sees_both(app, auth_client, scoped):  # noqa: F811
    assert {scoped.ca1, scoped.ca2} <= _ids(auth_client.get('/api/v2/cas'))
    assert {scoped.ca1, scoped.ca2} <= _ids(auth_client.get('/api/v2/cas?for=write:certificates'))


@pytest.mark.parametrize('path', [
    '/api/v2/cas/{ca}', '/api/v2/cas/{ca}/certificates', '/api/v2/cas/{ca}/chain-usage',
    '/api/v2/cas/{ca}/cross-certificates', '/api/v2/cas/{ca}/chain-variants', '/api/v2/cas/{ca}/export',
    '/api/v2/cas/{ca}/ocsp-responder', '/api/v2/cas/{ca}/eligible-ocsp-responders',
    '/api/v2/cas/{ca}/templates', '/api/v2/cas/{ca}/csr',
])
def test_a_ca_out_of_scope_is_not_found(scoped, path):  # noqa: F811
    client = scoped.client(scoped=READ, permissions=('read:templates',))
    outside = client.get(path.format(ca=scoped.ca2))
    assert outside.status_code == 404, (path, outside.data)
    assert MARK.encode() not in outside.data
    inside = client.get(path.format(ca=scoped.ca1))
    # A CA without an outstanding CSR has none to give: 404 of its own, the CA was found
    assert inside.status_code == 200 or (path.endswith('/csr') and b'No CSR' in inside.data), (path, inside.data)


def test_the_exports_of_many_cas_leave_the_other_out(scoped):  # noqa: F811
    client = scoped.client(scoped=READ)
    every = client.get('/api/v2/cas/export?format=pem')
    assert every.status_code == 200 and b'BEGIN CERTIFICATE' in every.data
    chosen = client.post('/api/v2/cas/bulk/export', json={'ids': [scoped.ca1, scoped.ca2], 'format': 'pem'})
    assert chosen.status_code == 200 and chosen.headers['X-Exported-Count'] == '1'
    alone = client.post('/api/v2/cas/bulk/export', json={'ids': [scoped.ca2], 'format': 'pem'})
    assert alone.status_code == 404
    with scoped.app.app_context():
        from models import CA
        ca2_pem = base64.b64decode(db.session.get(CA, scoped.ca2).crt)
    body = ca2_pem.split(b'-----BEGIN CERTIFICATE-----')[1].split(b'-----END')[0].strip()[:64]
    assert body not in every.data and body not in chosen.data


def test_chain_usage_counts_the_readable_certificates(auth_client, scoped, create_ca, create_cert):  # noqa: F811
    # A CA below CA1 with a certificate: CA1's usage counts them for who reads them only
    sub = create_ca(cn=f'{MARK} sub', type='intermediate', parentCAId=scoped.ca1)['id']
    create_cert(cn=f'{MARK}-sub.example.com', ca_id=sub, validity_days=30)
    every = auth_client.get(f'/api/v2/cas/{scoped.ca1}/chain-usage').get_json()['data']
    assert every['issued']['count'] == 2 and every['subordinate_cas']['count'] == 1
    # read:cas on both, read:certificates on CA1: CA2's usage is refused, its existence known
    client = scoped.client(scoped=('read:certificates',), permissions=('read:cas',))
    assert client.get(f'/api/v2/cas/{scoped.ca2}/chain-usage').status_code == 403
    usage = client.get(f'/api/v2/cas/{scoped.ca1}/chain-usage')
    assert usage.status_code == 200 and usage.get_json()['data']['issued']['count'] == 1
    assert MARK.encode() not in str(usage.get_json()['data']['issued']).encode()
    # read:cas on CA1 only: the CA below is not counted either
    narrow = scoped.client(scoped=READ).get(f'/api/v2/cas/{scoped.ca1}/chain-usage').get_json()['data']
    assert narrow['issued']['count'] == 1 and narrow['subordinate_cas']['count'] == 0


def test_template_usage_counts_the_readable_certificates(app, auth_client, scoped):  # noqa: F811
    with app.app_context():
        template = CertificateTemplate(name=f'scope-b2-{uuid.uuid4().hex[:6]}', template_type='web_server',
                                       extensions_template='{}')
        db.session.add(template)
        db.session.flush()
        Certificate.query.filter(Certificate.id.in_([scoped.cert1, scoped.cert2])).update(
            {'template_id': template.id}, synchronize_session=False)
        db.session.commit()
        template_id = template.id
    try:
        client = scoped.client(scoped=READ, permissions=('read:templates',))
        assert client.get(f'/api/v2/templates/{template_id}').get_json()['data']['usage_count'] == 1
        listed = {t['id']: t for t in client.get('/api/v2/templates').get_json()['data']}
        assert listed[template_id]['usage_count'] == 1
        assert auth_client.get(f'/api/v2/templates/{template_id}').get_json()['data']['usage_count'] == 2
    finally:
        with app.app_context():
            Certificate.query.filter(Certificate.id.in_([scoped.cert1, scoped.cert2])).update(
                {'template_id': None}, synchronize_session=False)
            CertificateTemplate.query.filter_by(id=template_id).delete()
            db.session.commit()


def test_a_previous_certificate_of_another_ca_is_not_found(app, scoped):  # noqa: F811
    from models.ca_previous_certificate import CAPreviousCertificate
    rows = {}
    with app.app_context():
        from models import CA
        for ca in (scoped.ca1, scoped.ca2):
            row = CAPreviousCertificate(ca_id=ca, crt=db.session.get(CA, ca).crt, serial_number='1',
                                        fingerprint_sha256=uuid.uuid4().hex + uuid.uuid4().hex)
            db.session.add(row)
            db.session.flush()
            rows[ca] = row.id
        db.session.commit()
    try:
        client = scoped.client(scoped=READ)
        assert client.get(f'/api/v2/cas/{scoped.ca2}/previous-certificates/{rows[scoped.ca2]}').status_code == 404
        assert client.get(f'/api/v2/cas/{scoped.ca1}/previous-certificates/{rows[scoped.ca1]}').status_code == 200
    finally:
        with app.app_context():
            CAPreviousCertificate.query.filter(CAPreviousCertificate.id.in_(rows.values())).delete(
                synchronize_session=False)
            db.session.commit()


def test_a_cross_finding_is_listed_when_every_ca_it_names_is_readable(scoped, monkeypatch):  # noqa: F811
    from services.ca import cross_repair
    findings = [{'kind': 'shadowed_root', 'ca_id': scoped.ca1, 'root_id': scoped.ca1},
                {'kind': 'shadowed_root', 'ca_id': scoped.ca1, 'root_id': scoped.ca2},
                {'kind': 'same_key_distinct_certs', 'ca_ids': [scoped.ca1, scoped.ca2]},
                {'kind': 'same_key_distinct_certs', 'ca_ids': [scoped.ca1]}]
    monkeypatch.setattr(cross_repair, 'findings', lambda: [dict(f) for f in findings])
    listed = scoped.client(scoped=READ).get('/api/v2/cas/cross-findings').get_json()['data']['findings']
    assert listed == [findings[0], findings[3]]


def test_an_api_key_answers_as_the_session(scoped):  # noqa: F811
    client = scoped.client(scoped=READ)
    headers = scoped.api_key(client, list(READ))
    plain = scoped.app.test_client()
    assert plain.get(f'/api/v2/cas/{scoped.ca2}', headers=headers).status_code == 404
    assert plain.get(f'/api/v2/cas/{scoped.ca1}', headers=headers).status_code == 200
    assert _ids(plain.get('/api/v2/cas', headers=headers)) & {scoped.ca1, scoped.ca2} == {scoped.ca1}


def test_chain_usage_counts_the_bindings_of_readable_certificates(app, auth_client, scoped,  # noqa: F811
                                                                   create_ca, create_cert):
    """A binding of a certificate below CA1 that the caller does not read is not counted."""
    from models import DeployBinding, DeployTarget
    sub = create_ca(cn=f'{MARK} bound sub', type='intermediate', parentCAId=scoped.ca1)['id']
    hidden = create_cert(cn=f'{MARK}-bound.example.com', ca_id=sub, validity_days=30)['id']
    made = []
    with app.app_context():
        for cert_id in (scoped.cert1, hidden):
            target = DeployTarget(name=f'scope-t-{uuid.uuid4().hex[:8]}', host='h.example', username='u',
                                  private_key='k')
            db.session.add(target)
            db.session.flush()
            binding = DeployBinding(target_id=target.id, certificate_id=cert_id, fullchain_path='/srv/fc.pem',
                                    chain_variant='auto', include_root=True)
            db.session.add(binding)
            db.session.flush()
            made.append((binding.id, target.id))
        db.session.commit()
    try:
        every = auth_client.get(f'/api/v2/cas/{scoped.ca1}/chain-usage').get_json()['data']
        assert every['deployments']['count'] >= 2
        client = scoped.client(scoped=('read:certificates',), permissions=('read:cas',))
        mine = client.get(f'/api/v2/cas/{scoped.ca1}/chain-usage').get_json()['data']
        assert mine['deployments']['count'] == every['deployments']['count'] - 1
    finally:
        with app.app_context():
            for binding_id, target_id in made:
                db.session.delete(db.session.get(DeployBinding, binding_id))
                db.session.delete(db.session.get(DeployTarget, target_id))
            db.session.commit()


def test_the_csr_of_a_ca_out_of_scope_is_not_found(app, scoped):  # noqa: F811
    from models import CA
    with app.app_context():
        db.session.get(CA, scoped.ca2).csr = base64.b64encode(b'pending request of CA2').decode()
        db.session.commit()
    try:
        client = scoped.client(scoped=READ)
        outside, absent = client.get(f'/api/v2/cas/{scoped.ca2}/csr'), client.get('/api/v2/cas/987654/csr')
        assert outside.status_code == absent.status_code == 404
        body = lambda r: {k: v for k, v in r.get_json().items() if k != 'instance'}  # noqa: E731
        assert body(outside) == body(absent) and b'pending request' not in outside.data
    finally:
        with app.app_context():
            db.session.get(CA, scoped.ca2).csr = None
            db.session.commit()
