"""Inventory of the stored certificates and CAs strict readers refuse: shown as a witness
of the dashboard health, and logged once at startup with the count and the refids."""
import base64
import logging
from datetime import datetime, timedelta, timezone

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.x509.oid import ExtensionOID, NameOID

from models import CA, db
from services import strict_reader_inventory
from tests.ca_scope_b2_support import scoped  # noqa: F401 (fixture)
from tests.test_approval_on_sign_and_renew import _cert_row, _drop_rows
from tests.test_renewal_strict_readers import _respoil

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates', 'drop_new_users')

EMPTY_SAN = x509.UnrecognizedExtension(ExtensionOID.SUBJECT_ALTERNATIVE_NAME, b'\x30\x00')


def _spoil_ca(app, ca_id):
    """The CA's stored certificate re-signed by its key with a non-ASCII DC in its subject."""
    from services.hsm.ca_key_loader import get_ca_signing_key
    with app.app_context():
        ca = db.session.get(CA, ca_id)
        key = get_ca_signing_key(ca)
        name = x509.Name([x509.NameAttribute(NameOID.DOMAIN_COMPONENT, 'exämple'),
                          x509.NameAttribute(NameOID.COMMON_NAME, 'Strict inventory CA')])
        now = datetime.now(timezone.utc)
        cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
                .public_key(key.public_key()).serial_number(x509.random_serial_number())
                .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=30))
                .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
                .sign(key, hashes.SHA256()))
        ca.crt = base64.b64encode(cert.public_bytes(serialization.Encoding.PEM)).decode()
        db.session.commit()
        return ca.refid


@pytest.fixture
def spoiled(app, create_ca):
    """(CA refid, refids of the certificates strict readers refuse, refid of a clean one)."""
    ca = create_ca(cn='Strict inventory CA')
    mail = _cert_row(app, ca['id'], 'mail.inventory.test')
    empty = _cert_row(app, ca['id'], 'empty.inventory.test')
    clean = _cert_row(app, ca['id'], 'clean.inventory.test')
    _respoil(app, mail, subject=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'mail.inventory.test'),
                                           x509.NameAttribute(NameOID.EMAIL_ADDRESS, 'rené@example.com')]))
    _respoil(app, empty, san=EMPTY_SAN)
    ca_refid = _spoil_ca(app, ca['id'])
    with app.app_context():
        from models import Certificate
        refids = {i: db.session.get(Certificate, i).refid for i in (mail, empty, clean)}
    yield ca_refid, {refids[mail], refids[empty]}, refids[clean]
    _drop_rows(app, mail, empty, clean)


def test_the_inventory_names_each_row_and_its_defects(app, spoiled):
    ca_refid, bad, clean = spoiled
    with app.app_context():
        items = {i['refid']: i for i in strict_reader_inventory.inventory()}
    assert items[ca_refid]['type'] == 'ca'
    assert items[ca_refid]['defects'] == ['subject domainComponent (IA5String)',
                                          'issuer domainComponent (IA5String)']
    assert bad <= set(items) and clean not in items
    assert {tuple(items[r]['defects']) for r in bad} == {
        ('subject emailAddress (IA5String)',), ('empty subjectAltName',)}


def test_the_health_witness_counts_them_for_who_reads_the_settings(app, auth_client, spoiled):
    ca_refid, bad, _clean = spoiled
    r = auth_client.get('/api/v2/dashboard/health?days=1')
    assert r.status_code == 200, r.get_json()
    witness = r.get_json()['data']['protocols']['strict_readers']
    assert witness['state'] == 'found' and witness['alert'] is True
    assert witness['count'] >= 3
    assert {ca_refid, *bad} <= {i['refid'] for i in witness['items']}
    from services.dashboard_aggregates import protocol_health
    with app.app_context():
        protocols = protocol_health(db.session, 1, permissions=['read:dashboard'])['protocols']
    assert 'strict_readers' not in protocols


