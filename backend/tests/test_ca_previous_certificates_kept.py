"""Every certificate a CA loses to another one is kept, and its issuer answers for it until its end
(RFC 5280 §4.1.2.5, RFC 6960 §2.2)."""
import base64
from datetime import datetime, timedelta, timezone

import pytest

from models import CA, db
from models.ca_previous_certificate import CAPreviousCertificate
from tests.fixtures.ca_key_world import build_key_world, crl_entries, fingerprint, ocsp_status
from tests.fixtures.cross_pki import make_cert, new_key, pem
from utils.datetime_utils import utc_now
from utils.serial_format import format_serial_colon

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


@pytest.fixture
def world(app, auth_client):
    return build_key_world(app, crosses=False)


def _install(auth_client, world, cert, **body):
    r = auth_client.post(f'/api/v2/cas/{world.ca}/certificate', json={'pem_content': pem(cert), **body})
    assert r.status_code == 200, r.data
    return r


def _upload(auth_client, route, cert, key=None):
    import io
    from tests.fixtures.cross_pki import key_pem
    body = pem(cert) + (key_pem(key) if key is not None else '')
    r = auth_client.post(route, data={'file': (io.BytesIO(body.encode()), 'ca.pem')},
                         content_type='multipart/form-data')
    assert r.status_code == 200, r.data
    return r


def _renew(auth_client, world, cert):
    assert auth_client.post(f'/api/v2/cas/{world.ca}/renew-csr', json={}).status_code == 200
    _install(auth_client, world, cert)


REPLACEMENTS = {
    'reinstalled': _install,
    'csr_renewal': _renew,
    'imported': lambda client, world, cert: _upload(client, '/api/v2/cas/import', cert),
    'imported among the certificates': lambda client, world, cert: _upload(client, '/api/v2/certificates/import', cert),
}


@pytest.mark.parametrize('how', REPLACEMENTS)
def test_the_replaced_certificate_is_kept_with_its_reason_and_shown(app, auth_client, world, how):
    if how == 'csr_renewal':
        with app.app_context():
            db.session.get(CA, world.ca).imported_from = 'external_csr'
            db.session.commit()
    REPLACEMENTS[how](auth_client, world, world.renewed)
    detail = auth_client.get(f'/api/v2/cas/{world.ca}').get_json()['data']
    assert detail['serial_number'] == format_serial_colon(world.renewed.serial_number)
    [kept] = detail['previous_certificates']
    assert kept['fingerprint_sha256'] == fingerprint(world.current)
    assert kept['reason'] == how.split()[0] and kept['replaced_by'] == 'admin'
    assert kept['serial_number'] == str(world.current.serial_number)
    assert kept['issuer'] == world.current.issuer.rfc4514_string()
    assert (kept['revoked'], kept['expired']) == (False, False)
    r = auth_client.get(f"/api/v2/cas/{world.ca}/previous-certificates/{kept['id']}")
    assert r.status_code == 200 and r.data.decode().strip() == pem(world.current).strip()
    with app.app_context():
        row = db.session.get(CAPreviousCertificate, kept['id'])
        assert row.issuer_caref == db.session.get(CA, world.r1).refid
        assert row.valid_to == world.current.not_valid_after_utc.replace(tzinfo=None)


def test_the_first_certificate_of_a_pending_ca_replaces_nothing(app, auth_client, world):
    with app.app_context():
        ca = db.session.get(CA, world.ca)
        ca.crt = ''
        db.session.commit()
    _install(auth_client, world, world.current)
    assert auth_client.get(f'/api/v2/cas/{world.ca}').get_json()['data']['previous_certificates'] == []


def test_the_issuer_answers_good_for_it_then_revoked(app, auth_client, world):
    _install(auth_client, world, world.renewed)
    with app.app_context():
        assert ocsp_status(world.r1, world.current) == 'good'
        assert ocsp_status(world.r1, world.renewed) == 'good'
        assert ocsp_status(world.r2, world.current) == 'unknown'
        row = CAPreviousCertificate.query.filter_by(ca_id=world.ca).one()
        row.revoked, row.revoked_at, row.revoke_reason = True, utc_now(), 'superseded'
        db.session.commit()
        assert ocsp_status(world.r1, world.current) == 'revoked'
        entries = crl_entries(world.r1)
        assert world.current.serial_number in entries and world.renewed.serial_number not in entries


def test_a_revoked_one_leaves_the_crl_once_expired(app, auth_client, world):
    _install(auth_client, world, world.renewed)
    with app.app_context():
        row = CAPreviousCertificate.query.filter_by(ca_id=world.ca).one()
        row.revoked, row.revoked_at, row.valid_to = True, utc_now(), utc_now() - timedelta(days=1)
        db.session.commit()
        # RFC 5280 3.3: on the first CRL signed after its end, on none after that
        assert world.current.serial_number in crl_entries(world.r1)
        row.revoked_at = row.valid_to
        db.session.commit()
        assert world.current.serial_number not in crl_entries(world.r1)


