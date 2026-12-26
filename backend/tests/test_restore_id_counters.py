"""After a restore, the id counter of every table whose ids are never handed out again stands
above every id the restored rows name (#503).

An audit entry restored from another installation names a user, a certificate, an authority,
a template, an SSH CA, an SSH certificate or an SSH host by its id there; the next one created
here must not take that id and inherit its history. Each case runs on installations of its
own, on SQLite and on PostgreSQL.
"""
import pytest
from sqlalchemy import text

from models import db
from services.backup import manifest
from services.backup.restore.audit_ids import ID_LIMIT
from services.database_admin import helpers
from tests.test_restore_audit_ids import PASSWORD, _service, world  # noqa: F401 (fixture)

FOREIGN = 7000
# (table, audit resource_type) of each table of helpers.NEVER_REUSED_IDS
NAMED = [('users', 'user'), ('certificates', 'certificate'), ('certificates', 'csr'),
         ('certificate_authorities', 'ca'), ('certificate_templates', 'template'),
         ('acme_client_accounts', 'acme_client_account'),
         ('ssh_cas', 'ssh_ca'), ('ssh_certificates', 'ssh_certificate'), ('ssh_hosts', 'ssh_host')]


def _audit(resource_type, resource_id):
    from services.audit_service import AuditService
    entry = AuditService.log_action(action='counter_test', resource_type=resource_type,
                                    resource_id=str(resource_id), username='counters')
    assert entry is not None


def _audit_archive():
    return _service().create_backup(
        PASSWORD, include={name: name == 'audit_logs' for name in manifest.SECTIONS})


def _counter(table):
    conn = db.session.connection()
    return helpers.read_id_high_water(conn, conn.dialect.name == 'postgresql')[table]


def _counter_of(table):
    """The counter alone, MAX(id) left out (a table outside NEVER_REUSED_IDS)."""
    conn = db.session.connection()
    if conn.dialect.name == 'postgresql':
        return conn.execute(text("SELECT pg_sequence_last_value(CAST(pg_get_serial_sequence(:t, 'id') "
                                 "AS regclass))"), {'t': table}).scalar() or 0
    return conn.execute(text("SELECT seq FROM sqlite_sequence WHERE name = :t"), {'t': table}).scalar() or 0


@pytest.mark.parametrize('mode', ['replace', 'merge'])
def test_every_counter_goes_past_the_ids_the_restored_audit_names(world, mode):
    source, target = world('source'), world('target')
    with source.on():
        for offset, (_table, resource_type) in enumerate(NAMED):
            _audit(resource_type, FOREIGN + offset)
        blob = _audit_archive()
    with target.on():
        _service().restore_backup(blob, PASSWORD, mode=mode)
        for offset, (table, _type) in enumerate(NAMED):
            assert _counter(table) >= FOREIGN + offset, table
        # The next certificate issued here takes an id no restored entry names
        from models import Certificate
        cert = Certificate(refid='after-restore', descr='after restore')
        db.session.add(cert)
        db.session.commit()
        assert cert.id > FOREIGN + 2


def test_a_counter_stops_at_the_limit_and_the_report_says_so(world):
    source, target = world('source'), world('target')
    with source.on():
        _audit('ca', ID_LIMIT + 5)
        _audit('user', ID_LIMIT + 9)
        blob = _audit_archive()
    with target.on():
        results = _service().restore_backup(blob, PASSWORD, mode='merge')
        assert _counter('certificate_authorities') == ID_LIMIT
        assert _counter('users') == ID_LIMIT
        said = [w for w in results['warnings'] if str(ID_LIMIT) in w]
        assert any('certificate_authorities' in w for w in said), results['warnings']
        assert any('users' in w for w in said), results['warnings']


@pytest.mark.parametrize('table, resource_type', NAMED[-3:])
def test_an_ssh_counter_stops_at_the_limit_and_the_report_says_so(world, caplog, table, resource_type):
    source, target = world('source'), world('target')
    with source.on():
        _audit(resource_type, ID_LIMIT + 3)
        blob = _audit_archive()
    with target.on():
        with caplog.at_level('WARNING'):
            results = _service().restore_backup(blob, PASSWORD, mode='merge')
        assert _counter_of(table) == ID_LIMIT
        assert any(table in w and str(ID_LIMIT) in w for w in results['warnings']), results['warnings']
        # The report says it; the upgrade step's line, "not applied to the id counter", is not logged
        assert not [r for r in caplog.records if '[199]' in r.getMessage()]


