"""Certificates and authorities keep their archived id through a replacement, so the audit
entries naming them are their own history (#503).

A replacement whose audit log is the archive's, or which restores this very database, writes
each certificate and authority back under its archived id. Otherwise, or when the id is held
here, the row takes a new id and the restored entries naming an id that is not that object's
here are marked (foreign_resource): the history of an object here leaves them out. Each case
runs on installations of its own, on SQLite and on PostgreSQL.
"""
import pytest
from cryptography.fernet import Fernet
from sqlalchemy import update

from models import CA, AuditLog, Certificate, db
from services.backup import manifest
from tests.test_restore_audit_ids import PASSWORD, _forged, _service, _verify, world  # noqa: F401

PKI = ('certificate_authorities', 'certificates')


def _say(resource_type, resource_id, action):
    from services.audit_service import AuditService
    assert AuditService.log_action(action=action, resource_type=resource_type,
                                   resource_id=str(resource_id), username='object-ids') is not None


def _source_pki():
    """Ids no fresh installation hands out first: CA 31, certificates 57 and 60 (60 renews 57),
    and a certificate 58 deleted before the backup, each with its history."""
    db.session.add(CA(id=31, refid='ca-a', descr='CA A', crt=''))
    db.session.add(Certificate(id=57, refid='cert-a', descr='cert A', caref='ca-a'))
    db.session.add(Certificate(id=60, refid='cert-b', descr='cert B', caref='ca-a',
                               related_certificate_id=57))
    db.session.commit()
    # As handing them out would have: an explicit id leaves a PostgreSQL sequence where it was
    from services.backup.id_counters import raise_counter
    raise_counter('certificate_authorities', 31)
    raise_counter('certificates', 60)
    db.session.commit()
    _say('ca', 31, 'ca_created')
    _say('certificate', 57, 'certificate_issued_a')
    _say('certificate', 58, 'certificate_deleted_gone')
    _say('certificate', 60, 'certificate_issued_b')


def _backup(*names):
    return _service().create_backup(
        PASSWORD, include={name: name in names for name in manifest.SECTIONS})


def _restore(blob, mode='replace'):
    results = _service().restore_backup(blob, PASSWORD, mode=mode)
    db.session.expire_all()
    return results


def _id(model, refid):
    return model.query.filter_by(refid=refid).one().id


def _history(resource_type, resource_id, include_foreign=False):
    from services.audit.query import AuditQueryMixin
    query = AuditQueryMixin._filtered_query(resource_type=resource_type, resource_id=str(resource_id),
                                            include_foreign=include_foreign)
    return sorted(entry.action for entry in query.all())


def _marked():
    return sorted((e.resource_type, e.resource_id, e.action)
                  for e in AuditLog.query.filter(AuditLog.foreign_resource.is_(True)).all())


def _warned(results, *words):
    return [w for w in results.get('warnings') or [] if all(word in w for word in words)]


def _new_certificate(refid):
    cert = Certificate(refid=refid, descr=refid)
    db.session.add(cert)
    db.session.commit()
    return cert.id


