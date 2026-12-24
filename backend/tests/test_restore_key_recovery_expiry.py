"""The deadline of a key recovery approval through a backup (#520): carried by the archive; without it, seven
days from the decision; and in a merge, never later than the one held here. SQLite and PostgreSQL."""
import copy
from datetime import timedelta

import pytest

from models import KeyRecoveryRequest, db
from tests.fresh_app import fresh_app_fixtures
from tests.test_backup_cross_installation import PASSWORD
from tests.test_restore_merge_kept_states import (
    _archive, _make_key_recovery_request, _merge, installation,  # noqa: F401 (fixture)
)
from utils.datetime_utils import utc_now

app, auth_client, create_ca, create_cert, create_user = fresh_app_fixtures()

HOUR = timedelta(hours=1)
SECTION = 'key_recovery_requests'


def _request(**columns):
    row = db.session.get(KeyRecoveryRequest, _make_key_recovery_request())
    row.requested_at = utc_now() - timedelta(days=30)
    _set(row, **columns)
    return row.id


def _set(row, **columns):
    for column, value in columns.items():
        setattr(row, column, value)
    db.session.commit()


def _read(rid):
    db.session.expire_all()
    return db.session.get(KeyRecoveryRequest, rid)


def _payload_of(rid):
    """The archive's master key and plain sections, with the archived row of request *rid*."""
    master, payload = _archive((SECTION,))
    payload = {SECTION: copy.deepcopy(list(payload[SECTION]))}
    refid = db.session.get(KeyRecoveryRequest, rid).cert_refid
    row, = [r for r in payload[SECTION] if r['cert_refid'] == refid]
    return master, payload, row


@pytest.fixture
def now():
    return utc_now().replace(microsecond=0)


def _replace(master, payload):
    from services.backup_service import BackupService
    BackupService()._restore_payload(copy.deepcopy(payload), master, 'replace')


@pytest.mark.parametrize('restore', [_merge, _replace], ids=['merge', 'replace'])
def test_the_archive_carries_the_deadline(installation, now, restore):  # noqa: F811
    rid = _request(decided_at=now, expires_at=now + 24 * HOUR)
    master, payload, row = _payload_of(rid)
    refid = row['cert_refid']
    db.session.delete(db.session.get(KeyRecoveryRequest, rid))
    db.session.commit()
    restore(master, payload)
    back = KeyRecoveryRequest.query.filter_by(cert_refid=refid).one()
    assert (back.state(), back.expires_at) == ('approved', now + 24 * HOUR)


@pytest.mark.parametrize('age,state', [(24, 'approved'), (169, 'expired')])
@pytest.mark.parametrize('here', ['absent', 'longer'])
def test_an_archive_without_the_column_counts_seven_days_from_the_decision(installation, now, age, state, here):  # noqa: F811
    rid = _request(decided_at=now - age * HOUR, expires_at=now + 500 * HOUR)
    master, payload, row = _payload_of(rid)
    refid = row['cert_refid']
    for entry in payload[SECTION]:
        entry.pop('expires_at', None)
    if here == 'absent':
        db.session.delete(db.session.get(KeyRecoveryRequest, rid))
        db.session.commit()
    _replace(master, payload)
    back = KeyRecoveryRequest.query.filter_by(cert_refid=refid).one()
    assert (back.expires_at, back.deadline, back.state()) == (None, now + (168 - age) * HOUR, state)


def _hours(now, value):
    return value if value is None else now + value * HOUR


# decided and expires here, then in the archive, in hours from now; the deadline a merge leaves
@pytest.mark.parametrize('here,archived,deadline', [
    ((-2, 10), (-2, 40), 10),
    ((-2, 40), (-2, 10), 10),
    ((-2, None), (-2, 700), 166),
    ((-2, 700), (-2, None), 166),
    ((-2, 10), (-1, None), 10),
], ids=['here-earlier', 'archive-earlier', 'here-undated', 'archive-undated', 'archive-decided-later'])
@pytest.mark.parametrize('older', [False, True], ids=['', 'no-column'])
def test_a_merge_keeps_the_earlier_deadline(installation, now, here, archived, deadline, older):  # noqa: F811
    if older and archived[1] is not None:
        pytest.skip('an archive without the column holds no deadline')
    rid = _request(decided_at=_hours(now, archived[0]), expires_at=_hours(now, archived[1]))
    master, payload, row = _payload_of(rid)
    if older:
        del row['expires_at']
    _set(_read(rid), decided_at=_hours(now, here[0]), expires_at=_hours(now, here[1]))
    _merge(master, payload)
    back = _read(rid)
    assert (back.state(), back.deadline) == ('approved', now + deadline * HOUR)


@pytest.mark.parametrize('expired', [(-2, -1), (-200, None), (None, None)], ids=['past', 'undated', 'no-decision-date'])
@pytest.mark.parametrize('archived', ['approved', 'no-column', 'pending'])
def test_a_merge_does_not_revive_an_approval_expired_here(installation, now, expired, archived):  # noqa: F811
    decided = expired[0] if expired[0] is not None else -300
    rid = _request(decided_at=_hours(now, decided), expires_at=now + 100 * HOUR)
    master, payload, row = _payload_of(rid)
    if archived == 'no-column':
        del row['expires_at']
        row['decided_at'] = (now - HOUR).isoformat()
    elif archived == 'pending':
        row.update(status='pending', decided_at=None, decided_by=None, expires_at=None)
    _set(_read(rid), decided_at=_hours(now, expired[0]), expires_at=_hours(now, expired[1]))
    _merge(master, payload)
    back = _read(rid)
    assert back.state() == 'expired'
    assert (back.decided_at, back.expires_at) == (_hours(now, expired[0]), _hours(now, expired[1]))


@pytest.mark.parametrize('status', ['recovered', 'rejected', 'cancelled'])
def test_an_archive_that_ended_a_request_expired_here_says_how(installation, now, status):  # noqa: F811
    rid = _request(decided_at=now - 2 * HOUR, expires_at=now - HOUR)
    master, payload, row = _payload_of(rid)
    row['status'] = status
    _merge(master, payload)
    assert _read(rid).status == status


def test_a_merge_keeps_the_deadline_of_a_request_recovered_here(installation, now):  # noqa: F811
    rid = _request(decided_at=now - 2 * HOUR, expires_at=now + 50 * HOUR)
    master, payload, _row = _payload_of(rid)
    _set(_read(rid), status='recovered', recovered_at=now, expires_at=now + 10 * HOUR)
    _merge(master, payload)
    back = _read(rid)
    assert (back.status, back.deadline) == ('recovered', now + 10 * HOUR)


def test_a_full_archive_carries_the_deadline(installation, now):  # noqa: F811
    from services.backup_service import BackupService
    rid = _request(decided_at=now, expires_at=now + 24 * HOUR)
    blob = BackupService().create_backup(PASSWORD)
    _set(_read(rid), expires_at=now + 48 * HOUR)
    BackupService().restore_backup(blob, PASSWORD, mode='merge')
    assert _read(rid).expires_at == now + 24 * HOUR
