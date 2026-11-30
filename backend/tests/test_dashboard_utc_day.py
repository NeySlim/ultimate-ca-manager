"""utc_day(): the UTC day of a stored instant, up to its last microsecond, on both backends."""
import uuid
from datetime import date, datetime, timedelta

from cryptography.hazmat.primitives.asymmetric import ec
from sqlalchemy import DateTime, literal, select

from models import Certificate, db
from services.dashboard_aggregates import _day, _flow_counts, utc_day
from tests.dashboard_pem import self_signed


def test_every_day_keeps_its_last_microsecond(app):
    with app.app_context():
        wrong = []
        for i in range(731):
            day = date(2026, 1, 1) + timedelta(days=i)
            for instant in (datetime.combine(day, datetime.min.time()),
                            datetime.combine(day, datetime.max.time())):
                got = _day(db.session.execute(select(utc_day(literal(instant, DateTime)))).scalar())
                if got != day.isoformat():
                    wrong.append((instant.isoformat(), got))
        assert wrong == []


def test_an_issuance_at_the_last_microsecond_counts_on_its_day(app):
    created = datetime(2026, 12, 29, 23, 59, 59, 999999)
    start = datetime(2026, 12, 1)
    with app.app_context():
        before = {_day(d): n for d, s, n in _flow_counts(db.session, start) if s == 'est'}
        row = Certificate(refid=str(uuid.uuid4()), descr='utc-day', source='est', created_at=created,
                          crt=self_signed(ec.generate_private_key(ec.SECP256R1())))
        db.session.add(row)
        db.session.commit()
        try:
            after = {_day(d): n for d, s, n in _flow_counts(db.session, start) if s == 'est'}
            assert after.get('2026-12-29', 0) - before.get('2026-12-29', 0) == 1
            assert after.get('2026-12-30', 0) == before.get('2026-12-30', 0)
        finally:
            db.session.delete(row)
            db.session.commit()