class TestAReplacementWithTheArchivedAudit:
    def test_every_object_keeps_its_id_and_its_own_history(self, world):
        source, target = world('source'), world('target')
        with source.on():
            _source_pki()
            blob = _backup(*PKI, 'audit_logs')
        with target.on():
            _new_certificate('fresh-here')
            results = _restore(blob)

            assert (_id(CA, 'ca-a'), _id(Certificate, 'cert-a'), _id(Certificate, 'cert-b')) == (31, 57, 60)
            assert _history('certificate', 57) == ['certificate_issued_a']
            assert _history('certificate', 60) == ['certificate_issued_b']
            assert _history('ca', 31) == ['ca_created']
            # References follow by identity, onto the id kept
            assert db.session.get(Certificate, 60).related_certificate_id == 57
            assert _marked() == []
            assert _warned(results, 'naming no object here') == []
            assert _verify()['error_count'] == 0
            # Nothing issued from now on takes an id the restored history names
            assert _new_certificate('after-restore') > 60

    def test_an_id_held_here_gives_a_new_id_and_marks_the_entries_naming_it(self, world):
        source, target = world('source'), world('target')
        with source.on():
            _source_pki()
            blob = _backup(*PKI, 'audit_logs')
        with target.on():
            # cert-b is here under 57, the id cert-a has in the archive
            db.session.add(Certificate(id=57, refid='cert-b', descr='cert B here'))
            db.session.commit()
            results = _restore(blob)

            a, b = _id(Certificate, 'cert-a'), _id(Certificate, 'cert-b')
            assert b == 57 and a not in (57, 60)
            assert _warned(results, 'certificates cert-a', '57', 'new id')
            # 57 is cert-b here: neither cert-a's entries nor cert-b's archived ones (under 60) are its
            assert _history('certificate', 57) == []
            assert _history('certificate', 60) == []
            assert _marked() == [('certificate', '57', 'certificate_issued_a'),
                                 ('certificate', '60', 'certificate_issued_b')]
            assert _history('certificate', 57, include_foreign=True) == ['certificate_issued_a']
            assert db.session.get(Certificate, b).related_certificate_id == a
            assert _verify()['error_count'] == 0


class TestAReplacementWithoutTheArchivedAudit:
    def test_new_ids_as_before(self, world):
        source, target = world('source'), world('target')
        with source.on():
            _source_pki()
            blob = _backup(*PKI)
        with target.on():
            results = _restore(blob)
            assert _id(CA, 'ca-a') != 31
            assert {_id(Certificate, 'cert-a'), _id(Certificate, 'cert-b')}.isdisjoint({57, 60})
            assert db.session.get(Certificate, _id(Certificate, 'cert-b')).related_certificate_id == \
                _id(Certificate, 'cert-a')
            assert _warned(results, 'earlier version') == []


def _without_object_ids(data):
    for name in PKI:
        for row in data[name]:
            row.pop('id', None)


def _forge(blob, mutate):
    from tests.test_backup_hostile_corpus import _reseal
    _key, data = _service()._decrypt_framed(blob, PASSWORD)
    mutate(data)
    return _reseal(blob, data)


class TestAnArchiveWithoutObjectIds:
    def test_new_ids_a_warning_and_the_entries_of_those_objects_marked(self, world):
        source, target = world('source'), world('target')
        with source.on():
            _source_pki()
            blob = _forge(_backup(*PKI, 'audit_logs'), _without_object_ids)
        with target.on():
            results = _restore(blob)
            assert _id(Certificate, 'cert-a') != 57
            assert _warned(results, 'certificates', 'earlier version')
            assert _warned(results, 'certificate_authorities', 'earlier version')
            assert {(t, i) for t, i, _a in _marked()} == {
                ('ca', '31'), ('certificate', '57'), ('certificate', '58'), ('certificate', '60')}
            assert _verify()['error_count'] == 0


class TestAMerge:
    def test_entries_from_another_installation_are_marked_and_the_chain_is_unchanged(self, world):
        source, target = world('source'), world('target')
        with source.on():
            _source_pki()
            blob = _backup(*PKI, 'audit_logs')
            seals = sorted(e.entry_hash for e in AuditLog.query.all())
        with target.on():
            here = _new_certificate('local-57')
            _say('certificate', here, 'local_entry')
            before = {code['code'] for code in _verify()['errors']}
            results = _restore(blob, 'merge')

            imported = AuditLog.query.filter(AuditLog.entry_hash.in_(seals)).all()
            assert imported and all(e.foreign_resource for e in imported)
            assert sorted(e.entry_hash for e in imported) == seals
            assert _history('certificate', here) == ['local_entry']
            assert _warned(results, 'naming no object here')
            after = _verify()
            assert 'marked_here' not in {e['code'] for e in after['errors']}
            assert {e['code'] for e in after['errors']} - before <= {'tampered', 'link'}

    def test_a_merge_of_its_own_backup_marks_nothing(self, world):
        here = world('here')
        with here.on():
            _source_pki()
            blob = _backup(*PKI, 'audit_logs')
            results = _restore(blob, 'merge')
            assert _marked() == []
            assert _warned(results, 'naming no object here') == []

    def test_a_mark_the_archive_carries_never_lands_on_an_entry_here(self, world):
        here = world('here')
        with here.on():
            _source_pki()

            def marked(data):
                for row in data['audit_logs']:
                    row['foreign_resource'] = True
            blob = _forge(_backup(*PKI, 'audit_logs'), marked)
            _restore(blob, 'merge')
            assert _marked() == []