def test_startup_logs_the_count_and_the_refids_once(app, spoiled, caplog):
    import app as app_module
    ca_refid, bad, clean = spoiled
    with caplog.at_level(logging.WARNING, logger='services.strict_reader_inventory'):
        app_module.run_startup_housekeeping(app)
    lines = [r.getMessage() for r in caplog.records if r.name == 'services.strict_reader_inventory']
    assert len(lines) == 1, lines
    assert all(refid in lines[0] for refid in {ca_refid, *bad}) and clean not in lines[0]
    assert 'strict X.509 readers refuse' in lines[0]


def test_the_startup_line_is_bounded_and_names_every_reason(app, spoiled, caplog, monkeypatch):
    ca_refid, bad, _clean = spoiled
    monkeypatch.setattr(strict_reader_inventory, 'LOG_MAX_REFIDS', 1)
    with caplog.at_level(logging.WARNING, logger='services.strict_reader_inventory'):
        strict_reader_inventory.start_startup_log(app).join(60)
    lines = [r.getMessage() for r in caplog.records if r.name == 'services.strict_reader_inventory']
    assert len(lines) == 1, lines
    certificates = lines[0].split('Certificates: ')[1]
    assert sum(refid in certificates for refid in bad) == 1
    assert certificates.endswith(' more') and ' and ' in certificates
    cas = lines[0].split('CAs: ')[1].split('. Certificates')[0]
    assert ', ' not in cas and (cas == ca_refid or cas.endswith(' more'))
    assert 'issuer' in lines[0] and 'PrintableString' in lines[0]


def test_the_scheduler_housekeeping_leaves_the_inventory_to_its_thread(app, spoiled, caplog):
    import app as app_module
    with caplog.at_level(logging.WARNING, logger='services.strict_reader_inventory'):
        app_module.run_startup_housekeeping(app, inventory=False)
    assert not [r for r in caplog.records if r.name == 'services.strict_reader_inventory']


def test_the_historical_status_route_says_it_too(auth_client, spoiled):
    r = auth_client.get('/api/v2/dashboard/system-status')
    assert r.status_code == 200, r.get_json()
    status = r.get_json()['data']['strict_readers']
    assert status['status'] == 'warning' and 'refused by strict readers' in status['message']


def test_the_cached_inventory_follows_a_new_row(app, create_ca):
    ca = create_ca(cn='Strict inventory cache CA')
    with app.app_context():
        strict_reader_inventory.cached_inventory()
    cid = _cert_row(app, ca['id'], 'late.inventory.test')
    try:
        _respoil(app, cid, san=EMPTY_SAN)
        with app.app_context():
            from models import Certificate
            refid = db.session.get(Certificate, cid).refid
            assert refid in {i['refid'] for i in strict_reader_inventory.cached_inventory()}
    finally:
        _drop_rows(app, cid)


def test_a_renewal_in_place_clears_its_row_from_the_witness(app, auth_client, create_ca):
    """crt rewritten in the same row (renewal, a pending CA signed, a reissued serial): the
    cached inventory reads that row again, with no row added or removed."""
    ca = create_ca(cn='Strict inventory renew CA')
    cid = _cert_row(app, ca['id'], 'renewed.inventory.test')
    try:
        _respoil(app, cid, san=EMPTY_SAN)
        with app.app_context():
            from models import Certificate
            refid = db.session.get(Certificate, cid).refid
            assert refid in {i['refid'] for i in strict_reader_inventory.cached_inventory()}
        r = auth_client.post(f'/api/v2/certificates/{cid}/renew', json={})
        assert r.status_code == 200, r.get_json()
        with app.app_context():
            assert refid not in {i['refid'] for i in strict_reader_inventory.cached_inventory()}
    finally:
        _drop_rows(app, cid)


def test_the_cached_inventory_reads_only_the_rows_that_changed(app, create_ca, monkeypatch):
    ca = create_ca(cn='Strict inventory incremental CA')
    cid = _cert_row(app, ca['id'], 'incremental.inventory.test')
    try:
        with app.app_context():
            strict_reader_inventory.cached_inventory()
        _respoil(app, cid, san=EMPTY_SAN)
        read = []
        scan = strict_reader_inventory._scan
        monkeypatch.setattr(strict_reader_inventory, '_scan',
                            lambda model, kind, ids=None, wanted=None:
                            read.append((kind, ids)) or scan(model, kind, ids, wanted))
        with app.app_context():
            strict_reader_inventory.cached_inventory()
        assert read == [('certificate', [cid])]
    finally:
        _drop_rows(app, cid)


