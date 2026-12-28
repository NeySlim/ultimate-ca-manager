"""Key recovery (escrow) request model.

A controlled, dual-control workflow to recover an archived private key. UCM
already stores server-generated private keys encrypted at rest; recovering one
(re-exporting the key material) is the single most sensitive operation in the
product, so it goes through request → approve (four-eyes) → recover, with every
step audited. End-entity certificate keys only.
"""
from datetime import datetime, timedelta

from sqlalchemy import and_, case, not_, true

from models import db
from utils.datetime_utils import to_naive_utc, utc_isoformat, utc_now

STATUS_PENDING = 'pending'
STATUS_APPROVED = 'approved'
STATUS_REJECTED = 'rejected'
STATUS_RECOVERED = 'recovered'
STATUS_CANCELLED = 'cancelled'
# Read from an approval past its deadline, never stored (#520)
STATUS_EXPIRED = 'expired'

# How long an approval without a deadline of its own stands, whatever the setting says
UNDATED_APPROVAL_HOURS = 168


class KeyRecoveryRequest(db.Model):
    __tablename__ = 'key_recovery_requests'
    # Those that may still hand a key out
    OPEN_STATUSES = (STATUS_PENDING, STATUS_APPROVED)

    id = db.Column(db.Integer, primary_key=True)
    # Certificate whose archived private key is being recovered. Denormalized
    # refid/cn are kept for audit even if the certificate is later deleted.
    cert_id = db.Column(db.Integer, nullable=False, index=True)
    cert_refid = db.Column(db.String(64))
    cert_cn = db.Column(db.String(255))
    # SHA-256 of the certificate asked for (upgrade step 213): the request opens that key and no other
    cert_sha256 = db.Column(db.String(64))

    reason = db.Column(db.Text, nullable=False)
    status = db.Column(db.String(16), nullable=False, default=STATUS_PENDING, index=True)

    requested_by = db.Column(db.String(120), nullable=False)
    requested_at = db.Column(db.DateTime, default=utc_now, nullable=False)
    # Who asked and who decided, by account id: a later account may reuse a deleted one's name.
    # A deleted account leaves NULL, which only an administrator's permission collects.
    requested_by_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='SET NULL'))

    decided_by = db.Column(db.String(120))
    decided_by_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='SET NULL'))
    decided_at = db.Column(db.DateTime)
    decision_note = db.Column(db.Text)
    # Set once, at the approval; NULL on one written before 3.12, by an older node or from an older archive
    expires_at = db.Column(db.DateTime)

    recovered_by = db.Column(db.String(120))
    recovered_at = db.Column(db.DateTime)

    @property
    def deadline(self):
        """Until when the approval stands or stood (naive UTC); None when never approved, or approved at
        an unknown date."""
        if self.status in (STATUS_PENDING, STATUS_REJECTED):
            return None
        if self.expires_at:
            return to_naive_utc(self.expires_at)
        if self.status in (STATUS_APPROVED, STATUS_RECOVERED) and self.decided_at:
            return to_naive_utc(self.decided_at) + timedelta(hours=UNDATED_APPROVAL_HOURS)
        return None

    def is_expired(self, now=None):
        """An approval past its deadline, or approved at an unknown date; ``_lapsed`` says the same in SQL."""
        if self.status != STATUS_APPROVED:
            return False
        deadline = self.deadline
        return deadline is None or deadline < (now or utc_now())

    def state(self, now=None):
        """The status, an approval past its deadline read as ``expired``."""
        return STATUS_EXPIRED if self.is_expired(now) else self.status

    @classmethod
    def _lapsed(cls, now):
        # Never NULL, so its negation is exact too
        return case(
            (cls.expires_at.isnot(None), cls.expires_at < now),
            (cls.decided_at.isnot(None), cls.decided_at < now - timedelta(hours=UNDATED_APPROVAL_HOURS)),
            else_=true())

    @classmethod
    def in_state(cls, state, now):
        """SQL condition: the request reads as *state* at *now*."""
        if state == STATUS_EXPIRED:
            return and_(cls.status == STATUS_APPROVED, cls._lapsed(now))
        if state == STATUS_APPROVED:
            return and_(cls.status == STATUS_APPROVED, not_(cls._lapsed(now)))
        return cls.status == state

    @classmethod
    def state_column(cls, now):
        """``state`` as an SQL expression."""
        return case((cls.in_state(STATUS_EXPIRED, now), STATUS_EXPIRED), else_=cls.status)

    def to_dict(self, now=None):
        def _iso(dt):
            # Naive UTC in the database: the 'Z' keeps a browser from reading it as local time
            return utc_isoformat(dt) if isinstance(dt, datetime) else None
        return {
            'id': self.id,
            'cert_id': self.cert_id,
            'cert_refid': self.cert_refid,
            'cert_cn': self.cert_cn,
            'reason': self.reason,
            'status': self.state(now),
            'requested_by': self.requested_by,
            'requested_by_id': self.requested_by_id,
            'requested_at': _iso(self.requested_at),
            'decided_by': self.decided_by,
            'decided_by_id': self.decided_by_id,
            'decided_at': _iso(self.decided_at),
            'decision_note': self.decision_note,
            'expires_at': _iso(self.deadline),
            'recovered_by': self.recovered_by,
            'recovered_at': _iso(self.recovered_at),
        }