class TestTheSameInstallation:
    def test_a_deleted_certificate_comes_back_under_its_id_with_its_history(self, world):
        here = world('here')
        with here.on():
            _source_pki()
            blob = _backup(*PKI)
            db.session.delete(db.session.get(Certificate, 60))
            db.session.commit()
            _restore(blob)
            assert _id(Certificate, 'cert-b') == 60
            assert _history('certificate', 60) == ['certificate_issued_b']

    def test_an_id_this_database_never_handed_out_is_not_taken(self, world):
        here = world('here')
        with here.on():
            _source_pki()

            def far(data):
                for row in data['certificates']:
                    if row['refid'] == 'cert-b':
                        row['id'] = 9000
            blob = _forge(_backup(*PKI), far)
            db.session.delete(db.session.get(Certificate, 60))
            db.session.commit()
            _restore(blob)
            assert _id(Certificate, 'cert-b') not in (60, 9000)


class TestAnOlderRestorer:
    def test_an_archived_id_and_an_unknown_column_are_ignored_by_the_columns_it_applies(self, app):
        """What 3.9 does with an archive of this version: apply_columns skips the id and any
        column its models lack."""
        from services.backup.restore import RestorePlan
        from services.backup.restore.apply import apply_columns
        with app.app_context():
            cert = Certificate(refid='older', descr='older')
            row = {'refid': 'older', 'descr': 'older', 'id': 4242, 'a_column_of_a_later_version': 1}
            assert apply_columns(cert, 'certificates', row, RestorePlan()) is True
            assert cert.id is None


def _shared_world(world):
    """Source and target sealing under one master key, as a recovery with the original key does."""
    master = Fernet.generate_key().decode('ascii')
    return world('source', master), world('target', master)


