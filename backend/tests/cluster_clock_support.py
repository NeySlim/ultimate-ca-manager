"""The cluster clock in HA tests: nodes the tests insert write one heartbeat, so only the test
may age them, never the time a loaded host takes to run it (past the stale threshold a node
counts as gone)."""
from datetime import timedelta


def freeze_cluster_clock(monkeypatch):
    """cluster_utc_now() stops at its value now; ``later(seconds)`` moves it on and returns the
    new instant. Frozen already (a fixture did): that clock's ``later``, so none is replaced."""
    from services import scheduler_leader
    from utils.datetime_utils import utc_now
    if hasattr(scheduler_leader.cluster_utc_now, 'later'):
        return scheduler_leader.cluster_utc_now.later
    start, offset = utc_now(), [timedelta(0)]

    def now(executor=None):
        return start + offset[0]

    def later(seconds):
        offset[0] += timedelta(seconds=seconds)
        return now()
    now.later = later
    monkeypatch.setattr(scheduler_leader, 'cluster_utc_now', now)
    return later


def host_clock_moves(monkeypatch, seconds):
    """This host's and PostgreSQL's clocks jump ``seconds`` on, as when a loaded host stalls."""
    from sqlalchemy import text
    from services import scheduler_leader
    from utils import datetime_utils
    real = datetime_utils.utc_now
    monkeypatch.setattr(datetime_utils, 'utc_now', lambda: real() + timedelta(seconds=seconds))
    monkeypatch.setattr(scheduler_leader, '_SERVER_NOW_SQL', text(
        f"SELECT clock_timestamp() AT TIME ZONE 'UTC' + interval '{int(seconds)} seconds'"))