def test_the_issuer_is_found_again_when_the_link_is_missing(app, auth_client, world):
    _install(auth_client, world, world.renewed)
    with app.app_context():
        CAPreviousCertificate.query.filter_by(ca_id=world.ca).one().issuer_caref = None
        db.session.commit()
        assert ocsp_status(world.r1, world.current) == 'good'


def test_every_replacement_adds_one_and_a_certificate_back_in_place_is_no_longer_previous(app, auth_client, world):
    from services.ca import previous_certs
    third = world.sign('r1', days=330, not_before=datetime.now(timezone.utc) - timedelta(hours=1))
    _install(auth_client, world, world.renewed)
    _install(auth_client, world, third)
    with app.app_context():
        ca = db.session.get(CA, world.ca)
        kept = lambda: {r.fingerprint_sha256 for r in CAPreviousCertificate.query.filter_by(ca_id=world.ca)}  # noqa: E731
        assert kept() == {fingerprint(world.current), fingerprint(world.renewed)}
        previous_certs.keep(ca, world.current, previous_certs.IMPORTED)
        db.session.commit()
        assert kept() == {fingerprint(world.renewed), fingerprint(third)}


def test_its_revocation_follows_it(app, auth_client, world):
    """Revoked, then replaced by a new certificate: the new one is good, the old one stays revoked."""
    r = auth_client.post(f'/api/v2/cas/{world.ca}/revoke', json={'reason': 'superseded'})
    assert r.status_code == 200, r.data
    _upload(auth_client, '/api/v2/cas/import', world.renewed)
    detail = auth_client.get(f'/api/v2/cas/{world.ca}').get_json()['data']
    assert detail['revoked'] is False
    assert [(p['revoked'], p['revoke_reason']) for p in detail['previous_certificates']] == [(True, 'superseded')]
    with app.app_context():
        assert ocsp_status(world.r1, world.current) == 'revoked'
        assert ocsp_status(world.r1, world.renewed) == 'good'


def test_a_reissued_root_keeps_naming_its_issuer(app):
    """A self-signed root replaced: its issuer is itself, no CA of UCM answers for it as an issued certificate."""
    from services.ca import cross_certs, previous_certs
    from tests.fixtures.ca_key_world import store_ca
    key = new_key()
    root, later = make_cert('KW alone', key), make_cert('KW alone', key, days=700)
    with app.app_context():
        ca = store_ca(root, key)
        # Its certificate by another CA, held as a record of its own, signed nothing either
        store_ca(make_cert('KW alone', key, 'KW other', new_key()), key)
        row = previous_certs.keep(ca, later, previous_certs.IMPORTED)
        ca.crt = base64.b64encode(pem(later).encode()).decode()
        db.session.commit()
        assert row.issuer == 'CN=KW alone' and row.issuer_caref is None
        assert cross_certs.issuer_of(row) is None


def test_a_merge_restore_leaves_a_ca_on_the_certificate_installed_since(app, auth_client, world):
    """The archive was taken before the renewal: its certificate stays the previous one it became."""
    from services.backup_service import BackupService
    with app.app_context():
        archive = BackupService().create_backup('Archive-Password-1')
        if isinstance(archive, tuple):
            archive = archive[0]
    _install(auth_client, world, world.renewed)
    with app.app_context():
        results = BackupService().restore_backup(archive, 'Archive-Password-1', mode='merge')
        db.session.expire_all()
        ca = db.session.get(CA, world.ca)
        assert ca.serial_number == str(world.renewed.serial_number) and ca.has_private_key
        [kept] = CAPreviousCertificate.query.filter_by(ca_id=world.ca).all()
        assert kept.fingerprint_sha256 == fingerprint(world.current)
        [line] = results['kept_certificates']
        assert str(world.renewed.serial_number) in line and str(world.current.serial_number) in line
        assert ocsp_status(world.r1, world.renewed) == ocsp_status(world.r1, world.current) == 'good'


def test_a_merge_restore_never_lifts_the_revocation_of_a_previous_certificate(app, auth_client, world):
    from services.backup_service import BackupService
    _install(auth_client, world, world.renewed)
    with app.app_context():
        archive = BackupService().create_backup('Archive-Password-1')
        row = CAPreviousCertificate.query.filter_by(ca_id=world.ca).one()
        row.revoked, row.revoked_at, row.revoke_reason = True, utc_now(), 'keyCompromise'
        db.session.commit()
        BackupService().restore_backup(archive, 'Archive-Password-1', mode='merge')
        db.session.expire_all()
        row = CAPreviousCertificate.query.filter_by(ca_id=world.ca).one()
        assert row.revoked and row.revoke_reason == 'keyCompromise'


def test_a_cabf_root_publishes_the_ca_compromise_of_a_replaced_certificate(app, auth_client, world):
    """BR 7.2.2: cACompromise is listed for a CA certificate, a replaced one included."""
    from services.cabf.revocation import ca_certificate_serials
    _install(auth_client, world, world.renewed)
    with app.app_context():
        assert world.current.serial_number in ca_certificate_serials(db.session.get(CA, world.r1))
