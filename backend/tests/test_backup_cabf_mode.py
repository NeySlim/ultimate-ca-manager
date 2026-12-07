"""#483: a CA's CA/Browser Forum mode travels in the archive; one written before 3.7 leaves it out."""
import base64
import hashlib
import json
import uuid
from datetime import datetime

import pytest
from cryptography import x509

from models import CA, db
from tests.backup_v3 import as_v3
from tests.test_backup_cross_installation import PASSWORD, Keys, _installation, _only, _service
from tests.test_restore_replace_dependents import _authority_row

COLUMNS = ('cabf_mode', 'cabf_validation_type', 'cabf_enabled_at')


def _as_36(payload):
    """What a 3.6 archive held: no mode columns, and the digest of that section."""
    for row in payload.get('certificate_authorities') or []:
        for column in COLUMNS:
            row.pop(column, None)
    payload['metadata']['section_digests']['certificate_authorities'] = hashlib.sha256(
        json.dumps(payload['certificate_authorities'], sort_keys=True, default=str).encode()).hexdigest()


def test_the_mode_comes_back_and_a_36_archive_leaves_it_off(app, tmp_path):
    include = _only('certificate_authorities')
    refid = f'cabf-ca-{uuid.uuid4().hex[:6]}'
    enabled = datetime(2026, 12, 1, 8, 30)
    with _installation(app, f"sqlite:///{tmp_path / 'source.db'}", Keys(tmp_path, 'source')), \
            app.app_context():
        ca, _key, _cert = _authority_row(refid)
        ca.cabf_mode, ca.cabf_validation_type, ca.cabf_enabled_at = True, 'ov', enabled
        db.session.commit()
        blob = _service().create_backup(PASSWORD, include=include)
    with _installation(app, f"sqlite:///{tmp_path / 'target.db'}", Keys(tmp_path, 'target')), \
            app.app_context():
        _service().restore_backup(blob, PASSWORD, mode='merge')
        row = CA.query.filter_by(refid=refid).one()
        assert (row.cabf_mode, row.cabf_validation_type, row.cabf_enabled_at) == (True, 'ov', enabled)
        db.session.delete(row)
        db.session.commit()
        _service().restore_backup(as_v3(blob, PASSWORD, edit=_as_36), PASSWORD, mode='merge')
        db.session.expire_all()
        row = CA.query.filter_by(refid=refid).one()
        assert (row.cabf_mode, row.cabf_validation_type, row.cabf_enabled_at) == (False, None, None)


def test_a_ca_restored_into_the_mode_is_refused_while_an_older_node_runs_and_audited(app, tmp_path):
    """As turning the mode on: a node older than 3.7 would sign for it unchecked; the change is audited."""
    from models import AuditLog
    from models.cluster import ClusterNode
    from services.backup.errors import BackupSchemaError
    from utils.datetime_utils import utc_now
    include = _only('certificate_authorities')
    refid = f'cabf-ca-{uuid.uuid4().hex[:6]}'
    with _installation(app, f"sqlite:///{tmp_path / 'source.db'}", Keys(tmp_path, 'source')), \
            app.app_context():
        ca, _key, _cert = _authority_row(refid)
        ca.cabf_mode, ca.cabf_validation_type, ca.cabf_enabled_at = True, 'dv', datetime(2026, 12, 1)
        db.session.commit()
        blob = _service().create_backup(PASSWORD, include=include)
    with _installation(app, f"sqlite:///{tmp_path / 'target.db'}", Keys(tmp_path, 'target')), \
            app.app_context():
        now = utc_now()
        db.session.add(ClusterNode(node_id='old-node', started_at=now, heartbeat_at=now, is_leader=False,
                                   version='3.6', instance_token='t' * 32))
        db.session.commit()
        with pytest.raises(BackupSchemaError, match='3.7'):
            _service().restore_backup(blob, PASSWORD, mode='merge')
        assert CA.query.filter_by(refid=refid).first() is None
        ClusterNode.query.filter_by(node_id='old-node').delete()
        db.session.commit()
        _service().restore_backup(blob, PASSWORD, mode='merge')
        row = CA.query.filter_by(refid=refid).one()
        assert row.cabf_mode is True
        assert AuditLog.query.filter(AuditLog.details.like('%restored: cabf_mode off -> on%')).count() == 1


def _without_generated_keys(payload):
    """An archive that says nothing of the keys UCM generated (3.6, or the section left out)."""
    payload.pop('generated_keys', None)
    for announced in ('section_digests', 'sections'):
        if isinstance(payload['metadata'].get(announced), dict):
            payload['metadata'][announced].pop('generated_keys', None)