class TestAnotherInstallationSharingTheMasterKey:
    """Entries of the source verify here under the shared key: being sealed by this key says
    nothing of where they were written, so the restore marks them all the same and seals a
    record of what it marked, which the verification accepts."""

    def test_an_id_held_here_marks_the_entries_naming_it(self, world):
        source, target = _shared_world(world)
        with source.on():
            _source_pki()
            blob = _backup(*PKI, 'audit_logs')
        with target.on():
            db.session.add(Certificate(id=57, refid='cert-b', descr='cert B here'))
            db.session.commit()
            results = _restore(blob)

            assert _history('certificate', 57) == []
            assert _marked() == [('certificate', '57', 'certificate_issued_a'),
                                 ('certificate', '60', 'certificate_issued_b')]
            assert _warned(results, 'sealed on this installation') == []
            assert _warned(results, '2 restored audit log entries', 'naming no object here')
            report = _verify()
            assert report['error_count'] == 0, report['errors']
            assert report['status'] == 'intact'
            # The record names the two entries, not the one between them, which it leaves unmarked
            between = AuditLog.query.filter_by(action='certificate_deleted_gone').one().id
            db.session.execute(update(AuditLog).where(AuditLog.id == between).values(foreign_resource=True))
            db.session.commit()
            assert [(e['id'], e['code']) for e in _verify()['errors']] == [(between, 'marked_here')]

    def test_the_record_names_who_restored_and_leaves_for_syslog(self, world, monkeypatch):
        from services.audit import staging
        from services.audit.chain import MARKS_ACTION
        from services.backup.restore import transaction
        sent = []
        monkeypatch.setattr(staging, 'forward_to_syslog', lambda entry, reload=True: sent.append(entry.action))
        source, target = _shared_world(world)
        with source.on():
            _source_pki()
            blob = _backup(*PKI, 'audit_logs')
        with target.on():
            db.session.add(Certificate(id=57, refid='cert-b', descr='cert B here'))
            db.session.commit()
            with transaction.acting('alice'):
                _restore(blob)
            record = AuditLog.query.filter_by(action=MARKS_ACTION).one()
            # As the purge record: the journal's own entry, named after the operator
            assert (record.username, record.resource_type) == ('alice', 'audit_log')
            assert MARKS_ACTION in sent

    def test_a_record_that_cannot_be_staged_fails_the_restore_whole(self, world, monkeypatch):
        source, target = _shared_world(world)
        with source.on():
            _source_pki()
            blob = _backup(*PKI, 'audit_logs')
        with target.on():
            db.session.add(Certificate(id=57, refid='cert-b', descr='cert B here'))
            db.session.commit()
            before = sorted((e.id, e.action) for e in AuditLog.query.all())
            monkeypatch.setattr('services.audit.staging.stage_audit_entry', lambda **fields: None)
            with pytest.raises(Exception):
                _restore(blob)
            db.session.rollback()
            db.session.expire_all()
            # Marks without their record would be anomalies: nothing of the restore is committed
            assert sorted((e.id, e.action) for e in AuditLog.query.all()) == before
            assert _marked() == []
            assert Certificate.query.filter_by(refid='cert-a').first() is None

    def test_an_archive_without_object_ids_marks_the_entries_of_those_objects(self, world):
        source, target = _shared_world(world)
        with source.on():
            _source_pki()
            blob = _forge(_backup(*PKI, 'audit_logs'), _without_object_ids)
        with target.on():
            _restore(blob)
            assert {(t, i) for t, i, _a in _marked()} == {
                ('ca', '31'), ('certificate', '57'), ('certificate', '58'), ('certificate', '60')}
            assert _verify()['error_count'] == 0

    def test_a_recovery_onto_a_fresh_installation_reports_no_entry_as_sealed_here(self, world):
        source, target = _shared_world(world)
        with source.on():
            _source_pki()
            # Entries naming objects the archive does not restore here under their id
            _say('user', 5, 'user_created')
            _say('group', 3, 'group_created')
            blob = _backup(*PKI, 'audit_logs')
        with target.on():
            results = _restore(blob)
            assert _warned(results, 'sealed on this installation') == []
            assert _history('certificate', 57) == ['certificate_issued_a']
            assert _history('ca', 31) == ['ca_created']
            assert _verify()['error_count'] == 0

    def test_the_record_covers_a_range_verified_without_it_and_nothing_marked_later(self, world):
        from services.audit_service import AuditService
        source, target = _shared_world(world)
        with source.on():
            _source_pki()
            blob = _forge(_backup(*PKI, 'audit_logs'), _without_object_ids)
        with target.on():
            _restore(blob)
            marked = sorted(e.id for e in AuditLog.query.filter(AuditLog.foreign_resource.is_(True)))
            assert marked
            assert AuditService.verify_integrity(marked[0], marked[-1])['error_count'] == 0
            # A mark set by hand on an entry the restore did not mark is still an anomaly
            _say('certificate', 57, 'local_after_restore')
            later = AuditLog.query.filter_by(action='local_after_restore').one().id
            db.session.execute(update(AuditLog).where(AuditLog.id == later).values(foreign_resource=True))
            db.session.commit()
            report = _verify()
            assert [(e['id'], e['code']) for e in report['errors']] == [(later, 'marked_here')], report

    def test_entries_marked_elsewhere_and_back_under_the_key_verify(self, world):
        # Key K, then another key, then K again: the marks set on the middle installation
        # arrive with entries that verify under K, so this restore attests them
        master = Fernet.generate_key().decode('ascii')
        first, middle, last = world('first', master), world('middle', Fernet.generate_key().decode('ascii')), world('last', master)
        with first.on():
            _source_pki()
            _say('user', 5, 'user_created')
            blob = _backup(*PKI, 'audit_logs')
        with middle.on():
            _restore(blob)
            assert ('user', '5', 'user_created') in _marked()
            blob = _backup(*PKI, 'audit_logs')
        with last.on():
            _restore(blob)
            assert ('user', '5', 'user_created') in _marked()
            report = _verify()
            assert report['error_count'] == 0, report['errors']
            assert report['status'] == 'intact'
