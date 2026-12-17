"""The mark of an audit entry naming no object here (foreign_resource, #503) is outside its seal:
setting it changes no seal and no verification, except that an entry sealed under this
installation's own key cannot carry it unseen (it would hide a local entry from a history)."""
import json

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import bindparam, text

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
        record = attest_marks([ids[0]])[0].id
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


def test_a_long_list_of_marks_is_sealed_in_records_of_300_spans(world, monkeypatch):
    from services.audit import chain, staging
    from utils.datetime_utils import utc_now
    here = world('here', Fernet.generate_key().decode('ascii'))
    with here.on():
        ids = [chain.append_entry(AuditLog(timestamp=utc_now(), username='marks', action=f'many_{n}',
                                           resource_type='certificate', resource_id=str(n), success=True)).id
               for n in range(1400)]
        db.session.commit()
        marked = ids[::2]           # 700 entries, none next to another: 700 spans
        staged, real = [], staging.stage_audit_entry
        monkeypatch.setattr(staging, 'stage_audit_entry', lambda **f: staged.append(f['action']) or real(**f))
        records = chain.attest_marks(marked, username='marks')
        db.session.commit()
        assert staged == [chain.MARKS_ACTION] * 3
        # Each one a syslog message: at most 300 spans, the list whole across them
        spans = [json.loads(db.session.get(AuditLog, r.id).details)['marked'] for r in records]
        assert [len(part) for part in spans] == [300, 300, 100]
        assert [first for part in spans for first, last in part] == marked
        assert max(len(db.session.get(AuditLog, r.id).details) for r in records) < 8192
        for start in range(0, len(marked), 500):
            db.session.execute(text("UPDATE audit_logs SET foreign_resource = :t WHERE id IN :ids")
                               .bindparams(bindparam('ids', expanding=True)),
                               {'t': True, 'ids': marked[start:start + 500]})
        db.session.commit()
        report = _verify()
        assert report['error_count'] == 0, report['errors'][:3]


def _finish_with(monkeypatch, marked, spans):
    from services.audit import chain
    monkeypatch.setattr(chain, '_attested_marks', lambda key: list(spans))
    walk = chain._Walk((b'k' * 32, 'key-id'))
    walk.marked_here = list(marked)
    return walk.finish(False, None)


def test_only_marks_outside_every_record_are_anomalies(app, monkeypatch):
    # Spans out of order, overlapping and nested, as several records give them
    spans = [(40, 50), (10, 12), (11, 20), (60, 60), (42, 45)]
    report = _finish_with(monkeypatch, [9, 10, 15, 20, 21, 39, 40, 50, 51, 60, 61], spans)
    assert [e['id'] for e in report['errors']] == [9, 21, 39, 51, 61]


class _Counted(int):
    """An id that counts the comparisons made on it, and stops the test past its budget."""
    calls, budget = 0, None

    def _tick(self):
        _Counted.calls += 1
        if _Counted.calls > _Counted.budget:
            raise AssertionError(f'more than {_Counted.budget} comparisons: not near linear')

    def __lt__(self, other):
        self._tick()
        return int.__lt__(self, other)

    def __le__(self, other):
        self._tick()
        return int.__le__(self, other)

    def __gt__(self, other):
        self._tick()
        return int.__gt__(self, other)

    def __ge__(self, other):
        self._tick()
        return int.__ge__(self, other)

    def __eq__(self, other):
        self._tick()
        return int.__eq__(self, other)

    __hash__ = int.__hash__


def test_marks_against_many_records_are_checked_in_near_linear_time(app, monkeypatch):
    # After a recovery with the original key, marked and unmarked entries alternate.
    # Counted, not timed: 695,461 comparisons measured here (12 per id), 400 million for a scan
    # of every span per entry; the budget is 40 per id
    n = _Counted
    spans = [(n(v), n(v)) for v in range(0, 80_000, 4)]
    marked = [n(v) for v in range(0, 80_000, 2)]
    monkeypatch.setattr(_Counted, 'calls', 0)
    monkeypatch.setattr(_Counted, 'budget', 40 * (len(spans) + len(marked)))
    report = _finish_with(monkeypatch, marked, spans)
    assert report['error_count'] == 20_000


def test_the_csv_export_ends_each_row_with_the_mark(world):
    import csv
    import io
    from services.audit_service import AuditService
    here = world('here')
    with here.on():
        ids = _entries('csv_mark', 2)
        _mark(ids[1])
        rows = list(csv.reader(io.StringIO(AuditService.export_logs(format='csv', action='csv_mark_1'))))
        header, values = rows[0], {int(r[0]): r for r in rows[1:]}
        assert header[-1] == 'foreign_resource' and header[:-1] == [
            'id', 'timestamp', 'username', 'action', 'resource_type', 'resource_id', 'details',
            'ip_address', 'success']
        assert values[ids[1]][-1] == 'True'
        rows = list(csv.reader(io.StringIO(AuditService.export_logs(format='csv', action='csv_mark_0'))))
        assert rows[1][-1] == 'False' and len(rows[1]) == len(header)
