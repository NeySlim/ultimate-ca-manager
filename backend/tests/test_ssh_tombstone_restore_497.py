"""A KRL tombstone revokes what a restore brings back (#497): a deleted revoked SSH certificate
without expiry keeps its KRL line, so a merged archive row that line revokes (its serial, or the
key ID of a serial 0 tombstone) is revoked with it, never left valid beside its KRL. SQLite and PostgreSQL."""
import os
import uuid
from datetime import datetime

import pytest

from models import db
from tests.fresh_app import fresh_app_fixtures
from tests.test_backup_cross_installation import Keys, _installation
from tests.test_restore_merge_kept_states import _archive, _merge, _pubkey
from tests.test_restore_reference_resolution_pg import _a_schema_of_our_own

app, auth_client, create_ca, create_cert, create_user = fresh_app_fixtures()

_PG_URL = os.environ.get('UCM_TEST_PG_URL')
ENGINES = [
    'sqlite',
    pytest.param('postgresql', marks=[
        pytest.mark.postgres,
        pytest.mark.skipif(not _PG_URL, reason='UCM_TEST_PG_URL not set')]),
]


@pytest.fixture(scope='module', params=ENGINES)
def installation(request, app, tmp_path_factory):
    directory = tmp_path_factory.mktemp('ssh-tombstone-restore')
    keys = Keys(directory, f'ssh-tombstone-{request.param}')
    if request.param == 'sqlite':
        with _installation(app, f"sqlite:///{directory / 'target.db'}", keys), app.app_context():
            yield request.param
        return
    with _a_schema_of_our_own(f'ssh_tomb_{uuid.uuid4().hex[:10]}') as url:
        with _installation(app, url, keys, is_postgresql=True), app.app_context():
            yield request.param
            db.session.rollback()


def _ca():
    from services.ssh_ca_service import SSHCAService
    return SSHCAService.create_ca(descr=f'tomb {uuid.uuid4().hex[:8]}', ca_type='user', key_type='ed25519',
                                  username='t', allow_any_principal=True, allow_custom_key_id=True).id


def _revoked(row_id):
    from models.ssh import SSHCertificate
    db.session.expire_all()
    return db.session.get(SSHCertificate, row_id).revoked


def test_a_merged_row_the_tombstone_of_its_serial_revokes_is_revoked(installation):
    from models.ssh import SSHCertificate
    from services.ssh_cert import SSHCertificateService
    ca_id = _ca()
    cert = SSHCertificateService.sign_certificate(ca_id, _pubkey(), 'user', ['tomb'], no_expiry=True)
    refid, serial = cert.refid, cert.serial
    master, payload = _archive(('ssh_cas', 'ssh_certificates'))
    SSHCertificateService.revoke_certificate(cert.id, reason='keyCompromise', username='t')
    SSHCertificateService.delete_certificate(cert.id)

    _merge(master, payload)

    db.session.expire_all()
    back = SSHCertificate.query.filter_by(refid=refid).one()
    assert back.serial == serial and back.revoked, (back.serial, back.revoked)
    assert back.revoke_reason == 'keyCompromise'


def test_settling_revokes_the_bearer_of_a_serial_0_tombstone_key_id(installation):
    from models.ssh import SSHRevocationTombstone
    from services.ssh_cert import SSHCertificateService
    from utils import ssh_serials
    ca_id = _ca()
    bearer = SSHCertificateService.sign_certificate(ca_id, _pubkey(), 'user', ['tomb'], key_id='gone-497').id
    other = SSHCertificateService.sign_certificate(ca_id, _pubkey(), 'user', ['tomb'], key_id='kept-497').id
    # As a restore leaves them: the tombstone of a deleted serial 0 certificate, a valid bearer of its key ID
    db.session.add(SSHRevocationTombstone(ssh_ca_id=ca_id, serial=0, key_id='gone-497', line='id: gone-497',
                                          revoked_at=datetime(2026, 6, 1), revoke_reason='superseded'))
    db.session.flush()
    ssh_serials.settle_marks(ssh_serials.session_run)
    db.session.commit()
    assert _revoked(bearer) and not _revoked(other)
