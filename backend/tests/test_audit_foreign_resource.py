"""The mark of an audit entry naming no object here (foreign_resource, #503) is outside its seal:
setting it changes no seal and no verification, except that an entry sealed under this
installation's own key cannot carry it unseen (it would hide a local entry from a history)."""
import pytest
from cryptography.fernet import Fernet
from sqlalchemy import text

from models import AuditLog, db
from tests.test_restore_audit_ids import _entries, _verify, world  # noqa: F401 (fixture)


def _mark(entry_id):
    db.session.execute(text("UPDATE audit_logs SET foreign_resource = :t WHERE id = :i"),
                       {'t': True, 'i': entry_id})
    db.session.commit()
    db.session.expire_all()


@pytest.mark.parametrize('keyed', [False, True], ids=['sha256', 'hmac'])
def test_the_mark_is_not_sealed(world, keyed):
    here = world('here', Fernet.generate_key().decode('ascii') if keyed else None)
    with here.on():
        ids = _entries('mark', 3)
        entry = db.session.get(AuditLog, ids[1])
        from services.audit.chain import chain_key
        key = chain_key()
        before = entry.compute_hash(entry.prev_hash, key[0] if keyed else None)
        assert before == entry.entry_hash
        entry.foreign_resource = True
        assert entry.compute_hash(entry.prev_hash, key[0] if keyed else None) == before
        db.session.rollback()


def test_a_marked_entry_without_a_key_here_verifies(world):
    here = world('here')
    with here.on():
        ids = _entries('mark', 3)
        _mark(ids[1])
        report = _verify()
        assert report['error_count'] == 0, report['errors']


def test_a_marked_entry_sealed_under_the_key_here_is_an_anomaly(world):
    here = world('here', Fernet.generate_key().decode('ascii'))
    with here.on():
        ids = _entries('mark', 3)
        assert _verify()['status'] == 'intact'
        _mark(ids[1])
        report = _verify()
        assert [(e['id'], e['code']) for e in report['errors']] == [(ids[1], 'marked_here')], report
        assert report['status'] == 'broken'


def test_a_marks_record_whose_seal_fails_attests_nothing(world):
    here = world('here', Fernet.generate_key().decode('ascii'))
    with here.on():
        from services.audit.chain import attest_marks
        ids = _entries('mark', 3)
        record = attest_marks([ids[0]]).id
        db.session.commit()
        _mark(ids[0])
        assert _verify()['error_count'] == 0
        # Rewritten without the key to name another entry: neither mark is attested any more
        db.session.execute(text("UPDATE audit_logs SET details = :d WHERE id = :i"),
                           {'d': f'{{"marked":[[{ids[0]},{ids[1]}]]}}', 'i': record})
        db.session.commit()
        _mark(ids[1])
        codes = {(e['id'], e['code']) for e in _verify()['errors']}
        assert {(ids[0], 'marked_here'), (ids[1], 'marked_here'), (record, 'tampered')} <= codes, codes