def test_the_witness_keeps_to_the_ca_scope(app, scoped):  # noqa: F811
    """read:settings everywhere, read:certificates and read:cas on CA1: CA2 and its
    certificate are neither listed nor counted, on /health as on the historical route (#464)."""
    _respoil(app, scoped.cert1, san=EMPTY_SAN)
    _respoil(app, scoped.cert2, san=EMPTY_SAN)
    _spoil_ca(app, scoped.ca2)
    with app.app_context():
        from models import Certificate
        ref1 = db.session.get(Certificate, scoped.cert1).refid
    client = scoped.client(scoped=('read:certificates', 'read:cas'), permissions=('read:dashboard', 'read:settings'))
    r = client.get('/api/v2/dashboard/health?days=1')
    assert r.status_code == 200, r.get_json()
    witness = r.get_json()['data']['protocols']['strict_readers']
    assert [(i['type'], i['refid']) for i in witness['items']] == [('certificate', ref1)]
    assert witness['count'] == 1
    status = client.get('/api/v2/dashboard/system-status').get_json()['data']['strict_readers']
    assert status['message'] == '1 stored certificate(s) refused by strict readers'
    blind = scoped.client(scoped=(), permissions=('read:dashboard', 'read:settings'))
    witness = blind.get('/api/v2/dashboard/health?days=1').get_json()['data']['protocols']['strict_readers']
    assert (witness['state'], witness['count'], witness['items']) == ('ok', 0, [])


@pytest.fixture
def past_a_batch(app, create_ca):
    """More changed rows than one batch reads by id: copies of a clean and of a spoiled
    certificate, added after the cache was primed. Yields (spoiled ids, every added id)."""
    import uuid
    from models import Certificate
    ca = create_ca(cn='Strict inventory batch CA')
    clean = _cert_row(app, ca['id'], 'clean.batch.inventory.test')
    bad = _cert_row(app, ca['id'], 'bad.batch.inventory.test')
    _respoil(app, bad, san=EMPTY_SAN)
    with app.app_context():
        strict_reader_inventory.cached_inventory()
        crts = {name: db.session.get(Certificate, i).crt for name, i in (('clean', clean), ('bad', bad))}
        rows = [Certificate(refid=str(uuid.uuid4()), descr=f'batch {n}', caref=ca['refid'],
                            crt=crts['bad' if n % 100 == 0 else 'clean'], serial_number=f'b{n}')
                for n in range(510)]
        db.session.add_all(rows)
        db.session.commit()
        added = [r.id for r in rows]
        spoiled_ids = {r.id for n, r in enumerate(rows) if n % 100 == 0}
    yield spoiled_ids, added
    with app.app_context():
        Certificate.query.filter(Certificate.id.in_(added)).delete(synchronize_session=False)
        db.session.commit()
    _drop_rows(app, clean, bad)


def test_past_a_batch_only_the_changed_rows_are_decoded(app, past_a_batch, monkeypatch):
    _spoiled_ids, added = past_a_batch
    decoded = []
    real = strict_reader_inventory.certificate_defects
    monkeypatch.setattr(strict_reader_inventory, 'certificate_defects',
                        lambda der: decoded.append(der) or real(der))
    with app.app_context():
        strict_reader_inventory.cached_inventory()
    assert len(decoded) == len(added)


def test_past_a_batch_the_inventory_lists_the_changed_rows_then_drops_them(app, past_a_batch):
    from models import Certificate
    spoiled_ids, added = past_a_batch
    with app.app_context():
        listed = {i['id'] for i in strict_reader_inventory.cached_inventory() if i['type'] == 'certificate'}
        assert listed & set(added) == spoiled_ids
        Certificate.query.filter(Certificate.id.in_(added)).delete(synchronize_session=False)
        db.session.commit()
        listed = {i['id'] for i in strict_reader_inventory.cached_inventory() if i['type'] == 'certificate'}
        assert listed & set(added) == set()