@pytest.mark.parametrize('mode', ['merge', 'replace'])
def test_an_archive_without_generated_keys_presumes_the_keys_it_brings(app, tmp_path, mode):
    """BR 6.1.1.3: as step 192 does at the upgrade, a key held is presumed generated, unless the row says so."""
    from models import Certificate
    from models.generated_key import generated_key_origin, remember_generated_key
    from tests.test_restore_replace_dependents import _certificate_row
    include = _only('certificate_authorities', 'certificates', 'generated_keys')
    refid = f'cabf-keys-{uuid.uuid4().hex[:6]}'
    with _installation(app, f"sqlite:///{tmp_path / 'source.db'}", Keys(tmp_path, 'source')), \
            app.app_context():
        issuer = _authority_row(refid)
        leaf = _certificate_row(f'{refid}-leaf', issuer)
        leaf_row = leaf[0] if isinstance(leaf, tuple) else leaf
        leaf_row.imported_from = 'generated'
        keys = {'ca': issuer[1].public_key(), 'leaf': Certificate.query.filter_by(refid=f'{refid}-leaf').one()}
        keys['leaf'] = x509.load_pem_x509_certificate(base64.b64decode(keys['leaf'].crt)).public_key()
        for key in keys.values():
            remember_generated_key(key)
        db.session.commit()
        blob = _service().create_backup(PASSWORD, include=include)
    with _installation(app, f"sqlite:///{tmp_path / 'target.db'}", Keys(tmp_path, 'target')), \
            app.app_context():
        _service().restore_backup(as_v3(blob, PASSWORD, edit=_without_generated_keys), PASSWORD, mode=mode)
        assert generated_key_origin(keys['ca']) == 'presumed'
        assert generated_key_origin(keys['leaf']) == 'generated'


def test_presuming_reads_a_v4_store_row_by_row_with_one_insert_per_batch(app, tmp_path, monkeypatch):
    """The certificates section is never loaded whole, and the keys are recorded by batch."""
    import datetime as dt
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    from models.generated_key import generated_key_origin
    from services.backup import restore_core
    from services.backup.section_store import SectionStore
    now = dt.datetime.now(dt.timezone.utc)
    keys, rows = [], []
    for n in range(5):
        key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f'presumed-{n}')])
        cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
                .serial_number(x509.random_serial_number()).not_valid_before(now)
                .not_valid_after(now + dt.timedelta(days=1)).sign(key, hashes.SHA256()))
        keys.append(key.public_key())
        rows.append({'certificate_pem': cert.public_bytes(serialization.Encoding.PEM).decode(),
                     'private_key_pem_encrypted': 'held', 'imported_from': 'import'})
    loaded, inserts = [], []
    real_get = SectionStore.__getitem__
    monkeypatch.setattr(SectionStore, '__getitem__', lambda self, name: (loaded.append(name), real_get(self, name))[1])

    def count(conn, cursor, statement, *args):
        if statement.lstrip().upper().startswith('INSERT INTO GENERATED_KEYS'):
            inserts.append(statement)
    with app.app_context(), SectionStore(str(tmp_path)) as store:
        from sqlalchemy import event
        event.listen(db.engine, 'before_cursor_execute', count)
        store.add_part('certificate_authorities', 0, [])
        store.add_part('certificates', 0, rows[:3])
        store.add_part('certificates', 1, rows[3:])
        store.add_part('hsm_keys', 0, [])
        store.seal()
        try:
            assert restore_core._presume_archived_keys(store) == 5
            assert 'certificates' not in loaded
            assert len(inserts) == 1
            assert {generated_key_origin(k) for k in keys} == {'presumed'}
        finally:
            event.remove(db.engine, 'before_cursor_execute', count)
            db.session.rollback()


def test_an_archive_without_generated_keys_presumes_its_ssh_keys(app, tmp_path):
    """The SSH keys of SSH CAs and deployment targets are presumed too, as step 192 presumes them."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from models.generated_key import generated_key_origin
    from services.backup import restore_core
    from services.backup.section_store import SectionStore
    keys = [ec.generate_private_key(ec.SECP256R1()).public_key() for _ in range(2)]
    openssh = [k.public_bytes(serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH).decode()
               for k in keys]
    with app.app_context(), SectionStore(str(tmp_path)) as store:
        for name in ('certificate_authorities', 'certificates', 'hsm_keys'):
            store.add_part(name, 0, [])
        store.add_part('ssh_cas', 0, [{'public_key': openssh[0]}])
        store.add_part('deploy_targets', 0, [{'public_key': openssh[1]}, {'public_key': ''}])
        store.seal()
        try:
            assert restore_core._presume_archived_keys(store) == 2
            assert [generated_key_origin(k) for k in keys] == ['presumed', 'presumed']
        finally:
            db.session.rollback()