def test_a_table_added_to_the_tuple_is_covered_by_its_audit_type(world, monkeypatch):
    monkeypatch.setattr(helpers, 'NEVER_REUSED_IDS',
                        helpers.NEVER_REUSED_IDS + ('ssh_host_enrollment_tokens',))
    monkeypatch.setitem(helpers.AUDIT_TYPES, 'ssh_host_enrollment_tokens', ('ssh_host_token',))
    source, target = world('source'), world('target')
    with source.on():
        _audit('ssh_host_token', FOREIGN)
        blob = _audit_archive()
    with target.on():
        _service().restore_backup(blob, PASSWORD, mode='merge')
        assert _counter_of('ssh_host_enrollment_tokens') >= FOREIGN


def test_the_mapping_names_the_types_of_every_table():
    assert set(helpers.NEVER_REUSED_IDS) <= set(helpers.AUDIT_TYPES)
    assert helpers.AUDIT_TYPES['ssh_certificates'] == ('ssh_certificate',)
    assert helpers.AUDIT_TYPES['ssh_cas'] == ('ssh_ca',)
    assert helpers.AUDIT_TYPES['ssh_hosts'] == ('ssh_host',)


@pytest.mark.parametrize('table, other, column', [('ssh_cas', 'ssh_hosts', 'ssh_ca_id'),
                                                  ('ssh_hosts', 'ssh_host_enrollment_tokens', 'used_by_host_id')])
def test_an_ssh_floor_counts_the_ids_other_tables_name(table, other, column):
    """The floor step 199 seeds with: an id another table still names counts, row gone or not."""
    from services.backup import id_counters

    def scalar(query):
        return 900 if f'FROM {other}' in query and column in query and '<=' in query else 0
    assert id_counters.FLOORS[table](scalar, lambda query: [], lambda *a: True) == 900


@pytest.mark.parametrize('mode', ['replace', 'merge'])
def test_a_row_recreated_from_a_diverged_copy_takes_no_id_its_audit_names(world, mode):
    """The archive of a copy of this database (same installation id, so nothing is marked) whose
    audit names user, template and SSH CA ids this one never handed out: a user, a template and
    an SSH CA recreated under new ids take none of them, whether the audit is replaced or merged."""
    from models import User
    from models.certificate_template import CertificateTemplate
    from models.ssh import SSHCertificateAuthority
    from services.backup.installation import METADATA_KEY, installation_id
    from tests.test_restore_extended_secrets import _ssh_key_material
    from tests.test_restore_object_ids import _forge
    named = 30
    source, target = world('source'), world('target')
    with target.on():
        here = installation_id(create=True)
    with source.on():
        db.session.add(User(username='diverged-user', email='diverged@example.test',
                            password_hash='x' * 32, role='viewer', active=True))
        db.session.add(CertificateTemplate(name='diverged-template', template_type='server',
                                           extensions_template='{}'))
        db.session.add(SSHCertificateAuthority(
            refid='diverged-sshca', descr='diverged SSH CA', ca_type='user',
            public_key='ssh-ed25519 AAAA diverged', private_key=_ssh_key_material(),
            key_type='ed25519', fingerprint='SHA256:diverged', serial_counter=1))
        db.session.commit()
        for value in range(1, named + 1):
            for resource_type in ('user', 'template', 'ssh_ca'):
                _audit(resource_type, value)
        blob = _service().create_backup(PASSWORD, include={
            name: name in ('users', 'certificate_templates', 'ssh_cas', 'audit_logs')
            for name in manifest.SECTIONS})
    blob = _forge(blob, lambda data: data['metadata'].__setitem__(METADATA_KEY, here))
    with target.on():
        _service().restore_backup(blob, PASSWORD, mode=mode)
        recreated = {
            'users': User.query.filter_by(username='diverged-user').one().id,
            'certificate_templates': CertificateTemplate.query.filter_by(name='diverged-template').one().id,
            'ssh_cas': SSHCertificateAuthority.query.filter_by(refid='diverged-sshca').one().id,
        }
        assert all(value > named for value in recreated.values()), recreated
